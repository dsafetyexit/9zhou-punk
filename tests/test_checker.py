"""Unit tests for the 6-gate conflict & compliance checker and external ingestion."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from simple_graph.checker import check_draft
from simple_graph.chunker import chunk_text
from simple_graph.extractor import extract_from_chunks, ingest_external_directory
from simple_graph.graph_store import WorldGraph

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_CORE_DIR = REPO_ROOT / "graph" / "baseline" / "jiuzhou_core"
BASELINE_DUAN_DIR = REPO_ROOT / "graph" / "baseline" / "duan"


def _write_draft(tmpdir: Path, filename: str, frontmatter: dict[str, object], body: str) -> Path:
    import yaml

    fm_yaml = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False)
    path = tmpdir / filename
    path.write_text(f"---\n{fm_yaml}---\n\n{body}\n", encoding="utf-8")
    return path


class CheckerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph = WorldGraph()
        self.graph.load_baseline(BASELINE_CORE_DIR)
        self.graph.load_baseline(BASELINE_DUAN_DIR)

    def test_pilot_sample_story_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            draft = _write_draft(
                Path(tmpdir),
                "clean_sample.md",
                {
                    "work_id": "jp_test_clean_sample",
                    "title": "墟城晨雾",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "year_hint": "端历一四二年",
                    "characters": ["顾知微"],
                    "locations": ["天启城"],
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历一百四十二年秋，天启城墟城坊市晨雾未散，原创画师顾知微在旧铺门前整理朱砂与松烟墨，街口巡夜铁骑换防而过，秩序井然。",
            )
            report = check_draft(draft, self.graph)
            self.assertTrue(report.passed, msg=str([i.to_dict() for i in report.issues]))
            self.assertEqual(report.errors_count, 0)
            self.assertEqual(report.warnings_count, 0)

    def test_reserved_entity_use_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            for char_name in ("牧云笙", "穆如寒江", "牧云天翊"):
                draft = _write_draft(
                    Path(tmpdir),
                    f"bad_{char_name}.md",
                    {
                        "work_id": f"jp_bad_{char_name}",
                        "title": "越界测试",
                        "author": "tester",
                        "era": "端朝",
                        "era_phase": "端末",
                        "license": "CC-BY-NC-SA-4.0",
                        "ai_disclosure": "human-authored",
                    },
                    f"夜雨之中，{char_name}独自站在长街尽头仰望星辰。",
                )
                report = check_draft(draft, self.graph)
                self.assertFalse(report.passed)
                codes = {i.code for i in report.issues}
                self.assertIn("RESERVED_ENTITY_USE", codes)

    def test_background_ancestor_active_in_wrong_phase_warns_and_strict_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            draft = _write_draft(
                Path(tmpdir),
                "ancestor_alive.md",
                {
                    "work_id": "jp_ancestor_warn",
                    "title": "太祖穿越",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历百余年冬，牧云雄疆亲自拔剑下令三军整装待发。",
            )
            non_strict = check_draft(draft, self.graph, strict=False)
            self.assertTrue(non_strict.passed)
            self.assertGreaterEqual(non_strict.warnings_count, 1)

            strict_report = check_draft(draft, self.graph, strict=True)
            self.assertFalse(strict_report.passed)
            self.assertEqual(strict_report.errors_count, strict_report.warnings_count or 1)

    def test_timeline_anachronism_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            for bad_term in ("西端", "邺王之乱"):
                draft = _write_draft(
                    Path(tmpdir),
                    f"anachronism_{bad_term}.md",
                    {
                        "work_id": f"jp_time_{bad_term}",
                        "title": "时间线穿越测试",
                        "author": "tester",
                        "era": "端朝",
                        "era_phase": "端中",
                        "license": "CC-BY-NC-SA-4.0",
                        "ai_disclosure": "human-authored",
                    },
                    f"酒馆里的说书人高谈起后世的{bad_term}，引得邻座侧目。",
                )
                report = check_draft(draft, self.graph)
                self.assertFalse(report.passed)
                self.assertIn("TIMELINE_ANACHRONISM", {i.code for i in report.issues})

    def test_world_rule_contradiction_and_community_state_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            # 1. Contradict 雪炽原双雄盟约
            rule_bad = _write_draft(
                tmp,
                "rule_bad.md",
                {
                    "work_id": "jp_rule_bad",
                    "title": "违背盟约测试",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "史官篡改旧档，竟写牧云与穆如从未结盟，天下兵权一向另有他姓。",
            )
            rule_report = check_draft(rule_bad, self.graph)
            self.assertFalse(rule_report.passed)
            self.assertIn("WORLD_STATE_CONFLICT", {i.code for i in rule_report.issues})

            # 2. Community Layer 1 entity death lock
            prior_meta = {
                "work_id": "jp_comm_early_001",
                "title": "风雪边关",
                "author": "alice",
                "era": "端朝",
                "era_phase": "端初",
                "year_hint": "端历二十年",
                "characters": ["陆沉舟"],
                "locations": ["天启城"],
                "license": "CC-BY-NC-SA-4.0",
                "ai_disclosure": "human-authored",
            }
            prior_body = "天启二十年秋，偏将陆沉舟在北境伏击中力竭战死。"
            chunks = chunk_text(prior_body, doc_id="jp_comm_early_001", layer="community")
            extract_from_chunks(chunks, self.graph, prior_meta, mode="community")

            # Later draft reviving 陆沉舟 as living character -> FAIL
            later_bad = _write_draft(
                tmp,
                "later_revive.md",
                {
                    "work_id": "jp_comm_mid_002",
                    "title": "后世再现",
                    "author": "bob",
                    "era": "端朝",
                    "era_phase": "端中",
                    "year_hint": "端历一二〇年",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历一百二十年春，陆沉舟推门走进天启城茶肆，点了一壶热茶。",
            )
            revive_report = check_draft(later_bad, self.graph)
            self.assertFalse(revive_report.passed)
            self.assertIn("WORLD_STATE_CONFLICT", {i.code for i in revive_report.issues})

            # Later draft mentioning 陆沉舟 strictly in retrospective context -> PASS
            later_memorial = _write_draft(
                tmp,
                "later_memorial.md",
                {
                    "work_id": "jp_comm_mid_003",
                    "title": "后世凭吊",
                    "author": "bob",
                    "era": "端朝",
                    "era_phase": "端中",
                    "year_hint": "端历一二〇年",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历一百二十年春，年轻校尉来到北境旧址，在先人陆沉舟的墓前献上一坛清酒。",
            )
            memorial_report = check_draft(later_memorial, self.graph)
            self.assertTrue(memorial_report.passed, msg=str(memorial_report.issues))

    def test_frontmatter_schema_and_faction_consistency(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_schema = _write_draft(
                Path(tmpdir),
                "bad_schema.md",
                {
                    "work_id": "jp_bad_lic",
                    "title": "协议错误",
                    "era": "端朝",
                    "era_phase": "端中",
                    "characters": ["牧云笙"],
                    "license": "Proprietary-All-Rights-Reserved",
                    "ai_disclosure": "human-authored",
                },
                "这是一段合规测试正文，但协议与必填字段有误，且天启城位于瀚州北麓。",
            )
            report = check_draft(bad_schema, self.graph)
            self.assertFalse(report.passed)
            codes = {i.code for i in report.issues}
            self.assertIn("FRONTMATTER_AND_SCHEMA", codes)
            self.assertIn("FACTION_CONSISTENCY", codes)

    def test_external_ingestion_deexpressed_and_fingerprint_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ext_dir = tmp / "local_ext"
            ext_dir.mkdir()

            copied_sentence = (
                "风雪沿着玄武石阶一路滚落到铜铸灯座之下，守夜老兵把火折子捂进厚皮袄深处。"
                "远方传来沉闷的铁轮碾压冰层声，仿佛整座北陆都在星辰偏转的瞬间微微震颤。"
            )
            ext_novel = ext_dir / "synthetic_duan_novel.txt"
            ext_novel.write_text(
                "第一章 风雪边关\n"
                + copied_sentence
                + "\n"
                + "沈青石说道：天启城今晚怕是又要起风了。\n" * 4,
                encoding="utf-8",
            )

            out_index = tmp / "extracted_index.json"
            out_fps = tmp / "external_fingerprints.json"
            summary = ingest_external_directory(
                input_dir=ext_dir,
                baseline_dir=BASELINE_DUAN_DIR,
                out_index_path=out_index,
                out_fingerprints_path=out_fps,
            )
            self.assertEqual(summary["files_processed"], 1)
            self.assertGreaterEqual(summary["total_fingerprints"], 3)

            index_text = out_index.read_text(encoding="utf-8")
            self.assertNotIn("火折子", index_text)
            self.assertNotIn("玄武石阶", index_text)

            index_obj = json.loads(index_text)
            candidates = {
                c["name"]: c["count"] for c in index_obj["works"][0]["candidate_entities"]
            }
            self.assertIn("沈青石", candidates)
            self.assertGreaterEqual(candidates["沈青石"], 3)

            # Loading extracted index into WorldGraph must pass copyright guard
            import shutil

            base_copy = tmp / "baseline_copy"
            shutil.copytree(BASELINE_DUAN_DIR, base_copy)
            shutil.copy2(out_index, base_copy / "extracted_index.json")
            g2 = WorldGraph()
            g2.load_baseline(base_copy)
            g2.assert_copyright_safe()

            # Draft containing copy-pasted text triggers COPYRIGHT_EXCERPT_LEAK
            plagiarized = _write_draft(
                tmp,
                "plagiarized.md",
                {
                    "work_id": "jp_plagiarized",
                    "title": "抄录测试",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                f"今夜无月。{copied_sentence}",
            )
            leak_report = check_draft(plagiarized, g2, fingerprints_path=out_fps)
            self.assertFalse(leak_report.passed)
            self.assertIn("COPYRIGHT_EXCERPT_LEAK", {i.code for i in leak_report.issues})

            # Clean sample passes even with external fingerprints active
            clean_sample = _write_draft(
                tmp,
                "clean_sample.md",
                {
                    "work_id": "jp_clean_sample_fp",
                    "title": "墟城晨雾",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "year_hint": "端历一四二年",
                    "characters": ["顾知微"],
                    "locations": ["天启城"],
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历一百四十二年秋，天启城墟城坊市晨雾未散，原创画师顾知微在旧铺门前整理朱砂与松烟墨，街口巡夜铁骑换防而过，秩序井然。",
            )
            clean_report = check_draft(clean_sample, g2, fingerprints_path=out_fps)
            self.assertTrue(clean_report.passed)

    def test_duan_clan_candidate_extraction_and_collision_gate(self) -> None:
        import shutil

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ext_dir = tmp / "ext_clan"
            ext_dir.mkdir()
            # Empty folder check
            empty_dir = tmp / "empty_ext"
            empty_dir.mkdir()
            empty_res = ingest_external_directory(
                input_dir=empty_dir,
                baseline_dir=BASELINE_DUAN_DIR,
                out_index_path=tmp / "empty_idx.json",
                out_fingerprints_path=tmp / "empty_fps.json",
            )
            self.assertEqual(empty_res["files_processed"], 0)

            (ext_dir / "duan_story.txt").write_text(
                "\n".join(
                    [
                        "牧云皇族与穆如铁骑在天启城驻防，牧云子弟多出征北陆。" * 4,
                        "牧云青岚独行长街。",
                        "牧云青岚推开木门。",
                        "牧云青岚检视星盘。",
                        "牧云青岚悄然离开。",
                    ]
                ),
                encoding="utf-8",
            )
            out_index = tmp / "extracted_index.json"
            out_fps = tmp / "external_fingerprints.json"
            ingest_external_directory(
                input_dir=ext_dir,
                baseline_dir=BASELINE_DUAN_DIR,
                out_index_path=out_index,
                out_fingerprints_path=out_fps,
            )

            idx_obj = json.loads(out_index.read_text(encoding="utf-8"))
            cand_names = {c["name"] for c in idx_obj["works"][0]["candidate_entities"]}
            self.assertIn("牧云青岚", cand_names)
            self.assertNotIn("牧云皇族", cand_names)
            self.assertNotIn("穆如铁骑", cand_names)
            self.assertNotIn("牧云子弟", cand_names)

            base_copy = tmp / "base_copy"
            shutil.copytree(BASELINE_DUAN_DIR, base_copy)
            shutil.copy2(out_index, base_copy / "extracted_index.json")
            g2 = WorldGraph()
            g2.load_baseline(base_copy)

            draft = _write_draft(
                tmp,
                "cand_draft.md",
                {
                    "work_id": "jp_cand_hit",
                    "title": "候选角色冲突测试",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端历一百五十年，林疏影在天启城集市见到了牧云青岚。",
            )
            normal_report = check_draft(draft, g2, fingerprints_path=out_fps, strict=False)
            self.assertTrue(normal_report.passed)
            self.assertGreaterEqual(normal_report.warnings_count, 1)
            self.assertIn(
                "EXTERNAL_CANDIDATE_COLLISION", {i.code for i in normal_report.issues}
            )

            strict_report = check_draft(draft, g2, fingerprints_path=out_fps, strict=True)
            self.assertFalse(strict_report.passed)
            self.assertGreaterEqual(strict_report.errors_count, 1)
            self.assertIn(
                "EXTERNAL_CANDIDATE_COLLISION", {i.code for i in strict_report.issues}
            )

    def test_jiuzhou_core_rules_and_enriched_duan_chronology(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            core_bad = _write_draft(
                tmp,
                "core_bad.md",
                {
                    "work_id": "jp_core_bad",
                    "title": "违背九州大设定测试",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "术士冷笑，声称羽族生来不能飞，且河络不通机关冶炼，秘术无需星辰之力。",
            )
            core_report = check_draft(core_bad, self.graph)
            self.assertFalse(core_report.passed)
            self.assertGreaterEqual(core_report.errors_count, 3)
            self.assertIn("WORLD_STATE_CONFLICT", {i.code for i in core_report.issues})

            early_anach = _write_draft(
                tmp,
                "early_anach.md",
                {
                    "work_id": "jp_early_anach",
                    "title": "端初引用中后期史案测试",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端初",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "端太祖开国初年，天启城内早已盛传三十年之乱与鲛军屠城淮安。",
            )
            anach_report = check_draft(early_anach, self.graph)
            self.assertFalse(anach_report.passed)
            self.assertIn("TIMELINE_ANACHRONISM", {i.code for i in anach_report.issues})


if __name__ == "__main__":
    unittest.main()
