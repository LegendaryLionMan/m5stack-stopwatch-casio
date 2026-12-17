import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import check_owner_card
import project


class VerificationTests(unittest.TestCase):
    def test_owner_card_failure_does_not_skip_other_checks(self):
        commands = []

        def run(command):
            commands.append(command)
            if command[-1] == "tools/check_owner_card.py":
                raise subprocess.CalledProcessError(1, command)

        with (
            patch.object(project, "check"),
            patch.object(project.shutil, "which", side_effect=lambda name: name),
            patch.object(project, "run", side_effect=run),
            patch.object(project, "check_embedded_companion") as embedded,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(ValueError, "Failed verification checks: owner card"),
        ):
            project.verify(False, {"setup", "setup-ap"})

        self.assertIn([sys.executable, "tools/security_audit.py"], commands)
        self.assertIn(["node", "--test", "03. Testing/companion/companion.test.cjs"], commands)
        for target in ("m5stack-stopwatch", "m5stack-stopwatch-setup", "m5stack-stopwatch-setup-ap"):
            self.assertIn(["pio", "run", "-e", target], commands)
        embedded.assert_called_once()

    def test_verify_continues_independent_checks_when_pio_missing(self):
        commands = []

        def fake_run(command):
            commands.append(command)

        with (
            patch.object(project, "check"),
            patch.object(project.shutil, "which", side_effect=lambda name: None if name in {"pio", "platformio"} else name),
            patch.object(project, "run", side_effect=fake_run),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(ValueError, "native timer tests"),
        ):
            project.verify(False, {"setup"})

        self.assertIn([sys.executable, "tools/security_audit.py"], commands)
        self.assertTrue(any("tools/security_gate.py" in c for c in commands))
        self.assertTrue(any("HOST_TESTS" in str(c) or "03. Testing/host" in c for c in commands))
        self.assertIn([sys.executable, "tools/check_owner_card.py"], commands)
        self.assertIn(["node", "--test", "03. Testing/companion/companion.test.cjs"], commands)

    def test_success_without_dom_output_reports_browser_failure(self):
        result = subprocess.CompletedProcess([], 0, "", "")
        with (
            patch.object(check_owner_card, "browser_path", return_value="test-chromium"),
            patch.object(check_owner_card.subprocess, "run", return_value=result),
            self.assertRaisesRegex(ValueError, "successfully without --dump-dom output"),
        ):
            check_owner_card.check_browser()

    def test_success_without_pdf_reports_browser_failure(self):
        def browser(args, **_options):
            html = ""
            if "--dump-dom" in args:
                narrow = "--window-size=390,850" in args
                shape = dict(
                    columns=1 if narrow else 2, clientWidth=400, documentWidth=400,
                    controlCount=2, printAction=True,
                )
                html = '<output id="owner-card-qa">' + json.dumps(shape) + "</output>"
            return subprocess.CompletedProcess(args, 0, html, "")

        with (
            patch.object(check_owner_card, "browser_path", return_value="test-chromium"),
            patch.object(check_owner_card.subprocess, "run", side_effect=browser),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(ValueError, "successfully without a print PDF"),
        ):
            check_owner_card.check_browser()
