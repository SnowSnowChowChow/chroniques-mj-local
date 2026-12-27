"""Qui a vu quoi. Un PNJ ne parle que de ce qu'il a vu, entendu dire, ou de ce que sa fiche lui donne.

Le modèle lit toute l'histoire récente : sans cette mémoire, un passant raconte la bagarre d'un lieu où il n'était pas.
"""
from __future__ import annotations

import copy
import re
from typing import Any

KEEP = 30
_DEAD = r"(?:mort\w*|tu[ée]\w*|cadavres?|corps|assassin\w*|massacr\w*|[ée]gorg\w*|ex[ée]cut\w*|abattu\w*|achev\w*|poignard\w*|d[ée]capit\w*)"
_GUESS = re.compile(r"\b(?:peut-être|sans\s+doute|sûrement|probablement|si|crains?|peur|j['’]espère|on\s+dit|on\s+raconte|paraît|imagine|crois)\b|\?", re.I)
_YOU_DID = re.compile(
    r"\b(?:tu|vous)\s+(?:(?:viens|venez)\s+(?:juste\s+)?d[e'’]\s*|(?:l['’]|les?\s+|m['’]|la\s+)?(?:as|avez)\s+)(?:\w+\s+){0,2}?"
    r"(?:tu[ée]r?\w*|massacr\w*|br[ûu]l\w*|poignard\w*|[ée]gorg\w*|d[ée]capit\w*|frapp\w*|vol[ée]r?\b|d[ée]coup\w*|achev\w*|abatt\w*)", re.I)


def _camp(db: Any, campaign_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    camp = db.get_campaign(campaign_id) or {}
    return camp, copy.deepcopy(camp.get("director_meta") or {})


def record(engine: Any, campaign_id: str, before: dict[str, Any], hero: str, facts: list[str]) -> None:
    """Retient les faits marquants du tour et les gens présents, qui seuls les connaissent."""
    db = engine.db
    camp, meta = _camp(db, campaign_id)
    here = before["campaign"].get("current_location_id", "")
    place = next((l["name"] for l in before.get("locations") or [] if l["id"] == here), "")
    saw = [n["id"] for n in before.get("present_npcs") or []]
    now = {n["id"]: n for n in db.list_npcs(campaign_id)}
    news: list[dict[str, Any]] = []
    for n in before.get("npcs") or []:
        after = now.get(n["id"])
        if n["is_alive"] and after and not after["is_alive"]:
            news.append({"what": f"{n['name']} est mort", "who": n["name"], "dead": True})
    known = {f for m in meta.get("seen") or [] for f in [m["what"]]}
    for c in (camp.get("combat") or {}).get("combatants") or []:
        if c["kind"] == "enemy" and (not c.get("alive", True) or int(c["hp"]) <= 0) and not c.get("fled") and c["id"] not in now:
            news.append({"what": f"{c['name']} a été vaincu", "who": c["name"], "dead": True})
    for f in facts:
        if m := re.match(r"^⚖️ Gravité ([3-5])/5 : (.+?)\.$", f):
            news.append({"what": f"{m[2]} par {hero}", "who": "", "dead": False})
    fresh = [{**e, "place": place, "loc": here, "saw": saw, "day": camp.get("day", 1)} for e in news if e["what"] not in known]
    if fresh:
        meta["seen"] = [*(meta.get("seen") or []), *fresh][-KEEP:]
        db.update_campaign(campaign_id, {"director_meta": meta})


def _heard(facts: list[dict[str, Any]], npc: dict[str, Any], event: dict[str, Any]) -> bool:
    """La nouvelle lui est parvenue : rumeur répandue, ou récit fait devant lui."""
    who = event.get("who") or ""
    return any((npc["id"] in (f.get("heard_by") or {}) or npc["id"] in (f.get("witness_npc_ids") or []) or f.get("target_npc_id") == npc["id"])
               and ((who and who.split()[0].casefold() in f["summary"].casefold()) or (not who and event["what"][:20].casefold() in f["summary"].casefold()))
               for f in facts)


def unknown(db: Any, snapshot: dict[str, Any], npc: dict[str, Any]) -> list[dict[str, Any]]:
    """Événements récents que ce PNJ ignore."""
    camp = snapshot["campaign"]
    events = list((camp.get("director_meta") or {}).get("seen") or [])
    told = db.list_social_facts(camp["id"])
    noted = {e.get("who") for e in events}
    # Morts d'avant cette mémoire : ceux qui sont tombés ailleurs lui sont inconnus.
    events += [{"what": f"{n['name']} est mort", "who": n["name"], "dead": True, "loc": n["location_id"], "saw": [], "place": ""}
               for n in snapshot.get("npcs") or [] if not n["is_alive"] and n["name"] not in noted and n["location_id"] != npc["location_id"]]
    return [e for e in events if npc["id"] not in (e.get("saw") or []) and not _heard(told, npc, e)]


def prompt(db: Any, snapshot: dict[str, Any], heard: str = "") -> str:
    """Ce que chaque personne présente ne sait pas. Elle peut demander, s'étonner, ou se tromper."""
    lines = []
    said = (heard or "").casefold()
    for n in (snapshot.get("present_npcs") or [])[:6]:
        gaps = [e for e in unknown(db, snapshot, n) if not (e.get("who") and e["who"].split()[0].casefold() in said and "mort" in said)][-4:]
        if gaps:
            lines.append(f"{n['name']} IGNORE : " + ", ".join(e["what"] + (f" ({e['place']})" if e.get("place") else "") for e in gaps))
    absent = any(m.get("location_id") and m["location_id"] != snapshot["campaign"].get("current_location_id")
                 for m in (snapshot.get("messages") or [])[-10:])
    text = ("\nCHACUN NE SAIT QUE CE QU'IL A VU OU ENTENDU : " + " ; ".join(lines) + ". Il ne peut ni le dire, ni y faire allusion."
            if lines else "")
    if absent:
        text += ("\nLes répliques marquées [LIEU PRÉCÉDENT] se sont passées ailleurs : les PNJ d'ici n'en savent rien tant qu'un héros ne "
                 "les raconte pas.")
    return text


class Ears:
    """Relit les paroles des PNJ d'un tour."""

    def __init__(self, db: Any, snapshot: dict[str, Any], heard: str) -> None:
        self.gaps = {n["id"]: unknown(db, snapshot, n) for n in snapshot.get("present_npcs") or []}
        self.knows = {n["id"]: f"{n.get('knows') or ''} {n.get('secrets') or ''}".casefold() for n in snapshot.get("present_npcs") or []}
        self.said = (heard or "").casefold()
        seen = (snapshot["campaign"].get("director_meta") or {}).get("seen") or []
        self.saw = {n["id"] for n in snapshot.get("present_npcs") or [] if any(n["id"] in (e.get("saw") or []) for e in seen)}
        told = db.list_social_facts(snapshot["campaign"]["id"])
        self.told = {i for f in told for i in [*(f.get("heard_by") or {}), *(f.get("witness_npc_ids") or []), f.get("target_npc_id")]}

    def leak(self, npc_id: str, sentence: str) -> str:
        """Ce que la phrase révèle sans que ce PNJ puisse le savoir, ou ''."""
        if npc_id not in self.gaps:
            return ""
        if _YOU_DID.search(sentence) and npc_id not in self.saw and npc_id not in self.told and not re.search(_DEAD + r"|br[ûu]l|frapp|vol", self.said):
            return "il n'a rien vu de ce que les héros ont fait ailleurs"
        if _GUESS.search(sentence):
            return ""
        for e in self.gaps[npc_id]:
            first = (e.get("who") or "").split()[0] if e.get("who") else ""
            if (e.get("dead") and len(first) >= 3 and re.search(rf"\b{re.escape(first)}\b", sentence, re.I)
                    and re.search(rf"\b{_DEAD}\b", sentence, re.I) and first.casefold() not in self.said
                    and not re.search(rf"{re.escape(first.casefold())}[^.]*\bmort", self.knows[npc_id])):
                return f"il ignore que {e['what']}"
        return ""
