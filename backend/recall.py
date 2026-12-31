"""Ce qui s'est déjà dit, mot pour mot, retrouvé dans le journal de la partie.

Tout est écrit dans les messages : rien n'a besoin d'être noté pour être retenu. On y cherche les échanges utiles à la phrase du
joueur, et ceux qu'un PNJ a eus avec le groupe. Un PNJ ne reçoit que les échanges auxquels il a répondu.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

_EMPTY = frozenset("""alors après aussi autre avant avec avez avoir bien cela cette ceux chez comme comment dans déjà demande depuis
deux dire elle elles encore entre était êtes être fait faire jamais juste leur leurs lui mais même moins nous notre parce pendant peut plus
pour pourquoi quand quel quelle quelque quoi rappelle rappelles sans sera sont souviens souvenir suis sur tous tout toute toutes très trop
vers veut veux vois voir vont votre vous aller vais dit dites quelqu est-ce""".split())
_KIN = (("promi", "promet", "promes", "jure", "engage", "parole"), ("surnom", "appele", "appell", "nomme"),
        ("métier", "profes", "travai"), ("argent", "pièces", "écono"))
_TELLS = re.compile(r"\b(?:inform\w*|pr[ée]v(?:ien|en)\w*|avert\w*|r[ée]v[èée]l\w*|d[ée]nonc\w*|racont\w*|expliqu\w*|rapport\w*|répèt\w*|annonc\w*|transmet\w*|(?:dis|dit|dire)\s+(?:à|au|aux|leur|lui)|(?:lui|leur)\s+(?:dis|dit|dire))\b", re.I)


def _stems(text: str) -> set[str]:
    found = {w[:6] for w in re.findall(r"[^\W\d_]{4,}", (text or "").casefold()) if w not in _EMPTY}
    for kin in _KIN:
        if any(s.startswith(k[:5]) for s in found for k in kin):
            found.add(kin[0])
    return found


def exchanges(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Une réplique de joueur et tout ce qui lui a répondu."""
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.get("role") == "player" or not out:
            out.append({"loc": m.get("location_id") or "", "lines": [], "npcs": set(), "ids": set()})
        e = out[-1]
        e["lines"].append(m)
        e["ids"].add(m["id"])
        if m.get("role") == "npc":
            e["npcs"].add(m.get("speaker_id"))
    return out


def _cut(text: str, size: int) -> str:
    """Coupe à la fin d'une phrase si possible."""
    text = " ".join((text or "").split())
    if len(text) <= size:
        return text
    head = text[:size]
    end = max(head.rfind(c) for c in ".!?…")
    return head[:end + 1] if end > size // 2 else head.rsplit(" ", 1)[0] + "…"


def _best(pool: list[dict[str, Any]], query: str, count: int) -> list[int]:
    """Les échanges qui partagent les mots les plus rares de la question."""
    asked = _stems(query)
    bags = [_stems(" ".join(f"{m.get('speaker_name', '')} {m['text']}" for m in e["lines"])) for e in pool]
    seen = Counter(s for b in bags for s in b)
    scored = [(sum(math.log(1 + len(pool) / seen[s]) for s in asked & b), i) for i, b in enumerate(bags)]
    return [i for score, i in sorted(scored, reverse=True)[:count] if score >= 1.5]


def with_npc(messages: list[dict[str, Any]], npc: dict[str, Any], query: str, *, last: int = 6, best: int = 6,
             skip: set[str] | None = None) -> list[str]:
    """Ce que ce PNJ et le groupe se sont dit, dans l'ordre : le plus récent et le plus utile à la question."""
    pool = [e for e in exchanges(messages) if npc["id"] in e["npcs"] and not e["ids"] & (skip or set())]
    keep = set(range(max(0, len(pool) - last), len(pool))) | set(_best(pool, query, best)) | ({0} if pool else set())
    lines = []
    for i in sorted(keep):
        said = [f"{m.get('speaker_name')} : {_cut(m['text'], 220)}" for m in pool[i]["lines"]
                if m.get("role") == "player" or m.get("speaker_id") == npc["id"]]
        lines.append(" / ".join(said))
    return lines


def reported(messages: list[dict[str, Any]], text: str) -> str:
    """« Je dis à Yann ce que la voix m'a demandé » : ce que le héros rapporte, retrouvé mot pour mot, pour que Yann l'entende."""
    if not _TELLS.search(text or ""):
        return ""
    if messages and messages[-1].get("role") == "player" and messages[-1]["text"] == text:
        messages = messages[:-1]
    pool = exchanges(messages)
    found = sorted(_best(pool, text, 2))
    return " | ".join(" / ".join(f"{m.get('speaker_name')} : {_cut(m['text'], 200)}" for m in pool[i]["lines"][:3]) for i in found)


def past(messages: list[dict[str, Any]], text: str, snapshot: dict[str, Any], *, skip: set[str]) -> str:
    """Rappel pour le narrateur : les scènes passées dont parle le joueur, hors de ce qu'il lit déjà."""
    if messages and messages[-1].get("role") == "player" and messages[-1]["text"] == text:
        messages = messages[:-1]  # la phrase du tour n'est pas un souvenir
    places = {l["id"]: l["name"] for l in snapshot.get("locations") or []}
    said = (text or "").casefold()
    asked = [n for n in snapshot.get("present_npcs") or []
             if any(re.search(rf"\b{re.escape(w)}\b", said) for w in re.findall(r"\w{3,}", n["name"].casefold())
                    if w not in ("sœur", "frère", "vieux", "mère", "père", "dame", "capitaine", "sergent", "les", "des"))]
    parts = []
    for n in asked[:2]:
        lines = with_npc(messages, n, text, last=3, best=4, skip=skip)
        if lines:
            parts.append(f"{n['name']} se souvient d'avoir échangé avec le groupe :\n- " + "\n- ".join(lines))
    # On interroge quelqu'un : ce qu'il n'a pas entendu ne doit pas l'aider. On lui raconte : le héros, lui, s'en souvient.
    if not asked or _TELLS.search(text or ""):
        pool = [e for e in exchanges(messages) if not e["ids"] & skip]
        found = sorted(_best(pool, text, 4))
        if found:
            parts.append("Les héros se souviennent (les PNJ absents alors n'en savent rien) :\n- " + "\n- ".join(
                f"[{places.get(pool[i]['loc'], '?')}] " + " / ".join(f"{m.get('speaker_name')} : {_cut(m['text'], 200)}" for m in pool[i]["lines"][:4])
                for i in found))
    return "\nDÉJÀ DIT PLUS TÔT DANS LA PARTIE, paroles exactes à respecter :\n" + "\n".join(parts) if parts else ""
