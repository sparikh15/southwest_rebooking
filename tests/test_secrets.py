"""scripts/check_no_secrets.py: the repository is clean, the patterns match, values are never reported."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_no_secrets  # noqa: E402


class SecretsTests(unittest.TestCase):
    def test_repository_has_no_secrets(self):
        findings = check_no_secrets.scan_files(check_no_secrets.repo_files())
        self.assertEqual(findings, [], "possible secrets in tracked files (values not shown)")

    def test_patterns(self):
        # built at runtime so this file never contains a match itself
        jwt = "ey" + "J" + "hbGciOiJIUzI1NiIsInR5cCI6"
        orkey = "sk-" + "or-" + "v1-0123456789abcdef"
        for text in (jwt, orkey, "SUPABASE_" + "KEY=abc", "OPENROUTER_API_" + "KEY = 'x'",
                     "VI" + "TE_SUPABASE_URL=x", "VI" + "TE_OPENROUTER_KEY=x"):
            self.assertTrue(check_no_secrets.scan_text(text), text[:8])
        for text in ("SUPABASE_KEY=", "OPENROUTER_API_KEY=", "a non-empty value after SUPABASE_KEY= or ...",
                     "env_value('SUPABASE_KEY', values)", "VITE_PORT=5173"):
            self.assertEqual(check_no_secrets.scan_text(text), [], text)

    def test_findings_never_include_the_value(self):
        hits = check_no_secrets.scan_text("x = 'sk-" + "or-" + "SECRETSECRETSECRET'")
        self.assertNotIn("SECRET", json.dumps(hits))


if __name__ == "__main__":
    unittest.main()
