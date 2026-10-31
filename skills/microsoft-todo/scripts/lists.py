"""
List management commands for Microsoft To-Do.
"""

from __future__ import annotations

from typing import Annotated

from cyclopts import App, Parameter
from rich.table import Table

from .client import TodoClient
from .common import console, print_error, print_json, print_success

app = App(
    name="list",
    help="Manage Microsoft To-Do task lists.",
    help_flags=["-h", "--help"],
)


@app.command(name="list")
def list_lists(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output lists as JSON")
    ] = False,
):
    """
    List all task lists in your Microsoft To-Do account.
    """
    client = TodoClient(as_json=as_json)
    lists = client.get_lists()

    if as_json:
        print_json(lists)
        return

    if not lists:
        console.print("[dim]No task lists found.[/dim]")
        return

    table = Table(title="📋 Microsoft To-Do Lists", show_lines=False)
    table.add_column("List Name", style="bold cyan")
    table.add_column("Type", style="dim")
    table.add_column("Shared", style="magenta")
    table.add_column("ID", style="dim")

    for l in lists:
        list_type = l.get("wellknownListName") or "custom"
        is_shared = "Yes" if l.get("isShared") else "No"
        table.add_row(l.get("displayName", ""), list_type, is_shared, l.get("id", ""))

    console.print(table)


@app.command(name="view")
def view_list(
    list_ref: Annotated[str, Parameter(help="List name or ID")],
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output list details as JSON")
    ] = False,
):
    """
    View details of a specific task list.
    """
    client = TodoClient(as_json=as_json)
    list_id = client.resolve_list_id(list_ref)
    data = client.get_list(list_id)

    if as_json:
        print_json(data)
        return

    console.rule(f"[bold cyan]List: {data.get('displayName')}[/bold cyan]")
    console.print(f"📌 [bold]Name:[/bold]        {data.get('displayName')}")
    console.print(f"🆔 [bold]ID:[/bold]          {data.get('id')}")
    console.print(
        f"🏷️ [bold]Type:[/bold]        {data.get('wellknownListName') or 'custom'}"
    )
    console.print(
        f"👥 [bold]Shared:[/bold]      {'Yes' if data.get('isShared') else 'No'}"
    )


@app.command(name="create")
def create_list(
    name: Annotated[str, Parameter(help="Name of the new task list")],
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output created list as JSON")
    ] = False,
):
    """
    Create a new task list.
    """
    client = TodoClient(as_json=as_json)
    created = client.create_list(name)
    print_success(
        f"Created list '{created.get('displayName')}' (ID: {created.get('id')})",
        as_json=as_json,
        extra={"list": created},
    )


@app.command(name="update")
def update_list(
    list_ref: Annotated[str, Parameter(help="List name or ID to update")],
    name: Annotated[
        str, Parameter(name=["--name", "-n"], help="New name for the list")
    ],
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output updated list as JSON")
    ] = False,
):
    """
    Rename an existing task list.
    """
    client = TodoClient(as_json=as_json)
    list_id = client.resolve_list_id(list_ref)
    updated = client.update_list(list_id, name)
    print_success(
        f"Renamed list to '{updated.get('displayName')}'",
        as_json=as_json,
        extra={"list": updated},
    )


@app.command(name="delete")
def delete_list(
    list_ref: Annotated[str, Parameter(help="List name or ID to delete")],
    *,
    yes: Annotated[
        bool, Parameter(name=["--yes", "-y"], help="Confirm deletion without prompt")
    ] = False,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Delete a task list. Requires --yes to confirm.
    """
    if not yes:
        print_error(
            "Deleting a list is destructive. Pass '--yes' or '-y' to confirm.",
            as_json=as_json,
        )

    client = TodoClient(as_json=as_json)
    list_id = client.resolve_list_id(list_ref)
    client.delete_list(list_id)
    print_success(f"Deleted list '{list_ref}' (ID: {list_id})", as_json=as_json)
