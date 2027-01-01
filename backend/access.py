"""Contrôle d'accès de la table.

- Le PC hôte (navigateur ouvert sur localhost) est le Maître du Jeu : il a tous les droits.
- Tout autre appareil est un joueur : il doit présenter la clé contenue dans le QR code, n'accède
  qu'aux actions de jeu, et ne reçoit jamais les secrets du scénario.
- Un site web ouvert sur le PC ne peut pas piloter la table (contrôle de l'origine et du nom d'hôte).
"""
from __future__ import annotations

import re
import secrets
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import tv
from .config import CERTS_DIR

COOKIE_NAME = "chroniques_table"
# Distingue les téléphones entre eux : chacun ne pilote que son héros.
DEVICE_COOKIE = "chroniques_appareil"
KEY_PATH = CERTS_DIR / "cle_table.txt"

_LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
_LOCAL_NAMES = {"localhost", "127.0.0.1", "[::1]"}
_CAMPAIGN = r"/api/campaigns/[^/]+"

# Seules routes ouvertes à un appareil joueur. Toute nouvelle route est donc réservée au MJ par défaut.
_PLAYER_ROUTES = [
    ("GET", re.compile(r"/audio/[^/]+")),
    ("GET", re.compile(r"/api/system/(?:info|qrcode)")),
    ("GET", re.compile(r"/api/campaigns")),
    ("GET", re.compile(_CAMPAIGN)),
    ("POST", re.compile(_CAMPAIGN + r"/(?:action|voice-action|roll|players|move|atlas/show|talk|ways|rest|gm-hint|gm-recap|combat/move)")),
    ("GET", re.compile(_CAMPAIGN + r"/(?:me|events)")),
    ("GET", re.compile(_CAMPAIGN + r"/feedback/status")),
    ("POST", re.compile(_CAMPAIGN + r"/feedback/(?:begin|audio)")),
    ("POST", re.compile(_CAMPAIGN + r"/players/(?:ready|prepare|[^/]+/(?:claim|items))")),
    ("GET", re.compile(_CAMPAIGN + r"/heroes")),
    ("POST", re.compile(_CAMPAIGN + r"/(?:start|ending/continue)")),
    ("PATCH", re.compile(_CAMPAIGN + r"/players/[^/]+/sheet")),
    ("POST", re.compile(_CAMPAIGN + r"/voice/stop")),
    ("POST", re.compile(_CAMPAIGN + r"/speak/[^/]+")),
    ("POST", re.compile(r"/api/voices/preview")),
    ("WS", re.compile(r"/ws/[^/]+")),
]


def table_key(path: Path = KEY_PATH) -> str:
    """Clé stable partagée par le QR code, créée au premier usage."""
    if path.is_file():
        key = path.read_text(encoding="utf-8").strip()
        if len(key) >= 16:
            return key
    key = secrets.token_urlsafe(18)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key, encoding="utf-8")
    return key


def valid_key(candidate: str) -> bool:
    return bool(candidate) and secrets.compare_digest(candidate.encode(), table_key().encode())


def _header(scope: dict[str, Any], name: bytes) -> str:
    return next((v.decode("latin-1") for k, v in scope.get("headers") or [] if k == name), "")


def is_table(scope: dict[str, Any]) -> bool:
    """Vrai si la requête vient du PC hôte ET vise bien localhost (bloque le DNS rebinding)."""
    client = (scope.get("client") or ("",))[0]
    name = re.sub(r":\d+$", "", _header(scope, b"host")).lower()
    return client in _LOOPBACK and name in _LOCAL_NAMES


def is_foreign(scope: dict[str, Any]) -> bool:
    """Vrai si la requête a été déclenchée par un autre site web."""
    if _header(scope, b"sec-fetch-site") == "cross-site":
        return True
    origin = _header(scope, b"origin")
    return bool(origin) and urlsplit(origin).netloc.lower() != _header(scope, b"host").lower()


def _has_key(scope: dict[str, Any]) -> bool:
    cookie = SimpleCookie()
    try:
        cookie.load(_header(scope, b"cookie"))
    except Exception:
        cookie = SimpleCookie()
    if COOKIE_NAME in cookie and valid_key(cookie[COOKIE_NAME].value):
        return True
    query = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
    return valid_key((query.get("key") or [""])[0])


class AccessMiddleware:
    """Refuse par défaut tout ce qui n'est pas explicitement permis à un appareil joueur."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        status, detail = self._refusal(scope)
        if not status:
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 4000 + status, "reason": detail})
        else:
            from starlette.responses import JSONResponse

            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)

    def _refusal(self, scope: dict[str, Any]) -> tuple[int, str]:
        path = scope["path"]
        method = "WS" if scope["type"] == "websocket" else scope["method"]
        table = is_table(scope)
        scope.setdefault("state", {})["is_gm"] = table

        if method not in ("GET", "HEAD") and is_foreign(scope):
            return 403, "Requête refusée : elle provient d'un autre site."
        if table or (method in ("GET", "HEAD") and (path == "/" or path.startswith("/static/"))):
            return 0, ""
        if tv.is_open(method, path):  # la télé présente son propre jeton, contrôlé par ces routes
            scope["state"]["has_key"] = _has_key(scope)
            return 0, ""
        if not _has_key(scope):
            return 401, "Accès refusé : scannez le QR code affiché sur le PC de la table."
        if any(m == method and rx.fullmatch(path) for m, rx in _PLAYER_ROUTES):
            return 0, ""
        return 403, "Action réservée au Maître du Jeu, sur le PC de la table."
