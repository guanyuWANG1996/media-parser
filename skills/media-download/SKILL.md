---
name: media-download
description: Download watermark-free short videos from Douyin, Xiaohongshu, and WeChat Channels using the standalone local `media-dl` CLI. Use whenever an agent needs a local MP4 file + structured metadata (title, author, duration, video_key) from a Chinese short-video share link or web URL.
---

# Media Download Skill (`media-dl`)

Atomic, business-agnostic skill for parsing and downloading watermark-free videos from **抖音 (Douyin)**, **小红书 (Xiaohongshu)**, and **微信视频号 (WeChat Channels)**.

## Prerequisites

- Local `media-dl` CLI installed in `PATH` (`which media-dl`).
- Optional config file at `~/.config/media-dl/config.env`:
  ```env
  MEDIA_DIR=/Users/<user>/.local/share/media-dl/videos
  CHROME_PROFILE=Profile 1
  ```
- **Important**: `MEDIA_DIR` MUST be a pure ASCII path (no Chinese characters) so downstream multimodal CLIs (such as `agy`) can attach the `.mp4` reliably.

## Commands

### 1. Download a video (accepts bare URL or full mobile share text)

```bash
media-dl "<url_or_share_text>"
```

Optional flags:
- `--dir /pure/ascii/path` — override output directory for this run
- `--chrome-profile "Profile 1"` — override Chrome profile
- `--force` — bypass local file cache and re-download

### 2. Check local cookie & config health

```bash
media-dl check-auth
```

Never prints raw cookies; reports only readiness and detected Chrome profile per platform.

## Output Contract (`stdout` JSON)

### Success (`exit code 0`)

```json
{
  "ok": true,
  "platform": "dy | xhs | sph",
  "platform_name": "抖音 | 小红书 | 微信视频号",
  "video_key": "DY_7686035881047657737",
  "video_id": "7686035881047657737",
  "media_type": "video",
  "canonical_url": "https://www.douyin.com/video/7686035881047657737",
  "source_url": "...",
  "title": "...",
  "description": "...",
  "author": "...",
  "author_id": "...",
  "cover_url": "...",
  "local_path": "/Users/.../dy_7686035881047657737.mp4",
  "file_size_bytes": 4215800,
  "duration_sec": 35.2,
  "width": 1080,
  "height": 1920,
  "cached": false
}
```

### Failure (`exit code 1`)

Check `error_code` and handle explicitly:

| `error_code` | Meaning | Recommended Agent Action |
|---|---|---|
| `XHS_AUTH_REQUIRED` | Local Chrome Xiaohongshu session missing/expired or hit risk control | Ask user to open `https://www.xiaohongshu.com` in Chrome, refresh/re-login, then retry |
| `YUANBAO_AUTH_REQUIRED` | Local Chrome Tencent Yuanbao session missing/expired (required for WeChat Channels) | Ask user to open `https://yuanbao.tencent.com` in Chrome, login, then retry |
| `IMAGE_ONLY_UNSUPPORTED` | Post is a photo carousel, not a video | Inform user that image-only posts are not supported for video download |
| `UNSUPPORTED_PLATFORM` | URL is not Douyin / Xiaohongshu / WeChat Channels | Inform user of supported platforms |
| `PARSE_FAILED` / `DOWNLOAD_FAILED` | Deleted/private post or CDN error | Report `error_message` clearly and ask user to verify the link |

## Rules

1. Always parse `stdout` as JSON; ignore `stderr` diagnostic logs.
2. Never print or inspect raw Chrome cookies.
3. Do not rename or move `local_path` into a directory containing non-ASCII characters if passing it to `agy`.
