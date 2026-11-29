"""Fetch CC BY-SA Jiuzhou grand-setting and Duan Dynasty open-wiki pages into local_corpus."""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import yaml

DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent.parent / "local_corpus" / "open_wiki"
USER_AGENT = "9zhou-punk-open-lore/0.1 (non-commercial CC-BY-SA research)"

WIKIPEDIA_API = "https://zh.wikipedia.org/w/api.php"
FANDOM_API = "https://jiuzhou.fandom.com/zh/api.php"

JIUZHOU_CORE_WIKIPEDIA_TITLES: tuple[str, ...] = ("九州 (虚构世界)",)
JIUZHOU_CORE_FANDOM_TITLES: tuple[str, ...] = (
    "人族",
    "羽族",
    "河络",
    "夸父",
    "鲛人",
    "魅",
    "中州",
    "宛州",
    "越州",
    "澜州",
    "宁州",
    "殇州",
    "瀚州",
    "云州",
    "雷州",
    "天启",
    "荒墟理论",
    "十二主星",
    "星相学",
    "秘术",
    "天驱",
    "辰月",
    "天罗",
    "年表-九纪元版",
)

DUAN_WIKIPEDIA_TITLES: tuple[str, ...] = ("九州·海上牧云记",)
DUAN_FANDOM_TITLES: tuple[str, ...] = (
    "年表-端朝",
    "牧云氏家族",
    "雪炽原之盟",
    "镇平侯苏氏世家",
    "书刊:海上牧云记",
    "书刊:天光云影-风云会",
    "作品:海上牧云记",
    "作品:海上牧云记-天下未平",
    "作品:天光云影",
    "作品:天光云影-暗羽",
)

_RESTRICTED_PREFIXES = ("原文:", "原文：")
_REF_PAIRED_RE = re.compile(r"<ref\b[^>]*>.*?</ref>", re.I | re.S)
_REF_SELF_RE = re.compile(r"<ref\b[^>]*/\s*>", re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_CATEGORY_RE = re.compile(r"\[\[(?:Category|分类|File|文件|Image|图像):[^\]]+\]\]", re.I)
_WIKILINK_ALIASED_RE = re.compile(r"\[\[[^\]|]+\|([^\]]+)\]\]")
_WIKILINK_PLAIN_RE = re.compile(r"\[\[([^\]]+)\]\]")
_CHART_ASSIGN_RE = re.compile(r"\b[A-Z0-9_]+\s*=\s*([^|}\n]+)")


def assert_allowed_title(title: str) -> None:
    """Reject restricted Seven-Founders verbatim namespace pages (`原文:*`)."""
    cleaned = title.strip()
    if cleaned.startswith(_RESTRICTED_PREFIXES):
        raise ValueError(
            f"Refusing restricted namespace title '{title}': "
            "Seven Founders copyright notice bars verbatim redistribution."
        )


def _sanitize_filename(title: str) -> str:
    """Convert a wiki page title into a Windows-safe filename stem."""
    safe = title.strip()
    for bad, repl in ((":", "_"), ("/", "_"), ("\\", "_"), (" ", "_")):
        safe = safe.replace(bad, repl)
    return re.sub(r'[<>\"|?*]', "_", safe)


def _unwrap_chart_line(line: str) -> str:
    """Extract named members from {{chart|...|KEY = [[Name]]}} lines when present."""
    if "=" not in line:
        return ""
    members: list[str] = []
    for raw_val in _CHART_ASSIGN_RE.findall(line):
        cleaned = _WIKILINK_ALIASED_RE.sub(r"\1", raw_val)
        cleaned = _WIKILINK_PLAIN_RE.sub(r"\1", cleaned).strip()
        if cleaned and cleaned != "...":
            members.append(cleaned)
    if not members:
        return ""
    return "- 谱系人物：" + "、".join(dict.fromkeys(members))


def _unwrap_conflict_blocks(text: str) -> str:
    """Unwrap {{大篇幅设定冲突|v1|v2}} preserving the primary setting text without dropping nested content."""
    marker = "{{大篇幅设定冲突|"
    while marker in text:
        start = text.find(marker)
        depth = 0
        idx = start
        splits: list[int] = []
        end = -1
        while idx < len(text) - 1:
            two = text[idx : idx + 2]
            if two == "{{":
                depth += 1
                idx += 2
                continue
            if two == "}}":
                depth -= 1
                if depth == 0:
                    end = idx + 2
                    break
                idx += 2
                continue
            if depth == 1 and text[idx] == "|":
                splits.append(idx)
            idx += 1
        if end == -1 or not splits:
            break
        first_body = (
            text[splits[0] + 1 : splits[1]]
            if len(splits) >= 2
            else text[splits[0] + 1 : end - 2]
        )
        text = text[:start] + first_body.strip() + text[end:]
    return text


def clean_wikitext(raw: str) -> str:
    """Normalize MediaWiki source into clean Markdown while stripping transclusions."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _COMMENT_RE.sub("", text)
    # Strip self-closing <ref .../> BEFORE paired <ref>...</ref> so self-closing refs cannot eat prose
    text = _REF_SELF_RE.sub("", text)
    text = re.sub(r"<ref\b[^>]*?(?<!/)>.*?</ref>", "", text, flags=re.I | re.S)
    text = text.replace("__TOC__", "").replace("__NOTOC__", "")

    # Strip restricted transclusion templates explicitly first
    text = re.sub(r"\{\{\s*基础设定折叠引用\s*\|[^}]*\}\}", "", text)

    # Unwrap well-known semantic & conflict templates before stripping generic templates
    text = _unwrap_conflict_blocks(text)
    text = re.sub(r"\{\{\s*设定冲突\s*\|([^|{}]+)\|([^{}]+)\}\}", r"\1（或作：\2）", text)
    text = re.sub(r"\{\{\s*原文修正\s*\|[^|{}]*\|([^{}]+)\}\}", r"\1", text)
    text = re.sub(r"\{\{\s*折叠语句\s*\|([^{}]+)\}\}", r"\1", text)
    text = re.sub(
        r"\{\{\s*(?:作品链接|作品引用|作者链接)\s*\|([^|{}]+)(?:\|[^{}]*)?\}\}",
        r"\1",
        text,
    )
    text = re.sub(r"\{\{\s*书刊链接\s*\|[^|{}]+\|([^{}]+)\}\}", r"\1", text)
    text = re.sub(r"\{\{\s*书刊链接\s*\|([^{}]+)\}\}", r"\1", text)
    text = re.sub(r"\{\{\s*书刊引用\s*\|[^}]*\}\}", "", text)
    text = re.sub(r"\{\{\s*Novowiki引用\s*\|[^}]*\}\}", "", text)

    # Convert {{chart|...}} pedigree rows into plain lists before generic template removal
    processed_lines: list[str] = []
    for line in text.split("\n"):
        if re.match(r"^\s*\{\{\s*chart\s*\|", line, re.I):
            converted = _unwrap_chart_line(line)
            if converted:
                processed_lines.append(converted)
        else:
            processed_lines.append(line)
    text = "\n".join(processed_lines)

    # Iteratively strip remaining innermost {{...}} templates (e.g. infoboxes, navboxes)
    innermost_tpl = re.compile(r"\{\{[^{}]*\}\}")
    for _ in range(12):
        new_text = innermost_tpl.sub("", text)
        if new_text == text:
            break
        text = new_text

    # Remove category/file links and resolve standard wikilinks
    text = _CATEGORY_RE.sub("", text)
    text = _WIKILINK_ALIASED_RE.sub(r"\1", text)
    text = _WIKILINK_PLAIN_RE.sub(r"\1", text)

    # Convert simple HTML/poem/formatting tags to Markdown
    text = re.sub(
        r"</?(?:poem|center|small|big|span|div|font)\b[^>]*>", "", text, flags=re.I
    )
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"^====\s*(.*?)\s*====\s*$", r"#### \1", text, flags=re.M)
    text = re.sub(r"^===\s*(.*?)\s*===\s*$", r"### \1", text, flags=re.M)
    text = re.sub(r"^==\s*(.*?)\s*==\s*$", r"## \1", text, flags=re.M)
    text = text.replace("'''", "").replace("''", "")

    # Convert MediaWiki table cells to plain readable lines instead of dropping whole tables
    table_lines: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("{|") or s.startswith("|}") or s.startswith("|-") or s.startswith("!"):
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.lstrip("|").split("||") if c.strip()]
            if cells:
                table_lines.append(" | ".join(cells))
            continue
        table_lines.append(line)
    text = "\n".join(table_lines)

    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _fetch_mediawiki_pages(
    session: requests.Session,
    api_url: str,
    titles: tuple[str, ...],
    source_site: str,
    license_id: str,
    category: str,
) -> list[dict[str, Any]]:
    """Fetch raw revisions via MediaWiki API and return cleaned page records."""
    for t in titles:
        assert_allowed_title(t)

    records: list[dict[str, Any]] = []
    # Fetch in small batches to avoid MediaWiki query size limits
    batch_size = 8
    for idx in range(0, len(titles), batch_size):
        batch = titles[idx : idx + batch_size]
        resp = session.get(
            api_url,
            params={
                "action": "query",
                "prop": "revisions|info",
                "rvprop": "ids|timestamp|content",
                "rvslots": "main",
                "inprop": "url",
                "redirects": "1",
                "titles": "|".join(batch),
                "format": "json",
            },
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()
        pages = data.get("query", {}).get("pages", {})
        for pid_str, page in pages.items():
            title = str(page.get("title", ""))
            assert_allowed_title(title)
            if int(pid_str) < 0 or "missing" in page:
                raise RuntimeError(f"Missing page on {source_site}: {title}")

            rev = (page.get("revisions") or [{}])[0]
            raw_content = rev.get("slots", {}).get("main", {}).get("*", "")
            cleaned = clean_wikitext(raw_content)
            records.append(
                {
                    "category": category,
                    "title": title,
                    "pageid": int(page["pageid"]),
                    "revid": int(rev.get("revid", 0)),
                    "rev_timestamp": str(rev.get("timestamp", "")),
                    "source_site": source_site,
                    "source_url": str(page.get("fullurl", "")),
                    "license": license_id,
                    "body": cleaned,
                }
            )
        time.sleep(0.15)
    return records


def _save_records(records: list[dict[str, Any]], out_root: Path) -> list[dict[str, Any]]:
    """Write fetched open-wiki records as Markdown files plus SOURCES_AND_LICENSES.md."""
    out_root.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_rows: list[dict[str, Any]] = []

    for rec in sorted(records, key=lambda r: (r["category"], r["source_site"], r["title"])):
        subdir = out_root / rec["category"]
        subdir.mkdir(parents=True, exist_ok=True)
        fname = _sanitize_filename(rec["title"]) + ".md"
        file_path = subdir / fname
        work_id = f"openwiki_{rec['category']}_{_sanitize_filename(rec['title'])}"

        fm: dict[str, Any] = {
            "work_id": work_id,
            "title": rec["title"],
            "source_site": rec["source_site"],
            "source_url": rec["source_url"],
            "pageid": rec["pageid"],
            "revid": rec["revid"],
            "rev_timestamp": rec["rev_timestamp"],
            "license": rec["license"],
            "fetched_at": fetched_at,
        }
        if rec["category"] == "duan":
            fm["era"] = "端朝"
            fm["era_phase"] = "端朝全期制度设定"

        fm_yaml = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False)
        content = f"---\n{fm_yaml}---\n\n# {rec['title']}\n\n{rec['body']}\n"
        file_path.write_text(content, encoding="utf-8")

        manifest_rows.append(
            {
                "rel_path": f"{rec['category']}/{fname}",
                "title": rec["title"],
                "source_site": rec["source_site"],
                "source_url": rec["source_url"],
                "revid": rec["revid"],
                "license": rec["license"],
                "chars": len(rec["body"]),
                "bytes": file_path.stat().st_size,
            }
        )

    lines = [
        "# Open-Licensed Jiuzhou & Duan Reference Corpus Attribution",
        "",
        f"- Fetched at: `{fetched_at}`",
        "- Scope: Community-authored `CC BY-SA` reference texts ONLY.",
        "- Excluded by policy: Seven Founders restricted `原文:基础设定/*` namespace and commercial novels.",
        "",
        "| File | Title | Site | License | RevID | Chars | Source URL |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | :--- |",
    ]
    for row in manifest_rows:
        lines.append(
            f"| `{row['rel_path']}` | {row['title']} | {row['source_site']} | "
            f"`{row['license']}` | {row['revid']} | {row['chars']} | {row['source_url']} |"
        )
    (out_root / "SOURCES_AND_LICENSES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest_rows


def collect_open_lore(out_dir: Path) -> list[dict[str, Any]]:
    """Execute full CC BY-SA collection into out_dir."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    records: list[dict[str, Any]] = []
    records.extend(
        _fetch_mediawiki_pages(
            session,
            WIKIPEDIA_API,
            JIUZHOU_CORE_WIKIPEDIA_TITLES,
            source_site="zh.wikipedia.org",
            license_id="CC-BY-SA-4.0",
            category="jiuzhou_core",
        )
    )
    records.extend(
        _fetch_mediawiki_pages(
            session,
            FANDOM_API,
            JIUZHOU_CORE_FANDOM_TITLES,
            source_site="jiuzhou.fandom.com",
            license_id="CC-BY-SA-3.0",
            category="jiuzhou_core",
        )
    )
    records.extend(
        _fetch_mediawiki_pages(
            session,
            WIKIPEDIA_API,
            DUAN_WIKIPEDIA_TITLES,
            source_site="zh.wikipedia.org",
            license_id="CC-BY-SA-4.0",
            category="duan",
        )
    )
    records.extend(
        _fetch_mediawiki_pages(
            session,
            FANDOM_API,
            DUAN_FANDOM_TITLES,
            source_site="jiuzhou.fandom.com",
            license_id="CC-BY-SA-3.0",
            category="duan",
        )
    )
    return _save_records(records, out_dir)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Fetch CC BY-SA Jiuzhou & Duan wiki lore.")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    rows = collect_open_lore(out_dir)
    total_chars = sum(r["chars"] for r in rows)
    print(f"Fetched {len(rows)} CC-BY-SA pages ({total_chars} chars) into {out_dir}")
    for r in rows:
        print(f" - {r['rel_path']} ({r['chars']} chars, {r['license']}, rev={r['revid']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
