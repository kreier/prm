import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_demo import build_demo_dataset  # noqa: E402
from validate_repo import run_all_checks  # noqa: E402


class TestValidateRepo(unittest.TestCase):
    def test_repository_metadata_schemas_adrs_and_links_pass(self):
        errors = run_all_checks(REPO_ROOT)
        self.assertEqual(errors, [], msg=f"Validation errors: {errors}")

    def test_build_demo_dataset_runs_full_pipeline_cleanly(self):
        demo = build_demo_dataset(REPO_ROOT)
        self.assertEqual(demo["dataset_mode"], "synthetic_demo")
        self.assertGreaterEqual(demo["summary"]["contacts_total"], 8)
        self.assertGreaterEqual(demo["summary"]["unique_messages"], 25)
        self.assertGreaterEqual(len(demo["demo_interactions"]), 25)
        self.assertTrue(demo["demo_stats"]["storage"]["available"])
        self.assertGreater(demo["demo_stats"]["storage"]["folders"]["sqlite_index"], 0)
        self.assertTrue(any(c.get("is_self") and len(c.get("emails") or []) >= 3 for c in demo["contacts"]))


if __name__ == "__main__":
    unittest.main()
