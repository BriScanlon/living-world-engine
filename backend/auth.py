"""Who is asking: the signed-in user for this request (multi-user mode, AUTH_MODE=header).

A reverse proxy (Traefik with authentik forward auth) signs people in and passes the username in a header. With
AUTH_MODE=none (the default) there is one implicit admin, ``local``, and everything behaves as a single-DM install.

The user lives in a ContextVar set by the middleware in ``main.py``. Threads started for long jobs (forecasts,
ingestion, the wizard) run in a copy of the starting request's context (:func:`spawn`), so they keep acting for, and
on the campaign of, whoever started them.
"""
from __future__ import annotations

import contextvars
import re
import threading
from dataclasses import dataclass, field
from typing import Callable

from config import Settings, get_settings

PROXY_KEY_HEADER = "X-LWE-Proxy-Key"


@dataclass(frozen=True)
class User:
    name: str                      # the login name: stable, used for ownership
    display: str = ""
    groups: tuple[str, ...] = field(default_factory=tuple)
    admin: bool = False

    @property
    def label(self) -> str:
        return self.display or self.name

    @property
    def slug(self) -> str:
        """A database-name-safe form of the login name (lower case letters, digits and underscores)."""
        return slugify_user(self.name)


LOCAL = User("local", "Dungeon Master", (), True)

_current: contextvars.ContextVar[User | None] = contextvars.ContextVar("lwe_user", default=None)


class AuthError(Exception):
    pass


def slugify_user(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return (s or "user")[:40]


def multi_user(settings: Settings | None = None) -> bool:
    return (settings or get_settings()).auth_mode == "header"


def from_headers(headers, settings: Settings | None = None) -> User:
    """The user a request is from. Raises AuthError when multi-user mode can't tell (or the proxy key is wrong)."""
    s = settings or get_settings()
    if s.auth_mode != "header":
        return LOCAL
    if s.auth_proxy_secret and headers.get(PROXY_KEY_HEADER, "") != s.auth_proxy_secret:
        raise AuthError("Requests must come through the sign-in proxy")
    name = (headers.get(s.auth_user_header) or "").strip()
    if not name:
        raise AuthError("Not signed in")
    groups = tuple(g.strip() for g in (headers.get(s.auth_groups_header) or "").split("|") if g.strip())
    return User(name, (headers.get(s.auth_name_header) or "").strip(), groups, s.auth_admin_group in groups)


def current() -> User:
    """The user this code is running for (LOCAL outside a request in single-user mode)."""
    return _current.get() or LOCAL


def set_current(user: User) -> contextvars.Token:
    return _current.set(user)


def reset(token: contextvars.Token) -> None:
    _current.reset(token)


def spawn(target: Callable[[], None], name: str) -> threading.Thread:
    """Start a daemon thread that runs in a copy of the caller's context: same user, same campaign."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=lambda: ctx.run(target), daemon=True, name=name)
    t.start()
    return t
