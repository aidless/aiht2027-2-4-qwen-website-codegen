"""2.4 校准 demo：用已知好/坏样例跑判定脚本，算误杀/漏检，冻结判定版本并落盘。

⚠️ 醒目标注：目标大模型（Qwen4-35B-A3B 量级）尚未训练，本仓没有任何
生成成功率数字；成功率不可测，必须等大显存正式训练后在独立需求集上测。
本 demo 只校准「判定脚本本身对已知好/坏样例的分类」，校准通过率不是
模型成功率，小模型冒烟数字禁止外推。

跑法（仓库根目录）：
    python3 scripts/run_demo.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from judge import JUDGE_VERSION, judge_file, load_requirements  # noqa: E402

CAL_DIR = REPO_ROOT / "fixtures" / "calibration"

# 校准映射：样例 -> 期望判定。good 样例同时绑一条独立需求做断言检查，
# bad 样例不绑需求（只查通用检查必红）。
CALIBRATION = [
    ("good/good_landing.html", "pass", "REQ-001"),
    ("good/good_contact.html", "pass", "REQ-002"),
    ("good/good_health_service.py", "pass", "REQ-009"),
    ("bad/bad_syntax.py", "fail", None),
    ("bad/bad_missing_element.html", "fail", "REQ-001"),
    ("bad/bad_missing_import.py", "fail", "REQ-009"),
]


def main() -> int:
    requirements = load_requirements(REPO_ROOT / "data" / "requirements_fixture.jsonl")
    rows = []
    false_kill = 0  # 误杀：好样例被判 fail
    missed = 0  # 漏检：坏样例被判 pass
    for rel, expected, req_id in CALIBRATION:
        req = requirements[req_id] if req_id else None
        result = judge_file(CAL_DIR / rel, req)
        correct = result["verdict"] == expected
        if expected == "pass" and not correct:
            false_kill += 1
        if expected == "fail" and not correct:
            missed += 1
        rows.append(
            {
                "sample": rel,
                "expected": expected,
                "requirement_id": req_id,
                "verdict": result["verdict"],
                "correct": correct,
                "checks_passed": result["checks_passed"],
                "checks_total": result["checks_total"],
                "failed_checks": [c["name"] for c in result["checks"] if not c["ok"]],
                "detail_checks": result["checks"],
            }
        )

    n_total = len(rows)
    n_correct = sum(1 for r in rows if r["correct"])
    payload = {
        "topic": "2.4 Qwen 网站代码生成：判定脚本校准（最小原型）",
        "disclaimer": (
            "⚠️ 目标大模型未训练，生成成功率不可测，须等大显存正式训练；"
            "本结果仅为判定脚本对已知好/坏样例的校准分类，不是模型成功率。"
        ),
        "judge_version": JUDGE_VERSION,
        "judge_version_status": "本轮校准后冻结的判定版本；改判定口径必须升版本号并重跑校准",
        "requirements_set": {
            "count": len(requirements),
            "ids": sorted(requirements),
            "by_complexity": {
                lvl: sum(1 for r in requirements.values() if r["complexity"] == lvl)
                for lvl in ("easy", "medium", "hard")
            },
            "overlap_declaration": (
                "独立需求集，与任何训练数据零重叠（手写冻结编号）；仓内无训练数据，"
                "校准样例与需求文本零重叠由测试断言把守。"
            ),
        },
        "calibration": {
            "rows": rows,
            "accuracy": n_correct / n_total if n_total else 0.0,
            "false_kill_count": false_kill,
            "missed_count": missed,
            "total": n_total,
        },
    }
    out_path = REPO_ROOT / "results" / "demo.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {out_path} (judge_version={JUDGE_VERSION})")
    for r in rows:
        mark = "OK " if r["correct"] else "BAD"
        print(f"  [{mark}] {r['sample']:<38} expected={r['expected']:<4} got={r['verdict']:<4} "
              f"({r['checks_passed']}/{r['checks_total']}) failed={r['failed_checks']}")
    print(f"  accuracy={payload['calibration']['accuracy']:.3f} "
          f"false_kill={false_kill} missed={missed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
