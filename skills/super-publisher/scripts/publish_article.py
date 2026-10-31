"""
Article Publisher for Toutiao
Navigates to Toutiao Creator Console to publish articles (Markdown, inline images, cover).
"""

import contextlib
import html as html_lib
import json as json_lib
import os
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
    click_button_by_text,
    click_locator_with_fallback,
    copy_image_to_clipboard,
    detect_publish_success,
    make_screenshot_taker,
    paste_from_clipboard,
)
from config import ARTICLE_PUBLISH_URL
from md2html import convert_with_images

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INVALID_INPUT = 2
LOCAL_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class InputValidationError(ValueError):
    pass


@dataclass(frozen=True)
class PreparedArticle:
    title: str | None
    content: str | None
    content_base_dir: Path
    cover_image_path: str | None
    html: str
    images: list[dict[str, str]]


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    status: str
    message: str


def _validate_local_image(path: str | Path, label: str) -> Path:
    image_path = Path(path).expanduser().resolve()
    if not image_path.is_file():
        raise InputValidationError(f"{label} not found: {image_path}")
    if image_path.suffix.lower() not in LOCAL_IMAGE_SUFFIXES:
        raise InputValidationError(
            f"{label} must be PNG, JPG, JPEG, GIF, or WEBP: {image_path}"
        )
    return image_path


def prepare_article(
    title: str | None = None,
    content_file: Path | None = None,
    content_text: str | None = None,
    cover_image_path: str | None = None,
    mode: str = "manual",
    headless: bool = False,
    no_cover: bool = False,
    raw: bool = False,
) -> PreparedArticle:
    """Validate and convert article markdown input before launching browser."""
    if headless and mode != "auto":
        raise InputValidationError("--headless is only valid with mode='auto'")
    if content_file is not None and content_text is not None:
        raise InputValidationError(
            "Use either --content-file or --content-text, not both"
        )
    if no_cover and cover_image_path:
        raise InputValidationError("Use either --no-cover or --cover, not both")

    has_input = any(
        v is not None for v in (title, content_file, content_text, cover_image_path)
    )
    if not has_input:
        raise InputValidationError(
            "Nothing to publish: provide --title with --content-file or --content-text"
        )
    if not title:
        raise InputValidationError("--title is required for article publishing")
    if content_file is None and content_text is None:
        raise InputValidationError("--content-file or --content-text is required")

    normalized_title = title.strip() if title else None
    if normalized_title and not (2 <= len(normalized_title) <= 30):
        raise InputValidationError("Toutiao title must contain 2-30 characters")

    content = None
    content_base_dir = Path.cwd()
    if content_file is not None:
        content_path = Path(content_file).expanduser().resolve()
        if not content_path.is_file():
            raise InputValidationError(f"Content file not found: {content_path}")
        content = content_path.read_text(encoding="utf-8")
        content_base_dir = content_path.parent
    elif content_text is not None:
        content = content_text

    if content is not None and not content.strip():
        raise InputValidationError("Article content must not be empty")

    normalized_cover = None
    if cover_image_path:
        normalized_cover = str(_validate_local_image(cover_image_path, "Cover image"))

    converted_html = ""
    images: list[dict[str, str]] = []
    if content:
        if raw:
            converted_html = (
                "<p>" + html_lib.escape(content).replace("\n", "<br>\n") + "</p>"
            )
        else:
            converted = convert_with_images(content, base_dir=content_base_dir)
            converted_html = converted.html
            images = converted.images
            for img in images:
                img_path = img["path"]
                if img_path.startswith(("http://", "https://", "data:")):
                    raise InputValidationError(
                        f"Inline image must be a local file: {img_path}"
                    )
                _validate_local_image(img_path, "Inline image")

    return PreparedArticle(
        title=normalized_title,
        content=content,
        content_base_dir=content_base_dir,
        cover_image_path=normalized_cover,
        html=converted_html,
        images=images,
    )


def select_placeholder(page, placeholder: str, retries: int = 3) -> bool:
    for attempt in range(1, retries + 1):
        selected = page.evaluate(
            """(placeholder) => {
            const editor = document.querySelector('.ProseMirror');
            if (!editor) return false;

            const walker = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                const text = node.textContent || '';
                let searchStart = 0;
                let idx;
                while ((idx = text.indexOf(placeholder, searchStart)) !== -1) {
                    const afterIdx = idx + placeholder.length;
                    const charAfter = text[afterIdx];
                    if (charAfter === undefined || !/\\d/.test(charAfter)) {
                        node.parentElement?.scrollIntoView({ block: 'center' });
                        const range = document.createRange();
                        range.setStart(node, idx);
                        range.setEnd(node, afterIdx);
                        const selection = window.getSelection();
                        selection.removeAllRanges();
                        selection.addRange(range);
                        editor.focus();
                        return true;
                    }
                    searchStart = afterIdx;
                }
            }
            return false;
        }""",
            placeholder,
        )
        if selected:
            selected_text = page.evaluate("window.getSelection()?.toString() || ''")
            if selected_text.strip() == placeholder:
                return True
        if attempt < retries:
            time.sleep(0.5)
    return False


def insert_content_images(page, images: list[dict[str, str]]) -> bool:
    if not images:
        return True

    print(f"🖼️ Inserting {len(images)} inline image(s)...")
    success = True

    for index, image in enumerate(images, start=1):
        placeholder = image["placeholder"]
        image_path = image["path"]
        print(f"  [{index}/{len(images)}] Replacing {placeholder}...")

        if not os.path.exists(image_path):
            print(f"  ⚠️ Image file not found: {image_path}")
            success = False
            continue

        if not copy_image_to_clipboard(image_path):
            print("  ⚠️ Failed to copy image to clipboard.")
            success = False
            continue

        if not select_placeholder(page, placeholder):
            print(f"  ⚠️ Could not select placeholder: {placeholder}")
            success = False
            continue

        before_count = page.locator(".ProseMirror img").count()
        page.keyboard.press("Backspace")
        time.sleep(0.3)

        if not paste_from_clipboard(page):
            print("  ⚠️ Failed to paste image.")
            success = False
            continue

        inserted = False
        start = time.time()
        while time.time() - start < 20:
            if page.locator(".ProseMirror img").count() > before_count:
                inserted = True
                break
            time.sleep(1)

        if inserted:
            print("  ✅ Image inserted.")
        else:
            print("  ⚠️ Image insertion was not detected.")
            success = False

    return success


def publish_article_flow(
    article: PreparedArticle,
    mode: str = "manual",
    headless: bool = False,
    no_cover: bool = False,
    cdp_url: str | None = None,
    debug_screenshots: bool = False,
    debug_dir: str | None = None,
    event_callback=None,
) -> PublishResult:
    auth_manager = AuthManager()
    title = article.title
    cover_image_path = article.cover_image_path
    final_html = article.html
    content_images = article.images

    print(
        f"🚀 Launching Toutiao Article Publisher (Headless: {headless}, Mode: {mode})..."
    )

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

            print(f"🌐 Navigating to {ARTICLE_PUBLISH_URL}...")
            try:
                page.goto(ARTICLE_PUBLISH_URL, timeout=60000)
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

                if ARTICLE_PUBLISH_URL not in page.url:
                    page.goto(ARTICLE_PUBLISH_URL)
                    page.wait_for_load_state("domcontentloaded")

            print("✅ Publishing page loaded.")
            time.sleep(2)

            # 1. Fill Title
            if title:
                print(f"✍️ Filling title: {title[:20]}...")
                title_input = page.locator("textarea").first
                if title_input.count() > 0:
                    title_input.fill(title)
                else:
                    title_input_ph = page.get_by_placeholder("标题", exact=False)
                    if title_input_ph.count() > 0:
                        title_input_ph.first.fill(title)
                    else:
                        return PublishResult(
                            False, "title_fill_failed", "Could not find title input"
                        )
                take_screenshot("after_title")

            # 2. Fill Content
            if final_html:
                print("📝 Pasting HTML content into editor...")
                try:
                    page.wait_for_selector(".ProseMirror", timeout=5000)
                except Exception:
                    pass

                editor = page.locator(".ProseMirror").first
                if editor.count() > 0:
                    editor.click()
                    editor.clear()

                    filled = page.evaluate(
                        """(data) => {
                        const editor = document.querySelector('.ProseMirror');
                        if (editor) {
                            editor.focus();
                            const success = document.execCommand('insertHTML', false, data.html);
                            if (!success) {
                                const clipboardData = new DataTransfer();
                                clipboardData.setData('text/html', data.html);
                                const pasteEvent = new ClipboardEvent('paste', {
                                    bubbles: true,
                                    cancelable: true,
                                    clipboardData: clipboardData
                                });
                                editor.dispatchEvent(pasteEvent);
                            }
                            return true;
                        }
                        return false;
                    }""",
                        {"html": final_html},
                    )

                    if not filled:
                        return PublishResult(
                            False,
                            "content_fill_failed",
                            "Failed to paste content into editor",
                        )
                    time.sleep(2)
                else:
                    return PublishResult(
                        False, "content_fill_failed", "ProseMirror editor not found"
                    )

                take_screenshot("after_content")

                if content_images:
                    if not insert_content_images(page, content_images):
                        return PublishResult(
                            False,
                            "inline_image_failed",
                            "Failed to insert inline images",
                        )
                    take_screenshot("after_inline_images")

            # 3. Cover Image Processing
            if cover_image_path and not content_images:
                print(f"🖼️ Uploading cover image: {cover_image_path}...")
                try:
                    add_cover_btn = page.locator("div.article-cover-add").first
                    if add_cover_btn.is_visible():
                        add_cover_btn.click()
                    else:
                        page.locator("div, span").filter(
                            has_text="添加封面"
                        ).last.click()
                    time.sleep(1)

                    upload_tab = page.locator(
                        "div.btn-upload-handle.upload-handler"
                    ).first
                    if upload_tab.is_visible():
                        click_locator_with_fallback(upload_tab, "Upload Local")
                    else:
                        upload_text = (
                            page.locator("div, span").filter(has_text="本地上传").last
                        )
                        click_locator_with_fallback(upload_text, "本地上传")
                    time.sleep(1)

                    file_input = page.locator("input[type='file']").first
                    file_input.set_input_files(cover_image_path)

                    confirm_btn = page.locator(
                        "button[data-e2e='imageUploadConfirm-btn']"
                    )
                    try:
                        confirm_btn.wait_for(state="visible", timeout=20000)
                        time.sleep(1)
                        click_locator_with_fallback(confirm_btn, "Confirm Cover")
                    except Exception:
                        click_button_by_text(page, ["确定", "确认"], "Confirm Cover")
                    time.sleep(2)
                    take_screenshot("cover_uploaded")
                except Exception as e:
                    return PublishResult(False, "cover_upload_failed", str(e))

            elif no_cover:
                print("🖼️ Selecting 'No Cover' mode...")
                try:
                    no_cover_loc = (
                        page.locator("div, span, label").filter(has_text="无封面").last
                    )
                    if no_cover_loc.is_visible():
                        no_cover_loc.click()
                    else:
                        page.locator("input[type='radio'][value='0']").click()
                    time.sleep(1)
                except Exception:
                    pass

            # 4. Final Publish Step
            if mode == "auto":
                print("🚀 Auto-publishing article...")
                take_screenshot("before_publish")

                initial_btn = page.locator("button").filter(has_text="预览并发布").last
                if not initial_btn.is_visible():
                    initial_btn = page.locator("button").filter(has_text="发布").last

                if initial_btn.is_visible() and initial_btn.is_enabled():
                    initial_btn.click()
                else:
                    page.evaluate("document.querySelector('.publish-btn')?.click()")

                time.sleep(8)
                final_btn = page.locator(".publish-btn-last").first
                if final_btn.is_visible():
                    final_btn.click()
                else:
                    modal_confirm = (
                        page.locator(".byte-modal .byte-btn-primary")
                        .filter(has_text="确定")
                        .or_(
                            page.locator(".byte-modal .byte-btn-primary").filter(
                                has_text="确认发布"
                            )
                        )
                        .last
                    )
                    if modal_confirm.is_visible():
                        modal_confirm.click()

                success_indicator = detect_publish_success(page, timeout_seconds=20)
                take_screenshot("final_result")
                if success_indicator:
                    return PublishResult(
                        True,
                        "published",
                        f"Published successfully: {success_indicator}",
                    )
                return PublishResult(
                    False,
                    "publish_unconfirmed",
                    "Final button clicked but no confirmation found",
                )

            else:
                print(
                    "✅ Manual review ready: draft filled into Toutiao Creator Studio."
                )
                print(
                    "   The article tab is open in Chrome. You can review and click Publish directly."
                )
                if event_callback:
                    event_callback(
                        {"ok": True, "status": "awaiting_manual_review", "mode": mode}
                    )
                return PublishResult(
                    True,
                    "manual_review_ready",
                    "Draft prepared in Chrome, ready for review",
                )

        except Exception as e:
            print(f"❌ Publish failed: {e}", file=sys.stderr)
            return PublishResult(False, "publish_failed", str(e))
        finally:
            if session:
                session.close()


app = App(
    name="toutiao-article",
    help="Toutiao Long-form Article Publisher",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.2.0",
)


@app.default
def main_command(
    *,
    title: Annotated[str | None, Parameter(help="Article title (2-30 chars)")] = None,
    content_file: Annotated[
        Path | None,
        Parameter(
            name=["--content-file", "--content"], help="Path to Markdown article file"
        ),
    ] = None,
    content_text: Annotated[
        str | None, Parameter(help="Direct Markdown or text body")
    ] = None,
    cover: Annotated[str | None, Parameter(help="Path to local cover image")] = None,
    no_cover: Annotated[
        bool, Parameter(help="Select 'No Cover' option explicitly")
    ] = False,
    mode: Annotated[
        Literal["manual", "auto", "validate"],
        Parameter(help="Operation mode: manual (default), auto, or validate"),
    ] = "manual",
    headless: Annotated[
        bool, Parameter(help="Run browser in headless mode (auto mode only)")
    ] = False,
    raw: Annotated[
        bool, Parameter(help="Paste content as plain text without Markdown conversion")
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
    """Publish long-form articles to Toutiao with Markdown formatting, inline images, and cover support."""
    output_context = (
        contextlib.redirect_stdout(sys.stderr) if json else contextlib.nullcontext()
    )

    def emit_event(data: dict):
        if json:
            print(json_lib.dumps(data, ensure_ascii=False))

    with output_context:
        try:
            article = prepare_article(
                title=title,
                content_file=content_file,
                content_text=content_text,
                cover_image_path=cover,
                mode=mode,
                headless=headless,
                no_cover=no_cover,
                raw=raw,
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
                    "message": f"Preflight passed with {len(article.images)} inline image(s)",
                    "mode": mode,
                }
            )
            sys.exit(EXIT_OK)

        res = publish_article_flow(
            article=article,
            mode=mode,
            headless=headless,
            no_cover=no_cover,
            cdp_url=cdp_url,
            debug_screenshots=debug_screenshots,
            debug_dir=debug_dir,
            event_callback=emit_event,
        )

    emit_event(
        {"ok": res.ok, "status": res.status, "message": res.message, "mode": mode}
    )
    sys.exit(EXIT_OK if res.ok else EXIT_FAILURE)


def main():
    app()


if __name__ == "__main__":
    main()
