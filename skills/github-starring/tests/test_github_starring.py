"""Regression tests for github-starring: list fetching, rate limits and CLI wiring."""

import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Self

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import common
import recommend
import stars

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _repo(name: str) -> dict[str, Any]:
    return {
        "nameWithOwner": name,
        "description": None,
        "url": f"https://github.com/{name}",
        "stargazerCount": 1,
        "primaryLanguage": {"name": "Python"},
    }


def _items_page(names: list[str], *, has_more: bool = False) -> dict[str, Any]:
    cursor = "cur1" if has_more else None
    return {
        "node": {
            "items": {
                "nodes": [_repo(n) for n in names],
                "pageInfo": {"hasNextPage": has_more, "endCursor": cursor},
            }
        }
    }


def _list_node(list_id: str, name: str) -> dict[str, Any]:
    return {"id": list_id, "name": name, "slug": name.lower(), "isPrivate": False}


# ---------------------------------------------------------------------------
# fetch_all_lists
# ---------------------------------------------------------------------------


def test_fetch_all_lists_fans_out_per_list_and_follows_pagination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nodes = [_list_node("UL_a", "A"), _list_node("UL_b", "B"), _list_node("UL_c", "C")]
    monkeypatch.setattr(common, "graphql_paginated", lambda query, path: nodes)

    seen: list[str] = []

    def fake_graphql(
        query: str, *, variables: dict[str, Any] | None = None, retries: int = 1
    ) -> dict[str, Any]:
        list_id = re.search(r'node\(id: "([^"]+)"\)', query).group(1)
        seen.append(list_id)
        if list_id == "UL_b":
            return (
                _items_page(["o/b1"], has_more=True)
                if 'after: "cur1"' not in query
                else _items_page(["o/b2"])
            )
        return _items_page([f"o/{list_id[-1]}"])

    monkeypatch.setattr(common, "graphql", fake_graphql)

    result = common.fetch_all_lists()

    assert [lst["name"] for lst in result] == ["A", "B", "C"]
    assert [r["name_with_owner"] for r in result[1]["repos"]] == ["o/b1", "o/b2"]
    assert result[1]["total_count"] == 2
    assert sorted(seen) == ["UL_a", "UL_b", "UL_b", "UL_c"]


def test_fetch_all_lists_flattens_repo_nodes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        common, "graphql_paginated", lambda query, path: [_list_node("UL_a", "A")]
    )
    monkeypatch.setattr(common, "graphql", lambda *a, **k: _items_page(["o/a"]))
    (repo,) = common.fetch_all_lists()[0]["repos"]
    assert repo == {
        "name_with_owner": "o/a",
        "description": None,
        "url": "https://github.com/o/a",
        "stargazers_count": 1,
        "language": "Python",
    }


# ---------------------------------------------------------------------------
# stars list: live mode must read live list memberships
# ---------------------------------------------------------------------------


@pytest.fixture
def starred_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    # Shape returned by REST `/user/starred`; live mode normalizes it again.
    raw = {
        "full_name": "o/a",
        "name": "a",
        "owner": {"login": "o", "type": "User"},
        "html_url": "https://github.com/o/a",
        "id": 1,
        "node_id": "R_1",
    }
    repo = common.normalize_star_repo(raw)
    # A stale cache that knows nothing about this repo's list membership.
    monkeypatch.setattr(common, "STARS_TOML", tmp_path / "stars.toml")
    monkeypatch.setattr(common, "LISTS_TOML", tmp_path / "lists.toml")
    common.write_toml(
        common.STARS_TOML, {"generated_at": "", "total": 1, "stars": [repo]}
    )
    common.write_toml(
        common.LISTS_TOML, {"generated_at": "", "total_lists": 0, "lists": []}
    )
    monkeypatch.setattr(common, "fetch_all_stars", lambda: [raw])
    return repo


def _run_list(**kwargs: Any) -> list[dict[str, Any]]:
    stars.cmd_list(as_json=True, **kwargs)
    return json.loads(_captured[-1])


_captured: list[str] = []


@pytest.fixture
def capture_stdout(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    _captured.clear()
    monkeypatch.setattr(
        "builtins.print", lambda *a, **k: _captured.append(" ".join(map(str, a)))
    )
    return _captured


def test_stars_list_live_uses_live_lists(
    starred_repo: dict[str, Any],
    capture_stdout: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_lists = [
        {
            **_list_node("UL_x", "🛠️ Dev"),
            "total_count": 1,
            "repos": [{"name_with_owner": "o/a"}],
        }
    ]
    monkeypatch.setattr(common, "fetch_all_lists", lambda: live_lists)

    rows = _run_list(no_sync=False)

    assert [m["name"] for m in rows[0]["lists"]] == ["🛠️ Dev"]


def test_stars_list_no_sync_uses_cached_lists(
    starred_repo: dict[str, Any],
    capture_stdout: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> list[dict[str, Any]]:
        raise AssertionError("live lists must not be fetched with --no-sync")

    monkeypatch.setattr(common, "fetch_all_lists", boom)

    rows = _run_list(no_sync=True)

    assert rows[0]["lists"] == []


# ---------------------------------------------------------------------------
# recommend context: agent-readable export, no automatic scorer
# ---------------------------------------------------------------------------


@pytest.fixture
def seeded_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    repo = common.normalize_star_repo(
        {
            "full_name": "o/a",
            "name": "a",
            "owner": {"login": "o", "type": "User"},
            "html_url": "https://github.com/o/a",
            "id": 1,
            "node_id": "R_1",
            "description": "A tool",
            "topics": ["cli"],
        }
    )
    lists = [
        {
            **_list_node("UL_x", "Dev"),
            "description": "editor, ide",
            "total_count": 1,
            "repos": [{"name_with_owner": "o/a"}],
        }
    ]
    monkeypatch.setattr(common, "STARS_TOML", tmp_path / "stars.toml")
    monkeypatch.setattr(common, "LISTS_TOML", tmp_path / "lists.toml")
    common.write_toml(
        common.STARS_TOML, {"generated_at": "", "total": 1, "stars": [repo]}
    )
    common.write_toml(
        common.LISTS_TOML, {"generated_at": "", "total_lists": 1, "lists": lists}
    )
    return repo


def test_suggest_command_is_gone() -> None:
    assert not hasattr(recommend, "cmd_suggest")


def test_context_exports_repo_info_without_scores(
    seeded_cache: dict[str, Any],
    capture_stdout: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: Any, **kwargs: Any) -> dict[str, str]:
        raise AssertionError("README must not be fetched unless --readme is passed")

    monkeypatch.setattr(common, "fetch_readme_excerpts", boom)

    recommend.cmd_context(include_all=True, as_json=True)

    payload = json.loads(_captured[-1])
    repo = payload["repos"][0]
    assert repo["repo"] == "o/a"
    assert repo["description"] == "A tool"
    assert repo["topics"] == ["cli"]
    assert repo["current_lists"] == ["Dev"]
    assert repo["readme"] == ""
    assert "suggestions" not in repo
    assert payload["lists"][0]["name"] == "Dev"


def test_context_attaches_readme_excerpts_when_asked(
    seeded_cache: dict[str, Any],
    capture_stdout: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def fake(names: list[str], *, max_chars: int) -> dict[str, str]:
        calls.append(max_chars)
        return {"o/a": "A tool that does X"}

    monkeypatch.setattr(common, "fetch_readme_excerpts", fake)

    recommend.cmd_context(include_all=True, as_json=True, readme_chars=300)

    assert calls == [300]
    assert json.loads(_captured[-1])["repos"][0]["readme"] == "A tool that does X"


def test_fetch_readme_excerpts_decodes_and_cleans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import base64

    newline = chr(10)
    markdown = newline.join(
        [
            "# Title",
            "",
            "![badge](https://x/y.svg)",
            "Some <b>noisy</b>   text " + "filler " * 200,
        ]
    )
    monkeypatch.setattr(
        common,
        "gh_rest",
        lambda method, endpoint, retries=0: {
            "content": base64.b64encode(markdown.encode()).decode()
        },
    )

    (excerpt,) = common.fetch_readme_excerpts(["o/a"], max_chars=40).values()

    assert excerpt.startswith("Title Some noisy text filler")
    assert len(excerpt) == 40
    assert not {"!", "<", "[", "#", newline} & set(excerpt)


def test_fetch_readme_excerpts_tolerates_missing_readme(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("HTTP 404: Not Found")

    monkeypatch.setattr(common, "gh_rest", boom)

    assert common.fetch_readme_excerpts(["o/a"]) == {"o/a": ""}


# ---------------------------------------------------------------------------
# INSUFFICIENT_SCOPES: fail fast with an actionable hint
# ---------------------------------------------------------------------------

_SCOPE_MESSAGE = (
    "The 'updateUserListsForItem' field requires one of the following scopes: "
    "['user'], but your token has only been granted the: ['repo'] scopes."
)


class _FakeResponse:
    def __init__(
        self, status_code: int, body: dict[str, Any], headers: dict | None = None
    ):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = json.dumps(body)

    def json(self) -> dict[str, Any]:
        return self._body


def _fake_http(
    monkeypatch: pytest.MonkeyPatch, responses: list[_FakeResponse]
) -> list[Any]:
    """Serve `responses` in order from `httpx.Client.post`; return the captured payloads."""
    posts: list[Any] = []

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            posts.append(kwargs["json"])
            return responses[min(len(posts), len(responses)) - 1]

    monkeypatch.setattr(common.httpx, "Client", FakeClient)
    monkeypatch.setattr(common, "get_token", lambda: "ghp_fake")
    return posts


def test_graphql_missing_scope_raises_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_http(
        monkeypatch,
        [
            _FakeResponse(
                200,
                {
                    "data": None,
                    "errors": [
                        {"type": "INSUFFICIENT_SCOPES", "message": _SCOPE_MESSAGE}
                    ],
                },
            )
        ],
    )

    with pytest.raises(common.InsufficientScopesError) as excinfo:
        common.graphql("mutation { updateUserListsForItem(input: {}) }")

    assert excinfo.value.scopes == ["user"]
    assert "gh auth refresh -h github.com -s user" in str(excinfo.value)


def test_graphql_other_errors_stay_generic(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_http(
        monkeypatch,
        [
            _FakeResponse(
                200,
                {"data": None, "errors": [{"type": "NOT_FOUND", "message": "nope"}]},
            )
        ],
    )

    with pytest.raises(RuntimeError) as excinfo:
        common.graphql("query { viewer { login } }")

    assert not isinstance(excinfo.value, common.InsufficientScopesError)


# ---------------------------------------------------------------------------
# Rate limits: paced mutations, shared back-off, parallel apply
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def unlimited_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    # Production pacing is one mutation per second; tests must not wait for it.
    monkeypatch.setattr(common, "MUTATIONS_PER_MINUTE", 1_000_000)
    monkeypatch.setattr(common, "_pause_until", 0.0)
    monkeypatch.setattr(common, "_next_mutation_at", 0.0)


@pytest.fixture
def fake_github(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, Any]]:
    """One empty Star List plus stubbed node-id lookups; records `update_item_lists` calls."""
    monkeypatch.setattr(
        common,
        "fetch_all_lists",
        lambda: [
            {
                "id": "UL_x",
                "name": "🛠️ Dev",
                "slug": "dev",
                "description": "",
                "repos": [],
            }
        ],
    )
    monkeypatch.setattr(common, "build_cached_node_id_map", dict)
    monkeypatch.setattr(common, "get_repo_node_id", lambda spec, cache=None: "R_node")
    monkeypatch.setattr(common, "sync_lists", dict)
    calls: list[tuple[Any, Any]] = []

    def update(node_id: str, ids: list[str]) -> list[dict[str, Any]]:
        calls.append((node_id, ids))
        return [{"name": "🛠️ Dev"}]

    monkeypatch.setattr(recommend.star_lists, "update_item_lists", update)
    return calls


def _fake_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Replace the clock used for pacing; returns the list of recorded sleeps."""
    clock = [0.0]
    sleeps: list[float] = []
    monkeypatch.setattr(common.time, "monotonic", lambda: clock[0])

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(common.time, "sleep", sleep)
    return sleeps


def test_get_token_is_resolved_once_for_parallel_callers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(common, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(common, "_token_loaded", False)
    monkeypatch.setattr(common, "_loaded_token", None)
    lookups: list[int] = []

    def slow_gh_lookup() -> str:
        lookups.append(1)
        time.sleep(0.05)  # the real one spawns `gh auth token`
        return "ghp_slow"

    monkeypatch.setattr(common, "_try_gh_cli_token", slow_gh_lookup)

    with ThreadPoolExecutor(max_workers=6) as pool:
        tokens = list(pool.map(lambda _: common.get_token(), range(6)))

    # Nobody may see "loaded, but empty" and fall back to anonymous requests.
    assert tokens == ["ghp_slow"] * 6
    assert len(lookups) == 1


def test_mutations_are_paced_but_reads_are_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "MUTATIONS_PER_MINUTE", 60)
    sleeps = _fake_clock(monkeypatch)

    common._wait_before_request(is_mutation=True)
    common._wait_before_request(is_mutation=True)
    common._wait_before_request(is_mutation=False)

    assert sleeps == [1.0]

    common._pause_all(5.0, 403)
    common._wait_before_request(is_mutation=False)

    # A shared back-off of 5s is polled in steps of at most one second: 1 + 5 waits.
    assert sleeps == [1.0] * 6


def test_rate_limit_delay_follows_github_headers() -> None:
    limited = "You have exceeded a secondary rate limit"

    def resp(status: int, text: str = "", **headers: str) -> _FakeResponse:
        return _FakeResponse(status, {"message": text}, headers)

    assert common._is_rate_limited(resp(429))
    assert common._is_rate_limited(resp(403, limited))
    assert common._is_rate_limited(resp(403, "", **{"x-ratelimit-remaining": "0"}))
    assert not common._is_rate_limited(resp(403, "Resource not accessible"))

    assert common._rate_limit_delay(resp(403, **{"retry-after": "7"}), 1) == 8.0
    assert common._rate_limit_delay(resp(429), 1) == 61.0
    assert common._rate_limit_delay(resp(429), 3) == 244.0
    reset_in = 300.0
    exhausted = resp(
        403,
        **{
            "x-ratelimit-remaining": "0",
            "x-ratelimit-reset": str(time.time() + reset_in),
        },
    )
    assert common._rate_limit_delay(exhausted, 1) > reset_in


def test_graphql_secondary_rate_limit_pauses_and_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limited = _FakeResponse(
        403, {"message": "secondary rate limit"}, {"retry-after": "7"}
    )
    posts = _fake_http(
        monkeypatch, [limited, _FakeResponse(200, {"data": {"ok": True}})]
    )
    sleeps = _fake_clock(monkeypatch)

    assert common.graphql("mutation { x }") == {"ok": True}

    assert len(posts) == 2
    assert sleeps == [8.0]
    assert common._pause_until == 8.0  # every other request waits for the same instant


def test_graphql_gives_up_after_repeated_rate_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limited = _FakeResponse(429, {"message": "secondary rate limit"})
    posts = _fake_http(monkeypatch, [limited])
    sleeps = _fake_clock(monkeypatch)

    with pytest.raises(RuntimeError, match="rate limit"):
        common.graphql("mutation { x }")

    assert len(posts) == common._MAX_RATE_LIMIT_RETRIES + 1
    assert sleeps == [61.0, 122.0, 244.0]


def test_apply_rate_and_workers_are_clamped(
    fake_github: list[Any], capture_stdout: list[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        recommend.cmd_apply('[{"repo":"o/a","list":"🛠️ Dev"}]', rate=500, workers=-3)

    assert excinfo.value.code == 0
    assert common.MUTATIONS_PER_MINUTE == common.MAX_MUTATIONS_PER_MINUTE
    assert json.loads(_captured[-1])["results"][0]["ok"] is True


def test_apply_mutates_in_parallel_and_keeps_input_order(
    fake_github: list[Any], capture_stdout: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = threading.Lock()
    active = 0
    peak = 0

    def slow(node_id: str, ids: list[str]) -> list[dict[str, Any]]:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return [{"name": "🛠️ Dev"}]

    monkeypatch.setattr(recommend.star_lists, "update_item_lists", slow)
    names = [f"o/{n}" for n in "abcdef"]

    with pytest.raises(SystemExit) as excinfo:
        recommend.cmd_apply(json.dumps([{"repo": n, "list": "Dev"} for n in names]))

    assert excinfo.value.code == 0
    assert peak > 1
    summary = json.loads(_captured[-1])
    assert [r["repo"] for r in summary["results"]] == names
    assert (summary["success"], summary["failed"]) == (6, 0)
    assert "elapsed_seconds" in summary


def test_apply_skips_repos_already_in_target_lists(
    fake_github: list[Any], capture_stdout: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        common,
        "fetch_all_lists",
        lambda: [
            {
                "id": "UL_x",
                "name": "🛠️ Dev",
                "slug": "dev",
                "description": "",
                "repos": [{"name_with_owner": "o/a"}],
            }
        ],
    )
    assignments = json.dumps(
        [{"repo": "o/a", "list": "🛠️ Dev"}, {"repo": "o/b", "list": "Dev"}]
    )

    with pytest.raises(SystemExit) as excinfo:
        recommend.cmd_apply(assignments)

    assert excinfo.value.code == 0
    assert fake_github == [("R_node", ["UL_x"])]
    skipped, updated = json.loads(_captured[-1])["results"]
    assert skipped["skipped"] is True and "lists" in updated


def test_apply_aborts_batch_on_missing_scope(
    fake_github: list[Any], capture_stdout: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        raise common.InsufficientScopesError("GraphQL errors: [...]", ["user"])

    monkeypatch.setattr(recommend.star_lists, "update_item_lists", denied)

    def boom() -> dict[str, Any]:
        raise AssertionError("a rejected batch must not trigger a sync")

    monkeypatch.setattr(common, "sync_lists", boom)
    assignments = json.dumps([{"repo": f"o/{n}", "list": "🛠️ Dev"} for n in "abc"])

    with pytest.raises(SystemExit) as excinfo:
        recommend.cmd_apply(assignments)

    assert excinfo.value.code == 1
    summary = json.loads(_captured[-1])
    assert (summary["success"], summary["failed"]) == (0, 3)
    first = summary["results"][0]
    assert first["aborted"] is True and first["skipped"] == 2
    assert first["error"] == "GraphQL errors: [...]"


def test_apply_not_attempted_repos_are_reported_after_a_scope_abort(
    fake_github: list[Any], capture_stdout: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With one worker the later repos never run; they still have to be counted."""
    calls: list[str] = []

    def denied(node_id: str, ids: list[str]) -> list[dict[str, Any]]:
        calls.append(node_id)
        raise common.InsufficientScopesError("GraphQL errors: [...]", ["user"])

    monkeypatch.setattr(recommend.star_lists, "update_item_lists", denied)
    assignments = json.dumps([{"repo": f"o/{n}", "list": "🛠️ Dev"} for n in "abc"])

    with pytest.raises(SystemExit) as excinfo:
        recommend.cmd_apply(assignments, workers=1)

    assert excinfo.value.code == 1
    assert calls == ["R_node"]
    summary = json.loads(_captured[-1])
    assert (summary["success"], summary["failed"]) == (0, 3)
    assert summary["results"][0]["skipped"] == 2
