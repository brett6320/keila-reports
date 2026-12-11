"""Configuration from environment variables only. Secrets never appear in repr/logs."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlparse

MAILGUN_BASES = {"us": "https://api.mailgun.net", "eu": "https://api.eu.mailgun.net"}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    keila_base_url: str
    keila_token: str = field(repr=False)
    mailgun_api_key: str = field(repr=False)
    mailgun_domain: str
    mailgun_base_url: str


def _check_url(name: str, value: str) -> str:
    parsed = urlparse(value)
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ConfigError(f"{name} must be an https:// URL (plain http only allowed for localhost)")
    if not parsed.hostname:
        raise ConfigError(f"{name} is not a valid URL")
    return value.rstrip("/")


def load_config(env=None) -> Config:
    env = os.environ if env is None else env
    required = ["KEILA_BASE_URL", "KEILA_API_TOKEN", "MAILGUN_API_KEY", "MAILGUN_DOMAIN"]
    missing = [n for n in required if not env.get(n, "").strip()]
    if missing:
        raise ConfigError("missing required environment variable(s): " + ", ".join(missing))

    region = env.get("MAILGUN_REGION", "us").strip().lower()
    explicit = env.get("MAILGUN_BASE_URL", "").strip()
    if explicit:
        mailgun_base = _check_url("MAILGUN_BASE_URL", explicit)
    elif region in MAILGUN_BASES:
        mailgun_base = MAILGUN_BASES[region]
    else:
        raise ConfigError("MAILGUN_REGION must be 'us' or 'eu' (or set MAILGUN_BASE_URL)")

    return Config(
        keila_base_url=_check_url("KEILA_BASE_URL", env["KEILA_BASE_URL"].strip()),
        keila_token=env["KEILA_API_TOKEN"].strip(),
        mailgun_api_key=env["MAILGUN_API_KEY"].strip(),
        mailgun_domain=env["MAILGUN_DOMAIN"].strip().lower(),
        mailgun_base_url=mailgun_base,
    )
