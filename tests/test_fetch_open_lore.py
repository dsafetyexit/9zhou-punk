"""Safety and cleaning tests for scripts/fetch_open_lore.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from fetch_open_lore import assert_allowed_title, clean_wikitext


class FetchOpenLoreTests(unittest.TestCase):
    def test_blocks_restricted_seven_founders_namespace(self) -> None:
        with self.assertRaises(ValueError):
            assert_allowed_title("原文:基础设定/种族")
        with self.assertRaises(ValueError):
            assert_allowed_title("原文：基础设定/版权声明")
        # Non-restricted community pages pass
        assert_allowed_title("年表-端朝")
        assert_allowed_title("九州 (虚构世界)")

    def test_clean_wikitext_strips_transclusions_and_preserves_prose_after_self_closing_ref(self) -> None:
        raw = (
            "{{基础设定折叠引用|秘术|天文/秘术|show}}\n"
            "第一段说明。<ref name=\"a\"/>\n"
            "==十二主星秘术==\n"
            "正文不应被自闭合ref吞掉。<ref name=\"a\">{{书刊引用|九州幻想-四年|P93}}</ref>\n"
            "[[Category:秘术]]"
        )
        cleaned = clean_wikitext(raw)
        self.assertNotIn("基础设定折叠引用", cleaned)
        self.assertNotIn("九州幻想-四年", cleaned)
        self.assertNotIn("Category", cleaned)
        self.assertIn("第一段说明。", cleaned)
        self.assertIn("## 十二主星秘术", cleaned)
        self.assertIn("正文不应被自闭合ref吞掉。", cleaned)


if __name__ == "__main__":
    unittest.main()
