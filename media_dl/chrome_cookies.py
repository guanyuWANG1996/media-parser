"""Read and decrypt macOS Google Chrome cookies for Xiaohongshu and Tencent Yuanbao."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PlatformKey = Literal["xiaohongshu", "yuanbao"]

CHROME_BASE_DIR = Path.home() / "Library" / "Application Support" / "Google" / "Chrome"

PLATFORM_COOKIE_SPECS: dict[PlatformKey, dict] = {
    "xiaohongshu": {
        "host_patterns": ["%xiaohongshu.com%"],
        "required_keys": ("a1", "web_session"),
        "bonus_keys": ("webId", "gid"),
        "login_url": "https://www.xiaohongshu.com",
    },
    "yuanbao": {
        "host_patterns": ["%yuanbao.tencent.com%", "%.tencent.com"],
        "required_keys": ("hy_user", "hy_token"),
        "bonus_keys": ("hy_source",),
        "login_url": "https://yuanbao.tencent.com",
    },
}

_CACHED_AES_KEY: bytes | None = None


@dataclass(frozen=True)
class CookieLookupResult:
    cookie_header: str
    profile_name: str | None
    found_keys: list[str]
    missing_required: list[str]
    keychain_error: str | None = None

    @property
    def has_required(self) -> bool:
        return bool(self.cookie_header) and not self.missing_required


def _get_chrome_aes_key() -> tuple[bytes | None, str | None]:
    global _CACHED_AES_KEY
    if _CACHED_AES_KEY is not None:
        return _CACHED_AES_KEY, None

    try:
        res = subprocess.run(
            ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired:
        return None, "KEYCHAIN_TIMEOUT: macOS Keychain authorization popup timed out."
    except FileNotFoundError:
        return None, "KEYCHAIN_UNAVAILABLE: macOS 'security' binary not found."

    if res.returncode != 0:
        msg = (res.stderr or res.stdout or "").strip() or f"exit code {res.returncode}"
        return None, f"KEYCHAIN_ERROR: {msg}"

    chrome_pass = res.stdout.strip().encode("utf-8")
    _CACHED_AES_KEY = hashlib.pbkdf2_hmac("sha1", chrome_pass, b"saltysalt", 1003, dklen=16)
    return _CACHED_AES_KEY, None


def _decrypt_v10(enc: bytes, key: bytes, host_key: str, db_ver: int) -> str | None:
    if not enc:
        return None
    if enc[:3] != b"v10":
        try:
            return enc.decode("utf-8")
        except UnicodeDecodeError:
            return None

    payload = enc[3:]
    iv = b" " * 16
    raw: bytes | None = None

    try:
        from Crypto.Cipher import AES  # type: ignore

        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = cipher.decrypt(payload)
        pad_len = decrypted[-1] if decrypted else 0
        if 1 <= pad_len <= 16 and decrypted[-pad_len:] == bytes([pad_len]) * pad_len:
            raw = decrypted[:-pad_len]
        else:
            raw = decrypted
    except Exception:
        # Fallback to system openssl binary if pycryptodome is unavailable
        proc = subprocess.run(
            ["/usr/bin/openssl", "enc", "-aes-128-cbc", "-d", "-K", key.hex(), "-iv", iv.hex()],
            input=payload,
            capture_output=True,
        )
        if proc.returncode != 0:
            return None
        raw = proc.stdout

    if not raw:
        return None

    # Chromium Cookies DB v24+ prepends SHA-256(host_key) (32 bytes) before the cookie value
    if db_ver >= 24 and len(raw) > 32:
        expected_hash = hashlib.sha256(host_key.encode("utf-8")).digest()
        if raw[:32] == expected_hash:
            raw = raw[32:]

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _is_clean_cookie_value(val: str) -> bool:
    return bool(val) and ";" not in val and all(32 <= ord(ch) < 127 for ch in val)


def _list_candidate_profiles(preferred_profile: str = "") -> list[Path]:
    if not CHROME_BASE_DIR.is_dir():
        return []

    candidates: list[Path] = []
    if preferred_profile:
        pref = CHROME_BASE_DIR / preferred_profile
        if (pref / "Cookies").is_file():
            candidates.append(pref)

    for entry in sorted(CHROME_BASE_DIR.iterdir()):
        if not entry.is_dir():
            continue
        name = entry.name
        if name == preferred_profile:
            continue
        if (name == "Default" or name.startswith("Profile ")) and (entry / "Cookies").is_file():
            candidates.append(entry)
    return candidates


def _read_profile_cookies(
    profile_dir: Path, host_patterns: list[str], aes_key: bytes
) -> tuple[dict[str, str], int]:
    db_src = profile_dir / "Cookies"
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".sqlite")
    os.close(tmp_fd)
    try:
        shutil.copy2(db_src, tmp_path)
        con = sqlite3.connect(tmp_path)
        try:
            row_ver = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
            db_ver = int(row_ver[0]) if row_ver else 0
            where_clause = " OR ".join(["host_key LIKE ?"] * len(host_patterns))
            rows = con.execute(
                f"SELECT host_key, name, value, encrypted_value, last_access_utc "
                f"FROM cookies WHERE {where_clause} ORDER BY last_access_utc ASC",
                host_patterns,
            ).fetchall()
        finally:
            con.close()

        pairs: dict[str, str] = {}
        latest_access = 0
        for host, name, val, enc, last_access in rows:
            if not name or not _is_clean_cookie_value(name):
                continue
            decoded = val
            if not decoded and enc:
                decoded = _decrypt_v10(enc, aes_key, host, db_ver) or ""
            if _is_clean_cookie_value(decoded):
                pairs[name] = decoded
                if isinstance(last_access, int) and last_access > latest_access:
                    latest_access = last_access
        return pairs, latest_access
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def get_platform_chrome_cookie(
    platform: PlatformKey,
    preferred_profile: str = "",
) -> CookieLookupResult:
    """Locate the best Chrome profile for `platform` and return a clean Cookie header."""
    spec = PLATFORM_COOKIE_SPECS[platform]
    required = spec["required_keys"]
    bonus = spec["bonus_keys"]
    host_patterns = spec["host_patterns"]

    profiles = _list_candidate_profiles(preferred_profile)
    if not profiles:
        return CookieLookupResult(
            cookie_header="",
            profile_name=None,
            found_keys=[],
            missing_required=list(required),
        )

    aes_key, kc_err = _get_chrome_aes_key()
    if aes_key is None:
        return CookieLookupResult(
            cookie_header="",
            profile_name=None,
            found_keys=[],
            missing_required=list(required),
            keychain_error=kc_err,
        )

    best_score = (-1, -1, -1, -1)
    best_result: CookieLookupResult | None = None

    for idx, prof in enumerate(profiles):
        try:
            pairs, latest_access = _read_profile_cookies(prof, host_patterns, aes_key)
        except Exception:
            continue

        req_hits = sum(1 for k in required if k in pairs)
        bonus_hits = sum(1 for k in bonus if k in pairs)
        is_preferred = 1 if (preferred_profile and prof.name == preferred_profile) else 0
        score = (req_hits, bonus_hits, is_preferred, latest_access if req_hits > 0 else -idx)

        if score > best_score:
            best_score = score
            missing = [k for k in required if k not in pairs]
            important_found = [k for k in (*required, *bonus) if k in pairs]
            header = "; ".join(f"{k}={v}" for k, v in pairs.items()) if pairs else ""
            best_result = CookieLookupResult(
                cookie_header=header,
                profile_name=prof.name if pairs else None,
                found_keys=important_found,
                missing_required=missing,
            )

    if best_result is None:
        return CookieLookupResult(
            cookie_header="",
            profile_name=None,
            found_keys=[],
            missing_required=list(required),
        )
    return best_result
