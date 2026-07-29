"""Surprise montage orchestration.

Ports the three scratchpad "modes" (chill / energy / random) into the app.
Each mode randomizes a set of levers within curated pools, normalizes a random
selection of source clips, builds a length-matched music medley, and renders
through the existing :func:`finishvideo.plan.build_render_plan` pipeline.
"""

from __future__ import annotations

import argparse
import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

from finishvideo.cli import require_tool
from finishvideo.formatting import ffmpeg_number
from finishvideo.medley import build_medley, plan_medley
from finishvideo.normalize import normalize_clip
from finishvideo.plan import build_render_plan
from finishvideo.probe import probe_duration

MUSIC_EXTENSIONS = ("*.mp3", "*.m4a", "*.wav", "*.flac", "*.aac")


@dataclass(frozen=True)
class ModePreset:
    """Curated lever pools for one surprise mode."""

    name: str
    clip_min: int
    clip_max: int
    transitions: tuple[str, ...]
    durations: tuple[float, ...]
    volumes: tuple[float, ...]
    slowmos: tuple[float, ...]
    beat_sync: bool
    bpm: float | None
    music_subdir: str | None
    randomize_beat_sync: bool = False
    randomize_pool: bool = False


@dataclass(frozen=True)
class LeverChoice:
    """The concrete levers chosen for a single reel."""

    clip_count: int
    transition: str
    duration: float
    volume: float
    slowmo: float
    beat_sync: bool
    bpm: float | None
    music_subdir: str | None
    pool_name: str


CHILL = ModePreset(
    name="chill",
    clip_min=8,
    clip_max=18,
    transitions=(
        "fade", "fadeblack", "dissolve", "wipeleft", "slideright", "circleopen",
        "radial", "smoothleft", "pixelize", "zoomin", "diagtl", "smoothup",
    ),
    durations=(0.4, 0.5, 0.6, 0.75, 1.0),
    volumes=(0.7, 0.75, 0.8, 0.85),
    slowmos=(1.5, 1.75, 2.0),
    beat_sync=False,
    bpm=None,
    music_subdir="chill",
)

ENERGY = ModePreset(
    name="energy",
    clip_min=10,
    clip_max=16,
    transitions=(
        "zoomin", "slideright", "slideleft", "hlslice", "pixelize", "wipeleft",
        "circleopen", "smoothright",
    ),
    durations=(0.3, 0.35, 0.4, 0.5),
    volumes=(0.9,),
    # Beat-synced modes pin slowmo to 2.0 so cuts stay on the beat grid.
    slowmos=(2.0,),
    beat_sync=True,
    bpm=120.0,
    music_subdir="energy",
)

RANDOM = ModePreset(
    name="random",
    clip_min=8,
    clip_max=18,
    transitions=(
        "fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight",
        "wipeup", "wipedown", "slideleft", "slideright", "slideup", "slidedown",
        "circleopen", "circleclose", "radial", "smoothleft", "smoothright",
        "smoothup", "smoothdown", "pixelize", "hlslice", "hrslice", "diagtl",
        "diagbr", "zoomin", "squeezev", "squeezeh",
    ),
    durations=(0.3, 0.4, 0.5, 0.6, 0.75, 1.0),
    volumes=(0.7, 0.75, 0.8, 0.85, 0.9, 0.95),
    slowmos=(1.5, 1.75, 2.0, 2.25, 2.5),
    beat_sync=False,
    bpm=None,
    music_subdir=None,
    randomize_beat_sync=True,
    randomize_pool=True,
)

PRESETS = {"chill": CHILL, "energy": ENERGY, "random": RANDOM}


def choose_levers(preset: ModePreset, rng: random.Random) -> LeverChoice:
    """Draw one reel's levers from ``preset``'s pools using ``rng``."""
    clip_count = rng.randint(preset.clip_min, preset.clip_max)
    transition = rng.choice(preset.transitions)
    duration = rng.choice(preset.durations)
    volume = rng.choice(preset.volumes)

    if preset.randomize_beat_sync and rng.random() < 0.5:
        beat_sync, bpm, slowmo = True, 120.0, 2.0
    elif preset.beat_sync:
        beat_sync, bpm, slowmo = True, preset.bpm, preset.slowmos[0]
    else:
        beat_sync, bpm, slowmo = False, None, rng.choice(preset.slowmos)

    if preset.randomize_pool:
        pool_name = rng.choice(("chill", "energy", "everything"))
        music_subdir = None if pool_name == "everything" else pool_name
    else:
        pool_name = preset.music_subdir or "everything"
        music_subdir = preset.music_subdir

    return LeverChoice(
        clip_count=clip_count,
        transition=transition,
        duration=duration,
        volume=volume,
        slowmo=slowmo,
        beat_sync=beat_sync,
        bpm=bpm,
        music_subdir=music_subdir,
        pool_name=pool_name,
    )


def pick_clips(source_dir: Path, rng: random.Random, count: int) -> list[Path]:
    """Shuffle the ``*.mp4`` files in ``source_dir`` and return up to ``count``."""
    clips = sorted(source_dir.glob("*.mp4"))
    if len(clips) < 2:
        raise SystemExit(
            f"error: need at least 2 .mp4 clips in {source_dir}, found {len(clips)}"
        )
    shuffled = list(clips)
    rng.shuffle(shuffled)
    return shuffled[: min(count, len(shuffled))]


def resolve_music_pool(music_dir: Path, subdir: str | None) -> list[Path]:
    """Collect audio tracks from ``music_dir`` (or its ``subdir`` if present).

    Search is recursive: a specific ``subdir`` pools that folder and anything
    nested under it, while the "everything" pool (``subdir=None``) recurses the
    whole ``music_dir``, including the per-mode subfolders.
    """
    base = music_dir / subdir if subdir else music_dir
    if subdir and not base.is_dir():
        base = music_dir

    tracks: list[Path] = []
    for pattern in MUSIC_EXTENSIONS:
        tracks.extend(base.rglob(pattern))
    tracks = sorted(set(tracks))

    if not tracks:
        raise SystemExit(f"error: no audio tracks found in {base}")
    return tracks


def _make_namespace(levers: LeverChoice, music: Path | None) -> argparse.Namespace:
    return argparse.Namespace(
        music=music,
        beat_sync=levers.beat_sync,
        bpm=levers.bpm,
        duration=levers.duration,
        transition=levers.transition,
        beat_offset=0.0,
        video_codec="libx264",
        video_bitrate="8000k",
        music_volume=levers.volume,
        slowmo=levers.slowmo,
        slowmo_fps=60.0,
    )


def _indexed_output(output: Path, index: int, count: int) -> Path:
    if count == 1:
        return output
    return output.with_name(f"{output.stem}{index + 1}{output.suffix}")


def format_surprise_plan(
    mode: str,
    levers: LeverChoice,
    clips: list[Path],
    playlist: list[Path],
    playlist_total: float,
    target: float,
    output: Path,
) -> str:
    """Render the human-readable plan block (stdout dry-run and .plan.txt)."""
    beat = f"{ffmpeg_number(levers.bpm)}bpm" if levers.beat_sync else "off"
    lines = [
        f"SURPRISE MONTAGE ({mode})",
        f"clips (N): {len(clips)}",
        f"transition: {levers.transition}   duration: {ffmpeg_number(levers.duration)}s",
        (
            f"slowmo: {ffmpeg_number(levers.slowmo)}x @ 60fps   "
            f"beat-sync: {beat}   music-volume: {ffmpeg_number(levers.volume)}"
        ),
        f"music pool: {levers.pool_name}",
        f"final video length: {ffmpeg_number(target)}s",
        f"medley: total {ffmpeg_number(playlist_total)}s from {len(playlist)} tracks",
    ]
    for track in playlist:
        lines.append(f"  + {track.name}")
    lines.append("picked clips:")
    for clip in clips:
        lines.append(f"  - {clip.name}")
    lines.append(f"output: {output}")
    return "\n".join(lines)


def _run_one(
    preset: ModePreset,
    args: argparse.Namespace,
    rng: random.Random,
    output: Path,
    work_root: Path,
) -> None:
    levers = choose_levers(preset, rng)
    clips = pick_clips(args.source_dir, rng, levers.clip_count)
    pool = resolve_music_pool(args.music_dir, levers.music_subdir)
    pool_durations = [(track, probe_duration(track)) for track in pool]

    if args.dry_run:
        render_clips = clips
    else:
        work_dir = work_root / output.stem
        work_dir.mkdir(parents=True, exist_ok=True)
        render_clips = []
        for index, clip in enumerate(clips):
            dest = work_dir / f"n{index}.mp4"
            normalize_clip(clip, dest, args.width, args.height, args.fps)
            render_clips.append(dest)

    # Normalization preserves duration, so the music-less plan gives the true
    # final length whether we plan from originals (dry-run) or normalized clips.
    length_plan = build_render_plan(_make_namespace(levers, None), render_clips, output)
    target = length_plan.output_duration

    playlist = plan_medley(target, pool_durations)
    duration_by_path = dict(pool_durations)
    playlist_total = sum(duration_by_path[track] for track in playlist)

    plan_text = format_surprise_plan(
        preset.name, levers, clips, playlist, playlist_total, target, output
    )

    if args.dry_run:
        print(plan_text)
        print()
        return

    work_dir = work_root / output.stem
    medley_path = work_dir / "medley.m4a"
    build_medley(playlist, medley_path)

    plan = build_render_plan(_make_namespace(levers, medley_path), render_clips, output)
    plan_path = output.with_suffix(output.suffix + ".plan.txt")
    plan_path.write_text(plan_text + "\n")

    subprocess.run(plan.command, check=True)
    print(f"Created {output}")
    print(f"Plan written to {plan_path}")


def run_surprise(preset: ModePreset, args: argparse.Namespace) -> int:
    """Render ``args.count`` surprise reels for ``preset``."""
    require_tool("ffprobe")
    if not args.dry_run:
        require_tool("ffmpeg")

    if not args.source_dir.is_dir():
        raise SystemExit(f"error: source directory not found: {args.source_dir}")
    if not args.music_dir.is_dir():
        raise SystemExit(f"error: music directory not found: {args.music_dir}")

    rng = random.Random(args.seed)
    work_root = args.work_dir or (args.output.parent / f".surprise_{preset.name}_work")

    for index in range(args.count):
        output = _indexed_output(args.output, index, args.count)
        _run_one(preset, args, rng, output, work_root)

    return 0
