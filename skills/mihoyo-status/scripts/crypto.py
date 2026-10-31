"""Cryptographic and signature utilities for miHoYo Dynamic Secret (DS) & Cookie decryption."""

import base64
import ctypes
import ctypes.wintypes
import hashlib
import json
import random
import time
from urllib.parse import urlparse

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from scripts.config import (
    DS_SALT_BBS,
    DS_SALT_IOS,
    DS_SALT_WEB,
    HOYOLAB_DS2_SALT,
    MYS_DS2_SALT,
    MYS_DS_SALT,
)


def generate_ds_v1(salt: str = MYS_DS_SALT) -> str:
    """Generate DS v1 token (timestamp, random string, md5 hash)."""
    t = int(time.time())
    r = "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6))
    h = hashlib.md5(f"salt={salt}&t={t}&r={r}".encode()).hexdigest()
    return f"{t},{r},{h}"


def generate_ds_ios() -> str:
    """DS v1 signed with the iOS salt (mystool iOS game sign-in path)."""
    return generate_ds_v1(DS_SALT_IOS)


def generate_ds_web() -> str:
    """DS v1 signed with the web salt (MihoyoBBSTools game sign-in path)."""
    return generate_ds_v1(DS_SALT_WEB)


def generate_ds_v2(url: str, body: str = "", salt: str = MYS_DS2_SALT) -> str:
    """Generate DS v2 token for record and note queries (with url query and body)."""
    t = int(time.time())
    r = str(random.randint(100000, 200000))
    q = ""
    parsed = urlparse(url)
    if parsed.query:
        params = parsed.query.split("&")
        params.sort()
        q = "&".join(params)
    b = body if body else ""
    h = hashlib.md5(f"salt={salt}&t={t}&r={r}&b={b}&q={q}".encode()).hexdigest()
    return f"{t},{r},{h}"


def generate_ds_v2_body(body: str, salt: str = MYS_DS_SALT) -> str:
    """Generate DS v2 token for a POST with a JSON body (luna/sign, bbs signIn).

    The body is hashed directly into the signature without URL-encoding,
    mirroring mystool's generate_ds(data=...) behavior.
    """
    t = int(time.time())
    r = str(random.randint(100000, 200000))
    b = body if body else ""
    h = hashlib.md5(f"salt={salt}&t={t}&r={r}&b={b}&q=".encode()).hexdigest()
    return f"{t},{r},{h}"


def generate_verify_ds(body: str = "") -> str:
    """Generate DS for createVerification / verifyVerification (SALT_BBS)."""
    return generate_ds_v2_body(body, salt=DS_SALT_BBS)


def generate_hoyolab_ds_v2(url: str, body: str = "") -> str:
    """Generate DS v2 for international HoYoLAB endpoints."""
    return generate_ds_v2(url, body, salt=HOYOLAB_DS2_SALT)


def decrypt_dpapi(buffer: bytes) -> bytes | None:
    """Decrypt DPAPI-protected buffer on Windows."""

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    blob_in = DATA_BLOB(len(buffer), ctypes.create_string_buffer(buffer, len(buffer)))
    blob_out = DATA_BLOB()
    if ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        cb_data = blob_out.cbData
        pb_data = blob_out.pbData
        res = ctypes.string_at(pb_data, cb_data)
        ctypes.windll.kernel32.LocalFree(pb_data)
        return res
    return None


def decrypt_chromium_cookie_value(enc_val: bytes, master_key: bytes | None) -> str:
    """Decrypt Chromium / WebView2 encrypted cookie value."""
    if not enc_val:
        return ""

    if enc_val[:3] in (b"v10", b"v11", b"v20") and master_key:
        nonce = enc_val[3:15]
        ciphertext = enc_val[15:]
        try:
            aesgcm = AESGCM(master_key)
            dec = aesgcm.decrypt(nonce, ciphertext, None)
            # Check for Chromium 120+ 32-byte hash header
            if len(dec) > 32 and all(32 <= b <= 126 for b in dec[32:]):
                return dec[32:].decode("utf-8", errors="ignore")
            clean_chars = [chr(b) for b in dec if 32 <= b <= 126]
            return "".join(clean_chars)
        except Exception:
            return ""
    else:
        dec = decrypt_dpapi(enc_val)
        if dec:
            clean_chars = [chr(b) for b in dec if 32 <= b <= 126]
            return "".join(clean_chars)

    return ""


def get_chromium_master_key(local_state_file: str) -> bytes | None:
    """Extract and decrypt master key from Chromium Local State file."""
    try:
        with open(local_state_file, "r", encoding="utf-8") as f:
            state = json.load(f)
        encrypted_key_b64 = state["os_crypt"]["encrypted_key"]
        encrypted_key = base64.b64decode(encrypted_key_b64)
        if encrypted_key.startswith(b"DPAPI"):
            encrypted_key = encrypted_key[5:]
        return decrypt_dpapi(encrypted_key)
    except Exception:
        return None
