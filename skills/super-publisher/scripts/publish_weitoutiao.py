"""
WeiTouTiao (Micro-post) Publisher for Toutiao
Navigates to Toutiao Creator Console to publish micro-posts with text, topics, and multiple images.
"""

import contextlib
import json as json_lib
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from patchright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))

from auth import AuthManager, is_login_url
from browser_utils import (
    BrowserFactory,
    click_locator_with_fallback,
    detect_publish_success,
    make_screenshot_taker,
)
from config import WEITOUTIAO_PUBLISH_URL

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID_INPUT = 2
LOCAL_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_WEITOUTIAO_IMAGES = 9
MAX_WEITOUTIAO_CHARS = 2000


class InputValidationError(ValueError):
    pass


@dataclass(frozen=True)
class PreparedWeiTouTiao:
    content: str
    images: list[str]
    topics: list[str]


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    status: str
    message: str


def _validate_local_image(path: str | Path) -> Path:
    image_path = Path(path).expanduser().resolve()
    if not image_path.is_file():
        raise InputValidationError(f"Image not found: {image_path}")
    if image_path.suffix.lower() not in LOCAL_IMAGE_SUFFIXES:
        raise InputValidationError(
            f"Image must be PNG, JPG, JPEG, GIF, or WEBP: {image_path}"
        )
    return image_path


def _squash(value: str) -> str:
    """Remove all whitespace so text can be compared ignoring layout."""
    return "".join(value.split())


def _read_editor_text(page) -> str:
    return page.evaluate(
        """() => {
        const el = document.querySelector('.ProseMirror, [contenteditable="true"]');
        return el ? (el.innerText || '') : '';
    }"""
    )


def _fill_contenteditable_with_paragraphs(page, text: str) -> bool:
    """Type text into a ProseMirror / contenteditable editor keeping paragraph breaks.

    Dumping the whole body with `insertText` makes ProseMirror swallow every ``\\n``,
    which flattens the micro-post into a single block. Feeding the text paragraph by
    paragraph and pressing real Enter keys makes the editor create genuine paragraph
    nodes instead, so blank lines written in the source file survive the round trip.
    """
    editor = page.locator(".ProseMirror, [contenteditable='true']").first
    if editor.count() == 0 or not editor.is_visible():
        return False

    editor.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")

    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line:
            page.keyboard.insert_text(line)
        if index < len(lines) - 1:
            page.keyboard.press("Enter")

    page.wait_for_timeout(300)
    return _squash(_read_editor_text(page)) == _squash(text)


def format_topic(topic: str) -> str:
    cleaned = topic.strip().strip("#").strip()
    return f"#{cleaned}#" if cleaned else ""


def _tick_ai_declaration(page) -> bool:
    """Tick the "引用AI" / "内容由AI生成" option inside 作品声明 / 创作声明.

    Toutiao requires creators to declare AI-assisted content. Since this agent
    always writes the micro-post text, the declaration is ticked by default.
    Never fails the publish flow — just warns when the section is missing.
    """
    try:
        decl = page.locator("text=作品声明").first
        if decl.count() == 0 or not decl.is_visible():
            decl = page.locator("text=创作声明").first
        if decl.count() == 0 or not decl.is_visible():
            print("  ⚠️ 作品声明/创作声明 section not found, skipping AI declaration.")
            return False
        decl.scroll_into_view_if_needed()
        page.wait_for_timeout(500)

        # Detect the precise AI declaration option: "引用AI", "内容由AI生成", or "AI生成"
        option = None
        for candidate in ["text=引用AI", "text=内容由AI生成", "text=AI生成"]:
            loc = page.locator(candidate).first
            if loc.count() > 0 and loc.is_visible():
                option = loc
                break

        if option is None:
            print("  ⚠️ AI declaration option not found, skipping.")
            return False

        # Skip clicking when a related checkbox is already checked.
        already_checked = page.evaluate(
            r"""() => {
            const nodes = Array.from(document.querySelectorAll('label, li, div, span'));
            for (const el of nodes) {
                const t = (el.innerText || '').replace(/\s+/g, '');
                if ((t.includes('引用AI') || t.includes('AI生成')) && t.length < 30) {
                    const box = el.querySelector('input[type="checkbox"]');
                    if (box && box.checked) return true;
                    if (el.getAttribute('aria-checked') === 'true' || el.classList.contains('is-checked')) return true;
                }
            }
            return false;
        }"""
        )
        if already_checked:
            print("  ☑️ AI declaration already checked.")
            return True

        option.click()
        page.wait_for_timeout(500)
        print("  ☑️ Ticked AI declaration (引用AI / 内容由AI生成) in 作品声明.")
        return True
    except Exception as e:
        print(f"  ⚠️ AI declaration tick warning: {e}")
        return False


def prepare_weitoutiao(
    content_file: Path | None = None,
    content_text: str | None = None,
    images: list[str] | None = None,
    topics: list[str] | None = None,
    mode: str = "manual",
    headless: bool = False,
) -> PreparedWeiTouTiao:
    """Validate WeiTouTiao text and local images before launching browser."""
    if headless and mode != "auto":
        raise InputValidationError("--headless is only valid with mode='auto'")
    if content_file is not None and content_text is not None:
        raise InputValidationError(
            "Use either --content-file or --content-text, not both"
        )

    raw_content = ""
    if content_file is not None:
        cpath = Path(content_file).expanduser().resolve()
        if not cpath.is_file():
            raise InputValidationError(f"Content file not found: {cpath}")
        raw_content = cpath.read_text(encoding="utf-8").strip()
    elif content_text is not None:
        raw_content = content_text.strip()

    normalized_topics = []
    if topics:
        for t in topics:
            fmt = format_topic(t)
            if fmt and fmt not in normalized_topics:
                normalized_topics.append(fmt)

    # Append topics to content if not already present
    final_text = raw_content
    for fmt_t in normalized_topics:
        if fmt_t not in final_text:
            final_text = f"{final_text} {fmt_t}".strip()

    if not final_text:
        raise InputValidationError("WeiTouTiao content cannot be empty")

    if len(final_text) > MAX_WEITOUTIAO_CHARS:
        raise InputValidationError(
            f"WeiTouTiao content exceeds maximum character limit ({len(final_text)}/{MAX_WEITOUTIAO_CHARS})"
        )

    validated_images: list[str] = []
    if images:
        if len(images) > MAX_WEITOUTIAO_IMAGES:
            raise InputValidationError(
                f"WeiTouTiao supports up to {MAX_WEITOUTIAO_IMAGES} images (received {len(images)})"
            )
        for img in images:
            p = _validate_local_image(img)
            validated_images.append(str(p))

    return PreparedWeiTouTiao(
        content=final_text,
        images=validated_images,
        topics=normalized_topics,
    )


def publish_weitoutiao_flow(
    item: PreparedWeiTouTiao,
    mode: str = "manual",
    headless: bool = False,
    cdp_url: str | None = None,
    debug_screenshots: bool = False,
    debug_dir: str | None = None,
    event_callback=None,
    ai_declaration: bool = True,
) -> PublishResult:
    auth_manager = AuthManager()

    print(
        f"🚀 Launching Toutiao WeiTouTiao Publisher (Headless: {headless}, Mode: {mode})..."
    )
    print(f"  Content preview: {item.content[:80]}...")
    if item.images:
        print(f"  Attached {len(item.images)} image(s).")

    with sync_playwright() as p:
        session = None
        try:
            session = BrowserFactory.create_session(
                p,
                cdp_url=cdp_url,
            )
            context = session.context
            page = session.page
            take_screenshot = make_screenshot_taker(
                page, enabled=debug_screenshots, debug_dir=debug_dir
            )

            print(f"🌐 Navigating to {WEITOUTIAO_PUBLISH_URL}...")
            try:
                page.goto(WEITOUTIAO_PUBLISH_URL, timeout=60000)
                page.wait_for_load_state("domcontentloaded")
            except Exception as e:
                print(f"⚠️ Navigation warning: {e}")

            if is_login_url(page.url):
                print("⚠️ Redirected to login page.")
                if headless:
                    return PublishResult(
                        False, "login_required", "Login required in headless mode"
                    )

                print("⏳ Waiting for user login (up to 5 mins)...")
                logged_in = False
                if getattr(context, "is_ego", False):
                    if context.hand_off_and_wait_for_control(300):
                        detected_url = auth_manager.detect_authenticated_url(
                            context, include_network_probe=True
                        )
                        if detected_url:
                            auth_manager.save_auth_state(context)
                            logged_in = True
                else:
                    start_time = time.time()
                    while time.time() - start_time < 300:
                        detected_url = auth_manager.detect_authenticated_url(context)
                        if detected_url:
                            auth_manager.save_auth_state(context)
                            logged_in = True
                            break
                        time.sleep(1)

                if not logged_in:
                    return PublishResult(False, "login_timeout", "Login timed out")

                if WEITOUTIAO_PUBLISH_URL not in page.url:
                    page.goto(WEITOUTIAO_PUBLISH_URL)
                    page.wait_for_load_state("domcontentloaded")

            print("✅ WeiTouTiao page loaded.")
            time.sleep(2)

            # 1. Fill WeiTouTiao Content Text
            print("📝 Filling WeiTouTiao text...")
            filled = False

            # Preferred path: real Enter keys so paragraph breaks survive.
            if _fill_contenteditable_with_paragraphs(page, item.content):
                filled = True
                paragraph_count = len(
                    [line for line in item.content.split("\n") if line.strip()]
                )
                print(
                    f"  Text typed into editor, {paragraph_count} paragraph(s) preserved."
                )

            # Fallback to a single insertText dump (breaks may collapse).
            if not filled:
                pm_editor = page.locator(".ProseMirror, [contenteditable='true']").first
                if pm_editor.count() > 0 and pm_editor.is_visible():
                    pm_editor.click()
                    # Use insertText or input event
                    filled = page.evaluate(
                        """(text) => {
                    const el = document.querySelector('.ProseMirror, [contenteditable="true"]');
                    if (el) {
                        el.focus();
                        document.execCommand('selectAll', false, null);
                        document.execCommand('insertText', false, text);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                        return true;
                    }
                    return false;
                }""",
                        item.content,
                    )
                    if filled:
                        print("  Text filled via contenteditable editor.")

            # Fallback to Textarea
            if not filled:
                textarea = page.locator("textarea").first
                if textarea.count() > 0:
                    textarea.click()
                    textarea.fill(item.content)
                    textarea.dispatch_event("input")
                    textarea.dispatch_event("change")
                    filled = True
                    print("  Text filled via textarea.")

            if not filled:
                return PublishResult(
                    False,
                    "content_fill_failed",
                    "Could not locate WeiTouTiao text input area",
                )

            take_screenshot("after_text_fill")
            time.sleep(1)

            # 2. Upload Images (if any)
            if item.images:
                print(f"🖼️ Uploading {len(item.images)} image(s)...")
                try:
                    # Look for file input or trigger image upload button
                    file_input = page.locator("input[type='file']").first
                    if file_input.count() == 0:
                        # Try clicking image button to reveal input
                        img_trigger = (
                            page.locator("div, span, button")
                            .filter(has_text="图片")
                            .first
                        )
                        if img_trigger.is_visible():
                            img_trigger.click()
                            time.sleep(1)
                        file_input = page.locator("input[type='file']").first

                    if file_input.count() > 0:
                        file_input.set_input_files(item.images)
                        print("  Files submitted to upload input.")
                        # Wait for image upload processing (2s per image)
                        wait_seconds = max(4, len(item.images) * 2)
                        print(
                            f"  Waiting {wait_seconds}s for image upload completion..."
                        )
                        time.sleep(wait_seconds)
                        take_screenshot("after_image_upload")
                    else:
                        print(
                            "  ⚠️ Warning: file input element not found for image upload."
                        )
                except Exception as e:
                    print(f"  ⚠️ Image upload warning: {e}")

            # 3. Tick AI Declaration (创作声明 → 内容由AI生成)
            if ai_declaration:
                print("📋 Ensuring AI content declaration (创作声明)...")
                _tick_ai_declaration(page)
                take_screenshot("after_ai_declaration")

            # 4. Final Publish Step
            if mode == "auto":
                print("🚀 Auto-publishing WeiTouTiao...")
                take_screenshot("before_publish_click")

                publish_btn = page.locator("button").filter(has_text="发布").last
                if not publish_btn.is_visible():
                    publish_btn = (
                        page.locator(".byte-btn-primary").filter(has_text="发布").last
                    )

                if publish_btn.is_visible() and publish_btn.is_enabled():
                    click_locator_with_fallback(publish_btn, "Publish button")
                else:
                    page.evaluate(
                        "document.querySelector('.publish-btn, button.byte-btn-primary')?.click()"
                    )

                time.sleep(3)
                success_indicator = detect_publish_success(page, timeout_seconds=15)
                take_screenshot("final_result")

                if success_indicator:
                    return PublishResult(
                        True,
                        "published",
                        f"WeiTouTiao published successfully: {success_indicator}",
                    )
                return PublishResult(
                    False,
                    "publish_unconfirmed",
                    "Publish button clicked but no confirmation found",
                )

            else:
                print(
                    "✅ Manual review ready: content filled into Toutiao Creator Studio."
                )
                print(
                    "   The micro-post tab is open in Chrome. You can review and click Publish directly."
                )
                if event_callback:
                    event_callback(
                        {"ok": True, "status": "awaiting_manual_review", "mode": mode}
                    )
                return PublishResult(
                    True,
                    "manual_review_ready",
                    "WeiTouTiao filled in Chrome, ready for review",
                )

        except Exception as e:
            print(f"❌ Publish failed: {e}", file=sys.stderr)
            return PublishResult(False, "publish_failed", str(e))
        finally:
            if session:
                session.close()


app = App(
    name="toutiao-weitoutiao",
    help="Toutiao WeiTouTiao (Micro-post) Publisher",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.2.0",
)


@app.default
def main_command(
    *,
    content_file: Annotated[
        Path | None,
        Parameter(
            name=["--content-file", "--file"], help="Path to text or markdown file"
        ),
    ] = None,
    content_text: Annotated[
        str | None,
        Parameter(
            name=["--content-text", "--content"], help="Direct micro-post content text"
        ),
    ] = None,
    images: Annotated[
        list[str] | None,
        Parameter(
            name=["--images", "--image", "-i"],
            consume_multiple=True,
            help="Paths to local image files (up to 9 images)",
        ),
    ] = None,
    topics: Annotated[
        list[str] | None,
        Parameter(
            name=["--topics", "--topic", "-t"],
            consume_multiple=True,
            help="Topic tags (e.g. 科技 or #科技#)",
        ),
    ] = None,
    mode: Annotated[
        Literal["manual", "auto", "validate"],
        Parameter(help="Operation mode: manual (default), auto, or validate"),
    ] = "manual",
    ai_declaration: Annotated[
        bool,
        Parameter(
            name=["--ai-declaration/--no-ai-declaration"],
            help="Tick '内容由AI生成' in 创作声明 (default: enabled)",
        ),
    ] = True,
    headless: Annotated[
        bool, Parameter(help="Run browser in headless mode (auto mode only)")
    ] = False,
    cdp_url: Annotated[
        str | None,
        Parameter(
            help="Chrome DevTools Protocol URL (default: auto-discovered from DevToolsActivePort; e.g. http://localhost:9222)"
        ),
    ] = None,
    debug_screenshots: Annotated[
        bool, Parameter(help="Save debug screenshots")
    ] = False,
    debug_dir: Annotated[
        str | None, Parameter(help="Custom debug screenshots directory")
    ] = None,
    json: Annotated[bool, Parameter(help="Output machine-readable JSON")] = False,
):
    """Publish WeiTouTiao (micro-posts) to Toutiao with text, topics, and up to 9 images."""
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    def emit_event(data: dict):
        if json:
            print(json_lib.dumps(data, ensure_ascii=False))

    with output_context:
        try:
            item = prepare_weitoutiao(
                content_file=content_file,
                content_text=content_text,
                images=images,
                topics=topics,
                mode=mode,
                headless=headless,
            )
        except (InputValidationError, Exception) as e:
            emit_event(
                {
                    "ok": False,
                    "status": "invalid_input",
                    "message": str(e),
                    "mode": mode,
                }
            )
            sys.exit(EXIT_INVALID_INPUT)

        if mode == "validate":
            emit_event(
                {
                    "ok": True,
                    "status": "input_valid",
                    "message": f"Preflight passed ({len(item.content)} chars, {len(item.images)} images, {len(item.topics)} topics)",
                    "mode": mode,
                }
            )
            sys.exit(EXIT_OK)

        res = publish_weitoutiao_flow(
            item=item,
            mode=mode,
            headless=headless,
            cdp_url=cdp_url,
            debug_screenshots=debug_screenshots,
            debug_dir=debug_dir,
            event_callback=emit_event,
            ai_declaration=ai_declaration,
        )

    emit_event(
        {"ok": res.ok, "status": res.status, "message": res.message, "mode": mode}
    )
    sys.exit(EXIT_OK if res.ok else EXIT_FAILURE)


def main():
    app()


if __name__ == "__main__":
    main()
