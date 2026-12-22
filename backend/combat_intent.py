"""Lecture d'un geste violent dans la phrase du joueur : frapper, maîtriser, exécuter ou relâcher.

Le moteur décide du résultat. Sans cette lecture, « je le décapite » devenait un simple jet sans dégâts,
et une prise d'otage réussie n'était retenue nulle part.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from .story_director import _RE_MOTION, affirmed_clauses

_KILL = (r"d[ée]capit\w*|[ée]gorg\w*|ach[eè]v\w*|ex[ée]cut\w*|tu(?:e|er|ons)\b|"
         r"(?:tranch|coup)\w*\s+(?:la|sa)\s+(?:gorge|t[êe]te)|(?:bris|romp|tord)\w*\s+(?:la|sa)\s+nuque")
_HIT = (r"attaqu\w*|frapp\w*|poignard\w*|transperc\w*|embroch\w*|cogn\w*|bless\w*|assomm\w*|"
        r"tir\w*\b.{0,40}?\b(?:sur|dans|dessus)|plant\w*\b.{0,40}?\bdans|jett\w*\s+sur")
_GRAB = (r"attrap\w*|empoign\w*|agripp\w*|saisi\w*|captur\w*|immobilis\w*|ma[iî]tris\w*|ceintur\w*|"
         r"plaqu\w*|ligot\w*")
_HOSTAGE = r"\b(?:en\s+otage|prisonni[eè]re?|captifs?|captive)\b"
_FREE = r"rel[âa]ch\w*|lib[eè]r\w*|l[âa]ch\w*"
_PRONOUN = r"\b(?:l[ea]\s+|l['’]|lui\s+|te\s+|t['’])(?:\w+\s+)?"
_ACTS = re.compile(r"\b(?:je|on|nous)\b|\bj['’]|^(?:de|d['’]|le|la|l['’]|lui)\b", re.I)
# « un autre gobelin », « un des deux » : ce n'est pas celui qui vient de parler.
_ANOTHER = re.compile(r"\bl['’]autre\b|\bun\w*\s+(?:des|autre)\b|\bles\b", re.I)


_CROSS = re.compile(
    r"\btravers\w*|\bcontourn\w*|\bfaufil\w*|\bd[ée]pass\w*|\b(?:cour\w*|fonc\w*|pass\w*)\b.{0,30}?\b(?:entre|derri[èe]re|"
    r"au\s+milieu|jusqu\w*|[àa]\s+travers|devant)\b", re.I)
_STEP = re.compile(r"\bj['’](?:avanc|entr)\w*|\bm['’](?:approch|avanc|éloign|élanc)\w*|\bje\s+(?:recul|charg|bondi|saut)\w*", re.I)
_FLEE = re.compile(r"\b(?:enfui\w*|fui[st]?|fuyons|fuir)\b|\bbat\w*\s+en\s+retraite\b", re.I)


def moves(text: str) -> str:
    """'flee' : quitte le combat. 'cross' : traverse la mêlée. 'move' : simple déplacement. '' : reste sur place."""
    clauses = [c for c in affirmed_clauses(text) if _ACTS.search(c)]
    for kind, pattern in (("flee", _FLEE), ("cross", _CROSS), ("move", _RE_MOTION), ("move", _STEP)):
        if any(pattern.search(c) for c in clauses):
            return kind
    return ""


_AWAY = re.compile(r"\b(?:recul|éloign|repli|dégag|écart)\w*", re.I)
_SIDES = (("right", r"droite"), ("left", r"gauche"), ("up", r"haut|nord|fond"), ("down", r"bas|sud"))


def destination(text: str, combatants: list[dict[str, Any]], me: str) -> str:
    """Où veut-il aller sur la grille ? Identifiant d'un combattant, « away », « far », un côté, ou ''."""
    kind = moves(text)
    if kind not in ("cross", "move"):
        return ""
    said = " ".join(c for c in affirmed_clauses(text) if _ACTS.search(c))
    if _AWAY.search(said):
        return "away"
    others = [c for c in combatants if c["id"] != me and c.get("alive", True) and int(c.get("hp", 0)) > 0]
    named = next((c for field in ("name", "role") for c in others if _names(said, _words(c.get(field, "")))), None)
    if named:
        return str(named["id"])
    side = next((name for name, words in _SIDES if re.search(rf"\b(?:{words})\b", said, re.I)), "")
    if side:
        return side
    return "far" if kind == "cross" else "closer" if re.search(r"\b(?:avanc|approch|charg|élanc|fonc)\w*", said, re.I) else ""


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", (text or "").casefold()).encode("ascii", "ignore").decode("ascii")
    return [w for w in re.findall(r"[a-z]+", plain) if len(w) >= 4]


def _names(clause: str, words: list[str]) -> bool:
    """Tolère « goblin » pour « gobelin » : la dictée vocale écrit souvent l'un pour l'autre."""
    return any(SequenceMatcher(None, said, word).ratio() >= 0.85 for said in _words(clause) for word in words)


def _target(clause: str, verb: str, candidates: list[dict[str, Any]], speaker_id: str,
            held: set[str]) -> dict[str, Any] | None:
    another = bool(_ANOTHER.search(clause))
    found = [c for c in candidates if _names(clause, _words(c["name"]))]
    if not found and not another:
        found = [c for c in candidates if _names(clause, _words(c.get("role", "")))]
    if not found and not another and re.search(_PRONOUN + rf"(?:{verb})", clause, re.I):
        found = candidates
    if not found:
        return None
    return (next((c for c in found if c["id"] in held), None)
            or next((c for c in found if c["id"] == speaker_id), None)
            or (found[0] if len(found) == 1 or found is not candidates else None))


def read(text: str, candidates: list[dict[str, Any]], speaker_id: str = "",
         held: set[str] | None = None) -> tuple[str, dict[str, Any] | None]:
    """Renvoie (geste, cible) : 'seize', 'execute', 'attack', 'release', ou ('', None) si rien n'est sûr."""
    held = held or set()
    clauses = [c for c in affirmed_clauses(text) if _ACTS.search(c)]
    hostage = any(re.search(_HOSTAGE, c, re.I) for c in clauses)
    if hostage:
        for clause in clauses:
            target = _target(clause, _GRAB + r"|pren\w*|fai[st]\w*|gard\w*", candidates, speaker_id, set())
            if target and re.search(rf"\b(?:{_GRAB}|pren\w*|fai[st]\w*)", clause, re.I):
                return "seize", target
    for action, verb in (("attack", _KILL), ("attack", _HIT), ("seize", _GRAB), ("release", _FREE)):
        for clause in clauses:
            if not re.search(rf"\b(?:{verb})", clause, re.I):
                continue
            pool = [c for c in candidates if c["id"] in held] if action == "release" else candidates
            target = _target(clause, verb, pool, speaker_id, held if action != "seize" else set())
            if target:
                if verb == _KILL and target["id"] in held:
                    return "execute", target
                return action, target
    return "", None


def weapon_named(text: str, inventory: list[dict[str, Any]]) -> str:
    """L'arme citée par le joueur, sinon rien (le moteur prend alors l'arme équipée)."""
    said = set(re.findall(r"\w{3,}", (text or "").casefold()))
    if said & {"flèche", "flèches", "fleche"} or any(w in said for w in ("tire", "tirer")):
        said.add("arc")
    for item in inventory:
        words = re.findall(r"\w{3,}", str(item.get("name", "")).casefold())
        if item.get("kind") == "weapon" and any(w in said or w.rstrip("s") in said for w in words if w != "des"):
            return str(item["name"])
    return ""
