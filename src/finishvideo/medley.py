"""Music medley planning and concatenation for surprise montages.

A medley covers a target video length by concatenating tracks from a pool
(repeats allowed). Overshoot is trimmed for free at render time via the
existing ``-t output_duration`` flag; undershoot leaves silence, so the
planner always covers the target fully.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def plan_medley(
    target_seconds: float,
    tracks: list[tuple[Path, float]],
) -> list[Path]:
    """Greedily choose tracks to fully cover ``target_seconds``.

    ``tracks`` is a list of ``(path, duration)`` pairs. Each step appends the
    track whose duration is closest to the remaining gap, until the running
    total reaches the target. Returns the ordered playlist of paths.
    """
    usable = [(path, duration) for path, duration in tracks if duration > 0]
    if not usable:
        raise ValueError("medley requires at least one track with positive duration")

    playlist: list[Path] = []
    total = 0.0
    while total < target_seconds:
        remaining = target_seconds - total
        path, duration = min(usable, key=lambda item: abs(item[1] - remaining))
        playlist.append(path)
        total += duration

    if not playlist:
        # target_seconds <= 0: still emit a single track so the render has audio.
        playlist.append(usable[0][0])

    return playlist


def build_medley_command(tracks: list[Path], output: Path) -> list[str]:
    """Build the ffmpeg command that concatenates ``tracks`` into ``output``."""
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for track in tracks:
        command.extend(["-i", str(track)])

    filter_parts = [
        f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo[a{index}]"
        for index in range(len(tracks))
    ]
    labels = "".join(f"[a{index}]" for index in range(len(tracks)))
    filter_complex = (
        ";".join(filter_parts)
        + f";{labels}concat=n={len(tracks)}:v=0:a=1[out]"
    )

    command.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(output),
        ]
    )
    return command


def build_medley(tracks: list[Path], output: Path) -> Path:
    """Render the concatenated medley file and return its path."""
    subprocess.run(build_medley_command(tracks, output), check=True)
    return output
