"""NetEase Cloud Music source (https://music.163.com).

Unofficial weapi client (encryption scheme ported from Binaryify's
NeteaseCloudMusicApi). Strong coverage for Chinese, J-pop and ACG music;
lyrics include the original LRC plus translated (tlyric) and romanized
(romalrc) variants when available.

No login is required for search and lyrics.
"""

import base64
import json
import random
import string

import httpx
from Crypto.Cipher import AES
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

from . import LyricResult, SourceError, best_match, lrc_to_plain, strip_lrc_meta

BASE_URL = "https://music.163.com"
_IV = b"0102030405060708"
_PRESET_KEY = b"0CoJUm6Qyw8W8jud"
_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDgtQn2JZ34ZC28NWYpAUd98iZ37BUrX/aKzmFbt7clFSs6sXqHauqKWqdtLkF2KexO40H1YTX8z2lSgBBOAxLsvaklV8k4cBFK9snQXE9/DDaFt6Rr7iVZMldczhC0JNgTz+SHXT6CBHuX3e9SdB1Ua44oncaTWz7OBGLbCiK45wIDAQAB
-----END PUBLIC KEY-----"""
_RSA_KEY = RSA.import_key(_PUBLIC_KEY_PEM)
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://music.163.com",
    "Content-Type": "application/x-www-form-urlencoded",
}


def _aes_cbc(data: bytes, key: bytes) -> bytes:
    return AES.new(key, AES.MODE_CBC, _IV).encrypt(pad(data, 16))


def _weapi(obj: dict) -> dict[str, str]:
    """Encrypt a payload the way NetEase's web client does."""
    text = json.dumps(obj, separators=(",", ":")).encode()
    secret = "".join(
        random.choices(string.ascii_letters + string.digits, k=16)
    ).encode()
    params = base64.b64encode(
        _aes_cbc(base64.b64encode(_aes_cbc(text, _PRESET_KEY)), secret)
    )
    padded = secret[::-1].rjust(128, b"\x00")
    enc_sec_key = pow(int.from_bytes(padded, "big"), _RSA_KEY.e, _RSA_KEY.n)
    return {"params": params.decode(), "encSecKey": f"{enc_sec_key:0256x}"}


class NeteaseSource:
    name = "netease"

    def __init__(self, timeout: float = 20) -> None:
        self._client = httpx.Client(
            base_url=BASE_URL, timeout=timeout, headers=_HEADERS
        )

    def _post(self, path: str, payload: dict) -> dict:
        try:
            resp = self._client.post(path, data=_weapi(payload))
        except httpx.HTTPError as e:
            raise SourceError(f"netease request failed: {e}") from e
        if resp.status_code != 200:
            raise SourceError(f"netease HTTP {resp.status_code}: {resp.text[:120]}")
        try:
            data = resp.json()
        except ValueError as e:
            raise SourceError(f"netease returned non-JSON: {resp.text[:120]}") from e
        if data.get("code") != 200:
            raise SourceError(f"netease API code {data.get('code')}: {str(data)[:120]}")
        return data

    def _search_songs(self, title: str) -> list[dict]:
        # Search by title only: mixing the artist into the keyword skews
        # NetEase's relevance ranking; the artist hint is applied later
        # when scoring candidates.
        # Limit 100: anonymous search ranking is noisy (covers crowd out
        # originals), so a deeper pool gives the matcher more to work with.
        data = self._post(
            "/weapi/search/get",
            {"s": title, "type": 1, "limit": 100, "offset": 0, "csrf_token": ""},
        )
        return (data.get("result") or {}).get("songs") or []

    def fetch(self, title: str, artist: str = "") -> LyricResult | None:
        songs = self._search_songs(title)
        if not songs:
            return None
        candidates = [
            (
                s.get("name") or "",
                "/".join(a.get("name", "") for a in s.get("artists", [])),
            )
            for s in songs
        ]
        idx = best_match(candidates, title, artist)
        if idx is None:
            return None
        song = songs[idx]
        song_id = song.get("id")
        if not song_id:
            return None

        lyric = self._post(
            "/weapi/song/lyric",
            {"id": song_id, "lv": -1, "kv": -1, "tv": -1, "csrf_token": ""},
        )
        lrc = (lyric.get("lrc") or {}).get("lyric") or ""
        if not lrc.strip():
            return None
        tlyric = (lyric.get("tlyric") or {}).get("lyric") or ""
        romalrc = (lyric.get("romalrc") or {}).get("lyric") or ""
        return LyricResult(
            title=song.get("name") or title,
            artist=candidates[idx][1] or artist,
            album=(song.get("album") or {}).get("name") or "",
            lyrics=lrc_to_plain(lrc),
            synced_lyrics=strip_lrc_meta(lrc).strip() or None,
            translation=lrc_to_plain(tlyric) or None,
            romanization=lrc_to_plain(romalrc) or None,
            source=self.name,
            url=f"https://music.163.com/song?id={song_id}",
        )
