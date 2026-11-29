"""Extract Layer 1 community facts and Layer 0 de-expressed external indexes."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from .atomizer import atomize_chunks, llm_atomize_chunks
from .chunker import chunk_text, read_document
from .graph_store import WorldGraph, validate_non_verbatim_mapping
from .schema import Chunk, Edge, Node, parse_year_hint, resolve_phase_order

_SENTENCE_SPLIT_RE = re.compile(r"[。！？\n]+")
_DEAD_PREDICATE_RE = re.compile(
    r"(?:逝世|战死|身亡|被杀|陨落|遇害|自尽|斩首|阵亡|殉国|死于非命|葬身|气绝)"
)
_DESTROYED_PREDICATE_RE = re.compile(
    r"(?:毁灭|夷平|化为焦土|焚毁|陷落|坍塌|烧毁|倾覆|彻底毁去)"
)
_HYPOTHETICAL_OR_NEGATED_RE = re.compile(
    r"(?:未曾|没有|并未|差点|险些|倘若|假如|若非|哪怕|就算|梦中|传说)"
)
_CANDIDATE_NAME_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})(?:说道|笑道|喝道|问道|叹道|低声道|冷哼|颔首|拱手|拔剑)"
)
_DUAN_CLAN_SURNAMES = (
    "牧云",
    "穆如",
    "硕风",
    "赫兰",
    "南枯",
    "速沁",
    "龙格",
    "和术",
    "丹尧",
    "苦速",
    "索达",
    "哥舒",
    "贺拔",
)
_DUAN_CLAN_NAME_RE = re.compile(
    r"((?:" + "|".join(_DUAN_CLAN_SURNAMES) + r")([\u4e00-\u9fff]{1,2}))"
)
_DUAN_NON_NAME_SUFFIXES = frozenset(
    {
        "皇族",
        "世家",
        "铁骑",
        "大军",
        "兵马",
        "诸部",
        "八部",
        "部落",
        "家族",
        "宗室",
        "先祖",
        "后人",
        "子弟",
        "旧部",
        "军团",
        "血脉",
        "一族",
        "遗孤",
        "余孽",
        "长老",
        "宗亲",
        "皇后",
        "太祖",
        "太子",
        "宗族",
        "旧臣",
        "亲兵",
        "精锐",
        "天下",
        "江山",
        "祖训",
        "盟约",
        "氏",
        "家",
        "部",
        "王",
        "帝",
        "府",
        "军",
        "族",
        "记",
        "录",
        "传",
        "志",
        "篇",
        "卷",
        "骑军",
        "骑兵",
        "兄弟",
        "珠",
    }
)
_DUAN_LEADING_INSTITUTION_CHARS = frozenset(
    "氏家部军府王帝族皇世诸八大兵宗先后子旧血一遗余长同两双"
)
_DUAN_CLAUSE_STOP_CHARS = frozenset(
    "之的与和及在向将被为乃是从对往入出攻守战立亡灭等中内外前后下上"
    "又也都却便已虽即因所以而并跟了着过呢吗吧啊说笑问看听来去坐站拿给让把"
)
_SUPPORTED_EXTERNAL_EXTS = frozenset({".txt", ".md", ".markdown", ".pdf", ".epub"})
_CANDIDATE_STOPWORDS = frozenset(
    {
        "他却",
        "她却",
        "那人",
        "众人",
        "二人",
        "三人",
        "少年",
        "少女",
        "老者",
        "黑衣",
        "侍卫",
        "将军",
        "皇帝",
        "大人",
        "心中",
        "忽然",
        "此时",
        "只见",
        "自己",
        "他们",
        "我们",
        "太祖",
        "元年",
        "改元",
        "病逝",
        "继位",
        "享年",
        "在位",
        "皇子",
        "次子",
        "三子",
        "长子",
        "太后",
        "王妃",
        "皇后",
        "摄政王",
        "大将军",
        "世家",
        "皇族",
        "灭族",
        "除爵",
        "追封",
        "当下",
        "淡淡地",
        "淡然",
        "冷然",
        "默然",
        "轻声",
        "低声",
        "大声",
        "厉声",
        "沉声",
        "柔声",
        "微笑",
        "冷笑",
        "苦笑",
    }
)


def shingle_hashes(text: str, window: int = 24, step: int = 8) -> set[str]:
    """Compute irreversible 24-char sliding-window SHA256 prefixes over normalized text."""
    cleaned = re.sub(r"[\W_]+", "", text)
    if len(cleaned) < window:
        return set()

    hashes: set[str] = set()
    for start in range(0, len(cleaned) - window + 1, step):
        shingle = cleaned[start : start + window]
        hashes.add(hashlib.sha256(shingle.encode("utf-8")).hexdigest()[:16])
    if (len(cleaned) - window) % step != 0:
        tail = cleaned[-window:]
        hashes.add(hashlib.sha256(tail.encode("utf-8")).hexdigest()[:16])
    return hashes


def _detect_sentence_states(
    chunk: Chunk,
    graph: WorldGraph,
    work_id: str,
    era_phase: str,
    year: int | None,
) -> list[dict[str, Any]]:
    """Detect dead/destroyed state assertions bound to entities in the same sentence."""
    assertions: list[dict[str, Any]] = []
    phase_order = resolve_phase_order(era_phase) or 0.0

    for sentence in _SENTENCE_SPLIT_RE.split(chunk.text):
        sent = sentence.strip()
        if not sent:
            continue
        state: str | None = None
        if _DEAD_PREDICATE_RE.search(sent):
            state = "dead"
        elif _DESTROYED_PREDICATE_RE.search(sent):
            state = "destroyed"
        if not state:
            continue
        if _HYPOTHETICAL_OR_NEGATED_RE.search(sent):
            continue

        mentions = graph.find_mentions(sent)
        seen_ids: set[str] = set()
        for matched_text, entity_id, _, _ in mentions:
            node = graph.get_node(entity_id)
            if node is None:
                continue
            if state == "dead" and node.kind != "character":
                continue
            if state == "destroyed" and node.kind not in {"location", "faction"}:
                continue
            if entity_id in seen_ids:
                continue
            seen_ids.add(entity_id)
            assertions.append(
                {
                    "entity_id": entity_id,
                    "entity_name": node.name,
                    "matched_text": matched_text,
                    "state": state,
                    "work_id": work_id,
                    "chunk_id": chunk.chunk_id,
                    "era_phase": era_phase,
                    "phase_order": phase_order,
                    "year": year,
                }
            )
    return assertions


def _ensure_community_entities(
    graph: WorldGraph,
    names: list[Any],
    kind: str,
    work_id: str,
    era_phase: str,
) -> list[str]:
    """Register declared original community entities when not colliding with baseline."""
    registered_ids: list[str] = []
    prefix = "char" if kind == "character" else "loc"
    for raw_name in names or []:
        name = str(raw_name).strip()
        if not name:
            continue
        existing = graph.find_nodes_by_name(name)
        if existing:
            registered_ids.append(existing[0].id)
            continue
        node_id = f"{prefix}::comm::{name}"
        graph.add_node(
            Node(
                id=node_id,
                kind=kind,
                name=name,
                layer="community",
                attributes={
                    "era_phases": [era_phase] if era_phase else [],
                    "introduced_by": work_id,
                },
            )
        )
        registered_ids.append(node_id)
    return registered_ids


def _mask_known_mentions(text: str, graph: WorldGraph) -> str:
    """Replace already-known entity mentions with spaces so candidate extraction skips them."""
    mentions = graph.find_mentions(text)
    if not mentions:
        return text
    chars = list(text)
    for _, _, start, end in mentions:
        for idx in range(start, end):
            chars[idx] = " "
    return "".join(chars)


def _extract_candidate_mentions(chunk_text_str: str, graph: WorldGraph) -> list[str]:
    """Extract dialogue-based and Duan clan-surname character candidates from unmasked spans."""
    masked = _mask_known_mentions(chunk_text_str, graph)
    found: list[str] = []

    for cand in _CANDIDATE_NAME_RE.findall(masked):
        if cand.endswith(("地", "然")):
            continue
        found.append(cand)

    for full_name, given in _DUAN_CLAN_NAME_RE.findall(masked):
        if given in _DUAN_NON_NAME_SUFFIXES:
            continue
        if given[0] in _DUAN_LEADING_INSTITUTION_CHARS:
            continue
        if any(ch in _DUAN_CLAUSE_STOP_CHARS for ch in given):
            continue
        found.append(full_name)
    return found


def extract_from_chunks(
    chunks: list[Chunk],
    graph: WorldGraph,
    metadata: dict[str, Any],
    mode: str,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Extract either community canon facts (Layer 1) or external de-expressed index (Layer 0)."""
    if mode not in {"community", "external_local"}:
        raise ValueError(f"Unsupported extraction mode: {mode}")

    work_id = str(metadata.get("work_id") or (chunks[0].doc_id if chunks else "unknown"))
    title = str(metadata.get("title") or work_id)
    author = str(metadata.get("author") or "")
    era_phase = str(metadata.get("era_phase") or "")
    year = parse_year_hint(metadata.get("year_hint"))

    if mode == "community":
        work_node_id = f"work::{work_id}"
        graph.add_node(
            Node(
                id=work_node_id,
                kind="work",
                name=title,
                layer="community",
                attributes={
                    "work_id": work_id,
                    "author": author,
                    "era": str(metadata.get("era", "")),
                    "era_phase": era_phase,
                    "year": year,
                    "license": str(metadata.get("license", "")),
                },
            )
        )

        char_ids = _ensure_community_entities(
            graph, list(metadata.get("characters") or []), "character", work_id, era_phase
        )
        loc_ids = _ensure_community_entities(
            graph, list(metadata.get("locations") or []), "location", work_id, era_phase
        )
        for cid in char_ids:
            graph.add_edge(
                Edge(
                    source=work_node_id,
                    target=cid,
                    relation="DECLARES_CHARACTER",
                    layer="community",
                )
            )
        for lid in loc_ids:
            graph.add_edge(
                Edge(
                    source=work_node_id,
                    target=lid,
                    relation="DECLARES_LOCATION",
                    layer="community",
                )
            )

        mention_counts: Counter[str] = Counter()
        all_assertions: list[dict[str, Any]] = []
        for chunk in chunks:
            chunk_node_id = f"chunk::{chunk.chunk_id}"
            graph.add_node(
                Node(
                    id=chunk_node_id,
                    kind="chunk",
                    name=chunk.heading or chunk.chunk_id,
                    layer="community",
                    attributes={
                        "doc_id": chunk.doc_id,
                        "seq": chunk.seq,
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                        "era_phase": era_phase,
                    },
                )
            )
            graph.add_edge(
                Edge(
                    source=work_node_id,
                    target=chunk_node_id,
                    relation="HAS_CHUNK",
                    layer="community",
                )
            )

            chunk_entities: set[str] = set()
            for _, entity_id, _, _ in graph.find_mentions(chunk.text):
                mention_counts[entity_id] += 1
                chunk_entities.add(entity_id)

            for entity_id in sorted(chunk_entities):
                graph.add_edge(
                    Edge(
                        source=chunk_node_id,
                        target=entity_id,
                        relation="MENTIONS",
                        layer="community",
                    )
                )

            for assertion in _detect_sentence_states(
                chunk, graph, work_id, era_phase, year
            ):
                all_assertions.append(assertion)
                assert_id = (
                    f"state::{work_id}::{chunk.chunk_id}::"
                    f"{assertion['entity_id']}::{assertion['state']}"
                )
                graph.add_node(
                    Node(
                        id=assert_id,
                        kind="state_assertion",
                        name=f"{assertion['entity_name']}:{assertion['state']}",
                        layer="community",
                        attributes=assertion,
                    )
                )
                graph.add_edge(
                    Edge(
                        source=work_node_id,
                        target=assertion["entity_id"],
                        relation="ASSERTS_STATE",
                        layer="community",
                        attributes=assertion,
                    )
                )

        return {
            "work_id": work_id,
            "chunk_count": len(chunks),
            "mention_counts": dict(mention_counts),
            "state_assertions": all_assertions,
        }

    # mode == "external_local": strictly de-expressed metadata + irreversible hashes
    known_names = {n.name for n in graph.nodes()}
    for n in graph.nodes():
        known_names.update(n.aliases)

    matched_counts: Counter[str] = Counter()
    cooccurrence_counts: Counter[tuple[str, str]] = Counter()
    candidate_counts: Counter[str] = Counter()
    era_signal_counts: Counter[str] = Counter()
    hashes: set[str] = set()

    era_signal_patterns = {
        "端初": re.compile(r"(?:牧云雄疆|穆如天彤|雪炽原|端太祖)"),
        "端中后期": re.compile(r"(?:牧云天翊|穆如明光|风翔云|影若眉)"),
        "端末": re.compile(r"(?:银容之变|邺王之乱|穆如流放|牧云笙|穆如寒江|硕风和叶)"),
        "东西端分裂期": re.compile(r"(?:西端|东端|东西端分裂)"),
    }

    for chunk in chunks:
        chunk_entity_ids = sorted({eid for _, eid, _, _ in graph.find_mentions(chunk.text)})
        for eid in chunk_entity_ids:
            matched_counts[eid] += 1
        for i, eid_a in enumerate(chunk_entity_ids):
            for eid_b in chunk_entity_ids[i + 1 :]:
                cooccurrence_counts[(eid_a, eid_b)] += 1

        for cand in _extract_candidate_mentions(chunk.text, graph):
            if cand not in known_names and cand not in _CANDIDATE_STOPWORDS:
                candidate_counts[cand] += 1

        for phase_name, pat in era_signal_patterns.items():
            hits = len(pat.findall(chunk.text))
            if hits:
                era_signal_counts[phase_name] += hits

        hashes.update(shingle_hashes(chunk.text))

    atomic_facts = atomize_chunks(
        chunks=chunks,
        graph=graph,
        work_id=work_id,
        title=title,
        era_phase=era_phase,
    )
    if use_llm:
        seen_fact_ids = {f["fact_id"] for f in atomic_facts}
        for llm_fact in llm_atomize_chunks(
            chunks=chunks,
            graph=graph,
            work_id=work_id,
            title=title,
            era_phase=era_phase,
        ):
            if llm_fact["fact_id"] not in seen_fact_ids:
                seen_fact_ids.add(llm_fact["fact_id"])
                atomic_facts.append(llm_fact)

    return {
        "work_id": work_id,
        "title": title,
        "author": author,
        "era_phase": era_phase,
        "chunk_count": len(chunks),
        "matched_entity_counts": dict(sorted(matched_counts.items())),
        "cooccurrences": [
            {"source": a, "target": b, "count": count}
            for (a, b), count in sorted(cooccurrence_counts.items())
        ],
        "candidate_entities": [
            {"name": name, "count": count}
            for name, count in sorted(
                candidate_counts.items(), key=lambda x: (-x[1], x[0])
            )
            if count >= 3
        ],
        "era_signals": dict(sorted(era_signal_counts.items())),
        "atomic_facts": atomic_facts,
        "shingle_hashes": sorted(hashes),
    }


def ingest_community_corpus(corpus_dir: Path, graph: WorldGraph) -> dict[str, Any]:
    """Ingest all Markdown stories under corpus_dir into Layer 1 of graph."""
    if not corpus_dir.exists():
        return {"works_ingested": 0, "chunks_ingested": 0, "state_assertions": 0}

    works_count = 0
    chunks_count = 0
    assertions_count = 0

    story_files = sorted(
        p
        for p in corpus_dir.rglob("*.md")
        if p.name.upper() != "README.MD" and not p.name.startswith("_")
    )
    for story_path in story_files:
        metadata, body = read_document(story_path)
        doc_id = str(metadata.get("work_id") or story_path.stem)
        metadata.setdefault("work_id", doc_id)
        chunks = chunk_text(body, doc_id=doc_id, layer="community")
        result = extract_from_chunks(chunks, graph, metadata, mode="community")
        works_count += 1
        chunks_count += result["chunk_count"]
        assertions_count += len(result["state_assertions"])

    return {
        "works_ingested": works_count,
        "chunks_ingested": chunks_count,
        "state_assertions": assertions_count,
    }


_SKIP_MANIFEST_STATUSES = frozenset({"deferred", "excluded", "skipped"})


def _load_external_manifest_entries(input_dir: Path) -> list[dict[str, Any]]:
    """Load ordered work entries from optional manifest.yaml."""
    manifest_path = input_dir / "manifest.yaml"
    if not manifest_path.exists():
        return []
    doc = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    return [dict(entry) for entry in doc.get("works", []) if isinstance(entry, dict)]


def _load_external_manifest(input_dir: Path) -> dict[str, dict[str, Any]]:
    """Load optional manifest.yaml mapping relative paths or stems to work metadata."""
    mapping: dict[str, dict[str, Any]] = {}
    for entry in _load_external_manifest_entries(input_dir):
        local_path = str(entry.get("local_path") or "").strip()
        if local_path:
            norm_rel = Path(local_path).as_posix().lower()
            mapping[f"rel::{norm_rel}"] = entry
        stem = Path(
            str(entry.get("expected_filename") or local_path or entry.get("work_id", ""))
        ).stem
        if stem:
            mapping[f"stem::{stem.lower()}"] = entry
    return mapping


def _resolve_manifest_work_file(dir_path: Path, entry: dict[str, Any]) -> Path:
    """Resolve an active manifest entry to a concrete local file under dir_path."""
    local_path = str(entry.get("local_path") or "").strip()
    if local_path:
        candidate = (dir_path / local_path).resolve()
        if not candidate.is_file():
            raise FileNotFoundError(
                f"Manifest local_path not found for {entry.get('work_id')}: {candidate}"
            )
        return candidate

    expected = str(entry.get("expected_filename") or "").strip()
    if expected:
        direct = (dir_path / expected).resolve()
        if direct.is_file():
            return direct
        expected_stem = Path(expected).stem.lower()
        for p in sorted(dir_path.rglob("*")):
            if (
                p.is_file()
                and p.suffix.lower() in _SUPPORTED_EXTERNAL_EXTS
                and p.stem.lower() == expected_stem
            ):
                return p.resolve()

    raise FileNotFoundError(
        f"Manifest entry {entry.get('work_id')} has no matching local file in {dir_path}"
    )


def _collect_external_files(
    input_dirs: list[Path],
    only_manifest: bool = False,
) -> list[tuple[Path, dict[str, Any]]]:
    """Collect deduplicated (file_path, manifest_meta) pairs across one or more directories."""
    collected: list[tuple[Path, dict[str, Any]]] = []
    seen_paths: set[Path] = set()

    for dir_path in input_dirs:
        if not dir_path.exists():
            raise FileNotFoundError(f"Input directory does not exist: {dir_path}")

        manifest_entries = _load_external_manifest_entries(dir_path)
        if only_manifest and manifest_entries:
            for entry in manifest_entries:
                status = str(entry.get("status") or "").strip().lower()
                if status in _SKIP_MANIFEST_STATUSES:
                    continue
                resolved = _resolve_manifest_work_file(dir_path, entry)
                if resolved not in seen_paths:
                    seen_paths.add(resolved)
                    collected.append((resolved, entry))
            continue

        manifest_map = _load_external_manifest(dir_path)
        files = sorted(
            p
            for p in dir_path.rglob("*")
            if p.is_file()
            and p.suffix.lower() in _SUPPORTED_EXTERNAL_EXTS
            and p.name.upper() not in {"README.MD", "SOURCES_AND_LICENSES.MD"}
            and "fingerprints" not in p.name.lower()
        )
        for file_path in files:
            resolved = file_path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            rel_key = f"rel::{file_path.relative_to(dir_path).as_posix().lower()}"
            stem_key = f"stem::{file_path.stem.lower()}"
            manifest_meta = manifest_map.get(rel_key) or manifest_map.get(stem_key) or {}
            collected.append((resolved, manifest_meta))

    return collected


def _load_clean_baseline_dir(graph: WorldGraph, bdir: Path) -> None:
    """Load baseline YAML files from bdir while ignoring any prior extracted_index.json."""
    if (bdir / "extracted_index.json").exists():
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_base = Path(tmpdir)
            for fname in (
                "world_rules.yaml",
                "core_entities.yaml",
                "reserved_entities.yaml",
                "canonical_events.yaml",
            ):
                src = bdir / fname
                if src.exists():
                    shutil.copy2(src, tmp_base / fname)
            graph.load_baseline(tmp_base)
    else:
        graph.load_baseline(bdir)


def ingest_external_directory(
    input_dir: Path | list[Path],
    baseline_dir: Path,
    out_index_path: Path,
    out_fingerprints_path: Path,
    extra_baseline_dirs: list[Path] | None = None,
    use_llm: bool = False,
    only_manifest: bool = False,
) -> dict[str, Any]:
    """Ingest local published works into de-expressed index JSON and irreversible fingerprints."""
    input_dirs = list(input_dir) if isinstance(input_dir, list) else [input_dir]
    if not input_dirs:
        raise ValueError("At least one input directory is required.")

    graph = WorldGraph()
    for extra_dir in extra_baseline_dirs or []:
        if extra_dir.exists():
            _load_clean_baseline_dir(graph, extra_dir)
    _load_clean_baseline_dir(graph, baseline_dir)

    file_specs = _collect_external_files(input_dirs, only_manifest=only_manifest)

    index_works: list[dict[str, Any]] = []
    fingerprints_by_work: dict[str, list[str]] = {}
    all_hashes: set[str] = set()

    for file_path, manifest_meta in file_specs:
        doc_meta, body = read_document(file_path)
        merged_meta = {**manifest_meta, **doc_meta}
        work_id = str(merged_meta.get("work_id") or file_path.stem)
        merged_meta.setdefault("work_id", work_id)

        chunks = chunk_text(body, doc_id=work_id, layer="external_local")
        extracted = extract_from_chunks(
            chunks, graph, merged_meta, mode="external_local", use_llm=use_llm
        )

        # Also hash the continuous body to catch cross-chunk sentence copies
        body_hashes = set(extracted.pop("shingle_hashes")) | shingle_hashes(body)
        fingerprints_by_work[work_id] = sorted(body_hashes)
        all_hashes.update(body_hashes)
        index_works.append(extracted)

    index_payload = {
        "schema_version": 1,
        "era": baseline_dir.name,
        "origin": "external_local",
        "works": index_works,
    }
    validate_non_verbatim_mapping(index_payload, "extracted_index")

    out_index_path.parent.mkdir(parents=True, exist_ok=True)
    out_index_path.write_text(
        json.dumps(index_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    fingerprints_payload = {
        "schema_version": 1,
        "window": 24,
        "step": 8,
        "works": fingerprints_by_work,
        "all_hashes": sorted(all_hashes),
    }
    out_fingerprints_path.parent.mkdir(parents=True, exist_ok=True)
    out_fingerprints_path.write_text(
        json.dumps(fingerprints_payload, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )

    return {
        "files_processed": len(file_specs),
        "total_chunks": sum(w["chunk_count"] for w in index_works),
        "total_atomic_facts": sum(len(w.get("atomic_facts", [])) for w in index_works),
        "total_fingerprints": len(all_hashes),
        "out_index_path": str(out_index_path),
        "out_fingerprints_path": str(out_fingerprints_path),
    }
