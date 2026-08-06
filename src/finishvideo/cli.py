#!/usr/bin/env python3
"""Render multiple MP4 clips into one video with ffmpeg xfade transitions."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from finishvideo.formatting import print_analyze, print_analyze_music, print_dry_run
from finishvideo.audio import probe_audio
from finishvideo.plan import BPM_METADATA, build_render_plan
from finishvideo.probe import probe_media
from finishvideo.timeline import build_beat_grid

SURPRISE_MODES = {
    "surprise-chill": "chill",
    "surprise-energy": "energy",
    "surprise-random": "random",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    effective_argv = sys.argv[1:] if argv is None else argv
    if effective_argv and effective_argv[0] == "analyze":
        return parse_analyze_args(effective_argv[1:])
    if effective_argv and effective_argv[0] == "analyze-music":
        return parse_analyze_music_args(effective_argv[1:])
    if effective_argv and effective_argv[0] in SURPRISE_MODES:
        return parse_surprise_args(effective_argv[0], effective_argv[1:])
    if effective_argv and effective_argv[0] == "remix":
        return parse_remix_args(effective_argv[1:])
    if effective_argv and effective_argv[0] == "extend":
        return parse_extend_args(effective_argv[1:])

    parser = argparse.ArgumentParser(
        prog="finishvideo",
        description="Join MP4 clips with ffmpeg xfade transitions.",
        epilog=(
            "Use 'finishvideo analyze clip1.mp4 clip2.mp4' to inspect sources, "
            "or 'finishvideo analyze-music song.mp3' to inspect music metadata."
        ),
    )
    parser.add_argument(
        "--transition",
        default="fade",
        help="ffmpeg xfade transition name. Default: fade",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.5,
        help="Transition duration in seconds. Default: 0.5",
    )
    parser.add_argument(
        "--beat-sync",
        action="store_true",
        help="Round transition offsets to the nearest beat. Requires --bpm.",
    )
    parser.add_argument(
        "--bpm",
        help="Beats per minute used with --beat-sync, or 'metadata' with --music.",
    )
    parser.add_argument(
        "--beat-offset",
        type=float,
        default=0.0,
        help="Beat grid offset in seconds used with --beat-sync. Default: 0.",
    )
    parser.add_argument(
        "--music",
        type=Path,
        help="Music/audio file to use for the rendered output.",
    )
    parser.add_argument(
        "--music-volume",
        type=float,
        default=1.0,
        help="Music volume multiplier used with --music. Default: 1.0",
    )
    parser.add_argument(
        "--slowmo",
        type=float,
        default=1.0,
        help="Slow final composed video by this factor. Must be >= 1.0. Default: 1.0",
    )
    parser.add_argument(
        "--slowmo-fps",
        type=float,
        default=60.0,
        help="Interpolation frame rate used with --slowmo. Default: 60",
    )
    parser.add_argument(
        "--video-codec",
        default="libx264",
        help="ffmpeg video codec. Default: libx264",
    )
    parser.add_argument(
        "--video-bitrate",
        default="8000k",
        help="ffmpeg video bitrate. Default: 8000k",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print inputs, durations, offsets, and ffmpeg command without rendering.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Input MP4 clips followed by the output MP4 filename.",
    )
    args = parser.parse_args(effective_argv)
    args.command = "render"

    if len(args.paths) < 3:
        parser.error(
            "expected at least two input clips and one output file: "
            "clip1.mp4 clip2.mp4 output.mp4"
        )
    if args.duration <= 0:
        parser.error("--duration must be greater than 0")
    if args.beat_sync and args.bpm is None:
        parser.error("--beat-sync requires --bpm")
    if args.bpm is not None:
        if args.bpm.casefold() == BPM_METADATA:
            args.bpm = BPM_METADATA
        else:
            try:
                args.bpm = float(args.bpm)
            except ValueError:
                parser.error("--bpm must be a positive number or metadata")
            if args.bpm <= 0:
                parser.error("--bpm must be greater than 0")
    if args.bpm == BPM_METADATA and args.music is None:
        parser.error("--bpm metadata requires --music")
    if args.beat_offset < 0:
        parser.error("--beat-offset must be greater than or equal to 0")
    if args.music_volume < 0:
        parser.error("--music-volume must be greater than or equal to 0")
    if args.slowmo < 1.0:
        parser.error("--slowmo must be greater than or equal to 1.0")
    if args.slowmo_fps <= 0:
        parser.error("--slowmo-fps must be greater than 0")

    return args


def parse_analyze_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="finishvideo analyze",
        description="Inspect source media and estimate composed duration.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.5,
        help="Transition duration used for composed duration estimate. Default: 0.5",
    )
    parser.add_argument(
        "clips",
        nargs="+",
        help="Input media files to inspect.",
    )
    args = parser.parse_args(argv)
    args.command = "analyze"

    if args.duration <= 0:
        parser.error("--duration must be greater than 0")

    return args


def parse_analyze_music_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="finishvideo analyze-music",
        description="Inspect music/audio metadata for future beat-grid work.",
    )
    parser.add_argument(
        "music",
        type=Path,
        help="Music/audio file to inspect.",
    )
    parser.add_argument(
        "--bpm",
        type=float,
        help="Beats per minute used for beat-grid preview.",
    )
    parser.add_argument(
        "--beats",
        type=int,
        help="Number of beat timestamps to preview.",
    )
    parser.add_argument(
        "--beat-offset",
        type=float,
        default=0.0,
        help="Beat grid offset in seconds for preview. Default: 0.",
    )
    args = parser.parse_args(argv)
    args.command = "analyze-music"

    if args.bpm is not None and args.bpm <= 0:
        parser.error("--bpm must be greater than 0")
    if args.beats is not None and args.beats <= 0:
        parser.error("--beats must be greater than 0")
    if args.beat_offset < 0:
        parser.error("--beat-offset must be greater than or equal to 0")

    return args


def parse_surprise_args(command: str, argv: list[str] | None = None) -> argparse.Namespace:
    mode = SURPRISE_MODES[command]
    parser = argparse.ArgumentParser(
        prog=f"finishvideo {command}",
        description=(
            f"Render a randomized {mode} slow-motion montage from a folder of clips."
        ),
    )
    parser.add_argument(
        "source_dir",
        type=Path,
        help="Directory of source .mp4 clips to sample from.",
    )
    parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        help=f"Output .mp4 path. Default: surprise_{mode}.mp4",
    )
    parser.add_argument(
        "--music-dir",
        type=Path,
        required=True,
        dest="music_dir",
        help=(
            "Directory of music tracks. A per-mode subfolder (chill/, energy/) "
            "is preferred when present; otherwise the flat directory is pooled."
        ),
    )
    parser.add_argument(
        "--seed",
        type=int,
        help="Random seed. Repeating a seed reproduces the same choices.",
    )
    parser.add_argument(
        "--width", type=int, default=432, help="Normalized frame width. Default: 432"
    )
    parser.add_argument(
        "--height", type=int, default=688, help="Normalized frame height. Default: 688"
    )
    parser.add_argument(
        "--fps", type=float, default=24.0, help="Normalized frame rate. Default: 24"
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        dest="work_dir",
        help="Directory for normalized clips and medley files. Default: beside output.",
    )
    parser.add_argument(
        "--count", type=int, default=1, help="Number of reels to render. Default: 1"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the chosen plan without normalizing or rendering.",
    )
    args = parser.parse_args(argv)
    args.command = command
    args.mode = mode

    if args.output is None:
        args.output = Path(f"surprise_{mode}.mp4")
    if args.count < 1:
        parser.error("--count must be greater than or equal to 1")
    if args.width <= 0 or args.height <= 0:
        parser.error("--width and --height must be greater than 0")
    if args.fps <= 0:
        parser.error("--fps must be greater than 0")

    return args


def parse_remix_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="finishvideo remix",
        description=(
            "Morph between variations of the same shot into a dreamy montage. "
            "Groups clips by filename prefix (a1/a2) or subdirectory."
        ),
    )
    parser.add_argument(
        "source_dir",
        type=Path,
        help="Directory of variation clips (grouped by prefix and/or subfolders).",
    )
    parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        default=Path("remix.mp4"),
        help="Output .mp4 path. Default: remix.mp4",
    )
    parser.add_argument(
        "--music-dir",
        type=Path,
        required=True,
        dest="music_dir",
        help="Directory of music tracks (a length-matched medley is built from these).",
    )
    parser.add_argument(
        "--music-subdir",
        dest="music_subdir",
        help="Music subfolder to prefer (e.g. slow-guitar). Default: whole --music-dir.",
    )
    parser.add_argument(
        "--seconds", type=float, default=30.0, help="Target length in seconds. Default: 30"
    )
    parser.add_argument(
        "--seg", type=float, default=3.0, help="Seconds held per variation. Default: 3"
    )
    parser.add_argument(
        "--dissolve", type=float, default=0.9, help="Morph/crossfade seconds. Default: 0.9"
    )
    parser.add_argument(
        "--transition", default="fade",
        help="xfade transition between variations. 'fade' is a smooth crossfade; "
        "'dissolve' is grainier. Default: fade",
    )
    parser.add_argument(
        "--slowmo", type=float, default=1.7, help="Slow motion factor (>= 1). Default: 1.7"
    )
    parser.add_argument(
        "--slowmo-fps", type=float, default=48.0, dest="slowmo_fps",
        help="Interpolation frame rate. Default: 48",
    )
    parser.add_argument("--width", type=int, default=768, help="Frame width. Default: 768")
    parser.add_argument("--height", type=int, default=1024, help="Frame height. Default: 1024")
    parser.add_argument(
        "--min-group", type=int, default=3, dest="min_group",
        help="Minimum clips for a group to count as a shot. Default: 3",
    )
    parser.add_argument(
        "--volume", type=float, default=0.9, help="Music volume multiplier. Default: 0.9"
    )
    parser.add_argument("--seed", type=int, help="Random seed for reproducible runs.")
    parser.add_argument(
        "--ai-extend", type=int, default=0, dest="ai_extend",
        help="Generate this many segments with Wan I2V (continuing the moment). "
        "Requires a running ComfyUI. Default: 0",
    )
    parser.add_argument(
        "--ai-prompt", dest="ai_prompt", action="append", default=None,
        help="Prompt for AI-generated segments. Repeat to direct each AI segment "
        "differently (cycled in order). Default: a gentle-motion prompt.",
    )
    parser.add_argument(
        "--ai-finish", dest="ai_finish", default=None,
        help="Make the final segment a directed AI closer with this prompt "
        "(the video ends on it). Works with or without --ai-extend.",
    )
    parser.add_argument(
        "--comfy-url", dest="comfy_url", default=None,
        help="ComfyUI base URL for --ai-extend. Default: http://127.0.0.1:8188",
    )
    parser.add_argument(
        "--ai-cap", type=int, default=704, dest="ai_cap",
        help="Max generation dimension for AI segments (/16). Default: 704",
    )
    parser.add_argument(
        "--work-dir", type=Path, dest="work_dir",
        help="Directory for sliced segments and the medley. Default: beside output.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print the planned journey without slicing or rendering.",
    )
    args = parser.parse_args(argv)
    args.command = "remix"

    if args.comfy_url is None:
        from finishvideo.videogen import DEFAULT_COMFY_URL

        args.comfy_url = DEFAULT_COMFY_URL

    if args.seconds <= 0:
        parser.error("--seconds must be greater than 0")
    if args.seg <= 0:
        parser.error("--seg must be greater than 0")
    if args.dissolve <= 0 or args.dissolve >= args.seg:
        parser.error("--dissolve must be greater than 0 and less than --seg")
    if args.slowmo < 1.0:
        parser.error("--slowmo must be greater than or equal to 1.0")
    if args.slowmo_fps <= 0:
        parser.error("--slowmo-fps must be greater than 0")
    if args.width <= 0 or args.height <= 0:
        parser.error("--width and --height must be greater than 0")
    if args.min_group < 1:
        parser.error("--min-group must be greater than or equal to 1")
    if args.volume < 0:
        parser.error("--volume must be greater than or equal to 0")
    if args.ai_extend < 0:
        parser.error("--ai-extend must be greater than or equal to 0")
    if args.ai_cap <= 0:
        parser.error("--ai-cap must be greater than 0")

    return args


def parse_extend_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="finishvideo extend",
        description=(
            "Extend a clip by generating new seconds from its last frame and a "
            "text prompt, via Wan 2.2 I2V on a running ComfyUI server."
        ),
    )
    parser.add_argument("clip", type=Path, help="Input clip to extend.")
    parser.add_argument(
        "output", type=Path, nargs="?", default=Path("extended.mp4"),
        help="Output .mp4 path. Default: extended.mp4",
    )
    parser.add_argument(
        "--prompt", required=True,
        help="Description of what should happen in the generated continuation.",
    )
    parser.add_argument(
        "--seconds", type=float, default=2.0,
        help="Seconds of new video to generate. Default: 2",
    )
    parser.add_argument(
        "--comfy-url", dest="comfy_url", default=None,
        help="ComfyUI base URL. Default: http://127.0.0.1:8188",
    )
    parser.add_argument(
        "--cap", type=int, default=704,
        help="Max generation dimension (longest side, /16). Default: 704",
    )
    parser.add_argument("--seed", type=int, default=42, help="Generation seed. Default: 42")
    parser.add_argument(
        "--work-dir", type=Path, dest="work_dir",
        help="Directory for the frame, generated clip. Default: beside output.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be generated without contacting ComfyUI.",
    )
    args = parser.parse_args(argv)
    args.command = "extend"

    if args.comfy_url is None:
        from finishvideo.videogen import DEFAULT_COMFY_URL

        args.comfy_url = DEFAULT_COMFY_URL
    if args.seconds <= 0:
        parser.error("--seconds must be greater than 0")
    if args.cap <= 0:
        parser.error("--cap must be greater than 0")

    return args


def require_tool(name: str) -> None:
    if shutil.which(name) is None:
        raise SystemExit(f"error: required tool not found on PATH: {name}")


def run_analyze(args: argparse.Namespace) -> int:
    require_tool("ffprobe")
    clips = [Path(path) for path in args.clips]

    missing = [str(path) for path in clips if not path.exists()]
    if missing:
        raise SystemExit("error: input file not found: " + ", ".join(missing))

    print_analyze([probe_media(clip) for clip in clips], args.duration)
    return 0


def run_analyze_music(args: argparse.Namespace) -> int:
    require_tool("ffprobe")
    if not args.music.exists():
        raise SystemExit(f"error: input file not found: {args.music}")

    audio = probe_audio(args.music)
    preview_bpm = args.bpm
    beat_grid = None

    if args.beats is not None:
        if preview_bpm is None:
            preview_bpm = audio.metadata_bpm
        if preview_bpm is None:
            raise SystemExit("error: --beats requires --bpm or metadata BPM")
        beat_grid = build_beat_grid(preview_bpm, args.beats, args.beat_offset)

    print_analyze_music(audio, beat_grid, preview_bpm, args.beat_offset)
    return 0


def run() -> int:
    args = parse_args()
    if args.command == "analyze":
        return run_analyze(args)
    if args.command == "analyze-music":
        return run_analyze_music(args)
    if args.command in SURPRISE_MODES:
        from finishvideo.surprise import PRESETS, run_surprise

        return run_surprise(PRESETS[args.mode], args)
    if args.command == "remix":
        from finishvideo.remix import run_remix

        return run_remix(args)
    if args.command == "extend":
        from finishvideo.extend import run_extend

        return run_extend(args)

    require_tool("ffprobe")
    if not args.dry_run:
        require_tool("ffmpeg")

    output = Path(args.paths[-1])
    clips = [Path(path) for path in args.paths[:-1]]

    missing = [str(path) for path in clips if not path.exists()]
    if missing:
        raise SystemExit("error: input file not found: " + ", ".join(missing))
    if args.music is not None and not args.music.exists():
        raise SystemExit(f"error: music file not found: {args.music}")

    plan = build_render_plan(args, clips, output)

    if args.dry_run:
        print_dry_run(
            plan.clips,
            plan.durations,
            plan.music_track,
            plan.transition,
            plan.transition_duration,
            plan.transition_offsets,
            plan.beat_sync,
            plan.bpm,
            plan.bpm_source,
            plan.beat_offset,
            plan.music_volume,
            plan.slowmo_factor,
            plan.slowmo_fps,
            plan.output_duration,
            plan.command,
        )
        return 0

    subprocess.run(plan.command, check=True)
    print(f"Created {plan.output}")
    return 0


def main() -> None:
    try:
        raise SystemExit(run())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from exc


if __name__ == "__main__":
    main()
