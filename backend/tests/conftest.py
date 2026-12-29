"""Shared test configuration: deterministic secret key for Flask sessions."""

import os

os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-for-production")
