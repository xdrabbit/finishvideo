"""Clip normalization pre-pass for surprise montages.

Source clips vary in resolution and frame rate, which makes xfade concatenation
fail or jump. Each clip is scaled to fill a portrait frame, center-cropped to
the exact target size, resampled to a common fps, and stripped of audio before
it enters the render.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from finishvideo.formatting import ffmpeg_number


def build_normalize_command(
    source: Path,
    dest: Path,
    width: int,
    height: int,
    fps: float,
) -> list[str]:
    """Build the ffmpeg command that normalizes ``source`` into ``dest``."""
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={ffmpeg_number(fps)},setsar=1"
    )
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vf",
        video_filter,
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-an",
        str(dest),
    ]


def normalize_clip(
    source: Path,
    dest: Path,
    width: int,
    height: int,
    fps: float,
) -> Path:
    """Normalize ``source`` into ``dest`` and return the destination path."""
    subprocess.run(build_normalize_command(source, dest, width, height, fps), check=True)
    return dest
