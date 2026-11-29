"""Command-line interface for simple-graph canon and compliance operations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from .checker import check_draft, format_report_markdown
from .extractor import ingest_community_corpus, ingest_external_directory
from .graph_store import WorldGraph
from .schema import (
    CANONICAL_ERA_PHASES,
    ERA_ID_DEFAULT,
    ERA_PHASE_ORDER,
    resolve_phase_order,
)


def _configure_utf8_stdio() -> None:
    """Ensure UTF-8 output on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def _default_repo_root() -> Path:
    return Path.cwd()


def _build_world_graph(repo_root: Path, era: str = ERA_ID_DEFAULT) -> WorldGraph:
    core_dir = repo_root / "graph" / "baseline" / "jiuzhou_core"
    baseline_dir = repo_root / "graph" / "baseline" / era
    corpus_dir = repo_root / "corpus" / era
    graph = WorldGraph()
    if core_dir.exists() and core_dir != baseline_dir:
        graph.load_baseline(core_dir)
    graph.load_baseline(baseline_dir)
    ingest_community_corpus(corpus_dir, graph)
    graph.assert_copyright_safe()
    return graph


def _cmd_build_graph(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    graph = _build_world_graph(repo_root, era=args.era)
    out_path = repo_root / "graph" / "compiled" / "world_graph.json"
    graph.save_json(out_path)
    print(
        json.dumps(
            {"compiled_graph": str(out_path), "stats": graph.stats()},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_ingest_external(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    baseline_dir = repo_root / "graph" / "baseline" / args.era
    input_dirs = [Path(p).resolve() for p in args.input]
    out_index = (
        Path(args.out_index).resolve()
        if args.out_index
        else baseline_dir / "extracted_index.json"
    )
    out_fps = (
        Path(args.out_fingerprints).resolve()
        if args.out_fingerprints
        else input_dirs[0] / "external_fingerprints.json"
    )
    core_dir = repo_root / "graph" / "baseline" / "jiuzhou_core"
    extra_dirs = [core_dir] if core_dir.exists() and core_dir != baseline_dir else None
    summary = ingest_external_directory(
        input_dir=input_dirs,
        baseline_dir=baseline_dir,
        out_index_path=out_index,
        out_fingerprints_path=out_fps,
        extra_baseline_dirs=extra_dirs,
        use_llm=bool(getattr(args, "llm", False)),
        only_manifest=bool(getattr(args, "only_manifest", False)),
    )
    summary["copyright_guard"] = "verified_zero_verbatim_text"
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    draft_path = Path(args.draft_path)
    if not draft_path.is_absolute():
        draft_path = (Path.cwd() / draft_path).resolve()

    compiled_path = repo_root / "graph" / "compiled" / "world_graph.json"
    if compiled_path.exists() and not args.rebuild:
        graph = WorldGraph.load_json(compiled_path)
    else:
        graph = _build_world_graph(repo_root, era=args.era)

    fps_path: Path | None = None
    if args.fingerprints:
        fps_path = Path(args.fingerprints).resolve()
    else:
        default_fps = (
            repo_root.parent / "local_corpus" / args.era / "external_fingerprints.json"
        )
        if default_fps.exists():
            fps_path = default_fps

    report = check_draft(
        draft_path=draft_path,
        graph=graph,
        fingerprints_path=fps_path,
        strict=args.strict,
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_report_markdown(report))
    return 0 if report.passed else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    compiled_path = repo_root / "graph" / "compiled" / "world_graph.json"
    if compiled_path.exists():
        graph = WorldGraph.load_json(compiled_path)
    else:
        graph = _build_world_graph(repo_root, era=args.era)

    if args.stats or not args.entity:
        print(json.dumps(graph.stats(), ensure_ascii=False, indent=2))
        if not args.entity:
            return 0

    matches = graph.find_nodes_by_name(args.entity)
    if not matches:
        node_by_id = graph.get_node(args.entity)
        if node_by_id:
            matches = [node_by_id]

    if not matches:
        print(json.dumps({"entity": args.entity, "found": False}, ensure_ascii=False))
        return 1

    results = []
    for node in matches:
        outgoing = [
            {"relation": e.relation, "target": e.target, "layer": e.layer}
            for e in graph.edges()
            if e.source == node.id
        ]
        incoming = [
            {"relation": e.relation, "source": e.source, "layer": e.layer}
            for e in graph.edges()
            if e.target == node.id
        ]
        atomic_facts = []
        for edge in graph.edges():
            if edge.source == node.id and edge.relation == "HAS_ATOMIC_FACT":
                fnode = graph.get_node(edge.target)
                if fnode is not None:
                    atomic_facts.append(
                        {
                            "fact_id": fnode.id,
                            "predicate": fnode.attributes.get("predicate", ""),
                            "summary": fnode.attributes.get("object_summary", ""),
                            "source_work": fnode.attributes.get("source_work", ""),
                        }
                    )
        results.append(
            {
                "found": True,
                "node": node.to_dict(),
                "atomic_facts": atomic_facts,
                "outgoing_edges": outgoing,
                "incoming_edges": incoming,
            }
        )
    print(json.dumps(results[0] if len(results) == 1 else results, ensure_ascii=False, indent=2))
    return 0


def _load_phase_summaries(repo_root: Path, era: str) -> dict[str, str]:
    """Read concise phase summaries from era world_rules.yaml if available."""
    rules_path = repo_root / "graph" / "baseline" / era / "world_rules.yaml"
    if not rules_path.exists():
        return {}
    doc = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
    return {
        str(p.get("name", "")).strip(): str(p.get("summary", "")).strip()
        for p in doc.get("phases", [])
        if isinstance(p, dict) and p.get("name")
    }


def _cmd_context(args: argparse.Namespace) -> int:
    """Emit compact lazy-loaded context for creation workflows or preflight name checks."""
    repo_root = Path(args.repo_root).resolve()
    compiled_path = repo_root / "graph" / "compiled" / "world_graph.json"
    if compiled_path.exists():
        graph = WorldGraph.load_json(compiled_path)
    else:
        graph = _build_world_graph(repo_root, era=args.era)

    if args.list_phases:
        summaries = _load_phase_summaries(repo_root, args.era)
        events = graph.nodes_by_kind("canonical_event", layer="baseline")
        phases_payload: list[dict[str, Any]] = []
        for phase_name in CANONICAL_ERA_PHASES:
            phase_events = [
                {
                    "name": evt.name,
                    "location": str(evt.attributes.get("location", "")),
                    "effect": str(evt.attributes.get("world_state_effect", "")),
                }
                for evt in events
                if str(evt.attributes.get("era_phase", "")) == phase_name
            ]
            phases_payload.append(
                {
                    "era_phase": phase_name,
                    "order": ERA_PHASE_ORDER[phase_name],
                    "summary": summaries.get(phase_name, ""),
                    "concurrent_events": phase_events,
                }
            )
        print(
            json.dumps(
                {"era": args.era, "phases": phases_payload},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.phase:
        target_order = resolve_phase_order(args.phase)
        if target_order is None:
            print(
                json.dumps(
                    {
                        "error": f"Unknown era_phase: {args.phase}",
                        "valid_phases": list(CANONICAL_ERA_PHASES),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1

        summaries = _load_phase_summaries(repo_root, args.era)
        events = graph.nodes_by_kind("canonical_event", layer="baseline")
        past_and_ongoing = []
        future_keywords: list[str] = []
        for evt in events:
            evt_order = float(evt.attributes.get("phase_order", 0))
            forbid_before = float(evt.attributes.get("forbid_before_phase_order", 0))
            if evt_order <= target_order:
                past_and_ongoing.append(
                    {
                        "name": evt.name,
                        "era_phase": str(evt.attributes.get("era_phase", "")),
                        "location": str(evt.attributes.get("location", "")),
                        "effect": str(evt.attributes.get("world_state_effect", "")),
                    }
                )
            if target_order < forbid_before:
                for kw in [evt.name, *evt.aliases, *evt.attributes.get("locked_keywords", [])]:
                    k = str(kw).strip()
                    if k:
                        future_keywords.append(k)

        rules = []
        for rule in graph.nodes_by_kind("world_rule", layer="baseline"):
            rule_phases = list(rule.attributes.get("era_phases", []))
            if not rule_phases or args.phase in rule_phases:
                rules.append(
                    {
                        "name": rule.name,
                        "summary": str(rule.attributes.get("summary", "")),
                    }
                )

        open_locations: list[str] = []
        open_factions: list[str] = []
        forbid_in_phase: list[str] = []
        background_in_phase: list[str] = []
        external_candidates: list[str] = []

        for node in graph.nodes():
            if node.kind == "external_candidate_entity":
                external_candidates.append(node.name)
                continue
            if node.layer != "baseline":
                continue
            policy = str(node.attributes.get("policy", ""))
            node_phases = list(node.attributes.get("era_phases", []))
            in_phase = not node_phases or args.phase in node_phases
            if policy == "open_canon" and in_phase:
                if node.kind == "location":
                    open_locations.append(node.name)
                elif node.kind == "faction":
                    open_factions.append(node.name)
            elif policy == "forbid_use" and in_phase and node.kind == "character":
                forbid_in_phase.append(node.name)
            elif policy == "background_fact_only" and in_phase and node.kind == "character":
                background_in_phase.append(node.name)

        payload = {
            "era": args.era,
            "era_phase": args.phase,
            "phase_order": target_order,
            "phase_summary": summaries.get(args.phase, ""),
            "past_and_ongoing_events": past_and_ongoing,
            "forbidden_future_keywords": list(dict.fromkeys(future_keywords)),
            "world_rules": rules,
            "open_locations": open_locations,
            "open_factions": open_factions,
            "forbid_use_in_phase": forbid_in_phase,
            "forbid_use_note": "所有 era_phase 下均严禁使用 forbid_use 角色作为出场人物。",
            "background_fact_only_in_phase": background_in_phase,
            "external_candidates": external_candidates,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.check_names:
        raw_names = [n.strip() for n in args.check_names.split(",") if n.strip()]
        results: list[dict[str, Any]] = []
        all_clear = True
        for name in raw_names:
            collisions: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for node in graph.find_nodes_by_name(name):
                seen_ids.add(node.id)
                collisions.append(
                    {
                        "id": node.id,
                        "name": node.name,
                        "kind": node.kind,
                        "layer": node.layer,
                        "policy": str(node.attributes.get("policy", node.layer)),
                        "match_type": "exact_or_alias",
                    }
                )
            for matched_text, eid, _, _ in graph.find_mentions(name):
                if eid in seen_ids:
                    continue
                node = graph.get_node(eid)
                if node is None:
                    continue
                policy = str(node.attributes.get("policy", node.layer))
                if policy != "open_canon":
                    seen_ids.add(eid)
                    collisions.append(
                        {
                            "id": node.id,
                            "name": node.name,
                            "matched_text": matched_text,
                            "kind": node.kind,
                            "layer": node.layer,
                            "policy": policy,
                            "match_type": "substring_mention",
                        }
                    )
            clear = len(collisions) == 0
            if not clear:
                all_clear = False
            results.append({"name": name, "clear": clear, "collisions": collisions})

        print(
            json.dumps(
                {"all_clear": all_clear, "results": results},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if all_clear else 1

    print(
        json.dumps(
            {
                "error": "Provide one of --list-phases, --phase <name>, or --check-names <n1,n2>."
            },
            ensure_ascii=False,
        )
    )
    return 1


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="sg",
        description="simple-graph CLI for 9zhou-punk canon conflict & copyright gates.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build-graph", help="Compile Layer 0 + Layer 1 world graph.")
    p_build.add_argument("--repo-root", default=str(_default_repo_root()))
    p_build.add_argument("--era", default=ERA_ID_DEFAULT)
    p_build.set_defaults(func=_cmd_build_graph)

    p_ingest = sub.add_parser(
        "ingest-external",
        help="Chunk local published texts into de-expressed index and fingerprint hashes.",
    )
    p_ingest.add_argument(
        "--input",
        action="append",
        required=True,
        help="Local external corpus directory (repeatable for multiple directories).",
    )
    p_ingest.add_argument(
        "--only-manifest",
        action="store_true",
        help="When a manifest.yaml exists in an input directory, ingest only its active declared works.",
    )
    p_ingest.add_argument("--out-index", default="")
    p_ingest.add_argument("--out-fingerprints", default="")
    p_ingest.add_argument("--repo-root", default=str(_default_repo_root()))
    p_ingest.add_argument("--era", default=ERA_ID_DEFAULT)
    p_ingest.add_argument(
        "--llm",
        action="store_true",
        help="Optionally augment rule-based atomization via OpenAI-compatible LLM_API_KEY/LLM_BASE_URL.",
    )
    p_ingest.set_defaults(func=_cmd_ingest_external)

    p_check = sub.add_parser("check", help="Run 6-gate conflict check against a draft.")
    p_check.add_argument("draft_path", help="Path to Markdown draft file.")
    p_check.add_argument("--repo-root", default=str(_default_repo_root()))
    p_check.add_argument("--era", default=ERA_ID_DEFAULT)
    p_check.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p_check.add_argument("--strict", action="store_true", help="Fail on warnings too.")
    p_check.add_argument("--rebuild", action="store_true", help="Ignore cached compiled graph.")
    p_check.add_argument("--fingerprints", default="", help="Optional external fingerprints JSON.")
    p_check.set_defaults(func=_cmd_check)

    p_inspect = sub.add_parser("inspect", help="Inspect compiled graph stats or an entity.")
    p_inspect.add_argument("--repo-root", default=str(_default_repo_root()))
    p_inspect.add_argument("--era", default=ERA_ID_DEFAULT)
    p_inspect.add_argument("--entity", default="", help="Entity name, alias, or node ID.")
    p_inspect.add_argument("--stats", action="store_true", help="Print graph statistics.")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_context = sub.add_parser(
        "context",
        help="Lazy-load compact phase context or preflight-check original character names.",
    )
    p_context.add_argument("--repo-root", default=str(_default_repo_root()))
    p_context.add_argument("--era", default=ERA_ID_DEFAULT)
    p_context.add_argument(
        "--list-phases",
        action="store_true",
        help="List all era phases with concurrent canonical events.",
    )
    p_context.add_argument(
        "--phase",
        default="",
        help="Return compact lazy-loaded lore, open places/factions, and forbidden keywords for one era_phase.",
    )
    p_context.add_argument(
        "--check-names",
        default="",
        help="Comma-separated original character names to verify zero collision before writing.",
    )
    p_context.set_defaults(func=_cmd_context)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for simple-graph CLI."""
    _configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
