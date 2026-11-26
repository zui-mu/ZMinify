import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import run


class ConfigCliTests(unittest.TestCase):
    def setUp(self):
        self.example_path = run.PROJECT_ROOT / "configs" / "chair.example.json"

    def test_help_outputs_chinese_with_a_legacy_redirected_encoding(self):
        result = subprocess.run(
            [sys.executable, "-B", str(run.PROJECT_ROOT / "run.py"), "--help"],
            capture_output=True,
            env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        )

        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertIn("家具网格降面实验", result.stdout.decode("utf-8"))

    def test_phase_a_cli_rejects_a_run_id_outside_the_output_directory(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
            run.main(["probe", "--config", str(self.example_path), "--run-id", "../outside"])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("--run-id", errors.getvalue())

    def test_stage_b_cli_checks_all_assets_before_importing_geometry_dependencies(self):
        errors = io.StringIO()
        with patch.object(Path, "is_file", return_value=False):
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                run.main(["stage-b", "--config", str(self.example_path)])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("leg_rear_right.ply", errors.getvalue())

    def test_stage_c_requires_parameters_frozen_by_the_pilot(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
            run.main(["stage-c", "--config", str(self.example_path)])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("先导", errors.getvalue())

    def test_example_config_can_be_checked_before_assets_arrive(self):
        output = io.StringIO()
        with patch.object(Path, "is_file", return_value=False), contextlib.redirect_stdout(output):
            result = run.main(["check-config", "--config", str(self.example_path)])

        self.assertEqual(result, 0)
        self.assertIn("2000", output.getvalue())
        self.assertIn("0/8", output.getvalue())

    def test_require_assets_reports_the_missing_parts(self):
        errors = io.StringIO()
        with patch.object(Path, "is_file", return_value=False):
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                run.main(["check-config", "--config", str(self.example_path), "--require-assets"])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("back.ply", errors.getvalue())
        self.assertIn("leg_rear_right.ply", errors.getvalue())

    def test_triangle_budget_must_be_a_positive_integer(self):
        config = json.loads(self.example_path.read_text(encoding="utf-8"))
        config["triangle_budget"] = True

        errors = io.StringIO()
        with patch.object(Path, "read_text", return_value=json.dumps(config)):
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                run.main(["check-config", "--config", str(self.example_path)])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("triangle_budget", errors.getvalue())

    def test_config_cannot_reuse_one_asset_path_for_two_parts(self):
        config = json.loads(self.example_path.read_text(encoding="utf-8"))
        config["asset"]["parts"]["seat"] = config["asset"]["parts"]["back"]

        errors = io.StringIO()
        with patch.object(Path, "read_text", return_value=json.dumps(config)):
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                run.main(["check-config", "--config", str(self.example_path)])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("独立", errors.getvalue())
