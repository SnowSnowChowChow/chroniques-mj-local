"""La fin de la partie. Le jeu constate qu'elle est jouée, le MJ raconte l'épilogue, puis la table se ferme sur un bilan.

`director_meta["ending"]` : {"kind", "stage", "since", "recap"}. Étapes : « proche » (la scène en cours se termine), « close »
(épilogue raconté, plus aucun tour), « libre » (la table a choisi de continuer : plus jamais de fin automatique).
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import consequences, guide
from .story_director import affirmed_clauses

HEADLINES = {
    "reussite": "Quête accomplie", "echec": "La menace l'a emporté", "abandon": "Une autre route", "mort": "Les héros sont tombés",
}
WAIT = 3  # Tours laissés à une conversation avant l'épilogue.
LINGER = 8  # Tours passés dans un dénouement sans combat, où les héros n'ont plus qu'à choisir, avant de conclure.
_DONE = re.compile(r"\bc['’]est\s+(?:fini|termin[ée])\b|\b(?:on|nous)\s+(?:rentr\w*\s+(?:chez\s+nous|à\s+la\s+maison)|s['’]en\s+va)\b|\b(?:fin|bout)\s+de\s+l['’](?:histoire|aventure)\b", re.IGNORECASE)
LOST_AFTER = 30  # Tours sans aucune découverte après une catastrophe : la quête est perdue pour de bon.

_ABANDON = re.compile(
    r"\b(?:abandonn\w*|laiss\w*\s+tomber|renonc\w*\s+à)\s+(?:définitivement\s+|pour\s+de\s+bon\s+)?(?:la|cette|notre)\s+(?:quête|mission|aventure|enquête|histoire)\b|"
    r"\b(?:quitt|part)\w*\s+[^.!?]{0,40}\bpour\s+(?:toujours|de\s+bon|ne\s+(?:plus\s+)?jamais\s+revenir)\b|"
    r"\b(?:on|je|nous)\s+(?:arrêt\w*|termin\w*|fini\w*)\s+(?:là\s+)?(?:l['’]aventure|la\s+partie|l['’]histoire)\b", re.IGNORECASE)


def state(camp: dict[str, Any]) -> dict[str, Any]:
    return dict((camp.get("director_meta") or {}).get("ending") or {})


def closed(camp: dict[str, Any]) -> bool:
    return state(camp).get("stage") == "close"


def public(camp: dict[str, Any]) -> dict[str, Any] | None:
    """Ce que les écrans montrent, une fois la partie close seulement."""
    end = state(camp)
    return end.get("recap") if end.get("stage") == "close" else None


def _write(db: Any, campaign_id: str, end: dict[str, Any], **more: Any) -> None:
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    db.update_campaign(campaign_id, {"director_meta": {**meta, **more, "ending": end}})


def fatal(db: Any, campaign_id: str) -> bool:
    """Tout le groupe vient de tomber. Est-ce la mort ? La première défaite se paie, la suivante tue, selon la sévérité."""
    camp = db.get_campaign(campaign_id) or {}
    meta = copy.deepcopy(camp.get("director_meta") or {})
    meta["defeats"] = int(meta.get("defeats", 0)) + 1
    limit = {"douce": 0, "dure": 1}.get(consequences.severity(), 2)
    dead = bool(limit) and meta["defeats"] >= limit and (meta.get("ending") or {}).get("stage") != "libre"
    if dead:
        meta["ending"] = {"kind": "mort", "stage": "proche", "since": int(meta.get("total_turns", 0))}
    db.update_campaign(campaign_id, {"director_meta": meta})
    return dead


def dead(camp: dict[str, Any]) -> bool:
    end = state(camp)
    return end.get("kind") == "mort" and end.get("stage") in ("proche", "close")


def judge(engine: Any, campaign_id: str, text: str = "") -> str:
    """Fin de tour : la quête principale est-elle réussie, perdue ou abandonnée ? La partie entre alors dans sa fin."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    if state(camp):
        return ""
    main = engine.director._main_quest(campaign_id)
    meta = camp.get("director_meta") or {}
    turn = int(meta.get("total_turns", 0))
    nodes = db.list_story_nodes(campaign_id)
    finals = [n for n in nodes if n["node_type"] == "climax"]
    found = sum(bool(c.get("found")) for n in nodes for c in n.get("clues") or [] if isinstance(c, dict))
    # Visiter, rencontrer ou vaincre, c'est encore avancer : seule une vraie panne compte.
    mark = [found, sum(n["status"] == "resolved" for n in nodes), sum(bool(l["discovered"]) for l in db.list_locations(campaign_id)),
            sum(bool(n.get("met_by_party")) for n in db.list_npcs(campaign_id)), len(meta.get("encounters_won") or [])]
    if mark != meta.get("progress"):
        meta = {**copy.deepcopy(meta), "progress": mark, "progress_turn": turn}
        db.update_campaign(campaign_id, {"director_meta": meta})
    kind = ""
    if (main and main["status"] == "completed") or (finals and all(n["status"] == "resolved" for n in finals)):
        kind = "reussite"
    elif main and main["status"] == "failed":
        kind = "echec"
    elif any(_ABANDON.search(c) for c in affirmed_clauses(text)):
        kind = "abandon"
    elif (any(c["status"] == "triggered" for c in db.list_threat_clocks(campaign_id))
          and turn - int(meta.get("progress_turn", turn)) >= LOST_AFTER
          and guide.helped(meta) >= 2  # Jamais perdu sans avoir été aidé : être bloqué n'est pas une défaite.
          and not any(n["status"] == "active" for n in finals)):
        kind = "echec"
    if kind:
        _write(db, campaign_id, {"kind": kind, "stage": "proche", "since": turn})
    return kind


def settle(engine: Any, campaign_id: str, text: str = "") -> list[str]:
    """Dénouement gagné sur place mais jamais conclu par le MJ : le jeu s'en charge après trois tours de calme."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    meta = camp.get("director_meta") or {}
    won = set(meta.get("encounters_won") or [])
    npcs = {n["name"].casefold(): n for n in db.list_npcs(campaign_id)}
    for node in db.list_story_nodes(campaign_id):
        if node["node_type"] != "climax" or node["status"] == "resolved" or node["status"] == "locked" and node["node_key"] not in won:
            continue
        foes = [str(e.get("name") if isinstance(e, dict) else e).casefold() for e in (node.get("encounter") or {}).get("enemies") or []]
        known = [npcs[f] for f in foes if f in npcs]
        beaten = node["node_key"] in won or bool(known) and not any(n["is_alive"] for n in known)
        choosing = bool(meta.get("endings")) and not foes and node["status"] == "active" and node["location_id"] == guide.home(camp)
        beaten = beaten or choosing
        calm = int(meta.get("final_calm", 0)) + 1 if beaten else 0
        if calm != int(meta.get("final_calm", 0)):
            db.update_campaign(campaign_id, {"director_meta": {**copy.deepcopy(meta), "final_calm": calm}})
        done = choosing and calm >= 3 and any(_DONE.search(c) for c in affirmed_clauses(text))  # « On rentre, c'est fini » : la table a choisi.
        if done or calm >= (LINGER if choosing else 3):
            facts = engine.director.resolve_node(campaign_id, node["id"])[1]
            return facts + engine.director._complete_main_quest(campaign_id)
    return []


def due(engine: Any, campaign_id: str, talking: bool) -> bool:
    """L'épilogue se raconte-t-il à ce tour ? Jamais en plein combat ; une conversation a encore quelques tours."""
    camp = engine.db.get_campaign(campaign_id) or {}
    end = state(camp)
    if end.get("stage") != "proche" or (camp.get("combat") or {}).get("active"):
        return False
    turn = int((camp.get("director_meta") or {}).get("total_turns", 0))
    return end["kind"] == "mort" or not talking or turn - int(end.get("since", turn)) >= WAIT


def _deeds(camp: dict[str, Any]) -> list[str]:
    deeds = (camp.get("director_meta") or {}).get("deeds") or []
    seen: list[str] = []
    for d in sorted(deeds, key=lambda d: -int(d.get("level", 0))):
        what = str(d.get("what") or "").strip()
        if what and what not in seen:
            seen.append(what)
    return seen[:5]


def _fallen(db: Any, campaign_id: str) -> list[str]:
    return [n["name"] for n in db.list_npcs(campaign_id) if not n["is_alive"] and n.get("met_by_party")][:8]


def prompt(engine: Any, campaign_id: str) -> str:
    """Consigne de l'épilogue, bâtie sur ce que les héros ont vraiment fait."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    kind = state(camp).get("kind", "reussite")
    npcs = [n for n in db.list_npcs(campaign_id) if n["is_alive"] and n.get("met_by_party")]
    near = sorted(npcs, key=lambda n: -abs(int(n.get("relation", 0))))[:4]
    how = {
        "reussite": "La quête principale est accomplie.",
        "echec": "La quête principale est perdue : la menace est allée jusqu'au bout.",
        "abandon": "Le groupe a tourné le dos à la quête : dis ce qu'elle est devenue sans lui.",
        "mort": "Tous les héros sont morts. Leur histoire s'arrête ici, avec dignité et sans détail cru.",
    }[kind]
    flags = {f["flag_key"] for f in db.list_story_flags(campaign_id)}
    planned = [str(e["text"]) for e in (camp.get("director_meta") or {}).get("endings") or [] if set(e.get("if") or []) <= flags]
    return (
        f"[ÉPILOGUE] C'EST LA FIN DE LA PARTIE. {how} Règle d'abord en une phrase ce que le joueur vient de faire, puis raconte l'épilogue "
        "au narrateur, en six à huit phrases : ce que deviennent les gens touchés, puis le lieu, puis chaque héros. Appuie-toi sur ces faits seulement. "
        "Personne ne change de camp dans l'épilogue : aucune trahison, aucune mort et aucun retournement qui n'a pas été joué. "
        + (f"Fin prévue par l'auteur, à suivre sauf si les héros ont fait autrement : {' '.join(planned)} " if planned else "")
        + (f"Actes marquants : {' ; '.join(_deeds(camp))}. " if _deeds(camp) else "")
        + (f"Morts : {', '.join(_fallen(db, campaign_id))}. " if _fallen(db, campaign_id) else "")
        + (f"Ils se souviendront : {', '.join(n['name'] + (' en bien' if int(n.get('relation', 0)) > 15 else ' en mal' if int(n.get('relation', 0)) < -15 else '') for n in near)}. " if near else "")
        + "Finis sur une dernière image. Aucune question, aucune nouvelle piste, aucune suggestion.")


def close(engine: Any, campaign_id: str, told: str) -> dict[str, Any]:
    """Épilogue raconté : la partie se ferme et le bilan s'affiche partout."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    end, meta = state(camp), camp.get("director_meta") or {}
    clues = [c for n in db.list_story_nodes(campaign_id) for c in n.get("clues") or [] if isinstance(c, dict)]
    places = db.list_locations(campaign_id)
    lost = end.get("kind") == "mort"
    recap = {
        "kind": end.get("kind", "reussite"), "headline": HEADLINES.get(end.get("kind", ""), HEADLINES["reussite"]), "title": camp.get("title", ""),
        "days": int(camp.get("day") or 1), "turns": int(meta.get("total_turns", 0)),
        "clues": [sum(bool(c.get("found")) for c in clues), len(clues)],
        "places": [sum(bool(p.get("discovered")) for p in places), len(places)],
        "deeds": _deeds(camp), "fallen": _fallen(db, campaign_id),
        "heroes": [{"name": p["name"], "level": int(p["level"]), "gold": int(p["gold"]), "alive": not lost} for p in db.list_players(campaign_id)],
        "text": told.strip()[:2500],
    }
    _write(db, campaign_id, {**end, "stage": "close", "recap": recap})
    return recap


def resume(engine: Any, campaign_id: str) -> list[str]:
    """« Continuer librement » : la table reprend. Des héros morts se réveillent, à un prix que le MJ raconte."""
    camp = engine.db.get_campaign(campaign_id) or {}
    end = state(camp)
    if end.get("stage") != "close":
        return []
    if end.get("kind") == "mort":
        pending = [*((camp.get("director_meta") or {}).get("pending_events") or []),
                   "[SURVIE] On les croyait morts : les héros se réveillent à 1 PV, dépouillés de quelque chose d'important. Montre où et par qui."]
        _write(engine.db, campaign_id, {**end, "stage": "libre"}, pending_events=pending[-4:])
        return engine.revive_downed(campaign_id)
    _write(engine.db, campaign_id, {**end, "stage": "libre"})
    return []
