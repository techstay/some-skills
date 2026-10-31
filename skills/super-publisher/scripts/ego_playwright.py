"""Playwright-compatible Ego Lite adapter for super-publisher.

Provides ``EgoContext``, ``EgoPage``, and ``EgoLocator`` backed by an Ego Lite
TaskSpace (``ego-browser nodejs``). Because Ego Lite persists ``spaceId`` and
page label ``p1`` across invocations, each operation runs a short script
against that space and returns its JSON result.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ego_browser import EgoError, run_ego_script

# DOM helper injected into page.evaluate calls to resolve chained locators.
_RESOLVE_HELPER_JS = r"""
const isVisible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) {
    return false;
  }
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
};

const queryByText = (needle) => {
  const all = Array.from(document.querySelectorAll("body *"));
  const matches = all.filter((el) => {
    const t = (el.innerText || el.textContent || "").trim();
    return t.includes(needle);
  });
  return matches.filter(
    (el) => !Array.from(el.children).some((child) => matches.includes(child))
  );
};

const resolveSteps = (steps) => {
  let els = [];
  for (const step of steps) {
    if (step.op === "css") {
      if (step.selector.startsWith("text=")) {
        const raw = step.selector.slice(5).trim().replace(/^["']|["']$/g, "");
        els = queryByText(raw);
      } else {
        els = Array.from(document.querySelectorAll(step.selector));
      }
    } else if (step.op === "placeholder") {
      const candidates = Array.from(
        document.querySelectorAll("input[placeholder], textarea[placeholder]")
      );
      els = candidates.filter((el) => {
        const ph = el.getAttribute("placeholder") || "";
        return step.exact ? ph === step.text : ph.includes(step.text);
      });
    } else if (step.op === "filter") {
      els = els.filter((el) =>
        (el.innerText || el.textContent || "").includes(step.has_text)
      );
    } else if (step.op === "or") {
      const other = resolveSteps(step.other);
      for (const item of other) {
        if (!els.includes(item)) els.push(item);
      }
    } else if (step.op === "nth") {
      if (els.length === 0) {
        els = [];
      } else if (step.index === -1) {
        els = [els[els.length - 1]];
      } else {
        els = step.index >= 0 && step.index < els.length ? [els[step.index]] : [];
      }
    }
  }
  return els;
};
"""

_OPEN_SPACE_JS = """
const task = await taskSpace(PARAMS.name);
const page = task.page("p1");
emit({ spaceId: task.spaceId, pageLabel: page.label, url: await page.url() });
"""

_FINISH_SPACE_JS = """
const entries = await listTaskSpaces();
const entry = entries.find((s) => s.id === PARAMS.spaceId);
if (entry) {
  const task = entry.ownership === "agentDelegatedToUser"
    ? await takeOverTaskSpace(PARAMS.spaceId)
    : entry.ownership === "user"
      ? await claimTaskSpace(PARAMS.spaceId)
      : await taskSpace(PARAMS.spaceId);
  await task.finish({ keep: PARAMS.keep ? [PARAMS.pageLabel] : [] });
}
emit({ closed: true });
"""

_RESUME_TASK_SNIPPET = """
const _entries = await listTaskSpaces();
const _entry = _entries.find((s) => s.id === PARAMS.spaceId);
const task = _entry && _entry.ownership === "agentDelegatedToUser"
  ? await takeOverTaskSpace(PARAMS.spaceId)
  : await taskSpace(PARAMS.spaceId);
const page = task.page(PARAMS.pageLabel);
"""


@dataclass
class EgoResponse:
    url: str
    status: int
    ok: bool


class EgoRequestContext:
    def __init__(self, page: EgoPage) -> None:
        self._page = page

    def get(
        self, url: str, timeout: int = 10000, fail_on_status_code: bool = False
    ) -> EgoResponse:
        js = (
            _RESUME_TASK_SNIPPET
            + """
const r = await page.fetch(PARAMS.url, { timeout: PARAMS.timeout });
emit({ url: r.url || PARAMS.url, status: r.status || 0, ok: Boolean(r.ok) });
"""
        )
        res = self._page._run(js, {"url": url, "timeout": timeout})
        if fail_on_status_code and not res.get("ok"):
            raise EgoError(f"GET {url} failed with HTTP {res.get('status')}")
        return EgoResponse(
            url=str(res.get("url") or url),
            status=int(res.get("status") or 0),
            ok=bool(res.get("ok")),
        )


class EgoKeyboard:
    def __init__(self, page: EgoPage) -> None:
        self._page = page

    def press(self, key: str) -> None:
        # Normalize single-letter chords such as Control+A -> Control+KeyA so
        # Chromium/Ego always dispatches the shortcut.
        normalized = key
        if "+" in key:
            parts = key.split("+")
            if len(parts[-1]) == 1 and parts[-1].isalpha():
                parts[-1] = parts[-1].lower()
                normalized = "+".join(parts)
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.keyboard.press(PARAMS.key);
emit({ ok: true });
"""
        )
        self._page._run(js, {"key": normalized})

    def insert_text(self, text: str) -> None:
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.keyboard.insertText(PARAMS.text);
emit({ ok: true });
"""
        )
        self._page._run(js, {"text": text})

    def paste(self) -> None:
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.keyboard.paste();
emit({ ok: true });
"""
        )
        self._page._run(js, {})


class EgoLocator:
    """Playwright-compatible chained locator backed by Ego Lite."""

    def __init__(self, page: EgoPage, steps: list[dict[str, Any]]) -> None:
        self._page = page
        self._steps = steps

    @property
    def first(self) -> EgoLocator:
        return EgoLocator(self._page, [*self._steps, {"op": "nth", "index": 0}])

    @property
    def last(self) -> EgoLocator:
        return EgoLocator(self._page, [*self._steps, {"op": "nth", "index": -1}])

    def nth(self, index: int) -> EgoLocator:
        return EgoLocator(self._page, [*self._steps, {"op": "nth", "index": index}])

    def filter(self, *, has_text: str) -> EgoLocator:
        return EgoLocator(
            self._page, [*self._steps, {"op": "filter", "has_text": has_text}]
        )

    def or_(self, other: EgoLocator) -> EgoLocator:
        return EgoLocator(
            self._page, [*self._steps, {"op": "or", "other": other._steps}]
        )

    def _eval_on_steps(self, body_js: str, extra: dict | None = None) -> Any:
        js = (
            _RESUME_TASK_SNIPPET
            + """
const value = await page.evaluate((payload) => {
  const { steps, extra } = payload;
"""
            + _RESOLVE_HELPER_JS
            + body_js
            + """
}, { steps: PARAMS.steps, extra: PARAMS.extra });
emit({ value });
"""
        )
        res = self._page._run(js, {"steps": self._steps, "extra": extra or {}})
        return res.get("value")

    def count(self) -> int:
        return int(self._eval_on_steps("return resolveSteps(steps).length;") or 0)

    def is_visible(self) -> bool:
        return bool(self._eval_on_steps("return isVisible(resolveSteps(steps)[0]);"))

    def is_enabled(self) -> bool:
        return bool(
            self._eval_on_steps(
                """
const el = resolveSteps(steps)[0];
return Boolean(el && !el.disabled && el.getAttribute("aria-disabled") !== "true");
"""
            )
        )

    def inner_text(self) -> str:
        return str(
            self._eval_on_steps(
                """
const el = resolveSteps(steps)[0];
return el ? (el.innerText ?? el.textContent ?? "") : "";
"""
            )
            or ""
        )

    def scroll_into_view_if_needed(self) -> None:
        self._eval_on_steps(
            """
const el = resolveSteps(steps)[0];
if (el) el.scrollIntoView({ block: "center" });
return true;
"""
        )

    def clear(self) -> None:
        self._eval_on_steps(
            """
const el = resolveSteps(steps)[0];
if (!el) return false;
el.focus();
if ("value" in el) {
  el.value = "";
} else if (el.isContentEditable) {
  el.innerHTML = "";
}
el.dispatchEvent(new Event("input", { bubbles: true }));
el.dispatchEvent(new Event("change", { bubbles: true }));
return true;
"""
        )

    def dispatch_event(self, event_type: str) -> None:
        self._eval_on_steps(
            """
const el = resolveSteps(steps)[0];
if (el) el.dispatchEvent(new Event(extra.eventType, { bubbles: true }));
return true;
""",
            {"eventType": event_type},
        )

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        return self._eval_on_steps(
            """
const el = resolveSteps(steps)[0];
if (!el) throw new Error("Locator matched no element");
const fn = (0, eval)(extra.code);
return typeof fn === "function" ? fn(el, extra.arg) : fn;
""",
            {"code": expression, "arg": arg},
        )

    def wait_for(self, state: str = "visible", timeout: int = 20000) -> None:
        deadline = time.time() + timeout / 1000.0
        while time.time() < deadline:
            vis = self.is_visible()
            if (state == "visible" and vis) or (state == "hidden" and not vis):
                return
            time.sleep(0.5)
        raise TimeoutError(f"Locator wait_for({state}) timed out after {timeout}ms")

    def click(self, timeout: int = 3000, force: bool = False) -> None:
        uid = f"ego-{uuid.uuid4().hex[:10]}"
        js = (
            _RESUME_TASK_SNIPPET
            + """
const tagged = await page.evaluate((payload) => {
  const { steps, uid, force } = payload;
"""
            + _RESOLVE_HELPER_JS
            + """
  const el = resolveSteps(steps)[0];
  if (!el) return { found: false };
  el.scrollIntoView({ block: "center" });
  if (force) {
    el.click();
    return { found: true, clickedInDom: true };
  }
  el.setAttribute("data-ego-target", uid);
  return { found: true, clickedInDom: false };
}, { steps: PARAMS.steps, uid: PARAMS.uid, force: PARAMS.force });

if (!tagged.found) {
  throw new Error("Locator click target not found");
}
if (!tagged.clickedInDom) {
  try {
    await page.click('[data-ego-target="' + PARAMS.uid + '"]', { timeout: PARAMS.timeout });
  } catch (err) {
    await page.evaluate((uid) => {
      const el = document.querySelector('[data-ego-target="' + uid + '"]');
      if (el) el.click();
    }, PARAMS.uid);
  } finally {
    await page.evaluate((uid) => {
      const el = document.querySelector('[data-ego-target="' + uid + '"]');
      if (el) el.removeAttribute("data-ego-target");
    }, PARAMS.uid);
  }
}
emit({ ok: true });
"""
        )
        self._page._run(
            js,
            {
                "steps": self._steps,
                "uid": uid,
                "timeout": timeout,
                "force": force,
            },
        )

    def fill(self, value: str) -> None:
        uid = f"ego-{uuid.uuid4().hex[:10]}"
        js = (
            _RESUME_TASK_SNIPPET
            + """
const found = await page.evaluate((payload) => {
  const { steps, uid } = payload;
"""
            + _RESOLVE_HELPER_JS
            + """
  const el = resolveSteps(steps)[0];
  if (!el) return false;
  el.scrollIntoView({ block: "center" });
  el.setAttribute("data-ego-target", uid);
  return true;
}, { steps: PARAMS.steps, uid: PARAMS.uid });

if (!found) {
  throw new Error("Locator fill target not found");
}
try {
  await page.fill('[data-ego-target="' + PARAMS.uid + '"]', PARAMS.value);
} catch (err) {
  await page.evaluate((payload) => {
    const el = document.querySelector('[data-ego-target="' + payload.uid + '"]');
    if (!el) return;
    el.focus();
    const proto = el.tagName === "TEXTAREA"
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, payload.value);
    else el.value = payload.value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }, { uid: PARAMS.uid, value: PARAMS.value });
} finally {
  await page.evaluate((uid) => {
    const el = document.querySelector('[data-ego-target="' + uid + '"]');
    if (el) el.removeAttribute("data-ego-target");
  }, PARAMS.uid);
}
emit({ ok: true });
"""
        )
        self._page._run(js, {"steps": self._steps, "uid": uid, "value": value})

    def set_input_files(self, files: str | list[str]) -> None:
        raw_list = [files] if isinstance(files, (str, Path)) else list(files)
        paths = [Path(f).expanduser().resolve().as_posix() for f in raw_list]
        uid = f"ego-{uuid.uuid4().hex[:10]}"
        js = (
            _RESUME_TASK_SNIPPET
            + """
const found = await page.evaluate((payload) => {
  const { steps, uid } = payload;
"""
            + _RESOLVE_HELPER_JS
            + """
  const el = resolveSteps(steps)[0];
  if (!el) return false;
  el.setAttribute("data-ego-target", uid);
  return true;
}, { steps: PARAMS.steps, uid: PARAMS.uid });

if (!found) {
  throw new Error("File input element not found");
}
try {
  await page.setInputFiles('[data-ego-target="' + PARAMS.uid + '"]', PARAMS.paths);
} finally {
  await page.evaluate((uid) => {
    const el = document.querySelector('[data-ego-target="' + uid + '"]');
    if (el) el.removeAttribute("data-ego-target");
  }, PARAMS.uid);
}
emit({ ok: true });
"""
        )
        self._page._run(js, {"steps": self._steps, "uid": uid, "paths": paths})


class EgoPage:
    """Playwright-compatible Page backed by an Ego Lite TaskSpace."""

    is_ego: bool = True

    def __init__(self, space_id: int, page_label: str = "p1") -> None:
        self.space_id = space_id
        self.page_label = page_label
        self.keyboard = EgoKeyboard(self)

    def _run(
        self, body: str, extra_params: dict | None = None, timeout: float = 120
    ) -> dict:
        params = {"spaceId": self.space_id, "pageLabel": self.page_label}
        if extra_params:
            params.update(extra_params)
        return run_ego_script(body, params, timeout=timeout)

    @property
    def url(self) -> str:
        js = _RESUME_TASK_SNIPPET + "emit({ url: await page.url() });"
        return str(self._run(js, timeout=30).get("url") or "")

    def goto(self, url: str, timeout: int = 60000, wait_until: str = "load") -> None:
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.goto(PARAMS.url, { timeout: PARAMS.timeout, waitUntil: PARAMS.waitUntil });
emit({ url: await page.url() });
"""
        )
        self._run(
            js,
            {"url": url, "timeout": timeout, "waitUntil": wait_until},
            timeout=max(120.0, timeout / 1000.0 + 30.0),
        )

    def wait_for_load_state(self, state: str = "load", timeout: int = 30000) -> None:
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.waitForLoadState(PARAMS.state, { timeout: PARAMS.timeout });
emit({ ok: true });
"""
        )
        self._run(js, {"state": state, "timeout": timeout})

    def wait_for_selector(
        self, selector: str, timeout: int = 5000, state: str = "visible"
    ) -> None:
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.waitForSelector(PARAMS.selector, { timeout: PARAMS.timeout, state: PARAMS.state });
emit({ ok: true });
"""
        )
        self._run(js, {"selector": selector, "timeout": timeout, "state": state})

    def wait_for_timeout(self, ms: int) -> None:
        time.sleep(max(0.0, ms / 1000.0))

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        js = (
            _RESUME_TASK_SNIPPET
            + """
const value = await page.evaluate((payload) => {
  const fn = (0, eval)(payload.code);
  return typeof fn === "function" ? fn(payload.arg) : fn;
}, { code: PARAMS.code, arg: PARAMS.arg });
emit({ value });
"""
        )
        return self._run(js, {"code": expression, "arg": arg}).get("value")

    def locator(self, selector: str) -> EgoLocator:
        return EgoLocator(self, [{"op": "css", "selector": selector}])

    def get_by_placeholder(self, text: str, exact: bool = False) -> EgoLocator:
        return EgoLocator(self, [{"op": "placeholder", "text": text, "exact": exact}])

    def screenshot(self, path: str) -> None:
        posix_path = Path(path).expanduser().resolve().as_posix()
        js = (
            _RESUME_TASK_SNIPPET
            + """
await page.screenshot({ path: PARAMS.path });
emit({ ok: true });
"""
        )
        self._run(js, {"path": posix_path})

    def close(self) -> None:
        # Handled at the TaskSpace level via EgoContext.finish().
        pass


class EgoContext:
    """Playwright-compatible BrowserContext backed by an Ego Lite TaskSpace."""

    is_ego: bool = True

    def __init__(self, page: EgoPage) -> None:
        self.page = page
        self.request = EgoRequestContext(page)

    @property
    def pages(self) -> list[EgoPage]:
        return [self.page]

    def hand_off_and_wait_for_control(self, timeout_seconds: float = 300) -> bool:
        """Hand the Ego Lite task space to the user and wait until they resume."""
        print(
            "  💡 Ego Lite: control handed to you — complete login in the open tab, "
            "then click Continue/Resume in Ego Lite to hand control back."
        )
        js = """
const task = await taskSpace(PARAMS.spaceId);
let ok = false;
try {
  await task.handOff();
  await task.waitForControl({ interval: 2000, timeout: PARAMS.timeoutMs });
  ok = true;
} catch (e) {
  ok = false;
}
emit({ ok });
"""
        res = run_ego_script(
            js,
            {
                "spaceId": self.page.space_id,
                "timeoutMs": int(timeout_seconds * 1000),
            },
            timeout=timeout_seconds + 60,
        )
        return bool(res.get("ok"))

    def storage_state(self, path: str | None = None) -> dict:
        js = (
            _RESUME_TASK_SNIPPET
            + """
const r = await page.cdp("Network.getAllCookies", {});
emit({ cookies: r.cookies || [] });
"""
        )
        cookies = self.page._run(js).get("cookies", [])
        state = {"cookies": cookies, "origins": []}
        if path:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        return state

    def finish(self, keep_page_open: bool) -> None:
        try:
            run_ego_script(
                _FINISH_SPACE_JS,
                {
                    "spaceId": self.page.space_id,
                    "pageLabel": self.page.page_label,
                    "keep": bool(keep_page_open),
                },
                timeout=30,
            )
        except Exception:
            pass

    def close(self) -> None:
        self.finish(keep_page_open=False)


def create_ego_context(
    task_name: str = "super-publisher",
) -> tuple[EgoContext, EgoPage]:
    """Open a fresh Ego Lite TaskSpace and return ``(context, page)``."""
    res = run_ego_script(
        _OPEN_SPACE_JS,
        {"name": f"{task_name} {int(time.time() * 1000)}"},
        timeout=60,
    )
    page = EgoPage(
        space_id=int(res["spaceId"]),
        page_label=str(res.get("pageLabel") or "p1"),
    )
    ctx = EgoContext(page)
    return ctx, page
