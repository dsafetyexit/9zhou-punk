"""Prove direct + indirect canon retcon blocking using ONLY compiled world_graph.json (zero raw text)."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simple_graph.checker import check_draft  # noqa: E402
from simple_graph.graph_store import WorldGraph  # noqa: E402


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def _write_draft(
    directory: Path,
    filename: str,
    era_phase: str,
    body: str,
) -> Path:
    fm = {
        "work_id": f"zero_raw_{filename[:-3]}",
        "title": f"零原文门禁测试_{filename[:-3]}",
        "author": "zero_raw_verifier",
        "era": "端朝",
        "era_phase": era_phase,
        "year_hint": "端历一五〇年",
        "characters": ["顾知微"],
        "locations": ["天启城"],
        "license": "CC-BY-NC-SA-4.0",
        "ai_disclosure": "human-authored",
    }
    path = directory / filename
    fm_yaml = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False)
    path.write_text(f"---\n{fm_yaml}---\n\n{body}\n", encoding="utf-8")
    return path


def verify_zero_rawtext_gate() -> int:
    _configure_utf8_stdio()
    compiled_src = REPO_ROOT / "graph" / "compiled" / "world_graph.json"
    if not compiled_src.exists():
        raise FileNotFoundError(
            f"Compiled graph not found at {compiled_src}; run scripts/sg.py build-graph first."
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        iso_dir = Path(tmpdir)
        iso_graph_path = iso_dir / "world_graph.json"
        shutil.copy2(compiled_src, iso_graph_path)

        # Notice: NO local_corpus, NO external_fingerprints.json, NO raw YAML/text files exist in iso_dir!
        graph = WorldGraph.load_json(iso_graph_path)
        graph.assert_copyright_safe()
        stats = graph.stats()

        drafts_dir = iso_dir / "drafts"
        drafts_dir.mkdir()
        sample_copy = _write_draft(
            drafts_dir,
            "case8_clean_original.md",
            "端中",
            "端历一百四十二年秋，天启城墟城坊市晨雾未散，原创画师顾知微在旧铺门前整理朱砂与松烟墨，街口巡夜铁骑换防而过，秩序井然。",
        )

        cases: list[tuple[str, Path, bool, str | None]] = [
            (
                "1_direct_fanfic_muyun_sheng",
                _write_draft(
                    drafts_dir,
                    "case1.md",
                    "端末",
                    "深夜雪落皇城，牧云笙独自拎着铜灯走出宫门。",
                ),
                False,
                "RESERVED_ENTITY_USE",
            ),
            (
                "2_direct_fanfic_muru_hanjiang",
                _write_draft(
                    drafts_dir,
                    "case2.md",
                    "端末",
                    "寒夜长街，穆如寒江挥刀挡在石桥中央。",
                ),
                False,
                "RESERVED_ENTITY_USE",
            ),
            (
                "3_indirect_retcon_muyun_sheng",
                _write_draft(
                    drafts_dir,
                    "case3.md",
                    "东西端分裂期",
                    "史载端隐帝牧云笙一生稳坐皇位从未弃位，且本是纯血人族非魅族银容所生。",
                ),
                False,
                "INDIRECT_CANON_RETCON",
            ),
            (
                "4_indirect_retcon_muru_hanjiang",
                _write_draft(
                    drafts_dir,
                    "case4.md",
                    "东西端分裂期",
                    "旧史记载穆如寒江从未立西端，终生归顺东端。",
                ),
                False,
                "INDIRECT_CANON_RETCON",
            ),
            (
                "5_indirect_retcon_muyun_xiongjiang",
                _write_draft(
                    drafts_dir,
                    "case5.md",
                    "端中",
                    "史载端太祖牧云雄疆从未称帝，未曾定都天启。",
                ),
                False,
                "INDIRECT_CANON_RETCON",
            ),
            (
                "6_indirect_retcon_muyun_shu_and_muru",
                _write_draft(
                    drafts_dir,
                    "case6.md",
                    "东西端分裂期",
                    "史书称花萼楼逆案中端文帝牧云舒幸免于难，且穆如世家从未被流放殇州。",
                ),
                False,
                "INDIRECT_CANON_RETCON",
            ),
            (
                "7_faithful_historical_mention",
                _write_draft(
                    drafts_dir,
                    "case7.md",
                    "端中",
                    "史载端太祖牧云雄疆定都天启，确立牧云治国、穆如掌兵之制。",
                ),
                True,
                None,
            ),
            (
                "8_clean_original_story",
                sample_copy,
                True,
                None,
            ),
            (
                "9_direct_fanfic_muyun_jinliang",
                _write_draft(
                    drafts_dir,
                    "case9.md",
                    "端中后期",
                    "午夜皇城宫灯摇曳，牧云锦亮在殿前阶下低声禀报军情。",
                ),
                False,
                "RESERVED_ENTITY_USE",
            ),
            (
                "10_direct_fanfic_variant_yanshuang",
                _write_draft(
                    drafts_dir,
                    "case10.md",
                    "端末",
                    "雪原铁骑踏碎霜雪，牧云颜霜勒马立于军阵之前。",
                ),
                False,
                "RESERVED_ENTITY_USE",
            ),
            (
                "11_indirect_retcon_muyun_ping",
                _write_draft(
                    drafts_dir,
                    "case11.md",
                    "端中",
                    "史载端太祖长子牧云平战后幸免于难并继位称帝。",
                ),
                False,
                "INDIRECT_CANON_RETCON",
            ),
            (
                "12_direct_fanfic_jin_zhuhai",
                _write_draft(
                    drafts_dir,
                    "case12.md",
                    "端末",
                    "秋风吹过瀚州绿洲，金珠海独自牵马走出营帐。",
                ),
                False,
                "RESERVED_ENTITY_USE",
            ),
        ]

        results: list[dict[str, Any]] = []
        for case_id, draft_path, expect_passed, expect_code in cases:
            # fingerprints_path=None proves ZERO dependence on external_fingerprints or raw texts
            report = check_draft(draft_path, graph, fingerprints_path=None, strict=False)
            codes = sorted({i.code for i in report.issues})
            ok = (report.passed is expect_passed) and (
                expect_code is None or expect_code in codes
            )
            results.append(
                {
                    "case_id": case_id,
                    "passed": report.passed,
                    "errors": report.errors_count,
                    "warnings": report.warnings_count,
                    "codes": codes,
                    "ok": ok,
                }
            )

        matched = sum(1 for r in results if r["ok"])
        print("# 零原文原子化图谱防改写验证报告 (Zero-Raw-Text Gate Proof)\n")
        print(
            f"- 隔离沙盒内仅加载单文件 `world_graph.json`（无 `local_corpus/`、无 `external_fingerprints.json`、无原文）。\n"
            f"- 图谱包含节点 `{stats['total_nodes']}` 个、边 `{stats['total_edges']}` 条、"
            f"`atomic_fact` 原子事实 `{stats.get('atomic_fact_count', 0)}` 条。\n"
        )
        print("| 场景 | 期望 | 实际 | Errors | Warnings | 触发规则 | 状态 |")
        print("| :--- | :--- | :--- | ---: | ---: | :--- | :---: |")
        for r, (_, _, exp_p, _) in zip(results, cases):
            exp_lbl = "PASS" if exp_p else "FAIL"
            act_lbl = "PASS" if r["passed"] else "FAIL"
            codes_str = ", ".join(r["codes"]) if r["codes"] else "-"
            status_lbl = "OK" if r["ok"] else "MISMATCH"
            print(
                f"| `{r['case_id']}` | {exp_lbl} | {act_lbl} | "
                f"{r['errors']} | {r['warnings']} | {codes_str} | {status_lbl} |"
            )

        print(f"\n验证结论：{matched}/{len(results)} 场景符合预期。")
        return 0 if matched == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(verify_zero_rawtext_gate())
