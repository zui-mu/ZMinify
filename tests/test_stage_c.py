import json
import unittest
from pathlib import Path

from zminify.stage_c import _locked_protocol_digest, run_stage_c


class StageCLockTests(unittest.TestCase):
    def test_formal_run_rejects_tuning_a_frozen_search_setting(self):
        project = Path(__file__).resolve().parents[1]
        config = json.loads((project / "configs/chair.example.json").read_text(encoding="utf-8"))
        frozen = config["phase_c"]["frozen"] = {"surface_weight": 10.0, "unique_evaluation_budget": 512}
        frozen["protocol_sha256"] = _locked_protocol_digest(config)
        config["phase_c"]["search"]["mutation_probability"] = 0.2

        with self.assertRaisesRegex(ValueError, "先导冻结"):
            run_stage_c({}, config, Path("not_needed_run"))
