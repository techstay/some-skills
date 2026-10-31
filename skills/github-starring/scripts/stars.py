"""
Manage GitHub Stars (star / unstar / list / info / check / sync).
Uses REST endpoints (/user/starred) via httpx with token auth, or gh CLI fallback.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

from cyclopts import App, Parameter
from loguru import logger

sys.path.insert(0, str(Path(__file__).parent))

import common
import star_lists

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID = 2

app = App(
    name="gh-stars",
    help="GitHub Stars manager (star / unstar / list / info / check / sync)",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="4.1.0",
)


def _print_stars(repos: list[dict[str, Any]], limit: int | None = None) -> None:
    if not repos:
        print("(no starred repos)")
        return
    if limit is not None:
        repos = repos[:limit]
    lang_w = max(len(r.get("language") or "-") for r in repos)
    for r in repos:
        lang = r.get("language") or "-"
        stars = r.get("stargazers_count", 0)
        lists_tag = ""
        member_lists = r.get("lists") or []
        if member_lists:
            names = [m["name"] if isinstance(m, dict) else str(m) for m in member_lists]
            lists_tag = f"  [{', '.join(names)}]"
        desc = (r.get("description") or "").replace("\n", " ")
        if len(desc) > 75:
            desc = desc[:72] + "..."
        print(f"{lang.ljust(lang_w)}  {stars:>7}*  {r['full_name']}{lists_tag}  {desc}")


@app.command(name="list")
def cmd_list(
    *,
    language: Annotated[
        str | None,
        Parameter(name=["--language", "-l"], help="Filter by primary language"),
    ] = None,
    query: Annotated[
        str | None,
        Parameter(
            name=["--query", "-q"],
            help="Search keyword in full_name, description, or topics",
        ),
    ] = None,
    topic: Annotated[
        str | None,
        Parameter(name=["--topic", "-t"], help="Filter by repository topic"),
    ] = None,
    in_list: Annotated[
        str | None,
        Parameter(
            name=["--in-list"],
            help="Filter to repos belonging to a specific Star List (name, slug, or id)",
        ),
    ] = None,
    unclassified: Annotated[
        bool,
        Parameter(
            name=["--unclassified", "-u"],
            help="Only show starred repos not assigned to any Star List",
        ),
    ] = False,
    sort: Annotated[
        Literal["starred", "stars", "updated", "name"],
        Parameter(
            name=["--sort", "-s"],
            help="Sort order: starred (default), stars, updated, or name",
        ),
    ] = "starred",
    limit: Annotated[
        int | None, Parameter(name=["--limit", "-n"], help="Limit output rows")
    ] = None,
    no_sync: Annotated[
        bool,
        Parameter(
            name=["--no-sync"],
            help="Use local output/stars.toml (and lists.toml) instead of fetching live",
        ),
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """List and filter starred repositories. Attach Star List memberships when available."""
    repos = common.load_or_fetch_stars(no_sync=no_sync)

    # Load lists to enrich each repo with its Star List memberships.
    # Live mode must read live lists too, otherwise a stale cached lists.toml
    # would label freshly starred repos as "(unclassified)".
    if not no_sync:
        lists_data = common.fetch_all_lists()
    elif common.LISTS_TOML.exists():
        lists_data = common.load_toml(common.LISTS_TOML).get("lists", [])
    else:
        lists_data = []

    repo_to_lists = common.build_repo_to_lists_map(lists_data)
    for r in repos:
        fn = (r.get("full_name") or "").lower()
        r["lists"] = repo_to_lists.get(fn, [])

    if language:
        lang_lower = language.lower()
        repos = [r for r in repos if (r.get("language") or "").lower() == lang_lower]

    if topic:
        topic_lower = topic.lower()
        repos = [
            r
            for r in repos
            if any(t.lower() == topic_lower for t in (r.get("topics") or []))
        ]

    if query:
        q_lower = query.lower()
        repos = [
            r
            for r in repos
            if q_lower in (r.get("full_name") or "").lower()
            or q_lower in (r.get("description") or "").lower()
            or any(q_lower in t.lower() for t in (r.get("topics") or []))
        ]

    if unclassified:
        repos = [r for r in repos if not r.get("lists")]

    if in_list:
        target_lst = common.find_list_by_name_or_id(in_list, lists_data)
        if not target_lst:
            msg = f"List not found: {in_list}"
            logger.error(msg)
            if as_json:
                print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
            sys.exit(EXIT_INVALID)
        tid = target_lst["id"]
        repos = [
            r for r in repos if any(m.get("id") == tid for m in (r.get("lists") or []))
        ]

    if sort == "stars":
        repos.sort(key=lambda r: r.get("stargazers_count") or 0, reverse=True)
    elif sort == "updated":
        repos.sort(
            key=lambda r: r.get("pushed_at") or r.get("updated_at") or "", reverse=True
        )
    elif sort == "name":
        repos.sort(key=lambda r: (r.get("full_name") or "").lower())
    else:
        repos.sort(key=lambda r: r.get("starred_at") or "", reverse=True)

    if limit is not None and as_json:
        repos = repos[:limit]

    if as_json:
        print(json.dumps(repos, ensure_ascii=False, indent=2))
        return
    _print_stars(repos, limit=limit)


@app.command(name="info")
def cmd_info(
    repos: Annotated[list[str], Parameter(help="Repositories to inspect (OWNER/REPO)")],
    *,
    no_sync: Annotated[
        bool,
        Parameter(
            name=["--no-sync"],
            help="Use cached TOML files instead of fetching live",
        ),
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Show detailed metadata and Star List memberships for one or more repositories."""
    stars_list = common.load_or_fetch_stars(no_sync=no_sync)
    lists_list = common.load_or_fetch_lists(no_sync=no_sync)
    stars_map = {(r.get("full_name") or "").lower(): r for r in stars_list}
    repo_to_lists = common.build_repo_to_lists_map(lists_list)

    results = []
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            results.append({"repo": spec, "ok": False, "error": str(e)})
            continue
        full_name = f"{owner}/{repo}"
        canon = full_name.lower()
        entry = stars_map.get(canon)
        member_lists = repo_to_lists.get(canon, [])
        if entry:
            info = dict(entry)
            info["starred"] = True
            info["lists"] = member_lists
            results.append(info)
        else:
            results.append(
                {
                    "full_name": full_name,
                    "starred": False,
                    "lists": member_lists,
                }
            )

    if as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    for item in results:
        if item.get("ok") is False:
            print(f"[ERROR] {item['repo']}: {item['error']}")
            continue
        status = "Starred" if item.get("starred") else "Not starred"
        print(f"=== {item['full_name']} ({status}) ===")
        if item.get("description"):
            print(f"  Description : {item['description']}")
        if item.get("language"):
            print(
                f"  Language    : {item['language']}  |  Stars: {item.get('stargazers_count', 0)}"
            )
        if item.get("topics"):
            print(f"  Topics      : {', '.join(item['topics'])}")
        if item.get("starred_at"):
            print(f"  Starred at  : {item['starred_at']}")
        member_names = [m["name"] for m in (item.get("lists") or [])]
        print(
            f"  Star Lists  : {', '.join(member_names) if member_names else '(unclassified)'}"
        )


@app.command(name="add")
def cmd_add(
    repos: Annotated[
        list[str], Parameter(help="Repositories to star, in OWNER/REPO form")
    ],
    *,
    to_list: Annotated[
        str | None,
        Parameter(
            name=["--list", "-l"],
            help="Optional Star List (name, slug, or id) to also assign the starred repo(s) to",
        ),
    ] = None,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Star one or more repositories (OWNER/REPO), optionally adding them to a Star List."""
    target_lst = None
    all_lists: list[dict[str, Any]] = []
    repo_to_lists: dict[str, list[dict[str, str]]] = {}
    if to_list:
        all_lists = common.fetch_all_lists()
        target_lst = common.find_list_by_name_or_id(to_list, all_lists)
        if not target_lst:
            msg = f"List not found: {to_list}"
            logger.error(msg)
            if as_json:
                print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
            sys.exit(EXIT_INVALID)
        repo_to_lists = common.build_repo_to_lists_map(all_lists)

    cached_node_ids = common.build_cached_node_id_map()
    results = []
    ok = 0
    fail = 0
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            logger.error("{}", e)
            results.append({"repo": spec, "ok": False, "error": str(e)})
            fail += 1
            continue
        full_name = f"{owner}/{repo}"
        endpoint = f"/user/starred/{owner}/{repo}"
        try:
            if common.get_token():
                common.gh_rest("PUT", endpoint)
            else:
                common.run_gh([endpoint], method="PUT", capture_json=False)
            logger.info("Starred {}", full_name)
            entry_res: dict[str, Any] = {"repo": full_name, "ok": True}

            if target_lst:
                canon = full_name.lower()
                current_ids = [m["id"] for m in repo_to_lists.get(canon, [])]
                if target_lst["id"] not in current_ids:
                    node_id = common.get_repo_node_id(full_name, cached_node_ids)
                    updated = star_lists.update_item_lists(
                        node_id, [*current_ids, target_lst["id"]]
                    )
                    entry_res["lists"] = [u.get("name") for u in updated]
                else:
                    entry_res["lists"] = [
                        m["name"] for m in repo_to_lists.get(canon, [])
                    ]

            results.append(entry_res)
            ok += 1
        except Exception as e:
            logger.error("Failed to star {}: {}", full_name, e)
            results.append({"repo": full_name, "ok": False, "error": str(e)})
            fail += 1
    if ok:
        try:
            common.sync_stars()
            if target_lst:
                common.sync_lists()
        except Exception as e:
            logger.warning("Post-add sync failed: {}", e)
    if as_json:
        print(
            json.dumps(
                {"ok": fail == 0, "success": ok, "failed": fail, "results": results},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Starred: {ok} success, {fail} failed.")
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


@app.command(name="remove")
def cmd_remove(
    repos: Annotated[
        list[str], Parameter(help="Repositories to unstar, in OWNER/REPO form")
    ],
    *,
    yes: Annotated[
        bool, Parameter(name=["--yes", "-y"], help="Skip confirmation prompt")
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Unstar one or more repositories."""
    if not repos:
        print("No repositories specified.", file=sys.stderr)
        sys.exit(EXIT_INVALID)
    if not yes:
        print(f"About to UNSTAR {len(repos)} repo(s):")
        for r in repos:
            print(f"  - {r}")
        resp = input("Type 'yes' to confirm: ").strip().lower()
        if resp != "yes":
            print("Aborted.")
            sys.exit(EXIT_INVALID)
    results = []
    ok = 0
    fail = 0
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            logger.error("{}", e)
            results.append({"repo": spec, "ok": False, "error": str(e)})
            fail += 1
            continue
        endpoint = f"/user/starred/{owner}/{repo}"
        try:
            if common.get_token():
                common.gh_rest("DELETE", endpoint)
            else:
                common.run_gh([endpoint], method="DELETE", capture_json=False)
            logger.info("Unstarred {}/{}", owner, repo)
            results.append({"repo": f"{owner}/{repo}", "ok": True})
            ok += 1
        except Exception as e:
            logger.error("Failed to unstar {}/{}: {}", owner, repo, e)
            results.append({"repo": f"{owner}/{repo}", "ok": False, "error": str(e)})
            fail += 1
    if ok:
        try:
            common.sync_stars()
        except Exception as e:
            logger.warning("Post-remove sync failed: {}", e)
    if as_json:
        print(
            json.dumps(
                {"ok": fail == 0, "success": ok, "failed": fail, "results": results},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Unstarred: {ok} success, {fail} failed.")
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


@app.command(name="check")
def cmd_check(
    repos: Annotated[list[str], Parameter(help="Repositories to check (OWNER/REPO)")],
    *,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Check whether repositories are starred."""
    results = []
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            results.append({"repo": spec, "starred": False, "error": str(e)})
            continue
        endpoint = f"/user/starred/{owner}/{repo}"
        try:
            if common.get_token():
                starred = _check_starred_rest(owner, repo)
            else:
                common.run_gh([endpoint], method="GET", capture_json=False)
                starred = True
            results.append({"repo": f"{owner}/{repo}", "starred": starred})
        except Exception:
            results.append({"repo": f"{owner}/{repo}", "starred": False})
    if as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "*" if r["starred"] else "o"
            print(f"{mark} {r['repo']}")


def _check_starred_rest(owner: str, repo: str) -> bool:
    """Return True if /user/starred/{owner}/{repo} returns 204, False if 404."""
    import httpx

    url = f"{common.GITHUB_API_BASE}/user/starred/{owner}/{repo}"
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(url, headers=common._headers())
    return resp.status_code == 204


@app.command(name="sync")
def cmd_sync(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output summary as JSON")
    ] = False,
):
    """Fetch all starred repositories and write output/stars.toml."""
    data = common.sync_stars()
    if as_json:
        summary = {
            "generated_at": data["generated_at"],
            "total": data["total"],
            "output": str(common.STARS_TOML),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"Synced {data['total']} starred repos -> {common.STARS_TOML}")


def main():
    app()


if __name__ == "__main__":
    main()
