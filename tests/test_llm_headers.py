# -*- coding: utf-8 -*-
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bidagent.agent import BidAgent, ProjectContext
from bidagent.llm import (
    LLMConfig,
    OpenAICompatibleClient,
    format_custom_headers,
    is_opencode_go_base_url,
    normalize_custom_headers,
    normalize_session_id,
)
from bidagent.model_presets import PROVIDER_CHOICES, infer_provider_id, provider_by_id


class _HeaderHandler(BaseHTTPRequestHandler):
    records: list[dict] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        _HeaderHandler.records.append({
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": json.loads(raw.decode("utf-8")),
        })
        data = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "收到。"}}]
        }, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class HeaderConfigTest(unittest.TestCase):
    def test_normalize_custom_headers(self):
        self.assertEqual(normalize_custom_headers({"X-Tenant": "alpha", "X-Trace": " beta "}),
                         {"X-Tenant": "alpha", "X-Trace": "beta"})
        self.assertEqual(normalize_custom_headers("# comment\nX-Tenant: alpha\n\nX-Trace: beta"),
                         {"X-Tenant": "alpha", "X-Trace": "beta"})
        self.assertEqual(normalize_custom_headers("X-A: one\nx-a: two"), {"x-a": "two"})
        self.assertEqual(format_custom_headers({"X-A": "1", "X-B": "2"}), "X-A: 1\nX-B: 2")

    def test_reject_invalid_or_transport_headers(self):
        for value in ("X-Bad", "Bad Header: x", "X-A: one\nnot-a-header", "Host: example.com",
                      "Content-Length: 10", {"X-A": "ok\nX-B: bad"}, {"X-A": "中文"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_custom_headers(value)
        for session_id in ("ses_bad\nX-A: x", "ses_bad\x00", "中" * 2):
            with self.subTest(session_id=session_id), self.assertRaises(ValueError):
                normalize_session_id(session_id)
        self.assertEqual(normalize_session_id("  ses_abc  "), "ses_abc")


class OpenCodeGoHeadersTest(unittest.TestCase):
    def test_preset_and_url_detection(self):
        p = provider_by_id("opencodego")
        self.assertIsNotNone(p)
        self.assertEqual(p["name"], "OpenCode Go")
        self.assertEqual(p["base_url"], "https://opencode.ai/inference/go/openai/v1")
        self.assertTrue(p.get("requires_session"))
        self.assertIn("glm-5.4", p["models"])
        self.assertEqual(infer_provider_id(p["base_url"]), "opencodego")
        self.assertEqual(infer_provider_id(p["base_url"] + "/chat/completions"), "opencodego")
        self.assertTrue(is_opencode_go_base_url(p["base_url"]))
        self.assertFalse(is_opencode_go_base_url("https://api.openai.com/v1"))
        self.assertIn("opencodego", {x["id"] for x in PROVIDER_CHOICES})

    def test_go_client_auto_session_is_stable(self):
        cfg = LLMConfig(base_url="https://opencode.ai/inference/go/openai/v1", api_key="oc_sk_test",
                        model="glm-5.4", use_tools=False)
        client = OpenAICompatibleClient(cfg)
        self.assertRegex(client.session_id, r"^ses_[0-9a-f]{32}$")
        self.assertEqual(cfg.session_id, client.session_id)
        first = client.request_headers()
        second = client.request_headers()
        self.assertEqual(first["x-opencode-session"], client.session_id)
        self.assertEqual(second["x-opencode-session"], client.session_id)
        self.assertEqual(first["Authorization"], "Bearer oc_sk_test")
        self.assertTrue(first["User-Agent"].startswith("BidAgent/"))

        other = OpenAICompatibleClient(LLMConfig(
            base_url="https://opencode.ai/inference/go/openai/v1", api_key="",
            model="glm-5.4", use_tools=False,
        ))
        self.assertNotEqual(other.session_id, client.session_id)

    def test_custom_session_header_takes_precedence(self):
        cfg = LLMConfig(base_url="https://opencode.ai/inference/go/openai/v1", api_key="",
                        model="glm-5.4", session_id="ses_field",
                        custom_headers={"x-opencode-session": "ses_custom"})
        headers = OpenAICompatibleClient(cfg).request_headers()
        self.assertEqual(headers["x-opencode-session"], "ses_custom")
        self.assertTrue(any(k.lower() == "x-opencode-session" for k in headers))


class HeaderTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _HeaderHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _HeaderHandler.records.clear()

    def test_client_sends_custom_headers_and_session(self):
        cfg = LLMConfig(
            base_url=self.base_url, api_key="sk-test", model="glm-5.4", use_tools=False,
            session_id="ses_transport_test",
            custom_headers={"X-Tenant": "alpha", "X-Trace": "bidagent-test"},
        )
        msg = OpenAICompatibleClient(cfg).chat([{"role": "user", "content": "你好"}])
        self.assertEqual(msg.get("content"), "收到。")
        rec = _HeaderHandler.records[-1]
        headers = rec["headers"]
        self.assertEqual(rec["path"], "/v1/chat/completions")
        self.assertEqual(headers.get("x-tenant"), "alpha")
        self.assertEqual(headers.get("x-trace"), "bidagent-test")
        self.assertEqual(headers.get("x-opencode-session"), "ses_transport_test")
        self.assertEqual(headers.get("authorization"), "Bearer sk-test")
        self.assertTrue(headers.get("user-agent", "").startswith("BidAgent/"))

    def test_agent_sends_custom_headers_and_stable_session(self):
        cfg = LLMConfig(
            base_url=self.base_url, api_key="sk-test", model="glm-5.4", use_tools=False,
            session_id="ses_from_config", custom_headers={"X-Config": "yes"},
        )
        agent = BidAgent(
            cfg, ProjectContext(), session_id="ses_agent_chat",
            custom_headers={"X-Agent": "custom"},
        )
        self.assertEqual(agent.session_id, "ses_agent_chat")
        self.assertEqual(agent.chat("第一轮"), "收到。")
        self.assertEqual(agent.chat("第二轮"), "收到。")
        self.assertEqual(len(_HeaderHandler.records), 2)
        for rec in _HeaderHandler.records:
            headers = rec["headers"]
            self.assertEqual(headers.get("x-opencode-session"), "ses_agent_chat")
            self.assertEqual(headers.get("x-config"), "yes")
            self.assertEqual(headers.get("x-agent"), "custom")
            self.assertEqual(headers.get("authorization"), "Bearer sk-test")
            self.assertTrue(headers.get("user-agent", "").startswith("BidAgent/"))


if __name__ == "__main__":
    unittest.main()
