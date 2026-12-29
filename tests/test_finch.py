import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from finishvideo.cli import parse_args
from finishvideo.finch import estimate, handoff, timeline
from finishvideo.finch_render import preview
from finishvideo.probe import probe_media


class AirportTests(unittest.TestCase):
    def setUp(self):
        self.project = json.loads((ROOT / "examples/taos-airport.json").read_text())

    def test_plan_without_assets(self):
        self.assertEqual(parse_args(["finch", "example.json"]).command, "finch")
        for name, duration in (("counter", 16), ("arrival", 16), ("quick", 12)):
            shots = timeline(self.project, name)
            self.assertEqual(sum(s["seconds"] for _, _, s in shots), duration)
            local = estimate(self.project, name, "local")
            self.assertEqual((local["used"], local["high"]), (502, 0))

    def test_historical_quotes_never_authorize_work(self):
        for strategy in ("hybrid", "premium"):
            plan = estimate(self.project, "counter", strategy)
            self.assertGreater(plan["used"] + plan["high"], plan["cap"])
            with self.assertRaises(ValueError):
                handoff(plan, [])
        self.project["budget"] = 2000
        self.assertFalse(estimate(self.project, "counter", "hybrid")["jobs"])

    def test_exact_quotes_and_changed_price(self):
        self.project["strategies"]["hybrid"] = [
            dict(shots=[key], provider="test", model="fixture", resolution="720p",
                 range=[price, price]) for key, price in (("question", 200), ("keys", 108))
        ]
        plan = estimate(self.project, "counter", "hybrid")
        approvals = [f"{k}={v[0]}" for k, v in plan["jobs"].items()]
        self.assertEqual(handoff(plan, approvals)["total_including_spent"], 810)
        for invalid in ([], approvals[:1], approvals + approvals):
            with self.assertRaises(ValueError):
                handoff(plan, invalid)
        for value in (109, 100):
            self.project["strategies"]["hybrid"][1]["range"] = [value, value]
            with self.assertRaises(ValueError):
                handoff(estimate(self.project, "counter", "hybrid"), approvals)

    def test_bad_charges(self):
        for value in (-1, True, 1.5):
            self.project["spent"]["extra"] = value
            with self.assertRaises(ValueError):
                estimate(self.project, "counter", "hybrid")

    def test_invalid_captions(self):
        self.project["shots"]["question"]["seconds"] = 2
        with self.assertRaises(ValueError):
            timeline(self.project, "counter")

    def test_missing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "missing"):
                preview(timeline(self.project, "quick"), Path(tmp), Path(tmp) / "out.mp4")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
    def test_audio_after_silent_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=s=90x160:d=1", "-f", "lavfi", "-i", "sine=d=1",
                            str(root / "in.mp4")], check=True)
            output = root / "out.mp4"
            shots = [(0, "card", {"seconds": 1}), (1, "speech", {"seconds": 1,
                      "source": "in.mp4"}), (2, "dub", {"seconds": 1, "voice": "in.mp4"})]
            preview(shots, root, output)
            info = probe_media(output)
            self.assertTrue(info.has_audio)
            self.assertAlmostEqual(info.duration, 3, delta=0.05)
            for offset, audible in ((0.3, False), (1.3, True), (2.3, True)):
                pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(offset),
                                               "-i", str(output), "-t", "0.2", "-f", "u8", "-"])
                self.assertEqual(max(pcm) - min(pcm) > 5, audible)
            with self.assertRaises(ValueError):
                preview(shots, root, output)
