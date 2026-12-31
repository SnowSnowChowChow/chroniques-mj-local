"""À qui chaque héros parle, quand il y a du monde dans la pièce.

La conversation reste avec la même personne jusqu'à ce que le joueur en change : en la nommant, en touchant son portrait, ou en
partant. Chaque héros a la sienne : deux joueurs peuvent parler à deux personnes différentes dans la même salle.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import tv, visible

_YOU = re.compile(r"\b(?:tu|toi|te|ton|ta|tes|vous|votre|vos)\b|\bt['’]|-(?:lui|le|la|les)\b", re.I)
_PLAIN = {"dans", "avec", "pour", "sans", "vieux", "vieille", "jeune", "ancien", "ancienne", "grand", "grande", "petit", "petite"}


def _book(snapshot: dict[str, Any]) -> dict[str, Any]:
    return (snapshot["campaign"].get("director_meta") or {}).get("partners") or {}


def partner(snapshot: dict[str, Any], hero_id: str) -> dict[str, Any] | None:
    """Celui avec qui ce héros est en conversation, s'il est encore là. Un combat coupe toutes les conversations."""
    if (snapshot.get("combat") or {}).get("active"):
        return None
    held = _book(snapshot).get(hero_id) or {}
    return next((n for n in snapshot.get("present_npcs") or [] if n["id"] == held.get("id")), None)


def chosen(snapshot: dict[str, Any], hero_id: str) -> bool:
    """Le joueur a-t-il touché son portrait ?"""
    return bool((_book(snapshot).get(hero_id) or {}).get("chosen")) and partner(snapshot, hero_id) is not None


def hold(db: Any, campaign_id: str, hero_id: str, npc_id: str, chosen: bool | None = None) -> None:
    """Retient à qui ce héros parle. Sans `npc_id` : il ne parle plus à personne en particulier."""
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    book = meta.setdefault("partners", {})
    before = book.get(hero_id) or {}
    if npc_id:
        book[hero_id] = {"id": npc_id, "chosen": bool(before.get("chosen")) if chosen is None else chosen}
    else:
        book.pop(hero_id, None)
    if book.get(hero_id) != (before or None):
        db.update_campaign(campaign_id, {"director_meta": meta})


def designated(npc: dict[str, Any], text: str) -> bool:
    """La phrase parle-t-elle de lui, par son nom ou par son métier ?"""
    said = {w[:6] for w in re.findall(r"\w{4,}", tv.plain(text or ""))}
    own = [w for w in re.findall(r"\w{3,}", tv.plain(npc["name"]))]
    job = [w for w in re.findall(r"\w{4,}", tv.plain(f"{npc.get('title') or ''} {npc.get('role') or ''}")) if w not in _PLAIN]
    return any(re.search(rf"\b{re.escape(w)}", tv.plain(text or "")) for w in own) or bool({w[:6] for w in job} & said)


def listener(snapshot: dict[str, Any], hero_id: str, picked: dict[str, Any] | None, text: str) -> dict[str, Any] | None:
    """À qui va une parole : celui que la phrase désigne, sinon celui avec qui le héros parlait déjà."""
    mate = partner(snapshot, hero_id)
    if not mate or picked and (picked["id"] == mate["id"] or designated(picked, text)):
        return picked
    here = {n["id"] for n in snapshot.get("present_npcs") or []}
    if picked:
        return mate if picked["id"] in here else picked  # Un compagnon ou un absent n'est pas une erreur de pronom.
    return mate if chosen(snapshot, hero_id) or _YOU.search(text or "") else None


def public(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Les personnes à toucher, à qui parle chaque héros, et ceux dont le joueur a choisi lui-même. Vide en plein combat."""
    camp = snapshot["campaign"]
    if (snapshot.get("combat") or {}).get("active") or (camp.get("director_meta") or {}).get("ending"):
        return {"people": [], "with": {}, "chosen": []}
    genre = f"{camp.get('genre', '')} {camp.get('title', '')}"
    people = [{"id": n["id"], "name": n["name"] if n.get("met_by_party") else n.get("title") or visible.title(n), "title": n.get("title") or visible.title(n),
               "image": tv.face_url("portraits", n["name"], genre), "color": n.get("avatar_color") or "#d4a853"}
              for n in snapshot.get("present_npcs") or [] if not visible.unnoticed(n)]
    # Une seule personne : on la montre aussi, sinon la table ne sait pas qu'elle peut lui parler.
    return {"people": people, "with": {p["id"]: mate["id"] for p in snapshot["players"] if (mate := partner(snapshot, p["id"]))},
            "chosen": [p["id"] for p in snapshot["players"] if chosen(snapshot, p["id"])]}


def prompt(snapshot: dict[str, Any], hero_id: str, hero: str) -> str:
    """Rappel au récit : une pièce pleine n'est pas un chœur."""
    if len(snapshot.get("present_npcs") or []) < 2 or (snapshot.get("combat") or {}).get("active"):
        return ""
    mate = partner(snapshot, hero_id)
    line = (f"{hero} est en conversation avec {mate['name']} : si quelqu'un répond, c'est {mate['name']}. " if mate else
            "Un seul PNJ prend la parole : celui que l'action concerne. ")
    return ("\n👥 " + line + "Les autres ne coupent pas la parole et ne commentent pas. Un autre n'intervient que si l'action le touche "
            "lui-même. N'énumère pas ceux qui ne font rien.")