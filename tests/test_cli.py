from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
import io
import random
import sys
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from finishvideo.audio import AudioInfo, extract_bpm_from_tags, parse_audio_probe_json
from finishvideo.cli import parse_args
from finishvideo.formatting import (
    ffmpeg_number,
    print_analyze,
    print_analyze_music,
    print_dry_run,
)
from finishvideo.plan import build_render_plan, resolve_bpm
from finishvideo.probe import ClipInfo, parse_fps, parse_probe_json
from finishvideo.render import apply_slowmo_filter, build_ffmpeg_command, build_xfade_filter
from finishvideo.medley import build_medley_command, plan_medley
from finishvideo.normalize import build_normalize_command
from finishvideo.surprise import (
    PRESETS,
    choose_levers,
    pick_clips,
    resolve_music_pool,
    run_surprise,
)
from finishvideo.remix import (
    assign_ai_segments,
    build_segment_command,
    discover_groups,
    plan_segments,
    run_remix,
    segments_for_target,
)
from finishvideo.extend import (
    build_concat_command,
    build_extract_last_frame_command,
    run_extend,
)
from finishvideo.videogen import (
    build_wan_i2v_graph,
    wan_frames_for_seconds,
    wan_gen_dims,
)
from finishvideo.timeline import (
    TransitionOffset,
    build_beat_grid,
    compute_output_duration,
    compute_transition_offsets,
    estimate_composed_duration,
    rounded_to_beat,
)


class FormatTests(unittest.TestCase):
    def test_ffmpeg_number_trims_trailing_zeroes(self) -> None:
        self.assertEqual(ffmpeg_number(1.500000), "1.5")
        self.assertEqual(ffmpeg_number(2.0), "2")
        self.assertEqual(ffmpeg_number(0.333333333), "0.333333")


class BeatTests(unittest.TestCase):
    def test_rounded_to_beat(self) -> None:
        self.assertEqual(rounded_to_beat(1.01, 120), 1.0)
        self.assertEqual(rounded_to_beat(1.26, 120), 1.5)

    def test_rounded_to_beat_with_offset(self) -> None:
        self.assertEqual(rounded_to_beat(1.01, 120, 0.25), 1.25)
        self.assertEqual(rounded_to_beat(1.49, 120, 0.25), 1.25)

    def test_build_beat_grid_with_offset(self) -> None:
        self.assertEqual(build_beat_grid(120, 4, 0.1), [0.1, 0.6, 1.1, 1.6])


class RenderBpmTests(unittest.TestCase):
    def test_numeric_bpm_still_parses(self) -> None:
        args = parse_args(["--beat-sync", "--bpm", "124", "clip1.mp4", "clip2.mp4", "out.mp4"])

        self.assertEqual(args.bpm, 124.0)

    def test_metadata_bpm_parses_case_insensitively(self) -> None:
        args = parse_args(
            [
                "--beat-sync",
                "--bpm",
                "Metadata",
                "--music",
                "song.mp3",
                "clip1.mp4",
                "clip2.mp4",
                "out.mp4",
            ]
        )

        self.assertEqual(args.bpm, "metadata")

    def test_metadata_bpm_requires_music(self) -> None:
        stderr = io.StringIO()

        with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            parse_args(["--beat-sync", "--bpm", "metadata", "clip1.mp4", "clip2.mp4", "out.mp4"])

        self.assertNotEqual(error.exception.code, 0)
        self.assertIn("--bpm metadata requires --music", stderr.getvalue())

    def test_metadata_bpm_resolves_from_audio_info(self) -> None:
        resolution = resolve_bpm(
            Namespace(beat_sync=True, bpm="metadata", music=Path("song.mp3")),
            AudioInfo(
                path=Path("song.mp3"),
                duration=10.0,
                codec="mp3",
                sample_rate=44100,
                channels=2,
                bitrate=None,
                tags={"BPM": "124"},
                metadata_bpm=124.0,
            ),
        )

        self.assertEqual(resolution.bpm, 124.0)
        self.assertEqual(resolution.source, "metadata")

    def test_missing_metadata_bpm_errors_clearly(self) -> None:
        with self.assertRaises(SystemExit) as error:
            resolve_bpm(
                Namespace(beat_sync=True, bpm="metadata", music=Path("song.mp3")),
                AudioInfo(
                    path=Path("song.mp3"),
                    duration=10.0,
                    codec="mp3",
                    sample_rate=44100,
                    channels=2,
                    bitrate=None,
                    tags={},
                    metadata_bpm=None,
                ),
            )

        self.assertIn("usable metadata BPM", str(error.exception))
        self.assertIn("missing, invalid, or ambiguous", str(error.exception))

    def test_dry_run_includes_bpm_source_when_beat_sync_is_active(self) -> None:
        output = io.StringIO()

        with redirect_stdout(output):
            print_dry_run(
                [Path("clip1.mp4"), Path("clip2.mp4")],
                [2.0, 2.0],
                None,
                "fade",
                0.5,
                [TransitionOffset(index=1, before_beat_sync=1.5, after_beat_sync=1.5)],
                True,
                120.0,
                "metadata",
                0.0,
                1.0,
                1.0,
                60.0,
                3.5,
                ["ffmpeg", "-i", "clip1.mp4", "out.mp4"],
            )

        self.assertIn("bpm: 120", output.getvalue())
        self.assertIn("bpm source: metadata", output.getvalue())


class SlowmoParserTests(unittest.TestCase):
    def test_slowmo_options_parse(self) -> None:
        args = parse_args(
            [
                "--slowmo",
                "2",
                "--slowmo-fps",
                "60",
                "clip1.mp4",
                "clip2.mp4",
                "out.mp4",
            ]
        )

        self.assertEqual(args.slowmo, 2.0)
        self.assertEqual(args.slowmo_fps, 60.0)

    def test_slowmo_rejects_less_than_one(self) -> None:
        stderr = io.StringIO()

        with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            parse_args(["--slowmo", "0.5", "clip1.mp4", "clip2.mp4", "out.mp4"])

        self.assertNotEqual(error.exception.code, 0)
        self.assertIn("--slowmo must be greater than or equal to 1.0", stderr.getvalue())

    def test_slowmo_fps_rejects_zero_or_negative(self) -> None:
        for fps in ("0", "-1"):
            with self.subTest(fps=fps):
                stderr = io.StringIO()

                with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                    parse_args(
                        [
                            "--slowmo-fps",
                            fps,
                            "clip1.mp4",
                            "clip2.mp4",
                            "out.mp4",
                        ]
                    )

                self.assertNotEqual(error.exception.code, 0)
                self.assertIn("--slowmo-fps must be greater than 0", stderr.getvalue())


class OffsetTests(unittest.TestCase):
    def test_compute_transition_offsets_without_beat_sync(self) -> None:
        offsets = compute_transition_offsets([10.0, 8.0, 6.0], 0.5, False, None)

        self.assertEqual(
            offsets,
            [
                TransitionOffset(index=1, before_beat_sync=9.5, after_beat_sync=9.5),
                TransitionOffset(index=2, before_beat_sync=17.0, after_beat_sync=17.0),
            ],
        )

    def test_compute_transition_offsets_with_beat_sync(self) -> None:
        offsets = compute_transition_offsets([10.0, 8.0, 6.0], 0.6, True, 120)

        self.assertEqual(offsets[0].before_beat_sync, 9.4)
        self.assertEqual(offsets[0].after_beat_sync, 9.5)
        self.assertEqual(offsets[1].before_beat_sync, 16.8)
        self.assertEqual(offsets[1].after_beat_sync, 17.0)

    def test_compute_transition_offsets_with_beat_offset(self) -> None:
        offsets = compute_transition_offsets([10.0, 8.0], 0.5, True, 120, 0.25)

        self.assertEqual(offsets[0].before_beat_sync, 9.5)
        self.assertEqual(offsets[0].after_beat_sync, 9.25)

    def test_compute_output_duration_uses_final_offset(self) -> None:
        offsets = compute_transition_offsets([10.0, 8.0, 6.0], 0.5, False, None)

        self.assertEqual(compute_output_duration([10.0, 8.0, 6.0], offsets), 23.0)

    def test_estimate_composed_duration_subtracts_transition_overlap(self) -> None:
        self.assertEqual(estimate_composed_duration([2.0, 2.0, 2.0], 0.5), 5.0)


class AnalyzeTests(unittest.TestCase):
    def test_parse_fps_fraction(self) -> None:
        self.assertAlmostEqual(parse_fps("30000/1001"), 29.97002997002997)
        self.assertIsNone(parse_fps("0/0"))
        self.assertIsNone(parse_fps("not-a-rate"))

    def test_parse_probe_json_reads_video_and_audio_metadata(self) -> None:
        clip = parse_probe_json(
            Path("clip.mp4"),
            {
                "format": {"duration": "2.500000"},
                "streams": [
                    {
                        "codec_type": "video",
                        "width": 1920,
                        "height": 1080,
                        "avg_frame_rate": "30000/1001",
                    },
                    {"codec_type": "audio"},
                ],
            },
        )

        self.assertEqual(clip.path, Path("clip.mp4"))
        self.assertEqual(clip.duration, 2.5)
        self.assertEqual(clip.resolution, "1920x1080")
        self.assertAlmostEqual(clip.fps, 29.97002997002997)
        self.assertTrue(clip.has_audio)

    def test_print_analyze_formats_summary(self) -> None:
        output = io.StringIO()

        with redirect_stdout(output):
            print_analyze(
                [
                    ClipInfo(Path("clip1.mp4"), 2.0, "320x240", 30.0, True),
                    ClipInfo(Path("clip2.mp4"), 2.0, None, None, False),
                ],
                0.5,
            )

        text = output.getvalue()
        self.assertIn("path: clip1.mp4", text)
        self.assertIn("resolution: 320x240", text)
        self.assertIn("fps: 30 fps", text)
        self.assertIn("audio: no", text)
        self.assertIn("total source duration: 4s", text)
        self.assertIn("estimated composed duration: 3.5s", text)


class AnalyzeMusicTests(unittest.TestCase):
    def test_extract_bpm_from_tags_reads_common_spellings(self) -> None:
        self.assertEqual(extract_bpm_from_tags({"BPM": "124"}), 124.0)
        self.assertEqual(extract_bpm_from_tags({"TBPM": "124.0"}), 124.0)
        self.assertEqual(extract_bpm_from_tags({"tempo": "124 BPM"}), 124.0)
        self.assertEqual(extract_bpm_from_tags({"initialbpm": "124"}), 124.0)
        self.assertEqual(extract_bpm_from_tags({"bpm": "124"}), 124.0)

    def test_extract_bpm_from_tags_rejects_invalid_or_ambiguous_values(self) -> None:
        self.assertIsNone(extract_bpm_from_tags({}))
        self.assertIsNone(extract_bpm_from_tags({"BPM": "0"}))
        self.assertIsNone(extract_bpm_from_tags({"BPM": "-124"}))
        self.assertIsNone(extract_bpm_from_tags({"BPM": "124-126"}))
        self.assertIsNone(extract_bpm_from_tags({"BPM": "124/125"}))
        self.assertIsNone(extract_bpm_from_tags({"BPM": "124", "TBPM": "125"}))

    def test_parse_audio_probe_json_reads_audio_metadata(self) -> None:
        audio = parse_audio_probe_json(
            Path("song.mp3"),
            {
                "format": {
                    "duration": "12.500000",
                    "bit_rate": "192000",
                    "tags": {"title": "Demo", "BPM": "124"},
                },
                "streams": [
                    {
                        "codec_type": "audio",
                        "codec_name": "mp3",
                        "sample_rate": "44100",
                        "channels": 2,
                        "tags": {"TBPM": "124", "initialkey": "8A"},
                    },
                ],
            },
        )

        self.assertEqual(audio.path, Path("song.mp3"))
        self.assertEqual(audio.duration, 12.5)
        self.assertEqual(audio.codec, "mp3")
        self.assertEqual(audio.sample_rate, 44100)
        self.assertEqual(audio.channels, 2)
        self.assertEqual(audio.bitrate, 192000)
        self.assertEqual(audio.tags["BPM"], "124")
        self.assertEqual(audio.tags["TBPM"], "124")
        self.assertEqual(audio.tags["initialkey"], "8A")
        self.assertEqual(audio.metadata_bpm, 124.0)

    def test_parse_audio_probe_json_uses_stream_duration_and_bitrate_first(self) -> None:
        audio = parse_audio_probe_json(
            Path("song.m4a"),
            {
                "format": {"duration": "12.500000", "bit_rate": "128000"},
                "streams": [
                    {
                        "codec_type": "audio",
                        "duration": "10.000000",
                        "bit_rate": "96000",
                    },
                ],
            },
        )

        self.assertEqual(audio.duration, 10.0)
        self.assertEqual(audio.bitrate, 96000)

    def test_parse_audio_probe_json_errors_without_audio_stream(self) -> None:
        with self.assertRaises(SystemExit) as error:
            parse_audio_probe_json(
                Path("clip.mp4"),
                {"format": {"duration": "2.0"}, "streams": [{"codec_type": "video"}]},
            )

        self.assertIn("no audio stream found", str(error.exception))

    def test_print_analyze_music_formats_metadata(self) -> None:
        output = io.StringIO()

        with redirect_stdout(output):
            print_analyze_music(
                AudioInfo(
                    path=Path("song.mp3"),
                    duration=12.5,
                    codec="mp3",
                    sample_rate=44100,
                    channels=2,
                    bitrate=192000,
                    tags={"BPM": "124", "initialkey": "8A"},
                )
            )

        text = output.getvalue()
        self.assertIn("path: song.mp3", text)
        self.assertIn("duration: 12.5s", text)
        self.assertIn("codec: mp3", text)
        self.assertIn("sample rate: 44100", text)
        self.assertIn("channels: 2", text)
        self.assertIn("bitrate: 192000", text)
        self.assertIn("metadata bpm: unknown", text)
        self.assertIn("BPM: 124", text)
        self.assertIn("initialkey: 8A", text)

    def test_print_analyze_music_formats_metadata_bpm_and_preview(self) -> None:
        output = io.StringIO()

        with redirect_stdout(output):
            print_analyze_music(
                AudioInfo(
                    path=Path("song.mp3"),
                    duration=12.5,
                    codec="mp3",
                    sample_rate=44100,
                    channels=2,
                    bitrate=None,
                    tags={"BPM": "120"},
                    metadata_bpm=120.0,
                ),
                build_beat_grid(120, 3, 0.1),
                120,
                0.1,
            )

        text = output.getvalue()
        self.assertIn("metadata bpm: 120", text)
        self.assertIn("Beat grid preview:", text)
        self.assertIn("beat interval: 0.5s", text)
        self.assertIn("beat count: 3", text)
        self.assertIn("beat offset: 0.1s", text)
        self.assertIn("1: 0.1s", text)
        self.assertIn("2: 0.6s", text)
        self.assertIn("3: 1.1s", text)


class FfmpegBuildTests(unittest.TestCase):
    def test_build_xfade_filter(self) -> None:
        filter_complex, final_video = build_xfade_filter(
            [
                TransitionOffset(index=1, before_beat_sync=9.5, after_beat_sync=9.5),
                TransitionOffset(index=2, before_beat_sync=17.0, after_beat_sync=17.0),
            ],
            "wipeleft",
            0.5,
        )

        self.assertEqual(final_video, "[v2]")
        self.assertEqual(
            filter_complex,
            "[0:v][1:v]xfade=transition=wipeleft:duration=0.5:offset=9.5[v1];"
            "[v1][2:v]xfade=transition=wipeleft:duration=0.5:offset=17[v2]",
        )

    def test_apply_slowmo_filter_appends_interpolation_stage(self) -> None:
        filter_complex, final_video = apply_slowmo_filter(
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]",
            "[v1]",
            2.0,
            60.0,
        )

        self.assertEqual(final_video, "[vslow]")
        self.assertIn("[v1]setpts=2*PTS", filter_complex)
        self.assertIn("minterpolate=fps=60", filter_complex)
        self.assertTrue(filter_complex.endswith("me_mode=bidir[vslow]"))

    def test_apply_slowmo_filter_leaves_normal_speed_unchanged(self) -> None:
        original = "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]"

        filter_complex, final_video = apply_slowmo_filter(original, "[v1]", 1.0, 60.0)

        self.assertEqual(filter_complex, original)
        self.assertEqual(final_video, "[v1]")

    def test_build_ffmpeg_command(self) -> None:
        command = build_ffmpeg_command(
            [Path("clip1.mp4"), Path("clip2.mp4")],
            Path("output.mp4"),
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]",
            "[v1]",
        )

        self.assertEqual(command[:6], ["ffmpeg", "-hide_banner", "-y", "-i", "clip1.mp4", "-i"])
        self.assertIn("-filter_complex", command)
        self.assertIn("libx264", command)
        self.assertIn("8000k", command)
        self.assertEqual(command[-1], "output.mp4")

    def test_build_ffmpeg_command_accepts_custom_encoder(self) -> None:
        command = build_ffmpeg_command(
            [Path("clip1.mp4"), Path("clip2.mp4")],
            Path("output.mp4"),
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]",
            "[v1]",
            "hevc_videotoolbox",
            "12000k",
        )

        self.assertIn("hevc_videotoolbox", command)
        self.assertIn("12000k", command)

    def test_build_ffmpeg_command_with_music_replace(self) -> None:
        command = build_ffmpeg_command(
            [Path("clip1.mp4"), Path("clip2.mp4")],
            Path("output.mp4"),
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]",
            "[v1]",
            music=Path("song.mp3"),
            music_volume=0.7,
            output_duration=17.5,
        )
        filter_complex = command[command.index("-filter_complex") + 1]

        self.assertIn("song.mp3", command)
        self.assertIn("-map", command)
        self.assertIn("[a_music]", command)
        self.assertIn("[2:a]volume=0.7[a_music]", filter_complex)
        self.assertIn("-c:a", command)
        self.assertIn("aac", command)
        self.assertIn("-b:a", command)
        self.assertIn("192k", command)
        self.assertIn("-t", command)
        self.assertIn("17.5", command)
        self.assertNotIn("-shortest", command)
        self.assertNotIn("-an", command)

    def test_build_ffmpeg_command_without_music_keeps_video_only_output(self) -> None:
        command = build_ffmpeg_command(
            [Path("clip1.mp4"), Path("clip2.mp4")],
            Path("output.mp4"),
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=9.5[v1]",
            "[v1]",
        )

        self.assertIn("-an", command)
        self.assertNotIn("-c:a", command)


class RenderPlanTests(unittest.TestCase):
    def test_build_render_plan_collects_render_intent(self) -> None:
        args = Namespace(
            music=None,
            beat_sync=True,
            bpm=120.0,
            duration=0.5,
            transition="fade",
            beat_offset=0.0,
            video_codec="libx264",
            video_bitrate="8000k",
            music_volume=1.0,
            slowmo=1.0,
            slowmo_fps=60.0,
        )

        durations = {Path("clip1.mp4"): 2.0, Path("clip2.mp4"): 2.0}

        with patch("finishvideo.plan.probe_duration", side_effect=durations.__getitem__):
            plan = build_render_plan(
                args,
                [Path("clip1.mp4"), Path("clip2.mp4")],
                Path("out.mp4"),
            )

        self.assertEqual(plan.clips, [Path("clip1.mp4"), Path("clip2.mp4")])
        self.assertEqual(plan.output, Path("out.mp4"))
        self.assertEqual(plan.durations, [2.0, 2.0])
        self.assertEqual(plan.bpm, 120.0)
        self.assertEqual(plan.bpm_source, "manual")
        self.assertEqual(plan.output_duration, 3.5)
        self.assertEqual(plan.final_video, "[v1]")
        self.assertEqual(
            plan.filter_complex,
            "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=1.5[v1]",
        )
        command_filter = plan.command[plan.command.index("-filter_complex") + 1]
        self.assertEqual(command_filter, plan.filter_complex)
        self.assertNotIn("minterpolate", command_filter)
        self.assertEqual(plan.command[plan.command.index("-map") + 1], "[v1]")
        self.assertEqual(plan.command[-1], "out.mp4")

    def test_build_render_plan_multiplies_duration_for_slowmo(self) -> None:
        args = Namespace(
            music=None,
            beat_sync=False,
            bpm=None,
            duration=0.5,
            transition="fade",
            beat_offset=0.0,
            video_codec="libx264",
            video_bitrate="8000k",
            music_volume=1.0,
            slowmo=2.0,
            slowmo_fps=60.0,
        )

        durations = {Path("clip1.mp4"): 2.0, Path("clip2.mp4"): 2.0}

        with patch("finishvideo.plan.probe_duration", side_effect=durations.__getitem__):
            plan = build_render_plan(
                args,
                [Path("clip1.mp4"), Path("clip2.mp4")],
                Path("out.mp4"),
            )

        self.assertEqual(plan.output_duration, 7.0)
        self.assertEqual(plan.final_video, "[vslow]")
        self.assertIn("setpts=2*PTS", plan.filter_complex)


class MedleyTests(unittest.TestCase):
    def test_plan_medley_covers_target(self) -> None:
        tracks = [(Path("a.mp3"), 10.0), (Path("b.mp3"), 4.0)]

        playlist = plan_medley(25.0, tracks)

        total = sum(dict(tracks)[p] for p in playlist)
        self.assertGreaterEqual(total, 25.0)

    def test_plan_medley_picks_track_closest_to_remaining_gap(self) -> None:
        tracks = [(Path("long.mp3"), 10.0), (Path("short.mp3"), 4.0)]

        # Remaining gap is 8s: 10 (gap 2) beats 4 (gap 4), and 10 already covers.
        playlist = plan_medley(8.0, tracks)

        self.assertEqual(playlist, [Path("long.mp3")])

    def test_plan_medley_repeats_single_track(self) -> None:
        playlist = plan_medley(12.0, [(Path("only.mp3"), 5.0)])

        self.assertEqual(playlist, [Path("only.mp3")] * 3)

    def test_plan_medley_rejects_empty_or_zero_duration_pools(self) -> None:
        with self.assertRaises(ValueError):
            plan_medley(10.0, [])
        with self.assertRaises(ValueError):
            plan_medley(10.0, [(Path("silent.mp3"), 0.0)])

    def test_build_medley_command(self) -> None:
        command = build_medley_command(
            [Path("a.mp3"), Path("b.mp3")], Path("medley.m4a")
        )
        filter_complex = command[command.index("-filter_complex") + 1]

        self.assertEqual(command[:3], ["ffmpeg", "-hide_banner", "-loglevel"])
        self.assertIn("a.mp3", command)
        self.assertIn("b.mp3", command)
        self.assertIn("[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0]", filter_complex)
        self.assertIn("[a0][a1]concat=n=2:v=0:a=1[out]", filter_complex)
        self.assertEqual(command[command.index("-map") + 1], "[out]")
        self.assertIn("aac", command)
        self.assertEqual(command[-1], "medley.m4a")


class NormalizeTests(unittest.TestCase):
    def test_build_normalize_command(self) -> None:
        command = build_normalize_command(
            Path("src.mp4"), Path("out.mp4"), 432, 688, 24.0
        )
        video_filter = command[command.index("-vf") + 1]

        self.assertEqual(command[command.index("-i") + 1], "src.mp4")
        self.assertEqual(
            video_filter,
            "scale=432:688:force_original_aspect_ratio=increase,"
            "crop=432:688,fps=24,setsar=1",
        )
        self.assertIn("-an", command)
        self.assertEqual(command[-1], "out.mp4")


class SurpriseTests(unittest.TestCase):
    def test_choose_levers_is_deterministic_for_a_seed(self) -> None:
        preset = PRESETS["random"]

        first = choose_levers(preset, random.Random(7))
        second = choose_levers(preset, random.Random(7))

        self.assertEqual(first, second)

    def test_choose_levers_stays_within_preset_pools(self) -> None:
        rng = random.Random(123)
        for name, preset in PRESETS.items():
            for _ in range(200):
                levers = choose_levers(preset, rng)
                self.assertTrue(preset.clip_min <= levers.clip_count <= preset.clip_max)
                self.assertIn(levers.transition, preset.transitions)
                self.assertIn(levers.duration, preset.durations)
                self.assertIn(levers.volume, preset.volumes)
                if name == "energy":
                    self.assertTrue(levers.beat_sync)
                    self.assertEqual(levers.bpm, 120.0)
                    self.assertEqual(levers.slowmo, 2.0)
                if name == "chill":
                    self.assertFalse(levers.beat_sync)
                    self.assertIn(levers.slowmo, preset.slowmos)
                if name == "random":
                    self.assertIn(levers.pool_name, ("chill", "energy", "everything"))
                    if levers.beat_sync:
                        self.assertEqual(levers.slowmo, 2.0)

    def test_pick_clips_deterministic_subset(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            source = Path(raw)
            names = [f"clip{i}.mp4" for i in range(5)]
            for name in names:
                (source / name).touch()

            first = pick_clips(source, random.Random(1), 3)
            second = pick_clips(source, random.Random(1), 3)

            self.assertEqual(first, second)
            self.assertEqual(len(first), 3)
            self.assertTrue(set(first).issubset({source / n for n in names}))

    def test_pick_clips_requires_two_clips(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            source = Path(raw)
            (source / "lonely.mp4").touch()
            with self.assertRaises(SystemExit):
                pick_clips(source, random.Random(1), 8)

    def test_resolve_music_pool_everything_recurses_subfolders(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            music = Path(raw)
            (music / "chill").mkdir()
            (music / "energy").mkdir()
            (music / "loose.mp3").touch()
            (music / "chill" / "soft.mp3").touch()
            (music / "energy" / "punch.m4a").touch()

            everything = resolve_music_pool(music, None)
            chill_only = resolve_music_pool(music, "chill")

            self.assertEqual(
                everything,
                sorted(
                    {
                        music / "loose.mp3",
                        music / "chill" / "soft.mp3",
                        music / "energy" / "punch.m4a",
                    }
                ),
            )
            self.assertEqual(chill_only, [music / "chill" / "soft.mp3"])

    def test_run_surprise_dry_run_plans_without_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "clips"
            music = root / "music"
            source.mkdir()
            music.mkdir()
            for i in range(12):
                (source / f"clip{i}.mp4").touch()
            for i in range(3):
                (music / f"track{i}.mp3").touch()
            output = root / "out.mp4"

            args = parse_args(
                [
                    "surprise-chill",
                    str(source),
                    str(output),
                    "--music-dir",
                    str(music),
                    "--seed",
                    "1",
                    "--dry-run",
                ]
            )

            buffer = io.StringIO()
            with patch("finishvideo.surprise.require_tool"), patch(
                "finishvideo.surprise.probe_duration", return_value=10.0
            ), patch(
                "finishvideo.plan.probe_duration", return_value=5.0
            ), patch(
                "finishvideo.surprise.subprocess.run"
            ) as run_mock, redirect_stdout(buffer):
                exit_code = run_surprise(PRESETS["chill"], args)

            printed = buffer.getvalue()
            self.assertEqual(exit_code, 0)
            run_mock.assert_not_called()
            self.assertFalse(output.exists())
            self.assertIn("SURPRISE MONTAGE (chill)", printed)
            self.assertIn("picked clips:", printed)
            self.assertIn("medley: total", printed)


class RemixTests(unittest.TestCase):
    def _make_library(self, root: Path) -> None:
        # loose prefix groups a* (4) and b* (2), plus subdir c/ (3)
        for i in range(1, 5):
            (root / f"a{i}.mp4").touch()
        for i in range(1, 3):
            (root / f"b{i}.mp4").touch()
        (root / "openart-xyz.mp4").touch()  # no letters-then-digit -> ignored loose
        csub = root / "c"
        csub.mkdir()
        for i in range(1, 4):
            (csub / f"c{i}.mp4").touch()

    def test_discover_groups_by_prefix_and_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            self._make_library(root)
            groups = discover_groups(root, min_group=3)

            self.assertIn("a", groups)          # 4 loose a*
            self.assertIn("c", groups)          # subdir c/
            self.assertNotIn("b", groups)       # only 2 -> below min_group
            self.assertNotIn("openart", groups)  # stray singleton ignored
            self.assertEqual(len(groups["a"]), 4)
            self.assertEqual(len(groups["c"]), 3)

    def test_discover_groups_errors_when_empty(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(SystemExit):
                discover_groups(Path(raw), min_group=3)

    def test_segments_for_target_math(self) -> None:
        # composed = 30/1.7 = 17.65; n = ceil((17.65-0.9)/(3-0.9)) = ceil(7.98) = 8
        self.assertEqual(segments_for_target(30.0, 3.0, 0.9, 1.7), 8)
        self.assertGreaterEqual(segments_for_target(1.0, 3.0, 0.9, 1.7), 2)

    def test_plan_segments_deterministic_and_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            self._make_library(root)
            groups = discover_groups(root, min_group=3)

            with patch("finishvideo.remix.probe_duration", return_value=10.0):
                first = plan_segments(groups, random.Random(5), 8, 3.0)
                second = plan_segments(groups, random.Random(5), 8, 3.0)

            self.assertEqual([(s.clip, s.start) for s in first],
                             [(s.clip, s.start) for s in second])
            self.assertEqual(len(first), 8)
            for s in first:
                self.assertIn(s.group, groups)
                self.assertTrue(0.0 <= s.start <= 10.0)

    def test_build_segment_command(self) -> None:
        command = build_segment_command(
            Path("src.mp4"), Path("s0.mp4"), 2.5, 3.0, 768, 1024
        )
        vf = command[command.index("-vf") + 1]
        self.assertEqual(command[command.index("-ss") + 1], "2.5")
        self.assertEqual(command[command.index("-t") + 1], "3")
        self.assertIn("scale=768:1024:force_original_aspect_ratio=increase", vf)
        self.assertIn("crop=768:1024", vf)
        self.assertIn("-an", command)
        self.assertEqual(command[-1], "s0.mp4")

    def test_assign_ai_segments_marks_deterministically(self) -> None:
        from finishvideo.remix import Segment

        base = [Segment(Path(f"a{i}.mp4"), "a", 0.0) for i in range(6)]

        first = assign_ai_segments(list(base), 2, random.Random(1))
        second = assign_ai_segments(list(base), 2, random.Random(1))

        self.assertEqual([s.ai for s in first], [s.ai for s in second])
        self.assertEqual(sum(s.ai for s in first), 2)
        self.assertFalse(first[0].ai)  # first segment stays real (needs a prior frame)
        self.assertEqual(assign_ai_segments(list(base), 0, random.Random(1)), base)

    def test_assign_ai_segments_finish_and_per_segment_prompts(self) -> None:
        from finishvideo.remix import Segment

        base = [Segment(Path(f"a{i}.mp4"), "a", 0.0) for i in range(6)]

        result = assign_ai_segments(
            list(base), 2, random.Random(2),
            prompts=["turns head", "flips hair"], finish_prompt="walks to camera",
        )

        # last segment is the directed closer
        self.assertTrue(result[-1].ai)
        self.assertEqual(result[-1].prompt, "walks to camera")
        # two more mid-journey AI segments, prompts drawn from the cycled list
        mid = [s for i, s in enumerate(result) if s.ai and i != len(result) - 1]
        self.assertEqual(len(mid), 2)
        self.assertTrue(all(s.prompt in ("turns head", "flips hair") for s in mid))

    def test_run_remix_ai_dry_run_marks_without_generating(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "clips"
            music = root / "music"
            source.mkdir()
            music.mkdir()
            self._make_library(source)
            (music / "t0.mp3").touch()

            args = parse_args([
                "remix", str(source), str(root / "out.mp4"),
                "--music-dir", str(music), "--seconds", "30",
                "--ai-extend", "2", "--seed", "1", "--dry-run",
            ])

            buffer = io.StringIO()
            with patch("finishvideo.remix.require_tool"), patch(
                "finishvideo.remix.probe_duration", return_value=10.0
            ), patch("finishvideo.videogen.generate_i2v") as gen_mock, patch(
                "finishvideo.videogen.check_comfy"
            ) as comfy_mock, redirect_stdout(buffer):
                code = run_remix(args)

            printed = buffer.getvalue()
            self.assertEqual(code, 0)
            gen_mock.assert_not_called()
            comfy_mock.assert_not_called()
            self.assertIn("(2 AI-generated)", printed)
            self.assertIn("[AI-gen]", printed)

    def test_run_remix_dry_run_plans_without_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "clips"
            music = root / "music"
            source.mkdir()
            music.mkdir()
            self._make_library(source)
            for i in range(2):
                (music / f"t{i}.mp3").touch()
            output = root / "out.mp4"

            args = parse_args([
                "remix", str(source), str(output),
                "--music-dir", str(music), "--seconds", "30", "--seed", "1", "--dry-run",
            ])

            buffer = io.StringIO()
            with patch("finishvideo.remix.require_tool"), patch(
                "finishvideo.remix.probe_duration", return_value=10.0
            ), patch("finishvideo.remix.subprocess.run") as run_mock, redirect_stdout(buffer):
                code = run_remix(args)

            printed = buffer.getvalue()
            self.assertEqual(code, 0)
            run_mock.assert_not_called()
            self.assertFalse(output.exists())
            self.assertIn("VARIATION REMIX", printed)
            self.assertIn("journey:", printed)
            self.assertIn("medley:", printed)


class VideogenTests(unittest.TestCase):
    def test_wan_frames_snaps_to_4n_plus_1(self) -> None:
        self.assertEqual(wan_frames_for_seconds(2.0), 33)   # 32 -> 33
        self.assertEqual(wan_frames_for_seconds(1.0), 17)   # 16 -> 17
        self.assertGreaterEqual(wan_frames_for_seconds(0.1), 5)
        for s in (0.5, 1.0, 2.0, 3.0, 5.0):
            self.assertEqual((wan_frames_for_seconds(s) - 1) % 4, 0)

    def test_wan_gen_dims_caps_and_rounds_to_16(self) -> None:
        # 896x1024 capped at 704 longest side, each /16
        gw, gh = wan_gen_dims(896, 1024, cap=704)
        self.assertLessEqual(max(gw, gh), 704)
        self.assertEqual(gw % 16, 0)
        self.assertEqual(gh % 16, 0)
        # already small enough -> unchanged (both /16)
        self.assertEqual(wan_gen_dims(432, 688, cap=704), (432, 688))

    def test_build_wan_i2v_graph_wires_two_samplers(self) -> None:
        graph = build_wan_i2v_graph("frame.png", "a prompt", 432, 688, 33, 7)
        self.assertEqual(graph["11"]["inputs"]["image"], "frame.png")
        self.assertEqual(graph["8"]["inputs"]["text"], "a prompt")
        self.assertEqual(graph["12"]["inputs"]["length"], 33)
        # high-noise sampler feeds the low-noise sampler's latent
        self.assertEqual(graph["14"]["inputs"]["latent_image"], ["13", 0])
        self.assertEqual(graph["13"]["inputs"]["noise_seed"], 7)
        self.assertEqual(graph["17"]["class_type"], "SaveVideo")


class ExtendTests(unittest.TestCase):
    def test_build_extract_last_frame_command(self) -> None:
        command = build_extract_last_frame_command(Path("clip.mp4"), Path("f.png"))
        self.assertIn("-sseof", command)
        self.assertEqual(command[command.index("-i") + 1], "clip.mp4")
        self.assertEqual(command[-1], "f.png")

    def test_build_concat_command_drops_first_generated_frame(self) -> None:
        command = build_concat_command(
            Path("base.mp4"), Path("gen.mp4"), Path("out.mp4"), 432, 688, 24.0
        )
        filt = command[command.index("-filter_complex") + 1]
        self.assertIn("[1:v:0]trim=start_frame=1", filt)
        self.assertIn("concat=n=2:v=1:a=0[out]", filt)
        self.assertIn("crop=432:688", filt)
        self.assertIn("-an", command)
        self.assertEqual(command[-1], "out.mp4")

    def test_run_extend_dry_run_does_not_touch_comfy(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            clip = Path(raw) / "clip.mp4"
            clip.touch()
            args = parse_args([
                "extend", str(clip), str(Path(raw) / "out.mp4"),
                "--prompt", "camera pushes in", "--seconds", "2", "--dry-run",
            ])
            info = ClipInfo(path=clip, duration=5.0, resolution="432x688",
                            fps=24.0, has_audio=False)
            buffer = io.StringIO()
            with patch("finishvideo.extend.require_tool"), patch(
                "finishvideo.extend.probe_media", return_value=info
            ), patch("finishvideo.extend.subprocess.run") as run_mock, patch(
                "finishvideo.videogen.check_comfy"
            ) as comfy_mock, redirect_stdout(buffer):
                code = run_extend(args)

            printed = buffer.getvalue()
            self.assertEqual(code, 0)
            run_mock.assert_not_called()
            comfy_mock.assert_not_called()
            self.assertIn("generate: 432x688, 33 frames", printed)
            self.assertIn("camera pushes in", printed)


if __name__ == "__main__":
    unittest.main()
