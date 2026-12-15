"""Command-line entry point for media-dl."""

from __future__ import annotations

import argparse
import json
import sys

from media_dl import __version__
from media_dl.config import load_config
from media_dl.downloader import check_auth_status, download_media


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="media-dl",
        description="Download watermark-free videos from Douyin, Xiaohongshu, and WeChat Channels.",
    )
    parser.add_argument(
        "target",
        help="Video URL, mobile share text, or 'check-auth' to inspect local Chrome cookie readiness.",
    )
    parser.add_argument(
        "--dir",
        dest="media_dir",
        default=None,
        help="Override output directory (must be a pure ASCII path).",
    )
    parser.add_argument(
        "--chrome-profile",
        dest="chrome_profile",
        default=None,
        help="Preferred macOS Chrome profile folder name (e.g. 'Default', 'Profile 1').",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if a valid cached MP4 already exists.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    args = parser.parse_args(argv)

    try:
        config = load_config(
            override_media_dir=args.media_dir,
            override_chrome_profile=args.chrome_profile,
        )
    except Exception as exc:
        _print_json(
            {
                "ok": False,
                "error_code": "CONFIG_ERROR",
                "error_message": str(exc),
            }
        )
        return 2

    if args.target.strip().lower() == "check-auth":
        _print_json(check_auth_status(config))
        return 0

    result = download_media(args.target, config=config, force=args.force)
    _print_json(result.to_dict())
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
