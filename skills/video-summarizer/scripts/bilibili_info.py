"""Bilibili video context fetcher: UP info, description, hot comments + replies.

The transcript pipeline (``run``/``subs``) only yields what was *said* in the
video. This module adds the *context* around it via Bilibili's official web
API — everything an accurate summary needs beyond the transcript:

* video info: title, description (简介), category, publish time, stats, tags
  (``/x/web-interface/view/detail`` — one call returns View + Tags + UP card)
* UP info: name, UID, fans, verification, signature
* the top ``N`` hot comments (``/x/v2/reply/main`` in hot mode, cursor
  pagination), each with its most-liked replies (``/x/v2/reply/reply`` in
  ``sort=1`` like order, capped at ``max_replies``, default 20)

The reply endpoints are WBI-signed (``w_rid``/``wts``); the WBI key pair comes
from ``/x/web-interface/nav`` and is cached per process. Requests carry the
site's cached cookies (exported from the browser by ``scripts.cookies``, the
same mechanism yt-dlp uses) plus a browser User-Agent and Referer, which keeps
Bilibili's risk control (-352) away; a -352 answer triggers one cookie
refresh + retry.

Everything here is read-only: no likes, coins, or posts are ever sent.
"""

from __future__ import annotations

import hashlib
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from typing import Self

import httpx
from loguru import logger

from scripts.cookies import (
    browser_user_agent,
    ensure_cookies,
    read_netscape,
    refresh_cookies,
)

API_BASE = "https://api.bilibili.com"
WEB_BASE = "https://www.bilibili.com"

# Browser-like default when no running browser can supply a User-Agent.
_FALLBACK_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# The reply/reply endpoint's page size, and how many replies may be scanned
# per comment (5 pages) before the local like-sort cuts to the caller's cap.
REPLY_PAGE_SIZE = 20
REPLY_SCAN_WINDOW = 100

# WBI signing: the fixed permutation applied to img_key + sub_key.
_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]
_WBI_FILTER_CHARS = "!'()*"


class BilibiliError(RuntimeError):
    """A Bilibili API call failed after the cookie-refresh retry."""


# ── URL / ID parsing ─────────────────────────────────────────────────────────


def parse_bilibili_id(url: str) -> str:
    """Return the video id the URL (or bare id) refers to: ``BV...`` or ``avN``.

    Accepts a full video page URL, a ``b23.tv`` short link (resolved via its
    redirect target), a ``b23.tv``-style mobile URL, or a bare ``BV…``/``av…``
    id. Returns the canonical id string.
    """
    text = (url or "").strip()
    bare_bv = re.fullmatch(r"BV[0-9A-Za-z]{10}", text)
    if bare_bv:
        return text
    bare_av = re.fullmatch(r"av(\d+)", text, re.IGNORECASE)
    if bare_av:
        return f"av{bare_av.group(1)}"

    match = re.search(r"(BV[0-9A-Za-z]{10})", text)
    if match:
        return match.group(1)
    match = re.search(r"/video/av(\d+)", text, re.IGNORECASE)
    if match:
        return f"av{match.group(1)}"

    # Short links carry no id — follow the redirect to the real page.
    if "b23.tv" in text:
        try:
            with httpx.Client(follow_redirects=True, timeout=15) as client:
                final = client.get(
                    text, headers={"User-Agent": _FALLBACK_UA}
                ).url.__str__()
            logger.info(f"short link resolved: {final}")
            return parse_bilibili_id(final)
        except httpx.HTTPError as e:
            raise BilibiliError(f"could not resolve short link {text}: {e}") from e

    raise BilibiliError(
        f"not a Bilibili video URL / id: {url!r} "
        "(expected a bilibili.com video page, a b23.tv link, or a BV/av id)"
    )


# ── Data model ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CommentReply:
    """One reply under a root comment."""

    uname: str
    message: str
    like: int
    ctime: int


@dataclass(frozen=True)
class HotComment:
    """One root comment plus its most-liked replies (capped)."""

    uname: str
    message: str
    like: int
    reply_count: int
    replies: list[CommentReply] = field(default_factory=list)


@dataclass(frozen=True)
class VideoContext:
    """Everything the ``info`` command renders for one Bilibili video."""

    url: str
    bvid: str
    aid: int
    title: str
    desc: str
    tname: str
    pubdate: int
    duration: int
    stat: dict
    tags: list[str]
    up_name: str
    up_mid: int
    up_fans: int
    up_sign: str
    up_official: str
    up_level: int
    up_archive_count: int
    up_like_num: int
    max_replies: int = 0
    comments: list[HotComment] = field(default_factory=list)


# ── API client ───────────────────────────────────────────────────────────────


def _cookie_header(cookie_file) -> str:
    """Render a Netscape cookie file into a ``Cookie`` header value."""
    if cookie_file is None:
        return ""
    cookies = [
        f"{ck['name']}={ck['value']}"
        for ck in read_netscape(cookie_file)
        if "bilibili" in (ck.get("domain") or "")
    ]
    return "; ".join(cookies)


def _mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    return "".join(raw[i] for i in _MIXIN_KEY_ENC_TAB)[:32]


def _sign_params(params: dict, mixin_key: str) -> dict:
    """Add ``wts`` + ``w_rid`` to ``params`` per Bilibili's WBI scheme."""
    signed = dict(params)
    signed["wts"] = int(time.time())
    # Filter, sort, urlencode — the exact order Bilibili verifies.
    cleaned = {
        key: "".join(ch for ch in str(value) if ch not in _WBI_FILTER_CHARS)
        for key, value in sorted(signed.items())
    }
    query = urllib.parse.urlencode(cleaned, quote_via=urllib.parse.quote)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return signed


class BilibiliClient:
    """Small read-only client for the web API endpoints used here."""

    def __init__(self, page_url: str):
        self.page_url = page_url
        self._cookie_file = ensure_cookies(page_url)
        ua = browser_user_agent() or _FALLBACK_UA
        self._ua = ua
        self._client = httpx.Client(
            headers={
                "User-Agent": ua,
                "Referer": page_url,
                "Origin": WEB_BASE,
                "Cookie": _cookie_header(self._cookie_file),
            },
            timeout=20,
            follow_redirects=True,
        )
        self._wbi_key: str | None = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _get_json(self, endpoint: str, params: dict | None = None) -> dict:
        """GET one API endpoint and return its ``data`` payload."""
        resp = self._client.get(f"{API_BASE}{endpoint}", params=params or {})
        resp.raise_for_status()
        payload = resp.json()
        code = payload.get("code", -1)
        if code == 352:  # risk control — cookies likely stale/anonymous
            raise _RiskControlError(f"{endpoint} answered {code} ({payload.get('message')})")
        if code != 0:
            raise BilibiliError(
                f"{endpoint} failed: code {code} — {payload.get('message', 'unknown error')}"
            )
        return payload.get("data") or {}

    def _retrying_get_json(self, endpoint: str, params: dict | None = None) -> dict:
        """``_get_json`` with one forced cookie refresh + retry on risk control."""
        try:
            return self._get_json(endpoint, params)
        except _RiskControlError as first:
            logger.warning(f"bilibili risk control ({first}) — refreshing cookies and retrying once")
            refreshed = refresh_cookies(self.page_url)
            if refreshed is not None and refreshed != self._cookie_file:
                self._cookie_file = refreshed
                self._client.headers["Cookie"] = _cookie_header(refreshed)
            self._wbi_key = None  # re-fetch the key with the fresh session
            try:
                return self._get_json(endpoint, params)
            except _RiskControlError as second:
                raise BilibiliError(
                    f"bilibili risk control persists after a cookie refresh: {second}"
                ) from second

    def _wbi(self) -> str:
        """The (cached) WBI mixin key from the unauthenticated nav endpoint."""
        if self._wbi_key:
            return self._wbi_key
        data = self._retrying_get_json("/x/web-interface/nav")
        wbi_img = (data.get("wbi_img") or {})
        img_key = (wbi_img.get("img_url") or "").rsplit("/", 1)[-1].split(".")[0]
        sub_key = (wbi_img.get("sub_url") or "").rsplit("/", 1)[-1].split(".")[0]
        if not img_key or not sub_key:
            raise BilibiliError("nav endpoint returned no wbi_img keys")
        self._wbi_key = _mixin_key(img_key, sub_key)
        return self._wbi_key

    def _signed_get(self, endpoint: str, params: dict) -> dict:
        signed = _sign_params(params, self._wbi())
        return self._retrying_get_json(endpoint, signed)

    # ── Endpoints ───────────────────────────────────────────────────────────

    def fetch_view(self, video_id: str) -> tuple[dict, list[str], dict]:
        """Return ``(view, tags, up)`` for a video id.

        ``view/detail`` bundles the View payload, the tag list and the UP card
        in one call; plain ``view`` is the fallback (no card). The UP card in
        the detail response nests the profile under ``Card["card"]`` and keeps
        ``follower``/``archive_count``/``like_num`` at the top level — both
        spellings are handled here. ``up`` is a small dict: ``mid``, ``name``,
        ``fans``, ``sign``, ``official``, ``level``, ``archive_count``,
        ``like_num`` (0/"" when unknown).
        """
        params = (
            {"bvid": video_id} if video_id.startswith("BV") else {"aid": video_id[2:]}
        )
        up: dict = {}
        try:
            data = self._retrying_get_json("/x/web-interface/view/detail", params)
        except BilibiliError as e:
            logger.warning(f"view/detail failed ({e}) — falling back to plain view")
            data = self._retrying_get_json("/x/web-interface/view", params)
            return data, [], up

        card = data.get("Card") or {}
        inner = card.get("card") or {}
        official = inner.get("official_verify") or inner.get("official") or {}
        up = {
            "mid": int(inner.get("mid") or card.get("mid") or 0),
            "name": str(inner.get("name") or ""),
            "fans": int(card.get("follower") or inner.get("fans") or 0),
            "sign": str(inner.get("sign") or "").strip(),
            "official": str(official.get("title") or official.get("desc") or "").strip(),
            "level": int((inner.get("level_info") or {}).get("current_level") or 0),
            "archive_count": int(card.get("archive_count") or 0),
            "like_num": int(card.get("like_num") or 0),
        }
        return (
            data.get("View") or {},
            [t.get("tag_name", "") for t in data.get("Tags") or []],
            up,
        )

    def fetch_hot_comments(
        self, aid: int, count: int, max_replies: int = 20
    ) -> list[HotComment]:
        """Collect up to ``count`` top comments (hot mode) with their replies.

        Each comment's replies are like-sorted locally and cut off at
        ``max_replies`` — the most-liked slice of the thread, not the whole
        tree (long threads stay bounded and requests stay few).
        """
        if count <= 0:
            return []
        comments: list[HotComment] = []
        cursor: int | None = None
        while len(comments) < count:
            params: dict = {"oid": aid, "type": 1, "mode": 3}
            if cursor:
                params["next"] = cursor
            data = self._signed_get("/x/v2/reply/main", params)
            batch = data.get("replies") or []
            if not batch:
                break
            for root in batch:
                if len(comments) >= count:
                    break
                member = root.get("member") or {}
                content = root.get("content") or {}
                rcount = int(root.get("rcount") or 0)
                comments.append(
                    HotComment(
                        uname=member.get("uname", "?"),
                        message=str(content.get("message", "")).strip(),
                        like=int(root.get("like") or 0),
                        reply_count=rcount,
                        replies=self._fetch_comment_replies(
                            aid, int(root.get("rpid") or 0), rcount, max_replies
                        ),
                    )
                )
                time.sleep(0.2)  # be gentle: one reply-tree request per comment
            info = data.get("cursor") or {}
            cursor = info.get("next") or 0
            if info.get("is_end") or not cursor:
                break
        logger.info(f"hot comments: collected {len(comments)} (requested {count})")
        return comments

    def _fetch_comment_replies(
        self, aid: int, rpid: int, rcount: int, max_replies: int
    ) -> list[CommentReply]:
        """Fetch a comment's most-liked replies, capped at ``max_replies``.

        ``reply/reply`` returns replies in time order and ignores its ``sort``
        parameter (verified: sort 0/1/2 answer identically), so the true
        like-order is computed locally: up to ``REPLY_SCAN_WINDOW`` replies are
        scanned page by page, then sorted by likes and cut to ``max_replies``.
        Threads longer than the scan window yield the top slice of their
        earliest replies — bounded work, near-hot result.
        """
        if not rpid or rcount <= 0:
            return []
        limit = max(0, min(rcount, max_replies))
        if limit == 0:
            return []
        scanned: list[CommentReply] = []
        pn = 1
        while len(scanned) < min(rcount, REPLY_SCAN_WINDOW):
            data = self._signed_get(
                "/x/v2/reply/reply",
                {"oid": aid, "type": 1, "root": rpid, "pn": pn, "ps": REPLY_PAGE_SIZE},
            )
            batch = data.get("replies") or []
            if not batch:
                break
            for reply in batch:
                member = reply.get("member") or {}
                scanned.append(
                    CommentReply(
                        uname=member.get("uname", "?"),
                        message=str((reply.get("content") or {}).get("message", "")).strip(),
                        like=int(reply.get("like") or 0),
                        ctime=int(reply.get("ctime") or 0),
                    )
                )
            pn += 1
            time.sleep(0.2)
        scanned.sort(key=lambda r: r.like, reverse=True)
        return scanned[:limit]


class _RiskControlError(RuntimeError):
    """Bilibili answered -352 (risk control) — the caller refreshes cookies."""


# ── Rendering ────────────────────────────────────────────────────────────────


def _fmt_num(n: int | None) -> str:
    n = int(n or 0)
    return f"{n / 10000:.1f}万" if n >= 10000 else str(n)


def _fmt_duration(seconds: int | None) -> str:
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def render_context(ctx: VideoContext) -> str:
    """Render a ``VideoContext`` as the text block the agent summarizes."""
    lines: list[str] = []
    lines.append("## UP主信息")
    lines.append(f"- 名称：{ctx.up_name}（UID {ctx.up_mid}）")
    fans = f"{_fmt_num(ctx.up_fans)}" if ctx.up_fans else "未知"
    extras = [f"粉丝 {fans}"]
    if ctx.up_level:
        extras.append(f"Lv{ctx.up_level}")
    if ctx.up_archive_count:
        extras.append(f"视频 {_fmt_num(ctx.up_archive_count)}")
    if ctx.up_like_num:
        extras.append(f"总获赞 {_fmt_num(ctx.up_like_num)}")
    lines.append(f"- 数据：{'　'.join(extras)}")
    if ctx.up_official:
        lines.append(f"- 认证：{ctx.up_official}")
    if ctx.up_sign:
        lines.append(f"- 签名：{ctx.up_sign}")

    lines.append("")
    lines.append("## 视频信息")
    lines.append(f"- 标题：{ctx.title}")
    category = f"　分区：{ctx.tname}" if ctx.tname else ""
    lines.append(f"- BV号：{ctx.bvid}{category}")
    lines.append(
        f"- 发布时间：{datetime.fromtimestamp(ctx.pubdate).strftime('%Y-%m-%d %H:%M')}"
        f"　时长：{_fmt_duration(ctx.duration)}"
    )
    s = ctx.stat
    lines.append(
        "- 数据：播放 {} ｜ 弹幕 {} ｜ 点赞 {} ｜ 投币 {} ｜ 收藏 {} ｜ 分享 {} ｜ 评论 {}".format(
            _fmt_num(s.get("view")),
            _fmt_num(s.get("danmaku")),
            _fmt_num(s.get("like")),
            _fmt_num(s.get("coin")),
            _fmt_num(s.get("favorite")),
            _fmt_num(s.get("share")),
            _fmt_num(s.get("reply")),
        )
    )
    if ctx.tags:
        lines.append(f"- 标签：{'、'.join(ctx.tags[:15])}")

    lines.append("")
    lines.append("## 简介")
    lines.append(ctx.desc.strip() or "（无简介）")

    if ctx.comments:
        lines.append("")
        lines.append(
            f"## 热评（前{len(ctx.comments)}条，每条附点赞最高的前{ctx.max_replies}条回复）"
        )
        for idx, c in enumerate(ctx.comments, 1):
            suffix = f"（{c.reply_count}条回复）" if c.reply_count else ""
            lines.append(f"{idx}. {c.uname}：{c.message}（赞{c.like}）{suffix}")
            for r in c.replies:
                lines.append(f"   - ↳ {r.uname}：{r.message}（赞{r.like}）")
            if c.reply_count > len(c.replies):
                lines.append(
                    f"   - …（共{c.reply_count}条回复，仅显示点赞前{len(c.replies)}条）"
                )
    return "\n".join(lines)


# ── Public entrypoint ────────────────────────────────────────────────────────


def fetch_video_context(
    url: str, comments: int = 15, max_replies: int = 20
) -> tuple[str, str]:
    """Return ``(video_title, rendered_text)`` for a Bilibili video URL.

    ``comments`` is how many top hot comments to include (0 disables the
    comment section entirely); each comment comes with its up to
    ``max_replies`` most-liked replies.
    """
    video_id = parse_bilibili_id(url)
    canonical = f"{WEB_BASE}/video/{video_id}/"
    with BilibiliClient(canonical) as client:
        view, tags, up = client.fetch_view(video_id)
        if not view:
            raise BilibiliError(f"video not found for id {video_id}")
        aid = int(view.get("aid") or 0)
        ctx = VideoContext(
            url=canonical,
            bvid=str(view.get("bvid") or video_id),
            aid=aid,
            title=str(view.get("title") or ""),
            desc=str(view.get("desc") or ""),
            tname=str(view.get("tname") or ""),
            pubdate=int(view.get("pubdate") or 0),
            duration=int(view.get("duration") or 0),
            stat=dict(view.get("stat") or {}),
            tags=[t for t in tags if t],
            up_name=str((view.get("owner") or {}).get("name") or up.get("name") or "?"),
            up_mid=int((view.get("owner") or {}).get("mid") or up.get("mid") or 0),
            up_fans=int(up.get("fans") or 0),
            up_sign=str(up.get("sign") or ""),
            up_official=str(up.get("official") or ""),
            up_level=int(up.get("level") or 0),
            up_archive_count=int(up.get("archive_count") or 0),
            up_like_num=int(up.get("like_num") or 0),
            max_replies=max_replies,
            comments=(
                client.fetch_hot_comments(aid, comments, max_replies)
                if comments > 0
                else []
            ),
        )
    return ctx.title, render_context(ctx)


__all__ = [
    "BilibiliError",
    "VideoContext",
    "fetch_video_context",
    "parse_bilibili_id",
    "render_context",
]
