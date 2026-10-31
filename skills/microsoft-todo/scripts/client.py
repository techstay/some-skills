"""
Microsoft Graph API Client for Microsoft To-Do.
"""

from __future__ import annotations

from typing import Any

import httpx

from .auth import get_access_token
from .common import GRAPH_API_BASE, print_error


class TodoClient:
    def __init__(self, access_token: str | None = None, as_json: bool = False):
        self.as_json = as_json
        self.access_token = access_token or get_access_token()
        if not self.access_token:
            print_error(
                "Not authenticated. Please run `mstd auth login` first.",
                as_json=self.as_json,
                code=2,
            )

        self.http = httpx.Client(
            base_url=GRAPH_API_BASE,
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    def _request(self, method: str, url: str, **kwargs) -> Any:
        try:
            resp = self.http.request(method, url, **kwargs)
            if resp.status_code == 204:
                return None
            if resp.status_code >= 400:
                try:
                    err_json = resp.json()
                    msg = err_json.get("error", {}).get("message") or resp.text
                except Exception:
                    msg = resp.text
                print_error(
                    f"API Error ({resp.status_code}): {msg}", as_json=self.as_json
                )
            return resp.json()
        except httpx.RequestError as e:
            print_error(f"Network error: {e}", as_json=self.as_json)

    # ================= List Operations =================

    def get_lists(self) -> list[dict[str, Any]]:
        """Get all task lists."""
        data = self._request("GET", "/me/todo/lists")
        return data.get("value", [])

    def get_list(self, list_id: str) -> dict[str, Any]:
        """Get a specific task list by ID."""
        return self._request("GET", f"/me/todo/lists/{list_id}")

    def create_list(self, display_name: str) -> dict[str, Any]:
        """Create a new task list."""
        return self._request(
            "POST", "/me/todo/lists", json={"displayName": display_name}
        )

    def update_list(self, list_id: str, display_name: str) -> dict[str, Any]:
        """Rename a task list."""
        return self._request(
            "PATCH", f"/me/todo/lists/{list_id}", json={"displayName": display_name}
        )

    def delete_list(self, list_id: str) -> None:
        """Delete a task list."""
        self._request("DELETE", f"/me/todo/lists/{list_id}")

    def resolve_list_id(self, list_ref: str | None = None) -> str:
        """
        Resolve a list reference (name, ID, or None for default) to a valid list ID.
        If list_ref is None, defaults to the 'Tasks' list or the first available list.
        """
        lists = self.get_lists()
        if not lists:
            print_error("No task lists found on your account.", as_json=self.as_json)

        if not list_ref:
            # Prefer default list (wellknownListName == 'defaultList' or displayName == 'Tasks')
            for l in lists:
                if (
                    l.get("wellknownListName") == "defaultList"
                    or l.get("displayName", "").lower() == "tasks"
                ):
                    return l["id"]
            return lists[0]["id"]

        # Check exact ID match first
        for l in lists:
            if l["id"] == list_ref:
                return l["id"]

        # Case-insensitive name match
        for l in lists:
            if l.get("displayName", "").lower() == list_ref.lower():
                return l["id"]

        # Substring name match
        matches = [
            l for l in lists if list_ref.lower() in l.get("displayName", "").lower()
        ]
        if len(matches) == 1:
            return matches[0]["id"]
        elif len(matches) > 1:
            candidates = ", ".join([f"'{m['displayName']}'" for m in matches])
            print_error(
                f"Ambiguous list reference '{list_ref}'. Matches: {candidates}",
                as_json=self.as_json,
            )

        print_error(f"Task list '{list_ref}' not found.", as_json=self.as_json)
        return ""

    # ================= Task Operations =================

    def get_tasks(
        self,
        list_id: str,
        status_filter: str | None = "notCompleted",
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Get tasks in a list.
        status_filter: 'all', 'completed', 'notCompleted'
        """
        params: dict[str, Any] = {}
        filters = []
        if status_filter == "completed":
            filters.append("status eq 'completed'")
        elif status_filter == "notCompleted":
            filters.append("status ne 'completed'")

        if filters:
            params["$filter"] = " and ".join(filters)

        data = self._request("GET", f"/me/todo/lists/{list_id}/tasks", params=params)
        tasks = data.get("value", [])

        if search:
            q = search.lower()
            tasks = [
                t
                for t in tasks
                if q in (t.get("title") or "").lower()
                or q in (t.get("body", {}).get("content") or "").lower()
            ]

        return tasks

    def get_all_tasks(
        self, status_filter: str | None = "notCompleted"
    ) -> list[dict[str, Any]]:
        """Fetch tasks across all lists."""
        lists = self.get_lists()
        all_tasks = []
        for l in lists:
            tasks = self.get_tasks(l["id"], status_filter=status_filter)
            for t in tasks:
                t["_list_name"] = l.get("displayName", "")
                t["_list_id"] = l["id"]
            all_tasks.extend(tasks)
        return all_tasks

    def get_task(self, list_id: str, task_id: str) -> dict[str, Any]:
        """Get task details."""
        return self._request("GET", f"/me/todo/lists/{list_id}/tasks/{task_id}")

    def find_task(
        self, task_id: str, list_ref: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        """
        Find task and its corresponding list ID. If list_ref is omitted, searches all lists.
        """
        if list_ref:
            lid = self.resolve_list_id(list_ref)
            return lid, self.get_task(lid, task_id)

        # Search across lists
        lists = self.get_lists()
        for l in lists:
            try:
                resp = self.http.get(f"/me/todo/lists/{l['id']}/tasks/{task_id}")
                if resp.status_code == 200:
                    return l["id"], resp.json()
            except Exception:
                continue

        print_error(f"Task with ID '{task_id}' not found.", as_json=self.as_json)
        return "", {}

    def create_task(
        self,
        list_id: str,
        title: str,
        due_date: str | None = None,
        importance: str | None = None,
        body: str | None = None,
        reminder_date: str | None = None,
        categories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a task in the given list."""
        payload: dict[str, Any] = {"title": title}

        if due_date:
            # Microsoft Graph expects {"dateTime": "YYYY-MM-DDT00:00:00", "timeZone": "UTC"}
            # Clean due_date if given as YYYY-MM-DD
            if "T" not in due_date:
                dt_str = f"{due_date}T00:00:00"
            else:
                dt_str = due_date
            payload["dueDateTime"] = {"dateTime": dt_str, "timeZone": "UTC"}

        if reminder_date:
            if "T" not in reminder_date:
                dt_str = f"{reminder_date}T09:00:00"
            else:
                dt_str = reminder_date
            payload["reminderDateTime"] = {"dateTime": dt_str, "timeZone": "UTC"}
            payload["isReminderOn"] = True

        if importance:
            norm_imp = importance.lower()
            if norm_imp in ("high", "p1"):
                payload["importance"] = "high"
            elif norm_imp in ("low", "p3", "p4"):
                payload["importance"] = "low"
            else:
                payload["importance"] = "normal"

        if body:
            payload["body"] = {"content": body, "contentType": "text"}

        if categories:
            payload["categories"] = categories

        return self._request("POST", f"/me/todo/lists/{list_id}/tasks", json=payload)

    def update_task(
        self, list_id: str, task_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        """Update fields of a task."""
        return self._request(
            "PATCH", f"/me/todo/lists/{list_id}/tasks/{task_id}", json=updates
        )

    def complete_task(self, list_id: str, task_id: str) -> dict[str, Any]:
        """Mark task as completed."""
        return self.update_task(list_id, task_id, {"status": "completed"})

    def uncomplete_task(self, list_id: str, task_id: str) -> dict[str, Any]:
        """Mark task as not completed."""
        return self.update_task(list_id, task_id, {"status": "notStarted"})

    def delete_task(self, list_id: str, task_id: str) -> None:
        """Delete task."""
        self._request("DELETE", f"/me/todo/lists/{list_id}/tasks/{task_id}")

    # ================= Step (Checklist Item) Operations =================

    def get_checklist_items(self, list_id: str, task_id: str) -> list[dict[str, Any]]:
        """Get checklist items (steps) for a task."""
        data = self._request(
            "GET", f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems"
        )
        return data.get("value", [])

    def create_checklist_item(
        self, list_id: str, task_id: str, display_name: str
    ) -> dict[str, Any]:
        """Add a step to a task."""
        return self._request(
            "POST",
            f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems",
            json={"displayName": display_name},
        )

    def update_checklist_item(
        self, list_id: str, task_id: str, item_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        """Update a checklist step."""
        return self._request(
            "PATCH",
            f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems/{item_id}",
            json=updates,
        )

    def delete_checklist_item(self, list_id: str, task_id: str, item_id: str) -> None:
        """Delete a checklist step."""
        self._request(
            "DELETE",
            f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems/{item_id}",
        )
