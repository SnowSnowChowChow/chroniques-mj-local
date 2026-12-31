"""Fin naturelle des dialogues.

Le moteur suit ce que chaque PNJ a déjà livré de sa fiche : une information à la fois, et le secret par morceaux, un par vraie
raison de parler. Dès que tout le secret est dit, ou qu'il n'a plus rien à apprendre, il prend congé dans la même réplique.
Du neuf rouvre la conversation.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import guide, souls, visible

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


_HEART = re.compile(r"\b(?:respect|empathi|rassur|douceur|gentil|bienveill|confiance|juger|écout|compassion|prom(?:ettre|esse))\w*", re.I)
_KIND = re.compile(r"\b(?:jure|promet\w*|promesse|juger\w*|juge\s+pas|rassur\w*|comprend\w*|confiance|n['’](?:aie|ayez)\s+pas\s+peur|rien\s+à\s+craindre|"
                   r"(?:vais|allons|veux|voulons|peux|pouvons|on\s+va)\s+(?:\w+\s+)?(?:t['’]|vous\s+)?(?:aider|protéger))", re.I)


_SOCIAL = ("persuasion", "intimidation", "tromperie", "représentation")


def _won_over(npc: dict[str, Any], facts: list[str] | None) -> bool:
    """Un jet réussi pour le convaincre, lui. Un prix bien négocié n'achète que la chose, et bien fouiller la salle ne fait avouer personne."""
    facts = facts or []
    if any(f.startswith(("🪙", "🤝")) for f in facts):
        return False
    swayed = [f for f in facts if f.startswith("🗨️") and "se laisse convaincre" in f]
    if swayed:
        return any(npc["name"] in f for f in swayed)
    condition = (npc.get("crack_condition") or "").casefold()
    for f in facts:
        skill = re.search(r"jet d[e'’]\s*([^\W\d_]+)", f, re.I)
        if "RÉUSSITE" in f and skill and (skill[1].casefold() in _SOCIAL or skill[1].casefold() in condition):
            return True
    return False


def parts(npc: dict[str, Any]) -> list[str]:
    """Son secret en morceaux, un par phrase, trois au plus. Une phrase trop courte pour être une révélation suit la précédente."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", (npc.get("secrets") or "").strip()):
        if out and (len(_ideas(sentence)) < 3 or len(out) >= 3):
            out[-1] += " " + sentence
        elif sentence:
            out.append(sentence)
    return out


def may_crack(npc: dict[str, Any], text: str, facts: list[str] | None = None) -> bool:
    """Le joueur a-t-il fait de quoi obtenir ce secret : un jet réussi, une vraie confiance, ou ce que la condition demande ?"""
    if npc.get("secret_revealed") or _won_over(npc, facts):
        return True
    return _deserved(npc, text)


def _deserved(npc: dict[str, Any], text: str) -> bool:
    """Sans dé : sa confiance gagnée, ou ce qu'il attendait. Même confiant, il faut lui avoir demandé quelque chose."""
    condition = npc.get("crack_condition") or ""
    level = re.search(r"relation\s*(?:>=?|≥)\s*(\d+)", condition, re.I)
    if int(npc.get("relation", 0)) >= (int(level[1]) if level else 30) and souls.asking(text):
        return True
    wanted = _ideas(condition) - _ideas(npc["name"])
    gestures = {"offrir": r"\b(?:offr|pai|donn)\w*", "promet": r"\b(?:prome|jure)\w*"}
    if _HEART.search(condition) and _KIND.search(text or ""):
        return True  # Il attendait qu'on soit bon avec lui, et on vient de l'être.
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
    state = {"told": [], "heard": [], "turns": 0, "idle": 0, "closed": 0, "news": None, "owed": 0, "given": [], "bared": 0, "trust": False,
             **copy.deepcopy(saved)}
    if state["news"] is not None and state["news"] != _news(snapshot, db, npc["id"]):
        # Du neuf : il y réagit vraiment une fois, puis reprend sa phrase s'il n'a toujours rien à apprendre.
        state.update(turns=min(state["turns"], 1), idle=min(state["idle"], SPIN - 1), closed=0)
    return state


def next_step(engine: Any, snapshot: dict[str, Any], npc: dict[str, Any]) -> dict[str, str]:
    """Vers qui ou vers où renvoyer : quelqu'un d'ici, puis un lieu connu et accessible où il reste à faire."""
    camp = snapshot["campaign"]
    talk = (camp.get("director_meta") or {}).get("talk") or {}
    captives = engine.captives(camp["id"])

    def useful(n: dict[str, Any]) -> bool:
        return (n["id"] != npc["id"] and n.get("is_alive", True) and n["id"] not in captives and int(n.get("relation", 0)) > -25
                and bool(items(n)) and len((talk.get(n["id"]) or {}).get("told") or []) < len(items(n))
                and not visible.unnoticed(n) and not (talk.get(n["id"]) or {}).get("closed"))

    mate = next((n for n in snapshot["present_npcs"] if useful(n)), None)
    if mate:
        return {"who": mate["name"], "where": "", "say": f"{mate['name']}, ici même", "do": f"Parler à {mate['name']}"}
    here = camp.get("current_location_id")
    near = (snapshot.get("current_location") or {}).get("connections") or []
    todo = {n.get("location_id") for n in (snapshot.get("director") or {}).get("nodes") or [] if n.get("status") in ("active", "available")}
    places = [l for l in snapshot["locations"] if l["id"] != here and (l.get("discovered") or l["id"] in near)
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


def _about(text: str, known: list[str], npc: dict[str, Any]) -> bool:
    """La question porte-t-elle sur l'une de ces informations ?"""
    said = _ideas(text) - _ideas(npc["name"])
    names = {w.casefold() for w in re.findall(r"\w{4,}", text or "")} - {w.casefold() for w in re.findall(r"\w{4,}", npc["name"])}
    return any(len(said & _ideas(k)) >= 2 or any(w.casefold() in names for w in re.findall(r"(?<=\s)[A-ZÀ-Ý][\w-]{3,}", k)) for k in known)


def stock(p: dict[str, Any]) -> str:
    """Sa phrase de fin, toujours la même. Écrite par le jeu, jamais par le modèle. Celle de l'auteur se suffit ; à défaut, il laisse une
    piste, pas une consigne : c'est au groupe de décider où aller."""
    npc, step = p["npc"], p.get("step") or {}
    own = " ".join(q.strip() for q in re.findall(r"«([^»]+)»", farewell(npc)))
    if own:
        return own
    line = "J'ai dit tout ce que je savais."
    if step and int(npc.get("relation", 0)) >= 0:
        if step.get("who"):
            line += f" {step['who']} en sait peut-être plus que moi."
        elif step.get("where"):
            line += f" Il reste sûrement des choses à voir {guide.to(step['where'])}."
    return line


def plan(engine: Any, snapshot: dict[str, Any], npc: dict[str, Any], facts: list[str] | None = None, text: str = "") -> dict[str, Any]:
    """Où en est la conversation avec ce PNJ. `end` : '', 'last' (il dit ce qui lui restait, puis s'en va), 'close' (il conclut)
    ou 'closed' (il a déjà pris congé).

    `line` : la phrase que le jeu lui fait dire. `mute` : elle suffit, le modèle n'est pas consulté.
    `give` : ce qu'il livre à cette réplique. `secret` : on a fait de quoi l'obtenir, il en avoue un morceau, `avow`. `whole` : c'est le
    dernier. `mood` : comment il se tient.
    """
    state = _state(snapshot, engine.db, npc)
    known = items(npc)
    told = [known[i] for i in state["told"] if i < len(known)]
    left = [k for i, k in enumerate(known) if i not in state["told"]]
    if (snapshot["campaign"].get("director_meta") or {}).get("ending"):
        known, left = [], []  # L'affaire est réglée : il réagit à la fin, il ne ressort plus les pistes du début.
    fighting = bool((snapshot.get("combat") or {}).get("active"))
    held = npc["id"] in engine.captives(snapshot["campaign"]["id"])  # Un prisonnier avoue, mais il ne prend pas congé.
    won = _won_over(npc, facts)
    about = [k for k in left if _about(text, [k], npc)] if text else []
    hides = bool(npc.get("secrets")) and not npc.get("secret_revealed")
    # Un indice trouvé à ce tour a pu percer son secret : il doit quand même le dire de sa bouche.
    pierced = any(f.startswith("🗝️ Secret percé") and npc["name"] in f for f in facts or [])
    earned = pierced or hides and (state["owed"] or may_crack(npc, text, facts) or state["trust"] and souls.asking(text))
    secret = bool(npc.get("secrets")) and not fighting and bool(earned)
    whole = parts(npc)
    bared = min(int(state["bared"]), max(0, len(whole) - 1))
    # Un dé ou une bonne raison ne vaut qu'un morceau : la suite se gagne en continuant à lui parler.
    avow = (" ".join(whole[bared:]) if pierced else whole[bared]) if secret and whole else ""
    last = bool(secret) and (pierced or bared >= len(whole) - 1)
    shut = bool(state["closed"]) and not won
    give, teased = souls.share(npc, state, left, about, text, won)
    if secret:
        give, teased = [], ""  # Son aveu suffit : le reste attendra qu'on le lui demande.
    elif shut:
        give = (about + [k for k in left if k not in about])[:2] if about or souls.asking(text) else []  # Il finit en une fois.
    hears = souls.informs(text) and not secret and state["idle"] < SPIN + 2  # On lui apprend quelque chose : il y réagit avant tout.
    bare = not npc.get("secrets") or bool(npc.get("secret_revealed"))
    end = ""
    if fighting or held or hears or secret and not last:
        pass
    elif secret and shut or give and shut and not (bare and len(give) == len(left)):
        pass  # Il a déjà pris congé et répond encore : il ne répète pas son adieu à chaque réplique.
    elif secret or give and len(give) == len(left) and bare and (souls.asking(text) or state["turns"] >= 1):
        end = "last"
    elif not give and not won:
        if shut:
            end = "closed"
        elif state["idle"] >= SPIN or not left and (state["turns"] >= 2 or bare and state["turns"] >= 1):
            end = "close"
    if end:
        teased = ""
    p = {"npc": npc, "told": told, "left": left, "end": end, "step": next_step(engine, snapshot, npc) if end else {}, "line": "", "mute": False,
         "give": give, "secret": secret, "avow": avow, "whole": last, "bared": whole[:bared], "deserved": bool(state["trust"]) or _deserved(npc, text),
         "names": [n["name"] for n in snapshot["npcs"] if n["id"] != npc["id"]] + [l["name"] for l in snapshot["locations"]
                                                                                   if l["id"] != snapshot["campaign"].get("current_location_id")],
         "mood": souls.manner(npc, state, teased, hides and not secret, text,
                              any("ne marche pas" in f and npc["name"] in f for f in facts or []), bool(state["bared"]))}
    if end:
        p["line"] = stock(p)
        spoken = told + ([npc["secrets"]] if npc.get("secret_revealed") and npc.get("secrets") else [])
        p["mute"] = end == "closed" and not _about(text, spoken, npc) and not weighty(facts)
    return p


def weighty(facts: list[str] | None) -> bool:
    """Un jet, un cadeau, une menace ou un acte : il réagit pour de vrai, il ne répète pas sa phrase."""
    return any(f.startswith(("🎲", "🗨️", "⚖️", "🎁", "🪙", "🤝", "🔎", "😠")) or "ÉCHEC" in f or "RÉUSSITE" in f for f in facts or [])


def confesses(npc: dict[str, Any], line: str, part: str = "") -> bool:
    """Ses paroles reprennent-elles l'essentiel de son secret, ou de ce morceau ?"""
    secret = _ideas(part or npc.get("secrets") or "") - _ideas(npc["name"])
    return bool(secret) and len(secret & _ideas(line)) >= min(len(secret), max(3, 0.3 * len(secret)))


def delivered(p: dict[str, Any], line: str, some: bool = False) -> bool:
    """A-t-il vraiment dit tout ce qu'il avait à dire (`some` : au moins une partie) ? Sinon il ne prend pas congé : l'information serait perdue."""
    if p["secret"]:
        return confesses(p["npc"], line, p["avow"])
    said, mine = _ideas(line), _ideas(p["npc"]["name"])
    return (any if some else all)(len((_ideas(k) - mine) & said) >= max(1, 0.35 * len(_ideas(k) - mine)) for k in p["give"])


_TOLD = re.compile(r"^(.{2,40}?)\s+(?:avoue|révèle|raconte|explique|confie|reconnaît|dit|apprend)\s+qu(?:e\s|['’])(.+)$", re.I | re.S)


def heard(clue: str, said: str) -> bool:
    """« Odeline avoue que… » : l'indice ne compte que si la table l'a entendu. Le MJ le note parfois sans que personne ne l'ait dit."""
    m = _TOLD.match(clue or "")
    if not m:
        return True
    told = _ideas(m[2]) - _ideas(m[1])
    return len(told & _ideas(said)) >= max(1, 0.35 * len(told))


def farewell(npc: dict[str, Any]) -> str:
    """« Prend congé : … » à la fin de `personality` : la façon de partir voulue par l'auteur du scénario."""
    m = re.search(r"prend\s+congé\s*:\s*(.+)$", npc.get("personality") or "", re.I | re.S)
    return m[1].strip(" .") if m else ""


def order(p: dict[str, Any], direct: bool = False) -> str:
    """Consigne de fin, commune au récit et au dialogue direct, où le jeu ajoute lui-même la phrase de congé."""
    if p["end"] in ("", "last"):
        return ""  # Il a encore quelque chose à livrer : la phrase de congé vient juste après.
    if direct:
        return ("n'a plus rien de neuf à apprendre. Il répond à la question en UNE phrase courte et claire, d'après ce qu'il sait vraiment ; s'il ne "
                "sait pas, il le dit. Pas de question, pas d'adieu, pas d'énigme, aucun fait inventé.")
    hides = p["npc"].get("secrets") and not p["npc"].get("secret_revealed")
    step = f" S'il y a une piste à donner et que c'est dans son intérêt, il renvoie vers : {p['step']['say']}." if p["step"] else ""
    if p["end"] == "close":
        manner = farewell(p["npc"])
        manner = f"de cette façon : {manner}" if manner else (
            "selon son caractère et son métier : il retourne à une occupation précise, s'excuse, s'impatiente ou souhaite bonne route")
        return ("n'a plus rien de neuf à apprendre. Il répond d'abord à la question en une phrase, puis il met LUI-MÊME fin à la "
                f"conversation, {manner}. Pas de nouvelle question, pas de résumé de ce qu'il a déjà dit, "
                "aucun fait ni lieu inventé pour meubler." + step
                + (" Il peut dire franchement qu'il préfère ne pas parler du reste." if hides else ""))
    return ("a déjà pris congé et il est occupé. Il ne relance pas la conversation et ne parle que si on s'adresse à lui. Il répète alors "
            f"exactement cette phrase, sans rien ajouter : « {p['line']} »")


def prompt(engine: Any, snapshot: dict[str, Any], facts: list[str], text: str = "") -> str:
    """Lignes ajoutées à la scène pour les PNJ présents : ce qu'ils peuvent dire à ce tour, et comment ils se tiennent."""
    lines = []
    for npc in snapshot["present_npcs"]:
        p = plan(engine, snapshot, npc, facts, text)
        if p["end"] in ("close", "closed"):
            lines.append(f"{npc['name']} {order(p)}")
            continue
        line = f"a DÉJÀ DIT : {' '.join(p['told'])}" if p["told"] else ""
        if p["give"]:
            line += f" S'il parle à ce tour, il DIT en clair, avec les noms exacts : {' '.join(p['give'])}"
        elif p["left"] and p["mood"]:
            line += " Il garde le reste pour lui."
        elif p["told"]:
            line += f" {NOTHING_MORE}"
        if p["secret"]:
            line += f" Il AVOUE maintenant ceci de sa bouche, en une ou deux phrases complètes : {p['avow']}"
            if not p["whole"]:
                line += " Il s'arrête là : il ne dit pas le reste."
        if p["bared"]:
            line += f" Il a DÉJÀ AVOUÉ : {' '.join(p['bared'])}"
        if p["end"] == "last" and (p["secret"] or p["give"]):
            line += " Puis il se tait : pas d'adieu, pas de question."  # Le jeu ajoute lui-même sa phrase de congé.
        if p["mood"] and (p["told"] or not visible.unnoticed(npc)):
            line += f" Son attitude, à lui : {p['mood']}"
        if line:
            lines.append(f"{npc['name']} {line.strip()}")
    return "\n💬 CONVERSATIONS : " + "\n".join(lines) if lines else ""


def record(engine: Any, before: dict[str, Any], messages: list[dict[str, Any]], facts: list[str], rolls: list[dict[str, Any]],
           plans: dict[str, str], owed: dict[str, dict[str, Any]] | None = None, gave: dict[str, list[str]] | None = None) -> list[str]:
    """Après le tour : ce qui vient d'être livré, et si l'échange avance encore. Renvoie les PNJ qui ont pris congé.

    `owed` : les plans de ceux qui devaient avouer. Si le modèle l'a oublié, ils l'avoueront à la prochaine question, deux fois au plus.
    `gave` : ce que chacun devait livrer. Dit à moitié, ou demandé deux fois, c'est dit : il ne tourne pas autour."""
    db, cid, owed = engine.db, before["campaign"]["id"], owed or {}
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
        due = {i for i, text in enumerate(items(npc)) if text in (gave or {}).get(npc["id"], ())}
        told = [i for i, w in enumerate(wanted) if i in state["told"] or (
            w and len(w & heard) >= max(1, (0.35 if i in due else 0.6) * len(w))) or i in due and i in state["given"]]
        forced = {i for i in due if i in state["given"] and i not in state["told"] and len(wanted[i] & heard) < 0.35 * len(wanted[i])}
        fresh = moved or len(set(told) - forced) > len(state["told"])  # Une information jamais vraiment dite ne relance pas l'échange.
        end = plans.get(npc["id"], "")
        due_now = owed.get(npc["id"])
        avowed = bool(due_now) and confesses(npc, speech[npc["id"]], due_now["avow"])
        silent = bool(due_now) and not avowed  # Il devait avouer et ne l'a pas fait : il n'est pas quitte.
        done = bool(end) and not silent and (end == "last" or not moved)
        talk[npc["id"]] = {
            "told": told, "heard": sorted(heard), "turns": state["turns"] + 1, "idle": 0 if fresh else state["idle"] + 1,
            "closed": state["closed"] + 1 if done else 0 if moved or silent else state["closed"], "news": _news(now, db, npc["id"]),
            "given": sorted(due | set(state["given"])),
            "bared": int(state["bared"]) + avowed, "trust": bool(state["trust"] or avowed and due_now["deserved"]),
            "owed": int(state["owed"]) + 1 if (state["owed"] or due_now) and int(state["owed"]) < 2 and not avowed else 0}
        if done:
            left.append(npc["id"])
    if talk:
        meta = copy.deepcopy((db.get_campaign(cid) or {}).get("director_meta") or {})
        meta["talk"] = {**(meta.get("talk") or {}), **talk}
        db.update_campaign(cid, {"director_meta": meta})
    return left


def leaving(plans: dict[str, Any], speech: dict[str, str], text: str) -> dict[str, Any] | None:
    """Dans un récit, celui à qui l'on parlait et qui vient de livrer ce qui lui restait : sa phrase de congé suit aussitôt."""
    told = [p for k, p in plans.items() if p["end"] == "last" and speech.get(k) and delivered(p, speech[k])]
    named = [p for p in told if re.search(rf"\b{re.escape(p['npc']['name'].split()[0])}\b", text or "", re.I)]
    chosen = named or (told if len(speech) == 1 else [])
    return chosen[0] if len(chosen) == 1 else None


def settle(engine: Any, before: dict[str, Any], ids: list[str]) -> None:
    """Ce que ces PNJ viennent eux-mêmes d'apprendre au groupe n'est pas du neuf pour eux : cela ne rouvre pas la conversation."""
    now = engine.get_snapshot(before["campaign"]["id"])
    meta = copy.deepcopy(now["campaign"].get("director_meta") or {})
    for npc_id in ids:
        if npc_id in (meta.get("talk") or {}):
            meta["talk"][npc_id]["news"] = _news(now, engine.db, npc_id)
    engine.db.update_campaign(before["campaign"]["id"], {"director_meta": meta})


def suggestions(offered: list[str], gone: list[dict[str, Any]], steps: list[dict[str, str]]) -> list[str]:
    """Ne propose plus d'interroger celui qui vient de prendre congé, mais la suite."""
    names = [w for n in gone for w in (n["name"].casefold(), n["name"].split()[0].casefold())]
    kept = [s for s in offered if not (_ASKING.search(s) and any(re.search(rf"\b{re.escape(w)}\b", s.casefold()) for w in names))]
    ahead = [s["do"] for s in steps if s and s["do"] not in kept]
    return list(dict.fromkeys(kept[:3] + ahead + kept[3:]))[:4] if gone else offered  # Une possibilité parmi d'autres, pas la première.
