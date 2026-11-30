"""Credential primitives. Only hashes are persisted; tokens are shown once."""
import hashlib
import secrets


def issue_token():
    return secrets.token_urlsafe(32)


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
