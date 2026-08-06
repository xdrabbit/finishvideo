"""Variation-remix montage — morph between variations of the same shot.

Given a library of near-duplicate clips grouped into "shots" (by filename
prefix like a1/a2/a3 or by subdirectory), build a dreamy montage that holds
each variation briefly, dissolves (morphs) into the next variation of the same
shot, drifts across shots, and slows the whole thing with optical-flow
interpolation. Because clips within a group are the same shot, each dissolve
reads as the subject melting into a new pose rather than a cut.

Reuses the existing render pipeline: segments are sliced/normalized, then fed
to build_render_plan with a dissolve transition + slowmo, scored by a
length-matched medley.
"""

from __future__ import annotations

import argparse
import math
import random
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from finishvideo.cli import require_tool
from finishvideo.formatting import ffmpeg_number
from finishvideo.medley import build_medley, plan_medley
from finishvideo.plan import build_render_plan
from finishvideo.probe import probe_duration
from finishvideo.surprise import resolve_music_pool

# leading letters immediately followed by a digit: "a29" -> "a", "b1" -> "b".
# Names like "openart-..." or "grok-video-..." have no letters-then-digit and
# are skipped as loose files (they only group when inside a subdirectory).
PREFIX_RE = re.compile(r"^([A-Za-z]+)\d+")


@dataclass(frozen=True)
class Segment:
    """One slice of one variation clip in the journey."""

    clip: Path
    group: str
    start: float


def discover_groups(source_dir: Path, min_group: int = 3) -> dict[str, list[Path]]:
    """Group the source clips into shots.

    Each immediate subdirectory with enough clips is one group (named after the
    folder); loose ``*.mp4`` files are grouped by their leading-letter prefix.
    Groups smaller than ``min_group`` are dropped so stray singletons (e.g.
    ``openart-*.mp4``) don't become junk shots.
    """
    groups: dict[str, list[Path]] = {}

    for sub in sorted(p for p in source_dir.iterdir() if p.is_dir()):
        clips = sorted(sub.glob("*.mp4"))
        if len(clips) >= min_group:
            groups[sub.name] = clips

    prefixed: dict[str, list[Path]] = {}
    for f in sorted(source_dir.glob("*.mp4")):
        match = PREFIX_RE.match(f.stem)
        if match is None:
            continue
        prefixed.setdefault(match.group(1), []).append(f)
    for name, clips in prefixed.items():
        if len(clips) >= min_group:
            groups[name] = clips

    if not groups:
        raise SystemExit(
            f"error: no variation groups (>= {min_group} clips) found in {source_dir}"
        )
    return groups


def segments_for_target(
    target_seconds: float, seg: float, dissolve: float, slowmo: float
) -> int:
    """How many segments cover ``target_seconds`` after dissolves and slowmo.

    Composed length before slowmo is ``n*seg - (n-1)*dissolve``; slowmo scales
    it by ``slowmo``. Solve for n and round up.
    """
    composed = target_seconds / slowmo
    n = math.ceil((composed - dissolve) / (seg - dissolve))
    return max(2, n)


def plan_segments(
    groups: dict[str, list[Path]],
    rng: random.Random,
    n_segments: int,
    seg: float,
    run_min: int = 3,
    run_max: int = 6,
    min_offset: float = 1.0,
    tail: float = 0.6,
) -> list[Segment]:
    """Plan the journey: stay within a shot for a run of variations, then drift.

    Returns ``n_segments`` segments. Offsets are drawn per clip (deterministic
    for a given ``rng``) and kept inside the clip's duration.
    """
    names = list(groups)
    rng.shuffle(names)

    segments: list[Segment] = []
    gi = 0
    while len(segments) < n_segments:
        name = names[gi % len(names)]
        gi += 1
        pool = list(groups[name])
        rng.shuffle(pool)
        run = rng.randint(run_min, run_max)
        for clip in pool[:run]:
            if len(segments) >= n_segments:
                break
            duration = probe_duration(clip)
            hi = duration - seg - tail
            start = round(rng.uniform(min_offset, hi), 3) if hi > min_offset else 0.0
            segments.append(Segment(clip=clip, group=name, start=start))
    return segments


def build_segment_command(
    source: Path,
    dest: Path,
    start: float,
    duration: float,
    width: int,
    height: int,
    fps: float = 24.0,
) -> list[str]:
    """ffmpeg command to slice ``duration`` from ``source`` at ``start`` and
    normalize it to ``width``x``height`` (scale-to-fill + center-crop), audio
    stripped, so all segments share one frame regardless of source shot."""
    video_filter = (
        f"fps={ffmpeg_number(fps)},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1"
    )
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", ffmpeg_number(start), "-i", str(source), "-t", ffmpeg_number(duration),
        "-vf", video_filter,
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-an",
        str(dest),
    ]


def _make_namespace(args: argparse.Namespace, music: Path | None) -> argparse.Namespace:
    return argparse.Namespace(
        music=music,
        beat_sync=False,
        bpm=None,
        duration=args.dissolve,
        transition="dissolve",
        beat_offset=0.0,
        video_codec="libx264",
        video_bitrate="8000k",
        music_volume=args.volume,
        slowmo=args.slowmo,
        slowmo_fps=args.slowmo_fps,
    )


def format_remix_plan(
    groups: dict[str, list[Path]],
    segments: list[Segment],
    playlist: list[Path],
    target_seconds: float,
    args: argparse.Namespace,
    output: Path,
) -> str:
    lines = [
        "VARIATION REMIX",
        "groups: " + ", ".join(f"{n}({len(c)})" for n, c in groups.items()),
        f"segments: {len(segments)}  hold: {ffmpeg_number(args.seg)}s  "
        f"dissolve: {ffmpeg_number(args.dissolve)}s  slowmo: {ffmpeg_number(args.slowmo)}x",
        f"frame: {args.width}x{args.height}   target length: ~{ffmpeg_number(target_seconds)}s",
        f"medley: {len(playlist)} tracks",
    ]
    for track in playlist:
        lines.append(f"  + {track.name}")
    lines.append("journey:")
    for i, s in enumerate(segments):
        lines.append(f"  {i + 1:>3}. [{s.group}] {s.clip.name} @ {ffmpeg_number(s.start)}s")
    lines.append(f"output: {output}")
    return "\n".join(lines)


def run_remix(args: argparse.Namespace) -> int:
    require_tool("ffprobe")
    if not args.dry_run:
        require_tool("ffmpeg")

    if not args.source_dir.is_dir():
        raise SystemExit(f"error: source directory not found: {args.source_dir}")
    if not args.music_dir.is_dir():
        raise SystemExit(f"error: music directory not found: {args.music_dir}")

    groups = discover_groups(args.source_dir, args.min_group)
    rng = random.Random(args.seed)
    n = segments_for_target(args.seconds, args.seg, args.dissolve, args.slowmo)
    segments = plan_segments(groups, rng, n, args.seg)

    pool = resolve_music_pool(args.music_dir, args.music_subdir)
    pool_durations = [(track, probe_duration(track)) for track in pool]
    est_length = (n * args.seg - (n - 1) * args.dissolve) * args.slowmo
    playlist = plan_medley(est_length, pool_durations)

    output = args.output
    if args.dry_run:
        print(format_remix_plan(groups, segments, playlist, est_length, args, output))
        return 0

    work = args.work_dir or (output.parent / f".remix_{output.stem}_work")
    work.mkdir(parents=True, exist_ok=True)

    seg_files: list[Path] = []
    for i, s in enumerate(segments):
        dest = work / f"s{i:04d}.mp4"
        subprocess.run(
            build_segment_command(
                s.clip, dest, s.start, args.seg, args.width, args.height
            ),
            check=True,
        )
        seg_files.append(dest)

    # music-less plan gives the true final length, then medley covers it.
    length_plan = build_render_plan(_make_namespace(args, None), seg_files, output)
    target_len = length_plan.output_duration
    playlist = plan_medley(target_len, pool_durations)
    medley_path = work / "medley.m4a"
    build_medley(playlist, medley_path)

    plan = build_render_plan(_make_namespace(args, medley_path), seg_files, output)
    plan_text = format_remix_plan(groups, segments, playlist, target_len, args, output)
    plan_path = output.with_suffix(output.suffix + ".plan.txt")
    plan_path.write_text(plan_text + "\n")

    subprocess.run(plan.command, check=True)
    print(f"Created {output}")
    print(f"Plan written to {plan_path}")
    return 0
