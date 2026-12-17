import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import auto_release as ar  # noqa: E402

DAY = dt.date(2026, 12, 16)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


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

    def test_workflows_enforce_auto_release_guard_pinned_sha_and_safe_force_lease(self):
        cfg = ar.load_config(ROOT)
        wf_dir = ROOT / ".github" / "workflows"
        auto_rel = (wf_dir / "auto-release.yml").read_text(encoding="utf-8")
        deps_wf = (wf_dir / "deps-check.yml").read_text(encoding="utf-8")
        verify_yml = (wf_dir / "verify.yml").read_text(encoding="utf-8")
        release_yml = (wf_dir / "release.yml").read_text(encoding="utf-8")
        sec_wf = (wf_dir / "security-scan.yml").read_text(encoding="utf-8")

        self.assertIn("workflow_dispatch:", verify_yml)
        self.assertIn("auto_release.py guard", verify_yml)
        self.assertIn("--force-with-lease=", auto_rel)
        self.assertNotIn("gh pr update-branch", auto_rel)
        self.assertIn("--force-with-lease=", deps_wf)
        self.assertIn("workflow_dispatch:", release_yml)
        self.assertNotIn("\n  push:\n", release_yml)
        self.assertIn("EVENT_SHA: ${{ github.sha }}", release_yml)
        self.assertIn("SCANNED_SHA: ${{ needs.security-gate.outputs.commit_sha }}", release_yml)
        self.assertIn("attest-build-provenance", release_yml)
        self.assertEqual([p["workflow"] for p in cfg["publish"]], ["release.yml"])

    def test_decide_bump_4_to_5_boundary_and_pending_release_behind_head(self):
        self.assertEqual(ar.decide_bump(4, "auto", 5), "patch")
        self.assertEqual(ar.decide_bump(5, "auto", 5), "minor")
        self.assertEqual(ar.decide_bump(1, "major", 5), "major")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@example.invalid")
            (repo / "tools").mkdir()
            (repo / "tools" / "release.json").write_text((ROOT / "tools" / "release.json").read_text(encoding="utf-8"), encoding="utf-8")
            (repo / "tools" / "branding.json").write_text('{"version":"1.0.1"}\n', encoding="utf-8")
            (repo / "f.txt").write_text("1", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "v1.0.0")
            _git(repo, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            (repo / "f.txt").write_text("2", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "release: v1.0.1")
            rel_sha = _git(repo, "rev-parse", "HEAD")

            # Another commit merges on top before tag created!
            (repo / "f.txt").write_text("3", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "feat: next (#99)")

            cfg = ar.load_config(repo)
            with (
                mock.patch.object(ar, "REPO_ROOT", repo),
                mock.patch.object(ar, "_pulls_of", side_effect=lambda _r, sha, _b: (
                    [{"number": 50, "title": "release: v1.0.1"}] if sha == rel_sha else [{"number": 99, "title": "feat: next"}]
                )),
            ):
                ver, found_sha = ar.pending_release_info("o/r", cfg)
                self.assertEqual(ver, "1.0.1")
                self.assertEqual(found_sha, rel_sha)

    def test_template_bootstrap_pr_exception_allows_init_and_blocks_arbitrary_bump(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@example.invalid")
            (repo / "tools").mkdir()
            (repo / "tools" / "branding.json").write_text('{"version":"1.7.3"}\n', encoding="utf-8")
            (repo / "project-status.json").write_text(
                '{"name":"M5Stack StopWatch Boilerplate","kind":"template","stage":"03","focus":"f"}',
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "template base")

            # Valid init -> kind: project, version 0.1.0, valid boilerplate block
            (repo / "tools" / "branding.json").write_text('{"version":"0.1.0"}\n', encoding="utf-8")
            (repo / "project-status.json").write_text(json.dumps({
                "name": "My Watch",
                "kind": "project",
                "stage": "00",
                "focus": "init",
                "boilerplate": {"repo": "LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate", "version": "1.7.3", "revision": "a"*40},
            }), encoding="utf-8")
            self.assertTrue(ar.is_template_bootstrap_pr("HEAD", repo, "1.7.3", "0.1.0"))
            # Arbitrary version 0.9.9 must be rejected!
            self.assertFalse(ar.is_template_bootstrap_pr("HEAD", repo, "1.7.3", "0.9.9"))
