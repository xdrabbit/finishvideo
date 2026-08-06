"""ComfyUI Wan 2.2 image-to-video client for generative clip extension.

Talks to a running ComfyUI server (typically reached over an SSH tunnel at
127.0.0.1:8188) to turn a start frame + text prompt into a short video via the
Wan 2.2 I2V 14B fp8 model with the lightx2v 4-step LoRAs. Pure graph/command
builders are separated from the HTTP calls so they can be unit tested.
"""

from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
DEFAULT_NEGATIVE = (
    "低质量，模糊，静止不动，扭曲, blurry, low quality, static, distorted, deformed"
)

# model / support filenames as installed on blackbird's ComfyUI
WAN_HIGH_NOISE = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
WAN_LOW_NOISE = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
WAN_LORA_HIGH = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
WAN_LORA_LOW = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"
WAN_TEXT_ENCODER = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"

WAN_FPS = 16.0  # Wan generates at 16 fps


def wan_frames_for_seconds(seconds: float, fps: float = WAN_FPS) -> int:
    """Frame count for ``seconds`` of Wan video, snapped to the 4n+1 Wan wants."""
    raw = max(1, round(seconds * fps))
    n = round((raw - 1) / 4)
    return max(5, 4 * n + 1)


def wan_gen_dims(
    width: int, height: int, cap: int = 704, multiple: int = 16
) -> tuple[int, int]:
    """Wan-friendly generation dims: source aspect, longest side <= ``cap``,
    each rounded to a multiple of 16. Keeps generation fast and within VRAM;
    the result is scaled back up to the source size at concat time."""
    longest = max(width, height)
    scale = min(1.0, cap / longest)
    gw = max(multiple, round(width * scale / multiple) * multiple)
    gh = max(multiple, round(height * scale / multiple) * multiple)
    return gw, gh


def build_wan_i2v_graph(
    image_name: str,
    prompt: str,
    width: int,
    height: int,
    length: int,
    seed: int,
    negative: str = DEFAULT_NEGATIVE,
) -> dict:
    """Build the ComfyUI API-format graph for Wan 2.2 I2V (lightx2v 4-step).

    Two KSamplerAdvanced passes (high-noise then low-noise) implement the Wan
    2.2 MoE split; cfg 1.0 + euler/simple + shift 8 matches the 4-step LoRAs.
    """
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": WAN_HIGH_NOISE, "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["1", 0], "lora_name": WAN_LORA_HIGH, "strength_model": 1.0}},
        "3": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["2", 0], "shift": 8.0}},
        "4": {"class_type": "UNETLoader",
              "inputs": {"unet_name": WAN_LOW_NOISE, "weight_dtype": "default"}},
        "5": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["4", 0], "lora_name": WAN_LORA_LOW, "strength_model": 1.0}},
        "6": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["5", 0], "shift": 8.0}},
        "7": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": WAN_TEXT_ENCODER, "type": "wan"}},
        "8": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["7", 0]}},
        "9": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["7", 0]}},
        "10": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "11": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "12": {"class_type": "WanImageToVideo",
               "inputs": {"positive": ["8", 0], "negative": ["9", 0], "vae": ["10", 0],
                          "width": width, "height": height, "length": length,
                          "batch_size": 1, "start_image": ["11", 0]}},
        "13": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["3", 0], "add_noise": "enable", "noise_seed": seed,
                          "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                          "positive": ["12", 0], "negative": ["12", 1], "latent_image": ["12", 2],
                          "start_at_step": 0, "end_at_step": 2, "return_with_leftover_noise": "enable"}},
        "14": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["6", 0], "add_noise": "disable", "noise_seed": seed,
                          "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                          "positive": ["12", 0], "negative": ["12", 1], "latent_image": ["13", 0],
                          "start_at_step": 2, "end_at_step": 4, "return_with_leftover_noise": "disable"}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["10", 0]}},
        "16": {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": WAN_FPS}},
        "17": {"class_type": "SaveVideo",
               "inputs": {"video": ["16", 0], "filename_prefix": "finishvideo/ext",
                          "format": "mp4", "codec": "h264"}},
    }


def check_comfy(comfy_url: str) -> None:
    """Raise SystemExit with a helpful message if ComfyUI is not reachable."""
    try:
        urllib.request.urlopen(comfy_url + "/system_stats", timeout=8).read()
    except (urllib.error.URLError, OSError) as exc:
        raise SystemExit(
            f"error: could not reach ComfyUI at {comfy_url} ({exc}). "
            "Is the SSH tunnel up and ComfyUI running? "
            "(ssh -f -N -L 8188:127.0.0.1:8188 blackbird)"
        )


def upload_image(comfy_url: str, path: Path) -> str:
    boundary = uuid.uuid4().hex
    body = io.BytesIO()

    def w(s: str | bytes) -> None:
        body.write(s if isinstance(s, bytes) else s.encode())

    w(f"--{boundary}\r\n")
    w(f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n')
    w("Content-Type: image/png\r\n\r\n")
    w(path.read_bytes())
    w("\r\n")
    w(f"--{boundary}\r\n")
    w('Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n')
    w(f"--{boundary}--\r\n")

    req = urllib.request.Request(
        comfy_url + "/upload/image", data=body.getvalue(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return json.load(urllib.request.urlopen(req, timeout=30))["name"]


def _submit(comfy_url: str, graph: dict, client_id: str) -> str:
    data = json.dumps({"prompt": graph, "client_id": client_id}).encode()
    req = urllib.request.Request(comfy_url + "/prompt", data=data,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]


def _wait(comfy_url: str, prompt_id: str, timeout: float, progress) -> dict:
    start = time.monotonic()
    while True:
        time.sleep(3)
        try:
            hist = json.load(urllib.request.urlopen(
                comfy_url + f"/history/{prompt_id}", timeout=15))
        except (urllib.error.URLError, OSError):
            continue
        if prompt_id in hist:
            status = hist[prompt_id].get("status", {})
            if status.get("status_str") == "error":
                raise SystemExit(f"error: ComfyUI generation failed: {status}")
            if status.get("completed") or status.get("status_str") == "success":
                return hist[prompt_id]["outputs"]
        elapsed = int(time.monotonic() - start)
        progress(f"  generating... t+{elapsed}s")
        if time.monotonic() - start > timeout:
            raise SystemExit(f"error: generation timed out after {timeout}s")


def _download(comfy_url: str, outputs: dict, dest: Path) -> Path:
    fileinfo = None
    for node in outputs.values():
        for key in ("images", "gifs", "videos"):
            if node.get(key):
                fileinfo = node[key][0]
                break
        if fileinfo:
            break
    if not fileinfo:
        raise SystemExit(f"error: no video in ComfyUI outputs: {outputs}")
    query = urllib.parse.urlencode({
        "filename": fileinfo["filename"],
        "subfolder": fileinfo.get("subfolder", ""),
        "type": fileinfo.get("type", "output")})
    data = urllib.request.urlopen(comfy_url + "/view?" + query, timeout=120).read()
    dest.write_bytes(data)
    return dest


def generate_i2v(
    comfy_url: str,
    image_path: Path,
    prompt: str,
    dest: Path,
    width: int,
    height: int,
    length: int,
    seed: int,
    negative: str = DEFAULT_NEGATIVE,
    timeout: float = 600.0,
    progress=lambda _msg: None,
) -> Path:
    """Generate a Wan 2.2 I2V clip from ``image_path`` + ``prompt`` into ``dest``."""
    name = upload_image(comfy_url, image_path)
    graph = build_wan_i2v_graph(name, prompt, width, height, length, seed, negative)
    prompt_id = _submit(comfy_url, graph, uuid.uuid4().hex)
    outputs = _wait(comfy_url, prompt_id, timeout, progress)
    return _download(comfy_url, outputs, dest)
