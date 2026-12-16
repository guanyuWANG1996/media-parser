"""Core parser dispatch, cookie injection, and verified MP4 downloading for media-dl."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from media_dl.chrome_cookies import CookieLookupResult, get_platform_chrome_cookie
from media_dl.config import MediaDLConfig

URL_REGEX = re.compile(r"https?://[^\s<>'\"`\]\)\u3002\uff0c\uff01\uff1f\u3001]+")

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

PLATFORM_NAMES = {
    "dy": "抖音",
    "xhs": "小红书",
    "sph": "微信视频号",
}

PLATFORM_REFERERS = {
    "dy": "https://www.douyin.com/",
    "xhs": "https://www.xiaohongshu.com/",
    "sph": "https://channels.weixin.qq.com/",
}


@dataclass
class DownloadResult:
    ok: bool
    platform: str = ""
    platform_name: str = ""
    video_key: str = ""
    video_id: str = ""
    media_type: str = "video"
    canonical_url: str = ""
    source_url: str = ""
    title: str = ""
    description: str = ""
    author: str = ""
    author_id: str = ""
    cover_url: str = ""
    local_path: str = ""
    file_size_bytes: int = 0
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    cached: bool = False
    error_code: str | None = None
    error_message: str | None = None
    login_url: str | None = None
    chrome_profile: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


def _redirect_logging_to_stderr() -> None:
    """Keep stdout 100% pure JSON by forcing any logging handlers onto stderr."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
            handler.setStream(sys.stderr)
    mp_logger = logging.getLogger("media_parser")
    for handler in list(mp_logger.handlers):
        if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
            handler.setStream(sys.stderr)
    mp_logger.setLevel(logging.WARNING)


def extract_url(raw_input: str) -> str | None:
    """Extract the first URL from a raw link or mobile share text."""
    text = (raw_input or "").strip()
    if not text:
        return None
    matches = URL_REGEX.findall(text)
    if not matches:
        return None
    url = matches[0].rstrip(".,;:!?)}]>'\"")
    return url


def detect_platform(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower()
    if host in ("v.douyin.com", "douyin.com", "iesdouyin.com") or host.endswith(
        (".douyin.com", ".iesdouyin.com")
    ):
        return "dy"
    if host in ("xiaohongshu.com", "xhslink.com", "xhslink.cn") or host.endswith(
        ".xiaohongshu.com"
    ):
        return "xhs"
    if host == "channels.weixin.qq.com" or (
        host == "weixin.qq.com" and "/sph/" in (urlparse(url).path or "")
    ):
        return "sph"
    return None


def _expand_short_url(url: str, platform: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if platform == "xhs" and host in ("xhslink.com", "xhslink.cn"):
        # CRITICAL: Expand XHS short links hop-by-hop without following into xiaohongshu.com
        # unauthenticated, otherwise xhs_sec_server redirects to /404/sec_*.
        current = url
        for _ in range(3):
            cur_host = (urlparse(current).hostname or "").lower()
            if cur_host not in ("xhslink.com", "xhslink.cn"):
                break
            resp = requests.get(
                current,
                headers={"User-Agent": MOBILE_UA},
                allow_redirects=False,
                timeout=15,
            )
            loc = resp.headers.get("Location", "").strip()
            if not loc:
                break
            current = loc
        return current

    if platform == "dy" and host == "v.douyin.com":
        resp = requests.get(
            url,
            headers={"User-Agent": MOBILE_UA},
            allow_redirects=True,
            timeout=15,
        )
        return resp.url or url

    return url


def _sanitize_id(raw_id: str, fallback_url: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", raw_id or "")
    if cleaned:
        return cleaned[:64]
    return hashlib.sha1(fallback_url.encode("utf-8")).hexdigest()[:12]


def _extract_video_id(platform: str, resolved_url: str, parser: Any = None) -> str:
    parsed = urlparse(resolved_url)
    qs = parse_qs(parsed.query)
    path = parsed.path or ""

    if platform == "dy":
        for key in ("modal_id", "item_ids", "aweme_id"):
            vals = qs.get(key)
            if vals and vals[0].isdigit():
                return vals[0]
        m = re.search(r"/(?:video|note|share/video)/(\d{10,})", path)
        if m:
            return m.group(1)
        aweme_id = getattr(parser, "aweme_id", None) if parser else None
        if aweme_id:
            return _sanitize_id(str(aweme_id), resolved_url)

    elif platform == "xhs":
        m = re.search(r"/(?:explore|discovery/item|item)/([0-9a-fA-F]{16,32})", path)
        if m:
            return m.group(1).lower()
        note_data = getattr(parser, "note_data", None) if parser else None
        if isinstance(note_data, dict):
            nid = note_data.get("noteId") or note_data.get("id")
            if nid:
                return _sanitize_id(str(nid), resolved_url)

    elif platform == "sph":
        m = re.search(r"/sph/([A-Za-z0-9_-]+)", path)
        if m:
            return m.group(1)
        if qs.get("id"):
            return _sanitize_id(qs["id"][0], resolved_url)
        if qs.get("eid"):
            return _sanitize_id(qs["eid"][0], resolved_url)

    return _sanitize_id("", resolved_url)


def _build_canonical_url(
    platform: str,
    video_id: str,
    resolved_url: str,
    source_url: str = "",
) -> str:
    if platform == "dy" and video_id.isdigit():
        return f"https://www.douyin.com/video/{video_id}"
    if platform == "xhs":
        # Preserve original xhslink short URLs so users can click directly without xsec_token loss.
        src_host = (urlparse(source_url).hostname or "").lower() if source_url else ""
        if src_host in ("xhslink.com", "xhslink.cn"):
            return source_url
        if re.fullmatch(r"[0-9a-f]{16,32}", video_id):
            base = f"https://www.xiaohongshu.com/explore/{video_id}"
            # Keep xsec_token / xsec_source if present; without xsec_token XHS returns "无法浏览".
            qs_resolved = parse_qs(urlparse(resolved_url).query)
            qs_source = parse_qs(urlparse(source_url).query) if source_url else {}
            kept: list[tuple[str, str]] = []
            for key in ("xsec_token", "xsec_source"):
                vals = qs_resolved.get(key) or qs_source.get(key)
                if vals and vals[0]:
                    kept.append((key, vals[0]))
            if kept:
                return f"{base}?{urlencode(kept)}"
            return base
    if platform == "sph" and "/sph/" in resolved_url:
        return f"https://weixin.qq.com/sph/{video_id}"
    return resolved_url


def _file_has_ftyp(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 64:
        return False
    with path.open("rb") as f:
        head = f.read(64)
    return b"ftyp" in head


def _probe_video_metadata(path: Path) -> tuple[float | None, int | None, int | None]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None, None, None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return None, None, None
        info = json.loads(proc.stdout)
        dur = None
        raw_dur = (info.get("format") or {}).get("duration")
        if raw_dur is not None:
            dur = round(float(raw_dur), 2)
        streams = info.get("streams") or []
        width = streams[0].get("width") if streams else None
        height = streams[0].get("height") if streams else None
        return dur, width, height
    except Exception:
        return None, None, None


def _download_verified_mp4(
    candidate_urls: list[str],
    dest_path: Path,
    referer: str,
) -> tuple[bool, str]:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(".mp4.part")
    last_error = "No candidate video URLs provided"

    expanded_urls: list[str] = []
    for u in candidate_urls:
        if not u or not isinstance(u, str):
            continue
        u = u.strip()
        if u and u not in expanded_urls:
            expanded_urls.append(u)
        if u.startswith("https://"):
            http_alt = "http://" + u[8:]
            if http_alt not in expanded_urls:
                expanded_urls.append(http_alt)

    headers = {
        "User-Agent": BROWSER_UA,
        "Referer": referer,
        "Accept": "*/*",
    }

    for url in expanded_urls:
        try:
            with requests.get(
                url,
                headers=headers,
                stream=True,
                allow_redirects=True,
                timeout=(15, 120),
            ) as resp:
                if resp.status_code not in (200, 206):
                    last_error = f"HTTP {resp.status_code}"
                    continue

                content_type = (resp.headers.get("Content-Type") or "").lower()
                if content_type.startswith("image/") or "text/html" in content_type:
                    last_error = f"Blocked non-video Content-Type: {content_type}"
                    continue

                chunks = resp.iter_content(chunk_size=65536)
                first_chunk = b""
                for ch in chunks:
                    if ch:
                        first_chunk += ch
                        if len(first_chunk) >= 64:
                            break

                if len(first_chunk) < 16 or b"ftyp" not in first_chunk[:64]:
                    last_error = "Response header failed MP4 ftyp magic check"
                    continue

                with part_path.open("wb") as out_f:
                    out_f.write(first_chunk)
                    for ch in chunks:
                        if ch:
                            out_f.write(ch)

                os.replace(part_path, dest_path)
                return True, ""
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        finally:
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass

    return False, last_error


def _collect_xhs_candidate_urls(parser: Any, primary_url: str | None) -> list[str]:
    audio_urls: list[str] = []
    silent_urls: list[str] = []
    if primary_url:
        audio_urls.append(primary_url)
    note_data = getattr(parser, "note_data", None)
    if not isinstance(note_data, dict):
        return audio_urls
    stream = (note_data.get("video") or {}).get("media", {}).get("stream") or {}
    if isinstance(stream, dict):
        for key in ("h264", "EF4", "h265", "EF5", "av1", "EF6", "h266", "EF7"):
            for item in stream.get(key) or []:
                if not isinstance(item, dict):
                    continue
                explicit_no_audio = (
                    item.get("audioChannels") == 0
                    or ("audioCodec" in item and not item.get("audioCodec") and not item.get("audioChannels"))
                )
                target = silent_urls if explicit_no_audio else audio_urls
                for u in [item.get("masterUrl"), *(item.get("backupUrls") or [])]:
                    if isinstance(u, str) and u.strip():
                        clean = u.strip().replace("\\u002F", "/")
                        if clean.startswith("http://"):
                            clean = "https://" + clean[7:]
                        if clean not in audio_urls and clean not in silent_urls:
                            target.append(clean)
    return audio_urls + silent_urls


def _check_yuanbao_auth_expired(cookie_header: str, test_url: str) -> bool:
    """Distinguish Yuanbao auth expiry from an expired/deleted WeChat Channels link."""
    if not cookie_header:
        return True
    try:
        resp = requests.post(
            "https://yuanbao.tencent.com/api/weixin/get_parse_result",
            json={"type": "video_channel_url", "url": test_url, "scene": 1},
            headers={
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": "https://yuanbao.tencent.com",
                "Referer": "https://yuanbao.tencent.com/chat",
                "User-Agent": BROWSER_UA,
                "Cookie": cookie_header,
                "x-source": "web",
            },
            timeout=15,
        )
        if resp.status_code in (401, 403):
            return True
        data = resp.json()
        code = data.get("code")
        msg = str(data.get("msg") or "").lower()
        if code not in (0, None):
            return True
        if any(k in msg for k in ("login", "auth", "token", "登录", "过期", "失效")):
            return True
        return False
    except Exception:
        return False


def _clean_title_and_desc(raw_title: str | None, raw_desc: str | None) -> tuple[str, str]:
    title = (raw_title or "").strip()
    desc = (raw_desc or "").strip()
    if not title and desc:
        first_line = next((ln.strip() for ln in desc.splitlines() if ln.strip()), "")
        title = first_line[:120]
    return title, desc


def download_media(
    raw_input: str,
    config: MediaDLConfig,
    force: bool = False,
) -> DownloadResult:
    """Parse and download a watermark-free MP4 from Douyin, Xiaohongshu, or WeChat Channels."""
    _redirect_logging_to_stderr()

    source_url = extract_url(raw_input)
    if not source_url:
        return DownloadResult(
            ok=False,
            error_code="INVALID_URL",
            error_message="未能从输入文本中识别出有效的 http/https 链接。",
        )

    platform = detect_platform(source_url)
    if not platform:
        return DownloadResult(
            ok=False,
            source_url=source_url,
            error_code="UNSUPPORTED_PLATFORM",
            error_message="暂仅支持抖音、小红书、微信视频号链接。",
        )

    platform_name = PLATFORM_NAMES[platform]
    try:
        resolved_url = _expand_short_url(source_url, platform)
    except Exception as exc:
        return DownloadResult(
            ok=False,
            platform=platform,
            platform_name=platform_name,
            source_url=source_url,
            error_code="NETWORK_ERROR",
            error_message=f"短链展开失败: {exc}",
        )

    cookie_info: CookieLookupResult | None = None
    prev_env: dict[str, str | None] = {}

    def _set_temp_env(key: str, value: str | None) -> None:
        if key not in prev_env:
            prev_env[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

    try:
        # Inject Chrome cookies according to platform strategy
        if platform == "dy":
            _set_temp_env("DOUYIN_COOKIE", None)
            _set_temp_env("DY_COOKIE", None)
        elif platform == "xhs":
            cookie_info = get_platform_chrome_cookie("xiaohongshu", config.chrome_profile)
            if cookie_info.keychain_error:
                return DownloadResult(
                    ok=False,
                    platform=platform,
                    platform_name=platform_name,
                    source_url=source_url,
                    error_code="KEYCHAIN_ERROR",
                    error_message=cookie_info.keychain_error,
                    login_url="https://www.xiaohongshu.com",
                )
            if not cookie_info.has_required:
                return DownloadResult(
                    ok=False,
                    platform=platform,
                    platform_name=platform_name,
                    source_url=source_url,
                    error_code="XHS_AUTH_REQUIRED",
                    error_message=(
                        "本机 Chrome 未检测到有效的小红书登录态"
                        f"（缺少 {', '.join(cookie_info.missing_required)}），请先在 Chrome 登录小红书后重试。"
                    ),
                    login_url="https://www.xiaohongshu.com",
                    chrome_profile=cookie_info.profile_name,
                )
            _set_temp_env("XIAOHONGSHU_COOKIE", cookie_info.cookie_header)
        elif platform == "sph":
            cookie_info = get_platform_chrome_cookie("yuanbao", config.chrome_profile)
            if cookie_info.keychain_error:
                return DownloadResult(
                    ok=False,
                    platform=platform,
                    platform_name=platform_name,
                    source_url=source_url,
                    error_code="KEYCHAIN_ERROR",
                    error_message=cookie_info.keychain_error,
                    login_url="https://yuanbao.tencent.com",
                )
            if cookie_info.cookie_header:
                _set_temp_env("YUANBAO_COOKIE", cookie_info.cookie_header)

        # Import parsers lazily after logging setup and cookie injection
        from src.parsers.douyin_parser import DouyinParser
        from src.parsers.wechat_channels_parser import WeChatChannelsParser
        from src.parsers.xiaohongshu_parser import XiaohongshuParser

        _redirect_logging_to_stderr()

        parser_cls = {
            "dy": DouyinParser,
            "xhs": XiaohongshuParser,
            "sph": WeChatChannelsParser,
        }[platform]

        parser = parser_cls(resolved_url)
        video_id = _extract_video_id(platform, resolved_url, parser)
        video_key = f"{platform.upper()}_{video_id}"
        canonical_url = _build_canonical_url(platform, video_id, resolved_url, source_url=source_url)

        title, description = _clean_title_and_desc(
            parser.get_title_content(),
            parser.get_description(),
        )
        author_info = parser.get_author_info() or {}
        author = str(author_info.get("nickname") or "").strip()
        author_id = str(author_info.get("author_id") or "").strip()
        cover_url = str(parser.get_cover_photo_url() or "").strip()
        video_url = parser.get_real_video_url()
        image_list = parser.get_image_list() or []
        terminal_error = getattr(parser, "terminal_error", None)

        # Handle platform-specific auth and non-video states
        if not video_url:
            if platform == "xhs":
                err_code_hint = (
                    (terminal_error or {}).get("error_code", "")
                    if isinstance(terminal_error, dict)
                    else ""
                )
                err_msg_hint = (
                    (terminal_error or {}).get("detail_msg", "")
                    if isinstance(terminal_error, dict)
                    else str(terminal_error or "")
                )
                if (
                    err_code_hint == "XIAOHONGSHU_COOKIE_REQUIRED"
                    or "Cookie" in err_msg_hint
                    or "风控" in err_msg_hint
                    or "登录" in err_msg_hint
                ):
                    return DownloadResult(
                        ok=False,
                        platform=platform,
                        platform_name=platform_name,
                        video_key=video_key,
                        video_id=video_id,
                        canonical_url=canonical_url,
                        source_url=source_url,
                        error_code="XHS_AUTH_REQUIRED",
                        error_message="小红书访问被风控拦截或登录态已过期，请在 Chrome 重新登录/刷新小红书页面后重试。",
                        login_url="https://www.xiaohongshu.com",
                        chrome_profile=cookie_info.profile_name if cookie_info else None,
                    )

            if image_list:
                return DownloadResult(
                    ok=False,
                    platform=platform,
                    platform_name=platform_name,
                    video_key=video_key,
                    video_id=video_id,
                    media_type="image",
                    canonical_url=canonical_url,
                    source_url=source_url,
                    title=title,
                    description=description,
                    author=author,
                    author_id=author_id,
                    cover_url=cover_url,
                    error_code="IMAGE_ONLY_UNSUPPORTED",
                    error_message=f"该内容为图文笔记（共 {len(image_list)} 张图），当前仅支持视频下载。",
                    chrome_profile=cookie_info.profile_name if cookie_info else None,
                )

            if platform == "sph":
                auth_missing = not (cookie_info and cookie_info.has_required)
                if auth_missing or _check_yuanbao_auth_expired(
                    cookie_info.cookie_header if cookie_info else "", resolved_url
                ):
                    return DownloadResult(
                        ok=False,
                        platform=platform,
                        platform_name=platform_name,
                        video_key=video_key,
                        video_id=video_id,
                        canonical_url=canonical_url,
                        source_url=source_url,
                        error_code="YUANBAO_AUTH_REQUIRED",
                        error_message="微信视频号解析需要有效的腾讯元宝登录态，请在 Chrome 登录腾讯元宝后重试。",
                        login_url="https://yuanbao.tencent.com",
                        chrome_profile=cookie_info.profile_name if cookie_info else None,
                    )

            detail = (
                (terminal_error or {}).get("detail_msg")
                if isinstance(terminal_error, dict)
                else str(terminal_error or "")
            )
            return DownloadResult(
                ok=False,
                platform=platform,
                platform_name=platform_name,
                video_key=video_key,
                video_id=video_id,
                canonical_url=canonical_url,
                source_url=source_url,
                title=title,
                description=description,
                author=author,
                error_code="PARSE_FAILED",
                error_message=detail or "未能解析到有效视频流地址（链接可能已失效、被删除或仅作者可见）。",
                chrome_profile=cookie_info.profile_name if cookie_info else None,
            )

        dest_path = config.media_dir / f"{platform}_{video_id}.mp4"
        cached = False
        if not force and _file_has_ftyp(dest_path):
            cached = True
        else:
            candidates = (
                _collect_xhs_candidate_urls(parser, video_url)
                if platform == "xhs"
                else [video_url]
            )
            ok_dl, dl_err = _download_verified_mp4(
                candidates, dest_path, PLATFORM_REFERERS[platform]
            )
            if not ok_dl:
                return DownloadResult(
                    ok=False,
                    platform=platform,
                    platform_name=platform_name,
                    video_key=video_key,
                    video_id=video_id,
                    canonical_url=canonical_url,
                    source_url=source_url,
                    title=title,
                    description=description,
                    author=author,
                    author_id=author_id,
                    cover_url=cover_url,
                    error_code="DOWNLOAD_FAILED",
                    error_message=f"视频下载校验失败: {dl_err}",
                    chrome_profile=cookie_info.profile_name if cookie_info else None,
                )

        size_bytes = dest_path.stat().st_size
        duration_sec, width, height = _probe_video_metadata(dest_path)

        return DownloadResult(
            ok=True,
            platform=platform,
            platform_name=platform_name,
            video_key=video_key,
            video_id=video_id,
            media_type="video",
            canonical_url=canonical_url,
            source_url=source_url,
            title=title,
            description=description,
            author=author,
            author_id=author_id,
            cover_url=cover_url,
            local_path=str(dest_path),
            file_size_bytes=size_bytes,
            duration_sec=duration_sec,
            width=width,
            height=height,
            cached=cached,
            chrome_profile=cookie_info.profile_name if cookie_info else None,
        )
    finally:
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def check_auth_status(config: MediaDLConfig) -> dict[str, Any]:
    """Report config health and Chrome cookie availability without exposing secrets."""
    xhs = get_platform_chrome_cookie("xiaohongshu", config.chrome_profile)
    yb = get_platform_chrome_cookie("yuanbao", config.chrome_profile)
    return {
        "ok": True,
        "config_path": str(config.config_path),
        "config_exists": config.config_path.is_file(),
        "media_dir": str(config.media_dir),
        "preferred_chrome_profile": config.chrome_profile or "auto",
        "platforms": {
            "douyin": {
                "ready": True,
                "mode": "cookie_free_mobile_feed_api",
            },
            "xiaohongshu": {
                "ready": xhs.has_required and not xhs.keychain_error,
                "chrome_profile": xhs.profile_name,
                "found_keys": xhs.found_keys,
                "missing_required": xhs.missing_required,
                "keychain_error": xhs.keychain_error,
                "login_url": "https://www.xiaohongshu.com",
            },
            "wechat_channels": {
                "ready": yb.has_required and not yb.keychain_error,
                "chrome_profile": yb.profile_name,
                "found_keys": yb.found_keys,
                "missing_required": yb.missing_required,
                "keychain_error": yb.keychain_error,
                "login_url": "https://yuanbao.tencent.com",
            },
        },
    }
