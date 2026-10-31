"""
Browser Utilities for Toutiao Publisher Skill
Handles CDP browser sessions, cross-platform clipboard, and common interactions
"""

import platform
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from typing import Any

from config import resolve_cdp_url
from ego_browser import EgoError, ego_available
from ego_playwright import create_ego_context
from patchright.sync_api import BrowserContext, Page, Playwright


@dataclass
class BrowserSession:
    """Represents an active browser context and page, tracking Ego Lite / CDP origin."""

    context: BrowserContext | Any
    page: Page | Any
    is_cdp: bool
    # Whether the dedicated tab may stay open after the run (manual review) or
    # should be closed (temporary probes such as auth validation).
    keep_page_open: bool = True
    is_ego: bool = False

    def close(self):
        if self.is_ego:
            try:
                self.context.finish(keep_page_open=self.keep_page_open)
            except Exception:
                pass
            return

        if self.is_cdp:
            # Never shut down the user's own Chrome or touch their other tabs.
            # Only the dedicated tab opened for this run is closed, and only when
            # the run does not need to leave it open for manual review.
            if not self.keep_page_open:
                try:
                    self.page.close()
                except Exception:
                    pass
            return

        try:
            self.context.close()
        except Exception:
            pass


class BrowserFactory:
    """Factory for creating configured browser sessions (Ego Lite first, CDP second)."""

    @staticmethod
    def create_session(
        playwright: Playwright | None = None,
        cdp_url: str | None = None,
        keep_page_open: bool = True,
        **_kwargs: Any,
    ) -> BrowserSession:
        """
        Create a browser session: prefers Ego Lite when running, falls back to an
        existing Chrome/Edge instance via CDP, and raises RuntimeError if neither
        is available.

        A brand-new tab is always opened for the task. Existing tabs are never
        reused or navigated, so the user's current browsing session is never
        overwritten.
        """
        ego_err: Exception | None = None
        if ego_available():
            print("🔌 Connecting to Ego Lite browser...")
            try:
                ctx, page = create_ego_context("super-publisher")
                print("  ✅ Connected to Ego Lite browser.")
                print("  🆕 Opened a new task tab (existing tabs left untouched).")
                return BrowserSession(
                    context=ctx,
                    page=page,
                    is_cdp=True,
                    keep_page_open=keep_page_open,
                    is_ego=True,
                )
            except EgoError as e:
                ego_err = e
                print(
                    f"  ⚠️ Ego Lite connection failed ({e}) — falling back to CDP browser."
                )
        else:
            print("ℹ️ Ego Lite not detected — trying the CDP browser.")

        resolved_cdp = resolve_cdp_url(cdp_url)
        print(f"🔌 Connecting to Chrome via CDP ({resolved_cdp})...")
        print(
            "  💡 If Chrome shows a remote-debugging permission prompt, click 'Allow'."
        )
        try:
            if playwright is None:
                raise RuntimeError("Playwright instance is required for CDP fallback")
            # Chrome with many open tabs/workers can take well over 5s to
            # enumerate CDP targets; Chrome 136+ may also hold the handshake
            # while its permission prompt is on screen. 60s covers both.
            browser = playwright.chromium.connect_over_cdp(resolved_cdp, timeout=60000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            print("  ✅ Connected to existing Chrome instance via CDP.")
            print("  🆕 Opened a new tab for this task (existing tabs left untouched).")
            return BrowserSession(
                context=context,
                page=page,
                is_cdp=True,
                keep_page_open=keep_page_open,
                is_ego=False,
            )
        except Exception as e:
            ego_note = (
                f"Ego Lite failed ({ego_err})"
                if ego_err
                else "Ego Lite is not installed/running"
            )
            raise RuntimeError(
                f"No usable browser: {ego_note}, and could not connect to Chrome/Edge "
                f"via CDP ({resolved_cdp}). Please start Ego Lite (preferred) or ensure "
                "Chrome/Edge is running with remote debugging enabled (auto-discovered "
                "from DevToolsActivePort, or pass --cdp-url / set TOUTIAO_CDP_URL). "
                f"CDP error: {e}"
            ) from e


def _run_command(
    command: str, args: list[str], input_data: bytes | None = None
) -> bool:
    try:
        result = subprocess.run(
            [command, *args],
            input=input_data,
            capture_output=True,
            check=False,
        )
        return result.returncode == 0
    except Exception:
        return False


def copy_image_to_clipboard(image_path: str) -> bool:
    """Copy an image file to system clipboard across OS platforms."""
    system = platform.system()
    resolved_path = str(Path(image_path).resolve())

    if system == "Darwin":
        swift_source = """
import AppKit
import Foundation

let inputPath = CommandLine.arguments[1]
let pasteboard = NSPasteboard.general
pasteboard.clearContents()

guard let image = NSImage(contentsOfFile: inputPath) else {
  FileHandle.standardError.write("Failed to load image\\n".data(using: .utf8)!)
  exit(1)
}

if !pasteboard.writeObjects([image]) {
  FileHandle.standardError.write("Failed to write image to clipboard\\n".data(using: .utf8)!)
  exit(1)
}
"""
        with tempfile.TemporaryDirectory(prefix="toutiao-clipboard-") as temp_dir:
            swift_path = Path(temp_dir) / "clipboard.swift"
            swift_path.write_text(swift_source, encoding="utf-8")
            return _run_command("swift", [str(swift_path), resolved_path])

    if system == "Linux":
        mime = "image/png"
        ext = Path(resolved_path).suffix.lower()
        if ext in {".jpg", ".jpeg"}:
            mime = "image/jpeg"
        elif ext == ".gif":
            mime = "image/gif"
        elif ext == ".webp":
            mime = "image/webp"

        if shutil.which("wl-copy"):
            with open(resolved_path, "rb") as image_file:
                return _run_command("wl-copy", ["--type", mime], image_file.read())
        if shutil.which("xclip"):
            return _run_command(
                "xclip", ["-selection", "clipboard", "-t", mime, "-i", resolved_path]
            )
        return False

    if system == "Windows":
        escaped = resolved_path.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "Add-Type -AssemblyName System.Drawing;"
            f"$img = [System.Drawing.Image]::FromFile('{escaped}');"
            "[System.Windows.Forms.Clipboard]::SetImage($img);"
            "$img.Dispose()"
        )
        return _run_command("powershell.exe", ["-NoProfile", "-Sta", "-Command", ps])


def copy_text_to_clipboard(text: str) -> bool:
    """Copy text string to system clipboard across OS platforms."""
    system = platform.system()
    if system == "Darwin":
        return _run_command("pbcopy", [], text.encode("utf-8"))
    elif system == "Linux":
        if shutil.which("wl-copy"):
            return _run_command("wl-copy", [], text.encode("utf-8"))
        if shutil.which("xclip"):
            return _run_command(
                "xclip", ["-selection", "clipboard"], text.encode("utf-8")
            )
        return False
    elif system == "Windows":
        return _run_command(
            "powershell.exe",
            ["-NoProfile", "-Command", "$input | Set-Clipboard"],
            text.encode("utf-8"),
        )
    return False


def paste_from_clipboard(page: Page) -> bool:
    """Send paste keystroke to the active page element."""
    if getattr(page, "is_ego", False):
        try:
            page.keyboard.paste()
            return True
        except Exception:
            pass
    system = platform.system()
    if system == "Darwin":
        if _run_command(
            "osascript",
            [
                "-e",
                'tell application "Google Chrome" to activate',
                "-e",
                'tell application "System Events" to keystroke "v" using command down',
            ],
        ):
            return True
    elif system == "Linux":
        if shutil.which("xdotool") and _run_command("xdotool", ["key", "ctrl+v"]):
            return True
        if shutil.which("ydotool") and _run_command(
            "ydotool", ["key", "29:1", "47:1", "47:0", "29:0"]
        ):
            return True
    elif system == "Windows":
        ps = "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('^v')"
        if _run_command("powershell.exe", ["-NoProfile", "-Command", ps]):
            return True

    try:
        modifier = "Meta" if system == "Darwin" else "Control"
        page.keyboard.press(f"{modifier}+V")
        return True
    except Exception:
        return False


def click_locator_with_fallback(locator, description: str = "element") -> bool:
    """Attempt normal click, then force click, then JS click."""
    try:
        locator.click(timeout=3000)
        return True
    except Exception:
        pass

    try:
        locator.click(force=True, timeout=3000)
        return True
    except Exception:
        pass

    try:
        locator.evaluate("(el) => el.click()")
        return True
    except Exception:
        return False


def click_button_by_text(
    page: Page, texts: list[str], description: str = "button", timeout_ms: int = 5000
) -> bool:
    """Search and click button by matching text content."""
    end_time = time.time() + timeout_ms / 1000
    while time.time() < end_time:
        result = page.evaluate(
            """(texts) => {
            const buttons = Array.from(document.querySelectorAll('button, .byte-btn, [role="button"]'));
            for (const button of buttons) {
                const text = (button.textContent || '').trim();
                if (texts.some(item => text.includes(item))) {
                    button.scrollIntoView({ block: 'center' });
                    button.click();
                    return text || 'clicked';
                }
            }
            return '';
        }""",
            texts,
        )
        if result:
            return True
        time.sleep(0.5)
    return False


def detect_publish_success(
    page: Page, timeout_seconds: int = 20, poll_interval: float = 0.5
) -> str | None:
    """Detect success message alert / toast or URL redirection indicating published status."""
    success_selectors = (
        ".byte-message-success",
        ".byte-notification-success",
        "[role='alert']",
        ".t-message--success",
    )
    deadline = time.time() + timeout_seconds
    while True:
        # Check success notifications
        for selector in success_selectors:
            try:
                messages = page.locator(selector)
                for index in range(messages.count()):
                    message = messages.nth(index)
                    if not message.is_visible():
                        continue
                    text = (message.inner_text() or "").strip()
                    if any(
                        kw in text
                        for kw in ("发布成功", "发表成功", "主页查看", "审核中")
                    ):
                        return text
            except Exception:
                continue

        # Check URL change
        try:
            current_url = page.url or ""
            if "profile_v4" in current_url and not current_url.endswith("/publish"):
                return f"Redirected to: {current_url}"
        except Exception:
            pass

        if time.time() >= deadline:
            return None
        time.sleep(poll_interval)


def make_screenshot_taker(
    page: Page, enabled: bool = False, debug_dir: str | None = None
) -> Callable[[str], None]:
    """Create a debug screenshot capturing helper."""
    if not enabled:
        return lambda name: None

    target_dir = Path(debug_dir or "output/toutiao-publisher-debug") / str(
        int(time.time())
    )

    def take_screenshot(name: str):
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            ts = int(time.time())
            filename = target_dir / f"{ts}_{name}.png"
            page.screenshot(path=str(filename))
        except Exception:
            pass

    return take_screenshot
