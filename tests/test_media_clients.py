# -*- coding: utf-8 -*-
import base64
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from bidagent.asset_search import AssetFinder
from bidagent.llm import LLMConfig, OpenAICompatibleImageClient

PNG = io.BytesIO()
Image.new("RGB", (24, 16), (200, 30, 30)).save(PNG, format="PNG")


class _Handler(BaseHTTPRequestHandler):
    seen_image_generation = False

    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path.endswith("/images/generations"):
            _Handler.seen_image_generation = True
            body = {"data": [{"b64_json": base64.b64encode(PNG.getvalue()).decode()}]}
        else:
            body = {"choices": [{"message": {"content": json.dumps({
                "description": "2024年度审计报告", "kind": "审计报告",
                "suggested_section": "4.7 财务状况"}, ensure_ascii=False)}}]}
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MediaClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_image_generation_client(self):
        cfg = LLMConfig(base_url=f"http://127.0.0.1:{self.port}/v1", api_key="",
                        model="chat", image_model="image", use_tools=False)
        data = OpenAICompatibleImageClient(cfg).generate("test image")
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertTrue(_Handler.seen_image_generation)

    def test_llm_vision_fallback_for_blank_image(self):
        with tempfile.TemporaryDirectory() as td:
            Image.new("RGB", (200, 120), "white").save(os.path.join(td, "a.png"))
            cfg = LLMConfig(base_url=f"http://127.0.0.1:{self.port}/v1", api_key="",
                            model="vision", use_tools=False)
            finder = AssetFinder(td, vision_config=cfg)
            got = finder.find_images(["审计报告"])
            self.assertEqual([p.name for p in got], ["a.png"])
            self.assertEqual(finder.stats()["vision_used"], 1)


if __name__ == "__main__":
    unittest.main()
