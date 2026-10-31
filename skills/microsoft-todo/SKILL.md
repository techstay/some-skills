---
name: microsoft-todo
description: "Manage Microsoft To-Do task lists, tasks, and checklist items via the `mstd` CLI tool. Inspired by Todoist CLI (td) ergonomics and based on the Microsoft Graph API. Use when the user wants to view, add, update, complete, or organize Microsoft To-Do items, lists, or steps, or when the agent needs task tracking integration."
compatibility: "Requires Python >=3.12 and uv. Authenticates with Microsoft Graph API via MSAL Device Code Flow."
license: MIT
version: "1.0.0"
metadata:
  author: techstay
---

# Microsoft To-Do CLI (`mstd`)

Manage Microsoft To-Do tasks, lists, and checklist items directly from the command line using the `mstd` CLI tool. Based on the Microsoft Graph API and inspired by the ergonomic design of Todoist CLI (`td`).

## Core Patterns

- Run `mstd --help` or `mstd <command> --help` to inspect available flags and usage examples.
- All mutating and query commands accept `--json` for structured, machine-readable output suitable for AI agent parsing.
- Lists can be referenced by either display name (case-insensitive, e.g. `--list "Work"`) or by exact Microsoft Graph List ID.
- Omitting `--list` in task creation defaults to the standard "Tasks" list (inbox).
- Tasks accept due dates formatted as `YYYY-MM-DD`.
- Importance accepts `high` (`p1`), `normal` (`p2`), or `low` (`p3`/`p4`).
- Destructive commands (`delete`) require `--yes` / `-y` to confirm execution.

## Quick Reference

Execute commands either directly via `uv run` from the skill root or through the installed `mstd` binary:

```bash
# From workspace / skill directory:
cd skills/microsoft-todo

# 1. Authentication
uv run mstd auth status                          # Check current login status
uv run mstd auth login                           # Sign in via browser device code flow
uv run mstd auth logout                          # Clear local token cache

# 2. Daily Views (Todoist td-style)
uv run mstd today                                # View tasks due today or overdue
uv run mstd inbox                                # View active tasks in default 'Tasks' list
uv run mstd lists                                # Quick overview of all task lists
uv run mstd completed                            # View recently completed tasks

# 3. Tasks Lifecycle
uv run mstd task list                            # List all active tasks across lists
uv run mstd task list --list "Work"              # List active tasks in "Work"
uv run mstd task list --completed                # List completed tasks
uv run mstd task list --all                      # List all tasks (active & completed)
uv run mstd task list --search "review"          # Search tasks matching keyword
uv run mstd task view <task-id>                  # View full task details & checklist
uv run mstd task add "Finish quarterly report"   # Add task to default list
uv run mstd task add "Buy milk" --list "Personal" --due 2026-09-30 --importance high
uv run mstd task update <task-id> --due 2026-10-01 --importance high
uv run mstd task complete <task-id>              # Mark task completed
uv run mstd task uncomplete <task-id>            # Reopen task
uv run mstd task delete <task-id> --yes          # Delete task

# 4. List / Project Management
uv run mstd list list                            # List all lists
uv run mstd list view "Work"                     # Inspect list metadata
uv run mstd list create "Project Alpha"          # Create a new list
uv run mstd list update "Project Alpha" --name "Project Beta"
uv run mstd list delete "Project Beta" --yes     # Delete list

# 5. Checklist Items / Steps (Subtasks)
uv run mstd step list <task-id>                  # List checklist steps of a task
uv run mstd step add <task-id> "Draft outline"   # Add checklist step
uv run mstd step complete <task-id> <step-id>    # Complete step
uv run mstd step uncomplete <task-id> <step-id>  # Reopen step
uv run mstd step delete <task-id> <step-id> --yes
```

## Authentication

Authentication is handled through **MSAL (Microsoft Authentication Library) Device Code Flow**.

1. Run `uv run mstd auth login`.
2. The CLI will display:
   ```text
   To sign in, use a web browser to open the page https://microsoft.com/devicelogin and enter the code XXXXXXXX to authenticate.
   ```
3. Open the URL in any browser, enter the 8-character code, and grant access to Microsoft To-Do.
4. Tokens are securely persisted in `~/.config/mstd/token_cache.bin` and refreshed automatically upon expiry.

### Custom Azure Client ID

By default, `mstd` uses a shared public client ID configured for Microsoft Graph. If you prefer to use your own registered Azure AD application:

1. Register an application in [Azure Portal](https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade).
2. Set supported account types to "Accounts in any organizational directory and personal Microsoft accounts".
3. Under **API permissions**, add delegated permissions for Microsoft Graph:
   - `Tasks.ReadWrite`
   - `Tasks.ReadWrite.Shared`
   - `User.Read`
4. Under **Authentication**, set "Allow public client flows" to Yes.
5. Provide your Client ID via:
   - Command flag: `mstd auth login --client-id <YOUR_CLIENT_ID>`
   - Environment variable: `AZURE_CLIENT_ID=<YOUR_CLIENT_ID>` or `MSTD_CLIENT_ID=<YOUR_CLIENT_ID>` in `.env`.

## Machine Output (`--json`)

Every read and write command supports `--json`. AI agents should always pass `--json` to receive structured, clean JSON responses without ANSI color codes or formatting characters.

Example:
```bash
uv run mstd task list --list "Work" --json
```

Output:
```json
[
  {
    "id": "AAMkAD...",
    "title": "Review PR #42",
    "status": "notStarted",
    "importance": "high",
    "dueDateTime": {
      "dateTime": "2026-09-25T00:00:00.0000000",
      "timeZone": "UTC"
    },
    "body": {
      "content": "Check unit test coverage",
      "contentType": "text"
    }
  }
]
```

## AI Agent Integration Guidelines

1. **Check Status First**: Before performing mutating operations, run `mstd auth status --json` to verify that the user is authenticated. If `authenticated: false`, notify the user to run `mstd auth login`.
2. **List Resolution**: You do not need to look up IDs beforehand. You can pass user-friendly names such as `--list "Work"` or `--list "Groceries"` directly to `--list`.
3. **Graceful Error Handling**: If an operation fails due to network or missing IDs, `mstd` returns a structured JSON payload `{"error": "...", "code": 1}` when `--json` is supplied.
