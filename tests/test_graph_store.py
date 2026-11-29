"""Unit tests for WorldGraph loading, alias matching, and copyright guards."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from simple_graph.graph_store import WorldGraph
from simple_graph.schema import Edge, Node

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_CORE_DIR = REPO_ROOT / "graph" / "baseline" / "jiuzhou_core"
BASELINE_DUAN_DIR = REPO_ROOT / "graph" / "baseline" / "duan"


class WorldGraphTests(unittest.TestCase):
    def test_load_baseline_duan_and_stats(self) -> None:
        graph = WorldGraph()
        graph.load_baseline(BASELINE_DUAN_DIR)
        graph.assert_copyright_safe()

        stats = graph.stats()
        self.assertGreaterEqual(stats["nodes_by_kind"].get("world_rule", 0), 5)
        self.assertGreaterEqual(stats["reserved_forbid_use_count"], 25)
        self.assertGreaterEqual(stats["background_fact_only_count"], 10)
        self.assertGreaterEqual(stats["open_canon_count"], 20)
        self.assertGreaterEqual(stats["nodes_by_kind"].get("canonical_event", 0), 6)

    def test_alias_index_filters_single_char_and_prefers_longest(self) -> None:
        graph = WorldGraph()
        graph.add_node(
            Node(
                id="ent_short",
                kind="character",
                name="单",
                aliases=["甲"],
                layer="baseline",
                attributes={"policy": "forbid_use"},
            )
        )
        graph.add_node(
            Node(
                id="ent_tianqi",
                kind="location",
                name="天启城",
                aliases=["天启"],
                layer="baseline",
                attributes={"policy": "open_canon"},
            )
        )
        index = graph.build_alias_index()
        labels = [label for label, _ in index]
        self.assertNotIn("单", labels)
        self.assertNotIn("甲", labels)
        self.assertEqual(labels[0], "天启城")

        mentions = graph.find_mentions("清晨天启城的钟声响起，天启内坊灯火未熄。")
        self.assertEqual(len(mentions), 2)
        self.assertEqual(mentions[0][0], "天启城")
        self.assertEqual(mentions[1][0], "天启")

    def test_copyright_guard_rejects_raw_text_and_long_strings(self) -> None:
        graph = WorldGraph()
        with self.assertRaises(ValueError):
            graph.add_node(
                Node(
                    id="bad_raw",
                    kind="external_work_index",
                    name="bad",
                    layer="baseline",
                    attributes={"raw_text": "偷放一段原著正文"},
                )
            )

        with self.assertRaises(ValueError):
            graph.add_node(
                Node(
                    id="bad_excerpt",
                    kind="character",
                    name="bad2",
                    layer="community",
                    attributes={"origin": "external_local", "excerpt": "不得存储摘要"},
                )
            )

        with self.assertRaises(ValueError):
            graph.add_edge(
                Edge(
                    source="a",
                    target="b",
                    relation="TEST",
                    layer="baseline",
                    attributes={"notes": "字" * 161},
                )
            )

    def test_json_round_trip(self) -> None:
        graph = WorldGraph()
        graph.load_baseline(BASELINE_DUAN_DIR)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "world_graph.json"
            graph.save_json(out_path)
            loaded = WorldGraph.load_json(out_path)
            self.assertEqual(loaded.stats(), graph.stats())

    def test_load_extracted_index_cooccurs_and_candidate_priority(self) -> None:
        import json
        import shutil

        with tempfile.TemporaryDirectory() as tmpdir:
            base_copy = Path(tmpdir) / "baseline_duan"
            shutil.copytree(BASELINE_DUAN_DIR, base_copy)
            extracted = {
                "schema_version": 1,
                "era": "duan",
                "origin": "external_local",
                "works": [
                    {
                        "work_id": "ext_test_01",
                        "title": "外部测试小说",
                        "author": "tester",
                        "era_phase": "端中后期",
                        "chunk_count": 2,
                        "matched_entity_counts": {"loc_tianqi": 2, "fac_muru": 2},
                        "cooccurrences": [
                            {"source": "loc_tianqi", "target": "fac_muru", "count": 2}
                        ],
                        "candidate_entities": [
                            {"name": "牧云青岚", "count": 4},
                            {"name": "天启城", "count": 5},
                        ],
                    }
                ],
            }
            (base_copy / "extracted_index.json").write_text(
                json.dumps(extracted, ensure_ascii=False), encoding="utf-8"
            )

            graph = WorldGraph()
            graph.load_baseline(base_copy)
            stats = graph.stats()
            self.assertGreaterEqual(stats["external_candidate_count"], 1)
            self.assertEqual(stats["edges_by_relation"].get("EXTERNAL_COOCCURS"), 1)
            # open_canon loc_tianqi must win over candidate_review for "天启城"
            mentions = graph.find_mentions("天启城中有人提及牧云青岚。")
            self.assertEqual(mentions[0][1], "loc_tianqi")
            self.assertEqual(mentions[1][0], "牧云青岚")
            self.assertTrue(mentions[1][1].startswith("cand::"))

    def test_dual_baseline_jiuzhou_core_plus_duan_dedup_edges(self) -> None:
        graph = WorldGraph()
        graph.load_baseline(BASELINE_CORE_DIR)
        graph.load_baseline(BASELINE_DUAN_DIR)
        graph.assert_copyright_safe()

        stats = graph.stats()
        self.assertEqual(stats["nodes_by_kind"].get("star"), 12)
        self.assertEqual(stats["nodes_by_kind"].get("era_ref"), 8)
        self.assertGreaterEqual(stats["nodes_by_kind"].get("world_rule", 0), 19)
        self.assertIsNotNone(graph.get_node("star_guxuan"))

        # Check edges contain zero duplicates
        edge_sigs = [
            (e.source, e.target, e.relation, e.layer, tuple(sorted(e.attributes.items())))
            for e in graph.edges()
        ]
        self.assertEqual(len(edge_sigs), len(set(edge_sigs)))


if __name__ == "__main__":
    unittest.main()
