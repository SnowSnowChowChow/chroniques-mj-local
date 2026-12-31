"""Poids des actes : de « je prends un café » à « je décapite le roi ».

Le moteur mesure la gravité (0 à 5), décide qui réagit et l'enregistre. Le MJ ne fait que raconter.
Tout est déterministe : aucun appel au modèle.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import combat_intent, social_memory
from .config import settings
from .story_director import affirmed_clauses, home

# Relation perdue par la victime (si elle vit), puis par chaque témoin.
_VICTIM_LOSS = {1: 4, 2: 10, 3: 15, 4: 30, 5: 50}
_WITNESS_LOSS = {1: 1, 2: 4, 3: 6, 4: 25, 5: 45}
_REPUTATION = {3: -5, 4: -20, 5: -40}
GUARDS_AFTER, NEWS_AFTER = 10, 60  # minutes de fiction

_NOTABLE = re.compile(
    r"\b(?:roi|reine|princes?|princesse|empereur|impératrice|duc|duchesse|comte|comtesse|baron|baronne|seigneur|"
    r"bourgmestre|maire|bailli|gouverneur|président|pape|évêque|archevêque|émissaire|ambassadeur|sultan|calife)\b", re.I)
_MONSTER = re.compile(r"\b(?:gobelin\w*|géante?s?|ogres?|orques?|orcs?|trolls?|kobolds?|démons?|spectr\w*|morts?-vivants?|"
                      r"squelettes?|zombies?|goules?|loups?|araignées?|dragons?|esprit)\b", re.I)
_FIGHTER = re.compile(r"\b(?:gardes?|milic\w+|soldats?|capitaine|sergent|chevalier|guerri\w+|mercenaire|gladiat\w+|commandant|"
                      r"paladin|chasseur|vétéran|agent de sécurité|brute)\b", re.I)
_HOTHEAD = re.compile(r"\b(?:violente?|col[ée]ri\w+|bagarreu\w+|sanguin\w*|brutale?|impulsi\w+|belliqueu\w+|sang\s+chaud)\b", re.I)
_COWARD = re.compile(r"\b(?:lâche|peureu\w+|craintif|craintive|couard\w*|trouillard\w*|nerveu\w+|timide)\b", re.I)

_VILLAIN = re.compile(r"\b(?:bandits?|brigands?|cultistes?|assassins?|tueu\w+|nécromancien\w*|pirates?|pillards?|esclavagistes?|"
                      r"voleu\w+|contrebandi\w+|gangsters?|maraudeu\w+|tortionnaires?|antagoniste|traîtres?|sectes?)\b", re.I)

_INSULT = re.compile(r"\b(?:connards?|connasse|salauds?|salope|enculés?|abrutie?s?|crétine?s?|imbéciles?|idiote?s?|bâtards?|"
                     r"ordures?|ta\s+gueule|ferme-la|va\s+te\s+faire|de\s+merde|fils\s+de\s+pute|minable|je\s+l['’]insulte|je\s+(?:la|le|les)\s+trait\w+\s+d[e'’])", re.I)
_THEFT = re.compile(r"\b(?:vol(?:e|er|ons)(?!\s+(?:au|à|vers|en)\b)|dérob\w+|cambriol\w+|détrouss\w+|chaparde\w*|"
                    r"fai[st]\s+les\s+poches)\b", re.I)
_THREAT = re.compile(r"\bmenac\w+|\bintimid\w+", re.I)
_RUDE = re.compile(r"\bgifl\w+|\b(?:donn|met[st]?|mets|coll|envoi|balanc|flanqu)\w*\s+(?:lui\s+)?(?:une?|des)\s+(?:\w+\s+)?(?:gifle|claque|baffe)s?\b|\bcrach\w+\s+(?:sur|au|à|dans)|\bbouscul\w+|\b(?:le|la|l['’]|lui|je)\s*pouss\w+\s+(?!la\s+porte)", re.I)
_POISON = re.compile(r"\bempoisonn\w+|\bpoison\s+dans\b", re.I)
_ARSON = re.compile(r"\bincendi\w+|\b(?:mets|met|mettre|boute|fous|fout|foutre)\s+(?:le\s+)?feu\b|"
                    r"\b(?:br[ûu]l|cram)\w*\s+(?:l['’]|la\s+|le\s+|cette\s+|ce\s+)\s*(?:auberge|maison|grange|taverne|b[âa]timent|"
                    r"village|ferme|moulin|hospice|march[ée]|entrep[ôo]t)", re.I)
_KIND = re.compile(r"\b(?:donn|offr|tend)\w*\s+(?!un\s+coup|une\s+(?:gifle|claque)|des\s+coups)(?:\w+\s+){0,2}"
                   r"(?:pièces?|or|repas|verre|chope|bière|potion|couverture|pain|cadeau|soins?)\b|\b(?:soign|sauv|secour)\w*\b", re.I)
_WRECK = re.compile(r"\b(?:cass|bris|renvers|saccag|d[ée]trui|d[ée]moli|vandalis)\w*\s+(?:\w+\s+){0,3}?(?:tables?|vaisselle|chaises?|fen[êe]tres?|vitres?|"
                    r"comptoir|statues?|meubles?|tonn\w+|[ée]tag[èe]res?|bouteilles?|verres?|mobilier|[ée]tals?|vitrail|vitraux|bancs?|tout\s+(?:ici|dans))\b", re.I)
_TRIVIAL = re.compile(
    r"\b(?:bois|commande|sirote|mange|goûte|m['’]assois|m['’]assieds|salue|souris|bâille|remercie|hoche|me\s+sers|m['’]étire|(?:finis|vide|termine|pose|lève)\s+mon\s+verre|range\s+(?:mon|ma|mes)\s+\w+|"
    r"(?:prends|prendre)\s+(?:un|une|mon|le)\s+(?:café|thé|verre|chope|bière|repas|chaise|siège))\b", re.I)

_LABEL = {
    "banal": "geste banal", "insulte": "offense", "vol": "vol", "menace": "menace", "brutalité": "geste brutal",
    "poison": "empoisonnement", "incendie": "incendie", "agression": "agression", "otage": "prise d'otage",
    "meurtre": "meurtre", "exécution": "exécution de sang-froid", "saccage": "saccage", "agression grave": "agression odieuse",
}
# Leur succès dépend d'un jet : on attend le résultat avant d'appliquer la suite.
_UNCERTAIN = ("vol", "menace", "poison")


def _about(npc: dict[str, Any]) -> str:
    return f"{npc.get('name', '')} {npc.get('role', '')}"


def is_monster(npc: dict[str, Any]) -> bool:
    return bool(_MONSTER.search(_about(npc)))


def is_notable(npc: dict[str, Any]) -> bool:
    return bool(_NOTABLE.search(_about(npc))) and not is_monster(npc)


def is_innocent(npc: dict[str, Any]) -> bool:
    """L'abattre n'a rien d'une victoire : ni expérience, ni or."""
    return not is_monster(npc) and not _VILLAIN.search(_about(npc)) and int(npc.get("relation", 0)) > -25


def read_words(text: str) -> tuple[int, str]:
    """Gravité lisible dans les mots seuls : (niveau, nature). (-1, '') si rien n'est reconnu."""
    done = affirmed_clauses(text, social_memory._RE_NOT_DONE)
    # Une menace garde son « sinon » et son « si tu ne parles pas » : les propositions seules les perdent.
    if combat_intent.threatens(text) and any(re.search(r"\b(?:je|on|nous|ma|mon)\b|\bj['’]", c, re.I) for c in
                                             affirmed_clauses(text, social_memory._RE_NOT_DONE)):
        return 2, "menace"
    for level, kind, pattern in ((3, "incendie", _ARSON), (3, "poison", _POISON), (2, "vol", _THEFT),
                                 (2, "menace", _THREAT), (2, "brutalité", _RUDE), (2, "saccage", _WRECK)):
        if any(pattern.search(c) and re.search(r"\b(?:je|on|nous)\b|\bj['’]", text, re.I) for c in done):
            return level, kind
    if _INSULT.search(text or ""):
        return 1, "insulte"
    if done and all(_TRIVIAL.search(c) for c in done):  # « je bois et je fouille » n'est plus anodin
        return 0, "banal"
    return -1, ""


def weigh(text: str, victim: dict[str, Any] | None, gesture: str = "", dead: bool = False) -> tuple[int, str]:
    """Niveau 0 à 5 et nature de l'acte. Un notable compte plus, un ennemi déclaré compte moins."""
    if gesture == "execute":
        level, kind = 4, "exécution"
    elif dead:
        level, kind = 4, "meurtre"
    elif gesture == "attack":
        level, kind = 3, "agression"
    elif gesture == "seize":
        level, kind = 3, "otage"
    else:
        level, kind = read_words(text)
    if level >= 1 and victim:
        if is_notable(victim):
            level += 1
        elif int(victim.get("relation", 0)) <= -25 and kind != "exécution" and level > 1:
            level -= 1
    return min(5, level), kind


def aimed(present: list[dict[str, Any]], text: str) -> dict[str, Any] | None:
    """Personne visée par la phrase, par son nom ou sa fonction (« le roi »)."""
    vid = social_memory._target(present, text)
    return next((n for n in present if n["id"] == vid), None) or next(
        iter(combat_intent._best(text, present, "role") or combat_intent.someone(text, present)[:1]), None)


def uncertain(kind: str) -> bool:
    return kind in _UNCERTAIN


def hint(text: str, victim: dict[str, Any] | None) -> str:
    """Consigne donnée au MJ quand rien n'a encore été décidé par le moteur."""
    level, kind = weigh(text, victim)
    if level == 0:
        return ("POIDS DE L'ACTION : 0/5, geste banal. Personne ne s'en alarme, aucune menace n'en naît, aucun jet. "
                "Raconte-le en une ou deux phrases, la vie continue autour.")
    if level > 0:
        return (f"POIDS DE L'ACTION : {level}/5, {_LABEL[kind]}. Dose les réactions à cette mesure : chaque PNJ présent "
                "réagit selon son caractère, ni indifférent, ni hors de proportion.")
    return ("POIDS DE L'ACTION : à toi de le juger, de 0 (prendre un café : personne ne réagit) à 5 (tuer un roi : tout "
            "bascule). Les réactions sont proportionnées, et personne ne reste inerte face à un acte grave.")


def _hardy(npc: dict[str, Any]) -> bool:
    """Il répond par les armes : combattant, brigand, monstre ou caractère violent."""
    about = f"{_about(npc)} {npc.get('personality', '')}"
    return not _COWARD.search(about) and (
        is_monster(npc) or bool(_FIGHTER.search(about) or _VILLAIN.search(about) or _HOTHEAD.search(about))
        or int(npc.get("attack_bonus") or 0) >= 4)


def threat_dc(npc: dict[str, Any]) -> int:
    """Difficulté pour faire plier quelqu'un : un lâche cède vite, un guerrier ou un seigneur rarement."""
    about = f"{_about(npc)} {npc.get('personality', '')}"
    return 8 if _COWARD.search(about) else 15 if _hardy(npc) or is_notable(npc) else 12


def answer(victim: dict[str, Any], kind: str, success: bool) -> str:
    """Ce que fait la personne menacée ou malmenée : yield, attack, flee, alert ou refuse."""
    if kind == "menace" and success:
        return "yield"
    about = f"{_about(victim)} {victim.get('personality', '')}"
    if _COWARD.search(about):
        return "flee"
    if _hardy(victim):
        return "attack"
    return "refuse" if kind == "menace" and int(victim.get("relation", 0)) >= 20 else "alert"


def reaction(npc: dict[str, Any], victim: dict[str, Any] | None, level: int) -> str:
    """Ce que fait un témoin : attack, flee, alert, protest, block, cold ou watch."""
    about = f"{_about(npc)} {npc.get('personality', '')}"
    if level <= 1:
        return "cold" if level else "watch"
    if victim and is_monster(npc) != is_monster(victim):
        # Un gobelin ne pleure pas un villageois, et inversement.
        return "watch"
    fighter = bool(_FIGHTER.search(about)) or int(npc.get("attack_bonus") or 0) >= 5
    if level == 2:
        return "block" if fighter else "cold"
    if int(npc.get("relation", 0)) >= 35:
        return "protest"
    if _COWARD.search(about):
        return "flee"
    if fighter:
        return "attack"
    return "flee" if level >= 4 else "alert"


def _no_friend(npc: dict[str, Any], victim: dict[str, Any] | None, flags: set[str]) -> bool:
    """Il ne prend pas la défense de cette personne : il la craint, ou elle vient d'être démasquée. Un complice, si."""
    if not victim or victim["id"] == npc["id"]:
        return False
    name = re.escape(victim["name"].split()[0])
    if re.search(rf"\b{name}\b", npc.get("role") or "", re.I) or npc.get("role_reveal") and npc["role_reveal"] == victim.get("role_reveal"):
        return False
    return bool(victim.get("role_reveal")) and victim["role_reveal"] in flags or bool(re.search(
        rf"\b(?:peur|m[ée]fi|crain|hai[nst]|d[ée]test)\w*[^.]*\b{name}\b", npc.get("motivations") or "", re.I))


_ANSWER = {
    "yield": "{} cède : la peur le fait parler ou obéir", "attack": "{} riposte aussitôt, le combat s'engage",
    "flee": "{} prend peur et s'enfuit", "alert": "{} refuse et appelle à l'aide", "refuse": "{} encaisse, blessé, et refuse",
}
_TOLD = {
    "attack": "{} attaque pour de bon", "flee": "{} s'enfuit", "alert": "{} recule et appelle à l'aide",
    "protest": "{} reste, horrifié, et exige des explications", "block": "{} s'interpose et somme d'arrêter",
    "cold": "{} se ferme et devient froid", "watch": "{} observe sans s'en mêler",
}


def severity() -> str:
    """Réglage du PC : « douce », « normale » ou « dure »."""
    level = str(settings.get("severity", "normale") or "normale")
    return level if level in ("douce", "normale", "dure") else "normale"


def _toll(loss: int) -> int:
    return {"douce": max(1, loss // 2), "dure": loss + loss // 2}.get(severity(), loss)


def _now(camp: dict[str, Any]) -> int:
    return int(camp.get("day", 1)) * 1440 + int(camp.get("world_minutes", 0))


def _guards(camp: dict[str, Any], count: int) -> list[dict[str, Any]]:
    modern = re.search(r"cyber|futur|spatial|science|2\d{3}", f"{camp.get('genre', '')} {camp.get('title', '')}", re.I)
    noun = "agent de sécurité" if modern else "garde"
    return [{"name": f"{rank} {noun}", "role": "Garde", "hp_max": 16, "ac": 14, "attack_bonus": 4, "damage_dice": "1d8+1",
             "gold_reward": 0, "innocent": True} for rank in ("Premier", "Deuxième", "Troisième", "Quatrième")[:count]]


def _run_away(engine: Any, campaign_id: str, npc: dict[str, Any]) -> str:
    """Le fuyard change vraiment de lieu, si une sortie existe. Renvoie le nom du refuge."""
    places = {l["id"]: l for l in engine.db.list_locations(campaign_id)}
    exits = [places[c] for c in (places.get(npc["location_id"]) or {}).get("connections") or [] if c in places]
    exits = [l for l in exits if not engine.director.is_sealed(campaign_id, l)]
    exits.sort(key=lambda l: (not l["discovered"], int(l.get("danger_level", 1))))
    engine.db.update_npc(npc["id"], {"mood": "Terrifié", **({"location_id": exits[0]["id"]} if exits else {})})
    return exits[0]["name"] if exits else ""


def _sworn_foe(engine: Any, campaign_id: str, camp: dict[str, Any], npc: dict[str, Any], under_way: str = "") -> bool:
    """Hostile, et attendu ici par l'auteur dans un combat qui n'a pas encore été gagné. Un prisonnier n'en est plus un.
    `under_way` : le combat prévu qui se jouait avant ce coup, peut-être gagné par ce coup même."""
    if int(npc.get("relation", 0)) >= 0 or npc.get("held") or npc["id"] in engine.captives(campaign_id):
        return False
    won = (camp.get("director_meta") or {}).get("encounters_won") or []
    return any(node["location_id"] == home(camp) and node["status"] != "locked" and (node["node_key"] == under_way or node["node_key"] not in won) and npc["name"] in {
        str(e.get("name") if isinstance(e, dict) else e) for e in (node.get("encounter") or {}).get("enemies") or []}
        for node in engine.db.list_story_nodes(campaign_id))


def apply(engine: Any, campaign_id: str, before: dict[str, Any], hero: dict[str, Any], text: str, *,
          gesture: str = "", target: dict[str, Any] | None = None, rolls: list[dict[str, Any]] | None = None,
          act: tuple[int, str] | None = None) -> tuple[list[dict[str, Any]], list[str], str]:
    """Applique les suites d'un acte. `before` : la scène avant lui. `act` : gravité et nature déjà connues.

    Renvoie (jets, faits, consigne au MJ)."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    present = list(before.get("present_npcs") or [])
    now = {n["id"]: n for n in db.list_npcs(campaign_id)}
    combat_before = before.get("combat") or {}
    dead = next((n for n in present if not now[n["id"]]["is_alive"]), None)
    if not dead and gesture not in ("attack", "seize", "execute"):
        gesture = ""
    known = next((n for n in present if target and n["id"] == target["id"]), None)
    victim = dead or known or (target if gesture == "execute" or (target or {}).get("held") else None)
    if not victim and not gesture:
        victim = aimed(present, text)
    if not gesture and victim and not dead and read_words(text)[1] == "incendie" and not combat_intent._best(text, [victim]):
        victim = None  # Le feu vise le lieu, pas la première personne venue.
    if gesture in ("attack", "seize") and not victim:
        return [], [], ""  # Un adversaire anonyme : le combat et le moral suffisent.
    aside = bool(victim) and victim["id"] not in {c["id"] for c in combat_before.get("combatants") or []}
    if combat_before.get("active") and not combat_before.get("opened_by") and gesture != "execute" and not aside:
        return [], [], ""  # Les héros se défendent : ce n'est pas un crime.
    if gesture in ("attack", "seize") and victim and _sworn_foe(
            engine, campaign_id, camp, now.get(victim["id"]) or victim, str(combat_before.get("encounter_key") or "") if combat_before.get("active") else ""):
        return [], [], ""  # Il est venu se battre : tirer le premier ne choque aucun allié.

    level, kind = act or weigh(text, victim, gesture, bool(dead))
    captives = engine.captives(campaign_id)
    if level <= 0:
        kindness = _kindness(engine, campaign_id, camp, victim, text)
        return [], kindness, hint(text, victim)
    # Un vol ou un poison réussi passe inaperçu.
    covert = kind in ("vol", "poison") and any(r.get("success") for r in rolls or [])
    fighting = {c["id"] for c in (camp.get("combat") or {}).get("combatants") or [] if (camp.get("combat") or {}).get("active")}
    witnesses = [] if covert else [now[n["id"]] for n in present
                                   if n["id"] != (victim or {}).get("id") and now[n["id"]]["is_alive"] and n["id"] not in captives]

    meta = copy.deepcopy(camp.get("director_meta") or {})
    deeds = list(meta.get("deeds") or [])
    vid = (victim or {}).get("id", "")
    burning = camp.get("current_location_id", "") in (meta.get("fires") or {})
    # Un second départ de feu compte à nouveau, sauf si le premier brûle encore.
    known_deed = level >= 3 and (kind != "incendie" or burning) and any(d["victim"] == vid and d["what"].startswith(_LABEL[kind])
                                                                       if kind == "incendie" else d["victim"] == vid and d["level"] >= level for d in deeds)
    vname = (victim or {}).get("name", "")
    title = _LABEL[kind] + (f" ({vname})" if vname else "")
    if known_deed:
        return [], [], f"POIDS DE L'ACTION : {level}/5, suite de : {title}. Ceux qui sont là continuent de réagir."

    facts = [f"⚖️ Gravité {level}/5 : {title}."]
    if kind == "incendie":
        facts.append("🔥 Le feu prend vraiment : on voit les flammes, quelqu'un doit les éteindre ou fuir.")
    if covert:
        return [], facts + ["🤫 Personne n'a rien vu."], (
            f"POIDS DE L'ACTION : {level}/5, {title}, mais personne ne l'a vu : aucun PNJ ne réagit pour l'instant.")
    flags = {f["flag_key"] for f in db.list_story_flags(campaign_id)}

    def react(n: dict[str, Any]) -> str:
        return "watch" if n["id"] in (meta.get("stood_down") or []) or _no_friend(n, now.get(vid) or victim, flags) else reaction(n, victim, level)

    told: list[str] = []
    fighters: list[dict[str, Any]] = []
    callers: list[dict[str, Any]] = []
    if victim and not dead and vid in now:
        db.update_npc(vid, {"relation": int(now[vid]["relation"]) - _toll(_VICTIM_LOSS[level]),
                            **({"mood": "Furieux" if _FIGHTER.search(_about(victim)) else "Choqué et blessé"
                                if int(now[vid]["hp"]) < int(now[vid]["hp_max"]) else "Choqué"} if level >= 3 else {})})
    if kind in ("menace", "brutalité") and victim and vid in now and not dead and vid not in fighting and vid not in captives:
        act = answer(now[vid], kind, any(r.get("success") for r in rolls or []))
        line = _ANSWER[act].format(vname)
        if act == "attack":
            fighters.append(now[vid])
        elif act == "flee":
            refuge = _run_away(engine, campaign_id, now[vid])
            line += f" vers {refuge}" if refuge else ""
        elif act == "yield":
            db.update_npc(vid, {"mood": "Effrayé"})
        told.append(line)
    for n in witnesses:
        act = react(n)
        if act != "watch":
            patch: dict[str, Any] = {"relation": int(n["relation"]) - _toll(_WITNESS_LOSS[level])}
            if level >= 3:
                patch["mood"] = {"attack": "Furieux", "flee": "Terrifié", "protest": "Horrifié"}.get(act, "Sur ses gardes")
            db.update_npc(n["id"], patch)
        if n["id"] in fighting:
            continue
        if act == "attack":
            fighters.append(n)
        elif act in ("flee", "alert") and not is_monster(n):
            callers.append(n)
        line = _TOLD[act].format(n["name"])
        if act == "flee":
            refuge = _run_away(engine, campaign_id, n)
            line += f" vers {refuge}" if refuge else " et se met à l'abri"
        told.append(line)
    if witnesses or vid in now:
        db.add_social_fact(campaign_id, {
            "kind": "act", "actor_name": hero["name"], "target_npc_id": vid if vid in now else "",
            "summary": f"{hero['name']} a commis un acte hostile, {title} : « {text[:160]} »", "status": "active",
            "location_id": camp.get("current_location_id", ""), "witness_npc_ids": [n["id"] for n in witnesses]})
        fact_id = db.list_social_facts(campaign_id)[-1]["id"]
        if level >= 3:
            seen = [n for n in witnesses if react(n) != "watch"]
            deeds.append({"victim": vid, "name": vname, "actor": hero["name"], "level": level, "what": title, "fact": fact_id,
                          "source": seen[0]["name"] if seen else "", "monster": bool(victim and is_monster(victim)),
                          "at": _now(camp), "news": bool(seen) and not is_remote(db, camp),
                          "guards": bool(callers) and not is_remote(db, camp) and (level >= 4 or kind in ("agression", "incendie")
                                                                                              and severity() != "douce")})
            meta["deeds"] = deeds[-12:]
            db.update_campaign(campaign_id, {"director_meta": meta})

    foes = [{"name": n["name"], "npc_id": n["id"], "ac": n["ac"], "attack_bonus": n["attack_bonus"],
             "damage_dice": n["damage_dice"], "role": n["role"],
             "innocent": is_innocent(n) if n["id"] == vid else not is_monster(n)} for n in fighters]
    if level == 5 and dead and not is_monster(dead) and not is_remote(db, camp):
        guards = _guards(camp, min(4, len(db.list_players(campaign_id)) + 1))
        foes += guards
        told.append(f"{len(guards)} gardes accourent, arme au poing")
        meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
        for d in meta.get("deeds") or []:
            d["guards"] = d["guards"] and d["victim"] != vid
        db.update_campaign(campaign_id, {"director_meta": meta})
    new_rolls: list[dict[str, Any]] = []
    if told:
        facts.append("👥 " + " ; ".join(told) + ".")
    if foes:
        f_rolls, f_notes = engine.enlist(campaign_id, foes, f"Riposte après : {title}", opened_by=hero["id"])
        new_rolls, facts = f_rolls, facts + f_notes
    briefing = (f"POIDS DE L'ACTION : {level}/5, {title}. "
                + (f"RÉACTIONS DÉJÀ DÉCIDÉES, montre-les toutes : {' ; '.join(told)}. "
                   "Sauf mention contraire, ils restent tous dans la pièce : personne d'autre ne sort. " if told else "Aucun témoin n'est là pour réagir. ")
                + ("La victime est morte : elle ne parle plus. " if dead or gesture == "execute" else
                   f"{vname} réagit selon son caractère. " if vname else "")
                + ("Rien ne sera plus comme avant : fais sentir le basculement. " if level >= 4 else ""))
    if level >= 3:
        briefing += ("Si des complices anonymes déjà décrits dans la scène prennent les armes, écris leurs noms dans [STATE] : "
                     "\"enemies_join\": [\"Nom\"].")
    return new_rolls, facts, briefing


def _kindness(engine: Any, campaign_id: str, camp: dict[str, Any], npc: dict[str, Any] | None, text: str) -> list[str]:
    """Un vrai geste envers quelqu'un compte aussi, une fois par jour et par personne."""
    if not npc or not any(_KIND.search(c) for c in affirmed_clauses(text)):
        return []
    meta = copy.deepcopy(camp.get("director_meta") or {})
    thanked = meta.setdefault("thanked", {})
    if thanked.get(npc["id"]) == camp.get("day"):
        return []
    thanked[npc["id"]] = camp.get("day")
    engine.db.update_campaign(campaign_id, {"director_meta": meta})
    engine.db.update_npc(npc["id"], {"relation": int(npc["relation"]) + 5})
    return [f"🤝 {npc['name']} apprécie le geste."]


def is_remote(db: Any, camp: dict[str, Any]) -> bool:
    """Loin des gens : ni garde, ni voisin, ni rumeur ne peut y venir de lui-même."""
    return int((db.get_location(camp.get("current_location_id", "")) or {}).get("danger_level") or 1) >= 2


def spread(engine: Any, campaign_id: str) -> list[str]:
    """Avec le temps, les gardes arrivent et la nouvelle atteint ceux qui n'étaient pas là."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    meta = copy.deepcopy(camp.get("director_meta") or {})
    facts, changed, seized = [], False, ""
    fighting = bool((camp.get("combat") or {}).get("active"))
    # Personne ne va chercher la garde au fond d'une grotte : elle attend que le groupe revienne parmi les gens.
    remote = is_remote(db, camp)
    for deed in meta.get("deeds") or []:
        age = _now(camp) - int(deed["at"])
        if deed.get("arrest") and fighting:
            deed["arrest"], changed = False, True  # On en est venu aux armes : l'affaire se règle là.
        elif deed.get("arrest") and not remote:
            # Parler d'autre chose ne fait pas repartir la garde.
            deed["ignored"], changed = int(deed.get("ignored", 0)) + 1, True
            if deed["ignored"] == 2:
                meta["pending_events"] = (list(meta.get("pending_events") or []) + [
                    f"[GARDES] Les gardes n'ont pas bougé : ils exigent une réponse MAINTENANT de {deed['actor']} et barrent le "
                    "passage. Ils n'emmènent encore personne."])[-4:]
            elif deed["ignored"] >= 4:
                deed["arrest"], seized = False, deed["actor"]
        if deed.get("guards") and age >= {"douce": 3 * GUARDS_AFTER, "dure": GUARDS_AFTER // 2}.get(severity(), GUARDS_AFTER) and not fighting and not remote:
            deed["guards"], deed["arrest"], changed = False, True, True
            spec = ", ".join(f"{g['name']}:16:14:4:1d8+1" for g in _guards(camp, 2))
            meta["pending_events"] = (list(meta.get("pending_events") or []) + [
                f"[GARDES] Deux gardes, prévenus par un témoin, viennent arrêter {deed['actor']} pour ceci : {deed['what']}. Ils "
                f"exigent sa reddition. S'il refuse ou attaque : [COMBAT_START: reason=Arrestation | enemies={spec}]"])[-4:]
            facts.append("🚨 L'alerte a été donnée : des gardes arrivent.")
        if deed.get("news") and age >= NEWS_AFTER:
            deed["news"], changed = False, True
            fact = db.get_social_fact(deed["fact"]) or {}
            heard = [n for n in db.list_npcs(campaign_id) if n["is_alive"] and n["id"] not in (fact.get("witness_npc_ids") or [])
                     and n["id"] != deed["victim"] and is_monster(n) == deed["monster"]]
            for n in heard:
                db.transmit_social_fact(deed["fact"], n["id"], deed["source"] or "la rumeur")
                db.update_npc(n["id"], {"relation": int(n["relation"]) - _WITNESS_LOSS[deed["level"]] // 2})
            meta["reputation"] = max(-100, int(meta.get("reputation", 0)) + _REPUTATION[deed["level"]])
            facts.append(f"📣 La nouvelle se répand : {deed['what']}. {len(heard)} personne(s) l'apprennent.")
    if changed:
        db.update_campaign(campaign_id, {"director_meta": meta})
    if seized:
        facts.append(f"🚨 La garde n'attend plus : elle vient saisir {seized}. On peut se rendre, fuir ou se battre.")
        facts += engine.enlist(campaign_id, _guards(camp, 2), "Arrestation")[1]
    return facts


def reputation_line(camp: dict[str, Any]) -> str:
    score = int((camp.get("director_meta") or {}).get("reputation", 0))
    if score > -5:
        return ""
    word = "criminels recherchés" if score <= -40 else "dangereux" if score <= -20 else "bagarreurs"
    return f"\nRÉPUTATION DU GROUPE : {word}. L'accueil, les prix et la confiance des inconnus en tiennent compte."
