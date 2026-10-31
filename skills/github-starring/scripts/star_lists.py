"""
Manage GitHub Star Lists: create, edit, delete, list, show, add/remove/move repos, and sync to TOML.
Uses GraphQL mutations via httpx (requires GITHUB_TOKEN) or gh CLI fallback.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Any

from cyclopts import App, Parameter
from loguru import logger

sys.path.insert(0, str(Path(__file__).parent))

import common

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID = 2

app = App(
    name="gh-star-lists",
    help="GitHub Star Lists manager (create / edit / delete / list / show / add-remove-move repos / sync)",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="4.1.0",
)

_CREATE_LIST_MUTATION = """mutation($input: CreateUserListInput!) {
  createUserList(input: $input) { list { id name slug description isPrivate } }
}"""

_UPDATE_LIST_MUTATION = """mutation($input: UpdateUserListInput!) {
  updateUserList(input: $input) { list { id name slug description isPrivate } }
}"""

_DELETE_LIST_MUTATION = """mutation($input: DeleteUserListInput!) {
  deleteUserList(input: $input) { clientMutationId }
}"""

_UPDATE_LISTS_FOR_ITEM_MUTATION = """mutation($input: UpdateUserListsForItemInput!) {
  updateUserListsForItem(input: $input) {
    lists { id name slug }
  }
}"""


def _print_lists(lists: list[dict[str, Any]]) -> None:
    if not lists:
        print("(no lists)")
        return
    name_w = max(len(lst["name"] or "") for lst in lists)
    slug_w = max(len(lst.get("slug") or "") for lst in lists)
    print(
        f"{'Name'.ljust(name_w)}  {'Slug'.ljust(slug_w)}  {'Repos':>5}  {'Private':>7}  Description"
    )
    print("-" * (name_w + slug_w + 30))
    for lst in lists:
        desc = (lst.get("description") or "").replace("\n", " ")
        if len(desc) > 60:
            desc = desc[:57] + "..."
        print(
            f"{(lst['name'] or '').ljust(name_w)}  {(lst.get('slug') or '').ljust(slug_w)}  {lst.get('total_count', 0):>5}  {'yes' if lst.get('is_private') else 'no':>7}  {desc}"
        )


def _graphql_mutation(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    """Run a GraphQL mutation via httpx (token) or gh CLI fallback."""
    return common.graphql(query, variables=variables)


def update_item_lists(
    repo_node_id: str,
    target_list_ids: list[str],
) -> list[dict[str, Any]]:
    """Set the exact Star Lists (`listIds`) for a repository node_id and return updated list info."""
    # Deduplicate while preserving order
    unique_ids = list(dict.fromkeys(target_list_ids))
    data = _graphql_mutation(
        _UPDATE_LISTS_FOR_ITEM_MUTATION,
        {"input": {"itemId": repo_node_id, "listIds": unique_ids}},
    )
    payload = data.get("updateUserListsForItem") or {}
    return payload.get("lists") or []


@app.command(name="list")
def cmd_list(
    *,
    show_repos: Annotated[
        bool, Parameter(name=["--repos", "-r"], help="Show repos in each list")
    ] = False,
    no_sync: Annotated[
        bool,
        Parameter(
            name=["--no-sync"],
            help="Use local output/lists.toml instead of fetching live",
        ),
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """List all Star Lists for the authenticated user."""
    lists = common.load_or_fetch_lists(no_sync=no_sync)
    if as_json:
        print(json.dumps(lists, ensure_ascii=False, indent=2))
        return
    _print_lists(lists)
    if show_repos:
        print()
        for lst in lists:
            print(f"\n=== {lst['name']} ({lst.get('total_count', 0)}) ===")
            for r in lst.get("repos", []):
                lang = f" [{r.get('language')}]" if r.get("language") else ""
                desc = f" - {r.get('description')}" if r.get("description") else ""
                print(
                    f"  * {r['name_with_owner']} ({r.get('stargazers_count')}*){lang}{desc}"
                )


@app.command(name="show")
def cmd_show(
    identifier: Annotated[str, Parameter(help="List name, slug, or id to inspect")],
    *,
    language: Annotated[
        str | None,
        Parameter(name=["--language", "-l"], help="Filter repos by primary language"),
    ] = None,
    query: Annotated[
        str | None,
        Parameter(
            name=["--query", "-q"], help="Filter repos by keyword in name/description"
        ),
    ] = None,
    limit: Annotated[
        int | None, Parameter(name=["--limit", "-n"], help="Limit displayed repos")
    ] = None,
    no_sync: Annotated[
        bool,
        Parameter(
            name=["--no-sync"],
            help="Use local output/lists.toml instead of fetching live",
        ),
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Show details and repositories inside a single Star List."""
    lists = common.load_or_fetch_lists(no_sync=no_sync)
    lst = common.find_list_by_name_or_id(identifier, lists)
    if not lst:
        msg = f"List not found: {identifier}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    repos = list(lst.get("repos") or [])
    if language:
        lang_l = language.lower()
        repos = [r for r in repos if (r.get("language") or "").lower() == lang_l]
    if query:
        q_l = query.lower()
        repos = [
            r
            for r in repos
            if q_l in (r.get("name_with_owner") or "").lower()
            or q_l in (r.get("description") or "").lower()
        ]
    if limit is not None:
        repos = repos[:limit]

    if as_json:
        out = dict(lst)
        out["repos"] = repos
        out["filtered_count"] = len(repos)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    priv = " (private)" if lst.get("is_private") else ""
    print(f"=== {lst['name']} [slug={lst.get('slug')}, id={lst['id']}]{priv} ===")
    if lst.get("description"):
        print(f"Description: {lst['description']}")
    print(f"Total repos: {lst.get('total_count', 0)} (showing {len(repos)})\n")
    for r in repos:
        lang = f" [{r.get('language')}]" if r.get("language") else ""
        desc = f" - {r.get('description')}" if r.get("description") else ""
        print(f"  * {r['name_with_owner']} ({r.get('stargazers_count')}*){lang}{desc}")


@app.command(name="add")
def cmd_add(
    name: Annotated[str, Parameter(help="Display name for the new list")],
    *,
    description: Annotated[
        str | None,
        Parameter(name=["--description", "-d"], help="Optional description"),
    ] = None,
    private: Annotated[
        bool, Parameter(name=["--private", "-p"], help="Create a private list")
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Create a new Star List."""
    input_obj: dict[str, Any] = {"name": name}
    if description:
        input_obj["description"] = description
    if private:
        input_obj["isPrivate"] = True
    try:
        data = _graphql_mutation(_CREATE_LIST_MUTATION, {"input": input_obj})
        lst = data["createUserList"]["list"]
        logger.info(
            "Created list '{}' (slug={}, id={})", lst["name"], lst["slug"], lst["id"]
        )
        if as_json:
            print(json.dumps(lst, ensure_ascii=False, indent=2))
        else:
            print(f"Created list: {lst['name']} (slug={lst['slug']}, id={lst['id']})")
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-create sync failed: {}", e)
        sys.exit(EXIT_OK)
    except Exception as e:
        logger.error("Failed to create list: {}", e)
        if as_json:
            print(json.dumps({"ok": False, "errors": str(e)}, ensure_ascii=False))
        sys.exit(EXIT_FAILURE)


@app.command(name="edit")
def cmd_edit(
    identifier: Annotated[str, Parameter(help="List name, slug, or id to update")],
    *,
    name: Annotated[
        str | None,
        Parameter(name=["--name", "-n"], help="New display name for the list"),
    ] = None,
    description: Annotated[
        str | None,
        Parameter(name=["--description", "-d"], help="New description for the list"),
    ] = None,
    private: Annotated[
        bool | None,
        Parameter(
            name=["--private"],
            help="Set privacy (pass --private or --no-private)",
        ),
    ] = None,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Edit an existing Star List's name, description, or privacy."""
    if name is None and description is None and private is None:
        msg = (
            "Specify at least one of --name, --description, or --private/--no-private."
        )
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    lst = common.find_list_by_name_or_id(identifier)
    if not lst:
        msg = f"List not found: {identifier}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    input_obj: dict[str, Any] = {
        "listId": lst["id"],
        "name": name if name is not None else lst["name"],
        "description": (
            description if description is not None else (lst.get("description") or "")
        ),
        "isPrivate": (
            private if private is not None else bool(lst.get("is_private", False))
        ),
    }
    try:
        data = _graphql_mutation(_UPDATE_LIST_MUTATION, {"input": input_obj})
        updated = data["updateUserList"]["list"]
        logger.info(
            "Updated list '{}' (slug={}, id={})",
            updated["name"],
            updated["slug"],
            updated["id"],
        )
        if as_json:
            print(json.dumps(updated, ensure_ascii=False, indent=2))
        else:
            print(
                f"Updated list: {updated['name']} (slug={updated['slug']}, id={updated['id']})"
            )
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-edit sync failed: {}", e)
        sys.exit(EXIT_OK)
    except Exception as e:
        logger.error("Failed to update list: {}", e)
        if as_json:
            print(json.dumps({"ok": False, "errors": str(e)}, ensure_ascii=False))
        sys.exit(EXIT_FAILURE)


@app.command(name="remove")
def cmd_remove(
    identifier: Annotated[str, Parameter(help="List name, slug, or id to delete")],
    *,
    yes: Annotated[
        bool, Parameter(name=["--yes", "-y"], help="Skip confirmation prompt")
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Delete a Star List (does NOT unstar the repos in it)."""
    lst = common.find_list_by_name_or_id(identifier)
    if not lst:
        msg = f"List not found: {identifier}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    if not yes:
        print(
            f"About to delete list: {lst['name']} (slug={lst['slug']}, repos={lst.get('total_count', 0)})"
        )
        print("This only removes the list; starred repositories are NOT unstarred.")
        resp = input("Type the list NAME to confirm deletion: ").strip()
        if resp != lst["name"]:
            print("Aborted.")
            sys.exit(EXIT_INVALID)

    try:
        _graphql_mutation(_DELETE_LIST_MUTATION, {"input": {"listId": lst["id"]}})
        logger.info("Deleted list '{}'", lst["name"])
        if as_json:
            print(json.dumps({"ok": True, "deleted": lst["id"]}, ensure_ascii=False))
        else:
            print(f"Deleted list: {lst['name']} ({lst['id']})")
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-delete sync failed: {}", e)
        sys.exit(EXIT_OK)
    except Exception as e:
        logger.error("Failed to delete list: {}", e)
        if as_json:
            print(
                json.dumps(
                    {"ok": False, "errors": str(e)}, ensure_ascii=False, indent=2
                )
            )
        sys.exit(EXIT_FAILURE)


@app.command(name="add-repo")
def cmd_add_repo(
    identifier: Annotated[str, Parameter(help="List name, slug, or id")],
    repos: Annotated[list[str], Parameter(help="Repositories to add (OWNER/REPO)")],
    *,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Add one or more starred repositories to a Star List (preserving their other list memberships)."""
    all_lists = common.fetch_all_lists()
    lst = common.find_list_by_name_or_id(identifier, all_lists)
    if not lst:
        msg = f"List not found: {identifier}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    cached_node_ids = common.build_cached_node_id_map()

    results = []
    ok = 0
    fail = 0
    mutated = False
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            logger.error("{}", e)
            results.append({"repo": spec, "ok": False, "error": str(e)})
            fail += 1
            continue
        full_name = f"{owner}/{repo}"
        canon = full_name.lower()
        try:
            current_lists = repo_to_lists.get(canon, [])
            current_ids = [item["id"] for item in current_lists]

            if lst["id"] in current_ids:
                logger.info("{} is already in list '{}'", full_name, lst["name"])
                results.append(
                    {
                        "repo": full_name,
                        "ok": True,
                        "skipped": True,
                        "lists": [item["name"] for item in current_lists],
                    }
                )
                ok += 1
                continue

            repo_node_id = common.get_repo_node_id(full_name, cached_node_ids)
            new_ids = [*current_ids, lst["id"]]
            updated_lists = update_item_lists(repo_node_id, new_ids)
            repo_to_lists[canon] = [
                {
                    "id": u["id"],
                    "name": u.get("name") or "",
                    "slug": u.get("slug") or "",
                }
                for u in updated_lists
            ]
            logger.info("Added {} to list '{}'", full_name, lst["name"])
            results.append(
                {
                    "repo": full_name,
                    "ok": True,
                    "lists": [u.get("name") for u in updated_lists],
                }
            )
            mutated = True
            ok += 1
        except Exception as e:
            logger.error("Failed to add {} to list '{}': {}", full_name, lst["name"], e)
            results.append({"repo": full_name, "ok": False, "error": str(e)})
            fail += 1

    if mutated:
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-add sync failed: {}", e)

    if as_json:
        print(
            json.dumps(
                {
                    "ok": fail == 0,
                    "list": lst["name"],
                    "success": ok,
                    "failed": fail,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Added to '{lst['name']}': {ok} success, {fail} failed.")
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


@app.command(name="remove-repo")
def cmd_remove_repo(
    identifier: Annotated[str, Parameter(help="List name, slug, or id")],
    repos: Annotated[list[str], Parameter(help="Repositories to remove (OWNER/REPO)")],
    *,
    yes: Annotated[
        bool, Parameter(name=["--yes", "-y"], help="Skip confirmation prompt")
    ] = False,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Remove one or more repositories from a Star List (preserving their other list memberships; does NOT unstar them)."""
    all_lists = common.fetch_all_lists()
    lst = common.find_list_by_name_or_id(identifier, all_lists)
    if not lst:
        msg = f"List not found: {identifier}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    if not yes:
        print(f"About to remove {len(repos)} repo(s) from list '{lst['name']}':")
        for r in repos:
            print(f"  - {r}")
        print("Repositories are NOT unstarred, and other list memberships are kept.")
        resp = input("Type 'yes' to confirm: ").strip().lower()
        if resp != "yes":
            print("Aborted.")
            sys.exit(EXIT_INVALID)

    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    cached_node_ids = common.build_cached_node_id_map()

    results = []
    ok = 0
    fail = 0
    mutated = False
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            logger.error("{}", e)
            results.append({"repo": spec, "ok": False, "error": str(e)})
            fail += 1
            continue
        full_name = f"{owner}/{repo}"
        canon = full_name.lower()
        try:
            current_lists = repo_to_lists.get(canon, [])
            current_ids = [item["id"] for item in current_lists]

            if lst["id"] not in current_ids:
                logger.info("{} is not in list '{}'", full_name, lst["name"])
                results.append(
                    {
                        "repo": full_name,
                        "ok": True,
                        "skipped": True,
                        "lists": [item["name"] for item in current_lists],
                    }
                )
                ok += 1
                continue

            repo_node_id = common.get_repo_node_id(full_name, cached_node_ids)
            remaining_ids = [lid for lid in current_ids if lid != lst["id"]]
            updated_lists = update_item_lists(repo_node_id, remaining_ids)
            repo_to_lists[canon] = [
                {
                    "id": u["id"],
                    "name": u.get("name") or "",
                    "slug": u.get("slug") or "",
                }
                for u in updated_lists
            ]
            logger.info("Removed {} from list '{}'", full_name, lst["name"])
            results.append(
                {
                    "repo": full_name,
                    "ok": True,
                    "lists": [u.get("name") for u in updated_lists],
                }
            )
            mutated = True
            ok += 1
        except Exception as e:
            logger.error(
                "Failed to remove {} from list '{}': {}", full_name, lst["name"], e
            )
            results.append({"repo": full_name, "ok": False, "error": str(e)})
            fail += 1

    if mutated:
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-remove sync failed: {}", e)

    if as_json:
        print(
            json.dumps(
                {
                    "ok": fail == 0,
                    "list": lst["name"],
                    "success": ok,
                    "failed": fail,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Removed from '{lst['name']}': {ok} success, {fail} failed.")
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


@app.command(name="move-repo")
def cmd_move_repo(
    from_list: Annotated[str, Parameter(help="Source list name, slug, or id")],
    to_list: Annotated[str, Parameter(help="Target list name, slug, or id")],
    repos: Annotated[list[str], Parameter(help="Repositories to move (OWNER/REPO)")],
    *,
    as_json: Annotated[bool, Parameter(name=["--json"], help="Output as JSON")] = False,
):
    """Move one or more repositories from `from_list` to `to_list` in a single atomic update per repo."""
    all_lists = common.fetch_all_lists()
    src = common.find_list_by_name_or_id(from_list, all_lists)
    dst = common.find_list_by_name_or_id(to_list, all_lists)
    if not src or not dst:
        missing = from_list if not src else to_list
        msg = f"List not found: {missing}"
        logger.error(msg)
        if as_json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(EXIT_INVALID)

    repo_to_lists = common.build_repo_to_lists_map(all_lists)
    cached_node_ids = common.build_cached_node_id_map()

    results = []
    ok = 0
    fail = 0
    mutated = False
    for spec in repos:
        try:
            owner, repo = common.split_owner_repo(spec)
        except ValueError as e:
            logger.error("{}", e)
            results.append({"repo": spec, "ok": False, "error": str(e)})
            fail += 1
            continue
        full_name = f"{owner}/{repo}"
        canon = full_name.lower()
        try:
            current_lists = repo_to_lists.get(canon, [])
            current_ids = [item["id"] for item in current_lists]
            new_ids = [lid for lid in current_ids if lid != src["id"]]
            if dst["id"] not in new_ids:
                new_ids.append(dst["id"])

            repo_node_id = common.get_repo_node_id(full_name, cached_node_ids)
            updated_lists = update_item_lists(repo_node_id, new_ids)
            repo_to_lists[canon] = [
                {
                    "id": u["id"],
                    "name": u.get("name") or "",
                    "slug": u.get("slug") or "",
                }
                for u in updated_lists
            ]
            logger.info(
                "Moved {} from '{}' to '{}'", full_name, src["name"], dst["name"]
            )
            results.append(
                {
                    "repo": full_name,
                    "ok": True,
                    "lists": [u.get("name") for u in updated_lists],
                }
            )
            mutated = True
            ok += 1
        except Exception as e:
            logger.error(
                "Failed to move {} from '{}' to '{}': {}",
                full_name,
                src["name"],
                dst["name"],
                e,
            )
            results.append({"repo": full_name, "ok": False, "error": str(e)})
            fail += 1

    if mutated:
        try:
            common.sync_lists()
        except Exception as e:
            logger.warning("Post-move sync failed: {}", e)

    if as_json:
        print(
            json.dumps(
                {
                    "ok": fail == 0,
                    "from_list": src["name"],
                    "to_list": dst["name"],
                    "success": ok,
                    "failed": fail,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            f"Moved from '{src['name']}' to '{dst['name']}': {ok} success, {fail} failed."
        )
    sys.exit(EXIT_OK if fail == 0 else EXIT_FAILURE)


@app.command(name="sync")
def cmd_sync(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output summary as JSON")
    ] = False,
):
    """Fetch all Star Lists (and their repos) and write output/lists.toml."""
    data = common.sync_lists()
    if as_json:
        summary = {
            "generated_at": data["generated_at"],
            "total_lists": data["total_lists"],
            "total_repos_in_lists": data["total_repos_in_lists"],
            "output": str(common.LISTS_TOML),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"Synced {data['total_lists']} lists ({data['total_repos_in_lists']} repos in lists) -> {common.LISTS_TOML}"
        )


def main():
    app()


if __name__ == "__main__":
    main()
