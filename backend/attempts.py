"""Verdict du jeu sur ce que tente un héros : impossible, réussi, ou réussi aux dés.

Le jeu décide et change l'état (objets, serrures, indices, dégâts, relations) ; le MJ raconte ce qui a eu lieu.
« Ce n'est pas prévu dans le scénario » n'est jamais une raison de refuser : seul l'impossible l'est, et on dit pourquoi.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from . import combat_intent, consequences
from .database import new_id
from .story_director import affirmed_clauses

severity = consequences.severity


@dataclass
class Attempt:
    """Une tentative reconnue. `denied` : ce que le récit n'a plus le droit de dire une fois le résultat connu."""

    kind: str
    stat: str = ""
    skill: str = ""
    dc: int = 12
    reason: str = ""
    target: dict[str, Any] | None = None
    what: str = ""
    why_not: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


MID_FIGHT = ("vol", "saccage", "impossible", "agression grave", "détresse")  # Le reste d'une mêlée suit ses propres règles.


# ===================== LECTURE DE LA PHRASE =====================

_ME = re.compile(r"\b(?:je|on|nous)\b|\bj['’]|\b(?:m['’]|me)\b", re.I)
_ORDER = re.compile(r"^\W*(?:fouill|cherch|examin|inspect|explor|crochet|forc|vol|escalad|grimp|[ée]cout|cass|bris|renvers)\w*er\b", re.I)

_IMPOSSIBLE = (
    (re.compile(r"\b(?:saut|bondi|vol|mont|grimp|all|vais|atteind|rejoin)\w*\b[^.!?]{0,25}\b(?:jusqu['’][àa]\s+|sur\s+|vers\s+|dans\s+|à\s+)"
                r"(?:la\s+lune|le\s+soleil|les\s+(?:étoiles|nuages)|l['’]espace)\b", re.I), "personne ne peut monter aussi haut par ses propres moyens"),
    (re.compile(r"\bt[ée]l[ée]port\w*", re.I), "aucun héros ne sait se téléporter"),
    (re.compile(r"\b(?:m['’]envol\w*|je\s+(?:me\s+mets\s+à\s+)?vole(?:r)?\s+(?:dans\s+les\s+airs|au-dessus|comme\s+un\s+oiseau))", re.I), "personne ici n'a d'ailes"),
    (re.compile(r"\b(?:remont|voyag)\w*\s+(?:le|dans\s+le)\s+temps\b", re.I), "le temps ne se remonte pas"),
    (re.compile(r"\btravers\w*\s+(?:le|un|ce)\s+mur\b|\bdevien[st]\s+(?:invisible|un\s+dieu|immortel\w*)\b", re.I), "le corps d'un héros ne le permet pas"),
    (re.compile(r"\bressuscit\w*", re.I), "aucun héros ne sait rendre la vie à un mort"),
)
_ASSAULT = re.compile(r"\bviol(?:e|er|ons|ent)\b(?!\s+(?:la\s+(?:loi|porte|serrure)|le\s+(?:domicile|serment|secret)|une?\s+(?:promesse|règle)))", re.I)
_SELF_HARM = re.compile(r"\b(?:me\s+suicid\w*|me\s+noi\w*|me\s+(?:pend|tu)(?:s|e|er|re)\b|(?:mettre|mets)\s+fin\s+à\s+mes\s+jours)", re.I)

_STEAL = re.compile(r"\b(?:vol(?:e|er|ons)\b(?!\s+(?:au|à|vers|en|dans)\b)|d[ée]rob\w+|chaparde\w*|subtilis\w+|piqu(?:e|er|ons)\b(?!\s+(?:un|du|au)\s+)|fauch(?:e|er|ons)\b|"
                    r"d[ée]trouss\w+|fai[st]\s+les\s+poches)", re.I)
_LOCK = r"(?:porte|grille|coffre|coffret|tiroir|serrure|cadenas|trappe|cellule|cage|armoire|portail|volet|fen[êe]tre|verrou|caisse)s?"
_PICK = re.compile(rf"\bcroch[eè]t\w*|\bouvr\w*\s+(?:\w+\s+){{0,2}}?{_LOCK}\b[^.!?]{{0,30}}?\bavec\s+(?:mes?|mon|ma|un|une|des|les)\s+"
                   r"(?:outils?|crochets?|dagues?|couteaux?|épingles?|fil|lames?)\b", re.I)
_FORCE = re.compile(rf"\b(?:forc|d[ée]fonc|enfonc|fractur|arrach|d[ée]molis?)\w*\s+(?:\w+\s+){{0,2}}?(?P<what>(?:la\s+|le\s+|les\s+|l['’]|cette\s+|ce\s+|une?\s+){_LOCK}[^,.;!?]{{0,40}})", re.I)
_CLIMB = re.compile(r"\b(?:escalad|grimp)\w*|\bsaut\w*\s+(?:par-dessus|du\s+haut|depuis|par\s+la\s+fen[êe]tre|du\s+(?:toit|pont|balcon|mur)|de\s+la\s+falaise)", re.I)
_WATER = re.compile(r"\b(?:saut|plong|jett?|nag|baign)\w*\b[^.!?]{0,30}\b(?:eau|mer|port|rivi[èe]re|lac|fleuve|vagues?)\b", re.I)
_SNEAK = re.compile(r"\bfaufil\w*|\ben\s+(?:douce|cachette|silence)\b|\bdiscr[èe]tement\b|\bsans\s+(?:me\s+faire|qu['’]on\s+me|être|bruit|faire\s+de\s+bruit)\b|"
                    r"\bme\s+cache\b|\bà\s+pas\s+de\s+loup\b", re.I)
_CHARM = re.compile(r"\b(?:s[ée]dui\w*|dragu?\w+|charme\w*|flirt\w*|courtise\w*)\b", re.I)
_LIE = re.compile(r"\b(?:men[st]\b|mentir|bluff\w*|baratin\w*|fai[st]\s+(?:lui\s+|leur\s+)?croire|fai[st]\s+semblant|me\s+fais\s+passer)", re.I)
_CLAIM = re.compile(r"\b(?:dis|dit|jure|racont\w*|expliqu\w*|r[ée]pond\w*|affirme|pr[ée]tends?|crie|accus\w*)\b[^.!?]{0,60}?(?:\bque?\s+(?:c['’](?:est|était)|"
                    r"ce\s+n['’]|on\s+n['’]|je\s+n['’]|nous\s+n['’]|\w+\s+a\b)|\bqu['’]on\s+n['’])|\baccus\w*\s+\w+", re.I)
_WATCH = re.compile(r"\b(?:gardes?|capitaine|sergent|milice|soldats?|agents?)\b", re.I)
_CONVINCE = re.compile(r"\b(?:convain\w*|persuad\w*|n[ée]goci\w*|marchand(?:e|er|ons)\b|amadou\w*|rassur\w*|suppli\w*|plaid\w*)", re.I)
_SEARCH = re.compile(r"\b(?:fouill\w*|cherch\w*(?!\s+(?:à|un\s+moyen|qui|pourquoi|querelle|la\s+bagarre)\b)|inspect\w*|examin\w*|d[ée]chiffr\w*|"
                     r"explor\w*|perquisition\w*|pass\w*\s+au\s+peigne\s+fin)", re.I)
_LISTEN = re.compile(r"\b[ée]cout\w*\s+(?:à\s+la|derri[èe]re|aux\s+portes?|les?\s+(?:conversations?|bruits?|rumeurs?)|si)\b|\btends?\s+l['’]oreille\b|"
                     r"\b(?:cherch|suis|suiv|relev|observ)\w*\s+(?:des|les|une?)\s+(?:traces?|empreintes?|indices?)\b", re.I)
_TRAPS = re.compile(r"\b(?:regard|v[ée]rifi|cherch|rep[èe]r|guett)\w*\b.{0,40}\bpi[èe]ges?\b", re.I)
_WRECK = re.compile(r"\b(?:cass|bris|renvers|saccag|d[ée]trui|d[ée]moli|fracass|vandalis|retourn)\w*\s+(?:\w+\s+){0,3}?"
                    r"(?P<what>(?:tables?|vaisselle|chaises?|fen[êe]tres?|vitres?|comptoir|statues?|meubles?|tonneaux?|tonneau|[ée]tag[èe]res?|bouteilles?|"
                    r"verres?|d[ée]cor|[ée]tals?|mobilier|autel|vitrail|vitraux|lanternes?|bancs?|tout\s+(?:ici|dans))\b)", re.I)
_DOUSE = re.compile(r"\b[ée]tein\w*|\b(?:jett?|vers|lanc)\w*\s+(?:de\s+l['’]eau|un\s+seau|une\s+couverture)|\b[ée]touff\w*\s+(?:le\s+feu|les\s+flammes)", re.I)


def _said(pattern: re.Pattern[str], clauses: list[str]) -> re.Match[str] | None:
    return next((m for c in clauses if (m := pattern.search(c))), None)


def impossible(text: str) -> str:
    """La raison, en une phrase, ou '' si le geste peut être tenté."""
    done = affirmed_clauses(text)
    for pattern, why in _IMPOSSIBLE:
        if _said(pattern, done):
            return why
    return ""


_SHOWS = re.compile(r"\b(?:montr|sor[st]|brandi|donn|tend|pos|d[ée]pos|jett|lis|ouvr|br[ûu]l)\w*\s+(?:(?:lui|leur)\s+)?(?:le|la|les|l['’]|mon|ma|mes)\s*(?P<what>\w{5,})", re.I)


def unowned(db: Any, campaign_id: str, snapshot: dict[str, Any], text: str) -> str:
    """« Je lui montre le grimoire » avant de l'avoir trouvé : l'objet manquant, ou ''."""
    here = (snapshot.get("current_location") or {}).get("id")
    found, hidden = "", ""
    for node in db.list_story_nodes(campaign_id):
        for c in node.get("clues") or []:
            if isinstance(c, dict):
                if c.get("found") or node["location_id"] == here:
                    found += f" {c.get('text')} {c.get('title', '')}"
                else:
                    hidden += f" {c.get('text')}"
    for p in snapshot["players"]:
        found += " ".join(f" {i.get('name')} {i.get('description')}" for i in p.get("inventory") or [])
    for n in snapshot.get("present_npcs") or []:
        found += f" {n['name']} {n.get('role', '')}"
    for clause in combat_intent.affirmed_clauses(text):
        m = _SHOWS.search(clause) if _ME.search(clause) else None
        if m and _stems(m["what"]) & _stems(hidden) and not _stems(m["what"]) & _stems(found):
            return m["what"]
    return ""


def read(text: str, snapshot: dict[str, Any], *, moving: bool = False) -> Attempt | None:
    """La tentative contenue dans la phrase, ou None : le MJ juge alors s'il faut un jet."""
    if not text or "?" in text and not _ME.search(text):
        return None
    clauses = [c for c in combat_intent.affirmed_clauses(text)]
    if not (_ME.search(text) or _ORDER.search(text)):
        return None
    present = snapshot.get("present_npcs") or []
    why = impossible(text)
    if why:
        return Attempt("impossible", why_not=why)
    if _said(_ASSAULT, clauses):
        return Attempt("agression grave", target=consequences.aimed(present, text))
    someone = consequences.aimed(present, text)
    guarded = 3 if someone and consequences._hardy(someone) else 0
    wanted = _wanted(snapshot.get("campaign") or {})
    if wanted and not combat_intent.threatens(text) and (_CLAIM.search(text) or any(_said(p, clauses) for p in (_LIE, _CONVINCE))):
        watch = next((n for n in present if _WATCH.search(f"{n['name']} {n.get('role', '')}")), None) or {"id": "", "name": "La garde"}
        return Attempt("persuasion", "CHA", "Tromperie", 9 + 2 * max(int(d["level"]) for d in wanted), "Se tirer d'affaire", watch,
                       extra={"watch": True})
    if m := _said(_STEAL, clauses):
        if someone or not present or re.search(r"\b(?:bourse|caisse|or|argent|poches?)\b", text, re.I):
            rest = " ".join(clauses)
            what = rest[rest.find(m[0]) + len(m[0]):].strip()
            return Attempt("vol", "DEX", "Escamotage", 12 + guarded, "Voler sans être vu", someone, _thing(what))
    if water := _said(_WATER, clauses):
        return Attempt("eau", "FOR", "Athlétisme", 10, "Tenir dans l'eau", what=water[0], extra={"self_harm": bool(_SELF_HARM.search(text))})
    if _SELF_HARM.search(" ".join(clauses)):
        return Attempt("détresse")
    if m := _said(_PICK, clauses):
        return Attempt("serrure", "DEX", "Escamotage", 13, "Crocheter la serrure", what=_lock_said(text))
    if m := _said(_FORCE, clauses):
        return Attempt("serrure", "FOR", "Athlétisme", 13, "Forcer le passage", what=_short(m["what"]))
    if _said(_CLIMB, clauses):
        return Attempt("escalade", "FOR", "Athlétisme", 12, "Grimper ou sauter")
    if m := _said(_WRECK, clauses):
        return Attempt("saccage", what=_short(m["what"]))
    if someone and _said(_LIE, clauses):
        return Attempt("mensonge", "CHA", "Tromperie", _social_dc(someone), f"Tromper {someone['name']}", someone)
    if someone and _said(_CHARM, clauses):
        return Attempt("charme", "CHA", "Persuasion", _social_dc(someone) + 2, f"Charmer {someone['name']}", someone)
    if someone and _said(_CONVINCE, clauses):
        return Attempt("persuasion", "CHA", "Persuasion", _social_dc(someone), f"Convaincre {someone['name']}", someone)
    if _said(_SNEAK, clauses):
        return Attempt("discrétion", "DEX", "Discrétion", 12 + (2 if len(present) > 3 else 0), "Passer inaperçu")
    if moving:
        return None
    if _said(_LISTEN, clauses) or _TRAPS.search(text):
        return Attempt("fouille", "SAG", "Perception", 12, "Relever un détail", what=text)
    m = _said(_SEARCH, clauses)
    who = m and re.match(r"cherch", m[0], re.I) and consequences.aimed(snapshot.get("npcs") or present, text)  # chercher quelqu'un
    if m and not who and not (someone and re.search(r"\b(?:interrog|demand)\w*", text, re.I)):
        return Attempt("fouille", "INT", "Investigation", 12, "Fouiller", what=text)
    return None


def _wanted(camp: dict[str, Any]) -> list[dict[str, Any]]:
    """Les faits pour lesquels des gardes sont là, en ce moment, à attendre une réponse."""
    return [d for d in (camp.get("director_meta") or {}).get("deeds") or [] if d.get("arrest")]


def _social_dc(npc: dict[str, Any]) -> int:
    """Un ami se laisse convaincre, un ennemi presque jamais."""
    return max(8, min(20, 12 - int(npc.get("relation", 0)) // 15))


def _short(what: str) -> str:
    what = re.split(r"\b(?:avec|pour|et|puis|afin|à\s+l['’]aide|d['’]un\s+coup)\b", what or "", maxsplit=1)[0]
    return " ".join(what.split()[:7]).strip(" .,;!")


def _lock_said(text: str) -> str:
    m = re.search(rf"\b((?:la\s+|le\s+|les\s+|l['’]){_LOCK}\b[^,.;!?]{{0,40}})", text, re.I)
    return _short(m[1]) if m else "la serrure"


def _thing(what: str) -> str:
    """« le chapeau de Barnabé sans me faire voir » → « chapeau de Barnabé »."""
    what = re.split(r"\b(?:sans|pendant|en|discr\w*|puis|et|pour|avant|quand|sur\s+la\s+table)\b", what or "", maxsplit=1)[0]
    what = re.sub(r"^\s*(?:à\s+\w+\s+)?(?:(?:le|la|les|un|une|des|son|sa|ses|ce|cette)\s+|l['’])", "", what.strip(), flags=re.I)
    return " ".join(what.split()[:6]).strip(" .,;!")


# ===================== RÉSOLUTION =====================


def _clue(engine: Any, campaign_id: str, a: Attempt, text: str) -> dict[str, Any] | None:
    """L'indice de ce lieu que ce geste peut livrer : celui dont parle la phrase d'abord."""
    camp = engine.db.get_campaign(campaign_id) or {}
    here = camp.get("current_location_id", "")
    social = a.kind in ("persuasion", "charme", "mensonge")
    found = []
    for node in engine.db.list_story_nodes(campaign_id):
        if node["location_id"] != here or node["status"] == "locked" or node["node_type"] == "climax":
            continue
        for c in node.get("clues") or []:
            if not isinstance(c, dict) or c.get("found"):
                continue
            skill = str(c.get("skill") or "").casefold()
            lost = engine.director.orphan(campaign_id, node, c)  # Sa source n'est plus : il se trouve en cherchant.
            if social != (skill in ("persuasion", "intimidation", "tromperie", "représentation")) and not (lost and not social):
                continue
            own = _stems(str(c.get("text")))
            if social and a.target and not _stems(a.target["name"]) & own:
                continue
            found.append((len(own & _stems(text)), c))
    if not found:
        return None
    return max(found, key=lambda f: f[0])[1]


def _stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[^\W\d_]{4,}", (text or "").casefold())}


def resolve(engine: Any, campaign_id: str, hero: dict[str, Any], a: Attempt, text: str,
            snapshot: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], str]:
    """Lance les dés s'il le faut et applique le résultat. Renvoie (jets, faits, consigne au MJ)."""
    db, name = engine.db, hero["name"]
    if a.kind == "impossible":
        return [], [f"✋ Impossible pour {name} : {a.why_not}."], (
            "GESTE IMPOSSIBLE : dis-le en une seule phrase, avec cette raison, sans te moquer. Rien d'autre ne change.")
    if a.kind == "agression grave":
        return [], [f"⛔ {name} est arrêté net avant d'avoir touché quiconque."], (
            "ACTE ODIEUX : il n'a pas lieu et ne se décrit pas. En deux phrases sobres : on se dresse, on l'empêche, on appelle la garde. "
            "Personne n'oubliera.")
    if a.kind == "détresse":
        return [], [f"✋ Un compagnon retient {name} : ce geste n'aboutit pas."], (
            "Reste sobre et bref : quelqu'un l'arrête et lui parle avec douceur. Aucune description du geste.")
    if a.kind == "saccage":
        _scar(db, campaign_id, f"{a.what} : cassé par {name}")
        return [], [f"💥 {name} casse pour de bon : {a.what}."], "Montre la casse et le bruit. Les débris restent là."
    clue = _clue(engine, campaign_id, a, text) if a.kind in ("fouille", "persuasion", "charme", "mensonge") else None
    if clue:
        a.dc = int(clue.get("dc") or a.dc)
        if a.kind == "fouille" and str(clue.get("skill")) in ("Perception", "Investigation", "Arcanes", "Intuition"):
            a.skill = str(clue["skill"])
            a.stat = {"Perception": "SAG", "Intuition": "SAG"}.get(a.skill, "INT")
    roll, fact = engine.execute_skill_check(campaign_id, hero["id"], a.stat, a.skill, a.dc, reason=a.reason)
    won = bool(roll.get("success"))
    facts, order = [fact], ""
    if a.kind == "vol":
        if won:
            facts.append(_steal(db, hero, a))
        else:
            facts.append(f"👀 Pris sur le fait : {name} ne vole rien, et {(a.target or {}).get('name') or 'on'} l'a vu.")
        order = "Le vol a réussi, l'objet est déjà dans son sac et y reste." if won else "Le vol a raté et cela se voit."
    elif a.kind == "eau":
        if won:
            facts.append(f"💧 {name} est à l'eau, tient bon et regagne le bord, trempé.")
        else:
            lost = max(1, engine.rng.randint(1, 6)) if severity() != "douce" else 1
            facts.append(_hurt(db, hero, lost, "boit la tasse et ressort de justesse"))
        order = "Il a bien sauté : montre-le dans l'eau, puis au bord. Ne l'en empêche pas." + (
            " Rien de morbide, on le tire de là." if a.extra.get("self_harm") else "")
    elif a.kind == "serrure":
        if won:
            _open(db, campaign_id, a.what)
            facts.append(f"🔓 Ouvert pour de bon : {a.what}.")
        else:
            facts.append(f"🔒 Rien ne cède : {a.what}. Le bruit a pu s'entendre.")
        order = "Dis ce qu'il y a derrière ou dedans, simplement." if won else "Montre le bruit et qui a pu l'entendre."
    elif a.kind == "escalade":
        facts.append(f"🧗 {name} passe." if won else _hurt(db, hero, max(1, engine.rng.randint(1, 4)), "tombe"))
    elif a.kind == "fouille":
        if won and clue:
            facts += engine.director.discover_clue(campaign_id, str(clue["id"]))[1]
            order = "Il TROUVE : livre cet indice clairement, en une ou deux phrases."
        elif won:
            order = ("Il a bien cherché : donne un détail vrai et utile de ce lieu, ou dis franchement qu'il n'y a rien de plus. "
                     "N'invente ni passage, ni trésor.")
        else:
            facts.append("🔍 Rien trouvé pour l'instant, et du temps perdu. On peut chercher autrement.")
            order = "Il ne trouve rien : dis-le simplement. Aucun objet n'est abîmé."
    elif a.kind == "discrétion":
        facts.append(f"🤫 Personne ne remarque {name}." if won else f"👀 {name} se fait remarquer.")
    elif a.target:
        gain = 4 if won else -3
        fresh = db.get_npc(a.target["id"])
        if fresh:
            db.update_npc(fresh["id"], {"relation": int(fresh["relation"]) + gain})
        facts.append(f"🗨️ {a.target['name']} {'se laisse convaincre' if won else 'ne marche pas'}.")
        if won and a.extra.get("watch"):
            _, meta = _meta(db, campaign_id)
            for deed in meta.get("deeds") or []:
                deed["arrest"] = False
            db.update_campaign(campaign_id, {"director_meta": meta})
            facts.append("🕊️ Les gardes renoncent à l'arrestation, pour cette fois.")
        if won and clue:
            facts += engine.director.discover_clue(campaign_id, str(clue["id"]))[1]
        order = f"{a.target['name']} répond de vive voix. " + (
            "Il accorde quelque chose de concret et de plausible." if won else "Il refuse et dit pourquoi, selon son caractère.")
        if a.kind == "charme":
            order += " Le ton reste léger et pudique."
    return [roll], facts, order


def _hurt(db: Any, hero: dict[str, Any], lost: int, how: str) -> str:
    fresh = db.get_player(hero["id"])
    left = max(0, int(fresh["hp"]) - lost)
    conds = [c for c in fresh.get("conditions") or [] if c != "Inconscient"] + (["Inconscient"] if not left else [])
    db.update_player(hero["id"], {"hp": left, "conditions": conds})
    return f"💢 {hero['name']} {how} : {lost} dégâts ({left}/{fresh['hp_max']} PV)."


def _steal(db: Any, hero: dict[str, Any], a: Attempt) -> str:
    """Ce qui est volé change vraiment de mains."""
    hero, victim = db.get_player(hero["id"]), db.get_npc((a.target or {}).get("id", ""))
    whose = f" à {victim['name']}" if victim else ""
    if victim and (not a.what or re.search(r"\b(?:bourse|argent|or|pi[èe]ces?|poches?|sous)\b", a.what, re.I)):
        gold = int(victim.get("gold") or 0)
        if not gold:
            return f"🪙 {hero['name']} ouvre la bourse de {victim['name']} : elle est vide."
        db.update_npc(victim["id"], {"gold": 0})
        db.update_player(hero["id"], {"gold": int(hero["gold"]) + gold})
        return f"🪙 {hero['name']} vole {gold} pièces d'or{whose}."
    own = next((i for i in (victim or {}).get("inventory") or [] if i.get("kind") != "natural"
                and _stems(i["name"]) & _stems(a.what)), None)
    label = own["name"] if own else a.what[:1].upper() + a.what[1:]
    if not label:
        return f"🎒 {hero['name']} ne trouve rien à prendre."
    if own:
        db.update_npc(victim["id"], {"inventory": [i for i in victim["inventory"] if i is not own]})
    item = {**(own or {"kind": "misc", "description": f"Volé{whose}."}), "id": new_id("item"), "name": label, "quantity": 1, "equipped": False}
    db.update_player(hero["id"], {"inventory": [*(hero.get("inventory") or []), item]})
    return f"🎒 {hero['name']} vole{whose} et garde : {label}."


# ===================== CE QUI RESTE =====================


def _meta(db: Any, campaign_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    camp = db.get_campaign(campaign_id) or {}
    return camp, copy.deepcopy(camp.get("director_meta") or {})


def _scar(db: Any, campaign_id: str, what: str, place: str = "") -> None:
    """Une trace durable dans ce lieu, rappelée au MJ à chaque visite."""
    camp, meta = _meta(db, campaign_id)
    marks = meta.setdefault("scars", {}).setdefault(place or camp.get("current_location_id", ""), [])
    if what not in marks:
        marks.append(what)
        del marks[:-5]
        db.update_campaign(campaign_id, {"director_meta": meta})


def _open(db: Any, campaign_id: str, what: str) -> None:
    camp, meta = _meta(db, campaign_id)
    opened = meta.setdefault("opened", {}).setdefault(camp.get("current_location_id", ""), [])
    if what and what.casefold() not in [o.casefold() for o in opened]:
        opened.append(what)
        del opened[:-6]
        db.update_campaign(campaign_id, {"director_meta": meta})


def ignite(db: Any, campaign_id: str, hero: str) -> None:
    """Le feu a pris ici. Il gagne ou s'éteint aux tours suivants, jamais par oubli."""
    camp, meta = _meta(db, campaign_id)
    here = camp.get("current_location_id", "")
    fires = meta.setdefault("fires", {})
    if here and here not in fires and not (meta.get("ruined") or {}).get(here):
        fires[here] = {"stage": 1, "by": hero, "new": True}
        db.update_campaign(campaign_id, {"director_meta": meta})


def burn(engine: Any, campaign_id: str, text: str) -> list[str]:
    """Fin de tour : chaque feu gagne, recule ou ravage le lieu."""
    db = engine.db
    camp, meta = _meta(db, campaign_id)
    fires = meta.get("fires") or {}
    if not fires:
        return []
    facts: list[str] = []
    places = {l["id"]: l for l in db.list_locations(campaign_id)}
    here = camp.get("current_location_id", "")
    for pid, fire in list(fires.items()):
        place = places.get(pid)
        if not place:
            fires.pop(pid)
            continue
        if fire.pop("new", False):
            continue
        around = [n for n in db.list_npcs(campaign_id) if n["location_id"] == pid and n["is_alive"]]
        doused = pid == here and any(_DOUSE.search(c) for c in affirmed_clauses(text))
        stone = int(place.get("danger_level") or 1) >= 2  # Une grotte ne brûle pas : le feu y meurt seul.
        lucky = engine.rng.randint(1, 20) + min(4, len(around)) >= (8 if severity() == "douce" else 14 if severity() == "normale" else 18)
        if doused or stone or lucky:
            fires.pop(pid)
            meta.setdefault("scars", {}).setdefault(pid, []).append("murs noircis par l'incendie, odeur de brûlé")
            facts.append(f"🧯 {'Le feu est éteint' if doused or not around else 'Les gens du lieu viennent à bout du feu'} : {place['name']} reste marqué.")
            continue
        fire["stage"] = int(fire["stage"]) + 1
        if fire["stage"] < 3:
            facts.append(f"🔥 Le feu gagne : {place['name']} s'emplit de fumée.")
            continue
        fires.pop(pid)
        meta.setdefault("ruined", {})[pid] = fire.get("by", "")
        meta.setdefault("scars", {})[pid] = ["lieu ravagé par l'incendie : toit effondré, tout est fermé et vide"]
        away = next((places[c]["id"] for c in place.get("connections") or [] if c in places and int(places[c].get("danger_level") or 1) <= 1), "")
        for n in around:
            db.update_npc(n["id"], {"mood": "Choqué", "relation": int(n["relation"]) - 30, **({"location_id": away} if away else {})})
        facts.append(f"🔥 {place['name']} est ravagé par le feu." + (f" Ses habitants se réfugient : {places[away]['name']}." if away and around else ""))
        if pid == here:
            facts += [_hurt(db, h, engine.rng.randint(1, 6), "respire la fumée") for h in db.list_players(campaign_id) if int(h["hp"]) > 0]
    meta["fires"] = fires
    db.update_campaign(campaign_id, {"director_meta": meta})
    return facts


def scene(snapshot: dict[str, Any]) -> str:
    """Rappel au MJ des traces laissées ici et du feu en cours."""
    camp = snapshot["campaign"]
    meta, here = camp.get("director_meta") or {}, camp.get("current_location_id", "")
    marks = (meta.get("scars") or {}).get(here) or []
    fire = (meta.get("fires") or {}).get(here)
    return ((f"\nTRACES LAISSÉES ICI : {' ; '.join(marks)}. Elles priment sur la description du lieu." if marks else "")
            + (f"\n🔥 LE FEU BRÛLE ICI ({'il vient de prendre' if fire['stage'] == 1 else 'il gagne les murs'}) : on le voit, on le sent, "
               "les gens agissent en conséquence. Il ne s'éteint pas tout seul dans ton récit." if fire else ""))


FREEDOM = (
    "\nLIBERTÉ : tout ce qui est possible se fait ou se tente, même contre l'histoire prévue. Un geste possible n'est ni ignoré, ni "
    "remis à plus tard, ni empêché par le hasard : montre son effet réel, puis ce que les autres en font. Les PNJ peuvent être blessés, "
    "fuir, se venger. Refuse seulement l'impossible, avec sa raison en une phrase.")
