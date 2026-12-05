import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voiceguard_api.auth import AuthenticationError, issue_token, verify_token
from voiceguard_api.limiter import RateLimiter
from voiceguard_api.redaction import redact


class SecurityHelperTests(unittest.TestCase):
    def test_signed_token_expiry_and_tamper(self):
        token = issue_token("tenant-a", {"reviewer"}, "x" * 32, now=100, ttl_seconds=20)
        self.assertEqual(verify_token(token, "x" * 32, now=101).tenant_id, "tenant-a")
        with self.assertRaises(AuthenticationError):
            verify_token(token[:-1] + ("A" if token[-1] != "A" else "B"), "x" * 32, now=101)
        with self.assertRaises(AuthenticationError):
            verify_token(token, "x" * 32, now=121)

    def test_redaction_handles_values_and_sensitive_keys(self):
        value = redact({"password": "secret", "text": "OTP: 123456 card 4111 1111 1111 1111"})
        self.assertNotIn("secret", str(value))
        self.assertNotIn("123456", str(value))
        self.assertNotIn("4111", str(value))

    def test_rate_limiter_is_bounded_per_key(self):
        limiter = RateLimiter(2, window_seconds=60)
        self.assertTrue(limiter.allow("a", now=0))
        self.assertTrue(limiter.allow("a", now=1))
        self.assertFalse(limiter.allow("a", now=2))
        self.assertTrue(limiter.allow("b", now=2))
        self.assertTrue(limiter.allow("a", now=61))


if __name__ == "__main__":
    unittest.main()
