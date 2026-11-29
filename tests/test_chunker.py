"""Unit tests for document reading, frontmatter parsing, and text chunking."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from simple_graph.chunker import (
    chunk_text,
    normalize_newlines,
    parse_frontmatter,
    read_document,
)


class ChunkerTests(unittest.TestCase):
    def test_parse_frontmatter_lf_and_crlf(self) -> None:
        raw_crlf = (
            "\ufeff---\r\n"
            "work_id: jp_test_01\r\n"
            "title: 测试篇\r\n"
            "era_phase: 端中\r\n"
            "---\r\n"
            "# 第一章 启程\r\n"
            "天启城外晨雾未散。\r\n"
        )
        meta, body = parse_frontmatter(raw_crlf)
        self.assertEqual(meta["work_id"], "jp_test_01")
        self.assertEqual(meta["title"], "测试篇")
        self.assertNotIn("\r", body)
        self.assertTrue(body.startswith("# 第一章 启程"))

        meta_empty, body_plain = parse_frontmatter("只有正文没有头信息。\n第二行。")
        self.assertEqual(meta_empty, {})
        self.assertIn("只有正文没有头信息。", body_plain)

    def test_chinese_chapter_splitting_and_offsets(self) -> None:
        text = (
            "第一章 初入天启\n"
            + ("天启城的钟声沉稳而悠长，铜匠们在炉火前敲打零件。" * 12)
            + "\n第2节 暗渠机械\n"
            + ("河络工匠在石室里调试水力齿轮，空气中满是机油气息。" * 12)
        )
        normalized = normalize_newlines(text)
        chunks = chunk_text(
            normalized,
            doc_id="doc_offset_test",
            layer="community",
            max_chars=180,
            overlap_chars=30,
        )
        self.assertGreaterEqual(len(chunks), 4)
        self.assertEqual(chunks[0].heading, "第一章 初入天启")
        self.assertTrue(any(c.heading == "第2节 暗渠机械" for c in chunks))

        for idx, chunk in enumerate(chunks, start=1):
            self.assertEqual(chunk.chunk_id, f"doc_offset_test::c{idx:04d}")
            self.assertEqual(normalized[chunk.char_start : chunk.char_end], chunk.text)
            self.assertLessEqual(len(chunk.text), 180)

    def test_read_document_epub(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            epub_path = Path(tmpdir) / "sample.epub"
            container_xml = (
                '<?xml version="1.0"?>'
                '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                "<rootfiles>"
                '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                "</rootfiles></container>"
            )
            opf_xml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                "<manifest>"
                '<item id="ch1" href="chap1.xhtml" media-type="application/xhtml+xml"/>'
                "</manifest>"
                "<spine><itemref idref=\"ch1\"/></spine>"
                "</package>"
            )
            chap_xhtml = (
                '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                "<h1>第一章 铜灯</h1><p>河络铺子里传出齿轮声。</p>"
                "</body></html>"
            )
            with zipfile.ZipFile(epub_path, "w") as zf:
                zf.writestr("META-INF/container.xml", container_xml)
                zf.writestr("OEBPS/content.opf", opf_xml)
                zf.writestr("OEBPS/chap1.xhtml", chap_xhtml)

            meta, body = read_document(epub_path)
            self.assertEqual(meta, {})
            self.assertIn("第一章 铜灯", body)
            self.assertIn("河络铺子里传出齿轮声。", body)


if __name__ == "__main__":
    unittest.main()
