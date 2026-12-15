"""Configuration loader for media-dl."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "media-dl" / "config.env"
DEFAULT_MEDIA_DIR = Path.home() / ".local" / "share" / "media-dl" / "videos"


@dataclass(frozen=True)
class MediaDLConfig:
    media_dir: Path
    chrome_profile: str
    config_path: Path


def _is_pure_ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def load_config(
    config_path: Path | None = None,
    override_media_dir: str | None = None,
    override_chrome_profile: str | None = None,
) -> MediaDLConfig:
    cfg_file = Path(
        os.getenv("MEDIA_DL_CONFIG", "") or (config_path or DEFAULT_CONFIG_PATH)
    ).expanduser()

    file_values: dict[str, str] = {}
    if cfg_file.is_file():
        raw = dotenv_values(cfg_file)
        file_values = {k: v.strip() for k, v in raw.items() if k and isinstance(v, str) and v.strip()}

    raw_dir = (
        override_media_dir
        or os.getenv("MEDIA_DL_MEDIA_DIR", "").strip()
        or os.getenv("MEDIA_DIR", "").strip()
        or file_values.get("MEDIA_DIR", "")
        or str(DEFAULT_MEDIA_DIR)
    )
    media_dir = Path(raw_dir).expanduser().resolve()

    if not _is_pure_ascii(str(media_dir)):
        raise ValueError(
            f"MEDIA_DIR must be a pure ASCII path (got: {media_dir}). "
            "Non-ASCII paths cause downstream video CLI tools to fail."
        )

    chrome_profile = (
        override_chrome_profile
        or os.getenv("MEDIA_DL_CHROME_PROFILE", "").strip()
        or os.getenv("CHROME_PROFILE", "").strip()
        or file_values.get("CHROME_PROFILE", "")
    )

    return MediaDLConfig(
        media_dir=media_dir,
        chrome_profile=chrome_profile,
        config_path=cfg_file,
    )
