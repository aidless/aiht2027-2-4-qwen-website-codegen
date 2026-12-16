"""判定脚本校准与需求集测试（全部静态、确定性）。

跑法（仓库根目录）：python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from judge import JUDGE_VERSION, judge_file, load_requirements  # noqa: E402

CAL = REPO_ROOT / "fixtures" / "calibration"
REQUIREMENTS = load_requirements(REPO_ROOT / "data" / "requirements_fixture.jsonl")


class TestCalibrationSamples(unittest.TestCase):
    def test_good_samples_pass(self) -> None:
        cases = [
            ("good/good_landing.html", "REQ-001"),
            ("good/good_contact.html", "REQ-002"),
            ("good/good_health_service.py", "REQ-009"),
        ]
        for rel, req_id in cases:
            with self.subTest(sample=rel):
                result = judge_file(CAL / rel, REQUIREMENTS[req_id])
                self.assertEqual(result["verdict"], "pass", result["checks"])
                self.assertEqual(result["judge_version"], JUDGE_VERSION)

    def test_bad_syntax_detected(self) -> None:
        result = judge_file(CAL / "bad" / "bad_syntax.py")
        self.assertEqual(result["verdict"], "fail")
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        self.assertIn("python_parse", failed)

    def test_bad_missing_element_and_unclosed_detected(self) -> None:
        result = judge_file(CAL / "bad" / "bad_missing_element.html", REQUIREMENTS["REQ-001"])
        self.assertEqual(result["verdict"], "fail")
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        self.assertIn("tag_closure", failed)
        self.assertTrue(any(n.startswith("assertion") for n in failed))

    def test_bad_missing_import_detected(self) -> None:
        result = judge_file(CAL / "bad" / "bad_missing_import.py", REQUIREMENTS["REQ-009"])
        self.assertEqual(result["verdict"], "fail")
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        self.assertIn("imports_resolvable", failed)

    def test_missing_local_ref_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "page.html"
            page.write_text(
                "<html><head><title>t</title>"
                '<script src="missing.js"></script></head>'
                "<body><p>hi</p></body></html>",
                encoding="utf-8",
            )
            result = judge_file(page)
        self.assertEqual(result["verdict"], "fail")
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        self.assertIn("local_refs_exist", failed)

    def test_judge_deterministic(self) -> None:
        a = judge_file(CAL / "good" / "good_landing.html", REQUIREMENTS["REQ-001"])
        b = judge_file(CAL / "good" / "good_landing.html", REQUIREMENTS["REQ-001"])
        self.assertEqual(a, b)


class TestRequirementsFixture(unittest.TestCase):
    def test_count_and_frozen_ids(self) -> None:
        self.assertEqual(len(REQUIREMENTS), 12)
        self.assertEqual(sorted(REQUIREMENTS), [f"REQ-{i:03d}" for i in range(1, 13)])

    def test_schema_and_complexity_layers(self) -> None:
        levels = set()
        for req in REQUIREMENTS.values():
            self.assertIn(req["complexity"], ("easy", "medium", "hard"))
            self.assertIn(req["artifact_type"], ("html", "python_service"))
            self.assertTrue(req["assertions"], req["id"])
            levels.add(req["complexity"])
        self.assertEqual(levels, {"easy", "medium", "hard"})

    def test_no_overlap_with_calibration_samples(self) -> None:
        """需求文本不得出现在校准样例中（独立需求集 vs 样例零重叠的仓内代理断言）。"""
        sample_texts = {
            p: p.read_text(encoding="utf-8")
            for p in sorted(CAL.rglob("*"))
            if p.is_file()
        }
        req_texts = {r["id"]: r["description"] for r in REQUIREMENTS.values()}
        self.assertEqual(len(set(req_texts.values())), len(req_texts))  # 需求互不重复
        for req_id, desc in req_texts.items():
            for path, text in sample_texts.items():
                self.assertNotIn(desc, text, f"{req_id} 文本出现在样例 {path}")
        # 样例文件名不得借用需求编号（编号空间不混用）
        for path in sample_texts:
            self.assertNotIn("REQ-", path.name)


if __name__ == "__main__":
    unittest.main()
