"""Auth hook. Every route depends on `current_user`, so real auth touches this file only.

`AUTH_MODE=none` returns a fixed demo user. `AUTH_MODE=potato` is a placeholder (Login
with Coditas) that fails with a clear error until its documentation is available.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class User:
    id: str
    name: str


DEMO_USER = User(id="demo", name="Demo user")


def current_user(request: Request) -> User:
    mode = request.app.state.settings.auth_mode
    if mode == "none":
        return DEMO_USER
    raise HTTPException(
        status_code=501,
        detail=f"AUTH_MODE={mode} is not implemented yet (waiting for the Login with Coditas "
               "documentation). Set AUTH_MODE=none to run the demo.")
