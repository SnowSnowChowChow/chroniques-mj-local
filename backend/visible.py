"""Ce que les joueurs ont le droit de voir : messages du moteur et titres des personnages.

Le MJ travaille avec tous les faits. Les écrans ne montrent que les jets, leurs effets et ce que le groupe sait déjà.
"""
from __future__ import annotations

import re
from typing import Any

# Indices, étapes, horloges, rumeurs et réputation : la cuisine du scénario, jamais un résultat de dés.
_BACKSTAGE = re.compile(
    r"^\s*(?:🔎|🏷️|🗝️|⏳ Horloge|🕯️|🚨|⚠️ Signe|✅ Menace|✨ Étape|🧭 Nouvelle (?:piste|scène)|🗣️|💔|📣|📜|💬|⚖️|"
    r"🤝 Engagement|⚡ Seuil)")
_NEWCOMER = re.compile(r"^(👤 Nouveau PNJ en scène : [^(]+?)\s*\(.*\)\.$")

_SPOILER = re.compile(
    r"mort[- ]?viv|n[ée]croman|\besprits?\b|spectre|fant[ôo]me|revenant|captif|captive|prisonni|otage|espion|tra[îi]tre|"
    r"assassin|meurtri|imposteu|vampire|liche\b|d[ée]mon|cultiste|\bculte\b|complice|secr[èe]te?\w*|cach[ée]|d[ée]guis|maudit|"
    r"poss[ée]d[ée]|\bse dit\b|pr[ée]tend|en r[ée]alit[ée]|v[ée]ritable|\bfaux\b|\bfausse\b|coupable|\bmorte?s?\b", re.IGNORECASE)
NEUTRAL = "Inconnu"


def spoils(text: str) -> bool:
    """Ce texte contient-il un mot qui vendrait la mèche ?"""
    return bool(_SPOILER.search(text))


def facts(items: list[str] | None) -> list[str]:
    """Les faits du moteur montrables à la table."""
    return [_NEWCOMER.sub(r"\1.", f) for f in items or [] if not _BACKSTAGE.match(f)]


def title(npc: dict[str, Any] | None, flags: set[str] | frozenset[str] = frozenset()) -> str:
    """Titre affiché. Le vrai n'apparaît qu'une fois le secret percé, ou établi le fait prévu par le scénario."""
    if not npc:
        return ""
    role = str(npc.get("role") or "").strip()
    if npc.get("secret_revealed") or (npc.get("role_reveal") and npc["role_reveal"] in flags):
        return role
    if npc.get("public_role"):
        return str(npc["public_role"])
    if not spoils(role):
        return role
    first = role.split(",")[0].strip()
    return NEUTRAL if spoils(first) else first


def unnoticed(npc: dict[str, Any]) -> bool:
    """Dans la pièce, mais encore jamais montré, et sa nature reste à découvrir : l'afficher vendrait la mèche."""
    return not npc.get("met_by_party") and npc.get("title", npc.get("role")) != npc.get("role")
