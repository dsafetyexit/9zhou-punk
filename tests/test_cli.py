"""End-to-end subprocess tests for scripts/sg.py CLI."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_SCRIPT = REPO_ROOT / "scripts" / "sg.py"


class CliTests(unittest.TestCase):
    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CLI_SCRIPT), *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def test_build_inspect_and_check_sample(self) -> None:
        build_res = self._run_cli("build-graph", "--repo-root", str(REPO_ROOT))
        self.assertEqual(build_res.returncode, 0, msg=build_res.stderr)
        build_json = json.loads(build_res.stdout)
        self.assertGreater(build_json["stats"]["total_nodes"], 0)

        stats_res = self._run_cli("inspect", "--stats", "--repo-root", str(REPO_ROOT))
        self.assertEqual(stats_res.returncode, 0, msg=stats_res.stderr)
        stats_json = json.loads(stats_res.stdout)
        self.assertGreaterEqual(stats_json["reserved_forbid_use_count"], 25)

        entity_res = self._run_cli(
            "inspect", "--entity", "牧云笙", "--repo-root", str(REPO_ROOT)
        )
        self.assertEqual(entity_res.returncode, 0, msg=entity_res.stderr)
        entity_json = json.loads(entity_res.stdout)
        self.assertTrue(entity_json["found"])
        self.assertEqual(entity_json["node"]["attributes"]["policy"], "forbid_use")

        with tempfile.TemporaryDirectory() as tmpdir:
            clean_path = Path(tmpdir) / "clean_sample.md"
            clean_path.write_text(
                "---\n"
                "work_id: jp_cli_clean\n"
                "title: 墟城晨雾\n"
                "author: cli_tester\n"
                "era: 端朝\n"
                "era_phase: 端中\n"
                "year_hint: 端历一四二年\n"
                "characters:\n"
                "  - 顾知微\n"
                "locations:\n"
                "  - 天启城\n"
                "license: CC-BY-NC-SA-4.0\n"
                "ai_disclosure: human-authored\n"
                "---\n\n"
                "端历一百四十二年秋，天启城墟城坊市晨雾未散，原创画师顾知微在旧铺门前整理朱砂与松烟墨，街口巡夜铁骑换防而过。\n",
                encoding="utf-8",
            )
            check_ok = self._run_cli(
                "check", str(clean_path), "--repo-root", str(REPO_ROOT)
            )
            self.assertEqual(check_ok.returncode, 0, msg=check_ok.stdout + check_ok.stderr)
            self.assertIn("PASS", check_ok.stdout)

    def test_check_bad_draft_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_path = Path(tmpdir) / "bad_draft.md"
            bad_path.write_text(
                "---\n"
                "work_id: jp_cli_bad\n"
                "title: 冲突草稿\n"
                "author: cli_tester\n"
                "era: 端朝\n"
                "era_phase: 端中\n"
                "license: CC-BY-NC-SA-4.0\n"
                "ai_disclosure: human-authored\n"
                "---\n\n"
                "在端中时分，牧云笙忽然出现在宛州的西端集市上。\n",
                encoding="utf-8",
            )
            check_fail = self._run_cli(
                "check", str(bad_path), "--repo-root", str(REPO_ROOT), "--json"
            )
            self.assertEqual(check_fail.returncode, 1)
            payload = json.loads(check_fail.stdout)
            self.assertFalse(payload["passed"])
            codes = {issue["code"] for issue in payload["issues"]}
            self.assertIn("RESERVED_ENTITY_USE", codes)
            self.assertIn("TIMELINE_ANACHRONISM", codes)

    def test_context_lazy_load_and_check_names(self) -> None:
        phases_res = self._run_cli("context", "--list-phases", "--repo-root", str(REPO_ROOT))
        self.assertEqual(phases_res.returncode, 0, msg=phases_res.stderr)
        phases_json = json.loads(phases_res.stdout)
        phase_names = [p["era_phase"] for p in phases_json["phases"]]
        self.assertEqual(
            phase_names, ["端初", "端中", "端中后期", "端末", "东西端分裂期"]
        )

        phase_res = self._run_cli(
            "context", "--phase", "端中", "--repo-root", str(REPO_ROOT)
        )
        self.assertEqual(phase_res.returncode, 0, msg=phase_res.stderr)
        phase_json = json.loads(phase_res.stdout)
        self.assertEqual(phase_json["era_phase"], "端中")
        self.assertIn("天启城", phase_json["open_locations"])
        self.assertIn("西端", phase_json["forbidden_future_keywords"])

        ok_names = self._run_cli(
            "context", "--check-names", "顾清晏,周砚声", "--repo-root", str(REPO_ROOT)
        )
        self.assertEqual(ok_names.returncode, 0, msg=ok_names.stdout)
        self.assertTrue(json.loads(ok_names.stdout)["all_clear"])

        bad_names = self._run_cli(
            "context", "--check-names", "牧云笙,顾清晏", "--repo-root", str(REPO_ROOT)
        )
        self.assertEqual(bad_names.returncode, 1)
        bad_json = json.loads(bad_names.stdout)
        self.assertFalse(bad_json["all_clear"])
        self.assertFalse(bad_json["results"][0]["clear"])
        self.assertTrue(bad_json["results"][1]["clear"])


if __name__ == "__main__":
    unittest.main()
