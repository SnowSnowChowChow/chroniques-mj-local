"""Guider sans décider : le but du moment, les chemins ouverts et le coup de pouce quand le groupe est bloqué.

Tout vient de l'état du scénario, quel qu'il soit : aucune règle ici ne connaît une histoire en particulier.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import visible
from .story_director import _RE_LOST, home

STUCK = 6  # tours de suite sans rien découvrir avant qu'on aide le groupe
LOST = 2  # s'il dit lui-même qu'il est perdu, on n'attend pas
_TALK = re.compile(r"persuasion|intuition|intimidation|tromperie|repr[ée]sentation", re.I)
_TU = re.compile(r"\b(?:tu|te|toi|ton|ta|tes)\b|\bt['’]", re.I)


def to(name: str) -> str:
    """« Les Quais » → « aux Quais » : le lieu après « aller »."""
    for article, short in (("Les ", "aux "), ("Le ", "au "), ("La ", "à la "), ("L'", "à l'"), ("L’", "à l'")):
        if name.startswith(article):
            return short + name[len(article):]
    first = re.match(r"\w*", name.casefold())[0]
    if re.fullmatch(r"mairie|ferme|forêt|salle|place|chapelle|tour|grotte|caverne|boutique|maison|cour|cave|crypte|porte|taverne|gare|prison|rue|plage", first):
        return f"à la {name}"
    if re.fullmatch(r"auberge|église|hospice|hôpital|entrée|atelier|école|épicerie|étable|observatoire|infirmerie", first):
        return f"à l'{name}"
    if re.fullmatch(r"temple|campement|camp|port|marché|bric|moulin|château|cimetière|tombeau|puits|pont|quai|village|manoir|palais|donjon|hangar|sanctuaire|bar", first):
        return f"au {name}"
    return f"à cet endroit : {name}"


def familiar(npc: dict[str, Any]) -> bool:
    """Tutoie-t-il les héros ? Sa façon de prendre congé le dit."""
    said = re.search(r"prend\s+congé\s*:\s*(.+)$", npc.get("personality") or "", re.I | re.S)
    return bool(re.search(r"\btutoie", npc.get("personality") or "", re.I) or said and _TU.search(said[1]))


def ways(engine: Any, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Les sorties d'ici, dans les deux sens, sans celles que l'histoire tient encore fermées."""
    here = snapshot.get("current_location") or {}
    if not here:
        return []
    return [l for l in snapshot["locations"] if l["id"] != here["id"]
            and (l["id"] in (here.get("connections") or []) or here["id"] in (l.get("connections") or []))
            and not engine.director.is_sealed(snapshot["campaign"]["id"], l)]


def directions(places: list[dict[str, Any]]) -> str:
    """Les passages, dits par le MJ : le récit seul oublie parfois d'en nommer."""
    names = [l["name"] for l in places]
    return f"D'ici, vous pouvez aller : {' ou '.join(filter(None, [', '.join(names[:-1]), names[-1]]))}." if names else "Aucun passage ne s'ouvre d'ici pour l'instant."


def goal(snapshot: dict[str, Any]) -> str:
    """Le but du moment : le premier objectif du scénario qui n'est pas encore rempli."""
    meta = snapshot["campaign"].get("director_meta") or {}
    flags = {f["flag_key"] for f in (snapshot.get("director") or {}).get("flags") or []}
    steps = meta.get("goals") or []
    reached = max((i + 1 for i, step in enumerate(steps) if step.get("flag") in flags), default=0)
    if reached < len(steps):  # Une étape sautée est derrière le groupe : on n'y revient pas.
        return str(steps[reached].get("text") or "")
    main = next((q for q in snapshot.get("quests") or [] if q.get("giver_npc_id") != "mj_improvise" and q.get("status") == "active"), None)
    if not main or meta.get("goals"):
        return ""
    return str(main.get("description") or "").strip() or main["title"]


def goals_seen(snapshot: dict[str, Any]) -> list[str]:
    """Les buts déjà affichés aux joueurs, celui du moment compris."""
    steps = [str(s.get("text") or "") for s in (snapshot["campaign"].get("director_meta") or {}).get("goals") or []]
    now = goal(snapshot)
    return steps[:steps.index(now) + 1] if now in steps else [*steps, now]


def public(engine: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Ce que montrent la télé et les téléphones. `more` : il existe d'autres sorties, que personne n'a encore nommées."""
    if snapshot.get("ending"):
        return {"goal": "", "ways": [], "more": False}
    fighting = bool((snapshot.get("combat") or {}).get("active"))
    known = {p["id"] for p in snapshot["atlas"]["places"]}
    exits = [] if fighting else ways(engine, snapshot)
    named = [{"id": l["id"], "name": l["name"]} for l in exits if l["id"] in known]
    return {"goal": goal(snapshot), "ways": named, "more": len(named) < len(exits)}


# ===================== LA SUITE =====================


def _gives(node: dict[str, Any]) -> set[str]:
    return {*(node.get("unlock_flags") or []), *(c.get("flag") for c in node.get("clues") or [] if isinstance(c, dict))} - {"", None}


def _next_scene(nodes: list[dict[str, Any]], flags: set[str], known: set[str], here: str = "") -> dict[str, Any] | None:
    """La scène qui rapproche du dénouement : lui-même s'il est ouvert, sinon celle qui livre ce qui manque."""
    final = next((n for n in nodes if n["node_type"] == "climax" and n["status"] != "resolved"), None)
    seen: set[str] = set()
    target = final
    while target and target["status"] == "locked" and target["id"] not in seen:
        seen.add(target["id"])
        missing = set(target.get("required_flags") or []) - flags
        givers = [n for n in nodes if n["id"] not in seen and n["status"] != "resolved" and missing & _gives(n)]
        target = min(givers, key=lambda n: (n["status"] == "locked", n["location_id"] != here, n["location_id"] not in known), default=None)
    return target if target and target["status"] != "locked" else None


def _hop(engine: Any, snapshot: dict[str, Any], place_id: str) -> dict[str, Any] | None:
    """La prochaine étape vers ce lieu : lui-même si l'on peut s'y rendre, sinon le premier passage inconnu du chemin."""
    cid = snapshot["campaign"]["id"]
    places = {l["id"]: l for l in snapshot["locations"]}
    if place_id in places and engine.can_travel(cid, place_id)[0]:
        return places[place_id]
    here = home(snapshot["campaign"])
    before, queue = {here: ""}, [here]
    while queue:
        now = queue.pop(0)
        for l in places.values():
            if l["id"] not in before and (l["id"] in (places.get(now, {}).get("connections") or []) or now in (l.get("connections") or [])):
                before[l["id"]] = now
                queue.append(l["id"])
    path, step = [], place_id
    while step and step in before:
        path.append(step)
        step = before[step]
    return next((places[p] for p in reversed(path) if p != here and not places[p]["discovered"]
                 and not engine.director.is_sealed(cid, places[p])), None)


def lead(engine: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Le prochain pas concret : {'place', 'who', 'search'}. Vide si plus rien n'attend le groupe."""
    camp, here = snapshot["campaign"], home(snapshot["campaign"])
    nodes = (snapshot.get("director") or {}).get("nodes") or []
    flags = {f["flag_key"] for f in (snapshot.get("director") or {}).get("flags") or []}
    known = {l["id"] for l in snapshot["locations"] if l.get("discovered")}
    left = [n for n in nodes if n["status"] in ("active", "available") and n.get("location_id")
            and (n["node_type"] == "climax" or any(isinstance(c, dict) and not c.get("found") for c in n.get("clues") or []))]
    target = _next_scene(nodes, flags, known, here)
    if not target or not target.get("location_id"):
        target = min(left, key=lambda n: (n["location_id"] != here, n["location_id"] not in known), default=None)
    if not target:
        return {}
    if target["location_id"] != here:
        place = _hop(engine, snapshot, target["location_id"])
        return {"place": place, "who": None, "search": False} if place else {}
    missing = set().union(*(set(n.get("required_flags") or []) for n in nodes if n["node_type"] == "climax")) - flags
    clues = [c for c in target.get("clues") or [] if isinstance(c, dict) and not c.get("found")]
    clue = next((c for c in clues if c.get("flag") in missing), clues[0] if clues else None)
    held = engine.captives(camp["id"])
    folk = [n for n in snapshot.get("present_npcs") or [] if n["id"] not in held and not visible.unnoticed(n)]
    # Celui dont l'indice dit le nom, entier ou en partie : « Joshua avoue » désigne Joshua Tavel.
    said = set(re.findall(r"[^\W\d_]{3,}", str((clue or {}).get("text") or ""))) - {"Les", "Une", "Des", "Père", "Mère", "Dame", "Maître", "Frère", "Sœur"}
    match = {n["id"]: len(said & {w for w in re.findall(r"[^\W\d_]{3,}", n["name"]) if w[0].isupper()}) for n in folk}
    named = max((n for n in folk if match[n["id"]]), key=lambda n: match[n["id"]], default=None)
    if clue and _TALK.search(str(clue.get("skill") or "")) and folk:
        return {"place": None, "who": named or folk[0], "search": False}
    return {"place": None, "who": None, "search": bool(clue)}


def advice(step: dict[str, Any], *, tu: bool = False, speaker: str = "") -> str:
    """Le pas suivant, en une phrase que n'importe qui peut dire."""
    if not step:
        return ""
    if step.get("place"):
        return f"{'Va' if tu else 'Allez'} {to(step['place']['name'])}, c'est là que se trouve la suite."
    if step.get("who"):
        name = step["who"]["name"]
        if name == speaker:
            return "Pose-moi franchement tes questions, je sais encore des choses." if tu else "Posez-moi franchement vos questions, je sais encore des choses."
        return f"{'Interroge' if tu else 'Interrogez'} {name}, qui n'a pas encore tout dit."
    if step.get("search"):
        return f"{'Fouille' if tu else 'Fouillez'} bien cet endroit, il reste quelque chose à trouver ici."
    return f"Tout se règle ici, maintenant : {'décide' if tu else 'décidez'} ce que {'tu fais' if tu else 'vous faites'}."


def hint(step: dict[str, Any], *, tu: bool = False, speaker: str = "") -> str:
    """Le même pas, seulement suggéré : au groupe de faire le lien."""
    if not step:
        return ""
    if step.get("place"):
        name = step["place"]["name"]
        name = re.sub(r"^(?:Les?|La)\s", lambda m: m[0].lower(), name)
        name = re.sub(r"^L(?=['’])", "l", name)
        return f"Et {name}, {'tu y as' if tu else 'vous y avez'} pensé ?"
    if step.get("who"):
        name = step["who"]["name"]
        if name == speaker:
            return f"{'Tu ne m’as' if tu else 'Vous ne m’avez'} peut-être pas tout demandé."
        return f"{name} n'a pas l'air tranquille."
    if step.get("search"):
        return "Cet endroit n'a pas encore montré tout ce qu'il cache."
    return "Il va bien falloir que ça se termine, d'une façon ou d'une autre."


# ===================== GROUPE BLOQUÉ =====================


def _mark(engine: Any, cid: str) -> list[int]:
    """Tout ce qui compte comme une avancée, y compris une visite, une rencontre ou un fait appris."""
    db = engine.db
    camp = db.get_campaign(cid) or {}
    nodes = db.list_story_nodes(cid)
    talk = (camp.get("director_meta") or {}).get("talk") or {}
    return [sum(bool(c.get("found")) for n in nodes for c in n.get("clues") or [] if isinstance(c, dict)),
            sum(n["status"] == "resolved" for n in nodes), sum(bool(l["discovered"]) for l in db.list_locations(cid)),
            sum(bool(n.get("met_by_party")) for n in db.list_npcs(cid)), sum(len(t.get("told") or []) for t in talk.values()),
            len((camp.get("director_meta") or {}).get("encounters_won") or []), len(db.list_story_flags(cid))]


def follow(engine: Any, cid: str) -> int:
    """Fin de tour : depuis combien de tours le groupe n'avance plus."""
    meta = copy.deepcopy((engine.db.get_campaign(cid) or {}).get("director_meta") or {})
    mark = _mark(engine, cid)
    book = meta.get("stuck") or {"mark": mark, "turns": -1, "helped": 0}
    fresh = book["mark"] != mark
    meta["stuck"] = {"mark": mark, "turns": 0 if fresh else int(book["turns"]) + 1, "helped": 0 if fresh else int(book["helped"])}
    engine.db.update_campaign(cid, {"director_meta": meta})
    return meta["stuck"]["turns"]


def helped(meta: dict[str, Any]) -> int:
    """Coups de pouce donnés depuis la dernière avancée."""
    return int((meta.get("stuck") or {}).get("helped", 0))


def _helper(engine: Any, snapshot: dict[str, Any], prefer: str = "") -> dict[str, Any] | None:
    """Qui, ici, peut sortir le groupe de l'impasse : jamais un ennemi, un prisonnier ou l'adversaire du dénouement."""
    held = engine.captives(snapshot["campaign"]["id"])
    foes = {str(e.get("name") if isinstance(e, dict) else e).casefold() for n in (snapshot.get("director") or {}).get("nodes") or []
            for e in (n.get("encounter") or {}).get("enemies") or []}
    folk = [n for n in snapshot.get("present_npcs") or [] if n["id"] not in held and n["name"].casefold() not in foes
            and int(n.get("relation", 0)) >= 0 and not visible.unnoticed(n)]
    return next((n for n in folk if n["id"] == prefer), folk[0] if folk else None)


def nudge(engine: Any, snapshot: dict[str, Any], speaker: str = "", text: str = "") -> dict[str, Any] | None:
    """Le groupe tourne en rond : {'npc', 'text'}. Sans personne pour parler, `npc` est vide et le MJ le dit hors de l'histoire.

    D'abord une allusion ; le conseil clair ne vient que si elle n'a pas suffi, ou si les joueurs disent eux-mêmes qu'ils sont perdus.
    """
    camp = snapshot["campaign"]
    book = (camp.get("director_meta") or {}).get("stuck") or {}
    times = int(book.get("helped", 0))
    lost = bool(_RE_LOST.search(text or ""))
    if (int(book.get("turns", 0)) < (LOST if lost else STUCK * (times + 1)) or (snapshot.get("combat") or {}).get("active") or snapshot.get("ending")
            or any("Prisonnier" in (p.get("conditions") or []) for p in snapshot["players"])):
        return None
    step = lead(engine, snapshot)
    if not step:
        return None
    npc = _helper(engine, snapshot, speaker)
    if npc:
        tu = familiar(npc)
        if not times and not lost:
            return {"npc": npc, "text": hint(step, tu=tu, speaker=npc["name"])}
        opening = (("Écoute-moi bien, tu perds du temps." if tu else "Écoutez-moi bien, vous perdez du temps.") if times <= 1
                   else ("Ça suffit, le temps presse !" if times == 2 else "Je le répète, et c'est sérieux."))
        return {"npc": npc, "text": f"{opening} {advice(step, tu=tu, speaker=npc['name'])}"}
    return {"npc": None, "text": f"Petit coup de pouce, hors de l'histoire. {advice(step) if times or lost else hint(step)}"}


def note_help(engine: Any, cid: str) -> None:
    meta = copy.deepcopy((engine.db.get_campaign(cid) or {}).get("director_meta") or {})
    book = meta.get("stuck") or {"mark": _mark(engine, cid), "turns": 0, "helped": 0}
    meta["stuck"] = {**book, "helped": int(book.get("helped", 0)) + 1}
    engine.db.update_campaign(cid, {"director_meta": meta})


# ===================== CHACUN À SA PLACE =====================


def _cast(node: dict[str, Any], npcs: list[dict[str, Any]], needs: dict[str, Any]) -> list[dict[str, Any]]:
    """Ceux sans qui cette scène ne peut pas se jouer."""
    names = {str(n).casefold() for n in needs.get(node["node_key"]) or []}
    names |= {str(e.get("name") if isinstance(e, dict) else e).casefold() for e in (node.get("encounter") or {}).get("enemies") or []}
    if node["node_type"] == "climax":  # « Rodrik attend devant la sortie » : le résumé du dénouement met ses acteurs en tête de phrase.
        opening = [s.strip().casefold() for s in re.split(r"(?<=[.!?:])\s+", node.get("summary") or "")]
        names |= {n["name"].casefold() for n in npcs if len(n["name"].split()[0]) >= 3
                  and any(re.match(rf"{re.escape(n['name'].casefold())}\b|{re.escape(n['name'].split()[0].casefold())}\s+[a-zà-ÿ]", s) for s in opening)}
    return [n for n in npcs if n["name"].casefold() in names]


def gather(engine: Any, cid: str, place_id: str) -> list[str]:
    """Amène dans ce lieu ceux dont la scène a besoin, une seule fois par scène. Renvoie les noms de ceux qui viennent d'y être mis.

    Jamais un mort, un prisonnier ou quelqu'un que les joueurs ont en ce moment sous les yeux ailleurs.
    """
    db = engine.db
    camp = db.get_campaign(cid) or {}
    meta = copy.deepcopy(camp.get("director_meta") or {})
    done = list(meta.get("gathered") or [])
    npcs, held = db.list_npcs(cid), engine.captives(cid)
    here = camp.get("current_location_id", "")
    came: list[str] = []
    for node in db.list_story_nodes(cid):
        if node["location_id"] != place_id or node["status"] not in ("active", "available") or node["node_key"] in done:
            continue
        cast = _cast(node, npcs, meta.get("needs") or {})
        if not cast:
            continue
        for n in cast:
            if n["is_alive"] and n["id"] not in held and n["location_id"] != place_id and n["name"] not in came and (
                    n["location_id"] != here or here != place_id):
                db.update_npc(n["id"], {"location_id": place_id})
                came.append(n["name"])
        done.append(node["node_key"])
    if done != list(meta.get("gathered") or []):
        meta["gathered"] = done
        db.update_campaign(cid, {"director_meta": meta})
    return came


def turn_over(engine: Any, cid: str) -> int:
    """Fin de tour : compte la panne, et fait entrer celui dont la scène d'ici vient d'avoir besoin."""
    came = gather(engine, cid, home(engine.db.get_campaign(cid) or {}))
    if came:
        meta = copy.deepcopy((engine.db.get_campaign(cid) or {}).get("director_meta") or {})
        who = ", ".join(came)
        meta["pending_events"] = [*(meta.get("pending_events") or []),
                                  f"[ARRIVÉE] {who} arrive ici à pied, par le chemin d'accès : montre d'abord ses pas ou sa voix, puis fais-le entrer et parler."][-4:]
        engine.db.update_campaign(cid, {"director_meta": meta})
    return follow(engine, cid)
