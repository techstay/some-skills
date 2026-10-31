"""
Agent-native Star List classification engine for GitHub starred repos.

Two commands:

  context  – Export structured classification context (all Star Lists with their
             descriptions, top languages, and sample repos + target repositories
             with their full metadata) so the AI agent can read each repository
             and decide which Star List(s) it belongs to. `--readme` additionally
             attaches the beginning of each target repo's README, which is what
             makes repos with a terse or missing description decidable.

  apply    – Apply AI/user-approved assignments (JSON string or @file.json).
             Groups target lists per repository and preserves existing list
             memberships by default (unless --replace is passed). Mutations run
             on a small thread pool, paced to stay inside GitHub's rate limits.

There is deliberately no automatic scorer: text similarity against list names
proved far too noisy to trust, so the classification judgement belongs to the
agent (or user) reading the repository information exported here.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any

from cyclopts import App, Parameter
from loguru import logger

sys.path.insert(0, str(Path(__file__).parent))

import common
import star_lists

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID = 2

app = App(
    name="gh-recommend",
    help="Agent-native Star List classification engine (context / apply)",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="4.1.0",
)

# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------


def _load_stars_and_lists(
    *, sync: bool = False
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load (stars_list, lists_list) from TOML cache unless `sync=True` or cache is missing."""
    if sync or not common.STARS_TOML.exists():
        logger.info("Fetching live stars ...")
        stars_data = common.sync_stars()
    else:
        logger.info("Loading stars from cached {}", common.STARS_TOML)
        stars_data = common.load_toml(common.STARS_TOML)

    if sync or not common.LISTS_TOML.exists():
        logger.info("Fetching live lists ...")
        lists_data = common.sync_lists()
    else:
        logger.info("Loading lists from cached {}", common.LISTS_TOML)
        lists_data = common.load_toml(common.LISTS_TOML)

    return stars_data.get("stars", []), lists_data.get("lists", [])


def get_unclassified_repos(
    stars_data: dict[str, Any] | None = None,
    lists_data: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (unclassified_repos, all_lists) using cached TOML or live fetch."""
    if stars_data is None:
        if common.STARS_TOML.exists():
            stars_data = common.load_toml(common.STARS_TOML)
        else:
            stars_data = common.sync_stars()

    if lists_data is None:
        if common.LISTS_TOML.exists():
            lists_data = common.load_toml(common.LISTS_TOML)
        else:
            lists_data = common.sync_lists()

    classified: set[str] = set()
    for lst in lists_data.get("lists", []):
        for r in lst.get("repos", []):
            classified.add((r.get("name_with_owner") or "").lower())

    unclassified = [
        r
        for r in stars_data.get("stars", [])
        if (r.get("full_name") or "").lower() not in classified
    ]
    return unclassified, lists_data.get("lists", [])


def _select_target_repos(
    all_stars: list[dict[str, Any]],
    all_lists: list[dict[str, Any]],
    *,
    repos_filter: list[str] | None = None,
    include_all: bool = False,
    query: str | None = None,
    language: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Filter starred repos into the target set for `context`."""
    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    enriched: list[dict[str, Any]] = []
    for s in all_stars:
        item = dict(s)
        fn = (s.get("full_name") or "").lower()
        item["current_lists"] = [m["name"] for m in repo_to_lists.get(fn, [])]
        enriched.append(item)

    if repos_filter:
        wanted = {r.strip().lower() for r in repos_filter if r.strip()}
        targets = [r for r in enriched if (r.get("full_name") or "").lower() in wanted]
    elif include_all:
        targets = enriched
    else:
        targets = [r for r in enriched if not r["current_lists"]]

    if language:
        lang_l = language.lower()
        targets = [r for r in targets if (r.get("language") or "").lower() == lang_l]

    if query:
        q_l = query.lower()
        targets = [
            r
            for r in targets
            if q_l in (r.get("full_name") or "").lower()
            or q_l in (r.get("description") or "").lower()
            or any(q_l in t.lower() for t in (r.get("topics") or []))
        ]

    if offset > 0:
        targets = targets[offset:]
    if limit is not None:
        targets = targets[:limit]
    return targets


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


@app.command(name="context")
def cmd_context(
    repos: Annotated[
        list[str] | None,
        Parameter(
            help="Optional specific repositories (OWNER/REPO) to export context for"
        ),
    ] = None,
    *,
    include_all: Annotated[
        bool,
        Parameter(
            name=["--all", "-a"],
            help="Include already-classified repos (for re-classification or audit)",
        ),
    ] = False,
    query: Annotated[
        str | None,
        Parameter(name=["--query", "-q"], help="Filter target repos by keyword"),
    ] = None,
    language: Annotated[
        str | None,
        Parameter(name=["--language", "-l"], help="Filter target repos by language"),
    ] = None,
    offset: Annotated[
        int,
        Parameter(name=["--offset"], help="Start offset for chunked processing"),
    ] = 0,
    limit: Annotated[
        int | None,
        Parameter(
            name=["--limit", "-n"],
            help="Max number of target repos to output (e.g. 50 per chunk)",
        ),
    ] = 50,
    sample_repos: Annotated[
        int,
        Parameter(
            name=["--sample-repos"],
            help="Number of representative sample repos to show per Star List",
        ),
    ] = 5,
    sync: Annotated[
        bool,
        Parameter(
            name=["--sync", "-s"],
            help="Force live sync from GitHub before building context",
        ),
    ] = False,
    readme_chars: Annotated[
        int,
        Parameter(
            name=["--readme"],
            help="Attach the first N characters of each target repo's README (0 = off)",
        ),
    ] = 0,
    as_json: Annotated[
        bool,
        Parameter(
            name=["--json"],
            help="Output as structured JSON instead of compact Markdown",
        ),
    ] = False,
):
    """Export Star List definitions and target repositories for the AI Agent to classify.

    Outputs:
      1. All existing Star Lists (name, slug, id, description, top languages, sample repos)
      2. The target repositories (unclassified by default, or filtered via --all / -q / -l / positional args)
         with description, language, topics, current lists, and optionally a README excerpt.

    The AI Agent must read each repository's information itself and decide the best
    Star List(s), then apply them via `recommend apply`.
    """
    all_stars, all_lists = _load_stars_and_lists(sync=sync)
    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    total_unclassified = sum(
        1 for s in all_stars if (s.get("full_name") or "").lower() not in repo_to_lists
    )

    targets = _select_target_repos(
        all_stars,
        all_lists,
        repos_filter=repos,
        include_all=include_all,
        query=query,
        language=language,
        offset=offset,
        limit=limit,
    )

    excerpts: dict[str, str] = {}
    if readme_chars > 0 and targets:
        excerpts = common.fetch_readme_excerpts(
            [t["full_name"] for t in targets if t.get("full_name")],
            max_chars=readme_chars,
        )

    repo_entries = [
        {
            "repo": t.get("full_name"),
            "description": t.get("description") or "",
            "language": t.get("language"),
            "topics": t.get("topics") or [],
            "homepage": t.get("homepage") or "",
            "stargazers_count": t.get("stargazers_count") or 0,
            "archived": bool(t.get("archived")),
            "current_lists": t.get("current_lists") or [],
            "readme": excerpts.get((t.get("full_name") or "").lower(), ""),
        }
        for t in targets
    ]

    # Summarize lists for the agent
    list_profiles = []
    for lst in all_lists:
        member_repos = lst.get("repos") or []
        lang_counts = Counter(
            r.get("language") for r in member_repos if r.get("language")
        )
        top_langs = [lang for lang, _ in lang_counts.most_common(4)]
        samples = [
            r.get("name_with_owner")
            for r in member_repos[:sample_repos]
            if r.get("name_with_owner")
        ]
        list_profiles.append(
            {
                "id": lst["id"],
                "name": lst["name"],
                "slug": lst.get("slug"),
                "description": lst.get("description") or "",
                "total_count": lst.get("total_count", len(member_repos)),
                "top_languages": top_langs,
                "sample_repos": samples,
            }
        )

    if as_json:
        payload = {
            "generated_at": common._now_iso(),
            "total_stars": len(all_stars),
            "total_lists": len(all_lists),
            "total_unclassified": total_unclassified,
            "offset": offset,
            "returned_repos": len(repo_entries),
            "lists": list_profiles,
            "repos": repo_entries,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    # Compact, token-efficient Markdown for LLM consumption
    print("# GitHub Star Classification Context")
    print(
        f"- Total Stars: {len(all_stars)} | Total Lists: {len(all_lists)} | Unclassified: {total_unclassified}"
    )
    print(f"- Showing target repos: {len(repo_entries)} (offset={offset})")
    print(
        "- How to classify: read every repository's name, description, topics and language"
        " (and README when present) and judge it yourself. Do not guess from the name alone;"
        " when the information is still not enough, inspect the repository before assigning a list.\n"
    )

    print("## 1. Available Star Lists")
    for lp in list_profiles:
        langs = (
            f" | Langs: {', '.join(lp['top_languages'])}" if lp["top_languages"] else ""
        )
        samples_str = (
            f" | e.g. {', '.join(lp['sample_repos'])}" if lp["sample_repos"] else ""
        )
        print(
            f"- **{lp['name']}** (`slug: {lp['slug']}`, `id: {lp['id']}`, {lp['total_count']} repos): "
            f"{lp['description']}{langs}{samples_str}"
        )

    print("\n## 2. Target Repositories to Classify")
    if not repo_entries:
        print(
            "(No matching repositories to classify — all stars are already classified!)"
        )
        return

    for idx, item in enumerate(repo_entries, start=offset + 1):
        cur = (
            f" | Current Lists: {', '.join(item['current_lists'])}"
            if item.get("current_lists")
            else ""
        )
        topics_str = (
            f" | Topics: {', '.join(item['topics'][:10])}" if item.get("topics") else ""
        )
        print(
            f"### [{idx}] {item['repo']} [{item.get('language') or '-'}]{cur}{topics_str}"
        )
        if item.get("description"):
            print(f"  - Description: {item['description']}")
        if item.get("readme"):
            print(f"  - README: {item['readme']}")


@app.command(name="apply")
def cmd_apply(
    assignments: Annotated[
        str | None,
        Parameter(help="JSON string of approved assignments, or @path/to/file.json"),
    ] = None,
    *,
    replace: Annotated[
        bool,
        Parameter(
            name=["--replace"],
            help="Replace a repo's existing lists instead of merging with them",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        Parameter(
            name=["--dry-run"],
            help="Preview resolved list assignments without mutating GitHub",
        ),
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = True,
    workers: Annotated[
        int,
        Parameter(
            name=["--workers"],
            help="Parallel mutations; GitHub allows at most 100 concurrent requests",
        ),
    ] = common.MUTATION_WORKERS,
    rate: Annotated[
        int,
        Parameter(
            name=["--rate"],
            help="Max mutations per minute (GitHub's content-creation ceiling is 80)",
        ),
    ] = common.MUTATIONS_PER_MINUTE,
):
    """Apply AI/user-approved Star List assignments.

    ACCEPTS a JSON array in any of these forms:

      1) Single list per entry:
         [{"repo": "owner/repo", "list": "🤖 LLM"}]

      2) Multiple lists per entry:
         [{"repo": "owner/repo", "lists": ["🤖 LLM", "🛠️ Dev"]}]

      3) Per-list approval form:
         [{"repo": "owner/repo", "suggestions": [
             {"list_name": "🤖 LLM", "approved": true},
             {"list_name": "🛠️ Dev", "approved": false}
         ]}]

      4) Using list slug or list_id:
         [{"repo": "owner/repo", "list_id": "UL_xxx"}]

    By default, new list assignments are MERGED with any lists the repo already
    belongs to. Pass `--replace` to overwrite existing list memberships instead.

    Mutations run on a small thread pool so network round trips overlap, but they
    are still sent at most `--rate` times per minute (every mutation in this skill
    shares the same pacing, and a GitHub rate limit pauses all of them).
    """
    workers = max(1, min(workers, common.MAX_MUTATION_WORKERS))
    if rate > common.MAX_MUTATIONS_PER_MINUTE or rate < 1:
        logger.warning(
            "--rate {} is outside GitHub's limits, using {} mutations/min",
            rate,
            common.MAX_MUTATIONS_PER_MINUTE,
        )
        rate = common.MAX_MUTATIONS_PER_MINUTE
    common.MUTATIONS_PER_MINUTE = rate

    if not assignments:
        print("Error: JSON assignments string is required.", file=sys.stderr)
        sys.exit(EXIT_INVALID)

    json_str = assignments
    if assignments.startswith("@"):
        file_path = Path(assignments[1:])
        if not file_path.exists():
            logger.error("File not found: {}", file_path)
            sys.exit(EXIT_INVALID)
        json_str = file_path.read_text(encoding="utf-8")

    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        logger.error("Invalid JSON: {}", e)
        sys.exit(EXIT_INVALID)

    if not isinstance(data, list):
        logger.error("Expected a JSON array of assignments")
        sys.exit(EXIT_INVALID)

    # Group requested list identifiers by repo (preserving order)
    repo_requests: dict[str, list[str]] = {}
    repo_display_name: dict[str, str] = {}

    def _add_req(repo_str: str, list_key: str) -> None:
        canon = repo_str.strip().lower()
        repo_display_name.setdefault(canon, repo_str.strip())
        bucket = repo_requests.setdefault(canon, [])
        if list_key not in bucket:
            bucket.append(list_key)

    for item in data:
        if not isinstance(item, dict):
            continue
        repo = item.get("repo") or item.get("repository") or item.get("full_name")
        if not repo:
            continue

        if "lists" in item and isinstance(item["lists"], list):
            for lk in item["lists"]:
                if isinstance(lk, str) and lk.strip():
                    _add_req(repo, lk.strip())
                elif isinstance(lk, dict):
                    k = (
                        lk.get("list_id")
                        or lk.get("id")
                        or lk.get("list_name")
                        or lk.get("name")
                        or lk.get("slug")
                    )
                    if k:
                        _add_req(repo, str(k))
        elif "list_ids" in item and isinstance(item["list_ids"], list):
            for lk in item["list_ids"]:
                if lk:
                    _add_req(repo, str(lk))
        elif item.get("list_id"):
            _add_req(repo, str(item["list_id"]))
        elif item.get("list"):
            _add_req(repo, str(item["list"]))
        elif item.get("list_name"):
            _add_req(repo, str(item["list_name"]))
        elif "suggestions" in item and isinstance(item["suggestions"], list):
            for s in item["suggestions"]:
                if isinstance(s, dict) and s.get("approved"):
                    list_key = s.get("list_id") or s.get("list_name") or s.get("list")
                    if list_key:
                        _add_req(repo, str(list_key))

    if not repo_requests:
        logger.warning("No approved assignments found in input")
        print(
            json.dumps(
                {"ok": True, "message": "No approved assignments found", "results": []},
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(EXIT_OK)

    all_lists = (
        common.load_or_fetch_lists(no_sync=True)
        if dry_run and common.LISTS_TOML.exists()
        else common.fetch_all_lists()
    )
    started = time.perf_counter()
    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    list_name_by_id = {lst["id"]: lst["name"] for lst in all_lists}

    # Phase 1: resolve every request offline. Only repos whose membership really
    # changes reach GitHub in phase 2, one mutation each (repos never overlap, so
    # the mutations are independent and safe to run in parallel).
    planned: list[tuple[str, list[str], list[str]]] = []
    results: dict[str, dict[str, Any]] = {}
    for canon, requested_keys in repo_requests.items():
        repo_spec = repo_display_name[canon]
        resolved_lists: list[dict[str, Any]] = []
        unresolved: list[str] = []
        for lk in requested_keys:
            lst = common.find_list_by_name_or_id(lk, all_lists)
            if lst:
                resolved_lists.append(lst)
            else:
                unresolved.append(lk)

        if unresolved:
            err_msg = f"List(s) not found: {', '.join(unresolved)}"
            logger.error("{} for repo {}", err_msg, repo_spec)
            results[canon] = {"repo": repo_spec, "ok": False, "error": err_msg}
            continue

        current_ids = [m["id"] for m in repo_to_lists.get(canon, [])]
        requested_ids = [lst["id"] for lst in resolved_lists]
        if replace:
            target_ids = list(dict.fromkeys(requested_ids))
        else:
            target_ids = list(dict.fromkeys([*current_ids, *requested_ids]))
        target_names = [list_name_by_id[tid] for tid in target_ids]

        if dry_run:
            results[canon] = {
                "repo": repo_spec,
                "ok": True,
                "dry_run": True,
                "previous_lists": [m["name"] for m in repo_to_lists.get(canon, [])],
                "target_lists": target_names,
            }
        elif set(target_ids) == set(current_ids):
            logger.info("{} already in target list(s) {}", repo_spec, target_names)
            results[canon] = {
                "repo": repo_spec,
                "ok": True,
                "skipped": True,
                "lists": target_names,
            }
        else:
            planned.append((canon, target_ids, target_names))

    # Phase 2: mutate in parallel, at most `rate` mutations per minute.
    mutated = False
    mutated_count = 0
    if planned:
        outcomes = _run_mutations(
            planned, repo_display_name, common.build_cached_node_id_map(), workers
        )
        mutated_count = sum(1 for result, _ in outcomes if result)
        mutated = mutated_count > 0

        # A missing scope rejects every remaining repo the same way: report it once
        # and count the repos that were never attempted as skipped.
        scope_error = next(
            (
                exc
                for _, exc in outcomes
                if isinstance(exc, common.InsufficientScopesError)
            ),
            None,
        )
        not_attempted: list[str] = []
        for (canon, _, _), (result, exc) in zip(planned, outcomes):
            if result:
                results[canon] = result
            elif scope_error is not None and (
                exc is None or isinstance(exc, common.InsufficientScopesError)
            ):
                not_attempted.append(canon)
            else:
                logger.error("Failed to update lists for {}: {}", canon, exc)
                results[canon] = {
                    "repo": repo_display_name[canon],
                    "ok": False,
                    "error": str(exc),
                }
        if scope_error is not None:
            logger.error(
                "Aborting apply: {} repo(s) after {} were not attempted",
                len(not_attempted) - 1,
                repo_display_name[not_attempted[0]],
            )
            results[not_attempted[0]] = {
                "repo": repo_display_name[not_attempted[0]],
                "ok": False,
                "error": str(scope_error),
                "aborted": True,
                "skipped": len(not_attempted) - 1,
            }
    else:
        mutated = False

    if mutated and not dry_run:
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-apply sync failed: {}", e)

    ordered = [results[canon] for canon in repo_requests if canon in results]
    ok = sum(1 for r in ordered if r["ok"])
    fail = len(repo_requests) - ok
    elapsed = time.perf_counter() - started
    logger.info(
        "{} mutation(s) applied, {} repo(s) already up to date, in {:.0f}s "
        "(workers={}, rate={}/min)",
        mutated_count,
        sum(1 for r in ordered if r.get("skipped")),
        elapsed,
        workers,
        common.MUTATIONS_PER_MINUTE,
    )

    summary = {
        "ok": fail == 0,
        "dry_run": dry_run,
        "success": ok,
        "failed": fail,
        "elapsed_seconds": round(elapsed, 1),
        "results": ordered,
    }
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"Applied: {ok} success, {fail} failed in {elapsed:.0f}s.")
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


def _run_mutations(
    planned: list[tuple[str, list[str], list[str]]],
    repo_display_name: dict[str, str],
    cached_node_ids: dict[str, str],
    workers: int,
) -> list[tuple[dict[str, Any] | None, BaseException | None]]:
    """Mutate every planned repo on a thread pool, in input order.

    Returns one `(result, error)` pair per planned repo; `(None, error)` carries the
    exception and `(None, None)` means the repo was not attempted because an earlier
    mutation already aborted the batch.
    """
    abort = threading.Event()
    lock = threading.Lock()
    done = 0

    def one(
        canon: str, target_ids: list[str], target_names: list[str]
    ) -> tuple[dict[str, Any] | None, BaseException | None]:
        nonlocal done
        if abort.is_set():
            return None, None
        repo_spec = repo_display_name[canon]
        try:
            repo_node_id = common.get_repo_node_id(repo_spec, cached_node_ids)
            updated_lists = star_lists.update_item_lists(repo_node_id, target_ids)
            updated_names = [u.get("name") for u in updated_lists]
            with lock:
                done += 1
                logger.info(
                    "[{}/{}] Updated lists for {} -> {}",
                    done,
                    len(planned),
                    repo_spec,
                    updated_names,
                )
            return {"repo": repo_spec, "ok": True, "lists": updated_names}, None
        except common.InsufficientScopesError as e:
            abort.set()
            return None, e
        except Exception as e:
            return None, e

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, *item) for item in planned]
        return [future.result() for future in futures]


def main():
    app()


if __name__ == "__main__":
    main()
