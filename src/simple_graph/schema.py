"""Data schemas and domain constants for simple_graph."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

ERA_ID_DEFAULT = "duan"
ERA_NAME_DEFAULT = "端朝"

ERA_PHASE_ORDER: dict[str, float] = {
    "端初": 1.0,
    "端中": 2.0,
    "端中后期": 2.5,
    "端末": 3.0,
    "东西端分裂期": 4.0,
}

CANONICAL_ERA_PHASES: tuple[str, ...] = tuple(ERA_PHASE_ORDER.keys())

REQUIRED_FRONTMATTER_FIELDS: tuple[str, ...] = (
    "work_id",
    "title",
    "author",
    "era",
    "era_phase",
    "license",
    "ai_disclosure",
)

VALID_LICENSES: frozenset[str] = frozenset({"CC-BY-NC-SA-4.0"})

FORBIDDEN_BASELINE_KEYS: frozenset[str] = frozenset(
    {"raw_text", "excerpt", "chunk_text", "content"}
)

MAX_BASELINE_STRING_LEN = 160

_CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_CHINESE_UNITS = {"十": 10, "百": 100, "千": 1000}


def parse_chinese_or_arabic_int(raw: str) -> int | None:
    """Parse a positive integer from Arabic digits or Chinese numerals."""
    if not raw:
        return None
    digit_match = re.search(r"(\d+)", raw)
    if digit_match:
        return int(digit_match.group(1))

    chars = [ch for ch in raw if ch in _CHINESE_DIGITS or ch in _CHINESE_UNITS]
    if not chars:
        return None

    # Positional Chinese numerals like "一四二" -> 142
    if all(ch in _CHINESE_DIGITS for ch in chars):
        value = 0
        for ch in chars:
            value = value * 10 + _CHINESE_DIGITS[ch]
        return value

    # Unit-based Chinese numerals like "一百四十二" -> 142
    total = 0
    current = 0
    for ch in chars:
        if ch in _CHINESE_DIGITS:
            current = _CHINESE_DIGITS[ch]
        else:
            unit = _CHINESE_UNITS[ch]
            if current == 0 and unit == 10:
                current = 1
            total += current * unit
            current = 0
    return total + current


def parse_year_hint(year_hint: Any) -> int | None:
    """Extract a comparable integer year from a year_hint field if present."""
    if year_hint is None:
        return None
    if isinstance(year_hint, int) and not isinstance(year_hint, bool):
        return year_hint
    return parse_chinese_or_arabic_int(str(year_hint))


def resolve_phase_order(era_phase: str | None) -> float | None:
    """Return the numeric ordering value for a Duan Dynasty phase."""
    if not era_phase:
        return None
    return ERA_PHASE_ORDER.get(era_phase.strip())


@dataclass(slots=True)
class Chunk:
    """A text segment carved from a document with stable character offsets."""

    chunk_id: str
    doc_id: str
    layer: str
    heading: str
    seq: int
    char_start: int
    char_end: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize chunk metadata and text to a dictionary."""
        return asdict(self)


@dataclass(slots=True)
class Node:
    """A node in the Jiuzhou world graph."""

    id: str
    kind: str
    name: str
    layer: str
    aliases: list[str] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize node to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(slots=True)
class Edge:
    """A directed relationship edge in the Jiuzhou world graph."""

    source: str
    target: str
    relation: str
    layer: str
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize edge to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(slots=True)
class ConflictIssue:
    """A single error or warning reported by the canon conflict gate."""

    code: str
    severity: str  # "error" | "warning"
    message: str
    chunk_id: str = ""
    entity: str = ""
    rule_or_source: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize issue to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(slots=True)
class CheckReport:
    """Aggregated conflict-check result for a submitted draft."""

    draft_path: str
    work_id: str
    era: str
    era_phase: str
    passed: bool
    errors_count: int
    warnings_count: int
    chunk_count: int
    issues: list[ConflictIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to a JSON-friendly dictionary."""
        return {
            "draft_path": self.draft_path,
            "work_id": self.work_id,
            "era": self.era,
            "era_phase": self.era_phase,
            "passed": self.passed,
            "errors_count": self.errors_count,
            "warnings_count": self.warnings_count,
            "chunk_count": self.chunk_count,
            "issues": [issue.to_dict() for issue in self.issues],
        }
