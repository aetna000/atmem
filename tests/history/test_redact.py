"""A fixed corpus of secrets that must never reach the history index."""

from __future__ import annotations

import pytest

from atmem.history.redact import redact

# (text, secret that must disappear, kind reported, words that must stay)
CORPUS = [
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow" + "A" * 60 + "\n-----END RSA PRIVATE KEY-----\nafter",
     "MIIEow", "private_key", "after"),
    ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl here",
     "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "jwt", "here"),
    ("aws AKIAABCDEFGHIJKLMNOP key", "AKIAABCDEFGHIJKLMNOP", "aws_key", "aws"),
    ("stripe sk_live_" + "a1B2c3D4e5F6g7H8" + " charge", "sk_live_a1B2c3D4e5F6g7H8", "stripe_key", "charge"),
    ("openai sk-proj-" + "Z9y8X7w6V5u4T3s2R1q0" + " end", "Z9y8X7w6V5u4T3s2R1q0", "api_key", "openai"),
    ("gh ghp_" + "a" * 36 + " push", "ghp_" + "a" * 36, "github_token", "push"),
    ("maps AIza" + "S" * 35 + " call", "AIza" + "S" * 35, "google_key", "call"),
    ("slack xoxb-123456789012-abcdefghijkl ok", "xoxb-123456789012-abcdefghijkl", "slack_token", "slack"),
    ("db postgres://admin:hunter2pass@db.example.com/app", "hunter2pass", "url_password", "db.example.com"),
    ("export DATABASE_PASSWORD=s3cr3tValue\nPORT=8080", "s3cr3tValue", "env_secret", "PORT=8080"),
    ("OPENAI_API_KEY='abc123def456'", "abc123def456", "env_secret", "OPENAI_API_KEY"),
    ("my password is correct-horse-battery", "correct-horse-battery", "password", "my"),
    ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345", "abcdefghijklmnopqrstuvwxyz012345", "token",
     "Authorization"),
]


@pytest.mark.parametrize("text,secret,kind,kept", CORPUS)
def test_secret_corpus(text, secret, kind, kept):
    clean, counts = redact(text)
    assert secret not in clean
    assert f"[redacted:{kind}]" in clean
    assert counts.get(kind, 0) >= 1
    assert kept in clean


def test_plain_text_is_untouched():
    text = "The falcon deploy failed with E4211; the token bucket refills at 10/s and the key point is retries."
    assert redact(text) == (text, {})


def test_redaction_is_stable():
    text, _ = redact("api key: Q1w2E3r4T5y6U7i8")
    assert redact(text) == (text, {})
