# finishvideo

`finishvideo.py` joins multiple MP4 clips into one output video using `ffprobe`
for clip durations and `ffmpeg` `xfade` filters for transitions.

## Requirements

- Python 3.10 or newer
- `ffmpeg` and `ffprobe` on your `PATH`

## Install

Run directly from a source checkout:

```sh
./finishvideo.py clip1.mp4 clip2.mp4 output.mp4
```

Or install it as a local command:

```sh
python3 -m pip install .
finishvideo clip1.mp4 clip2.mp4 output.mp4
```

## Usage

Pass two or more input MP4 files followed by the output filename:

```sh
./finishvideo.py clip1.mp4 clip2.mp4 output.mp4
```

Use a different `xfade` transition:

```sh
./finishvideo.py --transition wipeleft clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Set the transition duration:

```sh
./finishvideo.py --duration 0.75 clip1.mp4 clip2.mp4 output.mp4
```

Use macOS hardware HEVC encoding when running on a Mac:

```sh
./finishvideo.py --video-codec hevc_videotoolbox --video-bitrate 8000k clip1.mp4 clip2.mp4 output.mp4
```

Round transition offsets to the nearest beat:

```sh
./finishvideo.py --beat-sync --bpm 124 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Use a music file's metadata BPM tag for beat sync:

```sh
./finishvideo.py --beat-sync --bpm metadata --music song.mp3 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Shift the beat grid before snapping transition offsets:

```sh
./finishvideo.py --beat-sync --bpm 124 --beat-offset 0.12 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Use a music track as the final output audio:

```sh
./finishvideo.py --music song.mp3 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Lower the music volume:

```sh
./finishvideo.py --music song.mp3 --music-volume 0.7 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Render the final composed video in smooth slow motion:

```sh
./finishvideo.py --slowmo 2 --slowmo-fps 60 clip1.mp4 clip2.mp4 output_slow.mp4
```

Render beat-synced video with metadata BPM, music, and slow motion:

```sh
./finishvideo.py --music song.mp3 --beat-sync --bpm metadata --slowmo 2 --slowmo-fps 60 clip1.mp4 clip2.mp4 output_slow.mp4
```

Preview the computed durations, offsets, and ffmpeg command without rendering:

```sh
./finishvideo.py --dry-run clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Preview beat-synced offsets before rendering:

```sh
./finishvideo.py --dry-run --music song.mp3 --beat-sync --bpm 124 --beat-offset 0.12 clip1.mp4 clip2.mp4 clip3.mp4 output.mp4
```

Analyze clips before rendering:

```sh
./finishvideo.py analyze clip1.mp4 clip2.mp4 clip3.mp4
```

Analyze music metadata:

```sh
./finishvideo.py analyze-music song.mp3
```

Preview a beat grid from a known BPM without rendering:

```sh
./finishvideo.py analyze-music song.mp3 --bpm 124 --beats 16
```

Shift the preview beat grid:

```sh
./finishvideo.py analyze-music song.mp3 --bpm 124 --beats 16 --beat-offset 0.12
```

Options:

- `--transition`: ffmpeg `xfade` transition name. Defaults to `fade`.
- `--duration`: transition length in seconds. Defaults to `0.5`.
- `--beat-sync`: round each transition offset to the nearest beat.
- `--bpm`: beats per minute for `--beat-sync`, or `metadata` to use a usable
  BPM tag from `--music`.
- `--beat-offset`: beat grid offset in seconds for `--beat-sync`. Defaults to `0`.
- `--music`: music/audio file to use as the final output audio track.
- `--music-volume`: music volume multiplier used with `--music`. Defaults to `1.0`;
  use values such as `0.7` to lower the track.
- `--slowmo`: slow the final composed video by this factor after transitions.
  Defaults to `1.0`, which disables slow motion. Values must be `>= 1.0`.
- `--slowmo-fps`: interpolation frame rate for `--slowmo`. Defaults to `60`.
- `--video-codec`: ffmpeg video codec. Defaults to `libx264` for Linux and broad compatibility.
- `--video-bitrate`: ffmpeg video bitrate. Defaults to `8000k`.
- `--dry-run`: print input clips, durations, transition settings, computed
  offsets, music metadata, and the ffmpeg command without running ffmpeg.
- `analyze-music --bpm`: BPM used for beat-grid preview.
- `analyze-music --beats`: number of beat timestamps to preview.
- `analyze-music --beat-offset`: beat grid offset in seconds for preview.

Notes:

- Beat sync currently snaps transition offsets to a manual BPM grid starting at
  time zero, plus optional `--beat-offset`; it does not perform automatic audio
  beat detection yet.
- `--beat-sync --bpm metadata --music song.mp3` uses only simple music metadata
  tags. It does not infer BPM from the waveform or detect onsets.
- `analyze-music` reads audio stream and container metadata, including tags such
  as `BPM`, `TBPM`, `tempo`, and `initialkey` when present. It also reports a
  conservative metadata BPM from simple numeric `BPM`, `TBPM`, `tempo`, or
  `initialbpm` tag values when present.
- Metadata BPM is useful as a known reference when the tag came from a trusted
  source. If automatic BPM detection is added later, this gives a debuggable
  ground truth to compare against when detection disagrees.
- `analyze-music --beats` previews a lightweight beat grid from `--bpm`, or from
  metadata BPM when `--bpm` is omitted. This is only a timing preview. It is NOT
  automatic beat detection from waveform/audio.
- When `--music` is provided, the music replaces clip audio in the output. The
  render ends at the composed video duration, not at the music duration.
- Slow motion uses FFmpeg optical-flow interpolation via `minterpolate`, not
  AI/RIFE. It is dependency-light and CPU-compatible, but can create artifacts
  on fast motion.

The legacy Bash version is preserved at `legacy/finishvideo.sh`. The original
`~/bin/finishvideo` file has not been deleted.

## FINCH production planning

Run the airport example from a checkout with Python 3.10+. Planning reads JSON
only. No API key, footage or provider account is needed.

```sh
python3 finishvideo.py finch examples/taos-airport.json
```

The example compares three authored edits. The 16-second counter cut holds
on the keys, the 16-second arrival cut establishes the traveler first, and
the 12-second quick cut opens on the translated question. Replace a shot once
in the manifest to update every cut using that shot.

### Local preview

Unpack the original media privately outside the repository. Set MEDIA to
the directory containing the PNG and MP4 files. The bundled JSON lists the
expected names. FFmpeg needs drawtext, fontconfig, libx264 and AAC support.
Use a new output name for each render.

```sh
MEDIA="$HOME/Movies/taos-airport"
python3 finishvideo.py finch examples/taos-airport.json --cut counter \
  --media "$MEDIA" --preview counter.mp4
```

The preview is 720×1280 at 24 fps. It uses hard cuts, preserves dialogue,
and pads silent shots. The agent question is captioned over a still and the
keys insert crops the lower right of that still. Replace those sources with
video for live action. Set a shot's optional `voice` to a local audio filename
to replace all sound in that shot, including ambience. Audio is trimmed or
padded to the shot duration. All media paths are relative to the media root.
A shot without a source is a title card. Caption rows are
`[start_seconds, end_seconds, speaker, text]` relative to that shot.
Break long lines manually with JSON `\n`. Preview trusted local media only.

### Estimates and approvals

The sample uses historical illustrative credit ranges. Supply current quotes
before making decisions. Planning does not contact providers or spend credits.
Keep one unit per project. The cap includes all recorded spend. A quote for
multiple shots counts in full when any member appears. No partial discount
is inferred. Ranges and bundles cannot produce a handoff. Use a separate
single-shot quote for each job you want to approve. For example, in a local
copy, replace the hybrid list with the following illustrative entry.

```json
[{"shots":["question"], "provider":"example", "model":"demo",
  "resolution":"720p", "range":[100,100]}]
```

Run the planner with `--cut counter --strategy hybrid`, inspect the printed
quote and shot, then supply the printed token only if you accept it.

```sh
python3 finishvideo.py finch my-project.json --cut counter --strategy hybrid \
  --approve question=TOKEN --handoff approved-jobs.json
```

Repeat `--approve` for every quoted shot in the chosen strategy. For a
subset, create a strategy containing only that subset. Changing a shot,
its quote, budget or recorded spend invalidates the corresponding token.
Tokens identify JSON revisions, not users or media contents. Handoffs are
local review records only. They never submit work, reserve funds or track
actual charges. Update spent amounts and remove completed quotes manually.

### Blackbird local motion test

Use the checkout on Blackbird with Python 3.10+, local ComfyUI on port 8188,
Blender (tested with 4.3), FFmpeg and the unpacked TAOS media directory.
Run these from the checkout root. Choose a fresh output directory per edit.

```sh
python3 finishvideo.py finch blackbird --check
python3 finishvideo.py finch blackbird --media "$MEDIA" --out take1 --generate
```

Only `--generate` uploads the question PNG to local ComfyUI and queues a job.
The fixed graph uses Wan 2.2 I2V 14B FP8 high and low noise, their LightX2V
four-step LoRAs, UMT5 and Wan 2.1 VAE. Defaults are 432×768, 81 frames at
16 fps, seed 702239. For another performance, edit the question's motion
text or pass a different seed. The graph produces silent motion without
phoneme alignment. A voice file in the shot adds audio only.

Reuse an existing result with one of these options instead of generating
again. Failed waits leave the prompt ID in job.txt. A timeout does not
cancel the GPU job. The fetch filename is relative to ComfyUI output/FINCH.

```sh
python3 finishvideo.py finch blackbird --media "$MEDIA" --out edit1 --fetch TAOS_agent_00001_.mp4
python3 finishvideo.py finch blackbird --media "$MEDIA" --out edit2 --job "$(cat take1/job.txt)"
python3 finishvideo.py finch blackbird --media "$MEDIA" --out edit3 --video /path/to/agent.mp4
```

On another workstation on your trusted LAN, add `--url http://blackbird:8188`
to use Blackbird for inference. Blender always runs where FINCH runs.
The API client uses plain HTTP without proxies or redirects. Keep it on
your trusted machine or LAN. The example uses no paid service.

The editor conforms five seconds to 24 fps and builds a portable Blender
Video Sequence Editor project (keep agent-24.mp4 next to agent.blend).
It renders agent.mp4, then FINCH assembles counter.mp4 with the existing
reply and captions. The new project.json and media folder allow recutting
after Blender edits. Keep outputs outside the public checkout.

## Quick smoke test

Create tiny local fixtures:

```sh
scripts/make_smoke_fixtures.sh /tmp/finishvideo-smoke
```

Inspect the generated clips:

```sh
./finishvideo.py analyze /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/clip3.mp4
```

Inspect the generated music metadata:

```sh
./finishvideo.py analyze-music /tmp/finishvideo-smoke/music.m4a
```

Inspect the tagged music metadata:

```sh
ffprobe -v error -show_entries format_tags=BPM -of default=nw=1 /tmp/finishvideo-smoke/music_bpm120.m4a
./finishvideo.py analyze-music /tmp/finishvideo-smoke/music_bpm120.m4a
```

Preview a generated beat grid:

```sh
./finishvideo.py analyze-music /tmp/finishvideo-smoke/music.m4a --bpm 120 --beats 8 --beat-offset 0.1
```

Preview the render command with music:

```sh
./finishvideo.py --dry-run --music /tmp/finishvideo-smoke/music.m4a /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/clip3.mp4 /tmp/finishvideo-smoke/output.mp4
```

Preview the metadata BPM render command:

```sh
./finishvideo.py --dry-run --music /tmp/finishvideo-smoke/music_bpm120.m4a --beat-sync --bpm metadata --beat-offset 0.1 /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/clip3.mp4 /tmp/finishvideo-smoke/output_metadata.mp4
```

Preview a slow-motion render command:

```sh
./finishvideo.py --dry-run --slowmo 2 --slowmo-fps 60 /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/output_slow.mp4
```

Render a tiny output:

```sh
./finishvideo.py --music /tmp/finishvideo-smoke/music.m4a /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/clip3.mp4 /tmp/finishvideo-smoke/output.mp4
```

Render a tiny metadata BPM output:

```sh
./finishvideo.py --music /tmp/finishvideo-smoke/music_bpm120.m4a --beat-sync --bpm metadata --beat-offset 0.1 /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/clip3.mp4 /tmp/finishvideo-smoke/output_metadata.mp4
```

Render a tiny slow-motion output:

```sh
./finishvideo.py --slowmo 2 --slowmo-fps 60 /tmp/finishvideo-smoke/clip1.mp4 /tmp/finishvideo-smoke/clip2.mp4 /tmp/finishvideo-smoke/output_slow.mp4
```

Run unit tests:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```


## Development

Run the unit tests without installing extra dependencies:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

Check Python syntax:

```sh
python3 -m py_compile finishvideo.py src/finishvideo/*.py tests/test_cli.py
```
