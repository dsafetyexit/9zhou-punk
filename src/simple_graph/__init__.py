"""simple_graph: Lightweight canon-conflict and compliance graph for 9zhou-punk."""

from .checker import check_draft, format_report_markdown
from .chunker import chunk_text, parse_frontmatter, read_document
from .extractor import (
    extract_from_chunks,
    ingest_community_corpus,
    ingest_external_directory,
    shingle_hashes,
)
from .graph_store import WorldGraph
from .schema import (
    CANONICAL_ERA_PHASES,
    ERA_PHASE_ORDER,
    CheckReport,
    Chunk,
    ConflictIssue,
    Edge,
    Node,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "CANONICAL_ERA_PHASES",
    "ERA_PHASE_ORDER",
    "CheckReport",
    "Chunk",
    "ConflictIssue",
    "Edge",
    "Node",
    "WorldGraph",
    "check_draft",
    "chunk_text",
    "extract_from_chunks",
    "format_report_markdown",
    "ingest_community_corpus",
    "ingest_external_directory",
    "parse_frontmatter",
    "read_document",
    "shingle_hashes",
]
