"""Fin naturelle des dialogues.

Le moteur suit ce que chaque PNJ a déjà livré de sa fiche. Quand il n'a plus rien à apprendre, ou que l'échange tourne
en rond, il répond, prend congé selon son caractère et oriente vers la suite. Du neuf rouvre la conversation.
"""
from __future__ import annotations

import copy
import re
from typing import Any

SPIN = 3  # échanges de suite sans rien de neuf avant de conclure, même s'il reste des choses à dire
_EMPTY = {"vous", "vraiment", "alors", "encore", "quand", "comme", "chose", "quelque", "toujours", "jamais", "peut", "être", "faire",
          "autre", "autres", "chaque", "votre", "cette", "aussi", "même", "avant", "après", "dans", "avec", "pour", "sans", "plus",
          "mais", "leur", "leurs", "elle", "elles", "sont", "dont", "tout", "tous", "très", "depuis", "ceux", "celui", "était", "avait"}
NOTHING_MORE = "Il n'a pas d'autre information : il peut préciser ou donner son avis, jamais inventer un événement ou un témoignage."
_NEWS = ("🔎", "🗝️", "🗣️", "🤝", "🏷️")
_ASKING = re.compile(r"\b(?:interrog|demand|parl|question|discut|insist)\w*", re.I)


def _ideas(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{4,}", (text or "").lower()) if w not in _EMPTY}


_CHECK_WORDS = {w[:6] for w in (
    "persuasion intuition intimidation représentation investigation perception relation réussir jet condition lui parler demander "
    "dire pourquoi montrer prouver offrir gagner confiance concret concrète service bien donner promettre").split()}


def may_crack(npc: dict[str, Any], text: str, facts: list[str] | None = None) -> bool:
    """Le joueur a-t-il fait de quoi obtenir ce secret : un jet réussi, une vraie confiance, ou ce que la condition demande ?"""
    condition = npc.get("crack_condition") or ""
    if npc.get("secret_revealed") or not condition or any("RÉUSSITE" in f for f in facts or []):
        return True
    level = re.search(r"relation\s*(?:>=?|≥)\s*(\d+)", condition, re.I)
    if int(npc.get("relation", 0)) >= (int(level[1]) if level else 30):
        return True
    wanted = _ideas(condition) - _ideas(npc["name"])
    gestures = {"offrir": r"\b(?:offr|pai|donn)\w*", "promet": r"\b(?:prome|jure)\w*"}
    return bool((wanted - _CHECK_WORDS) & _ideas(text)) or any(
        k in wanted and re.search(p, text or "", re.I) for k, p in gestures.items())


def items(npc: dict[str, Any]) -> list[str]:
    """Une information par phrase de « knows »."""
    return [p.strip() for p in re.split(r"(?<=[.!?;])\s+", npc.get("knows") or "") if len(_ideas(p)) >= 1]


def _news(snapshot: dict[str, Any], db: Any, npc_id: str) -> list[int]:
    """Ce qui a pu changer depuis la dernière conversation : indices, étapes, secrets, faits appris, jour."""
    nodes = (snapshot.get("director") or {}).get("nodes") or []
    return [sum(bool(c.get("found")) for n in nodes for c in n.get("clues") or []),
            sum(n.get("status") == "resolved" for n in nodes),
            sum(bool(n.get("secret_revealed")) for n in snapshot.get("npcs") or []),
            len(db.list_social_facts(snapshot["campaign"]["id"], npc_id=npc_id)), int(snapshot["campaign"].get("day", 1))]


def _state(snapshot: dict[str, Any], db: Any, npc: dict[str, Any]) -> dict[str, Any]:
    saved = ((snapshot["campaign"].get("director_meta") or {}).get("talk") or {}).get(npc["id"]) or {}
    state = {"told": [], "heard": [], "turns": 0, "idle": 0, "closed": 0, "news": None, **copy.deepcopy(saved)}
    if state["news"] is not None and state["news"] != _news(snapshot, db, npc["id"]):
        state.update(turns=0, idle=0, closed=0)
    return state


def next_step(engine: Any, snapshot: dict[str, Any], npc: dict[str, Any]) -> dict[str, str]:
    """Vers qui ou vers où renvoyer : quelqu'un d'ici, puis un lieu connu et accessible où il reste à faire."""
    camp = snapshot["campaign"]
    talk = (camp.get("director_meta") or {}).get("talk") or {}
    captives = engine.captives(camp["id"])

    def useful(n: dict[str, Any]) -> bool:
        return (n["id"] != npc["id"] and n.get("is_alive", True) and n["id"] not in captives and int(n.get("relation", 0)) > -25
                and bool(items(n)) and len((talk.get(n["id"]) or {}).get("told") or []) < len(items(n))
                and not (talk.get(n["id"]) or {}).get("closed"))

    mate = next((n for n in snapshot["present_npcs"] if useful(n)), None)
    if mate:
        return {"who": mate["name"], "where": "", "say": f"{mate['name']}, ici même", "do": f"Parler à {mate['name']}"}
    here = camp.get("current_location_id")
    near = (snapshot.get("current_location") or {}).get("connections") or []
    todo = {n.get("location_id") for n in (snapshot.get("director") or {}).get("nodes") or [] if n.get("status") in ("active", "available")}
    places = [l for l in snapshot["locations"] if l["id"] != here and l.get("discovered")
              and engine.can_travel(camp["id"], l["id"])[0]]
    best = None
    for place in places:
        folk = next((n for n in snapshot["npcs"] if n["location_id"] == place["id"] and n.get("met_by_party") and useful(n)), None)
        folk = folk or next((n for n in snapshot["npcs"] if n["location_id"] == place["id"] and useful(n)
                             and int(place.get("danger_level", 1)) <= 1), None)
        rank = (place["id"] in todo) * 2 + bool(folk) * 2 + (place["id"] in near)
        if (place["id"] in todo or folk) and (best is None or rank > best[0]):
            best = (rank, place, folk)
    if not best:
        return {}
    _, place, folk = best
    return {"who": folk["name"] if folk else "", "where": place["name"],
            "say": (f"{folk['name']}, à trouver ici : {place['name']}" if folk else place["name"]), "do": f"Aller ici : {place['name']}"}


def plan(engine: Any, snapshot: dict[str, Any], npc: dict[str, Any], facts: list[str] | None = None) -> dict[str, Any]:
    """Où en est la conversation avec ce PNJ. `end` : '', 'close' (il conclut) ou 'closed' (il a déjà pris congé)."""
    state = _state(snapshot, engine.db, npc)
    known = items(npc)
    told = [known[i] for i in state["told"] if i < len(known)]
    left = [k for i, k in enumerate(known) if i not in state["told"]]
    fighting = bool((snapshot.get("combat") or {}).get("active")) or npc["id"] in engine.captives(snapshot["campaign"]["id"])
    won = any("RÉUSSITE" in f for f in facts or [])
    end = ""
    if not fighting and not won:
        if state["closed"]:
            end = "closed"
        elif state["idle"] >= SPIN or (not left and state["turns"] >= 2):
            end = "close"
    return {"npc": npc, "told": told, "left": left, "end": end, "step": next_step(engine, snapshot, npc) if end else {}}


def farewell(npc: dict[str, Any]) -> str:
    """« Prend congé : … » à la fin de `personality` : la façon de partir voulue par l'auteur du scénario."""
    m = re.search(r"prend\s+congé\s*:\s*(.+)$", npc.get("personality") or "", re.I | re.S)
    return m[1].strip(" .") if m else ""


def order(p: dict[str, Any]) -> str:
    """Consigne de fin, commune au récit et au dialogue direct."""
    if not p["end"]:
        return ""
    hides = p["npc"].get("secrets") and not p["npc"].get("secret_revealed")
    step = f" S'il y a une piste à donner et que c'est dans son intérêt, il renvoie vers : {p['step']['say']}." if p["step"] else ""
    if p["end"] == "close":
        manner = farewell(p["npc"])
        manner = f"de cette façon : {manner}" if manner else (
            "selon son caractère et son métier : il retourne à une occupation précise, s'excuse, s'impatiente ou souhaite bonne route")
        return ("n'a plus rien de neuf à apprendre. Il répond d'abord à la question en une phrase, puis il met LUI-MÊME fin à la "
                f"conversation, {manner}. Pas de nouvelle question, pas de résumé de ce qu'il a déjà dit, "
                "aucun fait ni lieu inventé pour meubler." + step
                + (" Un bref malaise laisse sentir qu'il tait quelque chose, sans dire quoi." if hides else ""))
    return ("a déjà pris congé et il est occupé. Il ne relance pas la conversation. Si on lui parle encore, il répond en une seule "
            "phrase courte et différente, en disant franchement qu'il ne sait rien de plus, sans rien inventer. Seul un fait nouveau, une preuve, un "
            "présent ou une vraie menace le fait revenir." + step)


def prompt(engine: Any, snapshot: dict[str, Any], facts: list[str]) -> str:
    """Lignes ajoutées à la scène pour les PNJ présents qui ont déjà parlé."""
    lines = []
    for npc in snapshot["present_npcs"]:
        p = plan(engine, snapshot, npc, facts)
        if p["end"]:
            lines.append(f"{npc['name']} {order(p)}")
        elif p["told"]:
            lines.append(f"{npc['name']} a DÉJÀ DIT : {' '.join(p['told'])}"
                         + (f" Il lui reste à dire, si on l'y amène : {' '.join(p['left'])}" if p["left"] else f" {NOTHING_MORE}"))
    return "\n💬 CONVERSATIONS : " + "\n".join(lines) if lines else ""


def record(engine: Any, before: dict[str, Any], messages: list[dict[str, Any]], facts: list[str], rolls: list[dict[str, Any]],
           plans: dict[str, str]) -> list[str]:
    """Après le tour : ce qui vient d'être livré, et si l'échange avance encore. Renvoie les PNJ qui ont pris congé."""
    db, cid = engine.db, before["campaign"]["id"]
    now = engine.get_snapshot(cid)
    speech: dict[str, str] = {}
    for m in messages:
        if m.get("role") == "npc":
            speech[m["speaker_id"]] = f"{speech.get(m['speaker_id'], '')} {m['text']}"
    moved = any(f.startswith(_NEWS) for f in facts) or any(r.get("success") for r in rolls)
    talk, left = {}, []
    for npc in before["present_npcs"]:
        if npc["id"] not in speech:
            continue
        state = _state(before, db, npc)
        mine = _ideas(npc["name"])
        wanted = [_ideas(i) - mine for i in items(npc)]
        heard = set(state["heard"]) | (_ideas(speech[npc["id"]]) & set().union(*wanted, set()))
        told = [i for i, w in enumerate(wanted) if i in state["told"] or (w and len(w & heard) >= max(1, 0.6 * len(w)))]
        fresh = moved or len(told) > len(state["told"])
        end = plans.get(npc["id"], "")
        talk[npc["id"]] = {
            "told": told, "heard": sorted(heard), "turns": state["turns"] + 1, "idle": 0 if fresh else state["idle"] + 1,
            "closed": 0 if moved else state["closed"] + bool(end), "news": _news(now, db, npc["id"])}
        if end and not moved:
            left.append(npc["id"])
    if talk:
        meta = copy.deepcopy((db.get_campaign(cid) or {}).get("director_meta") or {})
        meta["talk"] = {**(meta.get("talk") or {}), **talk}
        db.update_campaign(cid, {"director_meta": meta})
    return left


def suggestions(offered: list[str], gone: list[dict[str, Any]], steps: list[dict[str, str]]) -> list[str]:
    """Ne propose plus d'interroger celui qui vient de prendre congé, mais la suite."""
    names = [w for n in gone for w in (n["name"].casefold(), n["name"].split()[0].casefold())]
    kept = [s for s in offered if not (_ASKING.search(s) and any(re.search(rf"\b{re.escape(w)}\b", s.casefold()) for w in names))]
    ahead = [s["do"] for s in steps if s and s["do"] not in kept]
    return list(dict.fromkeys(ahead + kept))[:4] if gone else offered
