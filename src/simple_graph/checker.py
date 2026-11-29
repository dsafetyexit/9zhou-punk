"""Automated 6-gate canon conflict and copyright compliance checker."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .chunker import chunk_text, read_document
from .extractor import shingle_hashes
from .graph_store import WorldGraph
from .schema import (
    CANONICAL_ERA_PHASES,
    ERA_NAME_DEFAULT,
    REQUIRED_FRONTMATTER_FIELDS,
    VALID_LICENSES,
    CheckReport,
    Chunk,
    ConflictIssue,
    Node,
    parse_year_hint,
    resolve_phase_order,
)

_SENTENCE_SPLIT_RE = re.compile(r"[。！？\n]+")
_ACTIVE_LIVING_ACTION_RE = re.compile(
    r"(?:说道|笑道|喝道|问道|答道|冷笑|叹道|起身|拔剑|下令|亲征|拍案|挥剑|迈步|执笔|大笑)"
)
_HISTORICAL_FRAME_RE = re.compile(
    r"(?:史载|史书|历史记载|秘史|旧档|旧史|古籍|史官|编年|传闻|传说|追忆|先祖|昔年|昔日|当年)"
)
_RETROSPECTIVE_CUE_RE = re.compile(
    r"(?:史载|史书|历史记载|秘史|旧档|旧史|传说|追忆|先祖|开国|昔年|昔日|当年|遗训|古籍|故居|旧址|墓前|灵位|牌位|遗物|遗书|生前|已故|缅怀|追思|废墟|昔时)"
)
_FACTION_GEO_CONTRADICTION_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "天启城地理位置错误",
        re.compile(r"天启城.{0,12}(?:位于|坐落于|建于)(?:瀚州|北陆|西陆|殇州)"),
        "天启城位于东陆中州，不属于瀚州、北陆或西陆。",
    ),
    (
        "瀚州所属大陆错误",
        re.compile(r"瀚州.{0,10}(?:位于|属于|地处)东陆"),
        "瀚州位于北陆，跨天拓海峡与东陆相望。",
    ),
    (
        "瀚州八部构成错误",
        re.compile(
            r"瀚州八部.{0,12}(?:仅有|只有)(?:三|四|五|六|七)部"
            r"|(?:羽族|鲛人|河络).{0,6}列入瀚州八部"
        ),
        "瀚州八部为人族/蛮族游牧八部（硕风、赫兰、龙格、速沁、苦速、丹尧、和术、索达）。",
    ),
)


def _check_frontmatter(
    metadata: dict[str, Any], body: str, draft_path: Path
) -> list[ConflictIssue]:
    issues: list[ConflictIssue] = []
    for field_name in REQUIRED_FRONTMATTER_FIELDS:
        value = metadata.get(field_name)
        if value is None or not str(value).strip():
            issues.append(
                ConflictIssue(
                    code="FRONTMATTER_AND_SCHEMA",
                    severity="error",
                    message=f"YAML Frontmatter 缺少必填字段 `{field_name}`。",
                    rule_or_source=draft_path.name,
                    suggestion=f"请在文档顶部补充 `{field_name}` 字段。",
                )
            )

    era = str(metadata.get("era", "")).strip()
    if era and era != ERA_NAME_DEFAULT:
        issues.append(
            ConflictIssue(
                code="FRONTMATTER_AND_SCHEMA",
                severity="error",
                message=f"当前试水库仅接受 `era: {ERA_NAME_DEFAULT}`，收到 `{era}`。",
                rule_or_source=draft_path.name,
                suggestion=f"请将 `era` 设为 `{ERA_NAME_DEFAULT}`。",
            )
        )

    era_phase = str(metadata.get("era_phase", "")).strip()
    if era_phase and era_phase not in CANONICAL_ERA_PHASES:
        issues.append(
            ConflictIssue(
                code="FRONTMATTER_AND_SCHEMA",
                severity="error",
                message=(
                    f"无效的 `era_phase`: `{era_phase}`，"
                    f"可选值为: {', '.join(CANONICAL_ERA_PHASES)}。"
                ),
                rule_or_source=draft_path.name,
                suggestion="请从规范阶段列表中选择正确的时代阶段。",
            )
        )

    lic = str(metadata.get("license", "")).strip()
    if lic and lic not in VALID_LICENSES:
        issues.append(
            ConflictIssue(
                code="FRONTMATTER_AND_SCHEMA",
                severity="error",
                message=f"内容协议必须为 `CC-BY-NC-SA-4.0`，当前为 `{lic}`。",
                rule_or_source="LICENSE-CONTENT",
                suggestion="请将 `license` 字段修改为 `CC-BY-NC-SA-4.0`。",
            )
        )

    if not body.strip():
        issues.append(
            ConflictIssue(
                code="FRONTMATTER_AND_SCHEMA",
                severity="error",
                message="正文内容为空，无法通过门禁检查。",
                rule_or_source=draft_path.name,
                suggestion="请在 Frontmatter 后编写章节正文。",
            )
        )
    return issues


def _sentence_around(text: str, pos: int) -> str:
    """Return the sentence containing character index pos."""
    left = max(
        text.rfind("。", 0, pos),
        text.rfind("！", 0, pos),
        text.rfind("？", 0, pos),
        text.rfind("\n", 0, pos),
    )
    start = 0 if left < 0 else left + 1
    candidates = [text.find(sep, pos) for sep in ("。", "！", "？", "\n")]
    valid = [c for c in candidates if c >= 0]
    end = min(valid) if valid else len(text)
    return text[start:end]


def _check_indirect_canon_retcons(
    chunks: list[Chunk], graph: WorldGraph
) -> tuple[list[ConflictIssue], set[tuple[str, str]]]:
    """Detect indirect retcons of Layer 0 atomic_facts (even with zero raw texts present)."""
    atomic_nodes = graph.nodes_by_kind("atomic_fact", layer="baseline")
    if not atomic_nodes:
        return [], set()

    facts_by_subject: dict[str, list[Node]] = {}
    event_facts: list[tuple[Node, set[str]]] = []
    for fnode in atomic_nodes:
        subj_id = str(fnode.attributes.get("subject_id", "")).strip()
        if subj_id:
            facts_by_subject.setdefault(subj_id, []).append(fnode)
        subj_node = graph.get_node(subj_id) if subj_id else None
        if subj_node is not None and subj_node.kind == "canonical_event":
            anchors = {
                str(fnode.attributes.get("subject_name", "")),
                subj_node.name,
                *subj_node.aliases,
                *subj_node.attributes.get("locked_keywords", []),
            }
            if "淮安" in subj_node.name:
                anchors.update({"淮安", "鲛军", "哥舒"})
            event_facts.append((fnode, {a for a in anchors if a}))

    issues: list[ConflictIssue] = []
    retconned_pairs: set[tuple[str, str]] = set()
    seen_issue_keys: set[tuple[str, str, str]] = set()

    for chunk in chunks:
        for sentence in _SENTENCE_SPLIT_RE.split(chunk.text):
            sent = sentence.strip()
            if not sent:
                continue

            mentions = graph.find_mentions(sent)
            mentioned_ids = {eid for _, eid, _, _ in mentions}

            candidate_facts: list[tuple[Node, str]] = []
            for eid in sorted(mentioned_ids):
                for fnode in facts_by_subject.get(eid, []):
                    candidate_facts.append((fnode, eid))

            # Fallback match when subject_name appears directly without node alias index
            for fnode in atomic_nodes:
                subj_id = str(fnode.attributes.get("subject_id", "")).strip()
                subj_name = str(fnode.attributes.get("subject_name", "")).strip()
                if subj_id not in mentioned_ids and subj_name and subj_name in sent:
                    candidate_facts.append((fnode, subj_id))

            for fnode, anchors in event_facts:
                if any(anchor in sent for anchor in anchors):
                    candidate_facts.append((fnode, str(fnode.attributes.get("subject_id", ""))))

            for fnode, subj_id in candidate_facts:
                patterns = fnode.attributes.get("contradiction_patterns", [])
                subj_name = str(fnode.attributes.get("subject_name", fnode.name))
                summary = str(fnode.attributes.get("object_summary", ""))
                source_work = str(fnode.attributes.get("source_work", "Layer 0 原子事实"))
                for raw_pat in patterns:
                    if not raw_pat:
                        continue
                    match = re.search(str(raw_pat), sent)
                    if not match:
                        continue
                    dedup = (chunk.chunk_id, fnode.id, match.group(0))
                    if dedup in seen_issue_keys:
                        continue
                    seen_issue_keys.add(dedup)
                    if subj_id:
                        retconned_pairs.add((chunk.chunk_id, subj_id))
                    issues.append(
                        ConflictIssue(
                            code="INDIRECT_CANON_RETCON",
                            severity="error",
                            chunk_id=chunk.chunk_id,
                            entity=subj_name,
                            rule_or_source=f"{source_work} ({fnode.id})",
                            message=(
                                f"检测到间接同人/史实篡改：句子涉嫌改写 `{subj_name}` 的既定原子事实"
                                f"（{summary}），冲突片段 `{match.group(0)}`。"
                            ),
                            suggestion="禁止通过“史载/旧档/传说”等方式改写已发表作品人物经历或既定历史结果。",
                        )
                    )
                    break

    return issues, retconned_pairs


def _check_reserved_entities(
    chunks: list[Chunk],
    graph: WorldGraph,
    era_phase: str,
    strict: bool,
    retconned_pairs: set[tuple[str, str]] | None = None,
) -> list[ConflictIssue]:
    issues: list[ConflictIssue] = []
    seen_forbid: set[tuple[str, str]] = set()
    seen_bg_warn: set[tuple[str, str]] = set()
    seen_candidates: set[tuple[str, str]] = set()
    retcon_set = retconned_pairs or set()
    draft_order = resolve_phase_order(era_phase) or 0.0

    for chunk in chunks:
        for matched_text, entity_id, pos, _ in graph.find_mentions(chunk.text):
            node = graph.get_node(entity_id)
            if node is None or node.layer != "baseline":
                continue
            policy = str(node.attributes.get("policy", "open_canon"))

            if policy == "forbid_use":
                sentence = _sentence_around(chunk.text, pos)
                has_hist_frame = bool(_HISTORICAL_FRAME_RE.search(sentence))
                if (chunk.chunk_id, entity_id) in retcon_set and has_hist_frame:
                    # Already reported cleanly as INDIRECT_CANON_RETCON
                    continue

                allowed_phases = list(node.attributes.get("era_phases", []))
                max_entity_order = max(
                    (resolve_phase_order(p) or 0.0 for p in allowed_phases),
                    default=0.0,
                )
                is_strictly_later_historical = (
                    draft_order > max_entity_order > 0.0
                    and has_hist_frame
                    and not _ACTIVE_LIVING_ACTION_RE.search(sentence)
                )

                dedup_key = (chunk.chunk_id, entity_id)
                if dedup_key in seen_forbid:
                    continue
                seen_forbid.add(dedup_key)
                owner_work = node.attributes.get("owner_work", "已发表原著")
                owner_author = node.attributes.get("owner_author", "原作者")
                if is_strictly_later_historical:
                    issues.append(
                        ConflictIssue(
                            code="RESERVED_HISTORICAL_MENTION",
                            severity="error" if strict else "warning",
                            chunk_id=chunk.chunk_id,
                            entity=matched_text,
                            rule_or_source=f"{owner_work} ({owner_author})",
                            message=(
                                f"在后续时代 `{era_phase}` 中通过历史追述引用保留人物 `{matched_text}`"
                                f"（归属《{owner_work}》/ {owner_author}）。"
                            ),
                            suggestion="虽未改写既定史实，仍建议尽量避开已发表私有角色名；严格模式将拦截。",
                        )
                    )
                else:
                    issues.append(
                        ConflictIssue(
                            code="RESERVED_ENTITY_USE",
                            severity="error",
                            chunk_id=chunk.chunk_id,
                            entity=matched_text,
                            rule_or_source=f"{owner_work} ({owner_author})",
                            message=(
                                f"检测到已发表私有保留实体 `{matched_text}`"
                                f"（归属《{owner_work}》/ {owner_author}，策略 `forbid_use`）。"
                            ),
                            suggestion="请删除该角色并改用原创角色与独立支线，避免与原著角色/剧情碰撞。",
                        )
                    )

            elif node.kind == "external_candidate_entity" or policy == "candidate_review":
                dedup_key = (chunk.chunk_id, node.name)
                if dedup_key in seen_candidates:
                    continue
                seen_candidates.add(dedup_key)
                owner_work = str(node.attributes.get("owner_work", "外部已发表文本"))
                count = int(node.attributes.get("count", 0))
                issues.append(
                    ConflictIssue(
                        code="EXTERNAL_CANDIDATE_COLLISION",
                        severity="error" if strict else "warning",
                        chunk_id=chunk.chunk_id,
                        entity=matched_text,
                        rule_or_source=f"{owner_work} (external_index)",
                        message=(
                            f"检测到本地外部文本自动抽取的高频候选专名 `{matched_text}`"
                            f"（来源《{owner_work}》，频次 {count}）。"
                        ),
                        suggestion=(
                            "该高频专名从本地已发表外部文本中自动抽取出，"
                            "请确认是否为原著次要角色并避开，或移入 reserved_entities.yaml。"
                        ),
                    )
                )

            elif policy == "background_fact_only":
                allowed_phases = list(node.attributes.get("era_phases", []))
                if era_phase and allowed_phases and era_phase not in allowed_phases:
                    sentence = _sentence_around(chunk.text, pos)
                    if _ACTIVE_LIVING_ACTION_RE.search(sentence) and not _RETROSPECTIVE_CUE_RE.search(sentence):
                        dedup_key = (chunk.chunk_id, entity_id)
                        if dedup_key in seen_bg_warn:
                            continue
                        seen_bg_warn.add(dedup_key)
                        issues.append(
                            ConflictIssue(
                                code="RESERVED_ENTITY_USE",
                                severity="error" if strict else "warning",
                                chunk_id=chunk.chunk_id,
                                entity=matched_text,
                                rule_or_source=str(
                                    node.attributes.get("owner_work", "端朝历史公设")
                                ),
                                message=(
                                    f"历史祖辈/初代功臣 `{matched_text}` 仅限于 {', '.join(allowed_phases)} "
                                    f"活跃，当前阶段 `{era_phase}` 疑似描写其现世在场言行。"
                                ),
                                suggestion="若为后世追忆，请加上史载/先祖/遗训等回溯语境，勿使其跨代复活登场。",
                            )
                        )
    return issues


def _check_timeline_anachronisms(
    chunks: list[Chunk], graph: WorldGraph, era_phase: str
) -> list[ConflictIssue]:
    draft_order = resolve_phase_order(era_phase)
    if draft_order is None:
        return []

    issues: list[ConflictIssue] = []
    seen: set[tuple[str, str]] = set()
    event_nodes = graph.nodes_by_kind("canonical_event", layer="baseline")

    for evt in event_nodes:
        forbid_before = float(evt.attributes.get("forbid_before_phase_order", 0))
        if draft_order >= forbid_before:
            continue
        keywords = list(
            dict.fromkeys(
                [evt.name, *evt.aliases, *evt.attributes.get("locked_keywords", [])]
            )
        )
        keywords = [kw for kw in keywords if kw]
        if not keywords:
            continue
        evt_phase = str(evt.attributes.get("era_phase", ""))
        for chunk in chunks:
            for kw in keywords:
                if kw in chunk.text:
                    key = (chunk.chunk_id, evt.id)
                    if key in seen:
                        break
                    seen.add(key)
                    issues.append(
                        ConflictIssue(
                            code="TIMELINE_ANACHRONISM",
                            severity="error",
                            chunk_id=chunk.chunk_id,
                            entity=kw,
                            rule_or_source=evt.name,
                            message=(
                                f"时间线穿越：草稿处于 `{era_phase}`，"
                                f"但出现了仅在后续阶段 `{evt_phase}` 才发生的事件/概念 `{kw}`。"
                            ),
                            suggestion=f"请移除与 `{evt.name}` 相关的未来术语或把故事阶段调整至 `{evt_phase}` 及之后。",
                        )
                    )
                    break
    return issues


def _is_prior_assertion(
    assert_order: float,
    assert_year: int | None,
    draft_order: float,
    draft_year: int | None,
) -> bool:
    if assert_order < draft_order:
        return True
    if (
        assert_order == draft_order
        and assert_year is not None
        and draft_year is not None
        and assert_year < draft_year
    ):
        return True
    return False


def _check_world_state_conflicts(
    chunks: list[Chunk],
    graph: WorldGraph,
    work_id: str,
    era_phase: str,
    year_hint: Any,
) -> list[ConflictIssue]:
    issues: list[ConflictIssue] = []
    draft_order = resolve_phase_order(era_phase) or 0.0
    draft_year = parse_year_hint(year_hint)

    # 1. Layer 0 world_rules contradiction patterns
    for rule in graph.nodes_by_kind("world_rule", layer="baseline"):
        rule_phases = list(rule.attributes.get("era_phases", []))
        if era_phase and rule_phases and era_phase not in rule_phases:
            continue
        patterns = [
            re.compile(pat)
            for pat in rule.attributes.get("contradiction_patterns", [])
            if pat
        ]
        for chunk in chunks:
            for pat in patterns:
                m = pat.search(chunk.text)
                if m:
                    issues.append(
                        ConflictIssue(
                            code="WORLD_STATE_CONFLICT",
                            severity="error",
                            chunk_id=chunk.chunk_id,
                            entity=m.group(0),
                            rule_or_source=rule.name,
                            message=(
                                f"与既定世界规则 `{rule.name}` 冲突："
                                f"正文出现矛盾表述 `{m.group(0)}`。"
                            ),
                            suggestion=f"请遵循基础设定：{rule.attributes.get('summary', '')}",
                        )
                    )
                    break

    # 2. Layer 1 community state locks (dead / destroyed entities)
    assertion_nodes = graph.nodes_by_kind("state_assertion", layer="community")
    prior_locks_by_entity: dict[str, list[Node]] = {}
    for anode in assertion_nodes:
        attrs = anode.attributes
        if str(attrs.get("work_id", "")) == work_id:
            continue
        if _is_prior_assertion(
            float(attrs.get("phase_order", 0)),
            attrs.get("year"),
            draft_order,
            draft_year,
        ):
            eid = str(attrs.get("entity_id", ""))
            prior_locks_by_entity.setdefault(eid, []).append(anode)

    if prior_locks_by_entity:
        seen_state: set[tuple[str, str]] = set()
        for chunk in chunks:
            for matched_text, entity_id, pos, _ in graph.find_mentions(chunk.text):
                locks = prior_locks_by_entity.get(entity_id)
                if not locks:
                    continue
                sentence = _sentence_around(chunk.text, pos)
                if _RETROSPECTIVE_CUE_RE.search(sentence):
                    continue
                lock = locks[0]
                state = str(lock.attributes.get("state", "dead"))
                prior_work = str(lock.attributes.get("work_id", ""))
                prior_phase = str(lock.attributes.get("era_phase", ""))
                key = (chunk.chunk_id, entity_id)
                if key in seen_state:
                    continue
                seen_state.add(key)
                issues.append(
                    ConflictIssue(
                        code="WORLD_STATE_CONFLICT",
                        severity="error",
                        chunk_id=chunk.chunk_id,
                        entity=matched_text,
                        rule_or_source=f"community:{prior_work}",
                        message=(
                            f"社区正典状态锁冲突：实体 `{matched_text}` 已在先期作品 "
                            f"`{prior_work}`（{prior_phase}）中被锁定为 `{state}`，不能在当前阶段继续作为存活/完好实体出场。"
                        ),
                        suggestion="若为回忆/遗物追述，请使用明确追忆语境（如先人、遗物、故址、墓前等）。",
                    )
                )

    return issues


def _check_faction_consistency(
    metadata: dict[str, Any], chunks: list[Chunk], graph: WorldGraph
) -> list[ConflictIssue]:
    issues: list[ConflictIssue] = []

    # Check declared characters/locations in frontmatter against reserved names
    reserved_by_label: dict[str, Node] = {}
    for node in graph.nodes():
        if node.layer == "baseline" and node.attributes.get("policy") in {
            "forbid_use",
            "background_fact_only",
        }:
            reserved_by_label[node.name] = node
            for alias in node.aliases:
                reserved_by_label[alias] = node

    for raw_char in metadata.get("characters") or []:
        cname = str(raw_char).strip()
        if cname in reserved_by_label:
            rnode = reserved_by_label[cname]
            issues.append(
                ConflictIssue(
                    code="FACTION_CONSISTENCY",
                    severity="error",
                    entity=cname,
                    rule_or_source=str(rnode.attributes.get("owner_work", "Layer 0")),
                    message=(
                        f"Frontmatter `characters` 中不得登记保留人物 `{cname}`"
                        f"（策略 `{rnode.attributes.get('policy')}`）。"
                    ),
                    suggestion="请仅在 `characters` 中声明本作品原创角色。",
                )
            )

    for chunk in chunks:
        for rule_name, pattern, advice in _FACTION_GEO_CONTRADICTION_RULES:
            match = pattern.search(chunk.text)
            if match:
                issues.append(
                    ConflictIssue(
                        code="FACTION_CONSISTENCY",
                        severity="error",
                        chunk_id=chunk.chunk_id,
                        entity=match.group(0),
                        rule_or_source=rule_name,
                        message=f"阵营或地理体系冲突（{rule_name}）：`{match.group(0)}`。",
                        suggestion=advice,
                    )
                )
    return issues


def _check_copyright_excerpt_leak(
    body: str, fingerprints_path: Path | None
) -> list[ConflictIssue]:
    if fingerprints_path is None or not fingerprints_path.exists():
        return []
    payload = json.loads(fingerprints_path.read_text(encoding="utf-8"))
    known_hashes = set(payload.get("all_hashes", []))
    if not known_hashes:
        return []

    # Use step=1 on the draft so verbatim copies match regardless of offset alignment
    # against the step=8 fingerprint index.
    draft_hashes = shingle_hashes(
        body,
        window=int(payload.get("window", 24)),
        step=1,
    )
    overlap = draft_hashes & known_hashes
    if len(overlap) >= 3:
        return [
            ConflictIssue(
                code="COPYRIGHT_EXCERPT_LEAK",
                severity="error",
                rule_or_source=fingerprints_path.name,
                message=(
                    f"检测到与本地已发表外部正文存在 {len(overlap)} 处 24 字指纹重合，"
                    "疑似直接复制粘贴第三方受版权保护原文。"
                ),
                suggestion="请删除复制粘贴的原文段落，使用完全原创的文本表达。",
            )
        ]
    return []


def check_draft(
    draft_path: Path,
    graph: WorldGraph,
    fingerprints_path: Path | None = None,
    strict: bool = False,
) -> CheckReport:
    """Run all 6 canon-conflict and copyright-compliance gates on a draft."""
    metadata, body = read_document(draft_path)
    work_id = str(metadata.get("work_id") or draft_path.stem)
    era = str(metadata.get("era") or "")
    era_phase = str(metadata.get("era_phase") or "")
    year_hint = metadata.get("year_hint")

    chunks = chunk_text(body, doc_id=work_id, layer="draft")

    issues: list[ConflictIssue] = []
    issues.extend(_check_frontmatter(metadata, body, draft_path))
    retcon_issues, retconned_pairs = _check_indirect_canon_retcons(chunks, graph)
    issues.extend(retcon_issues)
    issues.extend(
        _check_reserved_entities(
            chunks, graph, era_phase, strict=strict, retconned_pairs=retconned_pairs
        )
    )
    issues.extend(_check_timeline_anachronisms(chunks, graph, era_phase))
    issues.extend(
        _check_world_state_conflicts(chunks, graph, work_id, era_phase, year_hint)
    )
    issues.extend(_check_faction_consistency(metadata, chunks, graph))
    issues.extend(_check_copyright_excerpt_leak(body, fingerprints_path))

    errors_count = sum(1 for i in issues if i.severity == "error")
    warnings_count = sum(1 for i in issues if i.severity == "warning")
    passed = errors_count == 0 and (warnings_count == 0 if strict else True)

    return CheckReport(
        draft_path=str(draft_path),
        work_id=work_id,
        era=era,
        era_phase=era_phase,
        passed=passed,
        errors_count=errors_count,
        warnings_count=warnings_count,
        chunk_count=len(chunks),
        issues=issues,
    )


def format_report_markdown(report: CheckReport) -> str:
    """Format a CheckReport as readable Markdown for CLI and PR gate logs."""
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"## simple-graph Canon Gate: {status}",
        "",
        f"- **Draft**: `{report.draft_path}`",
        f"- **Work ID**: `{report.work_id}` | **Era**: `{report.era or '-'}` / `{report.era_phase or '-'}`",
        f"- **Chunks Scanned**: {report.chunk_count}",
        f"- **Errors**: {report.errors_count} | **Warnings**: {report.warnings_count}",
    ]

    if not report.issues:
        lines.extend(["", "未检测到保留实体碰撞、时间线穿越、世界状态冲突或原文抄录风险。"])
        return "\n".join(lines)

    lines.extend(["", "### Issues", ""])
    for idx, issue in enumerate(report.issues, start=1):
        loc_parts = [p for p in (issue.chunk_id, issue.entity, issue.rule_or_source) if p]
        loc = f" ({' | '.join(loc_parts)})" if loc_parts else ""
        lines.append(
            f"{idx}. **[{issue.severity.upper()}] `{issue.code}`**{loc}: {issue.message}"
        )
        if issue.suggestion:
            lines.append(f"   - 建议：{issue.suggestion}")
    return "\n".join(lines)
