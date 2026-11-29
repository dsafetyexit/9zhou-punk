"""Document reader, YAML frontmatter parser, and structural text chunker."""

from __future__ import annotations

import html
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import yaml

from .schema import Chunk

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---(?:\n|$)", re.DOTALL)
_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s+.+|第[零一二三四五六七八九十百千万0-9]+[章节卷回](?:[：:\s].*)?)$"
)
_SENTENCE_BOUNDARY_CHARS = frozenset({"。", "！", "？", "；", "\n", ".", "!", "?"})
_BLOCK_HTML_RE = re.compile(r"</?(?:p|div|h[1-6]|li|br|tr|section|article)\b[^>]*>", re.I)
_STYLE_SCRIPT_RE = re.compile(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def normalize_newlines(text: str) -> str:
    """Normalize CRLF/CR line endings and strip leading UTF-8 BOM."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    """Extract leading YAML frontmatter if present and return (metadata, body)."""
    normalized = normalize_newlines(raw_text)
    match = _FRONTMATTER_RE.match(normalized)
    if not match:
        return {}, normalized

    loaded = yaml.safe_load(match.group(1))
    if loaded is None:
        metadata: dict[str, Any] = {}
    elif isinstance(loaded, dict):
        metadata = loaded
    else:
        raise ValueError("YAML frontmatter must decode to a mapping/object.")
    body = normalized[match.end() :]
    return metadata, body


def _read_text_file(path: Path) -> str:
    """Read plain text using UTF-8 with gb18030 fallback."""
    raw_bytes = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return normalize_newlines(raw_bytes.decode(encoding))
        except UnicodeDecodeError:
            continue
    return normalize_newlines(raw_bytes.decode("utf-8", errors="replace"))


def _read_pdf_file(path: Path) -> str:
    """Extract text from a PDF using pymupdf or pypdf."""
    try:
        import pymupdf  # type: ignore

        pages: list[str] = []
        with pymupdf.open(str(path)) as doc:
            for page in doc:
                pages.append(page.get_text("text"))
        return normalize_newlines("\n\n".join(pages))
    except ImportError:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return normalize_newlines("\n\n".join(pages))


def _html_to_text(raw_html: str) -> str:
    """Strip HTML/XHTML tags cleanly into plain paragraphs."""
    cleaned = _STYLE_SCRIPT_RE.sub("", raw_html)
    cleaned = _BLOCK_HTML_RE.sub("\n", cleaned)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return normalize_newlines(cleaned).strip()


def _epub_spine_paths(zf: zipfile.ZipFile) -> list[str]:
    """Resolve reading-order XHTML paths inside an EPUB archive."""
    names = set(zf.namelist())
    opf_path: str | None = None
    if "META-INF/container.xml" in names:
        container_xml = ET.fromstring(zf.read("META-INF/container.xml"))
        for elem in container_xml.iter():
            if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                opf_path = elem.attrib["full-path"]
                break

    if opf_path and opf_path in names:
        opf_dir = posixpath.dirname(opf_path)
        opf_xml = ET.fromstring(zf.read(opf_path))
        manifest: dict[str, str] = {}
        spine_ids: list[str] = []
        for elem in opf_xml.iter():
            if elem.tag.endswith("item") and "id" in elem.attrib and "href" in elem.attrib:
                href = elem.attrib["href"]
                full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
                manifest[elem.attrib["id"]] = full
            elif elem.tag.endswith("itemref") and "idref" in elem.attrib:
                spine_ids.append(elem.attrib["idref"])
        ordered = [manifest[item_id] for item_id in spine_ids if manifest.get(item_id) in names]
        if ordered:
            return ordered

    return sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))


def _read_epub_file(path: Path) -> str:
    """Extract text from an EPUB archive in spine order."""
    parts: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        for entry in _epub_spine_paths(zf):
            raw = zf.read(entry).decode("utf-8", errors="replace")
            extracted = _html_to_text(raw)
            if extracted:
                parts.append(extracted)
    return normalize_newlines("\n\n".join(parts))


def read_document(path: Path) -> tuple[dict[str, Any], str]:
    """Read a Markdown, TXT, PDF, or EPUB file and return (metadata, body_text)."""
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        return parse_frontmatter(_read_text_file(path))
    if suffix == ".txt":
        return parse_frontmatter(_read_text_file(path))
    if suffix == ".pdf":
        return {}, _read_pdf_file(path)
    if suffix == ".epub":
        return {}, _read_epub_file(path)
    raise ValueError(f"Unsupported document extension '{path.suffix}' for {path}")


def _split_sections(text: str) -> list[tuple[str, int, int]]:
    """Split normalized text into (heading, start_offset, end_offset) spans."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return []

    sections: list[tuple[str, int, int]] = []
    current_heading = ""
    section_start = 0
    offset = 0

    for line in lines:
        stripped = line.rstrip("\n").strip()
        if _HEADING_RE.match(stripped):
            if offset > section_start and text[section_start:offset].strip():
                sections.append((current_heading, section_start, offset))
            current_heading = stripped
            section_start = offset
        offset += len(line)

    if len(text) > section_start and text[section_start:].strip():
        sections.append((current_heading, section_start, len(text)))
    return sections


def _find_split_end(text: str, start: int, hard_end: int) -> int:
    """Prefer splitting on a sentence or newline boundary inside the tail half."""
    min_split = start + max(1, (hard_end - start) // 2)
    for idx in range(hard_end - 1, min_split - 1, -1):
        if text[idx] in _SENTENCE_BOUNDARY_CHARS:
            return idx + 1
    return hard_end


def _snap_overlap_start(text: str, prev_start: int, raw_next: int) -> int:
    """Align overlap start forward to a clean character after a boundary when possible."""
    if raw_next <= prev_start:
        return prev_start + 1
    search_limit = min(len(text), raw_next + 40)
    for idx in range(raw_next, search_limit):
        if text[idx] in _SENTENCE_BOUNDARY_CHARS and idx + 1 < len(text):
            return idx + 1
    return raw_next


def chunk_text(
    text: str,
    doc_id: str,
    layer: str,
    max_chars: int = 800,
    overlap_chars: int = 120,
) -> list[Chunk]:
    """Split document text into deterministic chunks with accurate character offsets."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars")

    normalized = normalize_newlines(text)
    if not normalized.strip():
        return []

    sections = _split_sections(normalized)
    if not sections:
        sections = [("", 0, len(normalized))]

    chunks: list[Chunk] = []
    seq = 1
    for heading, sec_start, sec_end in sections:
        cursor = sec_start
        while cursor < sec_end:
            while cursor < sec_end and normalized[cursor] in {"\n", " ", "\t"}:
                cursor += 1
            if cursor >= sec_end:
                break

            hard_end = min(cursor + max_chars, sec_end)
            if hard_end < sec_end:
                chunk_end = _find_split_end(normalized, cursor, hard_end)
            else:
                chunk_end = sec_end

            slice_text = normalized[cursor:chunk_end]
            if slice_text.strip():
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc_id}::c{seq:04d}",
                        doc_id=doc_id,
                        layer=layer,
                        heading=heading,
                        seq=seq,
                        char_start=cursor,
                        char_end=chunk_end,
                        text=slice_text,
                    )
                )
                seq += 1

            if chunk_end >= sec_end:
                break

            raw_next = max(cursor + 1, chunk_end - overlap_chars)
            next_cursor = _snap_overlap_start(normalized, cursor, raw_next)
            cursor = next_cursor if next_cursor < sec_end else chunk_end

    return chunks
