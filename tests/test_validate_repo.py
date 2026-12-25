import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from validate_repo import run_all_checks  # noqa: E402


class TestValidateRepo(unittest.TestCase):
    def test_repository_metadata_schemas_adrs_and_links_pass(self):
        errors = run_all_checks(REPO_ROOT)
        self.assertEqual(errors, [], msg=f"Validation errors: {errors}")


if __name__ == "__main__":
    unittest.main()
