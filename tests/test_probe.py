import json
import unittest
from pathlib import Path

from zminify.probe import run_probe


class ProbeTests(unittest.TestCase):
    def test_missing_camera_angle_is_rejected_before_reading_the_mesh(self):
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "configs" / "chair.example.json").read_text(encoding="utf-8"))
        del config["views"]["search"][0]["azimuth_deg"]

        with self.assertRaisesRegex(ValueError, "相机角度"):
            run_probe(Path("not_needed.ply"), config, Path("not_needed_run"))
