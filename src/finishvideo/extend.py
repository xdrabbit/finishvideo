"""Generative clip extension — append AI-generated seconds to a clip.

Grabs the clip's last frame, sends it plus a text prompt to Wan 2.2 I2V (via
ComfyUI on blackbird), then concatenates the generated continuation onto the
original. Because the generation starts from the real last frame, the seam is
near-invisible; the first generated frame (a near-duplicate) is dropped.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from finishvideo import videogen
from finishvideo.cli import require_tool
from finishvideo.formatting import ffmpeg_number
from finishvideo.probe import probe_media


def build_extract_last_frame_command(clip: Path, dest: Path) -> list[str]:
    """ffmpeg command to grab the final frame of ``clip`` as a PNG."""
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-sseof", "-0.2", "-i", str(clip), "-update", "1", "-vframes", "1", str(dest),
    ]


def build_concat_command(
    base: Path, addition: Path, out: Path, width: int, height: int, fps: float
) -> list[str]:
    """ffmpeg command to concat ``base`` + ``addition`` at a common frame.

    Both are normalized to ``width``x``height`` at ``fps``; the addition's first
    frame is dropped (it duplicates the base's last frame) so the join is smooth.
    """
    norm = (
        f"fps={ffmpeg_number(fps)},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1"
    )
    filter_complex = (
        f"[0:v:0]{norm}[b];"
        f"[1:v:0]trim=start_frame=1,setpts=PTS-STARTPTS,{norm}[g];"
        f"[b][g]concat=n=2:v=1:a=0[out]"
    )
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(base), "-i", str(addition),
        "-filter_complex", filter_complex, "-map", "[out]",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
        "-an", str(out),
    ]


def _parse_resolution(resolution: str | None) -> tuple[int, int]:
    if not resolution or "x" not in resolution:
        raise SystemExit("error: could not read source clip resolution")
    w, h = resolution.split("x", 1)
    return int(w), int(h)


def run_extend(args: argparse.Namespace) -> int:
    require_tool("ffprobe")
    if not args.dry_run:
        require_tool("ffmpeg")

    clip = args.clip
    if not clip.exists():
        raise SystemExit(f"error: input file not found: {clip}")

    info = probe_media(clip)
    width, height = _parse_resolution(info.resolution)
    fps = info.fps or 24.0
    gen_w, gen_h = videogen.wan_gen_dims(width, height, args.cap)
    length = videogen.wan_frames_for_seconds(args.seconds)

    print(f"source: {width}x{height} @ {ffmpeg_number(fps)}fps, {ffmpeg_number(info.duration)}s")
    print(f"generate: {gen_w}x{gen_h}, {length} frames (~{ffmpeg_number(length / videogen.WAN_FPS)}s)")
    print(f"prompt: {args.prompt!r}")

    if args.dry_run:
        print(f"comfy-url: {args.comfy_url}  seed: {args.seed}  (dry run — nothing generated)")
        return 0

    videogen.check_comfy(args.comfy_url)

    output = args.output
    work = args.work_dir or (output.parent / f".extend_{output.stem}_work")
    work.mkdir(parents=True, exist_ok=True)

    frame = work / "last_frame.png"
    subprocess.run(build_extract_last_frame_command(clip, frame), check=True)

    gen = work / "generated.mp4"
    print("contacting ComfyUI (Wan 2.2 I2V)...")
    videogen.generate_i2v(
        args.comfy_url, frame, args.prompt, gen,
        gen_w, gen_h, length, args.seed, progress=print,
    )

    subprocess.run(build_concat_command(clip, gen, output, width, height, fps), check=True)
    print(f"Created {output}")
    return 0
