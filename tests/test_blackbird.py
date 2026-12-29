import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from finishvideo.blackbird import Comfy, graph, check_models


class LocalRenderTests(unittest.TestCase):
    def test_two_stage_conditioning(self):
        nodes = graph("rental.png", "Ask a question")
        self.assertEqual(nodes["98"]["inputs"]["start_image"], ["97", 0])
        self.assertEqual(nodes["86"]["inputs"]["latent_image"], ["98", 2])
        self.assertEqual(nodes["85"]["inputs"]["latent_image"], ["86", 0])
        self.assertEqual(nodes["85"]["inputs"]["add_noise"], "disable")
        self.assertEqual(nodes["108"]["inputs"]["video"], ["94", 0])

    def test_no_external_origins(self):
        for url in ("http://blackbird.example.com", "http://localhost@invalid",
                    "http://localhost/other", "https://example.com"):
            with self.assertRaises(ValueError):
                Comfy(url)

    def test_upload_submit_and_collect(self):
        client = Comfy("http://blackbird:8188")
        item = dict(filename="TAOS agent.mp4", type="output", subfolder="FINCH")
        history = {"ticket": {"outputs": {"108": {"images": [item]}}}}
        client.request = Mock(side_effect=[b'{"name":"agent.png"}', b'{"prompt_id":"ticket"}',
                                           json.dumps(history).encode(), b"movie"])
        job = client.submit(b"test", "Ask a question", 23)
        self.assertEqual(client.collect(job, 10), b"movie")
        calls = client.request.call_args_list
        self.assertEqual(calls[0].args[0], "/upload/image")
        prompt = json.loads(calls[1].args[1])["prompt"]
        self.assertEqual(prompt["97"]["inputs"]["image"], "agent.png")
        self.assertEqual(prompt["86"]["inputs"]["noise_seed"], 23)
        self.assertEqual(calls[2].args[0], "/history/ticket")
        self.assertIn("TAOS+agent.mp4", calls[3].args[0])

    def test_failed_job_is_not_requeued(self):
        client = Comfy("http://127.0.0.1:8188")
        client.request = Mock(return_value=b'{"test":{"status":{"status_str":"error"}}}')
        with self.assertRaisesRegex(ValueError, "failed"):
            client.collect("test", 1)
        client.request.assert_called_once_with("/history/test")

    def test_model_check(self):
        inventory = {}
        for node in graph("test.png", "test").values():
            schema = inventory.setdefault(node["class_type"], {"input": {"required": {}}})
            for name, value in node["inputs"].items():
                if name.endswith("_name"):
                    schema["input"]["required"].setdefault(name, [[]])[0].append(value)
        check_models(inventory)
        inventory["UNETLoader"]["input"]["required"]["unet_name"][0].pop()
        with self.assertRaisesRegex(ValueError, "missing UNETLoader"):
            check_models(inventory)
