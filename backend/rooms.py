"""Pièces ouvertes en cours de partie : une chambre, un étage, une cave, ou simplement « à l'écart ».

S'isoler doit isoler : seuls les héros et ceux qui les accompagnent sont dans la pièce. Les autres restent où ils étaient,
ne voient rien et ne réagissent pas. En partant, chacun retrouve sa place.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from . import party, tv
from .story_director import affirmed_clauses, home

_NOUNS = {
    "chambre": "La chambre", "étage": "L'étage", "grenier": "Le grenier", "cave": "La cave", "cuisine": "La cuisine",
    "cellier": "Le cellier", "remise": "La remise", "réserve": "La réserve", "écurie": "L'écurie", "ruelle": "La ruelle",
    "couloir": "Le couloir", "balcon": "Le balcon", "bureau": "Le bureau", "jardin": "Le jardin", "cour": "La cour",
    "dortoir": "Le dortoir", "grange": "La grange", "salon": "Le salon", "atelier": "L'atelier", "toit": "Le toit", "terrasse": "La terrasse",
    "entrepôt": "L'entrepôt", "mansarde": "La mansarde",
    "arrière-cour": "L'arrière-cour", "arrière-boutique": "L'arrière-boutique", "arrière-salle": "L'arrière-salle",
}
_NOUN = re.compile(r"(?<![\w-])(" + "|".join(sorted(_NOUNS, key=len, reverse=True)) + r")s?\b", re.I)
_APART = re.compile(r"\bisol\w+|\bà\s+l['’][ée]cart\b|\ben\s+priv[ée]\b|\bseul\w*\s+à\s+seul\w*|\ben\s+t[êe]te[- ]à[- ]t[êe]te\b|"
                    r"\bà\s+part\b(?!\s+(?:ç|ce|toi|moi|lui|elle|eux|vous|nous|le|la|les|l['’]|un|que|si))", re.I)
_GO = re.compile(
    r"\ballons\b|\b(?:je|on|nous|j['’])\s*(?:me\s+|m['’]|se\s+|s['’]|nous\s+|y\s+|l['’]|les?\s+|la\s+)*"
    r"(?:vais|va|allons|mont|entr|descen|remont|retourn|rend|suis|suit|suivons|emm[èe]n|entra[îi]n|attir|condui|am[èe]n|gliss|visit|isol|pass|prend|"
    r"fouill|parl|discut|mets?|met)\w*|"
    r"^\W*(?:aller|monter|entrer|descendre|visiter|fouiller|suivre|emmener|s['’]isoler|isolons)|"
    r"\b(?:suis|suivez|accompagne\w*|m[èe]ne\w*|emm[èe]ne\w*|condui[st]\w*)-(?:moi|nous)\b|\b(?:viens|venez|monte|montez|montons|descendons|entrons)\b", re.I)
_ALONG = re.compile(r"\b(?:ta|ton|tes|votre|vos)\b|\b(?:viens|venez|montez|suis-moi|suivez|suis-nous|accompagne\w*)\b|"
                    r"\bavec\s+(?:toi|vous|lui|elle)\b|\b(?:l['’]|le\s+|la\s+)(?:emm[èe]n|entra[îi]n|attir|condui|suis|suit|suivons|prend)\w*|"
                    r"\bm[èe]ne-(?:moi|nous)|\bemm[èe]ne-(?:moi|nous)|\bcondui\w*-(?:moi|nous)", re.I)
_LEADS = re.compile(r"\bavec\b|\b(?:emm[èe]n|entra[îi]n|attir|condui|prend|suis|suit|suivons|isol)\w*", re.I)
_FOLLOW = re.compile(r"\b(?:je|on|nous)\s+(?:le|la|les|l['’]|vous|te)\s*(?:suis|suit|suivons)\b|\bon\s+y\s+va\b|\ballons-y\b|\bj['’]y\s+vais\b|"
                     r"\b(?:j['’]|on\s+|nous\s+)entr\w+\b", re.I)
_BACK = re.compile(
    r"\bredescen\w*|\b(?:retourn|revien|revenon|rentr)\w*(?:\s+(?:à|au|aux|dans|en|voir|vers|chez|aupr[èe]s|sur)\b|\s*$)|"
    r"\bsor(?:s|t|tons|tir)\b(?:\s+(?:de|d['’]|du|dehors|d['’]ici|retrouver|rejoindre)\b|\s*$)|"
    r"\b(?:quitt|laiss)\w*\s+(?:la|le|l['’]|cette|ce|sa|cet)\s*(?:pi[èe]ce|" + "|".join(_NOUNS) + r")\b|"
    r"\b(?:rejoin|regagn|retrouv)\w*\s+(?:les\s+autres|la\s+(?:grande\s+)?salle|tout\s+le\s+monde|le\s+comptoir)", re.I)
_HOME = re.compile(r"\b(?:appartement|maison|logis|studio|planque|villa|cabane|loft)\b", re.I)
_CALM = 2  # au-delà, un souterrain garde les pièces écrites par le scénario


@dataclass
class Aside:
    """La pièce où le groupe s'isole, et les PNJ qui viennent avec lui."""

    name: str
    guests: list[dict[str, Any]] = field(default_factory=list)


def _book(camp: dict[str, Any]) -> dict[str, Any]:
    return (camp.get("director_meta") or {}).get("rooms") or {}


def inside(camp: dict[str, Any]) -> bool:
    """Le groupe est-il à l'écart ?"""
    return camp.get("current_location_id", "") in _book(camp)


def _names(npc: dict[str, Any]) -> list[str]:
    return party._own_words(npc["name"])[:1] or [npc["name"].casefold()]


def _cited(people: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    low = text.casefold()
    return [n for n in people if any(re.search(rf"\b{re.escape(w)}\b", low) for w in _names(n))]


def wanted(snapshot: dict[str, Any], text: str, facing: dict[str, Any] | None = None) -> Aside | None:
    """« Allons voir ta chambre », « on s'isole avec Rodrik ». `facing` : celui à qui l'on parle."""
    here = snapshot.get("current_location") or {}
    camp = snapshot["campaign"]
    if re.search(r"\b(?:met\w*\s+le\s+feu|incendi\w*|br[ûu]l(?:e|er|ons))\b", text or "", re.I):
        return None  # Mettre le feu à la grange n'est pas s'y rendre.
    if (not here or int(here.get("danger_level") or 1) > _CALM or (snapshot.get("combat") or {}).get("active")
            or any("Prisonnier" in (p.get("conditions") or []) for p in snapshot["players"])):
        return None
    base, book, present = home(camp), _book(camp), snapshot.get("present_npcs") or []
    elsewhere = [l for l in snapshot["locations"] if l["id"] not in book and l["id"] != base]
    for sentence in re.findall(r"[^.!?;]+[.!?;]*", text or ""):
        if "?" in sentence and not re.search(r"\bet\s+si\b", sentence, re.I):
            continue  # « On peut voir ta chambre ? » : une demande, pas encore un trajet.
        for clause in affirmed_clauses(sentence):
            noun, apart = _NOUN.search(clause), _APART.search(clause)
            if noun and not apart and re.search(r"\bfouill\w*", clause, re.I) and (
                    _HOME.search(here["name"]) or noun[1].casefold() in (here.get("description") or "").casefold()):
                continue  # Fouiller le salon de l'appartement où l'on est déjà, ce n'est pas s'isoler.
            if (noun or apart) and _GO.search(clause):
                if _BACK.search(clause) and inside(camp) and not (noun and noun[1].casefold() not in here["name"].casefold()):
                    return None
                word = noun[1].casefold() if noun else ""
                if party._names_place(clause, elsewhere) or any(
                        word and tv.plain(word) in tv.plain(l["name"]).split() and l["id"] in (here.get("connections") or []) for l in elsewhere):
                    return None  # Un vrai lieu du scénario : le trajet habituel s'en charge.
                aside = _aside(snapshot, sentence, clause[noun.end():] if noun else "", word, facing, text)
                # Sortir seul dans une ruelle : le MJ sait déjà inventer et nommer un lieu du dehors.
                return None if word == "ruelle" and not aside.guests else aside
    if _FOLLOW.search(text or "") and "?" not in text and not any(  # « On y va, vers la caverne » : la phrase dit elle-même où.
            party.lookalikes(c, elsewhere) or re.search(r"\b(?:vers|jusqu['’](?:à|au)|direction|dans|par)\s+\w+", c, re.I) for c in affirmed_clauses(text)):
        # « On le suit » : la pièce est celle dont on vient de parler.
        for m in reversed((snapshot.get("messages") or [])[-4:]):
            noun = _NOUN.search(m.get("text") or "")
            if noun and m.get("location_id") in ("", None, here.get("id")) and noun[1].casefold() not in here["name"].casefold():
                guide = next((n for n in present if n["id"] == m.get("speaker_id")), None) or facing
                name = _NOUNS[noun[1].casefold()]
                if guide and re.search(r"\b(?:ma|mon)\s+" + re.escape(noun[1]), m["text"], re.I):
                    name += _of(guide)
                alone = not re.search(r"\bsui", text, re.I) and not (guide and guide["id"] == m.get("speaker_id"))
                return Aside(name, [] if alone or not guide else _willing([guide]))
    return None


def _of(npc: dict[str, Any]) -> str:
    return (" d'" if tv.plain(npc["name"])[:1] in "aeiouy" else " de ") + npc["name"]


def _willing(people: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Un ennemi déclaré ne suit personne dans une pièce fermée."""
    return [n for n in people if int(n.get("relation", 0)) > -40]


def _aside(snapshot: dict[str, Any], sentence: str, after: str, noun: str, facing: dict[str, Any] | None, text: str) -> Aside:
    present = snapshot.get("present_npcs") or []
    owner = next(iter(_cited(snapshot.get("npcs") or [], after)), None)
    named = _cited(present, text)
    guests = [n for n in named if n is not owner or _LEADS.search(sentence)]
    if facing and facing not in guests and (_ALONG.search(text) or not noun and not named):
        guests.append(facing)
    if noun and not owner and facing and re.search(r"\b(?:ta|ton|votre|sa|son)\s+" + re.escape(noun), sentence, re.I):
        owner = facing
    name = _NOUNS.get(noun, "À l'écart") + (_of(owner) if noun and owner else "")
    return Aside(name, _willing(guests))


def leaving(snapshot: dict[str, Any], text: str) -> dict[str, Any] | None:
    """« On redescend », « je sors de la chambre » : le lieu où l'on revient."""
    camp = snapshot["campaign"]
    if inside(camp) and any(_BACK.search(c) for c in affirmed_clauses(text)):
        return next((l for l in snapshot["locations"] if l["id"] == home(camp)), None)
    return None


def enter(engine: Any, campaign_id: str, aside: Aside) -> list[str]:
    """Ouvre la pièce si elle n'existe pas encore, et y mène les héros et leurs invités."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    base, book = home(camp), _book(camp)
    parent = db.get_location(base) or {}
    place = next((l for l in db.list_locations(campaign_id) if (book.get(l["id"]) or {}).get("parent") == base
                  and tv.plain(l["name"]) == tv.plain(aside.name)), None)
    place = place or db.upsert_location(campaign_id, {
        "name": aside.name, "description": f"Un endroit à part, hors de vue. On y vient depuis : {parent.get('name', '')}.",
        "atmosphere": "", "danger_level": int(parent.get("danger_level") or 1), "connections": [base], "discovered": True})
    meta = copy.deepcopy(camp.get("director_meta") or {})
    meta.setdefault("rooms", {}).setdefault(place["id"], {})["parent"] = base
    engine.bring_captives(campaign_id, place["id"])
    for n in aside.guests:
        db.update_npc(n["id"], {"location_id": place["id"], "met_by_party": True})
    db.update_campaign(campaign_id, {"current_location_id": place["id"], "director_meta": meta})
    tidy(engine, campaign_id)
    company = ", ".join(n["name"] for n in aside.guests)
    return [f"🚪 {place['name']} : vous êtes à l'écart" + (f" avec {company}." if company else ".")]


def tidy(engine: Any, campaign_id: str) -> None:
    """Une pièce quittée se vide : les vivants retournent d'où ils venaient."""
    camp = engine.db.get_campaign(campaign_id) or {}
    book, held = _book(camp), engine.captives(campaign_id)
    for n in engine.db.list_npcs(campaign_id) if book else []:
        if n["location_id"] in book and n["location_id"] != camp.get("current_location_id") and n["is_alive"] and n["id"] not in held:
            engine.db.update_npc(n["id"], {"location_id": book[n["location_id"]]["parent"]})


def prompt(snapshot: dict[str, Any], entered: bool = False) -> str:
    """Rappel au MJ : qui est là, et que personne d'autre n'assiste à la scène."""
    camp = snapshot["campaign"]
    if not inside(camp):
        return ""
    base = next((l["name"] for l in snapshot["locations"] if l["id"] == home(camp)), "la salle")
    room = (snapshot.get("current_location") or {}).get("name", "")
    who = ", ".join(n["name"] for n in snapshot.get("present_npcs") or []) or "aucun PNJ"
    return (f"\n🚪 À L'ÉCART : le groupe est ici : {room}, hors de vue. Avec les héros : {who}, et PERSONNE d'autre. Les gens restés "
            f"ici : {base}, ne voient rien, n'entendent rien et ne réagissent pas : n'en parle pas. Seul un combat ou un hurlement peut "
            "amener quelqu'un derrière la porte ; il demande alors ce qui se passe, sans rien avoir vu."
            + (" Le groupe vient d'y entrer : montre-le en une phrase, puis la suite." if entered else ""))
