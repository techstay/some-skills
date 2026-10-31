"""
Task management commands for Microsoft To-Do.
"""

from __future__ import annotations

from typing import Annotated

from cyclopts import App, Parameter
from rich.table import Table

from .client import TodoClient
from .common import console, print_error, print_json, print_success

app = App(
    name="task",
    help="Manage Microsoft To-Do tasks.",
    help_flags=["-h", "--help"],
)


def _format_importance(importance: str | None) -> str:
    imp = (importance or "normal").lower()
    if imp == "high":
        return "[bold red]HIGH[/bold red]"
    elif imp == "low":
        return "[dim]LOW[/dim]"
    return "NORMAL"


def _format_due(due_obj: dict | None) -> str:
    if not due_obj or not due_obj.get("dateTime"):
        return "-"
    # Usually "YYYY-MM-DDT00:00:00.0000000"
    raw = due_obj["dateTime"]
    return raw.split("T")[0]


@app.command(name="list")
def list_tasks(
    list_ref: Annotated[
        str | None,
        Parameter(name=["--list", "-l"], help="List name or ID to filter by"),
    ] = None,
    *,
    completed: Annotated[
        bool, Parameter(name=["--completed", "-c"], help="Show only completed tasks")
    ] = False,
    show_all: Annotated[
        bool,
        Parameter(name=["--all", "-a"], help="Show both completed and active tasks"),
    ] = False,
    search: Annotated[
        str | None,
        Parameter(name=["--search", "-s"], help="Filter tasks matching search query"),
    ] = None,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output tasks as JSON")
    ] = False,
):
    """
    List tasks in a specific list, or across all lists.
    """
    client = TodoClient(as_json=as_json)

    if show_all:
        status_filter = "all"
    elif completed:
        status_filter = "completed"
    else:
        status_filter = "notCompleted"

    if list_ref:
        list_id = client.resolve_list_id(list_ref)
        tasks = client.get_tasks(list_id, status_filter=status_filter, search=search)
        title = f"📝 Tasks in '{list_ref}'"
    else:
        # Cross-list overview
        tasks = client.get_all_tasks(status_filter=status_filter)
        if search:
            q = search.lower()
            tasks = [
                t
                for t in tasks
                if q in (t.get("title") or "").lower()
                or q in (t.get("body", {}).get("content") or "").lower()
            ]
        title = "📝 All Tasks"

    if as_json:
        print_json(tasks)
        return

    if not tasks:
        console.print(f"[dim]No matching tasks found ({status_filter}).[/dim]")
        return

    table = Table(title=title, show_lines=False)
    table.add_column("Status", width=8, justify="center")
    table.add_column("Title", style="bold")
    table.add_column("List", style="cyan")
    table.add_column("Due Date", style="yellow")
    table.add_column("Priority", width=10, justify="center")
    table.add_column("ID", style="dim")

    for t in tasks:
        is_done = t.get("status") == "completed"
        status_str = (
            "[bold green][✓][/bold green]" if is_done else "[bold blue][ ][/bold blue]"
        )
        task_title = (
            f"[strike]{t.get('title')}[/strike]" if is_done else t.get("title", "")
        )
        list_name = t.get("_list_name") or list_ref or "-"
        due_str = _format_due(t.get("dueDateTime"))
        prio_str = _format_importance(t.get("importance"))

        table.add_row(
            status_str, task_title, list_name, due_str, prio_str, t.get("id", "")
        )

    console.print(table)


@app.command(name="view")
def view_task(
    task_id: Annotated[str, Parameter(help="Task ID to view")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output task details as JSON")
    ] = False,
):
    """
    View complete details of a specific task including subtasks/checklist items.
    """
    client = TodoClient(as_json=as_json)
    list_id, task = client.find_task(task_id, list_ref)
    steps = client.get_checklist_items(list_id, task_id)
    task["checklistItems"] = steps

    if as_json:
        print_json(task)
        return

    is_done = task.get("status") == "completed"
    status_icon = "✅ Completed" if is_done else "⏳ Active"

    console.rule(f"[bold cyan]Task: {task.get('title')}[/bold cyan]")
    console.print(f"📌 [bold]Title:[/bold]       {task.get('title')}")
    console.print(f"🆔 [bold]ID:[/bold]          {task.get('id')}")
    console.print(f"📂 [bold]List ID:[/bold]     {list_id}")
    console.print(f"🚦 [bold]Status:[/bold]      {status_icon}")
    console.print(
        f"⚡ [bold]Priority:[/bold]    {_format_importance(task.get('importance'))}"
    )
    console.print(
        f"📅 [bold]Due Date:[/bold]    {_format_due(task.get('dueDateTime'))}"
    )
    if task.get("isReminderOn"):
        console.print(
            f"⏰ [bold]Reminder:[/bold]    {_format_due(task.get('reminderDateTime'))}"
        )

    body_content = task.get("body", {}).get("content")
    if body_content:
        console.print(f"\n📝 [bold]Notes:[/bold]\n{body_content}")

    if steps:
        console.print("\n📋 [bold]Checklist / Steps:[/bold]")
        for s in steps:
            s_done = s.get("isChecked", False)
            s_icon = "[green][✓][/green]" if s_done else "[blue][ ][/blue]"
            console.print(
                f"  {s_icon} {s.get('displayName')} [dim]({s.get('id')})[/dim]"
            )


@app.command(name="add")
def add_task(
    title: Annotated[str, Parameter(help="Title of the task")],
    list_ref: Annotated[
        str | None,
        Parameter(
            name=["--list", "-l"],
            help="Target list name or ID (defaults to default Tasks list)",
        ),
    ] = None,
    *,
    due: Annotated[
        str | None,
        Parameter(name=["--due", "-d"], help="Due date (format: YYYY-MM-DD)"),
    ] = None,
    importance: Annotated[
        str | None,
        Parameter(
            name=["--importance", "-i"],
            help="Priority: high, normal, low (or p1, p2, p3)",
        ),
    ] = None,
    body: Annotated[
        str | None, Parameter(name=["--body", "-b"], help="Task notes or description")
    ] = None,
    reminder: Annotated[
        str | None,
        Parameter(
            name=["--reminder", "-r"],
            help="Reminder date (format: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)",
        ),
    ] = None,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output created task as JSON")
    ] = False,
):
    """
    Create a new task.
    """
    client = TodoClient(as_json=as_json)
    list_id = client.resolve_list_id(list_ref)
    created = client.create_task(
        list_id=list_id,
        title=title,
        due_date=due,
        importance=importance,
        body=body,
        reminder_date=reminder,
    )
    print_success(
        f"Created task '{created.get('title')}' (ID: {created.get('id')})",
        as_json=as_json,
        extra={"task": created},
    )


@app.command(name="update")
def update_task(
    task_id: Annotated[str, Parameter(help="Task ID to update")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    title: Annotated[
        str | None, Parameter(name=["--title", "-t"], help="New title for the task")
    ] = None,
    due: Annotated[
        str | None, Parameter(name=["--due", "-d"], help="New due date (YYYY-MM-DD)")
    ] = None,
    importance: Annotated[
        str | None,
        Parameter(name=["--importance", "-i"], help="New priority (high, normal, low)"),
    ] = None,
    body: Annotated[
        str | None, Parameter(name=["--body", "-b"], help="New notes / description")
    ] = None,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output updated task as JSON")
    ] = False,
):
    """
    Update fields of an existing task.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)

    updates: dict = {}
    if title:
        updates["title"] = title
    if due:
        dt_str = due if "T" in due else f"{due}T00:00:00"
        updates["dueDateTime"] = {"dateTime": dt_str, "timeZone": "UTC"}
    if importance:
        norm_imp = importance.lower()
        if norm_imp in ("high", "p1"):
            updates["importance"] = "high"
        elif norm_imp in ("low", "p3", "p4"):
            updates["importance"] = "low"
        else:
            updates["importance"] = "normal"
    if body is not None:
        updates["body"] = {"content": body, "contentType": "text"}

    if not updates:
        print_error(
            "No update fields provided. Use --title, --due, --importance, or --body.",
            as_json=as_json,
        )

    updated = client.update_task(list_id, task_id, updates)
    print_success(
        f"Updated task '{updated.get('title')}'",
        as_json=as_json,
        extra={"task": updated},
    )


@app.command(name="complete")
def complete_task(
    task_id: Annotated[str, Parameter(help="Task ID to mark complete")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Mark a task as completed.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    updated = client.complete_task(list_id, task_id)
    print_success(
        f"Completed task: {updated.get('title')}",
        as_json=as_json,
        extra={"task": updated},
    )


@app.command(name="uncomplete")
def uncomplete_task(
    task_id: Annotated[str, Parameter(help="Task ID to reopen/uncomplete")],
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID (optional)")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Reopen / uncomplete a task.
    """
    client = TodoClient(as_json=as_json)
    list_id, _ = client.find_task(task_id, list_ref)
    updated = client.uncomplete_task(list_id, task_id)
    print_success(
        f"Reopened task: {updated.get('title')}",
        as_json=as_json,
        extra={"task": updated},
    )


@app.command(name="delete")
def delete_task(
    task_id: Annotated[str, Parameter(help="Task ID to delete")],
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
    Delete a task. Requires --yes to confirm.
    """
    if not yes:
        print_error(
            "Deleting a task is destructive. Pass '--yes' or '-y' to confirm.",
            as_json=as_json,
        )

    client = TodoClient(as_json=as_json)
    list_id, task = client.find_task(task_id, list_ref)
    client.delete_task(list_id, task_id)
    print_success(
        f"Deleted task '{task.get('title')}' (ID: {task_id})", as_json=as_json
    )
