"""La magie en jeu : qui lance quoi, sur qui, et ce que les dés décident. Le MJ ne fait que raconter.

Les règles et les listes sont dans srd.py. Ici, on les applique à la partie : emplacements, jets d'attaque et de
sauvegarde, dégâts, soins, états, concentration, repos. Les phrases produites suivent le format relu par blows.py.
"""
from __future__ import annotations

import copy
import re
from difflib import SequenceMatcher
from typing import Any

from . import battle_map, combat_intent, consequences, srd
from .dice import STAT_NAMES, DiceRollResult, proficiency_bonus, roll_expression, stat_modifier
from .srd import POWERS

Notes = list[str]
Rolls = list[dict[str, Any]]

# États posés sur un adversaire, rangés dans le combat : {key, by, name, dc, focus, turns}.
_HELPLESS = ("endormi", "paralyse")
_OPEN = (*_HELPLESS, "entrave", "feerique", "repere")
_NOT_A_PERSON = re.compile(r"mort-vivant|squelette|zombie|goule|spectr|fant[ôo]me|golem|automate|robot|drone|loup|araign[ée]e|dragon|"
                           r"\bours|\brats?\b|trolls?|ogres?|g[ée]ant|d[ée]mon|[ée]l[ée]mentaire|b[êe]te|serpent", re.I)
_SLEEPLESS = re.compile(r"\belfe|\belfique|mort-vivant|squelette|zombie|goule|spectr|golem|automate|robot|drone", re.I)
_BIG = re.compile(r"ogre|g[ée]ant|troll|golem|dragon|\bours", re.I)
_WISE = re.compile(r"mage|magicien|sorci|cham[ae]n|pr[êe]tre|n[ée]croman|chef|capitaine|roi|reine|seigneur|sage|liche", re.I)
_SHORT_LIVED = 10  # minutes : ces effets s'arrêtent avec le combat qui les a vus naître
_STATE = {"endormi": "vacille, à moitié endormi", "paralyse": "est paralysé", "entrave": "est immobilisé par les plantes",
          "feerique": "brille d'une lueur qui le trahit", "halte": "obéit et perdra son prochain tour",
          "charme": "prend {} pour un ami", "moque": "en perd ses moyens", "gel": "est ralenti par le froid",
          "repere": "reste nimbé de lumière"}


# ===================== FICHES, EFFETS, CONCENTRATION =====================

def _now(engine: Any, cid: str) -> int:
    camp = engine.db.get_campaign(cid) or {}
    return int(camp.get("day", 1)) * 1440 + int(camp.get("world_minutes", 0))


def _fighting(engine: Any, cid: str) -> bool:
    return bool(((engine.db.get_campaign(cid) or {}).get("combat") or {}).get("active"))


def _save(engine: Any, player_id: str, build: dict[str, Any]) -> None:
    engine.db.update_player(player_id, {"build": build})


def _drop(engine: Any, hero: dict[str, Any], keep: Any) -> bool:
    """Retire du héros les effets qui ne passent pas `keep`. « Aide » reprend les PV qu'elle avait prêtés."""
    build = srd.build_of(hero)
    gone = [e for e in build["effects"] if not keep(e)]
    if not gone:
        return False
    build["effects"] = [e for e in build["effects"] if keep(e)]
    patch: dict[str, Any] = {"build": build}
    lent = sum(int(e.get("hp", 0)) for e in gone)
    if lent:
        patch["hp_max"] = max(1, int(hero["hp_max"]) - lent)
        patch["hp"] = min(int(hero["hp"]), patch["hp_max"])
    engine.db.update_player(hero["id"], patch)
    return True


def unfocus(engine: Any, cid: str, player_id: str, combat: dict[str, Any] | None = None) -> str:
    """Fin de la concentration : ses effets cessent partout. Renvoie le nom du sort perdu."""
    hero = engine.db.get_player(player_id)
    build = srd.build_of(hero) if hero else {}
    focus = build.get("focus")
    if not focus:
        return ""
    build["focus"] = None
    _save(engine, player_id, build)
    for p in engine.db.list_players(cid):
        _drop(engine, p, lambda e: not (e.get("focus") and e.get("by") == player_id))
    for c in (combat or {}).get("combatants") or []:
        if c.get("effects"):
            c["effects"] = [e for e in c["effects"] if not (e.get("focus") and e.get("by") == player_id)]
    return POWERS.get(focus["power"], {}).get("name", "")


def expire(engine: Any, cid: str) -> Notes:
    """Le temps passe : ce qui est arrivé à son terme s'éteint. Rien ne bouge pendant un combat."""
    if _fighting(engine, cid):
        return []
    now, notes = _now(engine, cid), []
    for hero in engine.db.list_players(cid):
        if not (hero.get("build") or {}).get("v"):
            continue
        focus = srd.build_of(hero).get("focus")
        if focus and (focus["until"] <= now or focus.get("fight")):
            unfocus(engine, cid, hero["id"])
            hero = engine.db.get_player(hero["id"])
        _drop(engine, hero, lambda e: e["until"] > now and not e.get("fight"))
    meta = copy.deepcopy((engine.db.get_campaign(cid) or {}).get("director_meta") or {})
    charmed = meta.get("charmed") or {}
    over = {k: v for k, v in charmed.items() if v["until"] <= now}
    if over:
        for npc_id, info in over.items():
            npc = engine.db.get_npc(npc_id)
            if npc and npc["is_alive"]:
                engine.db.update_npc(npc_id, {"relation": int(info["relation"]) - 15, "mood": "Se sait manipulé"})
                notes.append(f"💫 {npc['name']} n'est plus sous le charme, et comprend ce que {info['by']} lui a fait.")
        meta["charmed"] = {k: v for k, v in charmed.items() if k not in over}
        engine.db.update_campaign(cid, {"director_meta": meta})
    return notes


def rest(engine: Any, cid: str, kind: str) -> Notes:
    """Repos court : dés de vie et quelques capacités. Nuit : tout revient."""
    notes: Notes = []
    for hero in engine.db.list_players(cid):
        if kind == "long":
            unfocus(engine, cid, hero["id"])
    for hero in engine.db.list_players(cid):
        name = hero["name"]
        if kind == "long":
            _drop(engine, hero, lambda e: False)
            hero = engine.db.get_player(hero["id"])
        build = srd.build_of(hero)
        used, hp, top = build["used"], int(hero["hp"]), int(hero["hp_max"])
        gained, dice_note, back = 0, "", []
        if kind == "long":
            gained = top - hp
            if any(used.get(k) for k in ("1", "2", "3")):
                back.append("tous ses emplacements de sort")
            back += [POWERS[k]["name"] for k in used if k in POWERS]
            build["used"] = {}
        else:
            left, die = srd.hit_dice(hero, build)
            if die:
                mod, spent = srd.modifier(hero, "CON"), 0
                while left - spent > 0 and top - hp - gained > die // 4:
                    gained = min(top - hp, gained + max(1, engine.rng.randint(1, die) + mod))
                    spent += 1
                if spent:
                    used["des"] = int(used.get("des", 0)) + spent
                    dice_note = f", {spent} dé{'s' if spent > 1 else ''} de vie dépensé{'s' if spent > 1 else ''}, {left - spent} en réserve"
                elif not left and hp < top:
                    dice_note = " : plus de dés de vie avant une nuit complète"
            else:
                gained = min(top - hp, max(1, top // 4))
            for pid in srd.known(build):
                again = POWERS[pid].get("short", 0)
                if again and used.get(pid):
                    used[pid] = max(0, int(used[pid]) - again)
                    back.append(POWERS[pid]["name"])
            if build["class"] == "magicien" and not used.get("recup"):
                points, level = (int(hero["level"]) + 1) // 2, int(hero["level"])
                for n in sorted(srd.slots(build, level), reverse=True):
                    while points >= n and int(used.get(str(n), 0)) > 0:
                        used[str(n)] -= 1
                        points -= n
                        used["recup"] = 1
                if used.get("recup"):
                    back.append("un peu de magie (restauration arcanique)")
        conds = [c for c in (hero.get("conditions") or []) if c != "Inconscient"]
        patch: dict[str, Any] = {"hp": hp + gained, "conditions": conds}
        if build["class"] or build["species"]:
            patch["build"] = build
        engine.db.update_player(hero["id"], patch)
        if gained > 0 or dice_note:
            notes.append(f"🛏️ {name} récupère {gained} PV ({hp + gained}/{top}){dice_note}.")
        if back:
            notes.append(f"🔹 {name} retrouve : {', '.join(dict.fromkeys(back))}.")
    return notes


# ===================== DÉS DES HÉROS =====================

def hero_d20(engine: Any, hero: dict[str, Any], mod: int, dc: int, mode: str, label: str, *, attack: bool) -> tuple[DiceRollResult, Notes]:
    """Un d20 lancé par un héros, avec ce que la magie et son espèce y changent."""
    build, notes = srd.build_of(hero), []
    helped = "beni" if attack else "assistance"
    if srd.has_effect(build, helped):
        extra = engine.rng.randint(1, 4)
        mod += extra
        notes.append(f"🔹 {'Bénédiction' if attack else 'Assistance'} : +{extra} au jet de {hero['name']}.")
        if not attack:  # un seul jet en profite vraiment : le sort se relance à volonté
            _drop(engine, hero, lambda e: e["key"] != "assistance")
            build = srd.build_of(engine.db.get_player(hero["id"]))

    def throw() -> DiceRollResult:
        return roll_expression(f"1d20{mod:+d}", mode=mode, label=label, dc=dc, rng=engine.rng)  # type: ignore[arg-type]

    res = throw()
    if res.kept[0] == 1 and srd.kin(build) == "halfelin":
        res = throw()
        notes.append(f"🍀 {hero['name']} relance son 1 : {'une chance insolente' if srd.world(build) else 'la chance des halfelins'}.")
    if not res.success and srd.kin(build) == "humain" and not build["used"].get("heroique"):
        build["used"]["heroique"] = 1
        _save(engine, hero["id"], build)
        res = throw()
        notes.append(f"🌟 {hero['name']} relance son jet raté : inspiration héroïque, une fois par jour.")
    if not res.success and srd.has_effect(build, "inspire"):
        extra = engine.rng.randint(1, 6)
        res.total += extra
        res.modifier += extra
        res.expression = f"1d20{res.modifier:+d}"
        res.success = res.total >= dc
        res.is_critical_failure = False
        build["effects"] = [e for e in build["effects"] if e["key"] != "inspire"]
        _save(engine, hero["id"], build)
        notes.append(f"🎶 Inspiration bardique : +{extra} au jet de {hero['name']}.")
    return res, notes


def check(engine: Any, hero: dict[str, Any], stat: str, skill: str, proficient: bool, dc: int, mode: str, label: str) -> tuple[DiceRollResult, Notes]:
    build = srd.build_of(hero)
    prof = proficiency_bonus(int(hero.get("level", 1))) if proficient else 0
    if prof and skill.lower() in {s.lower() for s in srd.expert_in(hero, build)}:
        prof *= 2
    if stat == "FOR" and mode == "normal" and srd.has_effect(build, "rage"):
        mode = "advantage"
    return hero_d20(engine, hero, srd.modifier(hero, stat) + prof, dc, mode, label, attack=False)


# ===================== ATTAQUES : CE QUE LA MAGIE CHANGE =====================

def _has(c: dict[str, Any] | None, *keys: str) -> bool:
    return any(e["key"] in keys for e in (c or {}).get("effects") or [])


def _remove(c: dict[str, Any], *keys: str) -> None:
    c["effects"] = [e for e in c.get("effects") or [] if e["key"] not in keys]


def edge(target: dict[str, Any], mode: str) -> str:
    """Avantage contre une cible endormie, entravée ou illuminée."""
    return "advantage" if mode == "normal" and _has(target, *_OPEN) else mode


def helpless(me: dict[str, Any], target: dict[str, Any]) -> bool:
    """Au contact d'un dormeur ou d'un paralysé, tout coup qui touche est critique."""
    return _has(target, *_HELPLESS) and "x" in me and "x" in target and battle_map.distance(battle_map.pos(me), battle_map.pos(target)) <= 1


def weapon_extra(engine: Any, combat: dict[str, Any], hero: dict[str, Any], me: dict[str, Any], target: dict[str, Any],
                 weapon: dict[str, Any], mode: str, crit: bool) -> tuple[int, Rolls, Notes]:
    """Dégâts en plus d'un coup d'arme réussi : rage, attaque sournoise, marque du chasseur."""
    build, total, rolls, notes = srd.build_of(hero), 0, [], []
    stat = str(weapon.get("stat") or "FOR").upper()

    def dice(count: int, sides: int, name: str) -> None:
        nonlocal total
        roll = roll_expression(f"{count * (2 if crit else 1)}d{sides}", label=f"{name} — {hero['name']}", rng=engine.rng)
        total += roll.total
        rolls.append(roll.to_dict())
        notes.append(f"🔹 {name} : {roll.total} dégâts de plus, déjà comptés.")

    if stat == "FOR" and srd.has_effect(build, "rage"):
        total += 2
    kind = srd.CLASSES.get(build["class"], {})
    if kind.get("burst") and int(hero.get("level", 1)) >= 5:
        count, sides = kind["burst"][0].split("d")
        dice(int(count), int(sides), kind["burst"][1])
    if (build["class"] == "roublard" or kind.get("sneak")) and stat == "DEX":
        ally = any(c["kind"] == "player" and c["id"] != hero["id"] and "x" in c and "x" in target
                   and battle_map.distance(battle_map.pos(c), battle_map.pos(target)) <= 1 for c in battle_map.standing(combat))
        if mode == "advantage" or (ally and mode != "disadvantage"):
            dice((int(hero.get("level", 1)) + 1) // 2, 6, "Attaque sournoise")
    if any(e["key"] == "marque" and e["by"] == hero["id"] for e in target.get("effects") or []):
        dice(1, 6, "Cible verrouillée" if srd.world(build) else "Marque du chasseur")
    return total, rolls, notes


def alert(foe: dict[str, Any]) -> bool:
    """Capable de frapper qui s'éloigne de lui."""
    return not _has(foe, *_HELPLESS, "charme", "halte")


def after_attack(target: dict[str, Any], hurt: bool) -> None:
    """L'avantage de l'éclair guidé ne sert qu'une fois ; un blessé se réveille et n'est plus charmé."""
    _remove(target, "repere", *(("endormi", "charme") if hurt else ()))


def soak(engine: Any, cid: str, hero: dict[str, Any], damage: int) -> tuple[int, int, Notes]:
    """Dégâts vraiment subis par un héros : (dégâts, PV restants, faits)."""
    build, notes, hp = srd.build_of(hero), [], int(hero["hp"])
    if srd.has_effect(build, "rage"):
        damage = max(1, damage // 2)
        notes.append(f"🔹 Rage de {hero['name']} : dégâts divisés par deux, déjà comptés.")
    prof = proficiency_bonus(int(hero.get("level", 1)))
    if srd.kin(build) == "goliath" and damage >= 5 and int(build["used"].get("pierre", 0)) < prof:
        less = min(damage, engine.rng.randint(1, 12) + max(0, srd.modifier(hero, "CON")))
        damage -= less
        build["used"]["pierre"] = int(build["used"].get("pierre", 0)) + 1
        _save(engine, hero["id"], build)
        notes.append(f"⛰️ {hero['name']} encaisse : {less} dégâts en moins, déjà comptés.")
    left = max(0, hp - damage)
    if left == 0 and damage and srd.kin(build) == "orc" and not build["used"].get("tenace"):
        left = 1
        build["used"]["tenace"] = 1
        _save(engine, hero["id"], build)
        notes.append(f"💪 {hero['name']} refuse de tomber : il lui reste 1 PV.")
    return damage, left, notes


def shaken(engine: Any, cid: str, hero_id: str, damage: int, combat: dict[str, Any] | None) -> tuple[Rolls, Notes]:
    """Un coup reçu peut briser la concentration."""
    hero = engine.db.get_player(hero_id)
    build = srd.build_of(hero)
    if int(hero["hp"]) <= 0 and srd.has_effect(build, "rage"):
        _drop(engine, hero, lambda e: e["key"] != "rage")
    if not build.get("focus") or damage <= 0:
        return [], []
    rolls: Rolls = []
    if int(hero["hp"]) > 0:
        prof = proficiency_bonus(int(hero["level"])) if "CON" in srd.CLASSES.get(build["class"], {}).get("saves", ()) else 0
        roll = roll_expression(f"1d20{srd.modifier(hero, 'CON') + prof:+d}", label=f"Concentration — {hero['name']}",
                               dc=min(30, max(10, damage // 2)), rng=engine.rng)
        rolls.append({**roll.to_dict(), "side": "enemy"})
        if roll.success:
            return rolls, []
    lost = unfocus(engine, cid, hero_id, combat)
    return rolls, [f"💨 {hero['name']} perd sa concentration : {lost} s'arrête."]


def shield(engine: Any, hero: dict[str, Any], me: dict[str, Any], total: int, ac: int, crit: bool) -> bool:
    """Bouclier part tout seul quand il change un coup reçu en coup manqué."""
    build = srd.build_of(hero)
    pid = next((p for p in build["spells"] if POWERS.get(p, {}).get("kind") == "reaction"), "")
    if crit or total >= ac + 5 or not pid or me.get("shielded") or srd.has_effect(build, "rage"):
        return False
    slot = _slot(hero, build, POWERS[pid])
    if not slot:
        return False
    build["used"][str(slot)] = int(build["used"].get(str(slot), 0)) + 1
    _save(engine, hero["id"], build)
    me["shielded"] = True
    return True


def defense(hero: dict[str, Any], me: dict[str, Any]) -> int:
    return srd.armor_class(hero) + (2 if me.get("defending") else 0) + (5 if me.get("shielded") else 0)


# ===================== TOUR DES ADVERSAIRES =====================

def turn_starts(combat: dict[str, Any], who: dict[str, Any]) -> None:
    """Le tour d'un héros commence : son bouclier tombe et ses effets d'un tour s'usent. Une seule fois par manche."""
    now = int(combat.get("round", 1))
    if who.get("begun") == now:
        return  # les héros qui se suivent échangent leur place : ce n'est pas un nouveau tour
    who["begun"] = now
    who.pop("shielded", None)
    for c in combat.get("combatants") or []:
        for e in c.get("effects") or []:
            if e.get("by") == who["id"] and "turns" in e:
                e["turns"] -= 1
        if c.get("effects"):
            c["effects"] = [e for e in c["effects"] if e.get("turns", 1) > 0]


def foe_speed(actor: dict[str, Any]) -> int:
    return 0 if _has(actor, "entrave") else battle_map.SPEED - (2 if _has(actor, "gel") else 0)


def foe_mode(actor: dict[str, Any]) -> str:
    """Avantage de son attaque. La moquerie ne gêne qu'une attaque."""
    hampered = _has(actor, "moque", "entrave")
    _remove(actor, "moque")
    return "disadvantage" if hampered else "normal"


def foe_bonus(foe: dict[str, Any], stat: str) -> int:
    """Les adversaires n'ont pas de caractéristiques : leur bonus de sauvegarde se déduit de leur force au combat."""
    about = f"{foe.get('name', '')} {foe.get('role', '')}"
    power = max(0, min(4, (int(foe.get("attack_bonus", 3)) - 1) // 2))
    if stat in ("FOR", "CON"):
        return power + (2 if _BIG.search(about) else 0)
    if stat == "DEX":
        return power - 2 if _BIG.search(about) else power
    return power - 1 + (3 if _WISE.search(about) else 0)


def _resist(engine: Any, foe: dict[str, Any], stat: str, dc: int, mode: str = "normal") -> tuple[bool, int, dict[str, Any] | None]:
    """Jet de sauvegarde d'un adversaire : (réussi, total, jet)."""
    if stat in ("FOR", "DEX") and _has(foe, *_HELPLESS):
        return False, 0, None
    if stat == "DEX" and _has(foe, "entrave"):
        mode = "disadvantage"
    roll = roll_expression(f"1d20{foe_bonus(foe, stat):+d}", mode=mode, label=f"Sauvegarde de {STAT_NAMES[stat]} — {foe['name']}",  # type: ignore[arg-type]
                           dc=dc, rng=engine.rng)
    return bool(roll.success), roll.total, {**roll.to_dict(), "side": "enemy"}


def foe_turn(engine: Any, combat: dict[str, Any], actor: dict[str, Any], in_reach: bool) -> tuple[Rolls, Notes, bool]:
    """Endormi, paralysé, charmé ou entravé : vrai si son tour est pris."""
    for e in list(actor.get("effects") or []):
        key, name = e["key"], actor["name"]
        if key == "halte":
            _remove(actor, "halte")
            return [], [f"⏸️ {name} obéit à l'ordre et ne fait rien de son tour."], True
        if key == "charme":
            return [], [f"💞 {name} est sous le charme et refuse de se battre."], True
        if key == "endormi" and e.get("deep"):
            return [], [f"💤 {name} dort profondément."], True
        if key in _HELPLESS:
            ok, _, roll = _resist(engine, actor, "SAG", e["dc"])
            if ok:
                _remove(actor, key)
                return [roll] if roll else [], [f"👁️ {name} se ressaisit, mais son tour est passé."], True
            e["deep"] = key == "endormi"
            return [roll] if roll else [], [f"💤 {name} s'endort pour de bon." if e["deep"] else f"⏸️ {name} reste paralysé."], True
        if key == "entrave" and not in_reach:
            ok, _, roll = _resist(engine, actor, "FOR", e["dc"])
            if ok:
                _remove(actor, "entrave")
            return [roll] if roll else [], [f"🌿 {name} s'arrache aux plantes, mais son tour est passé." if ok
                                            else f"🌿 {name} se débat dans les plantes sans se libérer."], True
    return [], [], False


# ===================== LANCER =====================

def _slot(hero: dict[str, Any], build: dict[str, Any], power: dict[str, Any], wanted: int = 0) -> int:
    """Plus petit emplacement qui convient, ou 0."""
    free = [n for n, s in srd.slots(build, int(hero.get("level", 1))).items() if s["left"] and n >= (power["level"] or 1)]
    return wanted if wanted in free else min(free, default=0)


def _standing_spell(build: dict[str, Any], power: dict[str, Any]) -> bool:
    """Déplacer sa marque ou frapper encore avec son arme spirituelle ne coûte rien."""
    return power["kind"] in ("mark", "spirit") and (build.get("focus") or {}).get("power") == power["id"]


def blocked(engine: Any, cid: str, hero: dict[str, Any], pid: str, aimed: dict[str, Any] | None = None) -> str:
    """Pourquoi ce sort ne part pas, ou ''. Rien n'est dépensé, le tour n'est pas perdu."""
    power, build, name = POWERS.get(pid), srd.build_of(hero), hero["name"]
    if not power or pid not in srd.known(build):
        return f"✋ {name} ne connaît pas {power['name'] if power else 'ce sort'}. {_menu(hero, build)}"
    if int(hero["hp"]) <= 0:
        return f"✋ {name} est inconscient : aucun sort n'est lancé."
    if power["kind"] == "reaction":
        return f"✋ {power['name']} part tout seul, juste au moment où un coup va toucher {name}. Il n'y a rien à faire avant."
    if srd.has_effect(build, "rage") and power["level"] is not None:
        return f"✋ {name} est en rage : impossible de lancer un sort."
    if power["kind"] == "rage" and srd.has_effect(build, "rage"):
        return f"✋ {name} est déjà en rage."
    if power["kind"] == "wind" and int(hero["hp"]) >= int(hero["hp_max"]):
        return f"✋ {name} a déjà tous ses PV : son second souffle est gardé pour plus tard."
    if aimed and power.get("person") and _NOT_A_PERSON.search(f"{aimed['name']} {aimed.get('role', '')}"):
        return f"✋ {power['name']} n'agit que sur une personne, pas sur {aimed['name']}. Rien n'est dépensé."
    spent = (((engine.db.get_campaign(cid) or {}).get("combat") or {}).get("spent") or {})
    if spent.get("id") == hero["id"] and _fighting(engine, cid):
        if power.get("bonus") and spent.get("bonus"):
            return f"✋ {name} a déjà utilisé son action rapide ce tour-ci. Il lui reste son action."
        if spent.get("slot") and power["level"] and not _standing_spell(build, power):
            return f"✋ {name} a déjà dépensé un emplacement ce tour-ci : une attaque ou un tour de magie reste possible."
    if _standing_spell(build, power) or power["level"] == 0:
        return ""
    if power["level"] is None:
        return "" if srd.uses_left(hero, build, power) else f"✋ {name} a épuisé : {power['name']}. Il faut se reposer."
    if power.get("free") and int(build["used"].get(pid, 0)) < power["free"] or _slot(hero, build, power):
        return ""
    small = [POWERS[p]["name"] for p in srd.known(build) if POWERS[p]["level"] == 0]
    return (f"✋ {name} n'a plus d'emplacement pour {power['name']} : une nuit complète les rend."
            + (f" À volonté : {', '.join(small)}." if small else ""))


def _menu(hero: dict[str, Any], build: dict[str, Any]) -> str:
    names = [POWERS[p]["name"] for p in srd.known(build) if POWERS[p]["level"] is not None]
    return f"Ses sorts : {', '.join(names)}. Rien n'est dépensé." if names else "Aucun sort sur sa fiche."


def _pay(hero: dict[str, Any], build: dict[str, Any], power: dict[str, Any], wanted: int) -> tuple[int, str]:
    """Dépense ce qu'il faut. Renvoie (niveau de lancement, précision à afficher)."""
    pid, used, level = power["id"], build["used"], int(hero.get("level", 1))
    if _standing_spell(build, power) or power["level"] == 0:
        return int(power["level"] or 0), ""
    if power["level"] is None:
        used[pid] = int(used.get(pid, 0)) + 1
        return 0, f" (encore {srd.uses_left(hero, build, power)})"
    if power.get("free") and int(used.get(pid, 0)) < power["free"]:
        used[pid] = int(used.get(pid, 0)) + 1
        return int(power["level"]), " (sans emplacement)"
    slot = _slot(hero, build, power, wanted)
    used[str(slot)] = int(used.get(str(slot), 0)) + 1
    return slot, f" (emplacement de niveau {slot}, reste {srd.slots(build, level)[slot]['left']})"


def _dice(power: dict[str, Any], hero: dict[str, Any], slot: int) -> str:
    count, sides = (int(n) for n in power["dice"].split("d"))
    if not power["level"]:
        count += int(hero.get("level", 1)) >= 5
    elif power.get("more"):
        count += int(power["more"].split("d")[0]) * max(0, slot - power["level"])
    return f"{count}d{sides}"


def _area(combat: dict[str, Any], me: dict[str, Any], target: dict[str, Any], shape: Any) -> list[dict[str, Any]]:
    """Ennemis pris dans la zone, la cible d'abord. Le lanceur vise de façon à épargner ses alliés."""
    foes = [c for c in battle_map.standing(combat) if c["kind"] == "enemy" and c["id"] != target["id"]]
    (tx, ty), (mx, my) = battle_map.pos(target), battle_map.pos(me)
    if shape == "cone":
        ax, ay = tx - mx, ty - my
        size = (ax * ax + ay * ay) ** 0.5 or 1
        inside = []
        for c in foes:
            bx, by = c["x"] - mx, c["y"] - my
            length = (bx * bx + by * by) ** 0.5 or 1
            if battle_map.distance((mx, my), battle_map.pos(c)) <= 3 and (ax * bx + ay * by) / (size * length) >= 0.89:
                inside.append(c)
        return [target, *inside]
    side = 3 if shape == "wave" else int(shape)
    best: list[dict[str, Any]] = []
    for x0 in range(tx - side + 1, tx + 1):
        for y0 in range(ty - side + 1, ty + 1):
            cells = {(x, y) for x in range(x0, x0 + side) for y in range(y0, y0 + side)}
            if shape == "wave" and ((mx, my) in cells or min(battle_map.distance((mx, my), c) for c in cells) != 1):
                continue
            inside = [c for c in foes if battle_map.pos(c) in cells]
            if len(inside) > len(best):
                best = inside
    return [target, *best]


def _push(combat: dict[str, Any], me: dict[str, Any], foe: dict[str, Any], cells: int) -> int:
    (mx, my), (x, y) = battle_map.pos(me), battle_map.pos(foe)
    dx, dy = (x > mx) - (x < mx), (y > my) - (y < my)
    taken = battle_map._walls(combat) | {battle_map.pos(c) for c in battle_map.standing(combat) if c["id"] != foe["id"]}
    moved = 0
    while moved < cells and 0 <= x + dx < battle_map.WIDTH and 0 <= y + dy < battle_map.HEIGHT and (x + dx, y + dy) not in taken:
        x, y, moved = x + dx, y + dy, moved + 1
    foe["x"], foe["y"] = x, y
    return moved


class _Cast:
    """Un sort en train d'être lancé. `foe` est un combattant, ou un héros visé par un autre héros."""

    def __init__(self, engine: Any, cid: str, hero: dict[str, Any], power: dict[str, Any], combat: dict[str, Any] | None) -> None:
        self.engine, self.cid, self.hero, self.power, self.combat = engine, cid, hero, power, combat
        self.build = srd.build_of(hero)
        self.me = next((c for c in (combat or {}).get("combatants") or [] if c["id"] == hero["id"]), {"id": hero["id"], "name": hero["name"]})
        self.rolls: Rolls = []
        self.notes: Notes = []
        self.slot = int(power["level"] or 0)

    def roll(self, expr: str, label: str) -> int:
        res = roll_expression(expr, label=label, rng=self.engine.rng)
        self.rolls.append(res.to_dict())
        return res.total

    @staticmethod
    def is_hero(target: dict[str, Any]) -> bool:
        return target.get("kind") != "enemy" and "archetype" in target

    def hurt(self, target: dict[str, Any], damage: int, how: str, crit: bool = False) -> None:
        """Applique les dégâts et l'écrit comme n'importe quel coup."""
        extra: Notes = []
        if self.is_hero(target):
            fresh = self.engine.db.get_player(target["id"])
            damage, left, extra = soak(self.engine, self.cid, fresh, damage)
            conds = [c for c in fresh.get("conditions") or [] if c != "Inconscient"] + (["Inconscient"] if left == 0 else [])
            self.engine.db.update_player(target["id"], {"hp": left, "conditions": conds})
            state = " — TOMBE INCONSCIENT !" if left == 0 else f" ({left}/{fresh['hp_max']} PV restants)"
            c_rolls, c_notes = shaken(self.engine, self.cid, target["id"], damage, self.combat)
            self.rolls += c_rolls
            extra += c_notes
            if left == 0:
                extra += self.engine.free_captives(self.cid, holder_id=target["id"])
        else:
            left = target["hp"] = max(0, int(target["hp"]) - damage)
            after_attack(target, True)
            if left == 0:
                target["alive"] = False
                self.engine.free_captives(self.cid, target_id=target["id"])
            npc = self.engine.db.get_npc(target["id"])
            if npc and npc["campaign_id"] == self.cid:
                self.engine.db.update_npc(npc["id"], {"hp": left, "is_alive": left > 0})
            state = " — VAINCU !" if left == 0 else f" ({left}/{target['hp_max']} PV restants)"
        self.notes.append(f"⚔️ {'COUP CRITIQUE ! ' if crit else ''}{self.hero['name']} touche {target['name']} avec {self.power['name']} "
                          f"({how}) et inflige {damage} dégâts{state}.")
        self.notes += extra

    def missed(self, target: dict[str, Any], how: str) -> None:
        self.notes.append(f"🛡️ {self.hero['name']} attaque {target['name']} avec {self.power['name']} ({how}) mais le sort est évité.")

    def mark(self, target: dict[str, Any], key: str, dc: int = 0, **more: Any) -> None:
        if self.is_hero(target):
            return
        _remove(target, key)
        target["effects"].append({"key": key, "by": self.hero["id"], "name": self.power["name"], "dc": dc,
                                  "focus": bool(self.power.get("focus")), **more})

    def shoot(self, target: dict[str, Any], bonus: int = 0) -> None:
        """Attaque de sort : d20 + bonus de magie contre la défense."""
        ac = srd.armor_class(self.engine.db.get_player(target["id"])) if self.is_hero(target) else int(target["ac"])
        if self.combat and "x" in self.me and "x" in target and self.power["kind"] != "spirit" and battle_map.covered(
                self.combat, battle_map.pos(self.me), battle_map.pos(target)):
            ac += 2
            self.notes.append(f"🪨 {target['name']} est en partie à couvert (+2 CA).")
        mode = "advantage" if target["id"] in self.engine.captives(self.cid) else edge(target, "normal")
        hero = self.engine.db.get_player(self.hero["id"])
        res, notes = hero_d20(self.engine, hero, srd.spell_bonus(hero, self.build), ac, mode,
                              f"Attaque ({self.power['name']}) — {hero['name']} → {target['name']}", attack=True)
        self.rolls.append(res.to_dict())
        self.notes += notes
        crit = res.is_critical_success or bool(res.success and helpless(self.me, target))
        if not res.success:
            after_attack(target, False)
            return self.missed(target, f"jet {res.total} vs CA {ac}")
        expr = _dice(self.power, hero, self.slot)
        if crit:
            count, sides = expr.split("d")
            expr = f"{int(count) * 2}d{sides}"
        damage = max(1, self.roll(expr, f"Dégâts ({self.power['name']})") + bonus)
        if any(e["key"] == "marque" and e["by"] == hero["id"] for e in target.get("effects") or []):
            damage += self.roll("1d6", "Marque du chasseur")
        self.hurt(target, damage, f"jet {res.total} vs CA {ac}", crit)
        effect = self.power.get("effect")
        if effect and int(target.get("hp", 0)) > 0:
            self.mark(target, effect, turns=2 if effect == "repere" else 1)

    def saves(self, target: dict[str, Any], dc: int, damage: int) -> None:
        """La cible résiste ou subit."""
        p, stat = self.power, self.power["save"]
        about = f"{target['name']} {target.get('role', '')} {target.get('race', '')}"
        if p.get("effect") == "endormi" and _SLEEPLESS.search(about):
            self.notes.append(f"💨 {target['name']} ne dort jamais : le sommeil n'a aucune prise.")
            return
        if self.is_hero(target):
            hero = self.engine.db.get_player(target["id"])
            saves = srd.CLASSES.get(srd.build_of(hero)["class"], {}).get("saves", ())
            mod = srd.modifier(hero, stat) + (proficiency_bonus(int(hero["level"])) if stat in saves else 0)
            res = roll_expression(f"1d20{mod:+d}", label=f"Sauvegarde de {STAT_NAMES[stat]} — {hero['name']}", dc=dc, rng=self.engine.rng)
            ok, total, roll = bool(res.success), res.total, {**res.to_dict(), "side": "enemy"}
        else:
            # Un adversaire en plein combat se méfie : il résiste mieux au charme.
            wary = p.get("effect") == "charme" and bool(self.combat)
            ok, total, roll = _resist(self.engine, target, stat, dc, "advantage" if wary else "normal")
        if roll:
            self.rolls.append(roll)
        how = f"jet de sauvegarde {total} vs DD {dc}" if roll else "jet de sauvegarde impossible"
        if p.get("dice"):
            if not ok or p.get("half"):
                self.hurt(target, max(1, damage // 2) if ok else damage, how + (", moitié des dégâts" if ok else ""))
            else:
                self.missed(target, how)
        elif ok:
            self.notes.append(f"💨 {target['name']} résiste à {p['name']} ({how}).")
        if ok or int(target.get("hp", 1)) <= 0:
            return
        if p.get("push") and self.combat and "x" in target:
            pushed = _push(self.combat, self.me, target, p["push"])
            if pushed:
                self.notes.append(f"💥 {target['name']} est repoussé de {battle_map.meters(pushed)}.")
        if p.get("effect"):
            if self.is_hero(target):
                self.notes.append(f"🌀 {target['name']} en subit l'effet le temps de la scène.")
                return
            self.mark(target, p["effect"], dc)
            told = _STATE[p["effect"]].format(self.hero["name"])
            self.notes.append(f"🌀 {target['name']} {told}" + (f" ({how})." if not p.get("dice") else "."))

    def bless(self, friend: dict[str, Any], until: int) -> None:
        """Pose un effet utile sur un héros."""
        key = self.power["effect"]
        hero = self.engine.db.get_player(friend["id"])
        build = srd.build_of(hero)
        build["effects"] = [e for e in build["effects"] if e["key"] != key]
        effect = {"key": key, "by": self.hero["id"], "name": self.power["name"], "until": until, "focus": bool(self.power.get("focus")),
                  "fight": bool(self.combat) and self.power.get("minutes", 0) <= _SHORT_LIVED}
        build["effects"].append(effect)
        patch: dict[str, Any] = {"build": build}
        if key == "aide":
            effect["hp"] = 5 * max(1, self.slot - 1)
            patch["hp_max"], patch["hp"] = int(hero["hp_max"]) + effect["hp"], int(hero["hp"]) + effect["hp"]
            patch["conditions"] = [c for c in hero.get("conditions") or [] if c != "Inconscient"]
        self.engine.db.update_player(hero["id"], patch)


def _friend(engine: Any, cid: str, hero: dict[str, Any], target: str) -> dict[str, Any] | None:
    low = (target or "").casefold().strip()
    if not low:
        return engine.db.get_player(hero["id"])
    return next((p for p in engine.db.list_players(cid) if low in (p["id"].casefold(), p["name"].casefold())), None)


def _present_npc(engine: Any, cid: str, target: str) -> dict[str, Any] | None:
    npc = engine.db.get_npc(target) if target else None
    here = (engine.db.get_campaign(cid) or {}).get("current_location_id")
    return npc if npc and npc["campaign_id"] == cid and npc["is_alive"] and npc["location_id"] == here else None


def cast(engine: Any, cid: str, hero: dict[str, Any], pid: str, target: str = "", level: int = 0,
         thing: bool = False) -> tuple[Rolls, Notes]:
    """Lance un sort ou une capacité. `target` : identifiant d'un combattant, d'un héros ou d'un PNJ présent.

    `thing` : hors combat, le joueur vise un objet ou un lieu. Le sort part, le MJ en juge l'effet.
    """
    db = engine.db
    fighting = _fighting(engine, cid)
    if fighting:
        engine.let_act(cid, hero["id"])
        fighter = engine.current_fighter(cid)
        if fighter and fighter["id"] != hero["id"]:
            return [], [f"⏳ Ce n'est pas encore son tour : c'est à {fighter['name']} d'agir."]
    hero = db.get_player(hero["id"])
    why = blocked(engine, cid, hero, pid)
    if why:
        return [], [why]
    if not (hero.get("build") or {}).get("v"):
        _save(engine, hero["id"], srd.build_of(hero))  # la fiche d'avant ces règles est fixée au premier sort
        hero = db.get_player(hero["id"])
    power, camp = POWERS[pid], db.get_campaign(cid) or {}
    combat = copy.deepcopy(camp.get("combat")) if fighting else None
    if combat:
        engine._sync_combat_player_hp(cid, combat)
        engine._ensure_map(camp, combat)
        for c in combat["combatants"]:
            if c["id"] == hero["id"]:
                c["defending"] = False
    it = _Cast(engine, cid, hero, power, combat)

    # 1. Qui est visé ? Rien n'est dépensé tant que ce n'est pas clair.
    aimed: dict[str, Any] | None = None
    npc = None
    if power["who"] == "foe":
        friend = _friend(engine, cid, hero, target) if target else None
        if friend:
            aimed = friend
            if combat and (spot := next((c for c in combat["combatants"] if c["id"] == friend["id"] and "x" in c), None)):
                aimed = {**friend, "x": spot["x"], "y": spot["y"]}
        elif combat:
            aimed = engine._find_combat_target(combat, target or None)
        elif power.get("social") and (npc := _present_npc(engine, cid, target)):
            aimed = {**npc, "kind": "enemy", "effects": []}
        if thing and not aimed and not combat:
            _, paid = _pay(hero, it.build, power, level)
            _save(engine, hero["id"], it.build)
            return [], [f"✨ {hero['name']} lance {power['name']}{paid}.", f"🔹 Effet : {power['text']}"]
        if not aimed or int(aimed.get("hp", 1)) <= 0:
            return [], [f"✋ {power['name']} : sur qui ? Nommez quelqu'un de présent. Rien n'est dépensé."]
        if why := blocked(engine, cid, hero, pid, aimed):
            return [], [why]
    elif power["who"] == "friend":
        aimed = _friend(engine, cid, hero, target)
        if not aimed and power["kind"] == "heal":
            aimed = npc = _present_npc(engine, cid, target)
        if not aimed:
            return [], [f"✋ {power['name']} : sur qui ? Nommez un compagnon présent. Rien n'est dépensé."]
        if power.get("other") and aimed["id"] == hero["id"]:
            aimed = next((p for p in db.list_players(cid) if p["id"] != hero["id"] and int(p["hp"]) > 0), None)
            if not aimed:
                return [], [f"✋ {power['name']} aide quelqu'un d'autre, et {hero['name']} est seul. Rien n'est dépensé."]
        if power["kind"] == "heal" and int(aimed["hp"]) >= int(aimed["hp_max"]):
            return [], [f"✋ {aimed['name']} a déjà tous ses PV : {power['name']} n'est pas lancé."]
        if pid == "armure_mage" and any(i.get("kind") == "armor" for i in aimed.get("inventory") or []):
            return [], [f"✋ {aimed['name']} porte déjà une armure : {power['name']} n'aurait aucun effet."]

    # 2. S'approcher si la portée l'exige.
    if combat and aimed and aimed["id"] != hero["id"] and "x" in it.me and power["kind"] != "spirit":
        spot = aimed if "x" in aimed else next((c for c in combat["combatants"] if c["id"] == aimed["id"] and "x" in c), None)
        if spot:
            near, it.rolls, it.notes = engine._close_in(cid, combat, it.me, spot, min(battle_map.RANGED, power["reach"]))
            if not near:
                rolls, notes = engine._end_turn(cid, combat, it.notes)
                return it.rolls + rolls, notes
            hero = it.hero = db.get_player(hero["id"])
            it.build = srd.build_of(hero)

    # 3. Payer, puis changer de concentration.
    again = _standing_spell(it.build, power)
    it.slot, paid = _pay(hero, it.build, power, level)
    _save(engine, hero["id"], it.build)
    who = "utilise" if power["level"] is None else "lance"
    onto = f" sur {aimed['name']}" if aimed and aimed["id"] != hero["id"] and power["who"] == "friend" else ""
    it.notes.append(f"✨ {hero['name']} {who} {power['name']}{onto}{paid}.")
    until = _now(engine, cid) + max(_SHORT_LIVED, power.get("minutes", 0))
    if power.get("focus") and not again:
        lost = unfocus(engine, cid, hero["id"], combat)
        if lost:
            it.notes.append(f"💨 Sa concentration change : {lost} s'arrête.")
        it.build = srd.build_of(db.get_player(hero["id"]))
        it.build["focus"] = {"power": pid, "until": until, "fight": bool(combat) and power.get("minutes", 0) <= _SHORT_LIVED}
        _save(engine, hero["id"], it.build)

    _resolve(it, aimed, npc, until)

    # 4. Le tour : une action rapide le laisse continuer.
    if not combat:
        return it.rolls, it.notes
    engine._sync_combat_player_hp(cid, combat)
    foes = [c for c in battle_map.standing(combat) if c["kind"] == "enemy" and c["id"] not in engine.captives(cid)]
    if foes and all(_has(c, "charme") for c in foes):
        combat["active"] = False
        combat["log"] = (combat.get("log") or [])[-20:] + it.notes
        db.update_campaign(cid, {"combat": combat})
        expire(engine, cid)
        return it.rolls, [*it.notes, "🕊️ Plus personne ne veut se battre : le combat cesse.", *engine.revive_downed(cid)]
    if not power.get("bonus"):
        if power["level"] and not again:
            combat["spent"] = {**(combat.get("spent") or {}), "id": hero["id"], "slot": True}
        rolls, notes = engine._end_turn(cid, combat, it.notes)
        return it.rolls + rolls, notes
    spent = combat.get("spent") or {}
    combat["spent"] = {"id": hero["id"], "bonus": True, "slot": bool(spent.get("slot") or ("emplacement de" in paid))}
    combat["moved"] = {"id": hero["id"], "steps": engine._steps_done(combat, it.me)}
    ended, end_notes = engine._check_combat_victory_or_defeat(cid, combat)
    it.notes += end_notes
    combat["log"] = (combat.get("log") or [])[-20:] + it.notes
    db.update_campaign(cid, {"combat": combat})
    if ended:
        it.notes += expire(engine, cid)
    else:
        it.notes.append(f"▶️ {hero['name']} peut encore agir : c'était une action rapide.")
    return it.rolls, it.notes


def _resolve(it: _Cast, aimed: dict[str, Any] | None, npc: dict[str, Any] | None, until: int) -> None:
    engine, cid, hero, power, combat = it.engine, it.cid, it.hero, it.power, it.combat
    db, kind, pid = engine.db, power["kind"], power["id"]
    mod = srd.modifier(hero, srd.cast_stat(hero, it.build))
    if kind == "attack":
        for _ in range(power.get("shots", 1) + (max(0, it.slot - power["level"]) if power.get("shots") else 0)):
            if int(aimed.get("hp", 0)) > 0:
                it.shoot(aimed)
            elif combat and (rest_foes := [c for c in battle_map.standing(combat) if c["kind"] == "enemy"]):
                aimed = rest_foes[0]
                it.shoot(aimed)
    elif kind == "spirit":
        it.shoot(aimed, mod)
    elif kind == "missile":
        darts = 3 + max(0, it.slot - 1)
        while darts > 0 and aimed:
            # Assez de fléchettes pour l'abattre, le reste sur le suivant.
            total, count = 0, 0
            while darts > 0 and total < int(aimed["hp"]):
                total += it.roll("1d4+1", f"Fléchette — {aimed['name']}")
                count, darts = count + 1, darts - 1
            it.hurt(aimed, total, f"jet inutile, {count} fléchette{'s' if count > 1 else ''}")
            aimed = next((c for c in battle_map.standing(combat or {}) if c["kind"] == "enemy"), None)
    elif kind == "save":
        targets = _area(combat, it.me, aimed, power["area"]) if combat and power.get("area") and not it.is_hero(aimed) else [aimed]
        damage = it.roll(_dice(power, hero, it.slot), f"Dégâts ({power['name']})") if power.get("dice") else 0
        dc = srd.save_dc(hero, it.build, power)
        for t in targets:
            it.saves(t, dc, damage)
        if npc and pid == "charme" and _has(aimed, "charme"):
            meta = copy.deepcopy((db.get_campaign(cid) or {}).get("director_meta") or {})
            meta.setdefault("charmed", {})[npc["id"]] = {"until": until, "by": hero["name"], "relation": int(npc["relation"])}
            db.update_campaign(cid, {"director_meta": meta})
            db.update_npc(npc["id"], {"relation": max(40, int(npc["relation"])), "mood": f"Sous le charme de {hero['name']}"})
        elif npc and pid == "charme":
            db.update_npc(npc["id"], {"relation": int(npc["relation"]) - 10, "mood": "Méfiant"})
    elif kind == "mark":
        for c in (combat or {}).get("combatants") or []:
            if c.get("effects"):
                c["effects"] = [e for e in c["effects"] if not (e["key"] == "marque" and e["by"] == hero["id"])]
        it.mark(aimed, "marque")
        it.notes.append(f"🎯 {aimed['name']} est marqué : chaque attaque réussie de {hero['name']} lui fera 1d6 dégâts de plus.")
    elif kind == "heal":
        gained = max(1, it.roll(_dice(power, hero, it.slot), f"Soin — {power['name']}") + mod)
        before, top = int(aimed["hp"]), int(aimed["hp_max"])
        after = min(top, before + gained)
        if npc:
            db.update_npc(npc["id"], {"hp": after})
        else:
            db.update_player(aimed["id"], {"hp": after, "conditions": [c for c in aimed.get("conditions") or [] if c != "Inconscient"]})
        it.notes.append(f"💚 {aimed['name']} récupère {after - before} PV ({after}/{top} PV)" + (" et reprend connaissance." if before <= 0 else "."))
    elif kind == "wind":
        gained = it.roll(f"1d10+{int(hero['level'])}", "Second souffle")
        after = min(int(hero["hp_max"]), int(hero["hp"]) + gained)
        db.update_player(hero["id"], {"hp": after})
        it.notes.append(f"💚 {hero['name']} récupère {after - int(hero['hp'])} PV ({after}/{hero['hp_max']} PV).")
    elif kind == "rage":
        lost = unfocus(engine, cid, hero["id"], combat)
        it.bless(hero, until)
        it.notes.append(f"🔥 {hero['name']} entre en rage : dégâts reçus divisés par deux, coups plus forts."
                        + (f" {lost} s'arrête." if lost else ""))
    elif kind in ("buff", "aid"):
        others = sorted((p for p in db.list_players(cid) if p["id"] != aimed["id"]), key=lambda p: (p["id"] != hero["id"], int(p["hp"])))
        friends = [aimed, *others][:power.get("crowd", 1) + (max(0, it.slot - power["level"]) if pid == "benediction" else 0)]
        for f in friends:
            it.bless(f, until)
        names = ", ".join(f["name"] for f in friends)
        now = db.get_player(aimed["id"])
        it.notes.append({"armure_mage": f"🔹 Défense de {names} : {srd.armor_class(now)} pendant huit heures.",
                         "bouclier_foi": f"🔹 Défense de {names} : {srd.armor_class(now)}.",
                         "beni": f"🔹 {names} : +1d4 à chaque attaque.", "assistance": f"🔹 {names} : +1d4 à son prochain jet de compétence.",
                         "aide": f"🔹 {names} : +{5 * max(1, it.slot - 1)} PV et PV maximum pendant huit heures.",
                         "inspire": f"🎶 {names} pourra ajouter 1d6 à un jet raté."}[power["effect"]])
    elif kind == "step":
        if combat and "x" in it.me:
            foes = [battle_map.pos(c) for c in battle_map.standing(combat) if c["kind"] == "enemy"]
            taken = battle_map._walls(combat) | {battle_map.pos(c) for c in battle_map.standing(combat)}
            here = battle_map.pos(it.me)
            cells = [(x, y) for x in range(battle_map.WIDTH) for y in range(battle_map.HEIGHT)
                     if (x, y) not in taken and battle_map.distance(here, (x, y)) <= 6]
            if cells:
                it.me["x"], it.me["y"] = max(cells, key=lambda c: min((battle_map.distance(c, f) for f in foes), default=0))
        it.notes.append(f"🌫️ {hero['name']} disparaît dans une brume argentée et reparaît à quelques pas, hors d'atteinte.")
    else:
        it.notes.append(f"🔹 Effet : {power['text']}")


# ===================== CE QUE LE JOUEUR A DIT =====================

_VERB = re.compile(r"\b(?:lanc|incant|jet|invoqu|projett|projet|utilis|envoi|activ|d[ée]clench|fai[st]|cré|conjur|tir|inject|administr)\w*", re.I)
_ELEMENT = re.compile(r"\b(?:boules?|rayons?|jets?|traits?|[ée]clairs?|lames?|fl[èe]ches?|vagues?|murs?|pluies?|t[ée]mp[êe]tes?|explosions?|sorts?)\s+"
                      r"(?:de|d['’]|du|sacr|magiqu)", re.I)
_REMEDY = re.compile(r"\b(?:potions?|stims?|baumes?|bandages?|herbes?|fioles?|onguents?|trousse)\b", re.I)


def _said(clause: str, power: dict[str, Any]) -> bool:
    if power.get("bare") and re.search(power["bare"], clause, re.I):
        return True
    if not _VERB.search(clause):
        return False
    if re.search(power["say"], clause, re.I):
        return True
    # La dictée écrit « flamme sacré » ou « projectil magique » : on compare des suites de mots.
    name = combat_intent._words(power["name"])
    words = combat_intent._words(clause)
    if len("".join(name)) < 8:
        return False
    return any(SequenceMatcher(None, " ".join(words[i:i + len(name)]), " ".join(name)).ratio() >= 0.86
               for i in range(len(words) - len(name) + 1))


def wanted(text: str, hero: dict[str, Any]) -> tuple[str, str]:
    """(sort, refus) lus dans la phrase. ('', '') : il n'est pas question de magie."""
    if "?" in (text or ""):
        return "", ""
    build = srd.build_of(hero)
    mine = srd.known(build)
    clauses = combat_intent.affirmed_clauses(text)
    # Le nom le plus long d'abord : « bouclier de la foi » n'est pas « bouclier ».
    order = sorted((p for p in POWERS if POWERS[p].get("world", "") == srd.world(build)), key=lambda p: (p not in mine, -len(POWERS[p]["name"])))
    for clause in clauses:
        for pid in order:
            power = POWERS[pid]
            if not _said(clause, power) or power["kind"] == "heal" and _REMEDY.search(text):
                continue
            if pid in mine:
                heals = [p for p in mine if POWERS[p]["kind"] == "heal"]
                if power["kind"] == "heal" and not re.search(power["say"], clause, re.I) and not any(_usable(hero, build, p) for p in heals):
                    return "", ""  # plus d'emplacement : « je soigne » redevient une potion
                return pid, ""
            if any(_said(clause, POWERS[p]) for p in mine):
                continue
            if power["kind"] == "heal" and (other := [p for p in mine if POWERS[p]["kind"] == "heal" and _usable(hero, build, p)]):
                return other[0], ""  # « je soigne » : le soin qu'il connaît, quel que soit son nom
            named = _VERB.search(clause) and re.search(power["say"], clause, re.I)
            if build["stat"] and power["level"] is not None and named and pid != "bouclier":
                return "", f"✋ {hero['name']} ne connaît pas {power['name']}. {_menu(hero, build)}"
    magic = [c for c in clauses if combat_intent._SPELL.search(c) and combat_intent._CAST.search(c) and combat_intent._ACTS.search(c)]
    strikes = [p for p in mine if POWERS[p]["level"] == 0 and POWERS[p]["who"] == "foe"]
    loose = magic or [c for c in clauses if strikes and _VERB.search(c) and _ELEMENT.search(c) and combat_intent._ACTS.search(c)]
    if not loose:
        return "", ""
    if not build["stat"] and not strikes:
        return ("", f"✋ {hero['name']} n'est pas magicien : aucun sort sur sa fiche, rien ne se produit.") if magic else ("", "")
    if not strikes:
        return "", f"✋ {hero['name']} doit dire quel sort. {_menu(hero, build)}"
    # « Une boule de feu » n'est pas sur la fiche : le tour de magie qui lui ressemble part à la place.
    near = next((p for p in strikes if re.search(POWERS[p].get("like", r"(?!)"), loose[0], re.I)), "")
    if near or re.search(r"\b(?:un|mon|ma|une)\s+sort(?:il[èe]ge)?s?\b(?!\s+(?:de|d['’]|pour|qui)\b)", loose[0], re.I):
        return near or strikes[0], ""
    return "", f"✋ {hero['name']} ne connaît pas ce sort. {_menu(hero, build)}"


def _usable(hero: dict[str, Any], build: dict[str, Any], pid: str) -> bool:
    p = POWERS[pid]
    return p["level"] == 0 or bool(srd.uses_left(hero, build, p) if p["level"] is None else _slot(hero, build, p))


def slot_said(text: str) -> int:
    found = re.search(r"\bniveau\s+([1-3]|un|deux|trois)\b", text or "", re.I)
    return {"un": 1, "deux": 2, "trois": 3}.get(found[1].lower(), 0) or int(found[1]) if found else 0


def _sound(word: str) -> str:
    """Un prénom à peu près comme il s'entend : « Milau » et « Milot » valent « Milo »."""
    word = re.sub(r"e?aux?", "o", word.casefold()).replace("ph", "f").replace("y", "i")
    return re.sub(r"(\w)\1", r"\1", re.sub(r"(?<=\w{3})[tsdx]$", "", word))


def aim(engine: Any, snapshot: dict[str, Any], hero: dict[str, Any], pid: str, text: str) -> str:
    """Identifiant de celui que vise la phrase, ou '' : le sort choisit alors seul, ou demande qui."""
    power, heroes = POWERS[pid], snapshot["players"]
    named = [h for h in heroes if h["id"] != hero["id"] and re.search(rf"\b{re.escape(h['name'].split()[0])}\b", text, re.I)]
    if power["who"] == "friend":
        if named:
            return named[0]["id"]
        npc = consequences.aimed(snapshot["present_npcs"], text) if power["kind"] == "heal" else None
        if npc:
            return npc["id"]
        if power["kind"] != "heal":
            return hero["id"]
        # « Je lance mon soin sur Milau » : « mon » parle du sort, et la dictée écorche les prénoms.
        heard = [w for w in re.findall(r"[^\W\d_]{3,}", text) if w[0].isupper()] + [m[1] for m in re.finditer(r"\b(?:sur|[àa])\s+([^\W\d_]{3,})", text)]
        close = max(((SequenceMatcher(None, _sound(w), _sound(h["name"].split()[0])).ratio(), h["id"]) for w in heard for h in heroes), default=(0, ""))
        if close[0] >= 0.72:
            return close[1]
        if re.search(r"\b(?:moi|me)\b|\bm['’]|\bmes\s+(?:blessures?|plaies?)\b", text, re.I):
            return hero["id"]
        # Le plus mal en point, soi compris.
        return min(heroes, key=lambda h: (int(h["hp"]) / max(1, int(h["hp_max"])), h["id"] != hero["id"]))["id"]
    if power["who"] != "foe":
        return ""
    combat = snapshot.get("combat") or {}
    if combat.get("active"):
        foes = [c for c in battle_map.standing(combat) if c["kind"] == "enemy"]
        found = combat_intent._best(text, foes)
        if found:
            return found[0]["id"]
        if named:
            return named[0]["id"]
        held = engine.captives(snapshot["campaign"]["id"])
        me = next((c for c in combat["combatants"] if c["id"] == hero["id"]), {})
        free = [c for c in foes if c["id"] not in held and not (power.get("effect") and _has(c, power["effect"]))] or foes
        return min(free, key=lambda c: battle_map.distance(battle_map.pos(me), battle_map.pos(c)) if "x" in me and "x" in c else 0)["id"] if free else ""
    npc = consequences.aimed(snapshot["present_npcs"], text)
    return npc["id"] if npc else named[0]["id"] if named else ""
