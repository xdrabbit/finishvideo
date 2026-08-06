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

## Surprise montages

The `surprise-*` subcommands build a randomized slow-motion montage from a
folder of clips in one shot: they pick a random selection of clips, normalize
them to a common portrait frame, randomize the transition/duration/slowmo/volume
levers within curated pools, build a music medley matched to the final length,
and render. Three modes mirror three moods:

- `surprise-chill` — soft transitions, gentle slowmo, no beat sync.
- `surprise-energy` — punchy transitions, 120 BPM beat sync, slowmo pinned to 2×.
- `surprise-random` — every lever randomized, including whether beat sync is on
  and which music pool is used.

```sh
./finishvideo.py surprise-energy ~/clips out.mp4 --music-dir ~/music --seed 5
```

- `source_dir` is a folder of `.mp4` clips; `output` is optional and defaults to
  `surprise_<mode>.mp4`.
- `--music-dir` is required. Tracks are pooled recursively from a per-mode
  subfolder when present (`<music-dir>/chill/`, `<music-dir>/energy/`); otherwise
  the whole directory is used. `surprise-random`'s "everything" pool recurses the
  full `--music-dir`, including those subfolders. The medley builder concatenates
  tracks (repeats allowed) to cover the video, and overshoot is trimmed at render.
- `--seed N` makes a run reproducible — the same seed replays the same choices.
- `--width` / `--height` / `--fps` control the normalized frame (default
  `432x688 @ 24`).
- `--count N` renders N indexed reels (`out1.mp4`, `out2.mp4`, …).
- `--dry-run` prints the chosen plan (clips, levers, medley) without rendering.

Each real render also writes a `<output>.plan.txt` recording exactly what was
chosen, so a montage you like can be traced back to its settings.

## Variation remix

If your library has many near-duplicate clips of the same shot (e.g. `a1.mp4`,
`a2.mp4`, … variations of one moment, plus other shots), `remix` morphs between
them into a dreamy, slowed montage. Because clips in a group are the same shot,
each dissolve reads as the subject melting into a new pose rather than a cut.

```sh
./finishvideo.py remix ~/clips out.mp4 --music-dir ~/music --music-subdir slow-guitar
```

- Clips are grouped into **shots** by filename prefix (`a1`/`a2` → shot `a`) and
  by **subdirectory** (a folder is one group). Groups smaller than `--min-group`
  (default 3) are ignored, so stray files don't become junk shots.
- The montage holds each variation `--seg` seconds (default 3), crossfades into
  the next over `--dissolve` seconds (default 0.9) using a smooth `fade`
  (`--transition`; `fade` is a clean alpha blend, `dissolve` is grainier),
  drifts across shots, and slows the whole thing `--slowmo`× (default 1.7,
  smooth optical-flow
  interpolation). All segments are normalized to `--width`×`--height`
  (default 768×1024) so different shots mix cleanly.
- `--seconds` sets the target length (default 30); the journey and a
  length-matched music medley (from `--music-dir`) are sized to fill it.
- `--seed` makes a run reproducible; `--dry-run` prints the planned journey
  without rendering; a `<output>.plan.txt` records the full journey per render.
- `--ai-extend N` weaves in N segments generated by Wan I2V (see `extend`
  below), each continuing from the previous segment's last frame — so the remix
  includes fresh motion that isn't in the source library. Direct them with
  `--ai-prompt` (repeat it to give each AI segment its own direction, cycled in
  order) and `--comfy-url` for the server. `--ai-finish "..."` makes the final
  segment a directed AI closer so the video ends on a specific moment (e.g.
  "she stands and walks toward the camera"). Requires a running ComfyUI; adds
  ~30–90s per generated segment.

## Generative extension (extend)

`extend` grows a clip by generating new seconds from its **last frame plus a
text prompt**, using the Wan 2.2 image-to-video model on a running ComfyUI
server, then splices the continuation onto the original.

```sh
./finishvideo.py extend clip.mp4 out.mp4 --prompt "she looks up and smiles, camera pushes in" --seconds 2
```

- Requires a reachable **ComfyUI** server with the Wan 2.2 I2V models. Default
  URL is `http://127.0.0.1:8188`; override with `--comfy-url`. On this setup
  ComfyUI runs on the `blackbird` GPU box, reached over an SSH tunnel:
  `ssh -f -N -L 8188:127.0.0.1:8188 blackbird`.
- The clip's last frame seeds the generation, so the seam is near-invisible; the
  duplicate first generated frame is dropped automatically.
- Generation runs at a Wan-friendly size (source aspect, longest side `--cap`,
  default 704) and is scaled back to the source resolution for the join.
- `--seconds` sets how much to add (snapped to Wan's frame grid); `--seed` makes
  a generation reproducible; `--dry-run` prints the plan without contacting the
  server. Roughly 30–90s per clip on an RTX 3090.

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
