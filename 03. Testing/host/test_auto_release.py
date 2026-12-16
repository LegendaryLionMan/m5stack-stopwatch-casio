import datetime as dt
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import auto_release as ar  # noqa: E402

DAY = dt.date(2026, 12, 16)


class StopWatchAutoReleaseTests(unittest.TestCase):
    def test_release_json_matches_repo_and_bumps_cleanly(self):
        cfg = ar.load_config(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for rel in {cfg["version_file"]["path"], *(f["path"] for f in cfg["files"]), cfg["changelog"]["path"]}:
                (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / rel, tmp_path / rel)
            old = ar.read_version(cfg, tmp_path)
            self.assertEqual(ar.tag_mismatches(cfg, tmp_path, f"v{old}"), [])
            new = ar.next_version(old, "patch")
            ar.apply_version(cfg, tmp_path, old, new, DAY)
            cl = cfg["changelog"]
            txt = (tmp_path / cl["path"]).read_text(encoding="utf-8")
            (tmp_path / cl["path"]).write_text(ar.roll_changelog(txt, cl, new, DAY, [{"number": 1, "title": "test"}]), encoding="utf-8")
            self.assertEqual(ar.tag_mismatches(cfg, tmp_path, f"v{new}"), [])

    def test_workflows_enforce_auto_release_guard_and_verified_tag_gate(self):
        cfg = ar.load_config(ROOT)
        wf_dir = ROOT / ".github" / "workflows"
        auto_rel = (wf_dir / "auto-release.yml").read_text(encoding="utf-8")
        verify_yml = (wf_dir / "verify.yml").read_text(encoding="utf-8")
        release_yml = (wf_dir / "release.yml").read_text(encoding="utf-8")

        self.assertIn("workflow_dispatch:", verify_yml)
        self.assertIn("auto_release.py guard", verify_yml)
        self.assertEqual(auto_rel.count("GH_TOKEN: ${{ secrets.RELEASE_TOKEN || github.token }}"), 2)
        self.assertIn("workflow_dispatch:", release_yml)
        self.assertNotIn("\n  push:\n", release_yml)
        self.assertIn("security-scan.yml", release_yml)
        self.assertIn("attest-build-provenance", release_yml)
        self.assertEqual([p["workflow"] for p in cfg["publish"]], ["release.yml"])
