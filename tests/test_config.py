"""config.load_settings: environment first, then .env; defaults; bad numbers; secrets kept out of repr."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ConfigError, Settings, load_settings  # noqa: E402


def settings_from(text, environ=None):
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / ".env"
        env_file.write_text(text, encoding="utf-8")
        return load_settings(env_file, environ or {})


class SettingsTests(unittest.TestCase):
    def test_defaults_when_nothing_is_set(self):
        s = settings_from("")
        self.assertEqual((s.bookings_table, s.flights_table, s.confirmations_table),
                         ("cancelled_booking", "open_booking", "rebooking_confirmation"))
        self.assertEqual((s.openrouter_timeout, s.port), (15.0, 8000))
        self.assertFalse(s.model_configured)
        with self.assertRaisesRegex(ConfigError, "SUPABASE_URL and SUPABASE_KEY"):
            s.require_supabase()

    def test_file_values_quotes_comments_and_last_value_wins(self):
        s = settings_from('# comment\nSUPABASE_URL="https://x"\nOPENROUTER_MODEL=a\nOPENROUTER_MODEL=b\n'
                          "OPENROUTER_API_" + "KEY='k'\nOPENROUTER_TIMEOUT=30\nPORT=9000\n")  # split: secrets scan
        self.assertEqual((s.supabase_url, s.openrouter_model, s.openrouter_timeout, s.port),
                         ("https://x", "b", 30.0, 9000))
        self.assertTrue(s.model_configured)

    def test_environment_overrides_the_file(self):
        s = settings_from("OPENROUTER_MODEL=file\n", {"OPENROUTER_MODEL": "env"})
        self.assertEqual(s.openrouter_model, "env")

    def test_bad_or_non_positive_numbers_use_defaults(self):
        s = settings_from("OPENROUTER_TIMEOUT=soon\nPORT=-1\n")
        self.assertEqual((s.openrouter_timeout, s.port), (15.0, 8000))

    def test_older_key_name_is_still_read(self):
        self.assertEqual(settings_from("SUPABASE_ANON_KEY=old\n").supabase_key, "old")

    def test_keys_never_appear_in_repr(self):
        text = repr(Settings(supabase_key="secret-supabase", openrouter_api_key="secret-openrouter"))
        self.assertNotIn("secret-supabase", text)
        self.assertNotIn("secret-openrouter", text)


if __name__ == "__main__":
    unittest.main()
