# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "httpx[http2]>=0.28.0",
#     "beautifulsoup4>=4.13.0",
#     "loguru>=0.7.0",
#     "python-dotenv>=1.2.2",
#     "playwright>=1.55.0",
# ]
# ///

"""Search and download subtitles from assrt.net and SubHD.

Sources:
  - assrt.net  : official JSON API (https://assrt.net/api/doc), token required.
  - subhd.tv   : undocumented web endpoints reverse-engineered from the site
                 JavaScript (no login required as of 2026-09):
                   GET  /search/{keyword}[/{page}]        server-rendered results
                   POST /api/sub/prepare-download         {sid} -> {url: /down/{sid}}
                   GET  /down/{sid}                       temporary download page
                   POST /api/sub/down                     {sid} -> {url: real file}
                 If Cloudflare blocks the plain HTTP path, `--via cdp` re-runs the
                 exact same request chain through an existing Chrome session
                 (remote debugging; the endpoint is read from the
                 DevToolsActivePort file) so the browser's cookies/ clearance apply.

Subcommands:
  search   - search both sources (or one) and print a result list
  detail   - show metadata for one subtitle id
  download - download the subtitle archive for one id
  quota    - show the assrt API quota for the configured token

Failure policy: API errors are reported verbatim and the command stops; there are
no silent retries, no key switching, and no endpoint fallbacks.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, unquote, urlparse

import httpx
from cyclopts import App, Parameter
from dotenv import load_dotenv
from loguru import logger

load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Log to stderr only; stdout is reserved for command output.
logger.remove()
logger.add(sys.stderr, level="INFO", format="{time:HH:mm:ss} | {level:<7} | {message}")

SKILL_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = SKILL_DIR / "output"

ASSRT_API_BASE = "https://api.assrt.net"
SUBHD_DEFAULT_BASE = os.getenv("SUBHD_BASE_URL", "https://subhd.tv")


def _candidate_user_data_dirs() -> list[Path]:
    """Chrome/Edge user-data directories that may hold DevToolsActivePort."""
    dirs: list[Path] = []
    custom = os.getenv("CHROME_USER_DATA_DIR", "").strip()
    if custom:
        dirs.append(Path(custom).expanduser())
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        dirs.extend(
            [
                local / "Google" / "Chrome" / "User Data",
                local / "Microsoft" / "Edge" / "User Data",
            ]
        )
    elif sys.platform == "darwin":
        app = home / "Library" / "Application Support"
        dirs.extend([app / "Google" / "Chrome", app / "Microsoft Edge"])
    else:
        config = home / ".config"
        dirs.extend([config / "google-chrome", config / "chromium"])
    unique: list[Path] = []
    for d in dirs:
        if d not in unique:
            unique.append(d)
    return unique


def _read_devtools_active_port(
    user_data_dir: Path,
) -> tuple[int, str | None] | None:
    """Parse ``DevToolsActivePort`` in a user-data dir.

    Returns ``(port, ws_path)`` where ``ws_path`` is the secret browser
    WebSocket path (Chrome 136+); ``None`` ws_path means legacy HTTP ``/json``
    discovery is available.
    """
    port_file = Path(user_data_dir) / "DevToolsActivePort"
    try:
        lines = port_file.read_text(encoding="utf-8").splitlines()
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ""
    except (OSError, ValueError, IndexError):
        return None
    if ws_path and not ws_path.startswith("/"):
        ws_path = f"/devtools/browser/{ws_path}"
    return port, (ws_path or None)


def _tcp_reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _normalize_cdp_url(raw: str) -> str:
    """Normalize a user-supplied CDP value (port number, host, or full URL)."""
    raw = raw.strip()
    if raw.isdigit():
        return f"http://localhost:{raw}"
    if not raw.startswith(("http://", "https://", "ws://", "wss://")):
        return f"http://{raw}"
    return raw


def resolve_cdp_url(value: str | None = None) -> str:
    """Resolve the Chrome CDP endpoint URL for ``--via cdp``.

    Precedence: explicit CLI value > ``CDP_URL`` / ``CHROME_CDP_URL`` /
    ``SUBHD_CDP_URL`` env > the ``DevToolsActivePort`` file (dynamic port plus
    the secret browser ws path on Chrome 136+) > legacy
    ``http://localhost:9222``.
    """
    raw = (value or "").strip()
    if not raw:
        for env_var in ("CDP_URL", "CHROME_CDP_URL", "SUBHD_CDP_URL"):
            env_val = os.getenv(env_var)
            if env_val and env_val.strip():
                raw = env_val.strip()
                break
    if not raw:
        for data_dir in _candidate_user_data_dirs():
            parsed = _read_devtools_active_port(data_dir)
            if not parsed:
                continue
            port, ws_path = parsed
            if _tcp_reachable("127.0.0.1", port):
                if ws_path:
                    return f"ws://127.0.0.1:{port}{ws_path}"
                return f"http://127.0.0.1:{port}"
        raw = "http://localhost:9222"
    return _normalize_cdp_url(raw)


UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

LANG_KEYWORDS = {
    "simplified": ["简体", "简中"],
    "traditional": ["繁体", "繁中"],
    "english": ["英语", "英文", "英字"],
    "bilingual": ["双语"],
}


class AssrtError(RuntimeError):
    """assrt API returned a non-zero status or an unusable payload."""


class SubhdError(RuntimeError):
    """SubHD endpoint returned an error, a challenge page, or an unexpected payload."""


# ---------------------------------------------------------------------------
# assrt.net (official API, https://assrt.net/api/doc)
# ---------------------------------------------------------------------------

ASSRT_STATUS = {
    1: "no such user",
    101: "length of keyword must be longer than 3",
    20000: "your request is missing essential arguments",
    20001: "invalid token",
    20400: "API endpoint not found",
    20900: "subtitle not found",
    30000: "server is encountering errors",
    30001: "database is unavailable",
    30002: "search engine is unavailable",
    30300: "API is temporarily unavailable",
    30900: "you are exceeding request limits",
}


def _assrt_token() -> str:
    token = os.getenv("ASSRT_TOKEN", "").strip()
    if not token:
        logger.error(
            "ASSRT_TOKEN is not set. Register at https://assrt.net/user/register.xml "
            "and copy the token from https://assrt.net/usercp.php into scripts/.env"
        )
        sys.exit(2)
    return token


def _assrt_get(path: str, **params) -> dict:
    params["token"] = _assrt_token()
    try:
        resp = httpx.get(
            f"{ASSRT_API_BASE}{path}",
            params=params,
            timeout=20,
            headers={"User-Agent": UA},
        )
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPError as e:
        raise AssrtError(f"HTTP request failed: {e}") from e
    except ValueError as e:
        raise AssrtError(f"non-JSON response from {path}: {resp.text[:200]!r}") from e
    status = data.get("status", -1)
    if status != 0:
        raise AssrtError(
            f"assrt API error {status}: {ASSRT_STATUS.get(status, 'unknown error')}"
        )
    return data


def _assrt_record(s: dict) -> dict:
    return {
        "source": "assrt",
        "id": str(s.get("id", "")),
        "title": (s.get("native_name") or "").replace("/", " / "),
        "version": s.get("videoname") or "",
        "lang": (s.get("lang") or {}).get("desc", ""),
        "format": s.get("subtype") or "",
        "size": "",
        "downloads": "",
        "upload_time": s.get("upload_time") or "",
        "group": s.get("release_site") or "",
        "uploader": "",
        "vote": s.get("vote_score", 0),
        "url": f"https://assrt.net/sub/{s['id']}" if s.get("id") else "",
    }


def assrt_search(query: str, limit: int, no_muxer: bool) -> list[dict]:
    subs: list[dict] = []
    pos = 0
    while len(subs) < limit:
        cnt = min(15, limit - len(subs))  # assrt returns at most 15 per request
        params: dict = {"q": query, "cnt": cnt, "pos": pos}
        if no_muxer:
            params["no_muxer"] = 1
        data = _assrt_get("/v1/sub/search", **params)
        batch = data.get("sub", {}).get("subs", [])
        if not batch:
            break
        subs.extend(batch)
        if len(batch) < cnt:
            break
        pos += len(batch)
    return [_assrt_record(s) for s in subs[:limit]]


def assrt_detail(sub_id: str) -> dict:
    data = _assrt_get("/v1/sub/detail", id=sub_id)
    subs = data.get("sub", {}).get("subs", [])
    if not subs:
        raise AssrtError(f"subtitle {sub_id} not found")
    return subs[0]


def assrt_quota() -> int:
    data = _assrt_get("/v1/user/quota")
    return data.get("user", {}).get("quota", -1)


# ---------------------------------------------------------------------------
# SubHD (undocumented web endpoints, reverse-engineered from /public/js/subhd.js)
# ---------------------------------------------------------------------------


def _subhd_client(base: str) -> httpx.Client:
    """HTTP/2 client for SubHD. The site sits behind Cloudflare and rejects many
    plain HTTP/1.1 bot clients (hrequests/requests get 403 on POST); httpx with
    HTTP/2 enabled passes."""
    return httpx.Client(
        base_url=base,
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=30,
        follow_redirects=True,
        http2=True,
    )


def _subhd_get(
    client: httpx.Client, path: str, referer: str | None = None
) -> httpx.Response:
    headers = {"Referer": referer} if referer else {}
    resp = client.get(path, headers=headers)
    if resp.status_code >= 400:
        raise SubhdError(f"GET {path} returned HTTP {resp.status_code}")
    return resp


def _subhd_post_json(
    client: httpx.Client, path: str, payload: dict, referer: str
) -> dict:
    resp = client.post(path, json=payload, headers={"Referer": referer})
    if resp.status_code >= 400:
        raise SubhdError(
            f"POST {path} returned HTTP {resp.status_code}: {resp.text[:200]}"
        )
    try:
        return resp.json()
    except ValueError as e:
        raise SubhdError(f"POST {path} returned non-JSON: {resp.text[:200]!r}") from e


def _check_subhd_html(text: str, ctx: str) -> None:
    # A real Cloudflare challenge shows "Just a moment" and embeds "cf-chl".
    # Do NOT match "challenge-platform": that beacon script is injected into
    # every normal SubHD page as well.
    if "Just a moment" in text or "cf-chl" in text:
        raise SubhdError(
            f"SubHD returned a Cloudflare challenge for {ctx}. "
            "The plain HTTP path is blocked right now; retry later or use --via cdp."
        )


def _parse_subhd_search(html: str, base: str) -> list[dict]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    records: list[dict] = []
    seen: set[str] = set()
    for desc_anchor in soup.select("div.view-text a[href^='/a/']"):
        m = re.fullmatch(r"/a/([A-Za-z0-9]+)", desc_anchor.get("href", ""))
        if not m:
            continue
        sid = m.group(1)
        if sid in seen:
            continue
        seen.add(sid)

        entry = desc_anchor.find_parent("div", class_="clearfix") or desc_anchor.parent
        tag_div = entry.select_one("div.text-truncate") if entry else None
        tags: list[str] = []
        fmts: list[str] = []
        if tag_div:
            label = tag_div.select_one("span.rounded")
            if label:
                tags.append(label.get_text(strip=True))
            tags += [s.get_text(strip=True) for s in tag_div.select("span.fw-bold")]
            fmts = [
                s.get_text(strip=True) for s in tag_div.select("span.text-secondary")
            ]
        info_spans = entry.select("div.pt-2 span.align-text-top") if entry else []
        size = info_spans[0].get_text(strip=True) if len(info_spans) > 0 else ""
        downloads = info_spans[1].get_text(strip=True) if len(info_spans) > 1 else ""
        time_tag = entry.select_one("time") if entry else None
        upload_time = (time_tag.get("datetime", "") or "")[:10] if time_tag else ""
        uploader_tag = entry.select_one("div.pt-1 a[href^='/u/']") if entry else None
        group_tag = entry.select_one("div.float-end a[href^='/zu/']") if entry else None

        block = desc_anchor.find_parent("div", class_="bg-white")
        img = block.select_one("img[alt]") if block else None

        records.append(
            {
                "source": "subhd",
                "id": sid,
                "title": (img.get("alt", "") or "").strip() if img else "",
                "version": desc_anchor.get_text(strip=True),
                "lang": " ".join(tags),
                "format": "/".join(fmts),
                "size": size,
                "downloads": downloads,
                "upload_time": upload_time,
                "group": group_tag.get_text(strip=True) if group_tag else "",
                "uploader": uploader_tag.get_text(strip=True) if uploader_tag else "",
                "vote": 0,
                "url": f"{base}/a/{sid}",
            }
        )
    return records


def subhd_search(query: str, limit: int, base: str) -> list[dict]:
    records: list[dict] = []
    page = 1
    with _subhd_client(base) as client:
        while len(records) < limit and page <= 20:
            path = f"/search/{quote(query)}"
            if page > 1:
                path += f"/{page}"
            resp = _subhd_get(client, path)
            _check_subhd_html(resp.text, path)
            batch = _parse_subhd_search(resp.text, base)
            if not batch:
                if "view-text" not in resp.text:
                    raise SubhdError(
                        f"{path} returned a page skeleton without result entries "
                        "(transient Cloudflare interstitial); retry once or use --via cdp."
                    )
                break
            records.extend(batch)
            page += 1
    return records[:limit]


def _subhd_down_basename(html: str) -> str:
    m = re.search(r'const baseName = "([^"]+)"', html)
    return m.group(1).strip() if m else ""


def _subhd_resolve_download(
    client: httpx.Client, sid: str, base: str
) -> tuple[str, str]:
    """Run the 4-step SubHD download chain and return (file_url, basename)."""
    resp = _subhd_get(client, f"/a/{sid}")
    _check_subhd_html(resp.text, f"/a/{sid}")
    if "subtitle-prepare-download" not in resp.text:
        raise SubhdError(
            f"/a/{sid} loaded but has no download button "
            "(subtitle not found, or a transient Cloudflare interstitial); "
            "check the id, retry once, or use --via cdp"
        )

    data = _subhd_post_json(
        client, "/api/sub/prepare-download", {"sid": sid}, f"{base}/a/{sid}"
    )
    down_path = data.get("url", "")
    if not data.get("success") or not str(down_path).startswith("/down/"):
        raise SubhdError(
            f"prepare-download failed for {sid}: {data.get('msg') or data}"
        )

    resp = _subhd_get(client, down_path, referer=f"{base}/a/{sid}")
    _check_subhd_html(resp.text, down_path)
    if "下载页面已失效" in resp.text:
        raise SubhdError(
            f"the /down page for {sid} reported 'expired' immediately; the session was "
            "rejected. Retry once, or use --via cdp to reuse your Chrome session."
        )
    basename = _subhd_down_basename(resp.text)

    data = _subhd_post_json(client, "/api/sub/down", {"sid": sid}, f"{base}{down_path}")
    if not (data.get("success") and data.get("pass")):
        raise SubhdError(f"/api/sub/down rejected {sid}: {data.get('msg') or data}")
    return data["url"], basename


def subhd_download_api(sid: str, base: str, output_dir: Path) -> Path:
    with _subhd_client(base) as client:
        file_url, basename = _subhd_resolve_download(client, sid, base)
        resp = client.get(file_url, timeout=60)
        if resp.status_code >= 400:
            raise SubhdError(f"file download returned HTTP {resp.status_code}")
        data = resp.content
    ext = Path(urlparse(file_url).path).suffix or ".rar"
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / (_safe_filename(basename or sid) + ext)
    path.write_bytes(data)
    return path


_SUBHD_EGO_JS = """
const task = await taskSpace("subhd download " + Date.now());
const out = { ok: false };
try {
  const page = task.page("p1");
  const base = PARAMS.base, sid = PARAMS.sid;
  const post = (path, body) => page.fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
    timeout: 30000,
  });
  const challenge = (t) => t.includes("Just a moment") || t.includes("cf-chl");

  await page.goto(base + "/a/" + sid, { timeout: 60000 });
  let html = await page.evaluate(() => document.documentElement.outerHTML);
  if (challenge(html)) { out.error = "cloudflare:/a/" + sid; }
  else if (!html.includes("subtitle-prepare-download")) { out.error = "nobutton:/a/" + sid; }
  else {
    const r2 = await post("/api/sub/prepare-download", { sid });
    let d2 = {};
    try { d2 = JSON.parse(r2.body); } catch (e) { out.error = "nonjson:prepare:" + String(r2.body).slice(0, 200); }
    const downPath = d2.url || "";
    if (!out.error && (!d2.success || !String(downPath).startsWith("/down/"))) {
      out.error = "prepare:" + (d2.msg || JSON.stringify(d2));
    }
    if (!out.error) {
      await page.goto(base + downPath, { timeout: 60000 });
      html = await page.evaluate(() => document.documentElement.outerHTML);
      if (challenge(html)) out.error = "cloudflare:" + downPath;
      else {
        const m = html.match(/const baseName = "([^"]+)"/);
        out.basename = m ? m[1].trim() : "";
        const r4 = await post("/api/sub/down", { sid });
        let d4 = {};
        try { d4 = JSON.parse(r4.body); } catch (e) { out.error = "nonjson:down:" + String(r4.body).slice(0, 200); }
        if (!out.error && !(d4.success && d4.pass)) out.error = "down:" + (d4.msg || JSON.stringify(d4));
        if (!out.error) {
          out.fileUrl = d4.url;
          const f = await page.fetch(d4.url, { saveAs: PARAMS.savePath, timeout: 120000 });
          if (!f.ok) out.error = "file:HTTP " + f.status;
          else out.ok = true;
        }
      }
    }
  }
} finally {
  await task.finish({ keep: [] });
}
emit(out);
"""


def subhd_download_ego(sid: str, base: str, output_dir: Path) -> Path:
    """Run the SubHD download chain inside Ego Lite (browser cookies + clearance)."""
    from ego_browser import EgoError, run_ego_script

    output_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = output_dir / f".subhd-{sid}.part"
    try:
        result = run_ego_script(
            _SUBHD_EGO_JS,
            {"base": base, "sid": sid, "savePath": tmp_path.resolve().as_posix()},
            timeout=300,
        )
    except EgoError as e:
        raise SubhdError(f"Ego Lite download failed: {e}") from e

    if not result.get("ok"):
        tmp_path.unlink(missing_ok=True)
        kind, _, detail = str(result.get("error", "unknown error")).partition(":")
        messages = {
            "cloudflare": f"SubHD returned a Cloudflare challenge for {detail} in the Ego Lite session",
            "nobutton": f"{detail} loaded but has no download button (subtitle not found)",
            "prepare": f"prepare-download failed for {sid}: {detail}",
            "down": f"/api/sub/down rejected {sid}: {detail}",
            "file": f"file download returned {detail}",
        }
        raise SubhdError(
            messages.get(kind, f"Ego Lite download failed: {kind} {detail}")
        )

    file_url = result.get("fileUrl", "")
    ext = Path(urlparse(file_url).path).suffix or ".rar"
    path = output_dir / (_safe_filename(result.get("basename") or sid) + ext)
    path.unlink(missing_ok=True)
    tmp_path.replace(path)
    return path


def subhd_download_browser(
    sid: str, base: str, output_dir: Path, cdp_url: str | None
) -> Path:
    """Browser-backed download: Ego Lite first, existing Chrome CDP second.

    Exits with an error (SubhdError) when neither browser is available.
    """
    from ego_browser import ego_available

    ego_error: SubhdError | None = None
    if ego_available():
        logger.info("browser: Ego Lite")
        try:
            return subhd_download_ego(sid, base, output_dir)
        except SubhdError as e:
            # A browser-level failure (not a SubHD answer) may still work via CDP.
            if "Ego Lite download failed" not in str(e):
                raise
            ego_error = e
            logger.warning("{} — trying the CDP browser", e)
    else:
        logger.info("Ego Lite not available — trying the CDP browser")

    try:
        return subhd_download_cdp(sid, base, output_dir, resolve_cdp_url(cdp_url))
    except SubhdError as e:
        prefix = (
            f"{ego_error}; " if ego_error else "Ego Lite is not installed/running; "
        )
        raise SubhdError(f"no usable browser. {prefix}CDP fallback failed: {e}") from e


def subhd_download_cdp(sid: str, base: str, output_dir: Path, cdp_url: str) -> Path:
    """CDP fallback: run the same request chain through the browser's network context."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover - dependency declared in script header
        raise SubhdError(f"playwright is not available: {e}") from e

    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            # Chrome 136+ may show a remote-debugging permission prompt on the
            # first connection; give the user time to click "Allow".
            browser = p.chromium.connect_over_cdp(cdp_url, timeout=60000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            request = context.request

            resp = request.get(f"{base}/a/{sid}")
            if not resp.ok:
                raise SubhdError(
                    f"/a/{sid} returned HTTP {resp.status} in browser session"
                )
            _check_subhd_html(resp.text(), f"/a/{sid}")

            resp = request.post(
                f"{base}/api/sub/prepare-download",
                data=json.dumps({"sid": sid}),
                headers={
                    "Content-Type": "application/json",
                    "Referer": f"{base}/a/{sid}",
                },
            )
            data = resp.json()
            down_path = data.get("url", "")
            if not data.get("success") or not str(down_path).startswith("/down/"):
                raise SubhdError(
                    f"prepare-download failed for {sid}: {data.get('msg') or data}"
                )

            resp = request.get(
                f"{base}{down_path}", headers={"Referer": f"{base}/a/{sid}"}
            )
            _check_subhd_html(resp.text(), down_path)
            basename = _subhd_down_basename(resp.text())

            resp = request.post(
                f"{base}/api/sub/down",
                data=json.dumps({"sid": sid}),
                headers={
                    "Content-Type": "application/json",
                    "Referer": f"{base}{down_path}",
                },
            )
            data = resp.json()
            if not (data.get("success") and data.get("pass")):
                raise SubhdError(
                    f"/api/sub/down rejected {sid}: {data.get('msg') or data}"
                )

            file_url = data["url"]
            resp = request.get(file_url)
            if not resp.ok:
                raise SubhdError(f"file download returned HTTP {resp.status}")

            ext = Path(urlparse(file_url).path).suffix or ".rar"
            path = output_dir / (_safe_filename(basename or sid) + ext)
            path.write_bytes(resp.body())
            return path
    except SubhdError:
        raise
    except Exception as e:
        raise SubhdError(
            f"CDP download failed: {e}. Start Chrome with remote debugging enabled "
            "(its DevToolsActivePort file is auto-discovered) or pass a CDP URL "
            "with --cdp-url."
        ) from e


def subhd_detail(sid: str, base: str) -> dict:
    from bs4 import BeautifulSoup

    with _subhd_client(base) as client:
        resp = _subhd_get(client, f"/a/{sid}")
    _check_subhd_html(resp.text, f"/a/{sid}")
    if "subtitle-prepare-download" not in resp.text:
        raise SubhdError(f"subtitle {sid} not found on {base} (no download button)")

    soup = BeautifulSoup(resp.text, "html.parser")
    info: dict[str, str] = {}
    edition = soup.select_one(".subtitle-edition")
    if edition:
        info["片源版本"] = edition.get_text(" ", strip=True)
    tags_div = soup.select_one(".subtitle-metadata-tags")
    if tags_div:
        info["标签"] = " ".join(
            s.get_text(strip=True)
            for s in tags_div.select("span.rounded, span.fw-bold, span.text-secondary")
        )
    stats = soup.select_one(".subtitle-metadata-stats")
    if stats:
        spans = stats.select("span.align-text-top")
        if len(spans) > 0:
            info["文件大小"] = spans[0].get_text(strip=True)
        if len(spans) > 1:
            info["下载次数"] = spans[1].get_text(strip=True)
        t = stats.select_one("time")
        if t:
            info["发布时间"] = (t.get("datetime", "") or "")[:10]
    pub = soup.select_one(".subtitle-publisher-row a.fw-bold")
    if pub:
        info["发布人"] = pub.get_text(strip=True)
    return {"source": "subhd", "id": sid, "url": f"{base}/a/{sid}", "info": info}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _safe_filename(name: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" ._")
    return stem or "subtitle"


def _save_url(url: str, output_dir: Path, filename: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    with httpx.stream(
        "GET", url, headers={"User-Agent": UA}, timeout=60, follow_redirects=True
    ) as r:
        r.raise_for_status()
        cd = r.headers.get("content-disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
        if m:
            filename = _safe_filename(unquote(m.group(1).strip().strip('"')))
        path = output_dir / filename
        with open(path, "wb") as f:
            f.writelines(r.iter_bytes(1 << 16))
    return path


def _lang_filter(records: list[dict], lang: str | None) -> list[dict]:
    if not lang:
        return records
    key = lang.lower()
    keywords = next(
        (v for k, v in LANG_KEYWORDS.items() if key in (k, k[:4])),
        [lang],
    )
    return [r for r in records if any(k in (r.get("lang") or "") for k in keywords)]


def _render_results(records: list[dict]) -> str:
    if not records:
        return "no subtitles found"
    lines = []
    for i, r in enumerate(records, 1):
        meta = " · ".join(x for x in [r["lang"], r["format"], r["size"]] if x)
        stats = f"↓{r['downloads']}" if r["downloads"] else ""
        tail = " ".join(
            x for x in [stats, r["upload_time"], r["group"] or r["uploader"]] if x
        )
        head = f"{i:>2}. [{r['source']}] {r['id']}  {r['title']}"
        version = f"    {r['version']}" if r["version"] else ""
        lines.append(f"{head}{version}\n      {meta}  {tail}".rstrip())
    return "\n".join(lines) + f"\n\ntotal {len(records)} subtitles"


def _emit(payload: str | dict | list) -> None:
    if isinstance(payload, (dict, list)):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload)


app = App(
    name="subtitle-search",
    help="Search and download subtitles from assrt.net (official API) and SubHD (web API).",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.0.0",
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.command(name="search", help="Search subtitles on assrt.net and/or SubHD.")
def search(
    query: Annotated[
        str, Parameter(help="Search keyword (movie/series name or video filename).")
    ],
    source: Annotated[
        Literal["all", "assrt", "subhd"],
        Parameter(help="Which source to search: all (default), assrt, or subhd."),
    ] = "all",
    lang: Annotated[
        str | None,
        Parameter(
            help="Language filter: simplified / traditional / english / bilingual, or a raw keyword like 韩语."
        ),
    ] = None,
    limit: Annotated[
        int, Parameter(help="Maximum number of results (per source).")
    ] = 15,
    no_muxer: Annotated[
        bool,
        Parameter(
            help="assrt only: strip release-group and video-param info from the query."
        ),
    ] = False,
    base: Annotated[
        str | None,
        Parameter(
            help="SubHD mirror base URL (default: SUBHD_BASE_URL env or https://subhd.tv)."
        ),
    ] = None,
    fmt: Annotated[
        Literal["txt", "json"],
        Parameter(
            name=["--format", "-f"], help="Output format: txt (default) or json."
        ),
    ] = "txt",
) -> None:
    records: list[dict] = []
    if source in ("all", "assrt"):
        if not os.getenv("ASSRT_TOKEN", "").strip():
            if source == "assrt":
                _assrt_token()  # exits with the setup instructions
            logger.warning(
                "ASSRT_TOKEN is not set; skipping the assrt source "
                "(copy scripts/.env.example to scripts/.env and fill in the token to enable)"
            )
        else:
            try:
                records.extend(assrt_search(query, limit, no_muxer))
            except AssrtError as e:
                logger.error("assrt search failed: {}", e)
                sys.exit(1)
    if source in ("all", "subhd"):
        try:
            records.extend(subhd_search(query, limit, base or SUBHD_DEFAULT_BASE))
        except SubhdError as e:
            logger.error("subhd search failed: {}", e)
            sys.exit(1)
    records = _lang_filter(records, lang)

    if fmt == "json":
        _emit({"query": query, "results": records})
    else:
        _emit(_render_results(records))


@app.command(name="detail", help="Show metadata for one subtitle.")
def detail(
    sub_id: Annotated[
        str,
        Parameter(
            help="Subtitle id (assrt: 6-digit number; subhd: short alphanumeric)."
        ),
    ],
    source: Annotated[
        Literal["subhd", "assrt"],
        Parameter(help="Which source the id belongs to (default: subhd)."),
    ] = "subhd",
    base: Annotated[str | None, Parameter(help="SubHD mirror base URL.")] = None,
    fmt: Annotated[
        Literal["txt", "json"],
        Parameter(
            name=["--format", "-f"], help="Output format: txt (default) or json."
        ),
    ] = "txt",
) -> None:
    if source == "assrt":
        try:
            payload: dict = {
                "source": "assrt",
                "id": sub_id,
                "detail": assrt_detail(sub_id),
            }
        except AssrtError as e:
            logger.error("assrt detail failed: {}", e)
            sys.exit(1)
    else:
        try:
            payload = subhd_detail(sub_id, base or SUBHD_DEFAULT_BASE)
        except SubhdError as e:
            logger.error("subhd detail failed: {}", e)
            sys.exit(1)
    if fmt == "json":
        _emit(payload)
    else:
        if source == "assrt":
            d = payload["detail"]
            print(f"[assrt] {sub_id}  {d.get('title', '')}")
            print(json.dumps(d, ensure_ascii=False, indent=2))
        else:
            print(f"[subhd] {payload['id']}  {payload['url']}")
            for k, v in payload["info"].items():
                print(f"  {k}: {v}")


@app.command(name="download", help="Download the subtitle archive for one subtitle id.")
def download(
    sub_id: Annotated[
        str,
        Parameter(
            help="Subtitle id (assrt: 6-digit number; subhd: short alphanumeric)."
        ),
    ],
    source: Annotated[
        Literal["subhd", "assrt"],
        Parameter(help="Which source the id belongs to (default: subhd)."),
    ] = "subhd",
    output: Annotated[
        Path,
        Parameter(
            name=["--output", "-o"],
            help="Directory to save the file (default: skill output/).",
        ),
    ] = OUTPUT_DIR,
    via: Annotated[
        Literal["api", "browser", "cdp"],
        Parameter(
            help="subhd only: api (default, plain HTTP) or browser (replay through "
            "your browser session: Ego Lite first, then Chrome via remote debugging; "
            "errors out when neither exists). 'cdp' is an alias of 'browser'."
        ),
    ] = "api",
    base: Annotated[str | None, Parameter(help="SubHD mirror base URL.")] = None,
    cdp_url: Annotated[
        str | None,
        Parameter(
            help="Chrome DevTools Protocol URL for the CDP fallback (default: discover "
            "from DevToolsActivePort)."
        ),
    ] = None,
) -> None:
    try:
        if source == "assrt":
            d = assrt_detail(sub_id)
            url = d.get("url", "")
            if not url:
                raise AssrtError("detail response contains no download url")
            name = unquote(urlparse(url).path.rsplit("/", 1)[-1]) or f"{sub_id}.rar"
            path = _save_url(url, output, _safe_filename(name))
        elif via in ("browser", "cdp"):
            path = subhd_download_browser(
                sub_id, base or SUBHD_DEFAULT_BASE, output, cdp_url
            )
        else:
            path = subhd_download_api(sub_id, base or SUBHD_DEFAULT_BASE, output)
    except (AssrtError, SubhdError) as e:
        logger.error("download failed: {}", e)
        sys.exit(1)
    print(path)


@app.command(
    name="quota", help="Show the remaining assrt API quota for the configured token."
)
def quota() -> None:
    try:
        print(assrt_quota())
    except AssrtError as e:
        logger.error("quota check failed: {}", e)
        sys.exit(1)


if __name__ == "__main__":
    app()
