"""Verdict du jeu sur ce que tente un héros : impossible, réussi, ou réussi aux dés.

Le jeu décide et change l'état (objets, serrures, indices, dégâts, relations) ; le MJ raconte ce qui a eu lieu.
« Ce n'est pas prévu dans le scénario » n'est jamais une raison de refuser : seul l'impossible l'est, et on dit pourquoi.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from . import combat_intent, consequences, party, souls, talking
from .database import new_id
from .story_director import affirmed_clauses, home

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
_LOOK = re.compile(r"\bjets?\s+(?:de\s+|d['’])(?:perception|investigation)\b|\bvoir\s+(?:si|ce\s+qui)\b.{0,40}\bcach\w*|\bcach[ée]e?s?\s+(?:ici|quelque\s+part)\b|"
                   r"\bregard\w*\s+(?:partout|(?:bien\s+)?(?:sous|derri[èe]re|dans)\s+(?:le|la|les|son|sa|ses|l['’])\s*(?:lits?|matelas|tapis|armoires?|coffres?|tiroirs?|"
                   r"meubles?|malles?|bagages?|sacs?|chemin[ée]e))\b", re.I)
_TRAPS = re.compile(r"\b(?:regard|v[ée]rifi|cherch|rep[èe]r|guett)\w*\b.{0,40}\bpi[èe]ges?\b", re.I)
_WRECK = re.compile(r"\b(?:cass|bris|renvers|saccag|d[ée]trui|d[ée]moli|fracass|vandalis|retourn)\w*\s+(?:\w+\s+){0,3}?"
                    r"(?P<what>(?:tables?|vaisselle|chaises?|fen[êe]tres?|vitres?|comptoir|statues?|meubles?|tonneaux?|tonneau|[ée]tag[èe]res?|bouteilles?|"
                    r"verres?|d[ée]cor|[ée]tals?|mobilier|autel|vitrail|vitraux|lanternes?|bancs?|tout\s+(?:ici|dans))\b)", re.I)
_DOUSE = re.compile(r"\b[ée]tein\w*|\b(?:jett?|vers|lanc)\w*\s+(?:de\s+l['’]eau|un\s+seau|une\s+couverture)|\b[ée]touff\w*\s+(?:le\s+feu|les\s+flammes)", re.I)


# Marchander : réclamer plus, moins cher ou une avance, sans forcément dire « je négocie ».
_SUM = re.compile(r"\b(?P<n>\d+|" + "|".join(sorted(party._NUMBERS, key=len, reverse=True)) + r")\s*(?:pi[èe]ces?|eurodollars?|eddies\b|€\$?|balles\b|po\b|[ée]cus?|d['’]or|or\b|couronnes?|"
                  r"deniers?|sous\b|par\s+(?:personne|t[êe]te)|chacun)", re.I)
_EACH = re.compile(r"\b(?:par\s+(?:personne|t[êe]te|h[ée]ros)|chacun)", re.I)
_TOO_LITTLE = re.compile(r"\b(?:pas|gu[èe]re)\s+(?:assez|suffisant|beaucoup)|\btrop\s+(?:peu|cher|ch[èe]re|maigre)|\binsuffisant", re.I)
_MONEY = re.compile(r"\b(?:prix|pay\w*|paie\w*|pi[èe]ces?|or|[ée]cus?|r[ée]compense|offre|somme|argent|salaire|cher)\b", re.I)
_DEMAND = re.compile(r"\b(?:ve(?:ux|ut)|voulons|voudr\w*|exig\w*|r[ée]clam\w*|demand\w*|propos\w*|pr[ée]f[èe]r\w*|faut|faudr\w*|n[ée]goci\w*|marchand(?:e|er|ons)\b|"
                     r"deal|(?:donn|vers|avanc|pay|accord)\w*-(?:nous|moi)|obten\w*|fai(?:s|tes)-(?:nous|moi)|baiss\w*|augment\w*|doubl\w*)\b", re.I)
_ADVANCE = re.compile(r"\b(?:une?\s+|l['’]\s*|d['’]\s*|notre\s+)avance\b(?!\s+sur\s+(?:eux|lui))|\bacompte\b", re.I)
_BETTER = re.compile(r"\b(?:acompte|rabais|r[ée]duction|ristourne|moins\s+cher|un\s+(?:bon\s+|meilleur\s+)?prix|davantage|(?:double|moiti[ée])\b|"
                     r"plus\s+(?:d['’](?:or|argent)|de\s+pi[èe]ces|cher)|(?:meilleure?|plus\s+grosse?)\s+(?:r[ée]compense|paie|offre|part))|"
                     r"\b(?:un|une)\s+(?:deal|march[ée]|arrangement)\b|\b(?:ton|votre|le|les|tes|vos)\s+prix\b", re.I)
_CHEAPER = re.compile(r"\b(?:trop\s+ch[eè]\w*|rabais|r[ée]duction|ristourne|moins\s+cher|baiss\w*)", re.I)


def _count(m: re.Match[str]) -> int:
    word = m["n"].casefold()
    return party._NUMBERS.get(word) or (int(word) if word.isdigit() else 0)


def haggles(text: str, heard: str = "") -> bool:
    """« Dix, ce n'est pas assez », « on veut une avance ». `heard` : la dernière parole du PNJ."""
    if _TOO_LITTLE.search(text) and (_SUM.search(text) or _MONEY.search(text) or _SUM.search(heard)):
        return True
    if re.search(r"\b(?:combien|quels?|quelles?)\b", text, re.I) and not _ADVANCE.search(text):
        return False
    return any(_DEMAND.search(c) and (_SUM.search(c) or _ADVANCE.search(c) or _BETTER.search(c)) 
               for c in [*combat_intent.affirmed_clauses(text), *re.findall(r"\bet\s+si\b[^.!]*", text, re.I)])


def facing(snapshot: dict[str, Any], hero_id: str = "") -> dict[str, Any] | None:
    """Celui à qui l'on parle sans le nommer : celui de sa conversation, le dernier PNJ d'ici à avoir parlé, ou le seul présent."""
    if hero_id and (mate := talking.partner(snapshot, hero_id)):
        return mate
    present = snapshot.get("present_npcs") or []
    here = snapshot["campaign"].get("current_location_id", "") if snapshot.get("campaign") else ""
    for m in reversed((snapshot.get("messages") or [])[-8:]):
        who = next((n for n in present if m.get("role") == "npc" and n["id"] == m.get("speaker_id")), None)
        if who and m.get("location_id") in ("", None, here):
            return who
    return present[0] if len(present) == 1 else None


def _last_words(snapshot: dict[str, Any], npc: dict[str, Any] | None) -> str:
    return next((m["text"] for m in reversed((snapshot.get("messages") or [])[-12:]) if npc and m.get("speaker_id") == npc["id"]), "")


def _haggle(snapshot: dict[str, Any], npc: dict[str, Any], text: str) -> Attempt:
    """Le montant demandé et celui déjà sur la table : plus l'écart est grand, plus c'est difficile."""
    said = [m["text"] for m in reversed((snapshot.get("messages") or [])[-40:]) if m.get("speaker_id") == npc["id"]]
    deal = ((snapshot["campaign"].get("director_meta") or {}).get("deals") or {}).get(npc["id"]) or {}
    source = next((s for s in [*said, npc.get("knows") or ""] if _SUM.search(s)), "")
    offer = int(deal.get("amount") or 0) or (_count(_SUM.search(source)) if source else 0)
    sums = [_count(m) for m in _SUM.finditer(text)]
    asked = sums[-1] if sums and sums[-1] != offer else 0
    advance = bool(_ADVANCE.search(text))
    gap = max(asked, offer) / max(1, min(asked, offer)) if asked and offer and not advance else 1
    each = bool(_EACH.search(text) or deal.get("each") or _EACH.search(source))
    return Attempt("marchandage", "CHA", "Persuasion", min(20, _social_dc(npc) + (4 if gap >= 3 else 2 if gap >= 2 else 0)),
                   f"Négocier avec {npc['name']}", npc,
                   extra={"asked": asked, "offer": offer, "each": each, "advance": advance,
                          "cheaper": bool(_CHEAPER.search(text))})


_CELL = re.compile(r"\b(?:cages?|cellules?|cachots?|ge[ôo]les?)\b", re.I)


_STAND_DOWN = re.compile(r"\b(?:pars|partez|va[- ]t['’]en|allez[- ]vous[- ]en|laisse\s+tomber|laissez\s+tomber|fuis|fuyez|sauve[- ]toi|sauvez[- ]vous|"
                         r"(?:pose|l[âa]che|baisse|range)[rz]?\s+(?:ta|ton|tes|votre|vos)\s+\w+|(?:ne\s+)?te\s+bats?\s+pas|reste\s+(?:en\s+dehors|à\s+l['’][ée]cart))\b", re.I)


def opener(snapshot: dict[str, Any], what: str) -> str:
    """L'objet du groupe qui ouvre cette serrure : son nom ou son indice la désigne. '' s'il n'y en a pas."""
    locks = {w[:5] for w in re.findall(_LOCK, (what or "").casefold())}
    if not locks:
        return ""
    clues = {str(c.get("item")).casefold(): str(c.get("text") or "") for node in (snapshot.get("director") or {}).get("nodes") or []
             for c in node.get("clues") or [] if isinstance(c, dict) and c.get("item")}
    for p in snapshot.get("players") or []:
        for i in p.get("inventory") or []:
            name = str(i.get("name") or "").casefold()
            told = clues.get(name, "").casefold()
            if re.search(r"\bcl(?:é|ef)s?\b", name) and any(k in name for k in locks) or re.search(r"\b(?:ouvr|forc)\w*", told) and any(k in told for k in locks):
                return str(i["name"])
    return ""


def missing_here(text: str, snapshot: dict[str, Any]) -> str:
    """Une cage ou un bâtiment d'ailleurs : ce qui n'est pas ici ne s'ouvre pas et ne brûle pas."""
    here = snapshot.get("current_location") or {}
    clauses = " ".join(affirmed_clauses(text))
    if (m := _CELL.search(clauses)) and (_PICK.search(clauses) or _FORCE.search(clauses)) and not any(
            "Prisonnier" in (p.get("conditions") or []) for p in snapshot.get("players") or []):
        told = [m["text"] for m in (snapshot.get("messages") or [])[-30:] if m.get("role") != "player" and m.get("location_id") == here.get("id")]
        seen = " ".join([here.get("name", ""), here.get("description") or "", *told])
        if not any(_CELL.search(s) and not re.search(r"\b(?:pas|aucun\w*|ni|sans)\b", s, re.I) for s in re.split(r"(?<=[.!?])\s+", seen)):
            return f"il n'y a pas de {m[0].casefold()} ici"
    if re.search(r"\b(?:feu|incendi\w*|br[ûu]l\w*)\b", clauses, re.I):
        words = _stems(clauses)
        away = [l for l in snapshot.get("locations") or [] if l["id"] != here.get("id") and _stems(l["name"].split()[0]) & words]
        if away and not _stems(f"{here.get('name', '')} {here.get('description') or ''}") & _stems(away[0]["name"].split()[0]):
            return f"{away[0]['name']} n'est pas ici"
    return ""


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


def read(text: str, snapshot: dict[str, Any], *, moving: bool = False, to: dict[str, Any] | None = None) -> Attempt | None:
    """La tentative contenue dans la phrase, ou None : le MJ juge alors s'il faut un jet. `to` : l'interlocuteur, s'il est connu."""
    if text:
        whom = to or consequences.aimed(snapshot.get("present_npcs") or [], text) or facing(snapshot)
        if whom and haggles(text, _last_words(snapshot, whom)):
            return _haggle(snapshot, whom, text)
    if not text or "?" in text and not _ME.search(text):
        return None
    clauses = [c for c in combat_intent.affirmed_clauses(text)]
    if not (_ME.search(text) or _ORDER.search(text)):
        return None
    present = snapshot.get("present_npcs") or []
    if text.startswith("Je jauge ") and (judged := to or consequences.aimed(present, text)):
        return Attempt("intuition", "SAG", "Intuition", 12, f"Jauger {judged['name']}", judged)
    why = impossible(text) or missing_here(text, snapshot)
    if why:
        return Attempt("impossible", why_not=why)
    if _said(_ASSAULT, clauses):
        return Attempt("agression grave", target=consequences.aimed(present, text))
    someone = to or consequences.aimed(present, text)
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
    if (m := next((m for c in clauses if (m := re.search(rf"\b(?:ouvr|croch[eè]t|forc|d[ée]verrouill)\w*\s[^.!?]{{0,30}}?\b{_LOCK}\b", c, re.I))), None)) and (
            tool := opener(snapshot, m[0])):
        return Attempt("ouverture", what=_lock_said(m[0]), extra={"tool": tool})  # La clé est dans le sac : rien à tenter.
    if m := _said(_PICK, clauses):
        return Attempt("serrure", "DEX", "Escamotage", 13, "Crocheter la serrure", what=_lock_said(text))
    if m := _said(_FORCE, clauses):
        return Attempt("serrure", "FOR", "Athlétisme", 13, "Forcer le passage", what=_short(m["what"]))
    if _said(_CLIMB, clauses):
        return Attempt("escalade", "FOR", "Athlétisme", 12, "Grimper ou sauter")
    if m := _said(_WRECK, clauses):
        return Attempt("saccage", what=_short(m["what"]))
    # « J'essaie de le convaincre » : celui avec qui l'on parle.
    talking = someone or (facing(snapshot) if any(_said(p, clauses) for p in (_LIE, _CHARM, _CONVINCE)) else None)
    if talking and not someone:
        someone = talking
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
    if _said(_LISTEN, clauses) or _LOOK.search(text) and not re.search(r"\bne\s|\bn['’]", text, re.I) or _TRAPS.search(text):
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


_READS = re.compile(r"\b(?:ment\w*|sinc[èe]r\w*|regard|voix|visage|r[ée]action|attitude|comportement|intuition|nerveu\w*|cache\s+quelque)\b", re.I)


def _known_here(engine: Any, campaign_id: str) -> str:
    """Ce que quelqu'un a vu dans cette pièce : « elle a vu une lettre dans sa chambre ». La fouille montre cela, pas une invention."""
    camp = engine.db.get_campaign(campaign_id) or {}
    here = camp.get("current_location_id", "")
    if home(camp) == here or camp["director_meta"]["rooms"][here].get("found"):
        return ""
    words = {w for w in re.findall(r"\w{4,}", (engine.db.get_location(here) or {}).get("name", "").casefold())}
    people = engine.db.list_npcs(campaign_id)
    owner = next((n for n in people if n["name"].casefold() in words), None)
    noun = words - {n["name"].casefold() for n in people}
    for n in people:
        for s in re.split(r"(?<=[.!?;])\s+", f"{n.get('secrets') or ''} {n.get('knows') or ''}"):
            if noun and noun & set(re.findall(r"\w{4,}", s.casefold())) and re.search(r"\b(?:trouv|vu|cach|laiss|pos[ée])\w*", s, re.I) and (
                    not owner or n["location_id"] == home(camp) or n["id"] == owner["id"]):
                return s
    return ""


def _clue(engine: Any, campaign_id: str, a: Attempt, text: str) -> dict[str, Any] | None:
    """L'indice de ce lieu que ce geste peut livrer : celui dont parle la phrase d'abord."""
    camp = engine.db.get_campaign(campaign_id) or {}
    social = a.kind in ("persuasion", "charme", "mensonge")
    found = []
    for node in engine.db.list_story_nodes(campaign_id):
        if node["location_id"] != home(camp) or node["status"] == "locked" or node["node_type"] == "climax":
            continue
        for c in node.get("clues") or []:
            if not isinstance(c, dict) or c.get("found"):
                continue
            skill = str(c.get("skill") or "").casefold()
            lost = engine.director.orphan(campaign_id, node, c)  # Sa source n'est plus : il se trouve en cherchant.
            if social != (skill in ("persuasion", "intimidation", "tromperie", "représentation")) and not (lost and not social):
                continue
            own = _stems(str(c.get("text")))
            if not social and not lost and (skill == "intuition" and not _READS.search(text) or home(camp) != camp.get("current_location_id")
                                            and not own & _stems(text) - _stems(a.reason)):
                continue  # Fouiller un lit n'apprend rien sur une voix, ni une chambre sur la salle du bas.
            if social and a.target and not _stems(a.target["name"]) & own:
                continue
            found.append((len(own & _stems(text)), c))
    if not found:
        return None
    return max(found, key=lambda f: f[0])[1]


# Ce que chaque compétence d'action sait faire. Avec un mot de l'indice, le geste est reconnu et joué aux dés.
_FEATS = {
    "technologie": ("INT", re.compile(r"\b(?:pirat|hack|trafiqu|bidouill|d[ée]sactiv|court-circuit|branch|connect|reprogramm|d[ée]verrouill|sabot|brouill|activ|bloqu|"
                                      r"d[ée]tourn|ouvr|contr[ôo]l)\w*", re.I)),
    "athlétisme": ("FOR", re.compile(r"\b(?:fonc|forc|d[ée]fonc|enfonc|pouss|soul[eè]v|charg|percut|[ée]cras|duel|bras\s+de\s+fer|affront|d[ée]fi)\w*", re.I)),
    "acrobaties": ("DEX", re.compile(r"\b(?:saut|bondi|plong|gliss|[ée]lanc|slalom|acc[ée]l|braqu|vir|sem|esquiv|pilot|franchi)\w*", re.I)),
    "escamotage": ("DEX", re.compile(r"\b(?:vol|d[ée]rob|subtilis|chip|piqu|fauch|chourav)\w*", re.I)),
}


def by_hand(engine: Any, campaign_id: str, text: str) -> Attempt | None:
    """« Je pirate le boîtier de la rampe » : le passage prévu par l'auteur se joue aux dés, jamais offert. Scénarios en actes seulement."""
    camp = engine.db.get_campaign(campaign_id) or {}
    if not (camp.get("director_meta") or {}).get("gated") or "?" in (text or ""):
        return None
    clauses, found = affirmed_clauses(text), []
    for node in engine.db.list_story_nodes(campaign_id):
        if node["location_id"] != home(camp) or node["status"] == "locked":
            continue
        for c in node.get("clues") or []:
            if not isinstance(c, dict) or c.get("found") or str(c.get("skill") or "").casefold() not in _FEATS:
                continue
            stat, verbs = _FEATS[str(c["skill"]).casefold()]
            shared = max((len(_stems(said) & _stems(str(c["text"]))) for said in clauses if verbs.search(said)), default=0)
            if shared:
                found.append((shared, c, stat, node))
    if not found:
        return None
    _, clue, stat, node = max(found, key=lambda f: f[0])
    return Attempt("épreuve", stat, str(clue["skill"]), int(clue.get("dc") or 12), "Tenter le passage", extra={"clue": clue["id"], "node": node})


def unearned(engine: Any, campaign_id: str, claimed: list[Any], rolls: list[dict[str, Any]]) -> list[Any]:
    """Ce que le MJ note comme trouvé, sans les passages qui se jouent aux dés et que personne n'a réussis."""
    if not ((engine.db.get_campaign(campaign_id) or {}).get("director_meta") or {}).get("gated"):
        return claimed
    skill = {str(c.get("id")): str(c.get("skill") or "").casefold() for n in engine.db.list_story_nodes(campaign_id)
             for c in n.get("clues") or [] if isinstance(c, dict) and int(c.get("dc") or 0)}
    won = {str(r.get("skill") or "").casefold() for r in rolls if r.get("success")}
    return [c for c in claimed if (s := skill.get(str(c.get("id") if isinstance(c, dict) else c).strip("[] "), "")) not in _FEATS or s in won]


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
    if a.kind == "ouverture":
        _open(db, campaign_id, a.what)
        return [], [f"🔓 Ouvert pour de bon, avec « {a.extra['tool']} » : {a.what}."], (
            "La serrure cède sans difficulté : montre-le, puis dis simplement ce qu'il y a derrière.")
    clue = _clue(engine, campaign_id, a, f"{text} regard voix") if a.kind == "intuition" else _clue(engine, campaign_id, a, text) if a.kind in ("fouille", "persuasion", "charme", "mensonge") else None
    if clue:
        a.dc = int(clue.get("dc") or a.dc)
        if a.kind == "fouille" and str(clue.get("skill")) in ("Perception", "Investigation", "Arcanes", "Intuition"):
            a.skill = str(clue["skill"])
            a.stat = {"Perception": "SAG", "Intuition": "SAG"}.get(a.skill, "INT")
    if a.kind == "persuasion" and a.target and not a.extra.get("watch"):
        from . import topics
        fresh = db.get_npc(a.target["id"])
        if fresh and fresh.get("secrets") and not fresh.get("secret_revealed") and int(fresh["relation"]) > -25 and topics.may_crack(fresh, text):
            # On vient de lui donner exactement ce qu'il attendait : un dé raté ne peut pas le faire refuser et avouer à la fois.
            db.update_npc(fresh["id"], {"relation": int(fresh["relation"]) + 4})
            found = engine.director.discover_clue(campaign_id, str(clue["id"]))[1] if clue else []
            return [], [f"🗨️ {fresh['name']} se laisse convaincre : c'est ce qu'il fallait lui dire.", *found, *_stands_down(db, campaign_id, fresh, text)], (
                f"{fresh['name']} répond de vive voix et lâche une partie de ce qu'il cachait.")
    roll, fact = engine.execute_skill_check(campaign_id, hero["id"], a.stat, a.skill, a.dc, reason=a.reason)
    won = bool(roll.get("success"))
    facts, order = [fact], ""
    if a.kind == "vol":
        if won:
            facts.append(_steal(db, hero, a))
        else:
            facts.append(f"👀 Pris sur le fait : {name} ne vole rien, et {(a.target or {}).get('name') or 'on'} l'a vu.")
        order = "Le vol a réussi, l'objet est déjà dans son sac et y reste." if won else "Le vol a raté et cela se voit."
    elif a.kind == "épreuve":
        node = a.extra["node"]
        ahead = (node.get("encounter") or {}).get("enemies") or []
        if won:
            facts += engine.director.discover_clue(campaign_id, a.extra["clue"])[1]
            order = "Le passage est GAGNÉ : montre ce geste réussir, en deux ou trois phrases vives, et ce qu'il ouvre."
        elif ahead and node["node_key"] not in ((db.get_campaign(campaign_id) or {}).get("director_meta") or {}).get("encounters_won", []):
            specs = [{"name": e} if isinstance(e, str) else dict(e) for e in ahead]
            _, more, told = engine.start_combat(campaign_id, specs, reason=(node["encounter"].get("reason") or node["title"]), encounter_key=node["node_key"])
            return [roll, *more], [*facts, *told], "Le geste RATE et les adversaires réagissent : montre les deux en deux phrases. Le combat commence."
        else:
            facts.append(f"✋ {name} n'y arrive pas. Il reste d'autres façons de faire.")
            order = "Le geste RATE : montre pourquoi, en une phrase. Rien ne s'ouvre."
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
        order = "Dis ce qu'il y a derrière ou dedans, simplement, sans inventer de preuve contre quelqu'un." if won else "Montre le bruit et qui a pu l'entendre."
    elif a.kind == "intuition":
        fresh = db.get_npc(a.target["id"]) or a.target
        if won and clue and str(clue.get("skill")) == "Intuition":
            facts += engine.director.discover_clue(campaign_id, str(clue["id"]))[1]
        elif won:
            hides = bool(fresh.get("secrets")) and not fresh.get("secret_revealed")
            facts.append(f"🧐 {a.target['name']} {'ne dit pas tout' if hides else 'a l’air sincère'}.")
            order = ("Montre un seul signe net qui le trahit (un regard, une main, une hésitation), sans deviner ce qui est caché."
                     if hides else "Rien ne cloche chez cette personne : dis-le simplement.")
        else:
            facts.append(f"🧐 {name} n'arrive pas à lire {a.target['name']}.")
            order = "Il ne sait pas dire si cette personne ment : dis-le en une phrase, sans donner d'indice."
        order += " Cette personne ne parle pas."
    elif a.kind == "escalade":
        facts.append(f"🧗 {name} passe." if won else _hurt(db, hero, max(1, engine.rng.randint(1, 4)), "tombe"))
    elif a.kind == "fouille":
        if won and clue:
            facts += engine.director.discover_clue(campaign_id, str(clue["id"]))[1]
            order = "Il TROUVE : livre cet indice clairement, en une ou deux phrases."
        elif won and (thing := _known_here(engine, campaign_id)):
            order = (f"Il TROUVE ce que dit cette note du scénario : « {thing} » Montre l'objet lui-même, clairement, sans dire qui l'avait "
                     "vu avant. Le héros le tient et le garde. N'ajoute aucune autre trouvaille.")
            camp = db.get_campaign(campaign_id)
            meta = copy.deepcopy(camp["director_meta"])
            meta["rooms"][camp["current_location_id"]]["found"] = True
            db.update_campaign(campaign_id, {"director_meta": meta})
            from . import props
            if item := props.found(thing):  # L'objet est vraiment à lui : personne ne le reprend d'un mot.
                bag = [*(db.get_player(hero["id"]).get("inventory") or []), {"id": new_id("item"), "name": item, "kind": "misc", "quantity": 1}]
                db.update_player(hero["id"], {"inventory": bag})
                facts.append(f"🎒 {name} trouve et garde : {item}.")
        elif won:
            order = ("Il a bien cherché : donne un détail vrai et utile de ce lieu, ou dis franchement qu'il n'y a rien de plus. "
                     "N'invente ni passage, ni trésor, ni papier, ni preuve contre quelqu'un.")
        else:
            facts.append("🔍 Rien trouvé pour l'instant, et du temps perdu. On peut chercher autrement.")
            order = "Il ne trouve rien : dis-le simplement, sans affirmer qu'il n'y a rien à trouver. Aucun objet n'est abîmé."
    elif a.kind == "discrétion":
        facts.append(f"🤫 Personne ne remarque {name}." if won else f"👀 {name} se fait remarquer.")
    elif a.kind == "marchandage":
        told, order = _settle_price(engine, campaign_id, hero, a, won, int(roll.get("total") or 0) - a.dc)
        facts += told
    elif a.target:
        gain = 4 if won else -3
        fresh = db.get_npc(a.target["id"])
        dear = bool(fresh) and not won and not a.extra.get("watch") and _worn_down(db, campaign_id, fresh["id"])
        if dear:
            gain = -10  # Un refus coûte, mais ne ferme jamais une piste : à force d'insister, il parle et s'en souviendra.
        if fresh:
            db.update_npc(fresh["id"], {"relation": int(fresh["relation"]) + gain})
        facts.append(f"🗨️ {a.target['name']} {'se laisse convaincre' if won else 'ne marche pas'}.")
        if won and a.extra.get("watch"):
            _, meta = _meta(db, campaign_id)
            for deed in meta.get("deeds") or []:
                deed["arrest"] = False
            db.update_campaign(campaign_id, {"director_meta": meta})
            facts.append("🕊️ Les gardes renoncent à l'arrestation, pour cette fois.")
        if won and fresh:
            facts += _stands_down(db, campaign_id, fresh, text)
        if (won or dear) and clue:
            facts += engine.director.discover_clue(campaign_id, str(clue["id"]))[1]
        if dear:
            facts.append(f"😠 {a.target['name']} finit par lâcher ce qu'il sait, excédé. Il ne l'oubliera pas.")
        order = f"{a.target['name']} répond de vive voix. " + (
            "Il accorde quelque chose de concret et de plausible." if won else
            "Il est excédé, il lâche ce qu'il sait et prévient que cela se paiera." if dear else
            "Il refuse, dit pourquoi selon son caractère, et laisse entendre ce qui le ferait changer d'avis.")
        if a.kind == "charme":
            order += " Le ton reste léger et pudique."
    return [roll], facts, order


def _stands_down(db: Any, campaign_id: str, npc: dict[str, Any], text: str) -> list[str]:
    """« Pars, on ne te suivra pas » : convaincu, il ne prendra pas les armes, sauf si on le frappe lui."""
    if not _STAND_DOWN.search(text or ""):
        return []
    _, meta = _meta(db, campaign_id)
    meta["stood_down"] = [*(i for i in meta.get("stood_down") or [] if i != npc["id"]), npc["id"]]
    db.update_campaign(campaign_id, {"director_meta": meta})
    return [f"🕊️ {npc['name']} ne se battra pas."]


def _worn_down(db: Any, campaign_id: str, npc_id: str) -> bool:
    """Compte les refus de cette personne. Au troisième, elle cède, à contrecœur."""
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    refusals = meta.setdefault("refusals", {})
    count = int(refusals.get(npc_id, 0)) + 1
    refusals[npc_id] = 0 if count >= souls.ENOUGH else count
    if count >= souls.ENOUGH:
        meta.setdefault("talk", {}).setdefault(npc_id, {})["owed"] = True
    db.update_campaign(campaign_id, {"director_meta": meta})
    return count >= souls.ENOUGH


def _settle_price(engine: Any, campaign_id: str, hero: dict[str, Any], a: Attempt, won: bool, margin: int) -> tuple[list[str], str]:
    """Le prix convenu est retenu, et une avance accordée change vraiment de mains."""
    db, npc = engine.db, engine.db.get_npc(a.target["id"]) or a.target
    asked, offer = int(a.extra["asked"]), int(a.extra["offer"])
    each = " par personne" if a.extra["each"] else ""
    first = npc["name"]
    if not won:
        stays = f" Son offre reste : {offer} pièces d'or{each}." if offer else ""
        return ([f"🗨️ {first} ne cède pas sur le prix.{stays}"],
                f"{first} refuse à voix haute et dit simplement pourquoi.{stays} Il ne donne aucune pièce et n'annonce aucun autre montant.")
    got = 0
    if a.extra["advance"]:
        pass  # Le prix ne change pas : seule une part est versée tout de suite.
    elif asked and offer and margin < 5:
        got = (asked + offer + (1 if asked > offer else 0)) // 2  # réussite de justesse : on coupe la poire en deux
    elif asked:
        got = asked
    elif offer:
        got = max(1, offer * 2 // 3) if a.extra["cheaper"] else offer * 3 // 2
    price = got or offer
    facts, order = [], f"{first} accepte à voix haute"
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    before = (meta.get("deals") or {}).get(npc["id"]) or {}
    if got:
        facts.append(f"🤝 Marché conclu avec {first} : {got} pièces d'or{each}.")
        order += f" et répète le prix : {got} pièces d'or{each}, pas un autre chiffre"
    paid = 0
    if a.extra["advance"]:
        paid = min(int(npc.get("gold") or 0), asked or max(1, (price or 10) // 2)) if not before.get("paid") else 0
        if paid:
            who = db.get_player(hero["id"])
            db.update_npc(npc["id"], {"gold": int(npc["gold"]) - paid})
            db.update_player(who["id"], {"gold": int(who["gold"]) + paid})
            facts.append(f"🪙 {first} verse {paid} pièces d'or d'avance à {who['name']}.")
            order += f". Il donne {paid} pièces d'or tout de suite à {who['name']} : montre-le"
        else:
            facts.append(f"🪙 {first} n'a plus une pièce à avancer : il paiera à la fin.")
            order += ". Il n'a plus de quoi avancer : il paiera à la fin, il le dit"
    meta.setdefault("deals", {})[npc["id"]] = {
        "name": first, "amount": price, "each": bool(each), "paid": paid + int(before.get("paid") or 0)}
    db.update_campaign(campaign_id, {"director_meta": meta})
    if not facts:
        facts.append(f"🗨️ {first} se laisse convaincre.")
    return facts, order + "."


def deals(camp: dict[str, Any]) -> list[str]:
    """Les prix convenus, seuls accords d'argent qui existent."""
    return [f"{d['name']} : {d['amount']} pièces d'or{' par personne' if d['each'] else ''}" + (f", dont {d['paid']} déjà versées en avance" if d["paid"] else "")
            for d in ((camp.get("director_meta") or {}).get("deals") or {}).values() if d["amount"]]


def _hurt(db: Any, hero: dict[str, Any], lost: int, how: str) -> str:
    fresh = db.get_player(hero["id"])
    left = max(0, int(fresh["hp"]) - lost)
    conds = [c for c in fresh.get("conditions") or [] if c != "Inconscient"] + (["Inconscient"] if not left else [])
    db.update_player(hero["id"], {"hp": left, "conditions": conds})
    return f"💢 {hero['name']} {how} : {lost} dégâts ({left}/{fresh['hp_max']} PV)."


def _short_words(text: str) -> set[str]:
    """« la clé » n'a que trois lettres : elle désigne quand même la clé de la grille."""
    return set(re.findall(r"[^\W\d_]{3,}", (text or "").casefold())) - {"les", "des", "une", "son", "ses", "sur"}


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
                and (_stems(i["name"]) & _stems(a.what) or _short_words(i["name"]) & _short_words(re.split(r"\s(?:à|de)\s", a.what)[0]))), None)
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
    agreed = deals(camp)
    return ((f"\nPRIX CONVENU : {' ; '.join(agreed)}. Aucun autre montant n'existe." if agreed else "")
            + (f"\nTRACES LAISSÉES ICI : {' ; '.join(marks)}. Elles priment sur la description du lieu." if marks else "")
            + (f"\n🔥 LE FEU BRÛLE ICI ({'il vient de prendre' if fire['stage'] == 1 else 'il gagne les murs'}) : on le voit, on le sent, "
               "les gens agissent en conséquence. Il ne s'éteint pas tout seul dans ton récit." if fire else ""))


FREEDOM = (
    "\nLIBERTÉ : tout ce qui est possible se fait ou se tente, même contre l'histoire prévue. Un geste possible n'est ni ignoré, ni "
    "remis à plus tard, ni empêché par le hasard : montre son effet réel, puis ce que les autres en font. Les PNJ peuvent être blessés, "
    "fuir, se venger. Refuse seulement l'impossible, avec sa raison en une phrase.")
