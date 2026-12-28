"""Un nom propre reste le même d'une phrase à l'autre : le modèle en écrit parfois une variante."""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

_TITLES = r"(?:s[œo]e?ur|fr[èe]re|p[èe]re|m[èe]re|capitaine|sergent|ma[îi]tre|ma[îi]tresse|dame|vieux|vieille|docteur)"
_WORD = re.compile(r"\b[A-ZÀ-ÖØ-ÞŒ][\w-]{3,}")


def _plain(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word.casefold()) if not unicodedata.combining(c))


def vocabulary(camp: dict[str, Any], heroes: list[dict[str, Any]], npcs: list[dict[str, Any]], places: list[dict[str, Any]],
               limit: int = 400) -> str:
    """Noms propres soufflés à la dictée, du plus utile au moins utile : la place manque pour tous. Aucun nom n'est coupé."""
    here = camp.get("current_location_id") or ""
    near = {here, *next((p.get("connections") or [] for p in places if p["id"] == here), [])}
    ordered = [
        *(h["name"] for h in heroes),
        *(n["name"] for n in npcs if n.get("location_id") == here and n.get("is_alive", True)),
        *(p["name"] for p in sorted(places, key=lambda p: p["id"] != here) if p["id"] in near),
        *(n["name"] for n in npcs if n.get("met_by_party")),
        *(p["name"] for p in places if p.get("discovered")),
        camp.get("title") or "",
        *(n["name"] for n in npcs),
        *(p["name"] for p in places),
    ]
    out = ""
    for name in dict.fromkeys(n for n in ordered if n):
        longer = f"{out}, {name}" if out else name
        if len(longer) <= limit:
            out = longer
    return out


def right(text: str, known: list[str], speaker: str = "") -> str:
    """« Capitaine Bernar » → « Capitaine Bernard ». `speaker` : celui qui parle, et qui ne peut pas se tromper sur son nom."""
    parts = {w for n in known for w in re.findall(r"[\w-]{4,}", n) if w[0].isupper() and not re.fullmatch(_TITLES, w, re.I)}
    if not parts or not text:
        return text
    plain = {_plain(w): w for w in parts}
    titled = {}
    for n in known:
        if m := re.match(rf"({_TITLES})\s+([\w-]+)", n, re.I):
            titled.setdefault(_plain(m[1]), set()).add(m[2])

    def fix(m: re.Match[str]) -> str:
        word = m[0]
        low = _plain(word)
        if word in parts:
            return word
        if low in plain:
            return plain[low]
        start = text[:m.start()]
        title = re.search(rf"\b({_TITLES})\s+$", start, re.I)
        own = titled.get(_plain(title[1]), set()) if title else set()
        if len(own) == 1 and low[0] == _plain(next(iter(own)))[0]:
            return next(iter(own))
        if not start.strip() or re.search(r"[.!?…«:]\s*$", start):
            return word  # Un mot en tête de phrase a sa majuscule pour une autre raison.
        near = [w for w in plain if min(len(w), len(low)) >= 5 and w[0] == low[0] and abs(len(w) - len(low)) <= 1 and difflib.SequenceMatcher(None, w, low).ratio() >= 0.8]
        return plain[near[0]] if len(near) == 1 else word

    out = _WORD.sub(fix, text)
    if speaker and (mine := next((w for w in re.findall(r"[\w-]{4,}", speaker) if w in parts), "")):
        def me(m: re.Match[str]) -> str:
            return m[1] + (m[2] if _plain(m[2]) in {_plain(w) for w in re.findall(r"\w+", speaker)} or re.fullmatch(_TITLES, m[2], re.I) else mine)
        out = re.sub(r"(\b[Jj]e\s+m['’]appelle\s+)([A-ZÀ-ÖØ-ÞŒ][\w-]{2,})", me, out)
        out = re.sub(rf"(\b[Jj]e\s+suis\s+)({mine[0]}[\w-]{{2,}})(?=\s*[,.!])", me, out)
        out = re.sub(rf"\b{re.escape(mine)}(?:\s*(?:\.\.\.|…|,)\s*(?:non|enfin|pardon),?\s+[A-ZÀ-ÖØ-ÞŒ][\w-]{{3,}})", mine, out)
    return out
