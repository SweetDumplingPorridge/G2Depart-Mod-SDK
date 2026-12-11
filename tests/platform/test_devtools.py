import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from sdk import build_modes, devtools


class DevtoolsTests(unittest.TestCase):
    @patch("sdk.devtools.subprocess.run")
    def test_normal_mode_does_not_dispatch(self, run):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            devtools.main(["run", "research-budget", "candidate"])
        self.assertEqual(error.exception.code, 2)
        run.assert_not_called()

    @patch("sdk.devtools.subprocess.run")
    def test_debug_dispatches_existing_probe_and_returns_its_status(self, run):
        run.return_value.returncode = 1
        result = devtools.main(["--debug", "run", "research-budget", "candidate", "--points", "5000"])
        self.assertEqual(result, 1)
        args, = run.call_args.args
        self.assertEqual(Path(args[2]).name, "r72_research_budget_probe.py")
        self.assertEqual(args[3:], ["--run", str(Path("candidate").resolve()), "--points", "5000"])

    def test_release_cannot_reuse_debug_baseline(self):
        with self.assertRaises(ValueError):
            build_modes.validate_baseline(build_modes.RELEASE, {"buildMode": "debug"}, ["elsewhere.pak"])
        with self.assertRaises(ValueError):
            build_modes.validate_baseline(build_modes.RELEASE, {}, ["G2_R72_ProbeResearchStartup_P.pak"])
        build_modes.validate_baseline(build_modes.DEBUG, {}, ["G2_R72_ProbeResearchStartup_P.pak"])
        build_modes.validate_baseline(build_modes.RELEASE, {}, ["G2_R72_GoalResearchStartup_P.pak"])

    def test_release_rejects_probe_names_in_cooked_assets(self):
        stage = Path("staging")
        asset = stage / "widget.uasset"
        for encoding in ("ascii", "utf-16-le"):
            with self.subTest(encoding=encoding), patch.object(Path, "read_bytes") as read:
                read.return_value = "G2ProbeConfirmDrum".encode(encoding)
                with self.assertRaisesRegex(ValueError, "widget.uasset"):
                    build_modes.validate_stage(build_modes.RELEASE, stage, [asset])
                build_modes.validate_stage(build_modes.DEBUG, stage, [asset])
                read.assert_called_once()
