# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bidagent import appconfig  # noqa: E402

TMP_ROOT = ROOT / ".test-tmp"
TMP_ROOT.mkdir(exist_ok=True)


class ConfigTest(unittest.TestCase):
    def test_llm_key_roundtrip_and_not_plain(self):
        old = os.environ.get("BID_AGENT_HOME")
        with tempfile.TemporaryDirectory(dir=str(TMP_ROOT)) as td:
            os.environ["BID_AGENT_HOME"] = td
            try:
                appconfig.save_llm_config({
                    "base_url": "http://127.0.0.1:8000/v1", "api_key": "sk-secret-123",
                    "model": "mock", "image_model": "mock-image",
                    "temperature": 0.1, "max_tokens": 128, "use_tools": True,
                    "session_id": "ses_roundtrip", "custom_headers": {"X-Tenant": "alpha"},
                })
                raw = appconfig.llm_config_path().read_text(encoding="utf-8")
                self.assertNotIn("sk-secret-123", raw)
                cfg = appconfig.load_llm_config()
                self.assertEqual(cfg["api_key"], "sk-secret-123")
                self.assertEqual(cfg["model"], "mock")
                self.assertEqual(cfg["image_model"], "mock-image")
                self.assertEqual(cfg["base_url"], "http://127.0.0.1:8000/v1")
                self.assertEqual(cfg["provider"], "custom")
                self.assertEqual(cfg["session_id"], "ses_roundtrip")
                self.assertEqual(cfg["custom_headers"], {"X-Tenant": "alpha"})
                raw_json = json.loads(raw)
                self.assertEqual(raw_json["custom_headers"], {"X-Tenant": "alpha"})
            finally:
                if old is None:
                    os.environ.pop("BID_AGENT_HOME", None)
                else:
                    os.environ["BID_AGENT_HOME"] = old

    def test_legacy_config_infers_provider(self):
        old = os.environ.get("BID_AGENT_HOME")
        with tempfile.TemporaryDirectory(dir=str(TMP_ROOT)) as td:
            os.environ["BID_AGENT_HOME"] = td
            try:
                appconfig.llm_config_path().write_text(json.dumps({
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-flash",
                    "api_key": "",
                }), encoding="utf-8")
                cfg = appconfig.load_llm_config()
                self.assertEqual(cfg["provider"], "deepseek")
                self.assertEqual(cfg["model"], "deepseek-flash")
            finally:
                if old is None:
                    os.environ.pop("BID_AGENT_HOME", None)
                else:
                    os.environ["BID_AGENT_HOME"] = old

    def test_project_roundtrip(self):
        old = os.environ.get("BID_AGENT_HOME")
        with tempfile.TemporaryDirectory(dir=str(TMP_ROOT)) as td:
            os.environ["BID_AGENT_HOME"] = td
            try:
                appconfig.save_project_config({"procurement": "a.docx", "package": "X/1", "asset_db": "a.db"})
                cfg = appconfig.load_project_config()
                self.assertEqual(cfg["procurement"], "a.docx")
                self.assertEqual(cfg["package"], "X/1")
                self.assertEqual(cfg["asset_excel"], "")
                self.assertEqual(cfg["tech_spec"], "")
            finally:
                if old is None:
                    os.environ.pop("BID_AGENT_HOME", None)
                else:
                    os.environ["BID_AGENT_HOME"] = old


if __name__ == "__main__":
    unittest.main()
