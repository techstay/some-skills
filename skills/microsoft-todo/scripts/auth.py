"""
Authentication module for Microsoft To-Do via MSAL Device Code Flow.
"""

from __future__ import annotations

from typing import Annotated

import msal
from cyclopts import App, Parameter

from .common import (
    AUTHORITY,
    CLIENT_ID,
    SCOPES,
    TOKEN_CACHE_FILE,
    console,
    err_console,
    print_error,
    print_json,
    print_success,
)

app = App(
    name="auth",
    help="Manage authentication with Microsoft To-Do (Device Code Flow).",
    help_flags=["-h", "--help"],
)


def _load_cache() -> msal.SerializableTokenCache:
    """Load serialized token cache from disk."""
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE_FILE.exists():
        try:
            cache.deserialize(TOKEN_CACHE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            err_console.print(
                f"[yellow]Warning: Failed to load token cache: {e}[/yellow]"
            )
    return cache


def _save_cache(cache: msal.SerializableTokenCache) -> None:
    """Save serialized token cache to disk."""
    if cache.has_state_changed:
        TOKEN_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_CACHE_FILE.write_text(cache.serialize(), encoding="utf-8")


def get_msal_app(
    client_id: str | None = None, tenant: str | None = None
) -> tuple[msal.PublicClientApplication, msal.SerializableTokenCache]:
    """Create MSAL PublicClientApplication with persistent cache."""
    cid = client_id or CLIENT_ID
    auth_url = f"https://login.microsoftonline.com/{tenant}" if tenant else AUTHORITY
    cache = _load_cache()
    msal_app = msal.PublicClientApplication(
        client_id=cid,
        authority=auth_url,
        token_cache=cache,
    )
    return msal_app, cache


def get_access_token(client_id: str | None = None) -> str | None:
    """
    Acquire access token silently. Returns token string or None if unauthenticated.
    """
    msal_app, cache = get_msal_app(client_id)
    accounts = msal_app.get_accounts()
    if not accounts:
        return None

    # Try acquiring token silently from cache (MSAL handles refresh token automatically)
    result = msal_app.acquire_token_silent(SCOPES, account=accounts[0])
    if result and "access_token" in result:
        _save_cache(cache)
        return result["access_token"]
    return None


@app.command(name="login")
def auth_login(
    *,
    client_id: Annotated[
        str | None,
        Parameter(
            name=["--client-id", "-c"], help="Azure Application (client) ID override"
        ),
    ] = None,
    tenant: Annotated[
        str | None,
        Parameter(
            name=["--tenant"],
            help="Azure tenant: 'consumers' (personal accounts), 'organizations' (work), or 'common'",
        ),
    ] = None,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Authenticate with Microsoft account using Device Code Flow.
    """
    cid = client_id or CLIENT_ID
    msal_app, cache = get_msal_app(cid, tenant=tenant)

    # Check if already authenticated
    accounts = msal_app.get_accounts()
    if accounts:
        token = msal_app.acquire_token_silent(SCOPES, account=accounts[0])
        if token and "access_token" in token:
            _save_cache(cache)
            account_name = (
                accounts[0].get("username") or accounts[0].get("name") or "User"
            )
            if as_json:
                print_json(
                    {
                        "success": True,
                        "status": "already_logged_in",
                        "account": account_name,
                        "client_id": cid,
                    }
                )
            else:
                console.print(
                    f"[bold green]Already authenticated as:[/bold green] {account_name}"
                )
            return

    # Initiate Device Code Flow
    flow = msal_app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        error_desc = (
            flow.get("error_description")
            or flow.get("error")
            or "Failed to initiate device code flow"
        )
        print_error(f"Device code flow error: {error_desc}", as_json=as_json)

    if as_json:
        # Emit code details for machine clients
        print_json(
            {
                "action_required": True,
                "verification_uri": flow["verification_uri"],
                "user_code": flow["user_code"],
                "message": flow["message"],
                "expires_in": flow.get("expires_in", 900),
            }
        )
    else:
        console.rule("[bold cyan]Microsoft Authentication Required[/bold cyan]")
        console.print(f"[bold yellow]{flow['message']}[/bold yellow]\n")
        console.print(
            f"🔗 [bold]URL:[/bold]       [link={flow['verification_uri']}]{flow['verification_uri']}[/link]"
        )
        console.print(
            f"🔑 [bold]Code:[/bold]      [bold green]{flow['user_code']}[/bold green]\n"
        )
        console.print("[dim]Waiting for browser authentication to complete...[/dim]")

    # Block until completed or timed out
    result = msal_app.acquire_token_by_device_flow(flow)
    if "access_token" in result:
        _save_cache(cache)
        account = result.get("id_token_claims", {}).get("preferred_username") or "User"
        print_success(
            f"Successfully authenticated as {account}",
            as_json=as_json,
            extra={"account": account},
        )
    else:
        err = (
            result.get("error_description")
            or result.get("error")
            or "Authentication failed"
        )
        print_error(f"Login failed: {err}", as_json=as_json)


@app.command(name="status")
def auth_status(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output status as JSON")
    ] = False,
):
    """
    Check current authentication status.
    """
    msal_app, _cache = get_msal_app()
    accounts = msal_app.get_accounts()

    if not accounts:
        if as_json:
            print_json(
                {"authenticated": False, "account": None, "message": "Not logged in"}
            )
        else:
            console.print(
                "[yellow]Status:[/yellow] Not authenticated. Run `mstd auth login` to sign in."
            )
        return

    # Check token validity
    token = msal_app.acquire_token_silent(SCOPES, account=accounts[0])
    is_valid = bool(token and "access_token" in token)
    account_info = {
        "username": accounts[0].get("username"),
        "name": accounts[0].get("name"),
        "home_account_id": accounts[0].get("home_account_id"),
        "environment": accounts[0].get("environment"),
    }

    if as_json:
        print_json(
            {
                "authenticated": is_valid,
                "account": account_info,
                "cache_file": str(TOKEN_CACHE_FILE),
                "client_id": CLIENT_ID,
            }
        )
    else:
        console.rule("[bold cyan]Authentication Status[/bold cyan]")
        if is_valid:
            console.print("[bold green]Status:[/bold green] Authenticated")
            console.print(
                f"👤 [bold]Account:[/bold]  {account_info['username'] or account_info['name']}"
            )
            console.print(f"📂 [bold]Cache:[/bold]    {TOKEN_CACHE_FILE}")
            console.print(f"🆔 [bold]Client ID:[/bold] {CLIENT_ID}")
        else:
            console.print(
                "[bold red]Status:[/bold red] Token expired or invalid. Please re-authenticate via `mstd auth login`."
            )


@app.command(name="logout")
def auth_logout(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output result as JSON")
    ] = False,
):
    """
    Log out and remove cached credentials.
    """
    msal_app, cache = get_msal_app()
    accounts = msal_app.get_accounts()
    for acc in accounts:
        msal_app.remove_account(acc)
    _save_cache(cache)

    if TOKEN_CACHE_FILE.exists():
        try:
            TOKEN_CACHE_FILE.unlink()
        except Exception as e:
            err_console.print(
                f"[yellow]Warning: Could not remove cache file: {e}[/yellow]"
            )

    print_success("Successfully logged out and cleared token cache.", as_json=as_json)
