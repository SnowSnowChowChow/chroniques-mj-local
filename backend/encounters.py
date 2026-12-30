"""Les personnages rencontrés : une petite fiche pour chacun, avec ce que la table sait déjà.

Liste blanche : les secrets, les motivations, l'humeur et la vraie nature d'un personnage n'entrent jamais ici. Être cité par
quelqu'un ne suffit pas, et partager une pièce avec le groupe non plus : il faut avoir parlé, ou avoir été nommé par le récit.
"""
from __future__ import annotations

import re
from typing import Any

from . import tv, visible

_SPECIES = {"gobelin": "gobelin", "nain": "nain", "elfe": "elfe", "geant": "géant", "spectre": "silhouette pâle", "ondine": "ondine",
            "robot": "machine", "bete": "créature"}
_OUTFITS = {"mage": "robe de mage", "pretre": "habit religieux", "pirate": "allure de corsaire", "forgeron": "tenue d'artisan",
            "tavernier": "tablier de tavernier", "soldat": "allure de combattant", "noble": "habits de noble",
            "herboriste": "tenue d'herboriste", "ombre": "tenue discrète", "paysan": "habits de paysan",
            "marchand": "habits de marchand", "voyageur": "tenue de voyage"}


def look(npc: dict[str, Any], title: str) -> str:
    """Le descriptif écrit par le scénario. Sinon, ou s'il trahit quelque chose, quelques mots tirés du titre public."""
    written = str(npc.get("public_look") or "").strip()
    if written and not visible.spoils(written):
        return written
    seen = tv.look_of(npc["name"], title, voice=npc.get("voice_speaker", ""))
    kind = _SPECIES.get(seen["species"]) or ("femme" if seen["woman"] else "homme")
    return f"{kind}{', âge avancé' if seen['old'] else ''}, {_OUTFITS[seen['outfit']]}.".capitalize()


def public(snapshot: dict[str, Any], db: Any) -> list[dict[str, Any]]:
    """Une fiche par personnage rencontré : ceux qui sont là d'abord, puis les derniers vus."""
    camp = snapshot["campaign"]
    genre = f"{camp.get('genre', '')} {camp.get('title', '')}"
    places = {l["id"]: l["name"] for l in snapshot["locations"]}
    present = {n["id"] for n in snapshot["present_npcs"]}
    journal = db.voices_heard(camp["id"])
    told = [tv.plain(m["text"]) if m["role"] == "narrator" else "" for m in journal]
    cards = []
    for n in snapshot["npcs"]:
        if not n.get("met_by_party"):
            continue
        name = re.compile(rf"\b{re.escape(tv.plain(n['name']))}\b")
        spoke = [i for i, m in enumerate(journal) if m["speaker_id"] == n["id"]]
        seen = spoke or [i for i, text in enumerate(told) if name.search(text)]
        if not seen:
            continue
        title = n.get("title") or visible.title(n)
        here = n["id"] in present
        # Celui qui cache son jeu cache aussi son hostilité.
        bluff = title != n.get("role") and int(n.get("relation", 0)) < 0
        cards.append((not here, -seen[-1], {
            "id": n["id"], "name": n["name"], "title": title, "look": look(n, title), "color": n.get("avatar_color") or "#d4a853",
            "image": tv.face_url("portraits", n["name"], genre), "here": here, "alive": bool(n["is_alive"]),
            # Où il se trouve vraiment peut être un secret : on ne donne que l'endroit où la table l'a vu.
            "place": places.get(journal[seen[-1]]["location_id"], ""),
            "attitude": "Neutre" if bluff else n["relation_label"],
        }))
    return [card for _, _, card in sorted(cards, key=lambda c: c[:2])]
