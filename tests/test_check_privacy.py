import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from check_privacy import check_path, check_text_content  # noqa: E402


class TestCheckPrivacy(unittest.TestCase):
    def test_blocks_private_data_paths_and_extensions(self):
        self.assertTrue(check_path("data/raw/email/personal.mbox"))
        self.assertTrue(check_path("data/curated/contacts/master.json"))
        self.assertTrue(check_path("rules/overrides/my-rules.local.json"))
        self.assertTrue(check_path("contacts.vcf"))
        self.assertTrue(check_path("faces.npy"))
        self.assertTrue(check_path("archive.sqlite"))

    def test_allows_placeholders_and_synthetic_mbox_examples(self):
        self.assertEqual(check_path("data/raw/email/.gitkeep"), [])
        self.assertEqual(check_path("data/raw/README.md"), [])
        self.assertEqual(check_path("rules/overrides/.gitkeep"), [])
        self.assertEqual(check_path("examples/raw/email/sample-archive-1.mbox"), [])
        self.assertEqual(check_path("examples/raw/contacts/sample-iphone.vcf"), [])

    def test_flags_non_example_email_and_phone(self):
        bad_email = "user@" + "gmail.com"
        self.assertTrue(check_text_content("examples/test.json", bad_email))
        self.assertEqual(check_text_content("examples/test.json", "alice@example.com"), [])

        bad_phone = "+44 " + "7911 " + "123456"
        self.assertTrue(check_text_content("examples/test.json", bad_phone))
        self.assertEqual(check_text_content("examples/test.json", "+1-555-0142"), [])


if __name__ == "__main__":
    unittest.main()
