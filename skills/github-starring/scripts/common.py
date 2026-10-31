"""
Shared helpers for github-starring skill.

Authentication priority:
  1. GITHUB_TOKEN environment variable
  2. scripts/.env file (GITHUB_TOKEN=...)
  3. Fallback: gh CLI (via subprocess) when no token is found

HTTP calls use httpx with retries on 502/503/504/429 and network errors.
Rate limits (403/429) pause every request and back off per GitHub's guidance;
mutations are additionally paced, see MUTATIONS_PER_MINUTE below.
"""

from __future__ import annotations

import base64
import json as _json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import tomli_w
from loguru import logger

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
OUTPUT_DIR = SKILL_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

STARS_TOML = OUTPUT_DIR / "stars.toml"
LISTS_TOML = OUTPUT_DIR / "lists.toml"
ENV_FILE = SCRIPTS_DIR / ".env"

GITHUB_API_BASE = "https://api.github.com"
GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"

# ---------------------------------------------------------------------------
# Token loading
# ---------------------------------------------------------------------------

_loaded_token: str | None = None
_token_loaded: bool = False
_token_lock = threading.Lock()


def _load_dotenv() -> None:
    """Minimal .env parser: KEY=VALUE lines, # comments, optional quotes."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _try_gh_cli_token() -> str | None:
    """Try to extract a token from the authenticated gh CLI (gho_*, ghp_*, github_pat_*)."""
    try:
        _ensure_path()
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            token = proc.stdout.strip()
            # Only accept tokens that look like GitHub tokens
            if token and token.startswith(("gho_", "ghp_", "github_pat_")):
                logger.info("Using token from gh CLI (gh auth token)")
                return token
    except Exception as e:
        # gh missing / not authenticated: fall through to other auth sources.
        logger.debug("gh CLI token lookup failed: {}", e)
    return None


def get_token() -> str | None:
    """Return the GitHub token, or None if not configured.

    Guarded by a lock: the gh CLI lookup takes a moment, and without it parallel
    callers would see "loaded" with no token and fall back to unauthenticated calls.
    """
    global _loaded_token, _token_loaded
    with _token_lock:
        if _token_loaded:
            return _loaded_token
        _token_loaded = True

        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            _load_dotenv()
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            token = _try_gh_cli_token()
        if token:
            _loaded_token = token
        else:
            logger.info("No GITHUB_TOKEN found; some features may be limited")
        return _loaded_token


# ---------------------------------------------------------------------------
# Retry logic
# ---------------------------------------------------------------------------

_MAX_RETRIES = 8
_RETRY_BASE_DELAY = 1.5
_RETRYABLE_STATUS = {502, 503, 504, 429}

# GitHub's GraphQL gateway times out on one nested lists+items query, so each
# Star List costs its own request; these are read-only and safe to run in parallel.
_LIST_FETCH_WORKERS = 6
_ITEM_PAGE_SIZE = 100

# Mutations are paced and fanned out according to GitHub's documented limits
# (https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api):
#   - at most 100 concurrent requests (REST + GraphQL share the budget);
#   - a GraphQL request with a mutation costs 5 of the 2,000 secondary points per minute;
#   - at most 80 content-generating requests per minute.
# The default rate is one mutation per second, which keeps a 25% margin below the
# content-creation ceiling, and the pool only overlaps the network round trips.
MUTATIONS_PER_MINUTE = 60
MAX_MUTATIONS_PER_MINUTE = 80
MUTATION_WORKERS = 6
MAX_MUTATION_WORKERS = 32
_MAX_RATE_LIMIT_RETRIES = 3

_rate_lock = threading.Lock()
_pause_until = (
    0.0  # monotonic instant until which every request waits (shared back-off)
)
_next_mutation_at = 0.0  # monotonic instant when the next mutation may start


def _wait_before_request(is_mutation: bool) -> None:
    """Block through any shared back-off; mutations also wait for their pacing slot."""
    global _next_mutation_at
    while True:
        with _rate_lock:
            now = time.monotonic()
            wait = _pause_until - now
            if is_mutation:
                wait = max(wait, _next_mutation_at - now)
                if wait <= 0:
                    _next_mutation_at = now + 60.0 / MUTATIONS_PER_MINUTE
                    return
            elif wait <= 0:
                return
        time.sleep(min(wait, 1.0))


def _is_rate_limited(resp: httpx.Response) -> bool:
    """True for a primary (403/429 with the budget exhausted) or secondary rate limit response."""
    if resp.status_code == 429:
        return True
    return resp.status_code == 403 and (
        "rate limit" in resp.text.lower()
        or resp.headers.get("x-ratelimit-remaining") == "0"
    )


def _rate_limit_delay(resp: httpx.Response, hit: int) -> float:
    """Seconds to back off after the `hit`-th consecutive rate limit response.

    GitHub's guidance: honour `retry-after`; otherwise, when the primary budget is
    exhausted, wait for `x-ratelimit-reset`; otherwise wait at least a minute.
    Repeated hits wait exponentially longer.
    """
    retry_after = resp.headers.get("retry-after")
    reset = resp.headers.get("x-ratelimit-reset")
    try:
        if retry_after:
            base = float(retry_after)
        elif reset and resp.headers.get("x-ratelimit-remaining") == "0":
            base = max(float(reset) - time.time(), 0.0)
        else:
            base = 60.0
    except ValueError:
        base = 60.0
    return min((base + 1.0) * (2 ** (hit - 1)), 900.0)


def _retry_delay(attempt: int) -> float:
    return _RETRY_BASE_DELAY * (2**attempt)


def _pause_all(delay: float, status_code: int) -> None:
    """Make every request (from any thread) wait `delay` seconds."""
    global _pause_until
    with _rate_lock:
        _pause_until = max(_pause_until, time.monotonic() + delay)
    logger.warning(
        "GitHub rate limit hit ({}), all requests pause {:.0f}s", status_code, delay
    )


def _is_retryable_status(status_code: int) -> bool:
    return status_code in _RETRYABLE_STATUS


# ---------------------------------------------------------------------------
# REST helpers (httpx)
# ---------------------------------------------------------------------------


def _headers() -> dict[str, str]:
    token = get_token()
    headers = {
        "Accept": "application/vnd.github.star+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def gh_rest(
    method: str,
    endpoint: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    retries: int = _MAX_RETRIES,
) -> Any:
    """Call a GitHub REST endpoint with retries. Returns parsed JSON or None for 204."""
    url = endpoint if endpoint.startswith("http") else f"{GITHUB_API_BASE}{endpoint}"
    last_err = ""
    limit_hits = 0
    for attempt in range(retries):
        try:
            _wait_before_request(is_mutation=False)
            with httpx.Client(timeout=30.0) as client:
                resp = client.request(
                    method.upper(),
                    url,
                    headers=_headers(),
                    params=params,
                    json=json_body,
                )
            if resp.status_code == 204:
                return None
            if resp.status_code in (200, 201, 202):
                if not resp.text:
                    return None
                return resp.json()
            # 404 for starred check = not starred
            if (
                resp.status_code == 404
                and method.upper() == "GET"
                and "/user/starred/" in endpoint
            ):
                return None
            last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if _is_rate_limited(resp):
                limit_hits += 1
                if limit_hits > _MAX_RATE_LIMIT_RETRIES:
                    break
                delay = _rate_limit_delay(resp, limit_hits)
                _pause_all(delay, resp.status_code)
                time.sleep(delay)
                continue
            if attempt < retries - 1 and _is_retryable_status(resp.status_code):
                delay = _retry_delay(attempt)
                logger.warning(
                    "REST attempt {} failed ({}), retrying in {:.1f}s",
                    attempt + 1,
                    resp.status_code,
                    delay,
                )
                time.sleep(delay)
                continue
            break
        except (httpx.TransportError, httpx.TimeoutException) as e:
            last_err = str(e)
            if attempt < retries - 1:
                delay = _retry_delay(attempt)
                logger.warning(
                    "REST attempt {} network error, retrying in {:.1f}s: {}",
                    attempt + 1,
                    delay,
                    e,
                )
                time.sleep(delay)
                continue
            break
    raise RuntimeError(f"GitHub REST {method} {endpoint} failed: {last_err}")


def gh_rest_paginated(
    endpoint: str,
    *,
    params: dict[str, Any] | None = None,
    per_page: int = 100,
    max_pages: int = 50,
) -> list[dict[str, Any]]:
    """Fetch all pages of a REST list endpoint. Returns concatenated items."""
    all_items: list[dict[str, Any]] = []
    page = 1
    merged_params = dict(params or {})
    merged_params["per_page"] = per_page

    while page <= max_pages:
        merged_params["page"] = page
        result = gh_rest("GET", endpoint, params=merged_params)
        if not result:
            break
        if isinstance(result, list):
            items = result
        else:
            items = [result]
        all_items.extend(items)
        if len(items) < per_page:
            break
        page += 1
    return all_items


# ---------------------------------------------------------------------------
# GraphQL helpers
# ---------------------------------------------------------------------------


class InsufficientScopesError(RuntimeError):
    """GraphQL rejected a request because the token lacks a required scope.

    Retrying cannot help, so batch commands abort on it instead of failing once
    per item. `scopes` holds the scopes GitHub asked for.
    """

    def __init__(self, message: str, scopes: list[str]) -> None:
        super().__init__(message)
        self.scopes = scopes


_SCOPE_RE = re.compile(r"requires one of the following scopes: \[([^\]]*)\]")


def _raise_graphql_errors(errors: list[Any]) -> None:
    """Raise for a GraphQL response whose `data` is null; explain missing scopes."""
    for err in errors:
        if isinstance(err, dict) and err.get("type") == "INSUFFICIENT_SCOPES":
            match = _SCOPE_RE.search(err.get("message") or "")
            scopes = (
                [s.strip().strip("'\"") for s in match.group(1).split(",") if s.strip()]
                if match
                else []
            )
            raise InsufficientScopesError(
                f"GraphQL errors: {errors}. Fix: run `gh auth refresh -h github.com "
                f"-s {' '.join(scopes)}` or use a PAT carrying "
                f"{' '.join(scopes) or 'the required scope'} in scripts/.env",
                scopes,
            )
    raise RuntimeError(f"GraphQL errors: {errors}")


def graphql(
    query: str,
    *,
    variables: dict[str, Any] | None = None,
    retries: int = _MAX_RETRIES,
) -> dict[str, Any]:
    """Execute a GraphQL query/mutation. Returns the data dict."""
    is_mutation = query.lstrip().lower().startswith("mutation")
    token = get_token()
    if not token:
        # Fallback to gh CLI graphql
        _wait_before_request(is_mutation=is_mutation)
        payload_dict: dict[str, Any] = {"query": query}
        if variables:
            payload_dict["variables"] = variables
        res = run_gh(
            ["graphql"],
            method="POST",
            input_json=_json.dumps(payload_dict),
            retries=retries,
        )
        if isinstance(res, dict):
            if "errors" in res and res.get("data") is None:
                _raise_graphql_errors(res["errors"])
            return res.get("data") or {}
        raise RuntimeError(f"GraphQL via gh CLI failed: {res}")

    payload: dict[str, Any] = {"query": query}
    if variables:
        payload["variables"] = variables

    last_err = ""
    limit_hits = 0
    for attempt in range(retries):
        try:
            _wait_before_request(is_mutation=is_mutation)
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    GITHUB_GRAPHQL_URL,
                    headers=_headers(),
                    json=payload,
                )
            if resp.status_code == 200:
                body = resp.json()
                if "errors" in body and body.get("data") is None:
                    _raise_graphql_errors(body["errors"])
                if "errors" in body:
                    logger.warning("GraphQL returned errors: {}", body["errors"])
                return body.get("data") or {}
            last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if _is_rate_limited(resp):
                # One limited request pauses every thread; keep backing off a few
                # times instead of hammering an API that is already refusing us.
                limit_hits += 1
                if limit_hits > _MAX_RATE_LIMIT_RETRIES:
                    break
                delay = _rate_limit_delay(resp, limit_hits)
                _pause_all(delay, resp.status_code)
                time.sleep(delay)
                continue
            if attempt < retries - 1 and _is_retryable_status(resp.status_code):
                delay = _retry_delay(attempt)
                logger.warning(
                    "GraphQL attempt {} failed ({}), retrying in {:.1f}s",
                    attempt + 1,
                    resp.status_code,
                    delay,
                )
                time.sleep(delay)
                continue
            break
        except (httpx.TransportError, httpx.TimeoutException) as e:
            last_err = str(e)
            if attempt < retries - 1:
                delay = _retry_delay(attempt)
                logger.warning(
                    "GraphQL attempt {} network error, retrying in {:.1f}s: {}",
                    attempt + 1,
                    delay,
                    e,
                )
                time.sleep(delay)
                continue
            break
    raise RuntimeError(f"GraphQL request failed: {last_err}")


def graphql_paginated(
    query_template: str,
    path_to_connection: list[str],
    *,
    page_size: int = 100,
    retries: int = _MAX_RETRIES,
) -> list[dict[str, Any]]:
    """
    Run a paginated GraphQL query. `query_template` must contain {first} and {after} placeholders.
    `path_to_connection` is the list of keys from data root to the connection object
    (which must contain `nodes` and `pageInfo { hasNextPage endCursor }`).
    """
    all_nodes: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        after_clause = f', after: "{cursor}"' if cursor else ""
        q = query_template.format(first=page_size, after=after_clause)
        data = graphql(q, retries=retries)
        conn = data
        for key in path_to_connection:
            conn = conn[key]
        nodes = conn.get("nodes") or []
        all_nodes.extend(nodes)
        page_info = conn.get("pageInfo") or {}
        if page_info.get("hasNextPage") and page_info.get("endCursor"):
            cursor = page_info["endCursor"]
        else:
            break
    return all_nodes


# ---------------------------------------------------------------------------
# gh CLI fallback (for users without a PAT)
# ---------------------------------------------------------------------------


def _ensure_path() -> None:
    """Ensure common binary locations are on PATH for subprocess invocations."""
    extra = []
    for candidate in (
        os.path.expandvars(r"%ProgramFiles%\GitHub CLI"),
        os.path.expandvars(r"%LocalAppData%\Programs\GitHub CLI"),
        "/usr/local/bin",
        "/opt/homebrew/bin",
    ):
        if Path(candidate).exists():
            extra.append(candidate)
    if extra:
        os.environ["PATH"] = os.pathsep.join([*extra, os.environ.get("PATH", "")])


def run_gh(
    args: list[str],
    *,
    raw_field: dict[str, str] | None = None,
    method: str | None = None,
    input_json: str | None = None,
    capture_json: bool = True,
    retries: int = _MAX_RETRIES,
) -> Any:
    """Run a `gh api` command with retries; return parsed JSON when capture_json is True."""
    _ensure_path()
    cmd: list[str] = ["gh", "api"]
    if method:
        cmd += ["-X", method.upper()]
    if input_json is not None:
        cmd += ["--input", "-"]
    if raw_field:
        for k, v in raw_field.items():
            cmd += ["--raw-field", f"{k}={v}"]
    cmd += args

    last_err = ""
    for attempt in range(retries):
        proc = subprocess.run(
            cmd,
            input=input_json,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        stdout = proc.stdout.strip()
        stderr = proc.stderr.strip()
        if proc.returncode == 0:
            if not capture_json:
                return stdout
            if not stdout:
                return None
            try:
                return _json.loads(stdout)
            except _json.JSONDecodeError:
                return _parse_concatenated_json(stdout)
        last_err = stderr or stdout
        lowered = last_err.lower()
        is_retryable = any(
            s in lowered
            for s in (
                "503",
                "502",
                "504",
                "429",
                "rate limit",
                "timeout",
                "eof",
                "connection reset",
            )
        )
        if attempt < retries - 1 and is_retryable:
            delay = _RETRY_BASE_DELAY * (2**attempt)
            logger.warning(
                "gh attempt {} failed (retryable), retrying in {:.1f}s",
                attempt + 1,
                delay,
            )
            time.sleep(delay)
            continue
        break
    raise RuntimeError(f"`gh {' '.join(args)}` failed: {last_err}")


def _parse_concatenated_json(raw: str) -> Any:
    """Parse concatenated JSON documents produced by `gh api --paginate` for list endpoints."""
    raw = raw.strip()
    if not raw:
        return []
    try:
        return _json.loads(raw)
    except _json.JSONDecodeError:
        pass
    decoder = _json.JSONDecoder()
    items: list[Any] = []
    idx = 0
    n = len(raw)
    while idx < n:
        while idx < n and raw[idx] in " \t\r\n":
            idx += 1
        if idx >= n:
            break
        obj, end = decoder.raw_decode(raw, idx)
        if isinstance(obj, list):
            items.extend(obj)
        else:
            items.append(obj)
        idx = end
    return items


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------


def fetch_all_stars() -> list[dict[str, Any]]:
    """Fetch all starred repositories for the authenticated user (REST, paginated).
    Uses the `application/vnd.github.star+json` media type so each entry includes `starred_at`.
    Falls back to gh CLI if no token is available.
    """
    logger.info("Fetching all starred repositories via REST ...")
    if get_token():
        entries = gh_rest_paginated(
            "/user/starred",
            params={"sort": "created", "direction": "desc"},
        )
    else:
        raw = run_gh(
            [
                "-H",
                "Accept: application/vnd.github.star+json",
                "/user/starred?per_page=100&sort=created&direction=desc",
                "--paginate",
            ],
            capture_json=True,
        )
        entries = raw if isinstance(raw, list) else [raw]

    repos: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict) and "repo" in entry and "starred_at" in entry:
            repo = dict(entry["repo"])
            repo["starred_at"] = entry.get("starred_at")
            repos.append(repo)
        else:
            repos.append(entry)
    logger.info("Fetched {} starred repositories", len(repos))
    return repos


_LISTS_QUERY = """query {{
  viewer {{
    lists(first: {first}{after}) {{
      nodes {{
        id
        name
        slug
        description
        isPrivate
        createdAt
        updatedAt
        lastAddedAt
      }}
      pageInfo {{
        hasNextPage
        endCursor
      }}
    }}
  }}
}}"""


_LIST_ITEMS_QUERY = """query {{
  node(id: "{list_id}") {{
    ... on UserList {{
      items(first: {first}{after}) {{
        totalCount
        nodes {{
          ... on Repository {{
            nameWithOwner
            description
            url
            stargazerCount
            primaryLanguage {{ name }}
          }}
        }}
        pageInfo {{
          hasNextPage
          endCursor
        }}
      }}
    }}
  }}
}}"""


def _flatten_repo_node(n: dict[str, Any]) -> dict[str, Any]:
    lang = n.get("primaryLanguage") or {}
    return {
        "name_with_owner": n.get("nameWithOwner"),
        "description": n.get("description"),
        "url": n.get("url"),
        "stargazers_count": n.get("stargazerCount") or 0,
        "language": lang.get("name") if isinstance(lang, dict) else None,
    }


def _fetch_list_items(list_id: str) -> list[dict[str, Any]]:
    """Fetch every repository of a single Star List, following item pagination."""
    repos: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        after_clause = f', after: "{cursor}"' if cursor else ""
        q = _LIST_ITEMS_QUERY.format(
            list_id=list_id, first=_ITEM_PAGE_SIZE, after=after_clause
        )
        conn = ((graphql(q) or {}).get("node") or {}).get("items") or {}
        repos.extend(
            _flatten_repo_node(n)
            for n in conn.get("nodes") or []
            if n and "nameWithOwner" in n
        )
        page_info = conn.get("pageInfo") or {}
        if page_info.get("hasNextPage") and page_info.get("endCursor"):
            cursor = page_info["endCursor"]
        else:
            return repos


def fetch_all_lists() -> list[dict[str, Any]]:
    """Fetch all Star Lists for the authenticated user, including their repos.

    Every list needs its own `items` request: a single nested query holding all
    lists and items is rejected by GitHub's gateway (HTTP 502) once it grows, so
    the per-list requests are fanned out on a small thread pool instead of being
    issued one after another. Input order is preserved.
    """
    logger.info("Fetching all Star Lists via GraphQL ...")
    list_nodes = graphql_paginated(_LISTS_QUERY, ["viewer", "lists"])
    with ThreadPoolExecutor(max_workers=_LIST_FETCH_WORKERS) as pool:
        repos_per_list = list(
            pool.map(_fetch_list_items, [lst["id"] for lst in list_nodes])
        )
    results: list[dict[str, Any]] = []
    for lst, repos in zip(list_nodes, repos_per_list):
        results.append(
            {
                "id": lst.get("id"),
                "name": lst.get("name"),
                "slug": lst.get("slug"),
                "description": lst.get("description"),
                "is_private": bool(lst.get("isPrivate")),
                "created_at": lst.get("createdAt"),
                "updated_at": lst.get("updatedAt"),
                "last_added_at": lst.get("lastAddedAt"),
                "total_count": len(repos),
                "repos": repos,
            }
        )
    logger.info("Fetched {} Star Lists", len(results))
    return results


# ---------------------------------------------------------------------------
# TOML output & loading
# ---------------------------------------------------------------------------


def _sanitize_for_toml(obj: Any) -> Any:
    """Recursively convert dicts/lists with None values to TOML-safe structures."""
    if obj is None:
        return ""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (int, float)):
        return obj
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return {str(k): _sanitize_for_toml(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_toml(v) for v in obj]
    return str(obj)


def write_toml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    safe = _sanitize_for_toml(data)
    with open(path, "wb") as f:
        tomli_w.dump(safe, f)
    logger.info("Wrote {}", path)


def load_toml(path: Path) -> dict[str, Any]:
    """Load a TOML file and return its contents, or {} if missing."""
    try:
        import tomllib  # Python 3.11+
    except ImportError:  # pragma: no cover
        import tomli as tomllib  # type: ignore
    if not path.exists():
        return {}
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_or_fetch_stars(*, no_sync: bool = False) -> list[dict[str, Any]]:
    """Return normalized starred repos from cache (if no_sync and exists) or live fetch."""
    if no_sync and STARS_TOML.exists():
        data = load_toml(STARS_TOML)
        return data.get("stars", [])
    return [normalize_star_repo(r) for r in fetch_all_stars()]


def load_or_fetch_lists(*, no_sync: bool = False) -> list[dict[str, Any]]:
    """Return Star Lists from cache (if no_sync and exists) or live fetch."""
    if no_sync and LISTS_TOML.exists():
        data = load_toml(LISTS_TOML)
        return data.get("lists", [])
    return fetch_all_lists()


# ---------------------------------------------------------------------------
# Sync orchestration
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_star_repo(repo: dict[str, Any]) -> dict[str, Any]:
    """Normalize a REST `/user/starred` repo object into a compact TOML-friendly dict."""
    owner = repo.get("owner") or {}
    lic = repo.get("license") or {}
    return {
        "full_name": repo.get("full_name"),
        "name": repo.get("name"),
        "owner": owner.get("login"),
        "owner_type": owner.get("type"),
        "description": repo.get("description"),
        "url": repo.get("html_url"),
        "homepage": repo.get("homepage"),
        "language": repo.get("language"),
        "stargazers_count": repo.get("stargazers_count") or 0,
        "forks_count": repo.get("forks_count") or 0,
        "open_issues_count": repo.get("open_issues_count") or 0,
        "license": lic.get("spdx_id") if isinstance(lic, dict) else None,
        "topics": repo.get("topics") or [],
        "archived": bool(repo.get("archived")),
        "fork": bool(repo.get("fork")),
        "is_private": bool(repo.get("private")),
        "created_at": repo.get("created_at"),
        "updated_at": repo.get("updated_at"),
        "pushed_at": repo.get("pushed_at"),
        "starred_at": repo.get("starred_at"),
        "node_id": repo.get("node_id"),
        "database_id": repo.get("id"),
    }


def sync_stars() -> dict[str, Any]:
    repos = fetch_all_stars()
    data = {
        "generated_at": _now_iso(),
        "total": len(repos),
        "stars": [normalize_star_repo(r) for r in repos],
    }
    write_toml(STARS_TOML, data)
    return data


def sync_lists() -> dict[str, Any]:
    lists = fetch_all_lists()
    total_repos = sum(lst["total_count"] for lst in lists)
    data = {
        "generated_at": _now_iso(),
        "total_lists": len(lists),
        "total_repos_in_lists": total_repos,
        "lists": lists,
    }
    write_toml(LISTS_TOML, data)
    return data


def sync_all() -> dict[str, Any]:
    stars_data = sync_stars()
    lists_data = sync_lists()
    return {"stars": stars_data, "lists": lists_data}


# ---------------------------------------------------------------------------
# Lookup & membership helpers
# ---------------------------------------------------------------------------


def find_list_by_name_or_id(
    identifier: str, lists: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """Find a list by id, slug, name, or name with leading emoji stripped (case-insensitive)."""
    if lists is None:
        lists = fetch_all_lists()
    needle = identifier.strip()
    needle_lower = needle.lower()
    for lst in lists:
        if lst["id"] == needle:
            return lst
        if (lst.get("slug") or "").lower() == needle_lower:
            return lst
        name = lst.get("name") or ""
        if name.lower() == needle_lower:
            return lst
    # Second pass: match name after stripping leading emoji / whitespace (e.g. "LLM" matches "🤖 LLM")
    for lst in lists:
        name = lst.get("name") or ""
        parts = name.split(None, 1)
        if len(parts) == 2 and parts[1].strip().lower() == needle_lower:
            return lst
    return None


def split_owner_repo(spec: str) -> tuple[str, str]:
    if "/" not in spec:
        raise ValueError(f"Repository must be in OWNER/REPO format, got: {spec!r}")
    owner, repo = spec.split("/", 1)
    owner = owner.strip()
    repo = repo.strip()
    if not owner or not repo:
        raise ValueError(f"Repository must be in OWNER/REPO format, got: {spec!r}")
    return owner, repo


def build_repo_to_lists_map(
    lists: list[dict[str, Any]],
) -> dict[str, list[dict[str, str]]]:
    """Build a mapping from lowercase `owner/repo` -> list of `{id, name, slug}` dicts."""
    mapping: dict[str, list[dict[str, str]]] = {}
    for lst in lists:
        info = {
            "id": lst["id"],
            "name": lst.get("name") or "",
            "slug": lst.get("slug") or "",
        }
        for r in lst.get("repos") or []:
            key = (r.get("name_with_owner") or "").lower()
            if key:
                mapping.setdefault(key, []).append(info)
    return mapping


def get_repo_node_id(
    full_name: str,
    cached_node_ids: dict[str, str] | None = None,
) -> str:
    """Resolve a repository's GraphQL node_id from cache (`stars.toml`) or live REST `/repos/{owner}/{repo}`."""
    owner, repo = split_owner_repo(full_name)
    canon = f"{owner}/{repo}".lower()
    if cached_node_ids and canon in cached_node_ids:
        return cached_node_ids[canon]

    # Try stars.toml cache if cached_node_ids wasn't passed
    if cached_node_ids is None and STARS_TOML.exists():
        stars_data = load_toml(STARS_TOML)
        for s in stars_data.get("stars", []):
            fn = (s.get("full_name") or "").lower()
            nid = s.get("node_id")
            if fn == canon and nid:
                return nid

    if get_token():
        repo_info = gh_rest("GET", f"/repos/{owner}/{repo}")
    else:
        repo_info = run_gh([f"/repos/{owner}/{repo}"], method="GET", capture_json=True)
    node_id = (repo_info or {}).get("node_id")
    if not node_id:
        raise RuntimeError(f"Could not resolve node_id for {owner}/{repo}")
    if cached_node_ids is not None:
        cached_node_ids[canon] = node_id
    return node_id


def build_cached_node_id_map() -> dict[str, str]:
    """Return a dict mapping lowercase `owner/repo` -> `node_id` from `output/stars.toml`."""
    if not STARS_TOML.exists():
        return {}
    data = load_toml(STARS_TOML)
    result: dict[str, str] = {}
    for s in data.get("stars", []):
        fn = (s.get("full_name") or "").lower()
        nid = s.get("node_id")
        if fn and nid:
            result[fn] = nid
    return result


# ---------------------------------------------------------------------------
# README excerpts (so the agent can read about repos with terse descriptions)
# ---------------------------------------------------------------------------

_MD_NOISE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>")
_MD_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s*")


def _plain_text(markdown: str, max_chars: int) -> str:
    """Collapse a README into a single whitespace-normalized line of at most `max_chars` chars."""
    text = _MD_HEADING_RE.sub("", markdown)
    text = _MD_NOISE_RE.sub(" ", text)
    text = text.replace("[", " ").replace("]", " ")
    return re.sub(r"\s+", " ", text).strip()[:max_chars]


def fetch_readme_excerpts(
    full_names: list[str],
    *,
    max_chars: int = 600,
    workers: int = _LIST_FETCH_WORKERS,
) -> dict[str, str]:
    """Fetch the beginning of several repositories' READMEs in parallel.

    Returns a mapping from lowercase `owner/repo` to the excerpt; repositories
    without a README (or whose lookup failed) map to an empty string.
    """

    def one(name: str) -> tuple[str, str]:
        try:
            owner, repo = split_owner_repo(name)
            data = gh_rest("GET", f"/repos/{owner}/{repo}/readme", retries=2)
            encoded = (data or {}).get("content") or ""
            raw = base64.b64decode(encoded).decode("utf-8", errors="replace")
            return name.lower(), _plain_text(raw, max_chars)
        except Exception as e:
            # Best effort: a missing README must not abort the whole export.
            logger.debug("No README excerpt for {}: {}", name, e)
            return name.lower(), ""

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(one, full_names))
