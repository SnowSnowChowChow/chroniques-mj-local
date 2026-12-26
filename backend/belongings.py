"""Ce que portent les PNJ : l'arme qui frappe pendant le combat, et ce qu'on retrouve en les fouillant."""
from __future__ import annotations

import re
from typing import Any

from .database import new_id
from .story_director import affirmed_clauses

_SEARCH = re.compile(r"\b(?:fouill\w*|d[ée]trouss\w*|d[ée]pouill(?:e|er|ons)\b|inspect\w*|(?:fai[st]|faire|vid\w*)\s+(?:les|ses|leurs)\s+poches)", re.I)
_TAKE = re.compile(r"\b(?:prends?|prendre|prenons|ramass\w*|r[ée]cup[èe]r\w*|saisi[st]?|emport\w*|arrach\w*|m['’]empar\w*)\b", re.I)
_BODY = re.compile(r"\b(?:corps|cadavres?|d[ée]pouilles?|morte?s?|poches|prisonni[eè]re?s?|captifs?|captive)\b", re.I)
_ALL = re.compile(r"\b(?:tout|affaires?|[ée]quipement|armes?|bourse|or|argent|possessions?)\b", re.I)
_SMALL = {"des", "les", "une", "sur", "avec", "pour", "sans", "dans", "vieux", "vieille", "petit", "petite", "grand", "grande"}


def clean(raw: Any) -> list[dict[str, Any]]:
    """Accepte « Dague » ou une fiche complète, au même format que l'inventaire des héros."""
    out = []
    for it in raw if isinstance(raw, list) else []:
        it = {"name": it} if isinstance(it, str) else it
        if not isinstance(it, dict) or not str(it.get("name") or "").strip():
            continue
        try:
            quantity = max(1, min(99, int(it.get("quantity") or 1)))
        except (TypeError, ValueError):
            quantity = 1
        out.append({"name": str(it["name"]).strip()[:80], "quantity": quantity,
                    "kind": str(it.get("kind") or ("weapon" if it.get("damage") else "misc")),
                    **{k: str(it.get(k) or "") for k in ("damage", "heal", "description")}, "stat": str(it.get("stat") or "FOR")})
    return out[:12]


def weapon(npc: dict[str, Any]) -> str:
    return next((i["name"] for i in npc.get("inventory") or [] if i.get("damage")), "")


def has_sheet(npc: dict[str, Any]) -> bool:
    return bool(npc.get("inventory") or int(npc.get("gold") or 0))


def _things(npc: dict[str, Any]) -> list[dict[str, Any]]:
    """Des griffes ou des poings ne se ramassent pas."""
    return [i for i in npc.get("inventory") or [] if i.get("kind") != "natural"]


def listing(npc: dict[str, Any]) -> str:
    bits = [i["name"] + (f" x{i['quantity']}" if int(i.get("quantity", 1)) > 1 else "") for i in _things(npc)]
    if int(npc.get("gold") or 0):
        bits.append(f"{npc['gold']} pièces d'or")
    return ", ".join(bits)


def _words(name: str) -> list[str]:
    return [w for w in re.findall(r"\w{3,}", name.lower()) if w not in _SMALL]


def _says(words: list[str], text: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text, re.I) for w in words)


def wanted(text: str, bodies: list[dict[str, Any]]) -> list[tuple[dict[str, Any], list[str] | None]]:
    """Qui est fouillé, et pour quels objets ? None = tout prendre. Fouiller une pièce ne vide pas les morts."""
    for clause in affirmed_clauses(text):
        search, take = _SEARCH.search(clause), _TAKE.search(clause)
        if not (search or take):
            continue
        named = [b for b in bodies if _says(_words(b["name"]), clause)]
        pool = named or bodies
        picks = [(b, items) for b in pool
                 if (items := [i["name"] for i in _things(b) if _says(_words(i["name"])[:1], clause)])]
        if picks and (named or _BODY.search(clause) or len(picks) == 1):
            return picks[:1]
        if (search or _ALL.search(clause)) and (named or _BODY.search(clause)):
            return [(b, None) for b in pool]
    return []


def rob(db: Any, hero: dict[str, Any], picks: list[tuple[dict[str, Any], list[str] | None]]) -> list[str]:
    """Fait passer les affaires du corps (ou du captif) dans le sac du héros. Rien n'est jamais donné deux fois."""
    facts = []
    for body, only in picks:
        body, hero = db.get_npc(body["id"]), db.get_player(hero["id"])
        taken = [i for i in _things(body) if only is None or i["name"] in only]
        gold = int(body.get("gold") or 0) if only is None else 0
        if not taken and not gold:
            facts.append(f"🎒 {hero['name']} fouille {body['name']} : il n'y a plus rien à prendre.")
            continue
        bag = [dict(i) for i in hero.get("inventory") or []]
        for item in taken:
            same = next((i for i in bag if i.get("name") == item["name"]), None)
            if same:
                same["quantity"] = int(same.get("quantity", 1)) + int(item["quantity"])
            else:
                bag.append({**item, "id": new_id("item"), "equipped": False})
        db.update_player(hero["id"], {"inventory": bag, "gold": int(hero["gold"]) + gold})
        left = [i for i in body["inventory"] if i not in taken]
        left = left or [{"name": "Poches vides", "kind": "natural"}]  # déjà fouillé : le MJ ne doit rien inventer
        patch: dict[str, Any] = {"inventory": left, "gold": int(body.get("gold") or 0) - gold}
        if any(i.get("damage") for i in taken) and not weapon({"inventory": left}):
            patch["damage_dice"] = "1d4"  # désarmé : il ne lui reste que ses poings
        db.update_npc(body["id"], patch)
        facts.append(f"🎒 {hero['name']} trouve sur {body['name']} et garde : {listing({'inventory': taken, 'gold': gold})}.")
    return facts
