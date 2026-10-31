# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "httpx>=0.28.1",
#     "msal>=1.31.0",
#     "rich>=13.0.0",
#     "python-dotenv>=1.0.0",
#     "pydantic>=2.0.0",
# ]
# ///

"""
Unified CLI entrypoint for Microsoft To-Do (mstd).
Mimics the Todoist CLI (td) design and command ergonomics.
"""

from __future__ import annotations

import datetime
import sys
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter
from rich.table import Table

# Add parent directory to path for relative imports when executed directly
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import auth, lists, steps, tasks
from scripts.client import TodoClient
from scripts.common import console, print_json

app = App(
    name="mstd",
    help="Microsoft To-Do CLI (mstd) - manage lists, tasks, and checklist items.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.0.0",
)

# Mount command families
app.command(tasks.app, name="task")
app.command(lists.app, name="list")
app.command(steps.app, name="step")
app.command(auth.app, name="auth")


# ================= Quick Daily Views (Todoist td-style) =================


@app.command(name="today")
def cmd_today(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output tasks as JSON")
    ] = False,
):
    """
    View tasks due today or overdue across all lists (Daily View).
    """
    client = TodoClient(as_json=as_json)
    all_tasks = client.get_all_tasks(status_filter="notCompleted")

    today_str = datetime.date.today().isoformat()

    # Filter tasks due today or overdue
    today_tasks = []
    for t in all_tasks:
        due = t.get("dueDateTime")
        if due and due.get("dateTime"):
            due_date = due["dateTime"].split("T")[0]
            if due_date <= today_str:
                today_tasks.append(t)

    if as_json:
        print_json(today_tasks)
        return

    if not today_tasks:
        console.print(
            f"[bold green]✨ All caught up! No tasks due today ({today_str}).[/bold green]"
        )
        return

    table = Table(title=f"📅 Today & Overdue Tasks ({today_str})", show_lines=False)
    table.add_column("Status", width=8, justify="center")
    table.add_column("Title", style="bold")
    table.add_column("List", style="cyan")
    table.add_column("Due Date", style="yellow")
    table.add_column("Priority", width=10, justify="center")
    table.add_column("ID", style="dim")

    for t in today_tasks:
        due_date = t.get("dueDateTime", {}).get("dateTime", "").split("T")[0]
        is_overdue = due_date < today_str
        due_colored = (
            f"[bold red]{due_date} (Overdue)[/bold red]"
            if is_overdue
            else f"[bold yellow]{due_date}[/bold yellow]"
        )
        prio = tasks._format_importance(t.get("importance"))

        table.add_row(
            "[bold blue][ ][/bold blue]",
            t.get("title", ""),
            t.get("_list_name", "-"),
            due_colored,
            prio,
            t.get("id", ""),
        )

    console.print(table)


@app.command(name="inbox")
def cmd_inbox(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output tasks as JSON")
    ] = False,
):
    """
    View active tasks in the default 'Tasks' (inbox) list.
    """
    client = TodoClient(as_json=as_json)
    default_list_id = client.resolve_list_id(None)
    inbox_tasks = client.get_tasks(default_list_id, status_filter="notCompleted")

    if as_json:
        print_json(inbox_tasks)
        return

    if not inbox_tasks:
        console.print("[bold green]✨ Default Tasks list is empty![/bold green]")
        return

    table = Table(title="📥 Default Tasks (Inbox)", show_lines=False)
    table.add_column("Status", width=8, justify="center")
    table.add_column("Title", style="bold")
    table.add_column("Due Date", style="yellow")
    table.add_column("Priority", width=10, justify="center")
    table.add_column("ID", style="dim")

    for t in inbox_tasks:
        due_str = tasks._format_due(t.get("dueDateTime"))
        prio = tasks._format_importance(t.get("importance"))
        table.add_row(
            "[bold blue][ ][/bold blue]",
            t.get("title", ""),
            due_str,
            prio,
            t.get("id", ""),
        )

    console.print(table)


@app.command(name="lists")
def cmd_lists(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output lists as JSON")
    ] = False,
):
    """
    Quick alias to view all task lists (same as `mstd list list`).
    """
    lists.list_lists(as_json=as_json)


@app.command(name="completed")
def cmd_completed(
    list_ref: Annotated[
        str | None, Parameter(name=["--list", "-l"], help="List name or ID filter")
    ] = None,
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output tasks as JSON")
    ] = False,
):
    """
    Quick alias to view recently completed tasks.
    """
    tasks.list_tasks(list_ref=list_ref, completed=True, as_json=as_json)


def main():
    app()


if __name__ == "__main__":
    main()
