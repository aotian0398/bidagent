# -*- coding: utf-8 -*-
import unittest

from bidagent.model_presets import (
    PROVIDER_CHOICES,
    infer_provider_id,
    provider_image_models,
    provider_key_url,
    provider_models,
)


class ModelPresetTest(unittest.TestCase):
    def test_popular_providers_present(self):
        ids = {p["id"] for p in PROVIDER_CHOICES}
        for pid in ("deepseek", "kimi", "glm", "qwen", "openai", "gemini", "openrouter", "groq",
                    "ollama", "opencodego", "custom"):
            self.assertIn(pid, ids)
        self.assertIn("deepseek-flash", provider_models("deepseek"))
        self.assertIn("kimi-k3.1-pro", provider_models("kimi"))
        self.assertIn("glm-5.4", provider_models("glm"))
        self.assertIn("qwen4-max", provider_models("qwen"))
        self.assertIn("glm-5.4", provider_models("opencodego"))
        self.assertIn("deepseek-v4.1-flash", provider_models("opencodego"))
        self.assertTrue(provider_key_url("opencodego").startswith("https://opencode.ai/"))
        self.assertTrue(provider_key_url("deepseek").startswith("https://"))
        self.assertIn("glm-image", provider_image_models("glm"))

    def test_infer_provider_from_base_url(self):
        self.assertEqual(infer_provider_id("https://api.deepseek.com"), "deepseek")
        self.assertEqual(infer_provider_id("https://api.deepseek.com/v1"), "deepseek")
        self.assertEqual(infer_provider_id("https://api.moonshot.cn/v1"), "kimi")
        self.assertEqual(infer_provider_id("https://open.bigmodel.cn/api/paas/v4"), "glm")
        self.assertEqual(infer_provider_id("https://dashscope.aliyuncs.com/compatible-mode/v1"), "qwen")
        self.assertEqual(infer_provider_id("https://opencode.ai/inference/go/openai/v1"), "opencodego")
        self.assertEqual(infer_provider_id("https://opencode.ai/inference/go/openai/v1/chat/completions"), "opencodego")
        self.assertEqual(infer_provider_id("https://example.com/v1"), "custom")


if __name__ == "__main__":
    unittest.main()
