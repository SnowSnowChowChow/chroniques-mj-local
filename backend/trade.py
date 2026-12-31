"""Acheter : ce qui est payé arrive dans le sac, et l'or quitte vraiment la bourse. Le récit ne fait que le montrer.

On lit les mots du joueur, jamais la fiche du modèle : « donne-moi ta clé contre dix pièces » y devient un simple prix.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import attempts, combat_intent, party
from .database import new_id

_SUM = attempts._SUM
_N = r"(?:\d+|" + "|".join(sorted(party._NUMBERS, key=len, reverse=True)) + r")"
_COINS = r"(?:pi[èe]ces?|eurodollars?|eddies\b|€\$?|balles\b|po\b|[ée]cus?|or\b|d['’]or|couronnes?|deniers?|sous\b)"
_BUY = re.compile(r"\b(?:(?:r)?ach[eè]t\w*|vend(?:s|ez|re|rais|riez)\b|command(?:e|er|ons)\b)", re.I)
_PAY = re.compile(r"\b(?:pay(?:e|er|ons)\b|paie\b|r[èe]gl(?:e|er|ons)\b|voil[àa]|voici|tiens\b|tenez\b|prends?\b|prenez\b|(?:contre|pour|[ée]change\s+de)\s+" + _N + r"\b|"
                  r"(?:je|on)\s+(?:te\s+|vous\s+|lui\s+|t['’]en\s+)?(?:donne|offre|propose|file|tends?|pose|laisse)\b)", re.I)
_YES = re.compile(r"\b(?:d['’]accord|march[ée]\s+conclu|tope\s+l[àa]|vendue?s?|j['’]accepte|on\s+accepte|je\s+(?:la|le|les)\s+prends|ça\s+marche|entendu)\b", re.I)
# Là, c'est le héros qui veut être payé, ou qui parle d'autre chose que d'un achat.
_GIVE_US = re.compile(r"\b(?:donn|vers|pay|avanc|fil|rend|pr[êe]t)\w*[- ](?:moi|nous)\s+(?:au\s+moins\s+)?" + _N + r"\s+" + _COINS
                      + r"|\b(?:veux|voulons|r[ée]clam\w+|exig\w+)\s+" + _N + r"\s+" + _COINS + r"|\b(?:avance|acompte|r[ée]compense|salaire)\b|\bje\s+(?:te\s+|vous\s+|lui\s+)?vends\b", re.I)
_ASK = re.compile(r"\b(?:combien|quel(?:le)?s?\s+(?:est\s+)?(?:le\s+|ton\s+|votre\s+)?prix)\b", re.I)
_REFUSES = re.compile(r"\b(?:ne|n['’])\s*\w+(?:\s+\w+)?\s+(?:pas|rien|jamais)\b|\btrop\s+cher\b", re.I)
_SELLS = re.compile(r"\b(?:co[ûu]t\w*|vend\w*|prix|pour|contre|[ée]change|ce\s+sera|ça\s+fera|faudra|devez|paye[rz]?)\b", re.I)
_EARNS = re.compile(r"\b(?:r[ée]compense|chacun|par\s+(?:personne|t[êe]te)|avance|acompte|je\s+(?:vous|te)\s+(?:donne|paie|paye|verse|offre)\w*)\b", re.I)
_SERVICE = re.compile(r"\b(?:chambres?|lits?|nuits?|repas|soupes?|bi[èe]res?|vins?|cidres?|tourn[ée]es?|verres?|chopes?|pains?|plats?|d[îi]ners?|soupers?|"
                      r"ragoûts?|bains?|places?|passages?|informations?|renseignements?|r[ée]ponses?|service|silence)\b", re.I)
_GOODS = re.compile(r"\b(?:r?ach[eè]t\w*|vend\w*(?:[- ](?:moi|nous))?|command\w*|donn\w*[- ](?:moi|nous)|pour|contre|prends)\s+(?:à\s+\w+\s+)?"
                    r"(?:(?:un|une|la|le|les|des|ta|ton|tes|votre|vos|sa|son|ses|cette|ce|cet)\s+|l['’])(?P<what>[^,.;!?]+)", re.I)
_PRICED = "sales"


def _words(text: str) -> set[str]:
    return {w.rstrip("sx") for w in attempts._short_words(text)} - {"pour", "contre", "avec", "dan", "pièce", "piece", "or", "que", "qui", "est", "ton", "mon"}


def _same(name: str, text: str) -> bool:
    """« ta clé » désigne « Clé de fer » : c'est le premier mot du nom qui compte, ou deux autres."""
    own = re.findall(r"[^\W\d_]{3,}", (name or "").casefold())
    said = _words(text)
    return bool(own) and (own[0].rstrip("sx") in said or len(_words(name) & said) >= 2)


def _owned(who: dict[str, Any], text: str) -> dict[str, Any] | None:
    return next((i for i in who.get("inventory") or [] if i.get("kind") != "natural" and _same(i.get("name", ""), text)), None)


def _named(text: str) -> str:
    """Le nom de ce que l'on achète, tel que le joueur le dit."""
    for m in _GOODS.finditer(text):
        what = re.split(r"\b(?:pour|contre|à|au|en\s+[ée]change|et|puis|si|que|qui|avec|s['’]il)\b", m["what"], maxsplit=1)[0]
        what = " ".join(what.split()[:5]).strip(" '’")
        if what and not _SUM.match(what) and not re.match(_N + r"\b", what, re.I):
            return what
    return ""


def _told(snapshot: dict[str, Any], npc: dict[str, Any], what: str) -> int:
    """Le prix que cette personne vient d'annoncer pour cette chose."""
    said = attempts._last_words(snapshot, npc)
    if _EARNS.search(said) or not _SELLS.search(said) or what and not _same(what, said):
        return 0
    m = _SUM.search(said)
    return attempts._count(m) if m else 0


def asks(text: str) -> bool:
    """« Combien pour trois soupes ? » : il se renseigne, il ne marchande pas encore."""
    return bool(_ASK.search(text or "")) and not _SUM.search(text or "") and not attempts._CHEAPER.search(text or "")


def read(snapshot: dict[str, Any], text: str, to: dict[str, Any] | None = None) -> attempts.Attempt | None:
    """L'achat contenu dans la phrase, ou None. Un prix demandé (« combien ? ») n'est pas encore un achat."""
    npc = to or attempts.consequences.aimed(snapshot.get("present_npcs") or [], text) or attempts.facing(snapshot)
    if not text or not npc or _GIVE_US.search(text) or _REFUSES.search(text) or combat_intent.threatens(text) or attempts._said(
            attempts._STEAL, combat_intent.affirmed_clauses(text)):
        return None
    sums = [attempts._count(m) for m in _SUM.finditer(text)]
    if _ASK.search(text) and not sums:
        return None
    buying, paying, yes = _BUY.search(text), _PAY.search(text), _YES.search(text)
    if not (buying or paying and sums or yes):
        return None
    if "?" in text and not sums:
        return None  # « Tu vends des cordes ? » : il se renseigne.
    said = attempts._last_words(snapshot, npc)
    left = ((snapshot["campaign"].get("director_meta") or {}).get(_PRICED) or {}).get(npc["id"]) or {}
    own = _owned(npc, text)
    what = own["name"] if own else _named(text)
    if not what and not _SERVICE.search(text):
        # « D'accord, voilà dix pièces » : la chose est celle dont on vient de parler.
        own = _owned(npc, said) if _told(snapshot, npc, "") else None
        what = own["name"] if own else str(left.get("what") or "")
    if not what and not _SERVICE.search(text):
        return None
    asked = int(left.get("price") or 0) if left and _same(str(left.get("what") or ""), what) else 0
    asked = asked or _told(snapshot, npc, what)
    offered = sums[-1] if sums else asked
    own = own or _owned(npc, what)
    service = not own and bool(_SERVICE.search(what or text))
    if not offered or not (own or service or asked or sums and buying):
        return None  # Ni prix ni objet connu : que le vendeur réponde d'abord.
    if any(_same(what, i["name"]) for p in snapshot["players"] for i in p.get("inventory") or []) and not (own or buying):
        return None  # C'est un objet du groupe que l'on propose.
    keys = {str(c.get("item") or "").casefold() for node in (snapshot.get("director") or {}).get("nodes") or [] for c in node.get("clues") or [] if isinstance(c, dict)} - {""}
    holder = None if own or service else next((n for n in snapshot.get("npcs") or [] if n["id"] != npc["id"] and _owned(n, what)), None)
    if not (own or service) and any(i["name"].casefold() in keys and _same(i["name"], what) for p in snapshot["players"] for i in p.get("inventory") or []):
        holder = npc  # Le groupe l'a déjà : il ne peut pas la vendre deux fois.
    precious = bool(own) and own["name"].casefold() in keys
    gap = asked / max(1, offered) if asked else 1
    dc = min(20, attempts._social_dc(npc) + (4 if gap >= 3 else 2 if gap >= 2 else 0) + (2 if precious and not asked else 0))
    return attempts.Attempt("achat", "CHA", "Persuasion", dc, f"Acheter à {npc['name']}", npc, what,
                            extra={"price": offered, "asked": asked, "service": service, "absent": bool(holder),
                                   "sure": bool(asked and offered >= asked) or service and not asked})


def settle(engine: Any, campaign_id: str, hero: dict[str, Any], a: attempts.Attempt) -> tuple[list[dict[str, Any]], list[str], str]:
    """Un seul geste : l'or part, l'objet arrive. Ou rien ne bouge, et tout le monde le sait. (jets, faits, consigne)"""
    db = engine.db
    hero, npc = db.get_player(hero["id"]), db.get_npc(a.target["id"]) or a.target
    price, first = int(a.extra["price"]), npc["name"]
    stays = "Aucune pièce ni aucun objet ne change de mains : ne montre pas le contraire."
    if a.extra["absent"]:
        return [], [f"✋ {first} n'a pas cet objet : {a.what}. L'or reste dans la bourse."], f"{first} dit qu'il ne l'a pas. {stays}"
    if price > int(hero["gold"]):
        return [], [f"🪙 Achat refusé. {hero['name']} possède {hero['gold']} pièces sur les {price} demandées."], (
            f"{first} voit que la somme n'y est pas et le dit. {stays}")
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    sales, rolls, facts = meta.setdefault(_PRICED, {}), [], []
    if not a.extra["sure"]:
        roll, fact = engine.execute_skill_check(campaign_id, hero["id"], a.stat, a.skill, a.dc, reason=a.reason)
        rolls, facts = [roll], [fact]
        if not roll.get("success"):
            asked = int(a.extra["asked"])
            more = asked or (0 if int(npc.get("relation") or 0) < 0 else price * 2)
            if more:
                sales[npc["id"]] = {"what": a.what, "price": more}
                db.update_campaign(campaign_id, {"director_meta": meta})
            facts.append(f"🗨️ {first} ne vend pas à ce prix." + (f" Il en veut {more} pièces d'or." if more else ""))
            return rolls, facts, f"{first} refuse à voix haute" + (f" et en veut {more} pièces d'or, pas un autre chiffre. " if more else " et dit pourquoi. ") + stays
    own = _owned(npc, a.what) if a.what else None
    goods = [copy.deepcopy(i) for i in npc.get("inventory") or []]
    bag = copy.deepcopy(hero.get("inventory") or [])
    got = ""
    if own or not a.extra["service"]:
        got = own["name"] if own else a.what[:1].upper() + a.what[1:]
        if own:
            sold = next(i for i in goods if i.get("name") == own["name"])
            sold["quantity"] = int(sold.get("quantity", 1)) - 1
        same = next((i for i in bag if i.get("name") == got), None)
        if same:
            same["quantity"] = int(same.get("quantity", 1)) + 1
        else:
            bag.append({**(own or {"kind": "misc", "description": f"Acheté à {first}."}), "id": new_id("item"), "name": got, "quantity": 1, "equipped": False})
    db.update_npc(npc["id"], {"gold": int(npc.get("gold") or 0) + price, "inventory": [i for i in goods if int(i.get("quantity", 1)) > 0]})
    db.update_player(hero["id"], {"gold": int(hero["gold"]) - price, "inventory": bag})
    if sales.pop(npc["id"], None):
        db.update_campaign(campaign_id, {"director_meta": meta})
    facts.append(f"🪙 {hero['name']} paie {price} pièces d'or à {first}.")
    if got:
        facts.append(f"🎒 {first} remet à {hero['name']} : {got}.")
    return rolls, facts, (f"L'achat est FAIT : {hero['name']} a payé {price} pièces d'or" + (f" et a déjà dans son sac : {got}" if got else "")
                          + f". {first} l'accepte à voix haute, en une phrase, sans autre prix ni condition.")
