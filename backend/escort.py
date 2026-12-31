"""Se faire guider : « emmène-nous là-bas », « on te suit », « je le prends en filature ».

Celui qui connaît le chemin y va avec le groupe et arrive avec lui. Celui qui ne peut pas le dit franchement et reste où il est :
personne ne promet de marcher devant pour ne jamais partir, ni ne disparaît derrière une porte qui n'existe pas.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from . import guide, party
from .story_director import _tells, affirmed_clauses, home

_LEAD = re.compile(
    r"\b(?:emm[èe]n\w*|am[èe]n\w*|m[èe]ne[sz]?|condui[st]\w*|guide[sz]?|accompagne[sz]?)[- ](?:moi|nous)\b|"
    r"\b(?:nous|me|m['’])\s*(?:y\s+)?(?:guide[rsz]?|emmen\w*|emm[èe]ne[sz]?|amen\w*|condui\w*|mener|m[èe]ne[sz]?|accompagne[rsz]?)\b|"
    r"\bmontre[rsz]?[- ](?:moi|nous)\s+(?:le\s+chemin|la\s+route|o[ùu])|\b(?:nous|me)\s+montre[rsz]?\s+(?:le\s+chemin|la\s+route)|"
    r"\bpasse[sz]?\s+devant\b|\bouvre[sz]?\s+la\s+(?:marche|voie)\b", re.I)
_TAIL = re.compile(
    r"(?i:\b(?:je|on|nous)\s+(?:te|vous|le|la|les|l['’])\s*(?:suis|suit|suivons|suivrai|suivra|file|prends?\s+en\s+filature)\b|"
    r"\ben\s+(?:(?:le|la|te|vous)\s+)?suivant\b|\bfilature\b|\bsuivre\b)|"
    r"\b(?:[Oo]n|[Nn]ous)\s+(?:suit|suivons)\s+[A-ZÉÈ]|\b[Jj]e\s+suis\s+[A-ZÉÈ]\w+\s+(?:jusqu|vers|dans|à|au|discr[èe]tement)")


_WAY = re.compile(r"\b(?:comment|par\s+o[ùu])\b.*\b(?:va|aller|vais|rend\w*|trouve\w*)\b|\bo[ùu]\s+(?:est|se\s+trouve|c['’]est)\b|"
                  r"\b(?:le\s+chemin|la\s+route|l['’]adresse)\s+(?:du|de|pour|vers|jusqu)", re.I)


@dataclass
class Escort:
    """Qui mène le groupe, et où. `refusal` : pourquoi il ne peut pas."""

    npc: dict[str, Any]
    place: dict[str, Any] | None = None
    clues: list[str] = field(default_factory=list)
    refusal: str = ""
    offer: bool = False  # On demande seulement le chemin : il propose de guider, personne ne bouge encore.


def _place(snapshot: dict[str, Any], text: str) -> dict[str, Any] | None:
    """Le lieu nommé dans la phrase, sinon le dernier dont on a parlé ici."""
    camp = snapshot["campaign"]
    here, rooms = camp.get("current_location_id", ""), (camp.get("director_meta") or {}).get("rooms") or {}
    places = [l for l in snapshot["locations"] if l["id"] not in rooms]
    said = [text, *(m.get("text") or "" for m in reversed((snapshot.get("messages") or [])[-8:])
                    if m.get("location_id") in ("", None, here) and m.get("role") != "narrator")]
    for line in said:
        found = party._names_place(line, places)
        if found and found["id"] not in (here, home(camp)):
            return found
    return None


def asked_way(engine: Any, snapshot: dict[str, Any], text: str, npc: dict[str, Any]) -> Escort | None:
    """« Comment on va là-bas ? » à quelqu'un qui peut y mener : il le propose, au lieu de dire qu'il ne sait pas."""
    place = _place({**snapshot, "messages": []}, text) if _WAY.search(text) else None
    found = wanted(engine, snapshot, f"Emmène-nous : {place['name']}.", npc) if place else None
    if not found or found.refusal or found.npc["id"] != npc["id"]:
        return None
    found.offer = True
    return found


def wanted(engine: Any, snapshot: dict[str, Any], text: str, facing: dict[str, Any] | None = None) -> Escort | None:
    """Le héros demande qu'on le guide, ou suit quelqu'un de présent."""
    camp = snapshot["campaign"]
    if (camp.get("combat") or {}).get("active") or any("Prisonnier" in (p.get("conditions") or []) for p in snapshot["players"]):
        return None
    lead = any(_LEAD.search(c) for c in affirmed_clauses(text.replace("?", ".")))  # « Tu peux nous guider ? » en est une
    if not lead and ("?" in text or not any(_TAIL.search(c) for c in affirmed_clauses(text))):
        return None
    held = engine.captives(camp["id"])
    present = [n for n in snapshot.get("present_npcs") or [] if n["is_alive"] and n["id"] not in held]
    low = text.casefold()
    cited = [n for n in snapshot["npcs"] if any(re.search(rf"\b{re.escape(w)}\b", low) for w in party._own_words(n["name"])[:1] or [n["name"].casefold()])]
    named = [n for n in present if n["id"] in {c["id"] for c in cited}]
    if cited and not named and not lead:
        return None  # On ne suit pas un absent, et personne d'autre ne prend sa place.
    last = next((m.get("speaker_id") for m in reversed((snapshot.get("messages") or [])[-6:]) if m.get("role") == "npc"), "")
    npc = (named or [n for n in present if facing and n["id"] == facing["id"]] or [n for n in present if n["id"] == last]
           or (present if len(present) == 1 else []) or [None])[0]
    if not npc:
        return None
    place = _place(snapshot, text)
    if not place:
        return Escort(npc, refusal="personne n'a dit où aller : il demande où, en une phrase")
    if int(npc.get("relation", 0)) < 0:
        return Escort(npc, place, refusal=f"il ne fait pas confiance au groupe, il refuse net de le mener à {place['name']} et dit ce qui le ferait changer d'avis")
    if engine.can_travel(camp["id"], place["id"])[0]:
        return Escort(npc, place)
    # Lieu fermé : il en ouvre le chemin si c'est justement lui qui sait comment y entrer.
    nodes = engine.db.list_story_nodes(camp["id"])
    flags = {f["flag_key"] for f in engine.db.list_story_flags(camp["id"])}
    missing = {f for n in nodes if n["location_id"] == place["id"] for f in n.get("required_flags") or []} - flags
    his = {c["flag"]: str(c.get("id")) for n in nodes if n["status"] != "locked" for c in n.get("clues") or []
           if isinstance(c, dict) and not c.get("found") and c.get("flag") in missing and _tells(npc, c)}
    here = snapshot.get("current_location") or {}
    near = place["id"] in (here.get("connections") or []) or here.get("id") in (place.get("connections") or [])
    if missing and near and engine.director.is_sealed(camp["id"], place) and any(
            set(n.get("required_flags") or []) - flags <= set(his) for n in nodes if n["location_id"] == place["id"]):
        return Escort(npc, place, list(his.values()))
    lack = guide.goal(snapshot) or "un chemin sûr"
    return Escort(npc, place, refusal=f"il ne sait pas comment faire entrer le groupe à {place['name']}. Ce qui manque : « {lack} »")


def start(engine: Any, campaign_id: str, escort: Escort) -> list[str]:
    """Il accepte : ce qu'il sait du passage est acquis, et le chemin s'ouvre."""
    facts: list[str] = []
    for clue in escort.clues:
        facts.extend(engine.director.discover_clue(campaign_id, clue)[1])
    return [f"🧭 {escort.npc['name']} guide le groupe jusqu'à : {escort.place['name']}.", *facts]


def order(escort: Escort) -> str:
    name = escort.npc["name"]
    if escort.offer:
        return f"{name} connaît le chemin de {escort.place['name']} et propose en une phrase d'y mener le groupe : il suffit de le lui demander. Il ne part pas encore."
    if escort.refusal:
        return (f"{name} ne mène le groupe nulle part ce tour : {escort.refusal}. Il le dit franchement dès la première phrase. Il RESTE ICI, "
                "visible, à sa place : il ne part pas, n'entre dans aucune porte et ne dit jamais « suivez-moi » ni « je marche devant ».")
    return (f"{name} a accepté de guider le groupe à {escort.place['name']} : il fait tout le trajet avec les héros et il est ENCORE LÀ, à côté "
            f"d'eux, à l'arrivée. Il ne disparaît pas et ne les sème pas. Fais-lui dire une courte réplique : [PNJ:{name}|calme].")


def settle(engine: Any, campaign_id: str, escort: Escort | None = None) -> None:
    """Après le tour : le guide est arrivé avec le groupe ; il rentre chez lui quand le groupe repart sans lui."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    meta = copy.deepcopy(camp.get("director_meta") or {})
    before, book = meta.get("guides") or {}, dict(meta.get("guides") or {})
    now = home(camp)
    if escort and not (escort.refusal or escort.offer) and now == escort.place["id"]:
        npc = db.get_npc(escort.npc["id"]) or {}
        if npc.get("is_alive"):
            book.setdefault(npc["id"], npc["location_id"])
            db.update_npc(npc["id"], {"location_id": now, "met_by_party": True})
    held = engine.captives(campaign_id)
    for nid, origin in list(book.items()):
        npc = db.get_npc(nid) or {}
        if not npc.get("is_alive") or nid in held or npc["location_id"] == origin:
            book.pop(nid)
        elif npc["location_id"] not in (now, camp.get("current_location_id")):
            db.update_npc(nid, {"location_id": origin})
            book.pop(nid)
    if book != before:
        db.update_campaign(campaign_id, {"director_meta": {**meta, "guides": book}})