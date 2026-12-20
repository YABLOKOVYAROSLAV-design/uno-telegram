import unittest
from unittest.mock import patch
from monitoring import scrub, initialize

class MonitoringTests(unittest.TestCase):
    def test_disabled_without_dsn(self):
        with patch.dict("os.environ", {"SENTRY_DSN": ""}):
            self.assertFalse(initialize())

    def test_scrub(self):
        event = {"request": {"data": "secret"}, "user": {"id": 123},
                 "breadcrumbs": {"values": ["secret"]},
                 "exception": {"values": [{"type": "ValueError", "value": "secret",
                 "stacktrace": {"frames": [{"filename": "server.py", "lineno": 42,
                 "vars": {"token": "secret"}, "context_line": "secret"}]}}]}}
        clean = scrub(event)
        self.assertNotIn("secret", repr(clean))
        self.assertEqual(clean["exception"]["values"][0]["stacktrace"]["frames"][0]["lineno"], 42)

if __name__ == "__main__":
    unittest.main()
