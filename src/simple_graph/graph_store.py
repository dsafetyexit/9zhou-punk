"""NetworkX-backed dual-layer world graph with strict copyright guards."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import networkx as nx
import yaml

from .schema import (
    FORBIDDEN_BASELINE_KEYS,
    MAX_BASELINE_STRING_LEN,
    Edge,
    Node,
)

_ENTITY_KINDS = frozenset(
    {
        "character",
        "faction",
        "location",
        "star",
        "era_ref",
        "external_candidate_entity",
    }
)
_POLICY_PRIORITY = {
    "forbid_use": 0,
    "background_fact_only": 1,
    "open_canon": 2,
    "candidate_review": 3,
}


def _requires_non_verbatim(layer: str, attributes: dict[str, Any]) -> bool:
    """Return True if an item belongs to Layer 0 baseline or external local origin."""
    return layer == "baseline" or attributes.get("origin") == "external_local"


def validate_non_verbatim_mapping(
    value: Any,
    context: str,
    max_len: int = MAX_BASELINE_STRING_LEN,
) -> None:
    """Enforce zero-raw-text invariants on baseline and external-index structures."""
    if isinstance(value, dict):
        for key, subval in value.items():
            if str(key) in FORBIDDEN_BASELINE_KEYS:
                raise ValueError(
                    f"Forbidden raw-text key '{key}' detected in non-verbatim {context}"
                )
            validate_non_verbatim_mapping(subval, f"{context}.{key}", max_len=max_len)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            validate_non_verbatim_mapping(item, f"{context}[{idx}]", max_len=max_len)
    elif isinstance(value, str):
        if len(value) > max_len:
            raise ValueError(
                f"String length {len(value)} exceeds {max_len} in non-verbatim {context}"
            )


class WorldGraph:
    """Dual-layer world knowledge graph backed by NetworkX MultiDiGraph."""

    def __init__(self) -> None:
        self.graph: nx.MultiDiGraph = nx.MultiDiGraph()
        self._nodes: dict[str, Node] = {}
        self._edges: list[Edge] = []
        self._edge_keys: set[tuple[str, str, str, str, str]] = set()
        self._alias_index_cache: list[tuple[str, str]] | None = None
        self._mention_regex_cache: tuple[re.Pattern[str], dict[str, str]] | None = None

    def _invalidate_cache(self) -> None:
        self._alias_index_cache = None
        self._mention_regex_cache = None

    def add_node(self, node: Node) -> None:
        """Add or update a node after verifying non-verbatim baseline invariants."""
        if _requires_non_verbatim(node.layer, node.attributes):
            if len(node.name) > MAX_BASELINE_STRING_LEN:
                raise ValueError(
                    f"Node name exceeds {MAX_BASELINE_STRING_LEN} chars in {node.id}"
                )
            validate_non_verbatim_mapping(node.attributes, f"node:{node.id}")

        aliases = list(node.aliases)
        attrs = dict(node.attributes)
        existing = self._nodes.get(node.id)
        if existing is not None and existing.layer == node.layer:
            aliases = list(dict.fromkeys([*existing.aliases, *aliases]))
            merged_attrs = dict(existing.attributes)
            merged_attrs.update(attrs)
            if existing.attributes.get("era_phases") and attrs.get("era_phases"):
                merged_attrs["era_phases"] = list(
                    dict.fromkeys(
                        [*existing.attributes["era_phases"], *attrs["era_phases"]]
                    )
                )
            attrs = merged_attrs

        stored = Node(
            id=node.id,
            kind=node.kind,
            name=node.name,
            layer=node.layer,
            aliases=list(dict.fromkeys(aliases)),
            attributes=attrs,
        )
        self._nodes[stored.id] = stored
        self.graph.add_node(
            stored.id,
            kind=stored.kind,
            name=stored.name,
            layer=stored.layer,
            aliases=list(stored.aliases),
            attributes=dict(stored.attributes),
        )
        self._invalidate_cache()

    def add_edge(self, edge: Edge) -> None:
        """Add a directed edge (deduplicated) after verifying non-verbatim baseline invariants."""
        if _requires_non_verbatim(edge.layer, edge.attributes):
            validate_non_verbatim_mapping(
                edge.attributes, f"edge:{edge.source}->{edge.target}:{edge.relation}"
            )

        dedup_key = (
            edge.source,
            edge.target,
            edge.relation,
            edge.layer,
            json.dumps(edge.attributes, ensure_ascii=False, sort_keys=True),
        )
        if dedup_key in self._edge_keys:
            return
        self._edge_keys.add(dedup_key)

        stored = Edge(
            source=edge.source,
            target=edge.target,
            relation=edge.relation,
            layer=edge.layer,
            attributes=dict(edge.attributes),
        )
        self._edges.append(stored)
        self.graph.add_edge(
            stored.source,
            stored.target,
            key=stored.relation,
            relation=stored.relation,
            layer=stored.layer,
            attributes=dict(stored.attributes),
        )

    def get_node(self, node_id: str) -> Node | None:
        """Retrieve a node by exact ID."""
        return self._nodes.get(node_id)

    def nodes(self) -> list[Node]:
        """Return all nodes in deterministic ID order."""
        return [self._nodes[nid] for nid in sorted(self._nodes)]

    def edges(self) -> list[Edge]:
        """Return all edges."""
        return list(self._edges)

    def nodes_by_kind(self, kind: str, layer: str | None = None) -> list[Node]:
        """Filter nodes by kind and optional layer."""
        return [
            node
            for node in self.nodes()
            if node.kind == kind and (layer is None or node.layer == layer)
        ]

    def find_nodes_by_name(self, query: str) -> list[Node]:
        """Find nodes matching exact name or alias."""
        cleaned = query.strip()
        matches: list[Node] = []
        for node in self.nodes():
            if node.name == cleaned or cleaned in node.aliases:
                matches.append(node)
        return matches

    def assert_copyright_safe(self) -> None:
        """Verify all baseline and external-origin entries obey non-verbatim guards."""
        for node in self._nodes.values():
            if _requires_non_verbatim(node.layer, node.attributes):
                if len(node.name) > MAX_BASELINE_STRING_LEN:
                    raise ValueError(
                        f"Node name exceeds {MAX_BASELINE_STRING_LEN} chars in {node.id}"
                    )
                validate_non_verbatim_mapping(node.attributes, f"node:{node.id}")
        for edge in self._edges:
            if _requires_non_verbatim(edge.layer, edge.attributes):
                validate_non_verbatim_mapping(
                    edge.attributes,
                    f"edge:{edge.source}->{edge.target}:{edge.relation}",
                )

    def build_alias_index(self) -> list[tuple[str, str]]:
        """Build sorted (alias, node_id) index filtered to len >= 2, longest first."""
        if self._alias_index_cache is not None:
            return list(self._alias_index_cache)

        candidates: list[tuple[str, str, int, int]] = []
        for node in self.nodes():
            if node.kind not in _ENTITY_KINDS:
                continue
            policy = str(node.attributes.get("policy", "open_canon"))
            policy_rank = _POLICY_PRIORITY.get(policy, 9)
            layer_rank = 0 if node.layer == "baseline" else 1
            for raw_label in [node.name, *node.aliases]:
                label = str(raw_label).strip()
                if len(label) < 2:
                    continue
                candidates.append((label, node.id, policy_rank, layer_rank))

        # Deduplicate per (label, node_id), preserving priority order
        seen: set[tuple[str, str]] = set()
        deduped: list[tuple[str, str, int, int]] = []
        for item in sorted(candidates, key=lambda x: (-len(x[0]), x[2], x[3], x[0], x[1])):
            key = (item[0], item[1])
            if key not in seen:
                seen.add(key)
                deduped.append(item)

        self._alias_index_cache = [(label, nid) for label, nid, _, _ in deduped]
        return list(self._alias_index_cache)

    def _get_mention_matcher(self) -> tuple[re.Pattern[str], dict[str, str]] | None:
        if self._mention_regex_cache is not None:
            return self._mention_regex_cache

        index = self.build_alias_index()
        if not index:
            return None

        alias_to_id: dict[str, str] = {}
        ordered_aliases: list[str] = []
        for alias, nid in index:
            if alias not in alias_to_id:
                alias_to_id[alias] = nid
                ordered_aliases.append(alias)

        pattern = re.compile("|".join(re.escape(a) for a in ordered_aliases))
        self._mention_regex_cache = (pattern, alias_to_id)
        return self._mention_regex_cache

    def find_mentions(self, text: str) -> list[tuple[str, str, int, int]]:
        """Run non-overlapping longest-match entity mention scanning over text."""
        matcher = self._get_mention_matcher()
        if not matcher or not text:
            return []
        pattern, alias_to_id = matcher
        return [
            (match.group(0), alias_to_id[match.group(0)], match.start(), match.end())
            for match in pattern.finditer(text)
        ]

    def _load_entities_file(self, entities_path: Path) -> None:
        """Load baseline entities YAML (`reserved_entities.yaml` or `core_entities.yaml`)."""
        entities_doc = yaml.safe_load(entities_path.read_text(encoding="utf-8")) or {}
        for ent in entities_doc.get("entities", []):
            ent_id = str(ent["id"])
            attrs: dict[str, Any] = {
                "policy": str(ent.get("policy", "open_canon")),
                "era_phases": list(ent.get("era_phases", [])),
                "owner_work": str(ent.get("owner_work", "")),
                "owner_author": str(ent.get("owner_author", "")),
                "notes": str(ent.get("notes", "")),
            }
            if ent.get("faction_id"):
                attrs["faction_id"] = str(ent["faction_id"])
            self.add_node(
                Node(
                    id=ent_id,
                    kind=str(ent["kind"]),
                    name=str(ent["name"]),
                    layer="baseline",
                    aliases=[str(a) for a in ent.get("aliases", [])],
                    attributes=attrs,
                )
            )
            if ent.get("faction_id"):
                self.add_edge(
                    Edge(
                        source=ent_id,
                        target=str(ent["faction_id"]),
                        relation="BELONGS_TO_FACTION",
                        layer="baseline",
                    )
                )

    def _load_atomic_facts_file(self, facts_path: Path) -> None:
        """Load curated Layer 0 atomic_facts.yaml constraints into WorldGraph."""
        doc = yaml.safe_load(facts_path.read_text(encoding="utf-8")) or {}
        for item in doc.get("atomic_facts", []):
            fact_id = str(item["id"])
            subj_id = str(item.get("subject_id", ""))
            subj_name = str(item.get("subject_name", ""))
            predicate = str(item.get("predicate", "canon_fact"))
            self.add_node(
                Node(
                    id=fact_id,
                    kind="atomic_fact",
                    name=f"{subj_name}:{predicate}",
                    layer="baseline",
                    attributes={
                        "subject_id": subj_id,
                        "subject_name": subj_name,
                        "predicate": predicate,
                        "object_summary": str(item.get("object_summary", "")),
                        "era_phase": str(item.get("era_phase", "")),
                        "contradiction_patterns": [
                            str(p) for p in item.get("contradiction_patterns", []) if p
                        ],
                        "source_work": str(item.get("source_work", "")),
                    },
                )
            )
            if subj_id in self._nodes:
                self.add_edge(
                    Edge(
                        source=subj_id,
                        target=fact_id,
                        relation="HAS_ATOMIC_FACT",
                        layer="baseline",
                    )
                )

    def load_baseline(self, baseline_dir: Path) -> None:
        """Load Layer 0 YAML rules, entities, events, atomic facts, and optional extracted_index.json."""
        rules_path = baseline_dir / "world_rules.yaml"
        core_entities_path = baseline_dir / "core_entities.yaml"
        entities_path = baseline_dir / "reserved_entities.yaml"
        events_path = baseline_dir / "canonical_events.yaml"
        atomic_facts_path = baseline_dir / "atomic_facts.yaml"
        extracted_path = baseline_dir / "extracted_index.json"

        era_id = baseline_dir.name
        era_node_id = f"era::{era_id}"

        if rules_path.exists():
            rules_doc = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
            era_id = str(rules_doc.get("era_id", era_id))
            era_node_id = f"era::{era_id}"
            self.add_node(
                Node(
                    id=era_node_id,
                    kind="era",
                    name=str(rules_doc.get("era", era_id)),
                    layer="baseline",
                    attributes={
                        "era_id": era_id,
                        "duration_hint": str(rules_doc.get("duration_hint", "")),
                    },
                )
            )
            for rule in rules_doc.get("rules", []):
                rule_id = str(rule["id"])
                self.add_node(
                    Node(
                        id=rule_id,
                        kind="world_rule",
                        name=str(rule["name"]),
                        layer="baseline",
                        attributes={
                            "summary": str(rule.get("summary", "")),
                            "era_phases": list(rule.get("era_phases", [])),
                            "contradiction_patterns": list(
                                rule.get("contradiction_patterns", [])
                            ),
                            "source_ref": str(rule.get("source_ref", "")),
                        },
                    )
                )
                self.add_edge(
                    Edge(
                        source=era_node_id,
                        target=rule_id,
                        relation="HAS_RULE",
                        layer="baseline",
                    )
                )

        if core_entities_path.exists():
            self._load_entities_file(core_entities_path)
        if entities_path.exists():
            self._load_entities_file(entities_path)

        if events_path.exists():
            events_doc = yaml.safe_load(events_path.read_text(encoding="utf-8")) or {}
            location_by_name = {
                n.name: n.id for n in self.nodes_by_kind("location", layer="baseline")
            }
            for evt in events_doc.get("events", []):
                evt_id = str(evt["id"])
                loc_name = str(evt.get("location", ""))
                self.add_node(
                    Node(
                        id=evt_id,
                        kind="canonical_event",
                        name=str(evt["name"]),
                        layer="baseline",
                        aliases=[str(a) for a in evt.get("aliases", [])],
                        attributes={
                            "era_phase": str(evt.get("era_phase", "")),
                            "phase_order": evt.get("phase_order", 0),
                            "location": loc_name,
                            "world_state_effect": str(evt.get("world_state_effect", "")),
                            "locked_keywords": list(evt.get("locked_keywords", [])),
                            "forbid_before_phase_order": evt.get(
                                "forbid_before_phase_order", 0
                            ),
                            "source_work": str(evt.get("source_work", "")),
                        },
                    )
                )
                if loc_name in location_by_name:
                    self.add_edge(
                        Edge(
                            source=evt_id,
                            target=location_by_name[loc_name],
                            relation="OCCURRED_AT",
                            layer="baseline",
                        )
                    )

        if extracted_path.exists():
            self._load_extracted_external_index(extracted_path)
        if atomic_facts_path.exists():
            self._load_atomic_facts_file(atomic_facts_path)

    def _load_extracted_external_index(self, extracted_path: Path) -> None:
        """Load de-expressed metadata generated by ingest-external into Layer 0."""
        payload = json.loads(extracted_path.read_text(encoding="utf-8"))
        validate_non_verbatim_mapping(payload, "extracted_index")
        for work in payload.get("works", []):
            work_id = str(work["work_id"])
            ext_work_node_id = f"ext_work::{work_id}"
            self.add_node(
                Node(
                    id=ext_work_node_id,
                    kind="external_work_index",
                    name=str(work.get("title", work_id)),
                    layer="baseline",
                    attributes={
                        "origin": "external_local",
                        "work_id": work_id,
                        "author": str(work.get("author", "")),
                        "era_phase": str(work.get("era_phase", "")),
                        "chunk_count": int(work.get("chunk_count", 0)),
                    },
                )
            )
            for entity_id, count in work.get("matched_entity_counts", {}).items():
                if entity_id in self._nodes:
                    self.add_edge(
                        Edge(
                            source=ext_work_node_id,
                            target=entity_id,
                            relation="EXTERNAL_INDEX_MENTIONS",
                            layer="baseline",
                            attributes={"origin": "external_local", "count": int(count)},
                        )
                    )
            for cand in work.get("candidate_entities", []):
                cand_name = str(cand["name"])
                cand_id = f"cand::{work_id}::{cand_name}"
                if cand_id not in self._nodes:
                    self.add_node(
                        Node(
                            id=cand_id,
                            kind="external_candidate_entity",
                            name=cand_name,
                            layer="baseline",
                            attributes={
                                "origin": "external_local",
                                "policy": "candidate_review",
                                "work_id": work_id,
                                "owner_work": str(work.get("title", work_id)),
                                "owner_author": str(work.get("author", "")),
                                "count": int(cand.get("count", 0)),
                            },
                        )
                    )
                self.add_edge(
                    Edge(
                        source=ext_work_node_id,
                        target=cand_id,
                        relation="EXTERNAL_CANDIDATE",
                        layer="baseline",
                        attributes={"origin": "external_local"},
                    )
                )
            for co in work.get("cooccurrences", []):
                src_id = str(co.get("source", ""))
                tgt_id = str(co.get("target", ""))
                if src_id in self._nodes and tgt_id in self._nodes:
                    self.add_edge(
                        Edge(
                            source=src_id,
                            target=tgt_id,
                            relation="EXTERNAL_COOCCURS",
                            layer="baseline",
                            attributes={
                                "origin": "external_local",
                                "work_id": work_id,
                                "count": int(co.get("count", 1)),
                            },
                        )
                    )
            for fact in work.get("atomic_facts", []):
                fact_id = str(fact["fact_id"])
                subj_id = str(fact.get("subject_id", ""))
                subj_name = str(fact.get("subject_name", ""))
                predicate = str(fact.get("predicate", "canon_fact"))
                self.add_node(
                    Node(
                        id=fact_id,
                        kind="atomic_fact",
                        name=f"{subj_name}:{predicate}",
                        layer="baseline",
                        attributes={
                            "origin": "external_local",
                            "subject_id": subj_id,
                            "subject_name": subj_name,
                            "predicate": predicate,
                            "object_summary": str(fact.get("object_summary", "")),
                            "era_phase": str(fact.get("era_phase", "")),
                            "contradiction_patterns": [
                                str(p) for p in fact.get("contradiction_patterns", []) if p
                            ],
                            "source_work": str(fact.get("source_work", work.get("title", work_id))),
                        },
                    )
                )
                if subj_id in self._nodes:
                    self.add_edge(
                        Edge(
                            source=subj_id,
                            target=fact_id,
                            relation="HAS_ATOMIC_FACT",
                            layer="baseline",
                            attributes={"origin": "external_local"},
                        )
                    )
                self.add_edge(
                    Edge(
                        source=ext_work_node_id,
                        target=fact_id,
                        relation="EXTRACTED_ATOMIC_FACT",
                        layer="baseline",
                        attributes={"origin": "external_local"},
                    )
                )

    def save_json(self, path: Path) -> None:
        """Persist graph deterministically as JSON after enforcing copyright invariants."""
        self.assert_copyright_safe()
        path.parent.mkdir(parents=True, exist_ok=True)
        edges_sorted = sorted(
            (e.to_dict() for e in self._edges),
            key=lambda item: (
                item["layer"],
                item["source"],
                item["relation"],
                item["target"],
            ),
        )
        payload = {
            "schema_version": 1,
            "stats": self.stats(),
            "nodes": [n.to_dict() for n in self.nodes()],
            "edges": edges_sorted,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def load_json(cls, path: Path) -> "WorldGraph":
        """Load a compiled WorldGraph JSON snapshot."""
        payload = json.loads(path.read_text(encoding="utf-8"))
        instance = cls()
        for raw_node in payload.get("nodes", []):
            instance.add_node(
                Node(
                    id=raw_node["id"],
                    kind=raw_node["kind"],
                    name=raw_node["name"],
                    layer=raw_node["layer"],
                    aliases=list(raw_node.get("aliases", [])),
                    attributes=dict(raw_node.get("attributes", {})),
                )
            )
        for raw_edge in payload.get("edges", []):
            instance.add_edge(
                Edge(
                    source=raw_edge["source"],
                    target=raw_edge["target"],
                    relation=raw_edge["relation"],
                    layer=raw_edge["layer"],
                    attributes=dict(raw_edge.get("attributes", {})),
                )
            )
        instance.assert_copyright_safe()
        return instance

    def stats(self) -> dict[str, Any]:
        """Compute summary statistics by layer, kind, relation, and entity policy."""
        by_layer: dict[str, int] = {}
        by_kind: dict[str, int] = {}
        reserved_count = 0
        background_only_count = 0
        open_canon_count = 0
        external_candidate_count = 0
        for node in self._nodes.values():
            by_layer[node.layer] = by_layer.get(node.layer, 0) + 1
            by_kind[node.kind] = by_kind.get(node.kind, 0) + 1
            if node.layer == "baseline" and node.kind in _ENTITY_KINDS:
                if node.kind == "external_candidate_entity":
                    external_candidate_count += 1
                    continue
                policy = node.attributes.get("policy")
                if policy == "forbid_use":
                    reserved_count += 1
                elif policy == "background_fact_only":
                    background_only_count += 1
                elif policy == "open_canon":
                    open_canon_count += 1

        by_relation: dict[str, int] = {}
        for edge in self._edges:
            by_relation[edge.relation] = by_relation.get(edge.relation, 0) + 1

        return {
            "total_nodes": len(self._nodes),
            "total_edges": len(self._edges),
            "nodes_by_layer": dict(sorted(by_layer.items())),
            "nodes_by_kind": dict(sorted(by_kind.items())),
            "edges_by_relation": dict(sorted(by_relation.items())),
            "reserved_forbid_use_count": reserved_count,
            "background_fact_only_count": background_only_count,
            "open_canon_count": open_canon_count,
            "external_candidate_count": external_candidate_count,
            "atomic_fact_count": by_kind.get("atomic_fact", 0),
        }
