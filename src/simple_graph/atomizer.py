"""Sentence-level atomic fact extractor converting local texts into irreversible canon constraints."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

from .graph_store import WorldGraph, validate_non_verbatim_mapping
from .schema import Chunk

_SENTENCE_SPLIT_RE = re.compile(r"[。！？；|\n]+")
_SUBCLAUSE_SPLIT_RE = re.compile(r"[，、]+")
_QUOTED_DIALOGUE_RE = re.compile(r"“[^”\n]*”|「[^」\n]*」|\"[^\"\n]*\"")
_UNCLOSED_QUOTE_RE = re.compile(r"[“”「」\"]")
_SOURCE_NEGATION_RE = re.compile(
    r"(?:从未|未曾|并未|并没有|并非|不可能|倘若|假如|如果|若非|若是|要是|梦中|虚构|"
    r"就要|就会|将要|将会|必会|险些|差点|几乎|恐怕|怕是|免得|以免|宁可|宁愿|岂能|难道|怎会|就这么|"
    r"或者|就该|应该|应当)"
)
_PRE_SUCCESSION_VERB_RE = re.compile(r"(?:传位于|传位给|让位于|禅让给)")
_REIGN_HEADER_RE = re.compile(r"^(?:端[\u4e00-\u9fff]{1,2}|废帝|毅帝)")
_CHRONOLOGY_LINE_PREFIX_RE = re.compile(
    r"^(?:宸极|永靖|兴阜|隆治|景新|同庆|至顺|祺和|瑞临|龙昌|正元|延熙|嘉定|绍统|旻授|咸成|清德|溥宁|永固|未平|\d+\s*月)"
)
_POSSESSIVE_OR_OBJ_PREFIX_RE = re.compile(r"(?:与|和|对|向|为|被|将|替|于|由)$")
_POSSESSIVE_SUFFIX_RE = re.compile(
    r"^(?:[之的](?:母|父|子|女|弟|兄|妹|妻|师|仆|部|兵|手下)|挚爱|所生)"
)
_NON_SUBJECT_CONTINUATION_RE = re.compile(
    r"(?:全部|无数|大军|士兵|骑兵|军士|百姓|众人|他们|听着|看着|望着|看见|明白|想起|以为)"
)
_INTERVENING_KINSHIP_SUBJECT_RE = re.compile(
    r"(?:父亲|母亲|祖父|祖母|叔父|师父|兄长|部下|将士|手下)"
)
_MACRO_RACE_FACTION_IDS = frozenset(
    {"fac_renzu", "fac_yuzu", "fac_meizu", "fac_kuafu", "fac_heluo", "fac_jiaozu"}
)

_EXTRACTION_SPECS: tuple[tuple[str, re.Pattern[str], str, tuple[str, ...], frozenset[str]], ...] = (
    (
        "reigned",
        re.compile(r"(?:称帝|继位|(?<!初)登基(?!大典|之时|之初)|自立为帝|定都天启)"),
        "{subject}曾称帝/继位定都",
        (r"(?:从未|未曾|并未)(?:称帝|继位|登基|定都天启)",),
        frozenset({"character"}),
    ),
    (
        "abdicated",
        re.compile(r"(?:弃位|传位于|传位给|禅让|让位于)"),
        "{subject}曾弃位/传位禅让",
        (
            r"(?:从未|未曾|并未)(?:弃位|传位|禅让)",
            r"终生为帝|稳坐皇位|一统至老",
            r"传位(?:给|于)?(?:硕风|穆如|南枯)",
        ),
        frozenset({"character"}),
    ),
    (
        "died_or_assassinated",
        re.compile(r"(?:病逝|遇刺|被杀|遇弑|战死|殉国|中流矢而崩|崩逝|逝世|刺杀)"),
        "{subject}既定结局为亡故/遇害",
        (
            r"(?:从未|未曾|并未)(?:病逝|遇刺|被杀|遇弑|崩逝|逝世)",
            r"幸免于难|安享晚年|长寿百岁|终老宫中|避过死劫",
        ),
        frozenset({"character"}),
    ),
    (
        "exiled",
        re.compile(r"(?:被流放|遭流放|流放殇州|流放至|流放于|全族流放)"),
        "{subject}曾遭流放",
        (
            r"(?:从未|未曾|并未)(?:被)?流放",
            r"始终留守天启|从未离京|未曾去国",
        ),
        frozenset({"character", "faction"}),
    ),
    (
        "founded_regime",
        re.compile(r"(?:立西端|西端[^，。]{0,6}东端|攻占宛州|建端朝|定鼎东陆)"),
        "{subject}曾立政权/建端",
        (
            r"(?:从未|未曾|并未)(?:立西端|建西端|建端朝)",
            r"归降东端|投降东端|并未分裂",
        ),
        frozenset({"character", "faction"}),
    ),
    (
        "ancestry_identity",
        re.compile(r"(?:半人半魅|魅灵所生|银容(?:之子|所生))"),
        "{subject}具备既定血脉/身份",
        (r"纯血人族|并非魅族|非魅族|非银容所生|南枯明仪亲生",),
        frozenset({"character"}),
    ),
    (
        "paralyzed",
        re.compile(r"(?:瘫痪|中秘术)"),
        "{subject}曾因变故瘫痪/中秘术",
        (r"(?:从未|未曾|并未)(?:瘫痪|中秘术)", r"一生康健无恙"),
        frozenset({"character"}),
    ),
    (
        "massacred_or_purged",
        re.compile(r"(?:屠城|灭族除爵|灭族|夺爵灭族)"),
        "{subject}涉既定屠城/除爵史案",
        (r"(?:从未|未曾|并未)(?:屠城|灭族|除爵)", r"击退鲛军从未屠城|始终保爵"),
        frozenset({"character", "faction", "location"}),
    ),
)


def _make_fact_id(work_id: str, subject_id: str, predicate: str, summary: str) -> str:
    digest = hashlib.sha256(f"{subject_id}|{predicate}|{summary}".encode("utf-8")).hexdigest()[:8]
    return f"af::{work_id}::{subject_id}::{predicate}::{digest}"


def _build_fact_record(
    work_id: str,
    title: str,
    era_phase: str,
    subject_id: str,
    subject_name: str,
    predicate: str,
    summary: str,
    patterns: list[str],
) -> dict[str, Any]:
    short_summary = summary[:48]
    return {
        "fact_id": _make_fact_id(work_id, subject_id, predicate, short_summary),
        "subject_id": subject_id,
        "subject_name": subject_name,
        "predicate": predicate,
        "object_summary": short_summary,
        "era_phase": era_phase,
        "contradiction_patterns": patterns,
        "source_work": title[:80],
    }


def _find_clause_subjects(
    subclause: str, graph: WorldGraph
) -> list[tuple[str, str, str, int]]:
    """Return candidate subject entities (id, name, kind, start) filtering possessives/objects."""
    results: list[tuple[str, str, str, int]] = []
    for _, eid, start, end in graph.find_mentions(subclause):
        node = graph.get_node(eid)
        if node is None or node.kind not in {"character", "faction", "location"}:
            continue
        prefix = subclause[max(0, start - 1) : start]
        suffix = subclause[end : end + 3]
        if prefix and _POSSESSIVE_OR_OBJ_PREFIX_RE.search(prefix):
            continue
        if suffix and _POSSESSIVE_SUFFIX_RE.search(suffix):
            continue
        results.append((node.id, node.name, node.kind, start))
    return results


def atomize_chunks(
    chunks: list[Chunk],
    graph: WorldGraph,
    work_id: str,
    title: str,
    era_phase: str,
) -> list[dict[str, Any]]:
    """Convert prose/chronology chunks into non-verbatim atomic_fact constraint dicts."""
    facts: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    active_reign_subject: tuple[str, str, str] | None = None  # (id, name, kind)

    for chunk in chunks:
        cleaned_chunk_text = _QUOTED_DIALOGUE_RE.sub(" ", chunk.text)
        for raw_sentence in _SENTENCE_SPLIT_RE.split(cleaned_chunk_text):
            sentence = raw_sentence.strip()
            if not sentence:
                continue
            if _UNCLOSED_QUOTE_RE.search(sentence):
                continue
            if sentence.startswith("#"):
                active_reign_subject = None
                continue

            # Update reign header subject on chronology emperor headers (e.g. "端太祖 牧云雄疆")
            is_chronology_line = bool(
                _REIGN_HEADER_RE.match(sentence)
                or _CHRONOLOGY_LINE_PREFIX_RE.match(sentence)
            )
            if _REIGN_HEADER_RE.match(sentence):
                hdr_subjects = [
                    s for s in _find_clause_subjects(sentence, graph) if s[2] == "character"
                ]
                if hdr_subjects:
                    active_reign_subject = hdr_subjects[0][:3]

            # Track grammatical subject across comma-separated subclauses inside one sentence
            sentence_subject: tuple[str, str, str] | None = None
            for sub in _SUBCLAUSE_SPLIT_RE.split(sentence):
                subclause = sub.strip()
                if not subclause:
                    continue

                sub_entities = _find_clause_subjects(subclause, graph)
                succ_pre = _PRE_SUCCESSION_VERB_RE.search(subclause)
                if sub_entities and sub_entities[0][2] in {"character", "faction"}:
                    if succ_pre is None or sub_entities[0][3] < succ_pre.start():
                        sentence_subject = sub_entities[0][:3]
                        if (
                            not is_chronology_line
                            and active_reign_subject is not None
                            and sentence_subject[0] != active_reign_subject[0]
                        ):
                            active_reign_subject = None

                if _SOURCE_NEGATION_RE.search(subclause):
                    continue

                for (
                    predicate,
                    pat,
                    summary_tpl,
                    base_patterns,
                    allowed_kinds,
                ) in _EXTRACTION_SPECS:
                    pmatch = pat.search(subclause)
                    if not pmatch:
                        continue

                    # Prefer subject strictly before the predicate in this subclause
                    succ_match = (
                        _PRE_SUCCESSION_VERB_RE.search(subclause)
                        if predicate == "abdicated"
                        else None
                    )
                    chosen: tuple[str, str, str] | None = None
                    for sid, sname, skind, sstart in sub_entities:
                        if skind not in allowed_kinds:
                            continue
                        if succ_match is not None and sstart >= succ_match.start():
                            continue
                        if sstart <= pmatch.start():
                            between = subclause[sstart + len(sname) : pmatch.start()]
                            if _INTERVENING_KINSHIP_SUBJECT_RE.search(between):
                                continue
                            chosen = (sid, sname, skind)
                            break

                    if chosen is None and sentence_subject is not None:
                        if (
                            sentence_subject[2] in allowed_kinds
                            and not _INTERVENING_KINSHIP_SUBJECT_RE.search(
                                subclause[: pmatch.start()]
                            )
                            and (
                                is_chronology_line
                                or (
                                    len(subclause) <= 22
                                    and not _NON_SUBJECT_CONTINUATION_RE.search(subclause)
                                )
                            )
                        ):
                            chosen = sentence_subject

                    if chosen is None and active_reign_subject is not None:
                        if active_reign_subject[2] in allowed_kinds:
                            chosen = active_reign_subject

                    if chosen is None:
                        continue

                    subj_id, subj_name, _ = chosen
                    if (
                        predicate in {"exiled", "massacred_or_purged"}
                        and subj_id in _MACRO_RACE_FACTION_IDS
                    ):
                        continue
                    summary = summary_tpl.format(subject=subj_name)
                    dedup_key = (subj_id, predicate, summary)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    facts.append(
                        _build_fact_record(
                            work_id=work_id,
                            title=title,
                            era_phase=era_phase,
                            subject_id=subj_id,
                            subject_name=subj_name,
                            predicate=predicate,
                            summary=summary,
                            patterns=list(base_patterns),
                        )
                    )

    validate_non_verbatim_mapping(facts, f"atomic_facts:{work_id}")
    return facts


def llm_atomize_chunks(
    chunks: list[Chunk],
    graph: WorldGraph,
    work_id: str,
    title: str,
    era_phase: str,
    model: str | None = None,
) -> list[dict[str, Any]]:
    """Optional OpenAI-compatible LLM atomizer hook (strictly validated non-verbatim)."""
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    base_url = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    if not api_key or not base_url:
        raise RuntimeError(
            "LLM atomization requires LLM_API_KEY and LLM_BASE_URL environment variables."
        )

    import requests

    known_entities = [
        f"{n.name} ({n.id})"
        for n in graph.nodes()
        if n.kind in {"character", "faction", "location"}
    ][:120]

    extracted: list[dict[str, Any]] = []
    endpoint = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    chosen_model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

    for chunk in chunks:
        prompt = (
            "Extract strictly factual, irreversible atomic constraints from this excerpt as JSON array. "
            "Each item MUST have keys: subject_id, subject_name, predicate, object_summary (<=48 chars), "
            "contradiction_patterns (list of regexes). NEVER include verbatim prose quotes.\n"
            f"Known entities: {', '.join(known_entities)}\n\n"
            f"Text:\n{chunk.text}"
        )
        resp = requests.post(
            endpoint,
            headers=headers,
            json={
                "model": chosen_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
            },
            timeout=30,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        if isinstance(parsed, list):
            for item in parsed:
                if not isinstance(item, dict):
                    continue
                subj_id = str(item.get("subject_id", "")).strip()
                subj_name = str(item.get("subject_name", "")).strip()
                pred = str(item.get("predicate", "canon_fact")).strip()
                summary = str(item.get("object_summary", "")).strip()
                patterns = [str(p) for p in item.get("contradiction_patterns", []) if p]
                if subj_id and subj_name and summary:
                    extracted.append(
                        _build_fact_record(
                            work_id=work_id,
                            title=title,
                            era_phase=era_phase,
                            subject_id=subj_id,
                            subject_name=subj_name,
                            predicate=pred,
                            summary=summary,
                            patterns=patterns,
                        )
                    )

    validate_non_verbatim_mapping(extracted, f"llm_atomic_facts:{work_id}")
    return extracted
