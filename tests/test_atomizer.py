"""Unit and zero-raw-text integration tests for atomic fact extraction and INDIRECT_CANON_RETCON."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from simple_graph.atomizer import atomize_chunks
from simple_graph.checker import check_draft
from simple_graph.chunker import chunk_text
from simple_graph.extractor import ingest_external_directory
from simple_graph.graph_store import WorldGraph, validate_non_verbatim_mapping
from simple_graph.schema import Node

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_CORE_DIR = REPO_ROOT / "graph" / "baseline" / "jiuzhou_core"
BASELINE_DUAN_DIR = REPO_ROOT / "graph" / "baseline" / "duan"


def _write_md(path: Path, fm: dict[str, object], body: str) -> Path:
    fm_yaml = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False)
    path.write_text(f"---\n{fm_yaml}---\n\n{body}\n", encoding="utf-8")
    return path


class AtomizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph = WorldGraph()
        self.graph.load_baseline(BASELINE_CORE_DIR)
        self.graph.load_baseline(BASELINE_DUAN_DIR)

    def test_rule_based_atomize_predicates_and_dedup(self) -> None:
        prose = (
            "端太祖 牧云雄疆\n"
            "宸极元年定都天启并称帝。宸极元年再次提及称帝。\n"
            "牧云笙为银容之子、半人半魅，继位后弃位传位于牧云涣。\n"
            "牧云勤中秘术瘫痪多年后病逝。\n"
            "穆如世家兵败被流放殇州。\n"
            "穆如寒江攻占宛州立西端。\n"
            "延熙八年鲛军屠城淮安，哥舒夜一家灭族除爵。\n"
            "史载端太祖牧云雄疆从未退缩，假如牧云雄疆战死则天下早乱。\n"
        )
        chunks = chunk_text(prose, doc_id="atom_unit", layer="external_local")
        facts = atomize_chunks(
            chunks, self.graph, work_id="atom_unit", title="单元测试文献", era_phase="端朝"
        )
        validate_non_verbatim_mapping(facts, "unit_facts")

        pairs = {(f["subject_name"], f["predicate"]) for f in facts}
        self.assertIn(("牧云雄疆", "reigned"), pairs)
        self.assertIn(("牧云笙", "ancestry_identity"), pairs)
        self.assertIn(("牧云笙", "abdicated"), pairs)
        # Successor 牧云涣 after 传位于 must NOT be attributed abdicated
        self.assertNotIn(("牧云涣", "abdicated"), pairs)
        self.assertIn(("牧云勤", "paralyzed"), pairs)
        self.assertIn(("牧云勤", "died_or_assassinated"), pairs)
        self.assertIn(("穆如世家", "exiled"), pairs)
        self.assertIn(("穆如寒江", "founded_regime"), pairs)
        self.assertIn(("哥舒夜", "massacred_or_purged"), pairs)
        # Negated/hypothetical source sentence must NOT emit 牧云雄疆 died_or_assassinated
        self.assertNotIn(("牧云雄疆", "died_or_assassinated"), pairs)

        # Deduplication check: identical (subject_id, predicate, object_summary) emitted once
        reigned_xiongjiang = [
            f for f in facts if f["subject_name"] == "牧云雄疆" and f["predicate"] == "reigned"
        ]
        self.assertEqual(len(reigned_xiongjiang), 1)

    def test_dialogue_possessive_and_kinship_guards(self) -> None:
        prose = (
            "牧云笙听罢笑道：“穆如寒江就算战死在瀚州，穆如世家也会重掌天启。”\n"
            "牧云天翊的父亲曾战死沙场，风翔云想起父亲那年战死在瀚州。\n"
            "牧云陆天生就该服从命令冲上去战死，牧云笙或者尽忠战死。\n"
        )
        chunks = chunk_text(prose, doc_id="atom_dialogue_guard", layer="external_local")
        facts = atomize_chunks(
            chunks, self.graph, work_id="atom_dialogue_guard", title="对话过滤测试", era_phase="端末"
        )
        pairs = {(f["subject_name"], f["predicate"]) for f in facts}
        self.assertNotIn(("穆如寒江", "died_or_assassinated"), pairs)
        self.assertNotIn(("牧云天翊", "died_or_assassinated"), pairs)
        self.assertNotIn(("风翔云", "died_or_assassinated"), pairs)
        self.assertNotIn(("牧云陆", "died_or_assassinated"), pairs)
        self.assertNotIn(("牧云笙", "died_or_assassinated"), pairs)

    def test_only_manifest_and_multi_input_ingestion(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            dir_a = tmp / "corpus_a"
            dir_a.mkdir()
            (dir_a / "sub").mkdir()
            (dir_a / "sub" / "active_work.txt").write_text(
                "牧云勤称帝后于大雪中崩逝。\n", encoding="utf-8"
            )
            (dir_a / "sub" / "ignored_other_dynasty.txt").write_text(
                "牧云笙被杀。这里是不应入库的其他朝代长篇。\n", encoding="utf-8"
            )
            (dir_a / "deferred_work.txt").write_text(
                "风翔云在瀚州战死。\n", encoding="utf-8"
            )
            manifest = {
                "works": [
                    {
                        "work_id": "test_active",
                        "title": "测试已授权篇目",
                        "era_phase": "端末",
                        "local_path": "sub/active_work.txt",
                        "status": "ready_local",
                    },
                    {
                        "work_id": "test_deferred",
                        "title": "测试暂缓篇目",
                        "era_phase": "端中后期",
                        "local_path": "deferred_work.txt",
                        "status": "deferred",
                    },
                ]
            }
            (dir_a / "manifest.yaml").write_text(
                yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

            dir_b = tmp / "open_wiki_duan"
            dir_b.mkdir()
            (dir_b / "chronicle.md").write_text(
                "---\nwork_id: test_wiki_chron\ntitle: 测试年表\nera_phase: 端朝\n---\n\n"
                "端太祖 牧云雄疆，宸极元年定都天启。\n",
                encoding="utf-8",
            )

            base_core = tmp / "baseline_core"
            base_duan = tmp / "baseline_duan"
            shutil.copytree(BASELINE_CORE_DIR, base_core)
            shutil.copytree(BASELINE_DUAN_DIR, base_duan)
            out_index = base_duan / "extracted_index.json"
            out_fps = tmp / "fps.json"

            summary = ingest_external_directory(
                input_dir=[dir_a, dir_b],
                baseline_dir=base_duan,
                out_index_path=out_index,
                out_fingerprints_path=out_fps,
                extra_baseline_dirs=[base_core],
                only_manifest=True,
            )
            self.assertEqual(summary["files_processed"], 2)
            payload = json.loads(out_index.read_text(encoding="utf-8"))
            work_ids = [w["work_id"] for w in payload["works"]]
            self.assertEqual(work_ids, ["test_active", "test_wiki_chron"])
            af_pairs = {
                (af["subject_name"], af["predicate"])
                for w in payload["works"]
                for af in w.get("atomic_facts", [])
            }
            self.assertIn(("牧云勤", "reigned"), af_pairs)
            self.assertIn(("牧云雄疆", "reigned"), af_pairs)
            self.assertNotIn(("牧云笙", "died_or_assassinated"), af_pairs)
            self.assertNotIn(("风翔云", "died_or_assassinated"), af_pairs)

    def test_zero_raw_text_indirect_retcon_across_policies(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ext_dir = tmp / "local_ext"
            ext_dir.mkdir()

            # Synthetic external text with custom entity in baseline
            (ext_dir / "chronicle.txt").write_text(
                "端中，镇北将军谢承昀在北境战死殉国。\n"
                "此后穆如世家因兵败被流放殇州。\n",
                encoding="utf-8",
            )

            base_core = tmp / "baseline_core"
            base_duan = tmp / "baseline_duan"
            shutil.copytree(BASELINE_CORE_DIR, base_core)
            shutil.copytree(BASELINE_DUAN_DIR, base_duan)
            if (base_duan / "extracted_index.json").exists():
                (base_duan / "extracted_index.json").unlink()

            # Register 谢承昀 as a background_fact_only figure in baseline copy
            res_yaml = yaml.safe_load((base_duan / "reserved_entities.yaml").read_text(encoding="utf-8"))
            res_yaml["entities"].append(
                {
                    "id": "char_xie_chengyun",
                    "name": "谢承昀",
                    "aliases": [],
                    "kind": "character",
                    "policy": "background_fact_only",
                    "era_phases": ["端中"],
                    "faction_id": "fac_muru",
                    "owner_work": "合成端朝编年",
                    "owner_author": "tester",
                    "notes": "合成测试将军。",
                }
            )
            (base_duan / "reserved_entities.yaml").write_text(
                yaml.safe_dump(res_yaml, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

            out_index = base_duan / "extracted_index.json"
            out_fps = tmp / "external_fingerprints.json"
            ingest_external_directory(
                input_dir=ext_dir,
                baseline_dir=base_duan,
                out_index_path=out_index,
                out_fingerprints_path=out_fps,
                extra_baseline_dirs=[base_core],
            )
            # Delete source raw text and fingerprints completely!
            shutil.rmtree(ext_dir)
            out_fps.unlink()

            compiled = WorldGraph()
            compiled.load_baseline(base_core)
            compiled.load_baseline(base_duan)
            compiled_path = tmp / "world_graph.json"
            compiled.save_json(compiled_path)

            # Load ONLY compiled world_graph.json (zero raw text on disk)
            loaded = WorldGraph.load_json(compiled_path)
            loaded.assert_copyright_safe()

            drafts = tmp / "drafts"
            drafts.mkdir()

            # 1. Indirect retcon of background_fact_only character 谢承昀
            d_bg = _write_md(
                drafts / "retcon_bg.md",
                {
                    "work_id": "jp_retcon_bg",
                    "title": "史载改写将领",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "端中后期",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "史载端中战事中，谢承昀幸免于难并安享晚年。",
            )
            rep_bg = check_draft(d_bg, loaded, fingerprints_path=None)
            self.assertFalse(rep_bg.passed)
            self.assertIn("INDIRECT_CANON_RETCON", {i.code for i in rep_bg.issues})

            # 2. Indirect retcon of open_canon faction 穆如世家
            d_fac = _write_md(
                drafts / "retcon_fac.md",
                {
                    "work_id": "jp_retcon_fac",
                    "title": "史载改写穆如世家",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "东西端分裂期",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "旧史记载，穆如世家始终留守天启，从未被流放殇州。",
            )
            rep_fac = check_draft(d_fac, loaded, fingerprints_path=None)
            self.assertFalse(rep_fac.passed)
            self.assertIn("INDIRECT_CANON_RETCON", {i.code for i in rep_fac.issues})

            # 3. Indirect retcon of forbid_use character 牧云笙
            d_forbid = _write_md(
                drafts / "retcon_forbid.md",
                {
                    "work_id": "jp_retcon_forbid",
                    "title": "史载改写牧云笙",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "东西端分裂期",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "历史记载称牧云笙一生稳坐皇位从未弃位。",
            )
            rep_forbid = check_draft(d_forbid, loaded, fingerprints_path=None)
            self.assertFalse(rep_forbid.passed)
            self.assertIn("INDIRECT_CANON_RETCON", {i.code for i in rep_forbid.issues})

            # 4. Faithful later-phase historical reference to 端中后期 forbid_use 牧云天翊 -> WARN (default) / FAIL (strict)
            d_hist_mention = _write_md(
                drafts / "hist_mention.md",
                {
                    "work_id": "jp_hist_mention",
                    "title": "后世追述",
                    "author": "tester",
                    "era": "端朝",
                    "era_phase": "东西端分裂期",
                    "license": "CC-BY-NC-SA-4.0",
                    "ai_disclosure": "human-authored",
                },
                "史载端威帝牧云天翊在位四十一年，此后政局渐起暗涌。",
            )
            rep_warn = check_draft(d_hist_mention, loaded, strict=False)
            self.assertTrue(rep_warn.passed)
            self.assertIn("RESERVED_HISTORICAL_MENTION", {i.code for i in rep_warn.issues})
            rep_strict = check_draft(d_hist_mention, loaded, strict=True)
            self.assertFalse(rep_strict.passed)
            self.assertIn("RESERVED_HISTORICAL_MENTION", {i.code for i in rep_strict.issues})


if __name__ == "__main__":
    unittest.main()
