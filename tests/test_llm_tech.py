# -*- coding: utf-8 -*-
import json
import os
import re
import unittest
from pathlib import Path

from bidagent.llm_tech import LLMTechGenerator

ROOT = Path(__file__).resolve().parents[1]
DEMO = None
for p in sorted((ROOT / "out").glob("*/requirements.json")):
    DEMO = p.parent
    break
if DEMO is None:
    DEMO = ROOT / "out" / "sample-package"


class FakeClient:
    def __init__(self):
        self.calls = 0
        self.last_user = ""

    def chat(self, messages, **_kwargs):
        self.calls += 1
        user = messages[-1]["content"]
        self.last_user = user
        if "2.3" in user and '"responses"' not in user:
            data = {
                "2.3": ["我方理解本项目范围与工作内容。[技术规范书1.1]"],
                "2.4": ["我方按启动、实施、收尾三阶段组织。[技术规范书4.4]"],
                "2.5": ["我方按质量要求开展复核。[技术规范书3.3]"],
                "2.6": ["我方承诺按规范书要求提交成果。[技术规范书3.1]"],
            }
            return {"content": json.dumps(data, ensure_ascii=False)}
        if '"item"' in user:
            items = re.findall(r'"item"\s*:\s*"([^"]+)"', user)
            data = {"responses": [{"item": x, "response": "我方按评分点要求组织实施。[技术规范书2.1]",
                                    "citations": ["2.1"]} for x in items]}
            return {"content": json.dumps(data, ensure_ascii=False)}
        nums = re.findall(r'"number"\s*:\s*"(\d+(?:\.\d+)*)"', user)
        data = {"responses": [{"number": x, "title": "章节", "requirement": "规范要求摘要。",
                                "response": "我方按规范书要求组织实施。[技术规范书%s]" % x,
                                "citations": [x]} for x in nums]}
        return {"content": json.dumps(data, ensure_ascii=False)}


class LLMTechTest(unittest.TestCase):
    @unittest.skipUnless((DEMO / "requirements.json").exists() and (ROOT / "assets" / "assets.db").exists(),
                         "缺样例 requirements/assets")
    def test_generate_responses(self):
        req = json.loads((DEMO / "requirements.json").read_text(encoding="utf-8"))
        self.assertTrue(req.get("technical_spec"))
        fake = FakeClient()
        gen = LLMTechGenerator(fake, req, str(ROOT / "assets" / "assets.db"))
        res = gen.run()
        self.assertGreaterEqual(fake.calls, 3)
        for k in ("2.3", "2.4", "2.5", "2.6"):
            self.assertTrue(res["narrative"].get(k))
        self.assertTrue(res["clause_responses"])
        self.assertTrue(res["scoring_responses"])
        self.assertEqual(res["validation"]["clause"]["missing_sections"], [])
        self.assertEqual(res["validation"]["clause"]["invalid_citations"], [])

    @unittest.skipUnless((DEMO / "requirements.json").exists() and (ROOT / "assets" / "assets.db").exists(),
                         "缺样例 requirements/assets")
    def test_style_profile_in_prompt(self):
        req = json.loads((DEMO / "requirements.json").read_text(encoding="utf-8"))
        fake = FakeClient()
        style = {"tone": "正式稳健", "style_rules": ["先总述后展开"]}
        gen = LLMTechGenerator(fake, req, str(ROOT / "assets" / "assets.db"), style_profile=style)
        gen.generate_narrative()
        self.assertIn("历史技术标书风格档案", fake.last_user)
        self.assertIn("正式稳健", fake.last_user)


if __name__ == "__main__":
    unittest.main()
