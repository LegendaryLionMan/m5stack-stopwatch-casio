"""Offline publication tests. No requests, release writes or device access."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import publication as pub


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/clock"
        self.sha = "a" * 40
        self.tag = "v1.2.3"
        self.info = dict(full_name=self.repo, visibility="public", private=False)
        self.release = dict(tag_name=self.tag, id=10, draft=False, prerelease=False,
                            published_at="2026-01-01T00:00:00Z", assets=[])
        self.name = f"{pub.PROFILE}-{self.tag}-merged.bin"
        self.image = b"test-image"
        self.digest = hashlib.sha256(self.image).hexdigest()
        self.profile = dict(profile=pub.PROFILE, merged_file=self.name,
                            merged_sha256=self.digest, merged_bytes=len(self.image),
                            install_mode="fresh-install-erases-nvs")
        self.meta = dict(version=self.tag, commit_sha=self.sha, board="C152",
                         schema_version=1, chip_family="ESP32-S3", profiles={pub.PROFILE: self.profile})
        self.assets = {}
        self.publish_fixture()
        fake = patch.object(pub, "get", side_effect=self.read)
        self.addCleanup(fake.stop)
        self.get = fake.start()

    def publish_fixture(self):
        files = {"release-metadata.json": json.dumps(self.meta).encode(), self.name: self.image}
        files["SHA256SUMS.txt"] = "".join(
            f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items()
        ).encode()
        self.release["assets"] = []
        for index, (name, data) in enumerate(files.items()):
            self.assets[f"/releases/assets/{index}"] = data
            self.release["assets"].append(dict(name=name, id=index, state="uploaded", size=len(data),
                                                digest="sha256:" + hashlib.sha256(data).hexdigest()))

    def read(self, repo, path, *args):
        self.assertEqual(repo, self.repo)
        if path in self.assets:
            return self.assets[path]
        return json.dumps({
            "": self.info,
            "/releases/latest": self.release,
            "/git/ref/tags/" + self.tag: {"object": {"type": "tag", "sha": "e" * 40}},
            "/git/tags/" + "e" * 40: {"object": {"type": "commit", "sha": self.sha}},
        }[path]).encode()

    def test_requires_public_stable_release(self):
        self.assertEqual(pub.latest(self.repo, self.tag), self.release)
        for key, value in (("draft", True), ("prerelease", True), ("published_at", None),
                           ("tag_name", "v1.0.0-rc1")):
            with self.subTest(key=key), patch.dict(self.release, {key: value}):
                with self.assertRaises(ValueError):
                    pub.latest(self.repo)
        with self.assertRaises(ValueError):
            pub.latest(self.repo, "v1.2.2")

    def test_private_and_unreleased_stop_before_download(self):
        with patch.dict(self.info, visibility="private", private=True):
            with self.assertRaises(ValueError):
                pub.latest(self.repo)
        self.assertEqual(self.get.call_count, 1)
        self.get.side_effect = [json.dumps(self.info), OSError("404 no release")]
        with self.assertRaises(OSError):
            pub.latest(self.repo)

    def test_tag_and_profile(self):
        self.assertEqual(pub.commit(self.repo, self.tag), self.sha)
        self.assertEqual(pub.verify(self.repo, self.release, self.sha), (self.name, self.image, self.digest))
        for obj, key, value in ((self.meta, "board", "other"), (self.meta, "commit_sha", "0"*40),
                                (self.profile, "merged_file", "other.bin"),
                                (self.profile, "merged_bytes", 100),
                                (self.profile, "merged_sha256", "0"*64)):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.publish_fixture()
                with self.assertRaises(ValueError):
                    pub.verify(self.repo, self.release, self.sha)

    def test_corruption_and_inconsistent_checksums(self):
        self.assets["/releases/assets/1"] = b"bad-image!"
        with self.assertRaisesRegex(ValueError, "digest"):
            pub.verify(self.repo, self.release, self.sha)
        self.release["assets"][1]["digest"] = "sha256:" + hashlib.sha256(b"bad-image!").hexdigest()
        with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
            pub.verify(self.repo, self.release, self.sha)

    def test_configuration_bound_to_repository(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pub, "ROOT", Path(tmp)):
            path = Path(tmp) / "tools/publication.json"
            path.parent.mkdir()
            self.assertEqual(pub.settings(self.repo), {})
            for cfg in ({"repository": "other/project"}, {"enabled": True},
                        {"repository": self.repo, "listings": {"LVGL": "https://example.com/thread"}}):
                path.write_text(json.dumps(cfg), encoding="utf8")
                with self.assertRaises(ValueError):
                    pub.settings(self.repo)
            path.write_text(json.dumps({"repository": self.repo, "listings": {
                "LVGL": "https://forum.lvgl.io/t/sample/123"}}), encoding="utf8")
            self.assertIn("LVGL", pub.settings(self.repo)["listings"])

    def test_patch_avoids_duplicate_announcements(self):
        files = pub.drafts(self.repo, self.tag, self.sha, "patch", {}, "Timer", "Example",
                           self.name, self.digest, "")
        channels = json.loads(files["review.json"])["destinations"]
        self.assertEqual([c["destination"] for c in channels],
                         ["GitHub", "M5Burner", "M5Ware", "Hackaday", "LVGL"])
        self.assertTrue(all(c["action"].startswith("Skip") for c in channels[2:]))
        self.assertIn("erases", files["M5Burner.txt"])

    def test_manual_run_uses_verified_files_and_current_links(self):
        title = "Timer for M5Stack StopWatch"
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 8
        banner = png + (2240).to_bytes(4, "big") + (720).to_bytes(4, "big")
        tagged = [json.dumps({"name": title}), json.dumps({"version": "1.2.3", "description": "Test"}),
                  banner, png, png + (468).to_bytes(4, "big") * 2]
        link = "https://forum.lvgl.io/t/sample/123"
        with tempfile.TemporaryDirectory() as tmp, patch.object(pub, "ROOT", Path(tmp)), \
             patch.object(pub, "source", side_effect=tagged), \
             patch.object(pub.subprocess, "check_output", side_effect=[b"map", "qa_screenshots/01_run.png"]):
            folder = pub.prepare(self.repo, self.release, "feature", {"listings": {"LVGL": link}})
            self.assertEqual((folder / self.name).read_bytes(), self.image)
            self.assertEqual((folder / "header-banner.png").read_bytes(), banner)
            self.assertEqual((folder / "screen-elements-map.png").read_bytes(), png)
            self.assertTrue((folder / "dial.png").is_file())
            self.assertEqual((folder / "LVGL.txt").read_text("utf8").count(title), 1)
            review = json.loads((folder / "review.json").read_text("utf8"))
            self.assertEqual(review["destinations"][-1]["url"], link)

    def test_replaced_assets_detected_but_download_counts_ignored(self):
        before = pub.asset_snapshot(self.release)
        self.release["assets"][0]["download_count"] = 100
        self.assertEqual(before, pub.asset_snapshot(self.release))
        self.release["assets"][0]["id"] = 1234
        self.assertNotEqual(before, pub.asset_snapshot(self.release))

    def test_release_race_leaves_no_package(self):
        tagged = [json.dumps({"name": "Test"}), json.dumps({"version": "1.2.3", "description": "Test"}),
                  b"\x89PNG\r\n\x1a\n" + b"\0" * 16]
        with tempfile.TemporaryDirectory() as tmp, patch.object(pub, "ROOT", Path(tmp)), \
             patch.object(pub, "source", side_effect=tagged), \
             patch.object(pub.subprocess, "check_output", return_value=""), \
             patch.object(pub, "latest", return_value={"id": 11}):
            with self.assertRaisesRegex(ValueError, "changed"):
                pub.prepare(self.repo, self.release, "launch", {})
            self.assertFalse((Path(tmp) / ".tmp").exists())

    def test_workflow_manual_only(self):
        workflow = (ROOT / ".github/workflows/publication.yml").read_text(encoding="utf-8")
        trigger = workflow.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual([s for s in trigger.splitlines() if s.startswith("  ") and not s.startswith("   ")],
                         ["  workflow_dispatch:"])
        self.assertIn("contents: read", workflow)
        self.assertNotIn(": write", workflow)
        self.assertIn("github.actor == github.repository_owner", workflow)
