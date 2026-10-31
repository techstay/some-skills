"""
Authentication Manager for Toutiao Publisher
Handles Toutiao login, session verification, and persistent browser state.
"""

import contextlib
import json as json_lib
import shutil
import sys
import time
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from cyclopts import App, Parameter
from patchright.sync_api import BrowserContext, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))

from browser_utils import BrowserFactory
from config import (
    DATA_DIR,
    LOGIN_URL,
    PROFILE_URL,
)

AUTH_COOKIE_DOMAINS = ("toutiao.com", "bytedance.com", "snssdk.com")
AUTH_PROBE_INTERVAL_SECONDS = 3
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID_STATE = 2


def ensure_private_directory(path: Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.chmod(0o700)
    except Exception:
        pass
    return path


def ensure_private_file(path: Path) -> Path:
    path = Path(path)
    if path.exists():
        try:
            path.chmod(0o600)
        except Exception:
            pass
    return path


def is_login_url(url: str) -> bool:
    """Return whether Toutiao redirected the browser to an authentication page."""
    normalized = (url or "").lower()
    return "auth/page/login" in normalized or "sso.toutiao.com" in normalized


def is_authenticated_url(url: str) -> bool:
    """Return whether a URL belongs to the authenticated creator console."""
    if not url or is_login_url(url):
        return False
    parsed = urlparse(url)
    return parsed.hostname == "mp.toutiao.com" and parsed.path.startswith("/profile_v4")


class AuthManager:
    """Manages authentication and browser storage state for Toutiao."""

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
        self.browser_state_dir = self.data_dir / "browser_state"
        self.browser_profile_dir = self.browser_state_dir / "browser_profile"
        self.state_file = self.browser_state_dir / "state.json"
        self.auth_info_file = self.data_dir / "auth_info.json"
        self.last_status = "unknown"

        ensure_private_directory(self.data_dir)
        ensure_private_directory(self.browser_state_dir)
        ensure_private_directory(self.browser_profile_dir)
        ensure_private_file(self.state_file)
        ensure_private_file(self.auth_info_file)

    def is_authenticated(self) -> bool:
        """Check whether reusable Toutiao cookies exist in storage state."""
        if not self.state_file.exists():
            return False

        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                state = json_lib.load(f)
        except Exception:
            return False

        cookies = state.get("cookies", [])
        has_toutiao_cookie = any(
            cookie.get("value")
            and any(
                domain in cookie.get("domain", "").lower()
                for domain in AUTH_COOKIE_DOMAINS
            )
            for cookie in cookies
        )
        return has_toutiao_cookie

    def get_auth_info(self) -> dict[str, Any]:
        """Get authentication metadata and state age."""
        info = {
            "authenticated": self.is_authenticated(),
            "state_file": str(self.state_file),
            "state_exists": self.state_file.exists(),
        }

        if self.auth_info_file.exists():
            try:
                with open(self.auth_info_file, "r", encoding="utf-8") as f:
                    saved_info = json_lib.load(f)
                    info.update(saved_info)
            except Exception:
                pass

        if info["state_exists"]:
            age_hours = (time.time() - self.state_file.stat().st_mtime) / 3600
            info["state_age_hours"] = age_hours

        return info

    def setup_auth(
        self,
        headless: bool = False,
        timeout_minutes: float = 10.0,
        cdp_url: str | None = None,
    ) -> bool:
        """Perform interactive QR code / login setup."""
        print("🔐 Starting Toutiao authentication setup...")
        print(f"  Timeout: {timeout_minutes} minutes")

        playwright = None
        session = None

        try:
            playwright = sync_playwright().start()
            session = BrowserFactory.create_session(
                playwright,
                cdp_url=cdp_url,
                keep_page_open=False,
            )
            context = session.context
            page = session.page

            page.goto(PROFILE_URL, wait_until="domcontentloaded")

            detected_url = self.detect_authenticated_url(context)
            if detected_url:
                print("  ✅ Already authenticated!")
                self.save_auth_state(context)
                self.last_status = "authenticated"
                return True

            if not is_login_url(page.url):
                page.goto(LOGIN_URL, wait_until="domcontentloaded")

            print(
                "\n  ⏳ Please log in to your Toutiao account in the opened browser window..."
            )
            print(f"  ⏱️  Waiting up to {timeout_minutes} minutes for login...")
            print("  (Please scan the QR code or login with your mobile / credentials)")

            if getattr(context, "is_ego", False):
                context.hand_off_and_wait_for_control(timeout_minutes * 60)
                detected_url = self.detect_authenticated_url(
                    context, include_network_probe=True
                )
                if detected_url:
                    print(f"  ✅ Login successful! (Detected: {detected_url})")
                    self.save_auth_state(context)
                    self.last_status = "authenticated"
                    return True
                print("  ❌ Timeout or login not completed before control returned")
                self.last_status = "login_timeout"
                return False

            start_time = time.time()
            last_probe_time = start_time - AUTH_PROBE_INTERVAL_SECONDS
            while time.time() - start_time < (timeout_minutes * 60):
                detected_url = self.detect_authenticated_url(context)
                now = time.time()
                if (
                    not detected_url
                    and now - last_probe_time >= AUTH_PROBE_INTERVAL_SECONDS
                ):
                    detected_url = self.detect_authenticated_url(
                        context, include_network_probe=True
                    )
                    last_probe_time = now

                if detected_url:
                    print(f"  ✅ Login successful! (Detected: {detected_url})")
                    self.save_auth_state(context)
                    self.last_status = "authenticated"
                    return True

                time.sleep(1)

            print("  ❌ Timeout waiting for login redirect")
            self.last_status = "login_timeout"
            return False

        except Exception as e:
            print(f"  ❌ Error during setup: {e}")
            self.last_status = "authentication_failed"
            return False
        finally:
            if session:
                session.close()
            if playwright:
                try:
                    playwright.stop()
                except Exception:
                    pass

    def detect_authenticated_url(
        self, context: BrowserContext, include_network_probe: bool = False
    ) -> str | None:
        """Return an authenticated creator console URL if detected."""
        for page in context.pages:
            try:
                if is_authenticated_url(page.url):
                    return page.url
            except Exception:
                continue

        if include_network_probe:
            try:
                response = context.request.get(
                    PROFILE_URL, timeout=10000, fail_on_status_code=False
                )
                if is_authenticated_url(response.url):
                    return response.url
            except Exception:
                pass
        return None

    def save_auth_state(self, context: BrowserContext):
        """Persist cookies and authentication metadata."""
        try:
            context.storage_state(path=str(self.state_file))
            ensure_private_file(self.state_file)
            print(f"  💾 Saved browser state to: {self.state_file}")

            info = {
                "authenticated_at": time.time(),
                "authenticated_at_iso": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with open(self.auth_info_file, "w", encoding="utf-8") as f:
                json_lib.dump(info, f, indent=2)
            ensure_private_file(self.auth_info_file)
        except Exception as e:
            print(f"  ⚠️ Warning saving auth state: {e}")

    def validate_auth(self, cdp_url: str | None = None) -> bool:
        """Validate that stored session cookies can access the creator platform."""
        print("🔍 Validating Toutiao authentication...")
        playwright = None
        session = None

        try:
            playwright = sync_playwright().start()
            session = BrowserFactory.create_session(
                playwright,
                cdp_url=cdp_url,
                headless=True,
                user_data_dir=str(self.browser_profile_dir),
                state_file=str(self.state_file),
                keep_page_open=False,
            )
            context = session.context
            page = session.page

            page.goto(PROFILE_URL, wait_until="domcontentloaded", timeout=30000)

            if not is_authenticated_url(page.url):
                print("  ❌ Authentication is invalid or expired (redirected to login)")
                self.last_status = "not_authenticated"
                return False

            self.save_auth_state(context)
            print("  ✅ Authentication is valid!")
            self.last_status = "authenticated"
            return True
        except Exception as e:
            print(f"  ❌ Validation failed: {e}")
            self.last_status = "validation_failed"
            return False
        finally:
            if session:
                session.close()
            if playwright:
                try:
                    playwright.stop()
                except Exception:
                    pass

    def clear_auth(self, confirmed: bool = False) -> bool:
        """Clear local browser profile and cookies."""
        if not confirmed:
            print("❌ Refusing to clear shared profile without explicit confirmation.")
            print("   Pass --yes to confirm.")
            self.last_status = "confirmation_required"
            return False

        print("🗑️ Clearing Toutiao authentication data...")
        try:
            if self.state_file.exists():
                self.state_file.unlink()
            if self.auth_info_file.exists():
                self.auth_info_file.unlink()
            if self.browser_state_dir.exists():
                shutil.rmtree(self.browser_state_dir)
            ensure_private_directory(self.browser_state_dir)
            ensure_private_directory(self.browser_profile_dir)
            print("  ✅ Authentication data cleared.")
            self.last_status = "cleared"
            return True
        except Exception as e:
            print(f"  ❌ Error clearing auth: {e}")
            self.last_status = "clear_failed"
            return False


app = App(
    name="toutiao-auth",
    help="Toutiao Authentication & Session Manager",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.2.0",
)


def _emit_json(payload: dict):
    print(json_lib.dumps(payload, ensure_ascii=False))


@app.command(name="status")
def status(
    *,
    verify: Annotated[
        bool,
        Parameter(help="Launch headless browser to verify session against Toutiao"),
    ] = False,
    cdp_url: Annotated[
        str | None,
        Parameter(
            help="Chrome DevTools Protocol URL (default: auto-discovered from DevToolsActivePort; e.g. http://localhost:9222)"
        ),
    ] = None,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Check stored Toutiao authentication status."""
    auth = AuthManager()
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    with output_context:
        live_valid = auth.validate_auth(cdp_url=cdp_url) if verify else None
        info = auth.get_auth_info()
        valid = live_valid if verify else info["authenticated"]
        st = (
            auth.last_status
            if verify
            else ("authenticated" if valid else "not_authenticated")
        )

        if not json:
            print("\n🔐 Authentication Status:")
            print(f"  Stored session: {'Yes' if info['authenticated'] else 'No'}")
            if info.get("state_age_hours") is not None:
                print(f"  State age: {info['state_age_hours']:.1f} hours")
            if info.get("authenticated_at_iso"):
                print(f"  Last auth: {info['authenticated_at_iso']}")
            print(f"  State file: {info['state_file']}")
            if verify:
                print(
                    f"  Live check: {'Valid' if live_valid else 'Invalid or expired'}"
                )

    if json:
        _emit_json(
            {
                "ok": bool(valid),
                "command": "status",
                "status": st,
                "stored_session": bool(info["authenticated"]),
                "live_valid": live_valid,
                "state_file": info["state_file"],
                "state_age_hours": info.get("state_age_hours"),
            }
        )

    sys.exit(EXIT_OK if valid else EXIT_INVALID_STATE)


@app.command(name="setup")
def setup(
    *,
    headless: Annotated[bool, Parameter(help="Run browser in headless mode")] = False,
    timeout: Annotated[float, Parameter(help="Login timeout in minutes")] = 10.0,
    cdp_url: Annotated[
        str | None,
        Parameter(
            help="Chrome DevTools Protocol URL (default: auto-discovered from DevToolsActivePort; e.g. http://localhost:9222)"
        ),
    ] = None,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Launch interactive login flow to authenticate with Toutiao."""
    auth = AuthManager()
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    with output_context:
        ok = auth.setup_auth(
            headless=headless, timeout_minutes=timeout, cdp_url=cdp_url
        )

    if json:
        _emit_json({"ok": ok, "command": "setup", "status": auth.last_status})

    sys.exit(EXIT_OK if ok else EXIT_FAILURE)


@app.command(name="validate")
def validate(
    *,
    cdp_url: Annotated[
        str | None,
        Parameter(
            help="Chrome DevTools Protocol URL (default: auto-discovered from DevToolsActivePort; e.g. http://localhost:9222)"
        ),
    ] = None,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Validate stored authentication against Toutiao live session."""
    auth = AuthManager()
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    with output_context:
        ok = auth.validate_auth(cdp_url=cdp_url)

    if json:
        _emit_json({"ok": ok, "command": "validate", "status": auth.last_status})

    sys.exit(EXIT_OK if ok else EXIT_FAILURE)


@app.command(name="clear")
def clear(
    yes: Annotated[
        bool, Parameter(help="Confirm clearing the shared browser profile")
    ] = False,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Clear shared authentication profile and cookies."""
    auth = AuthManager()
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    with output_context:
        ok = auth.clear_auth(confirmed=yes)

    if json:
        _emit_json({"ok": ok, "command": "clear", "status": auth.last_status})

    sys.exit(EXIT_OK if ok else EXIT_INVALID_STATE)


@app.command(name="reauth")
def reauth(
    timeout: Annotated[float, Parameter(help="Login timeout in minutes")] = 10.0,
    yes: Annotated[
        bool, Parameter(help="Confirm clearing the shared browser profile")
    ] = False,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Clear existing authentication and perform interactive login setup."""
    auth = AuthManager()
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    with output_context:
        if not yes:
            print("❌ Confirmation required before clearing session. Pass --yes.")
            ok = False
            status_text = "confirmation_required"
        else:
            auth.clear_auth(confirmed=True)
            ok = auth.setup_auth(headless=False, timeout_minutes=timeout)
            status_text = auth.last_status

    if json:
        _emit_json({"ok": ok, "command": "reauth", "status": status_text})

    sys.exit(EXIT_OK if ok else EXIT_FAILURE)


def main():
    app()


if __name__ == "__main__":
    main()
