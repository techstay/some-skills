"""
Step / Checklist item management commands for Microsoft To-Do.
"""

from __future__ import annotations

from typing import Annotated

from cyclopts import App, Parameter
from rich.table import Table

from .client import TodoClient
from .common import console, print_error, print_json, print_success

app = App(
    name="step",
    help="Manage checklist items (steps/subtasks) within a Microsoft To-Do task.",
    help_flags=["-h", "--help"],
)


@app.command(name="list")
def list_steps(
    task_id: Annotated[str, Parameter(help="Task ID to inspect")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output steps as JSON")
    ] = False,
):
    """
    List all checklist items/steps for a task.
    """
    client = TodoClient(as_json=as_json)
    list_id, task = client.find_task(task_id, list_ref)
    steps = client.get_checklist_items(list_id, task_id)

    if as_json:
        print_json(steps)
        return

    if not steps:
        console.print(
            f"[dim]No checklist steps found for task '{task.get('title')}'.[/dim]"
        )
        return

    table = Table(title=f"📋 Steps for: {task.get('title')}", show_lines=False)
    table.add_column("Status", width=8, justify="center")
    table.add_column("Step Title", style="bold")
    table.add_column("Step ID", style="dim")

    for s in steps:
        is_done = s.get("isChecked", False)
        status_str = (
            "[bold green][✓][/bold green]" if is_done else "[bold blue][ ][/bold blue]"
        )
        title = (
            f"[strike]{s.get('displayName')}[/strike]"
            if is_done
            else s.get("displayName", "")
        )
        table.add_row(status_str, title, s.get("id", ""))

    console.print(table)


@app.command(name="add")
def add_step(
    task_id: Annotated[str, Parameter(help="Task ID to add step to")],
    title: Annotated[str, Parameter(help="Title / description of the step")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output created step as JSON")
    ] = False,
):
    """
    Add a new checklist step to a task.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    created = client.create_checklist_item(list_id, task_id, title)
    print_success(
        f"Added step '{created.get('displayName')}' (ID: {created.get('id')})",
        as_json=as_json,
        extra={"step": created},
    )


@app.command(name="complete")
def complete_step(
    task_id: Annotated[str, Parameter(help="Task ID")],
    step_id: Annotated[str, Parameter(help="Step ID to complete")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Mark a checklist step as completed.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    updated = client.update_checklist_item(
        list_id, task_id, step_id, {"isChecked": True}
    )
    print_success(
        f"Completed step: {updated.get('displayName')}",
        as_json=as_json,
        extra={"step": updated},
    )


@app.command(name="uncomplete")
def uncomplete_step(
    task_id: Annotated[str, Parameter(help="Task ID")],
    step_id: Annotated[str, Parameter(help="Step ID to reopen")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Reopen / uncomplete a checklist step.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    updated = client.update_checklist_item(
        list_id, task_id, step_id, {"isChecked": False}
    )
    print_success(
        f"Reopened step: {updated.get('displayName')}",
        as_json=as_json,
        extra={"step": updated},
    )


@app.command(name="delete")
def delete_step(
    task_id: Annotated[str, Parameter(help="Task ID")],
    step_id: Annotated[str, Parameter(help="Step ID to delete")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    yes: Annotated[
        bool, Parameter(name=["--yes", "-y"], help="Confirm deletion without prompt")
    ] = False,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Delete a checklist step. Requires --yes to confirm.
    """
    if not yes:
        print_error(
            "Deleting a step is destructive. Pass '--yes' or '-y' to confirm.",
            as_json=as_json,
        )

    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    client.delete_checklist_item(list_id, task_id, step_id)
    print_success(f"Deleted step (ID: {step_id})", as_json=as_json)
