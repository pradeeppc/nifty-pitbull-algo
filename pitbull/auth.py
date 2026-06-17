"""Groww authentication helpers.

Credentials are read from environment variables (loaded from a local ``.env``)
so that secrets never live in source control.

Modes, checked in this order:

1. API key + secret, exchanged for a fresh (daily) access token. This is the
   recommended path because the minted token carries the Market Data scope::

       API_KEY=...        (or GROWW_API_KEY)
       SECRET_KEY=...      (or GROWW_API_SECRET)

2. A direct, pre-generated access token::

       GROWW_ACCESS_TOKEN=...

Tokens minted in mode 1 are short-lived, so call :func:`get_client` to mint a
fresh one at the start of each session.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


class MissingCredentialsError(RuntimeError):
    """Raised when required Groww credentials are not configured."""


def _api_credentials() -> tuple[str | None, str | None]:
    api_key = os.getenv("GROWW_API_KEY") or os.getenv("API_KEY")
    secret = os.getenv("GROWW_API_SECRET") or os.getenv("SECRET_KEY")
    return api_key, secret


def get_access_token() -> str:
    """Return a Groww access token.

    Prefers the API key + secret flow (mints a fresh, data-scoped token); falls
    back to a pre-generated ``GROWW_ACCESS_TOKEN``. The ``growwapi`` import is
    deferred so the rest of the toolkit works without the live dependency.
    """
    api_key, secret = _api_credentials()
    if api_key and secret:
        from growwapi import GrowwAPI

        return GrowwAPI.get_access_token(api_key, secret=secret)

    direct = os.getenv("GROWW_ACCESS_TOKEN")
    if direct:
        return direct

    raise MissingCredentialsError(
        "No Groww credentials found. Set API_KEY + SECRET_KEY (or "
        "GROWW_ACCESS_TOKEN) in your .env file (see .env.example)."
    )


def get_client():
    """Return an authenticated ``GrowwAPI`` client with a fresh token."""
    from growwapi import GrowwAPI

    return GrowwAPI(get_access_token())
