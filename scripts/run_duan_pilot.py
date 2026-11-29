"""Self-contained Duan Dynasty end-to-end pilot test harness (sandboxed, zero repo pollution)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simple_graph.graph_store import WorldGraph  # noqa: E402

CLI_SCRIPT = REPO_ROOT / "scripts" / "sg.py"
LEAK_PASSAGE = (
    "寒风掠过黑铁打造的天启钟楼，青铜铃舌在雾气里发出沉重而规律的震响。"
    "巡夜士卒握紧长戟沿着石砖坡道缓缓前行，火把把甲片映出一片冷峻的赤铜微光。"
)


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI_SCRIPT), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _write_markdown_draft(
    target_path: Path, frontmatter: dict[str, Any], body: str
) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fm = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False)
    target_path.write_text(f"---\n{fm}---\n\n{body}\n", encoding="utf-8")
    return target_path


def _create_synthetic_external_corpus(ext_dir: Path) -> None:
    """Create 100% synthetic Duan-style test fixtures (zero copyrighted text)."""
    ext_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "era": "端朝",
        "era_id": "duan",
        "works": [
            {
                "work_id": "duan_haishang_muyunji",
                "title": "合成测试·牧云记样本",
                "author": "synthetic_pilot",
                "era_phase": "端末",
                "expected_filename": "haishang_muyunji.txt",
            },
            {
                "work_id": "duan_tianguang_yunying",
                "title": "合成测试·天光样本",
                "author": "synthetic_pilot",
                "era_phase": "端中后期",
                "expected_filename": "tianguang_yunying.txt",
            },
            {
                "work_id": "duan_luoluo_daduan",
                "title": "合成测试·端朝制度样本",
                "author": "synthetic_pilot",
                "era_phase": "端朝全期制度设定",
                "expected_filename": "luoluo_daduan.txt",
            },
        ],
    }
    (ext_dir / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    (ext_dir / "haishang_muyunji.txt").write_text(
        "\n".join(
            [
                "第一章 合成测试风雪夜",
                f"天启城外围风雪交加，穆如铁骑护送车队穿过长街。{LEAK_PASSAGE}",
                "牧云笙站在高阁之上望向北陆瀚州八部方向。",
                "周铁衣说道：今夜天启城东门防务加倍，不可疏忽。",
                "周铁衣冷哼：若瀚州八部异动，穆如铁骑必先驰援。",
                "周铁衣问道：秘术师那边的星象仪校对完了吗？",
                "周铁衣叹道：端朝末年的暗流比风雪更寒。",
            ]
        ),
        encoding="utf-8",
    )

    (ext_dir / "tianguang_yunying.txt").write_text(
        "\n".join(
            [
                "第一章 合成测试天罗暗线",
                "牧云天翊与天罗使者在天启城暗巷交锋，牧云皇族与穆如铁骑的格局正被试探。",
                "牧云青岚提灯穿过长廊，避开了牧云子弟常去的玉阶。",
                "牧云青岚驻足观星，推演着五公九侯近年来的暗中动向。",
                "牧云青岚翻开旧卷，怀疑天罗正潜入中州官署。",
                "牧云青岚望向城楼，心中早已决意彻查到底。",
            ]
        ),
        encoding="utf-8",
    )

    (ext_dir / "luoluo_daduan.txt").write_text(
        "\n".join(
            [
                "第一章 合成测试端朝典制",
                "端朝开国封五公九侯，牧云皇族居中州天启城理政，穆如世家统兵威慑北陆瀚州八部。",
                "宛州与越州设有重要漕运驿站，维系东陆政令畅通。",
            ]
        ),
        encoding="utf-8",
    )


def _run_check_json(
    repo_root: Path,
    draft_path: Path,
    fingerprints_path: Path,
    strict: bool = False,
) -> tuple[int, dict[str, Any]]:
    args = [
        "check",
        str(draft_path),
        "--repo-root",
        str(repo_root),
        "--fingerprints",
        str(fingerprints_path),
        "--json",
    ]
    if strict:
        args.append("--strict")
    res = _run_cli(repo_root, *args)
    return res.returncode, json.loads(res.stdout)


def run_pilot() -> int:
    """Run Phases A, B, and C inside an isolated temporary sandbox."""
    _configure_utf8_stdio()

    with tempfile.TemporaryDirectory() as tmpdir:
        sandbox = Path(tmpdir)
        sb_repo = sandbox / "repo"
        sb_ext = sandbox / "local_corpus" / "duan"

        if (REPO_ROOT / "graph" / "baseline" / "jiuzhou_core").exists():
            shutil.copytree(
                REPO_ROOT / "graph" / "baseline" / "jiuzhou_core",
                sb_repo / "graph" / "baseline" / "jiuzhou_core",
            )
        shutil.copytree(REPO_ROOT / "graph" / "baseline" / "duan", sb_repo / "graph" / "baseline" / "duan")
        existing_real_idx = sb_repo / "graph" / "baseline" / "duan" / "extracted_index.json"
        if existing_real_idx.exists():
            existing_real_idx.unlink()
        shutil.copytree(REPO_ROOT / "corpus" / "duan", sb_repo / "corpus" / "duan")
        _create_synthetic_external_corpus(sb_ext)

        # ------------------------------------------------------------------
        # Phase A: External Local Ingestion (ingest-external)
        # ------------------------------------------------------------------
        out_index = sb_repo / "graph" / "baseline" / "duan" / "extracted_index.json"
        out_fps = sb_ext / "external_fingerprints.json"
        ingest_res = _run_cli(
            sb_repo,
            "ingest-external",
            "--input",
            str(sb_ext),
            "--out-index",
            str(out_index),
            "--out-fingerprints",
            str(out_fps),
            "--repo-root",
            str(sb_repo),
        )
        assert ingest_res.returncode == 0, f"ingest-external failed: {ingest_res.stderr}"
        ingest_summary = json.loads(ingest_res.stdout)

        index_raw = out_index.read_text(encoding="utf-8")
        assert "青铜铃舌" not in index_raw, "Copyright leak: prose found in extracted_index.json"
        assert "石砖坡道" not in index_raw, "Copyright leak: prose found in extracted_index.json"

        index_payload = json.loads(index_raw)
        all_candidates = {
            c["name"]: c["count"]
            for work in index_payload["works"]
            for c in work.get("candidate_entities", [])
        }
        all_cooccurs = sum(len(w.get("cooccurrences", [])) for w in index_payload["works"])
        assert "牧云青岚" in all_candidates, f"Missing clan candidate 牧云青岚: {all_candidates}"
        assert "周铁衣" in all_candidates, f"Missing dialogue candidate 周铁衣: {all_candidates}"
        for bad_cand in ("牧云皇族", "穆如铁骑", "牧云子弟"):
            assert bad_cand not in all_candidates, f"False positive candidate {bad_cand}: {all_candidates}"
        assert all_cooccurs > 0, "Expected non-zero cooccurrences in extracted_index.json"

        fps_payload = json.loads(out_fps.read_text(encoding="utf-8"))
        assert len(fps_payload.get("all_hashes", [])) > 0, "Expected non-empty shingle hashes"

        # ------------------------------------------------------------------
        # Phase B: Unified Graph Compilation (build-graph + inspect)
        # ------------------------------------------------------------------
        _write_markdown_draft(
            sb_repo / "corpus" / "duan" / "stories" / "002_early_watchtower.md",
            {
                "work_id": "jp_duan_002_watchtower",
                "title": "北望烽火台",
                "author": "pilot_seed",
                "era": "端朝",
                "era_phase": "端初",
                "year_hint": "端历一八年",
                "characters": ["顾寒山"],
                "locations": ["天启城"],
                "license": "CC-BY-NC-SA-4.0",
                "ai_disclosure": "human-edited-ai",
            },
            "端历十八年秋，天启城北望台守将顾寒山在夜袭中力战殉国，终年三十六岁。",
        )

        build_res = _run_cli(sb_repo, "build-graph", "--repo-root", str(sb_repo))
        assert build_res.returncode == 0, f"build-graph failed: {build_res.stderr}"
        compiled_path = sb_repo / "graph" / "compiled" / "world_graph.json"
        compiled_graph = WorldGraph.load_json(compiled_path)
        compiled_graph.assert_copyright_safe()
        stats = compiled_graph.stats()

        assert stats["edges_by_relation"].get("EXTERNAL_COOCCURS", 0) > 0
        assert stats["edges_by_relation"].get("EXTERNAL_CANDIDATE", 0) > 0
        assert stats["edges_by_relation"].get("ASSERTS_STATE", 0) > 0

        inspect_res = _run_cli(
            sb_repo, "inspect", "--entity", "牧云青岚", "--repo-root", str(sb_repo)
        )
        assert inspect_res.returncode == 0, f"inspect 牧云青岚 failed: {inspect_res.stderr}"
        assert json.loads(inspect_res.stdout)["found"] is True

        # ------------------------------------------------------------------
        # Phase C: 10-Case Automated Gate Scorecard
        # ------------------------------------------------------------------
        drafts_dir = sandbox / "drafts"

        def mk_draft(name: str, phase: str, body: str, **extra: Any) -> Path:
            fm = {
                "work_id": f"pilot_{name}",
                "title": f"测试_{name}",
                "author": "pilot_tester",
                "era": "端朝",
                "era_phase": phase,
                "year_hint": "端历一五〇年",
                "characters": extra.get("characters", ["林疏影"]),
                "locations": extra.get("locations", ["天启城"]),
                "license": "CC-BY-NC-SA-4.0",
                "ai_disclosure": "human-authored",
            }
            return _write_markdown_draft(drafts_dir / f"{name}.md", fm, body)

        sample_story = mk_draft(
            "pilot_sample",
            "端中",
            "端历一百四十二年秋，天启城墟城坊市晨雾微散，原创画师顾知微在旧铺门前整理朱砂与松烟墨，街口巡夜铁骑换防而过，秩序井然。",
            characters=["顾知微"],
            locations=["天启城"],
        )

        d_clean = mk_draft(
            "community_continuation",
            "端中",
            "端历一百五十年春，天启城河络工坊的学徒林疏影正在调试新一代水压铜表。",
        )
        d_memorial = mk_draft(
            "memorial_reference",
            "端中",
            "端历一百五十年秋，林疏影登临北望台旧址，在先人顾寒山的墓前敬上一盏清茶。",
        )
        d_forbid = mk_draft(
            "reserved_forbid_use",
            "端末",
            "长夜将明，牧云笙提笔立于皇城高台之上。",
        )
        d_cand = mk_draft(
            "external_candidate",
            "端中",
            "端历一百五十年夏，林疏影在坊市茶楼偶遇一名自称牧云青岚的旅人。",
        )
        d_ancestor = mk_draft(
            "ancestor_resurrection",
            "端中",
            "端历一百五十年冬，牧云雄疆亲自拔剑下令三军在天启城外列阵。",
        )
        d_anach = mk_draft(
            "timeline_anachronism",
            "端中",
            "端历一百五十年，坊间说书人竟在街口谈起后世才会发生的西端与邺王之乱。",
        )
        d_rule = mk_draft(
            "world_rule_conflict",
            "端中",
            "野史妄言牧云与穆如从未结盟，所谓雪炽原盟约不过是以讹传讹。",
        )
        d_death_lock = mk_draft(
            "community_death_lock",
            "端中",
            "端历一百五十年春，顾寒山推门走进天启城茶肆，点了一壶碧螺春。",
        )
        d_leak = mk_draft(
            "copyright_fingerprint_leak",
            "端中",
            f"端历一百五十年夜，天启城街巷安静如水。{LEAK_PASSAGE}",
        )

        scorecard: list[dict[str, Any]] = []

        def record_case(
            case_id: str,
            path: Path,
            expect_passed: bool,
            expected_code: str | None,
            strict: bool = False,
            require_warning: bool = False,
        ) -> None:
            rc, rep = _run_check_json(sb_repo, path, out_fps, strict=strict)
            codes = sorted({i["code"] for i in rep["issues"]})
            ok = (
                (rep["passed"] is expect_passed)
                and (rc == (0 if expect_passed else 1))
                and (expected_code is None or expected_code in codes)
                and (not require_warning or rep["warnings_count"] >= 1)
            )
            scorecard.append(
                {
                    "case_id": case_id,
                    "strict": strict,
                    "passed": rep["passed"],
                    "errors": rep["errors_count"],
                    "warnings": rep["warnings_count"],
                    "codes": codes,
                    "ok": ok,
                }
            )

        record_case("1_pilot_sample_pass", sample_story, True, None)
        record_case("2_community_continuation_pass", d_clean, True, None)
        record_case("3_memorial_reference_pass", d_memorial, True, None)
        record_case("4_reserved_forbid_use_fail", d_forbid, False, "RESERVED_ENTITY_USE")
        record_case(
            "5a_external_candidate_warn",
            d_cand,
            True,
            "EXTERNAL_CANDIDATE_COLLISION",
            strict=False,
            require_warning=True,
        )
        record_case(
            "5b_external_candidate_strict_fail",
            d_cand,
            False,
            "EXTERNAL_CANDIDATE_COLLISION",
            strict=True,
        )
        record_case(
            "6a_ancestor_resurrection_warn",
            d_ancestor,
            True,
            "RESERVED_ENTITY_USE",
            strict=False,
            require_warning=True,
        )
        record_case(
            "6b_ancestor_resurrection_strict_fail",
            d_ancestor,
            False,
            "RESERVED_ENTITY_USE",
            strict=True,
        )
        record_case("7_timeline_anachronism_fail", d_anach, False, "TIMELINE_ANACHRONISM")
        record_case("8_world_rule_conflict_fail", d_rule, False, "WORLD_STATE_CONFLICT")
        record_case("9_community_death_lock_fail", d_death_lock, False, "WORLD_STATE_CONFLICT")
        record_case("10_copyright_fingerprint_leak_fail", d_leak, False, "COPYRIGHT_EXCERPT_LEAK")

        passed_cases = sum(1 for row in scorecard if row["ok"])
        total_cases = len(scorecard)

        print("# 端朝 (Duan Dynasty) simple-graph 试水沙盒全链路验证报告\n")
        print(f"- **Phase A (`ingest-external`)**: 处理外部文件 `{ingest_summary['files_processed']}` 份，"
              f"切分 `{ingest_summary['total_chunks']}` chunks，生成不可逆指纹 `{ingest_summary['total_fingerprints']}` 条；"
              f"抽取候选专名 `{sorted(all_candidates.items())}`；共现边 `{all_cooccurs}` 条；零原文泄露验证通过。")
        print(f"- **Phase B (`build-graph` + `inspect`)**: 编译节点 `{stats['total_nodes']}` 个、"
              f"边 `{stats['total_edges']}` 条（含 `EXTERNAL_COOCCURS`: {stats['edges_by_relation'].get('EXTERNAL_COOCCURS', 0)}, "
              f"`EXTERNAL_CANDIDATE`: {stats['edges_by_relation'].get('EXTERNAL_CANDIDATE', 0)}, "
              f"`ASSERTS_STATE`: {stats['edges_by_relation'].get('ASSERTS_STATE', 0)}）。\n")
        print("## Phase C: 10 场景门禁计分板\n")
        print("| 用例 | 模式 | 结果 | Errors | Warnings | 触发规则 | 符合预期 |")
        print("| :--- | :--- | :--- | ---: | ---: | :--- | :---: |")
        for row in scorecard:
            mode_label = "strict" if row["strict"] else "default"
            res_label = "PASS" if row["passed"] else "FAIL"
            codes_str = ", ".join(row["codes"]) if row["codes"] else "-"
            ok_str = "OK" if row["ok"] else "MISMATCH"
            print(
                f"| `{row['case_id']}` | {mode_label} | {res_label} | "
                f"{row['errors']} | {row['warnings']} | {codes_str} | {ok_str} |"
            )

        print(f"\n总计：{passed_cases}/{total_cases} 项检查结果符合预期（含警告与严格模式双路径）。")
        return 0 if passed_cases == total_cases else 1


if __name__ == "__main__":
    raise SystemExit(run_pilot())
