"""Local Wan 2.2 generation and Blender editing for a FINCH shot."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from uuid import uuid4

from finishvideo.probe import probe_media


def graph(image, prompt, seed=702239):
    """Fixed local node set, 81 frames at 16 fps, two denoising stages."""
    nodes = {}

    def add(key, kind, **inputs):
        nodes[key] = {"class_type": kind, "inputs": inputs}
        return [key, 0]

    source = add("97", "LoadImage", image=image)
    clip = add("84", "CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors",
               type="wan", device="default")
    vae = add("90", "VAELoader", vae_name="wan_2.1_vae.safetensors")
    positive = add("93", "CLIPTextEncode", clip=clip, text=prompt)
    negative = add("89", "CLIPTextEncode", clip=clip, text=(
        "text, subtitles, logos, camera movement, distortion, deformed fingers, "
        "talking woman, exaggerated expressions"))
    add("98", "WanImageToVideo", positive=positive, negative=negative, vae=vae,
        start_image=source, width=432, height=768, length=81, batch_size=1)
    latent = ["98", 2]
    for i, stage in enumerate(("high", "low")):
        unet = add(str(95+i), "UNETLoader", weight_dtype="default",
                   unet_name=f"wan2.2_i2v_{stage}_noise_14B_fp8_scaled.safetensors")
        lora = add(str(101+i), "LoraLoaderModelOnly", model=unet, strength_model=1.0,
                   lora_name=f"wan2.2_i2v_lightx2v_4steps_lora_v1_{stage}_noise.safetensors")
        model = add(str(103+i), "ModelSamplingSD3", model=lora, shift=5.0)
        latent = add(str(86-i), "KSamplerAdvanced", model=model, positive=["98", 0],
                     negative=["98", 1], latent_image=latent, steps=4, cfg=1.0,
                     sampler_name="euler", scheduler="simple", noise_seed=0 if i else seed,
                     start_at_step=i*2, end_at_step=i*2+2,
                     add_noise="disable" if i else "enable",
                     return_with_leftover_noise="disable" if i else "enable")
    frames = add("87", "VAEDecode", samples=latent, vae=vae)
    video = add("94", "CreateVideo", images=frames, fps=16)
    add("108", "SaveVideo", video=video, filename_prefix="FINCH/TAOS_question",
        format="mp4", codec="h264")
    return nodes


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Comfy:
    def __init__(self, url):
        addr = urlsplit(url)
        if (addr.scheme != "http" or addr.hostname not in {"blackbird", "127.0.0.1", "localhost"}
                or addr.username or addr.password or addr.path.strip("/") or addr.query
                or addr.fragment):
            raise ValueError("use the local ComfyUI origin on localhost or blackbird")
        self.url = url.rstrip("/")
        self.client = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, route, data=None, mime="application/json"):
        req = Request(self.url + route, data=data, headers={"Content-Type": mime})
        try:
            with self.client.open(req, timeout=60) as response:
                return response.read()
        except HTTPError as exc:
            raise ValueError(f"{route}: {exc.code} {exc.read(500).decode(errors='replace')}") from exc

    def submit(self, png, prompt, seed):
        boundary = uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                f'filename="finch-{boundary}.png"\r\nContent-Type: image/png\r\n\r\n').encode()
        body += png + f"\r\n--{boundary}--\r\n".encode()
        uploaded = json.loads(self.request("/upload/image", body,
                                           f"multipart/form-data; boundary={boundary}"))
        image = "/".join(filter(None, [uploaded.get("subfolder"), uploaded["name"]]))
        payload = json.dumps({"prompt": graph(image, prompt, seed)}).encode()
        return json.loads(self.request("/prompt", payload))["prompt_id"]

    def collect(self, job, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            entry = json.loads(self.request("/history/" + job)).get(job)
            if entry:
                if entry.get("status", {}).get("status_str") == "error":
                    raise ValueError(f"ComfyUI job {job} failed. Check the queue.")
                output = entry["outputs"].get("108", {})
                for field in ("images", "videos", "gifs"):
                    for asset in output.get(field, []):
                        if asset.get("type") == "output" and asset["filename"].endswith(".mp4"):
                            return self.download(asset["filename"], asset.get("subfolder", ""))
                raise ValueError(f"job {job} has no FINCH MP4 on node 108")
            time.sleep(2)
        raise TimeoutError(f"still waiting, resume with --job {job}")

    def download(self, filename, folder):
        return self.request("/view?" + urlencode(dict(filename=filename, subfolder=folder,
                                                      type="output")))


def check_models(inventory):
    for node in graph("test.png", "test").values():
        kind = node["class_type"]
        if kind not in inventory:
            raise ValueError(f"missing ComfyUI node: {kind}")
        schema = inventory[kind]["input"]["required"]
        for field, value in node["inputs"].items():
            if not field.endswith("_name"):
                continue
            options = schema[field]
            choices = options[0] if isinstance(options[0], list) else options[1]["options"]
            if value not in choices:
                raise ValueError(f"missing {kind} weight: {value}")


def edit(source, output):
    info = probe_media(source)
    if not info.resolution or info.duration < 5:
        raise ValueError("need five seconds of video")
    # Conform to 24 fps before importing. The VSE uses one source frame per timeline frame.
    movie = output / "agent-24.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-i", str(source),
                    "-an", "-vf", "fps=24", "-frames:v", "120", "-c:v", "libx264",
                    "-crf", "15", "-pix_fmt", "yuv420p", str(movie)], check=True)
    subprocess.run(["blender", "-b", "--factory-startup", "--disable-autoexec", "-t", "4",
                    "--python-exit-code", "1", "--python", str(Path(__file__).with_name("vse.py")),
                    "--", str(output)], check=True)
    result = probe_media(output / "agent.mp4")
    if result.resolution != "720x1280" or abs(result.duration - 5) > 0.05:
        raise ValueError(f"unexpected edit: {result}")


def run(argv):
    p = argparse.ArgumentParser(prog="finishvideo finch blackbird")
    p.add_argument("--url", default="http://127.0.0.1:8188")
    p.add_argument("--media", type=Path)
    p.add_argument("--project", type=Path, default=Path("examples/taos-airport.json"))
    p.add_argument("--out", type=Path)
    p.add_argument("--seed", type=int, default=702239)
    p.add_argument("--timeout", type=int, default=1800)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--job", help="resume an existing prompt ID")
    mode.add_argument("--video", type=Path, help="edit an existing local MP4 without ComfyUI")
    mode.add_argument("--fetch", help="ComfyUI output name under FINCH/ (no new job)")
    args = p.parse_args(argv)
    client = Comfy(args.url)
    if args.check:
        for binary in ("blender", "ffmpeg", "ffprobe"):
            if not shutil.which(binary):
                p.error(f"missing {binary}")
        print(subprocess.check_output(["blender", "--version"], text=True).splitlines()[0])
        print("ComfyUI devices:", [d["name"] for d in json.loads(
            client.request("/system_stats"))["devices"]])
        inventory = json.loads(client.request("/object_info"))
        check_models(inventory)
        print("Local Wan node types and model filenames found")
        return 0
    if not args.out or not args.media or not args.media.is_dir():
        p.error("provide --media DIR and a new --out DIR")
    if args.job and not all(c.isalnum() or c == "-" for c in args.job):
        p.error("invalid prompt ID")
    if args.fetch and (Path(args.fetch).name != args.fetch or not args.fetch.endswith(".mp4")):
        p.error("supply a bare MP4 filename")
    if args.timeout < 1 or not 0 <= args.seed < 2**64:
        p.error("invalid timeout or seed")
    for tool in ("blender", "ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            p.error(f"missing {tool}")
    project = json.loads(args.project.read_text(encoding="utf-8"))
    shots = project["shots"]
    media = args.media.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = args.video or out / "wan.mp4"
    if args.fetch:
        source.write_bytes(client.download(args.fetch, "FINCH"))
    elif not args.video:
        job = args.job
        if args.generate:
            image = (media / shots["question"]["source"]).resolve()
            if not image.is_relative_to(media) or image.suffix.lower() != ".png":
                p.error("expected a PNG under --media")
            check_models(json.loads(client.request("/object_info")))
            job = client.submit(image.read_bytes(), shots["question"]["motion"], args.seed)
        print("ComfyUI prompt:", job, flush=True)
        (out / "job.txt").write_text(job)
        source.write_bytes(client.collect(job, args.timeout))
    edit(source.resolve(), out)
    for shot in shots.values():
        for field in ("source", "voice"):
            if field in shot:
                path = (media / shot[field]).resolve()
                if not path.is_relative_to(media):
                    p.error("external media")
                target = out / "media" / path.relative_to(media)
                shot[field] = target.relative_to(out).as_posix()
                target.parent.mkdir(exist_ok=True, parents=True)
                if not target.exists():
                    shutil.copyfile(path, target)
    shots["question"]["source"] = "agent.mp4"
    project["cuts"] = {"counter": project["cuts"]["counter"]}
    (out / "project.json").write_text(json.dumps(project, indent=2), encoding="utf-8")
    from finishvideo.finch import timeline
    from finishvideo.finch_render import preview

    preview(timeline(project, "counter"), out, out / "counter.mp4")
    print(out / "counter.mp4")
    return 0
