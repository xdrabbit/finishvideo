"""Local 9:16 edit with synchronized audio, caption overlays and title cards."""

from pathlib import Path
import subprocess
import tempfile

from finishvideo.probe import probe_media


def overlays(folder, index, shot):
    filters = []
    card = "source" not in shot
    for n, (start, end, label, text) in enumerate(shot.get("captions", [])):
        gate = f"enable='gte(t,{start})*lt(t,{end})'"
        if not card:
            filters.append(f"drawbox=x=42:y=815:w=636:h=182:c=0x071824@0.90:t=fill:{gate}")
        lines = text.splitlines()
        for k, line in enumerate([label, *lines]):
            filename = f"caption-{index}-{n}-{k}.txt"
            (folder / filename).write_text(line, encoding="utf-8")
            if card:
                size, y = (108, 458) if not k else (34, 601 + k * 45)
            else:
                size, y = (24, 840) if not k else (37, 845 + k * 48 + (23 if len(lines) == 1 else 0))
            color = "white" if k else "0x79ead9"
            filters.append(f"drawtext=textfile={filename}:expansion=none:font='DejaVu Sans':"
                           f"fontcolor={color}:fontsize={size}:x=(w-tw)/2:y={y}:{gate}")
    return filters


def preview(shots, media: Path, output: Path):
    if output.suffix.lower() != ".mp4" or output.exists():
        raise ValueError("choose a new .mp4 output path")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-filter_complex_threads", "2"]
    graph = []
    next_input = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, (_, key, shot) in enumerate(shots):
            duration = shot["seconds"]
            audio = None
            video_index = next_input
            next_input += 1
            if "source" not in shot:
                cmd.extend(["-f", "lavfi", "-i", f"color=0x071824:s=720x1280:r=24:d={duration}"])
            else:
                path = (media / shot["source"]).resolve()
                if not path.is_relative_to(media.resolve()) or not path.is_file():
                    raise ValueError(f"missing or external media for {key}: {path.name}")
                if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                    cmd.extend(["-loop", "1", "-framerate", "24", "-t", str(duration)])
                else:
                    info = probe_media(path)
                    if not info.resolution or info.duration + 0.001 < duration:
                        raise ValueError(f"invalid or short video for {key}")
                    if info.has_audio:
                        audio = f"[{video_index}:a:0]aresample=48000"
                cmd.extend(["-i", str(path)])
            if "voice" in shot:
                voice = (media / shot["voice"]).resolve()
                if not voice.is_relative_to(media.resolve()) or not voice.is_file():
                    raise ValueError(f"missing or external voice for {key}")
                cmd.extend(["-i", str(voice)])
                audio = f"[{next_input}:a:0]aresample=48000"
                next_input += 1
            filters = ["setpts=PTS-STARTPTS", "fps=24"]
            if shot.get("detail"):
                filters.append("crop=iw/2:ih/2:iw/2:ih/2")
            filters += ["scale=720:1280:force_original_aspect_ratio=increase",
                        "crop=720:1280", "setsar=1", "format=yuv420p", f"trim=duration={duration}"]
            filters.extend(overlays(Path(tmp), i, shot))
            graph.append(f"[{video_index}:v:0]" + ",".join(filters) + f"[v{i}]")
            audio = audio or "anullsrc=r=48000:cl=stereo"
            graph.append(f"{audio},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                         f"apad,atrim=duration={duration},asetpts=PTS-STARTPTS[a{i}]")
        inputs = "".join(f"[v{i}][a{i}]" for i in range(len(shots)))
        graph.append(f"{inputs}concat=n={len(shots)}:v=1:a=1[v][a]")
        cmd.extend(["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-crf", "17", "-preset", "veryfast",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                    str(output.resolve())])
        subprocess.run(cmd, cwd=tmp, check=True)
