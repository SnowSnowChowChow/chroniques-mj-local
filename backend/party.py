"""Ce qui se passe entre les héros et autour d'eux : échanges, coups entre joueurs, arrivées, portes, vaincus.

Ces gestes étaient laissés au récit : l'or donné disparaissait, un héros visé devenait un ennemi à son nom,
et un personnage appelé restait muet parce que le moteur le croyait ailleurs.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import combat_intent
from .database import new_id
from .story_director import affirmed_clauses

_GIVE = r"(?:re)?donn\w*|fil(?:e|er|ons)\b|pass(?:e|er|ons)\b|tend(?:s|re|ons)?\b|offr\w*|confi(?:e|er|ons)\b|remet\w*|l[èe]gu\w*|pr[êe]t(?:e|er|ons)\b|ren(?:ds|dre)\b"
_TAKE = r"pren(?:ds|dre|d|ons)\b|r[ée]cup[èe]r\w*|arrach\w*|piqu\w*|vol(?:e|er|ons)\b|subtilis\w*"
_NOT_A_GIFT = re.compile(r"\b(?:coups?|gifles?|claques?|baisers?|bisous?|ordres?|rendez-vous|raison|le\s+signal|la\s+parole)\b", re.I)
_ALL_GOLD = re.compile(r"\btou(?:te?s?)\b[^.!?]*\b(?:argent|or|pi[èe]ces?|bourse|sous|thunes?|po)\b|\b(?:ma\s+bourse|mon\s+(?:argent|or))\b", re.I)
_ALL_GEAR = re.compile(r"\btou(?:t|s|tes?)\s+(?:mon|mes|son|ses|le|les|l['’])\s*(?:stuff|[ée]quipement|mat[ée]riel|affaires|inventaire)\b", re.I)
_NUMBERS = {**combat_intent._NUMBERS, "une": 1, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30,
            "quarante": 40, "cinquante": 50, "cent": 100}
_COINS = re.compile(r"\b(\d+|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")\s*(?:pi[èe]ces?|eurodollars?|eddies\b|€\$?|balles\b|po\b|d['’]or|or\b|sous)", re.I)
_BOOK = re.compile(r"\b(?:livres?|bouquins?|grimoires?|carnets?|journal|registres?|parchemins?|lettres?)\b", re.I)
_BURN = re.compile(r"\b(?:br[ûu]l|cram|incin[èe]r|d[ée]chir|d[ée]tru|jett?)\w*\b(?P<what>[^.!?,]*)", re.I)
_LOOT = re.compile(r"\b(?:l(?:oo|ou|o)t\w*|fouill\w*|d[ée]pouill\w*|d[ée]trouss\w*|pren\w*\s+(?:tout|les?\s+(?:affaires|stuff)))\b", re.I)


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def _pattern(heroes: list[dict[str, Any]]) -> str:
    names = {n for h in heroes for n in (h["name"], _first(h["name"])) if len(n) >= 3}
    return "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) or r"(?!)"


def _named(heroes: list[dict[str, Any]], said: str) -> dict[str, Any] | None:
    low = said.casefold()
    return next((h for h in heroes if low in (h["name"].casefold(), _first(h["name"]).casefold())), None)


def heard(text: str, people: list[str]) -> str:
    """La dictée écrit « tu es Robert » pour « tue Robert ». Une vraie question garde son point d'interrogation."""
    names = "|".join(re.escape(_first(n)) for n in people if len(_first(n)) >= 3)
    if not names or "?" in (text or ""):
        return text
    return re.sub(rf"([,!]\s*)tu\s+es\s+(?=(?:{names})\b)", r"\1tue ", text or "", flags=re.I)


# ===================== ÉCHANGES ENTRE HÉROS =====================


def _items_named(inventory: list[dict[str, Any]], said: str) -> list[dict[str, Any]]:
    if _ALL_GEAR.search(said):
        return list(inventory)
    words = {w[:6] for w in re.findall(r"\w{4,}", said.casefold())}
    found = [i for i in inventory if words & {w[:6] for w in re.findall(r"\w{4,}", str(i.get("name", "")).casefold())}]
    if not found and _BOOK.search(said):
        found = [i for i in inventory if _BOOK.search(str(i.get("name", "")))][:1]
    return found[:1]


def _hand_over(db: Any, src: dict[str, Any], dst: dict[str, Any], said: str, verb: str) -> list[str]:
    """Passe or et objets d'une fiche à l'autre. Vide si rien de la phrase n'est sur la fiche."""
    src, dst = db.get_player(src["id"]), db.get_player(dst["id"])
    facts, gold = [], 0
    coins = _COINS.search(said)
    if coins:
        word = coins[1].casefold()
        gold = _NUMBERS.get(word) or int(word)
        if gold > int(src["gold"]):
            return [f"🪙 {src['name']} n'a que {src['gold']} pièces d'or : rien ne change de mains."]
    elif _ALL_GOLD.search(said):
        gold = int(src["gold"])
        if not gold:
            return [f"🪙 {src['name']} n'a pas une pièce."]
    mine, theirs = copy.deepcopy(src.get("inventory") or []), copy.deepcopy(dst.get("inventory") or [])
    moved = [] if gold else _items_named(mine, said)
    everything = len(moved) > 1
    for item in moved:
        count = int(item.get("quantity", 1)) if everything else 1
        item["quantity"] = int(item.get("quantity", 1)) - count
        same = next((i for i in theirs if i.get("name") == item["name"] and i.get("kind") == item.get("kind")), None)
        if same:
            same["quantity"] = int(same.get("quantity", 1)) + count
        else:
            theirs.append({**item, "id": new_id("item"), "quantity": count, "equipped": False})
    if gold:
        facts.append(f"🪙 {src['name']} {verb} {gold} pièces d'or à {dst['name']}." if verb == "donne"
                     else f"🪙 {dst['name']} prend {gold} pièces d'or à {src['name']}.")
    if moved:
        names = ", ".join(str(i["name"]) for i in moved)
        facts.append(f"🎒 {src['name']} donne à {dst['name']} : {names}." if verb == "donne"
                     else f"🎒 {dst['name']} prend à {src['name']} : {names}.")
    if facts:
        db.update_player(src["id"], {"gold": int(src["gold"]) - gold, "inventory": [i for i in mine if int(i.get("quantity", 1)) > 0]})
        db.update_player(dst["id"], {"gold": int(dst["gold"]) + gold, "inventory": theirs})
    return facts


def exchange(db: Any, me: dict[str, Any], heroes: list[dict[str, Any]], text: str) -> list[str]:
    """« Je donne tout mon argent à Robert », « je prends le livre des mains de Robert »."""
    others = [h for h in heroes if h["id"] != me["id"]]
    names = _pattern(others)
    for sentence in re.split(r"[.!?;]+", text or ""):
        clauses = affirmed_clauses(sentence)
        give = (re.search(rf"\b(?:{_GIVE})(?P<what>[^.]*?)\b(?:à|au|pour)\s+(?P<who>{names})\b", sentence, re.I)
                or re.search(rf"\b(?:{_GIVE})\s+à\s+(?P<who>{names})\b(?P<what>.*)", sentence, re.I))
        if give and any(re.search(rf"\b(?:{_GIVE})", c, re.I) for c in clauses) and not _NOT_A_GIFT.search(give["what"]):
            return _hand_over(db, me, _named(others, give["who"]), give["what"], "donne")
        take = re.search(rf"\b(?:{_TAKE})(?P<what>[^.]*?)\b(?:des\s+mains\s+d[e'’]|de|d['’]|à)\s*(?P<who>{names})\b", sentence, re.I)
        if take and any(re.search(rf"\b(?:{_TAKE})", c, re.I) for c in clauses):
            return _hand_over(db, _named(others, take["who"]), me, take["what"], "prend")
        body = next((h for h in others if int(h["hp"]) <= 0 and re.search(rf"\b(?:{_pattern([h])})\b", sentence, re.I)), None)
        if body and any(_LOOT.search(c) for c in clauses):
            got = [f for said in ("tout l'argent", "tout son équipement") if int(body["gold"]) or "argent" not in said
                   for f in _hand_over(db, body, me, said, "prend")]
            return got or [f"🎒 {body['name']} n'a plus rien sur lui."]
    return []


def destroy(db: Any, heroes: list[dict[str, Any]], me: dict[str, Any], text: str) -> list[str]:
    """« Crame le livre » : l'objet quitte la fiche de celui qui le porte."""
    for clause in affirmed_clauses(text):
        m = _BURN.search(clause)
        if not m:
            continue
        said = re.split(r"\b(?:avec|sur|dans|à\s+l['’]aide|grâce)\b", m["what"], maxsplit=1)[0]
        throwing = m[0].casefold().startswith("jet")
        if throwing and not re.search(r"\b(?:au|dans\s+le)\s+feu\b|\bflammes?\b", clause, re.I):
            continue
        for hero in [me, *(h for h in heroes if h["id"] != me["id"])]:
            hero = db.get_player(hero["id"])
            inventory = copy.deepcopy(hero.get("inventory") or [])
            found = [i for i in _items_named(inventory, said) if i.get("kind") not in ("weapon", "armor")]
            if not found or (hero["id"] != me["id"] and not _BOOK.search(said)):
                continue
            found[0]["quantity"] = int(found[0].get("quantity", 1)) - 1
            db.update_player(hero["id"], {"inventory": [i for i in inventory if int(i.get("quantity", 1)) > 0]})
            return [f"🔥 {me['name']} détruit : {found[0]['name']}. Il n'en reste rien."]
    return []


# ===================== HÉROS CONTRE HÉROS =====================

_ASIDE = re.compile(r"\b(?:avec|pour|afin|comme|d[ée]fend\w*|prot[ée]g\w*|aid\w*|sauv\w*|devant|derri[èe]re|qui|apr[èe]s)\b|[(]", re.I)


def struck_hero(text: str, me: dict[str, Any], heroes: list[dict[str, Any]], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Le héros que ce joueur frappe en le nommant. Un ennemi cité dans le même geste passe avant."""
    for clause in affirmed_clauses(text):
        m = re.search(rf"\b(?:{combat_intent._KILL}|{combat_intent._HIT})", clause, re.I)
        if not m or not combat_intent._ACTS.search(clause):
            continue
        aim = _ASIDE.split(clause[m.start():], maxsplit=1)[0]
        if any(combat_intent._score(aim, c["name"]) for c in others):
            continue
        said = re.search(rf"\b(?:{_pattern(heroes)})\b", aim, re.I)
        if said:
            return _named(heroes, said[0])
        if re.search(r"\bje\s+me\s+(?:donn|poignard|frapp|plant|bless|cogn|tranch|[ée]gorg|tir)\w*", clause, re.I):
            return me
    return None


# ===================== ARRIVÉES =====================


_TALKS = re.compile(
    r"\b(?:interrog\w*|demand\w*|questionn\w*|parl\w*|dis\b|dire|dit|accus\w*|montr\w*|menac\w*|intimid\w*|appel\w*|"
    r"convoqu\w*|r[ée]pon\w*|expliqu\w*|salu\w*)", re.I)


def called(engine: Any, snapshot: dict[str, Any], text: str) -> list[dict[str, Any]]:
    """PNJ rencontrés, dans la pièce voisine, à qui le joueur s'adresse : ils peuvent venir répondre."""
    camp = snapshot["campaign"]
    here = camp.get("current_location_id")
    held = engine.captives(camp["id"])
    places = {l["id"]: l for l in snapshot["locations"]}
    near = set((places.get(here) or {}).get("connections") or []) | {
        l["id"] for l in places.values() if here in (l.get("connections") or [])}
    if not _TALKS.search(text or ""):
        return []
    return [n for n in snapshot["npcs"]
            if n["is_alive"] and n["met_by_party"] and n["location_id"] in near and n["id"] not in held
            and not engine.director.is_sealed(camp["id"], places[n["location_id"]])
            and any(re.search(rf"\b{re.escape(w)}\b", text.casefold())
                    # « Dis-leur que c'est Aubin qui a volé » : on parle de lui, on ne l'appelle pas.
                    and not re.search(rf"\bc['’](?:est|était)\s+(?:\w+\s+)?{re.escape(w)}\b|\b{re.escape(w)}\s+(?:qui\s+)?(?:a|avait|est|était)\b",
                                      text.casefold()) for w in _own_words(n["name"])[:1])]


def _own_words(name: str) -> list[str]:
    return [w for w in re.findall(r"\w{4,}", name.casefold())
            if w not in ("dame", "sire", "vieux", "mère", "père", "sœur", "frère", "capitaine", "sergent")]


# ===================== TRAJETS =====================

_GOING = re.compile(
    r"\b(?:je|on|nous)\s+(?:me\s+|m['’]|se\s+|s['’]|nous\s+|y\s+)*(?:en\s+)?(?:vais|va|allons|rend\w*|par[st]\w*|rentr\w+|retourn\w+|"
    r"revien\w+|rejoin\w+|dirig\w+|descen\w+|mont\w+|entr\w+|sor[st]\w*|quitt\w+|remont\w+)\b|\ballons\b|"
    r"^\W*(?:aller|se\s+(?:diriger|rendre)|retourner|repartir|rejoindre|rentrer|revenir|entrer|descendre|monter|remonter|gagner|quitter|sortir|parler\s+à|"
    r"(?:reprendre|prendre|suivre|emprunter)\s+(?:le|la|l['’])\s*\w+|(?:continuer|avancer|poursuivre)\s+(?:vers|jusqu))\b|"
    r"\b(?:je|on|nous)\s+(?:re)?pren\w+\s+(?:le|la|l['’])\s*(?:chemin|route|couloir|passage|sentier|escalier)\b", re.I)
_LEAVING = re.compile(r"\b(?:quitt\w*|sor(?:s|t|tons|tir)\b|par(?:s|t|tons|tir)\b|revien\w*)\s+(?:de\s+)?(?:du\s+|la\s+|le\s+|l['’])\w+", re.I)
_INWARD = re.compile(r"\b(?:p[ée]n[èe]tr\w*|entr(?:e|er|ons)\b|continu\w*|poursui\w*|avan[cç]\w*|descen\w*|[èe]nfonc\w*\s+dans)", re.I)
_OUTSIDE = re.compile(r"\b(?:ville|village|bourg|dehors)\b|\b(?:vers|jusqu['’]à|par|prend\w*)\s+la\s+sortie\b|\b(?:sor(?:s|t|tons|tir)|s['’]en\s+va)\b.*\b(?:grotte|caverne|antre|donjon|crypte|l[àa])\b", re.I)


_CAVE = {"grotte", "caverne", "antre"}  # Trois mots d'un joueur pour le même trou dans la falaise.


def _bare_name(name: str) -> str:
    return re.sub(r"^(?:les?|la|l['’])\s*", "", " ".join(name.casefold().replace("’", "'").split()))


def _full_name(clause: str, places: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Le lieu dit en toutes lettres. Le nom le plus long l'emporte : « la salle du puits noir » n'est pas « le puits »."""
    low = " ".join(clause.casefold().replace("’", "'").split())
    found = [l for l in places if len(_bare_name(l["name"])) >= 4 and re.search(rf"(?<!\w){re.escape(_bare_name(l['name']))}(?!\w)", low)]
    found.sort(key=lambda l: -len(l["name"]))
    return found[0] if found and (len(found) == 1 or _bare_name(found[1]["name"]) in _bare_name(found[0]["name"])) else None


def _place_words(clause: str, places: list[dict[str, Any]]) -> tuple[set[str], dict[str, set[str]]]:
    said = set(re.findall(r"\w{5,}", clause.casefold()))
    if said & _CAVE:
        said |= _CAVE
    return said, {l["id"]: set(re.findall(r"\w{5,}", l["name"].casefold())) for l in places}


def _names_place(clause: str, places: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Le lieu cité : son nom entier, ou un mot qui n'appartient qu'à lui (« l'auberge », « la salle d'invocation »)."""
    if whole := _full_name(clause, places):
        return whole
    said, words = _place_words(clause, places)
    found = [l for l in places
             if any(sum(w in ws for ws in words.values()) == 1 for w in said & words[l["id"]])]
    if len(found) > 1:  # « la salle d'invocation » : le lieu dont le plus de mots sont dits.
        score = sorted((len(said & words[l["id"]]) for l in found), reverse=True)
        found = [l for l in found if len(said & words[l["id"]]) == score[0]] if score[0] > score[1] else found
    return found[0] if len(found) == 1 else None


def nearby(snapshot: dict[str, Any], text: str) -> list[dict[str, Any]]:
    """Où le MJ peut emmener le groupe de lui-même : les lieux voisins, et celui que le joueur vient de nommer."""
    here, places = snapshot.get("current_location") or {}, snapshot["locations"]
    links = set(here.get("connections") or [])
    named = {l["id"] for c in affirmed_clauses(text or "") if (l := _names_place(c, places))}
    return [l for l in places if not links or l["id"] in links | named or here.get("id") in (l.get("connections") or [])]


def lookalikes(clause: str, places: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les lieux que ce mot peut désigner tous à la fois : « la salle » quand il y en a trois."""
    said, words = _place_words(clause, places)
    return [l for l in places if said & words[l["id"]]]


_SEEK = re.compile(r"\b(?:cherch\w*|trouv\w*|voir|rejoin\w*|retrouv\w*|parler\s+(?:à|avec)|rendre\s+visite\s+à)\s+(?P<who>[^,.;!?]+)", re.I)


def sought(snapshot: dict[str, Any], text: str) -> dict[str, Any] | None:
    """« On va chercher Rodrik » : la personne, si le groupe la connaît et sait donc qui demander."""
    for clause in affirmed_clauses(text):
        m = _SEEK.search(clause)
        if m and (_GOING.search(clause) or re.search(r"\b(?:je|on|nous)\s+(?:le\s+|la\s+)?cherch", clause, re.I)):
            said = m["who"].casefold()
            for n in snapshot["npcs"]:
                if n["is_alive"] and n.get("met_by_party") and any(re.search(rf"\b{re.escape(w)}\b", said) for w in _own_words(n["name"])[:1]):
                    return n
    return None


_CARE = re.compile(r"\b(?:soign\w*|recou[ds]\w*|rafistol\w*|gu[ée]ri\w*|remettre?\s+(?:sur\s+pied|debout|d['’]aplomb))", re.I)


def cared_for(engine: Any, campaign_id: str, npc: dict[str, Any], text: str) -> list[str]:
    """« Tu peux nous soigner ? » à quelqu'un dont la fiche dit qu'il soigne les blessés : c'est fait, pour de vrai."""
    if not _CARE.search(text or "") or not re.search(r"\bsoign\w*\s+(?:gratuitement\s+)?les\s+blessés", npc.get("knows") or "", re.I) or int(
            npc.get("relation", 0)) < 0:
        return []
    if all(int(p["hp"]) >= int(p["hp_max"]) for p in engine.db.list_players(campaign_id)):
        return []
    engine.rest_party(campaign_id, "long")
    return [f"💚 {npc['name']} soigne tout le groupe : chacun retrouve tous ses PV et toutes ses capacités."]


def destination(engine: Any, snapshot: dict[str, Any], text: str) -> dict[str, Any] | None:
    """Où le joueur emmène le groupe, quand il le dit clairement et que le chemin est connu."""
    camp, here = snapshot["campaign"], snapshot.get("current_location") or {}
    if any("Prisonnier" in (p.get("conditions") or []) for p in snapshot["players"]) or not here:
        return None
    places = [l for l in snapshot["locations"] if l["discovered"]]
    going = False
    person = sought(snapshot, text)
    if person:
        there = next((l for l in places if l["id"] == person["location_id"] and l["id"] != here["id"]), None)
        return there if there and engine.can_travel(camp["id"], there["id"])[0] else None
    for clause in affirmed_clauses(text):
        going = going or bool(_GOING.search(clause))
        if not going:
            continue
        said = _LEAVING.sub(" ", clause)
        # Le nom entier d'abord, connu ou non ; puis un mot propre à un seul lieu de toute la carte ; puis aux lieux connus.
        whole = _full_name(said, snapshot["locations"])
        among_all = _names_place(said, snapshot["locations"])
        found = whole or (among_all if among_all and (among_all["discovered"] or among_all["id"] in (here.get("connections") or [])) else None)
        if not found and not among_all and len([l for l in lookalikes(said, snapshot["locations"])
                                                if engine.can_travel(camp["id"], l["id"])[0]]) < 2:
            found = _names_place(said, places)
        if found and found["id"] != here["id"] and engine.can_travel(camp["id"], found["id"])[0]:
            return found
    exits = [l for l in snapshot["locations"] if l["id"] in (here.get("connections") or []) and not engine.director.is_sealed(camp["id"], l)]
    ways = [l for l in exits if not l["discovered"]]
    if len(exits) == 1 and int(exits[0].get("danger_level") or 1) >= int(here.get("danger_level") or 1):
        ways = exits  # Une seule issue, et ce n'est pas un retour vers le calme : c'est elle qu'on franchit.
    if len(ways) == 1 and any(_INWARD.search(c) and re.search(r"\b(?:grotte|caverne|antre|donjon|crypte|int[ée]rieur|passage|couloir|tour|temple|ch[âa]teau|manoir|b[âa]timent|maison|"
                                                                    r"ruines?|mine|tunnel|tombeau|porte)\b", c, re.I)
                              for c in affirmed_clauses(text)) and engine.can_travel(camp["id"], ways[0]["id"])[0]:
        return ways[0]  # « Je pénètre dans la grotte » : un seul chemin s'enfonce, on le prend.
    if int(here.get("danger_level") or 1) >= 2 and going and any(_OUTSIDE.search(c) for c in affirmed_clauses(text)):
        links = {l["id"]: l.get("connections") or [] for l in places}
        seen, queue = {here["id"]}, [here["id"]]
        while queue:
            for nxt in links.get(queue.pop(0), []):
                place = next((l for l in places if l["id"] == nxt and nxt not in seen), None)
                if place:
                    if int(place.get("danger_level") or 1) <= 1:
                        return place
                    seen.add(nxt)
                    queue.append(nxt)
    return None


def wants_out(text: str) -> bool:
    """« On veut changer de lieu » : il demande où aller, sans rien désigner."""
    return any(re.search(r"\bchang\w*\s+de\s+(?:salle|pièce|endroit|lieu)\b", c, re.I) for c in affirmed_clauses(text))


def crossroads(engine: Any, snapshot: dict[str, Any], text: str) -> list[dict[str, Any]]:
    """Plusieurs passages encore inconnus et aucun choix du joueur : le MJ les montre, il ne choisit pas."""
    here = snapshot.get("current_location") or {}
    if wants_out(text):
        # Il veut partir sans dire où : toutes les sorties ouvertes, connues ou non.
        return [l for l in snapshot["locations"] if l["id"] != here.get("id")
                and (l["id"] in (here.get("connections") or []) or here.get("id") in (l.get("connections") or [])) and not engine.director.is_sealed(snapshot["campaign"]["id"], l)]
    if not (combat_intent.moves(text) or re.search(r"\b(?:explor|avanc|continu|poursuiv|suiv)\w*", text or "", re.I)):
        return []
    if here.get("id") in ((snapshot["campaign"].get("director_meta") or {}).get("ways_shown") or []):
        return []  # Déjà montrés : la suite est le choix des joueurs, même s'il est risqué.
    ways = [l for l in snapshot["locations"] if l["id"] in (here.get("connections") or []) and not l["discovered"]
            and not engine.director.is_sealed(snapshot["campaign"]["id"], l)]
    named = any(_names_place(c, snapshot["locations"]) for c in affirmed_clauses(text))
    alike = [] if named else next((found for c in affirmed_clauses(text) if _GOING.search(c) and len(
        found := [l for l in lookalikes(_LEAVING.sub(" ", c), snapshot["locations"]) if l["id"] != here.get("id")
                  and engine.can_travel(snapshot["campaign"]["id"], l["id"])[0]]) >= 2), [])
    if alike:
        return alike  # « On va dans la salle » : il y en a plusieurs, le MJ demande laquelle.
    return ways if len(ways) >= 2 and not named else []


def perilous(here: dict[str, Any], place: dict[str, Any]) -> bool:
    """Un lieu encore inconnu, nettement plus dangereux que celui où l'on se trouve."""
    danger = int(place.get("danger_level") or 1)
    return not place.get("discovered") and danger >= 4 and danger >= int(here.get("danger_level") or 1) + 1


def show_ways(db: Any, campaign_id: str, location_id: str, shown: list[dict[str, Any]]) -> None:
    """Le MJ montre ces passages : on ne les remontrera pas, et la carte peut les nommer."""
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    meta["ways_shown"] = [*(meta.get("ways_shown") or []), location_id]
    meta["told_of"] = sorted({*(meta.get("told_of") or []), *(l["id"] for l in shown)})
    db.update_campaign(campaign_id, {"director_meta": meta})


def settle(engine: Any, campaign_id: str, people: list[dict[str, Any]], messages: list[dict[str, Any]], *, moved: bool) -> list[str]:
    """Celui que le récit vient de faire parler ici y est pour de bon."""
    if moved:
        return []
    here = (engine.db.get_campaign(campaign_id) or {}).get("current_location_id", "")
    spoke = {m.get("speaker_id") for m in messages if m.get("role") == "npc"}
    facts = []
    for n in people:
        if n["id"] in spoke and (engine.db.get_npc(n["id"]) or {}).get("location_id") != here:
            engine.db.update_npc(n["id"], {"location_id": here, "met_by_party": True})
            facts.append(f"🚶 {n['name']} est là.")
    return facts


# ===================== PORTES ET VAINCUS =====================

_DOOR = r"porte|cage|grille|cellule|coffre|trappe|portail|cadenas|serrure|cachot"
_OPENING = re.compile(
    rf"\b(?P<verb>r?ouvr\w*|d[ée]verrouill\w*|croch[eè]t\w*|forc\w*|d[ée]fonc\w*|enfonc\w*|lib[èe]r\w*|referm\w*|ferm\w*|verrouill\w*)\s+"
    rf"(?P<what>(?:la|le|les|l['’]|une?|sa|son|cette|ce)\s*(?:\w+\s+)?(?:{_DOOR})s?\b[^,.;!?]{{0,40}})", re.I)
_OPENED = re.compile(r"\b(?:s?['’]?ouvr\w*|ouverte?s?|c[èe]d\w*|pivot\w*|d[ée]verrouill\w*|bascul\w*|saut\w*)\b", re.I)
_STUCK = re.compile(r"\b(?:ne\s+(?:s['’]ouvre|cède|bouge)|résist\w+|reste\w*\s+(?:ferm|clos|bloqu)\w*|refuse\b)", re.I)


_LOCK = r"(?:porte|grille|battant|poign[ée]e|verrou|serrure|loquet|barre|trappe|herse|cadenas)"
_SHUT = re.compile(
    rf"\b{_LOCK}\b(?:(?!\bderri[èe]re\b)[^.!?]){{0,60}}?(?:(?<!pas )(?<!plus )(?<!jamais )(?:verrouill[ée]e?s?\b|enclench[ée]e?\b|ferm[ée]e?s?\s+(?:à\s+cl[ée]|de\s+l['’]ext[ée]rieur))|"
    r"\bne\s+(?:tourne|s['’]ouvre|c[èe]de|bouge|bronche)\s+(?:pas|plus)|\brefuse\s+de\s+(?:s['’]ouvrir|c[ée]der|tourner|bouger)|"
    r"\breste\s+(?:close|ferm[ée]e?|bloqu[ée]e?|muette|coinc[ée]e?)|\br[ée]siste\b)", re.IGNORECASE)
_OTHER_DOOR = re.compile(r"\b(?:autre|deuxi[èe]me|seconde|derni[èe]re)\s+(?:porte|grille|trappe)\b", re.IGNORECASE)
_THROUGH = re.compile(
    r"(?<!ne )(?<!sans )\b(?:c[èe]de(?:nt)?|s['’]ouvre(?:nt)?|pivote|saute|franchi\w*|p[ée]n[èe]tr\w*|d[ée]bouch\w*|arriv\w+|"
    r"entre(?:nt|z)?\s+(?:dans|enfin|un\s+par\s+un)|passe(?:nt|z)?\s+le\s+seuil)\b(?!\s+(?:pas|plus)\b)", re.IGNORECASE)


def shut(story: str) -> bool:
    """Le récit laisse le groupe devant une porte fermée : il ne peut pas être entré."""
    told = [s for s in re.split(r"(?<=[.!?…])\s+", story) if not _OTHER_DOOR.search(s)]
    return any(_SHUT.search(s) for s in told) and not any(_THROUGH.search(s) for s in told)


_WALL = re.compile(r"\b(?:mur(?:s|aille)?|paroi|[ée]boul\w*|condamn\w*|mur[ée]e?s?|barr\w+|bloqu\w+|obstru\w*|infranchissable|sans\s+issue|cul-de-sac|"
                   r"ne\s+pouvez\s+pas|impossible\s+(?:de\s+|d['’])|aucun\s+(?:passage|chemin)|pas\s+de\s+passage|n['’](?:existe|y\s+a)\s+(?:pas|plus|aucun))", re.I)


def walled(sentence: str, ways: list[dict[str, Any]]) -> bool:
    """Le récit mure un passage que le jeu tient ouvert, en le nommant."""
    return bool(_WALL.search(sentence)) and _names_place(sentence, ways) is not None


def doors(engine: Any, campaign_id: str, text: str, story: str, *, failed: bool) -> None:
    """Retient ce qui vient d'être ouvert ou refermé dans ce lieu."""
    camp = engine.db.get_campaign(campaign_id) or {}
    here = camp.get("current_location_id", "")
    said = next((m for c in affirmed_clauses(text) if (m := _OPENING.search(c))), None)
    if not said or not here:
        return
    label = re.sub(r"\s+(?:et|puis|avec|à\s+l['’]aide)\b.*$", "", " ".join(said["what"].split()), flags=re.I)
    closing = re.match(r"re?ferm|ferm|verrouill", said["verb"], re.I)
    if not closing and (failed or _STUCK.search(story) or not _OPENED.search(story)):
        return
    if not re.search(r"\b(?:de|du|d['’]|pour)\b", label):
        owner = next((n["name"] for n in engine.db.list_npcs(campaign_id) if n["location_id"] == here
                      and re.search(rf"\b(?:de|d['’])\s*{re.escape(_first(n['name']))}\b", story)), "")
        label += f" (celle de {owner})" if owner else ""
    meta = copy.deepcopy(camp.get("director_meta") or {})
    opened = meta.setdefault("opened", {}).setdefault(here, [])
    if closing:
        noun = re.search(_DOOR, label, re.I)
        opened[:] = [o for o in opened if noun and noun[0].casefold() not in o.casefold()]
    elif label.casefold() not in [o.casefold() for o in opened]:
        opened.append(label)
    meta["opened"][here] = opened[-6:]
    engine.db.update_campaign(campaign_id, {"director_meta": meta})


def remember_fallen(engine: Any, campaign_id: str) -> None:
    """Les vaincus sans fiche restent à terre dans la pièce où ils sont tombés."""
    camp = engine.db.get_campaign(campaign_id) or {}
    combat = camp.get("combat") or {}
    gone = [c for c in combat.get("combatants") or [] if c["kind"] == "enemy" and not c.get("fled")
            and (not c.get("alive", True) or int(c["hp"]) <= 0) and not engine.db.get_npc(c["id"])]
    if not gone:
        return
    meta = copy.deepcopy(camp.get("director_meta") or {})
    book = meta.setdefault("fallen", {})
    before = copy.deepcopy(book)
    for c in gone:
        names = book.setdefault(c.get("location_id") or camp.get("current_location_id", ""), [])
        if c["name"] not in names:
            names.append(c["name"])
    if book != before:
        engine.db.update_campaign(campaign_id, {"director_meta": meta})


def scene_state(snapshot: dict[str, Any]) -> str:
    """Rappel de ce qui a changé dans ce lieu, à opposer à sa description d'origine."""
    camp = snapshot["campaign"]
    meta, here = camp.get("director_meta") or {}, camp.get("current_location_id", "")
    opened = (meta.get("opened") or {}).get(here) or []
    fallen = (meta.get("fallen") or {}).get(here) or []
    lines = ""
    if opened:
        lines += (f"\nDÉJÀ OUVERT ICI : {' ; '.join(opened)}. Cela reste ouvert. Toute autre porte, cage ou grille reste fermée "
                  "tant qu'un héros ne l'ouvre pas : dis laquelle s'il y en a plusieurs.")
    if fallen:
        lines += f"\nDÉJÀ VAINCUS ICI : {', '.join(fallen)}. Ce sont des corps au sol, ils ne bougent plus jamais."
    return lines


def come_round(engine: Any, campaign_id: str) -> list[str]:
    """Hors combat, un héros à terre se relève au bout de trois tours : personne ne quitte la table pour autant."""
    camp = engine.db.get_campaign(campaign_id) or {}
    meta = copy.deepcopy(camp.get("director_meta") or {})
    down = not (camp.get("combat") or {}).get("active") and any(int(p["hp"]) <= 0 for p in engine.db.list_players(campaign_id))
    turns = int(meta.get("down_turns", 0)) + 1 if down else 0
    facts = engine.revive_downed(campaign_id) if turns > 3 else []
    turns = 0 if facts else turns
    if turns != int(meta.get("down_turns", 0)):
        meta["down_turns"] = turns
        engine.db.update_campaign(campaign_id, {"director_meta": meta})
    return facts


_LIGHT = re.compile(r"\ballum\w*\s+(?:l['’]|la\s+|une\s+|ma\s+|notre\s+|sa\s+)(torche|lanterne|lampe|bougie)\b", re.IGNORECASE)


def light(players: list[dict[str, Any]], text: str) -> list[str]:
    """« J'allume la torche » : elle est peut-être dans le sac d'un compagnon, le MJ n'a pas à la refuser."""
    asked = _LIGHT.search(text)
    if not asked:
        return []
    thing = asked[1].casefold()
    owner = next((p for p in players for i in p.get("inventory") or []
                  if thing in str(i.get("name", "")).casefold() and int(i.get("quantity") or 1) > 0), None)
    return [f"🔥 La {thing} de {owner['name']} s'allume et éclaire les alentours."] if owner else []
