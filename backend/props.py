"""Argent, portes et objets : le jeu sait combien, où et dans quelles mains. Le récit ne peut pas dire autre chose.

Chaque phrase est relue avant la voix (`Ledger`), puis ce qui a été raconté est retenu pour les tours suivants (`record`).
Une phrase douteuse mais pas clairement fausse passe.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import attempts, party

# ---------- Argent ----------
_TO_YOU = re.compile(r"\b(?:vous|chacun\w*|par\s+(?:personne|t[êe]te|homme|h[ée]ros)|avance|acompte|r[ée]compense|votre\s+(?:part|paie))\b", re.I)
_ADVANCE = re.compile(r"\b(?:avance|acompte)\b", re.I)
_OWNS = re.compile(r"\b(?:j['’]ai|il\s+me\s+reste|je\s+n['’]ai|ma\s+bourse|sur\s+moi|je\s+poss[èe]de|m['’]a\s+(?:laiss|donn|confi|remis|pay)\w*)\b", re.I)
# « Prenez dix pour la route », « voilà cinq pièces » : celui qui parle donne.
_HERE = re.compile(r"\b(?:prenez|tenez|prends|tiens|voici|voilà)\b[^.!?]{0,15}?\b(?P<n>\d+|" + "|".join(sorted(party._NUMBERS, key=len, reverse=True))
                   + r")\b(?=\s*(?:pi[èe]ces?|[ée]cus?|pour\s+la\s+route|d['’]avance|maintenant|tout\s+de\s+suite|[,.!;]))", re.I)
_OWED = re.compile(r"\b(?:me\s+(?:devez|coûte\w*|payez|donnez)|achet\w*|co[ûu]t\w*|chambre|repas|soupe|bi[èe]re|vend\w*|prix\s+d)", re.I)
_GIVES = re.compile(r"\b(?:donn\w+|vers\w+|tend\w*|remet\w*|gliss\w+|compt\w+|pouss\w+|pos\w+|jett\w+|lanc\w+|sort\w*|lâch\w+)\b", re.I)
_NO = re.compile(r"\b(?:ne|sans|jamais|aucune?|refus\w*|veut|voulai\w*|si|pourrai\w*|promet\w*|promis\w*|r[ée]clam\w*|demand\w*)\b|\bn['’]|\?", re.I)
_PAID = re.compile(r"^🪙 (.+?) verse (\d+) pièces d'or d'avance à (.+?)\.")
_WORDS = {v: k for k, v in reversed(list(party._NUMBERS.items()))}


def _write(value: int, like: str) -> str:
    """En lettres si la phrase l'était : la voix lit mieux."""
    word = str(value) if like.isdigit() else _WORDS.get(value, str(value))
    return word.capitalize() if like[:1].isupper() else word


def _call(name: str) -> str:
    """Le mot qui désigne quelqu'un : « Tobias » pour « Vieux Tobias »."""
    return (party._own_words(name)[:1] or [party._first(name).casefold()])[0]


def _named(name: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(_call(name))}\b", text, re.I))


class _Money:
    def __init__(self, snapshot: dict[str, Any], facts: list[str], heard: str) -> None:
        self.heroes = [p for p in snapshot["players"]]
        self.npcs = {n["id"]: n for n in snapshot.get("present_npcs") or []}
        self.paid = next((m for f in facts if (m := _PAID.match(f))), None)
        self.stingy = any(f.startswith("🗨️") for f in facts)
        self.said = {attempts._count(m) for m in attempts._SUM.finditer(heard or "")}
        deals = (snapshot["campaign"].get("director_meta") or {}).get("deals") or {}
        self.price: dict[str, tuple[int, int]] = {}
        for nid, npc in self.npcs.items():
            deal, offer = deals.get(nid) or {}, attempts._SUM.search(npc.get("knows") or "")
            amount = int(deal.get("amount") or 0) or (attempts._count(offer) if offer else 0)
            if amount:
                self.price[nid] = (amount, int(deal.get("paid") or 0))

    def speech(self, npc_id: str, sentence: str) -> str:
        """« Je vous donne cent écus » alors que le prix convenu est de vingt."""
        npc = self.npcs.get(npc_id)
        if not npc or _OWED.search(sentence):
            return sentence
        amount, paid = self.price.get(npc_id, (0, 0))
        gold, team = int(npc.get("gold") or 0), max(1, len(self.heroes))
        fine = {1, amount, paid, gold, amount - paid, amount * team, amount * team - paid} | self.said

        def true(m: re.Match[str]) -> str:
            n = attempts._count(m)
            if n in fine:
                return m[0]
            right = 0
            if _OWNS.search(sentence) and gold and n > gold:
                right = gold
            elif amount and _TO_YOU.search(sentence):
                right = paid if paid and _ADVANCE.search(sentence) else amount
            return m[0].replace(m["n"], _write(right, m["n"]), 1) if right > 1 else m[0]

        return attempts._SUM.sub(true, sentence)

    def handed(self, sentence: str) -> tuple[dict[str, Any], dict[str, Any], re.Match[str]] | None:
        """(PNJ, héros, somme) : ce PNJ remet des pièces à ce héros, dans le récit."""
        m, gives = attempts._SUM.search(sentence), _GIVES.search(sentence)
        if not m or not gives or _NO.search(sentence):
            return None
        giver = next((n for n in self.npcs.values() if _named(n["name"], sentence[:gives.start()])), None)
        heroes = [p for p in self.heroes if _named(p["name"], sentence[gives.end():])]
        return (giver, heroes[0], m) if giver and len(heroes) == 1 and attempts._count(m) > 1 else None

    def offered(self, npc_id: str, sentence: str) -> int:
        """Pièces que ce PNJ donne en parlant, dans la limite de sa bourse."""
        npc, m = self.npcs.get(npc_id), _HERE.search(sentence)
        if not npc or not m or self.stingy or "?" in sentence or not (npc_id in self.price or attempts._SUM.search(sentence)):
            return 0
        n = attempts._count(m)
        return min(n, int(npc.get("gold") or 0)) if n > 1 else 0

    def story(self, sentence: str) -> str:
        """Des pièces ne changent de mains que si la bourse les contient. '' : rien n'a été versé."""
        found = self.handed(sentence)
        if not found:
            return sentence
        giver, _, m = found
        n, gold = attempts._count(m), int(giver.get("gold") or 0)
        if self.paid:
            right = int(self.paid[2]) if party._first(self.paid[1]) == party._first(giver["name"]) else n
        elif self.stingy or not gold:
            return ""
        else:
            right = min(n, gold)
        return sentence if right == n else sentence[:m.start("n")] + _write(right, m["n"]) + sentence[m.end("n"):]


# ---------- Portes ----------
_DOOR = re.compile(r"\b(?:la|sa)\s+porte\b(?!\s+(?:de|du|des|d['’])\b(?!\s+(?:la\s+)?(?:chambre|pi[èe]ce)))", re.I)
_CLOSES = re.compile(r"\b(?:re)?(?:ferm(?:e|ent)|claqu(?:e|ent|ait)|verrouill(?:e|ent))\b|\breferm(?:ant|ait)\b", re.I)
_OPENS = re.compile(r"\b(?:r?ouvr(?:e|ent)|entrouvr\w+|entreb[âa]ill\w+|pouss(?:e|ent)|enfonc(?:e|ent)|d[ée]fonc(?:e|ent)|d[ée]verrouill(?:e|ent)|c[èe]de(?:nt)?)\b", re.I)
_UNSURE = re.compile(r"\b(?:ne|sans|jamais|si|pourrai\w*|veut|avant\s+(?:de|que)|comme|autre|presque|mal)\b|\bn['’]|\?", re.I)


def _door(text: str) -> str:
    """'fermée', 'ouverte' ou '' : ce que cette phrase fait à la porte."""
    state = ""
    for clause in re.split(r"[,;]|\s(?:et|puis)\s", text):
        if _DOOR.search(clause) and not _UNSURE.search(clause):
            state = "fermée" if _CLOSES.search(clause) else "ouverte" if _OPENS.search(clause) else state
    return state


def _without_door(sentence: str) -> str:
    """La phrase sans son morceau sur la porte, ou '' s'il ne reste rien de solide."""
    parts = re.split(r"(\s*[,;]\s*(?:et\s+)?|\s(?:et|puis)\s)", sentence)
    kept = [i for i in range(0, len(parts), 2) if _door(parts[i]) != "fermée"]
    if kept and kept[0] == 0:  # Le début est bon : on ôte seulement le morceau sur la porte.
        return re.sub(r"[\s,;]*$", "", "".join((parts[i - 1] if i else "") + parts[i] for i in kept)).rstrip(".!") + sentence[-1]
    if kept != list(range(2, len(parts), 2)) or len(" ".join(parts[2:]).split()) < 6 or not re.match(
            r"(?:l['’]|(?:la|le|les|un|une|sa|son|ses)\s|[A-ZÀ-Ý])", parts[2]):
        return ""
    rest = "".join(parts[2:]).strip()
    return rest[0].upper() + rest[1:]


# ---------- Objets ----------
_THINGS = (r"cl(?:é|ef)s?|livres?|registres?|grimoires?|carnets?|lettres?|parchemins?|bourses?|sangles?|dagues?|couteaux?|marteaux?|[ée]p[ée]es?|"
           r"haches?|b[âa]tons?|torches?|lanternes?|lampes?|bougies?|verres?|chopes?|plateaux?|m[ée]daillons?|anneaux?|fioles?|cartes?")
_THING = re.compile(rf"\b(?P<det>l['’]|(?:un|une|la|le|les|sa|son|ses|cette|ce|des)\s+)(?P<adj>(?:\w+\s+)?)(?P<noun>{_THINGS})\b(?P<more>\s+(?:de|en|à)\s+(?!(?:sa|son|ses|la|le|les|une?|cette|ce)\b)\w+)?", re.I)
_UNIQUE = re.compile(r"^(?:cl(?:é|ef)|livre|registre|grimoire|carnet|lettre|parchemin|sangle|m[ée]daillon|carte)", re.I)
_HOLDS = re.compile(r"\b(?:sor(?:t|tent)|pren(?:d|nent)|repren(?:d|nent)|saisi(?:t|ssent)|tien(?:t|nent)|brandi(?:t|ssent)|serre|ramasse|attrape|l[èe]ve|"
                    r"r[ée]cup[èe]re|arrache|empoigne|garde|tourne|d[ée]croche)\b", re.I)
_PUTS = re.compile(r"\b(?:re)?(?:pose|range|remet|d[ée]pose|l[âa]che|laisse|jette|glisse|cache|plante|accroche)\b", re.I)
_HANDS = re.compile(r"\b(?:tend|donne|remet|rend|passe|confie|glisse)\b", re.I)
_SPOT = re.compile(r"\b(?:sur|dans|sous|contre|derri[èe]re|devant|pr[èe]s\s+d[eu]|[àa]\s+c[ôo]t[ée]\s+d[eu]|au\s+(?:sol|clou|mur))\b(?:(?!\s(?:et|avec|—)\s)[^,.;!?]){0,40}", re.I)
_TAKES = re.compile(r"\b(?:repren\w+|arrach\w+|r[ée]cup[èe]r\w+|s['’]empar\w+|confisqu\w+|subtilis\w+|d[ée]rob\w+)\b|"
                    r"\b(?:pren(?:d|nent)|saisi(?:t|ssent)|retire\w*|tire)\b(?=[^.!?]*\b(?:des?\s+mains?|du\s+sac|de\s+la\s+ceinture)\b)", re.I)
_LETS_GO = re.compile(r"\b(?:donn|tend|rend|remet|confi|vend|jet|offr|pr[êe]t|l[âa]ch|pos|laiss)\w*", re.I)
_KEEP = 8


def _noun(name: str) -> str:
    """« Lettre déchirée » : lettre. Le mot qui permet de reconnaître l'objet dans une phrase."""
    return next((w.casefold().rstrip("sx") for w in re.findall(r"[^\W\d_]{3,}", name)), "")


def _same(noun: str, other: str) -> bool:
    return noun.casefold().rstrip("sxf") == other.casefold().rstrip("sxf")


def _read(sentence: str, people: dict[str, str]) -> list[dict[str, str]]:
    """Où se trouvent les objets après cette phrase. `people` : prénom → nom de ceux qui sont là."""
    if "?" in sentence:
        return []
    low, seen = sentence.casefold(), []
    names = sorted((m.start(), n) for w, n in people.items() if (m := re.search(rf"\b{re.escape(w)}\b", low)))
    for m in _THING.finditer(sentence):
        verbs = [(v.start(), kind) for kind, p in (("main", _HOLDS), ("pose", _PUTS), ("don", _HANDS)) for v in p.finditer(sentence[:m.start()])]
        actor = next((n for at, n in reversed(names) if at < m.start()), "")
        thing = {"noun": m["noun"].casefold(), "name": f"{m['noun']}{m['more'] or ''}".casefold()}
        rest = sentence[m.end():]
        if lies := re.match(r"\s+(?:toujours\s+)?(?:pos[ée]|accroch[ée]|plant[ée]|cach[ée])\w*\s+(?P<spot>" + _SPOT.pattern + ")", rest, re.I):
            seen.append({**thing, "who": "", "where": " ".join(lies["spot"].split())})
            continue
        if re.search(r"\b(?:ne|sans|comme|si|refuse|cherche|vers|regarde)\b|\bn['’]", re.split(r"[,;]|\bet\b", sentence[:m.start()])[-1], re.I):
            continue
        if held := re.match(r"(?:\s+\w+)?\s+(?:entre\s+(?:ses|les)\s+doigts|[àa]\s+la\s+main|(?:dans|au)\s+(?:sa|la|son|le|ses)?\s*(?:main|poing|creux))", rest, re.I):
            if names:
                seen.append({**thing, "who": names[0][1], "where": ""})
            continue
        if not verbs or not actor or m.start() - max(verbs)[0] > 45:
            continue
        kinds = {k for at, k in verbs if at == max(verbs)[0]}
        given = next((n for at, n in names if at >= m.end() and n != actor and re.search(r"\b(?:à|dans\s+la\s+main\s+de|vers)\s*$", sentence[:at], re.I)), "")
        spot = _SPOT.search(rest)
        if "don" in kinds and given:
            seen.append({**thing, "who": given, "where": ""})
        elif "pose" in kinds and spot:
            seen.append({**thing, "who": "", "where": " ".join(spot[0].split())})
        elif "main" in kinds:
            seen.append({**thing, "who": actor, "where": ""})
    return seen


def _people(snapshot: dict[str, Any]) -> dict[str, str]:
    return {_call(p["name"]).casefold(): p["name"] for p in [*snapshot["players"], *(snapshot.get("present_npcs") or [])]}


def _put(things: list[dict[str, Any]], new: dict[str, Any]) -> None:
    things[:] = [t for t in things if not (_same(t["noun"], new["noun"]) and (_UNIQUE.search(new["noun"]) or t["who"] == new["who"] or not t["who"]))]
    things.append(new)


def _around(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Objets encore à portée : posés ici, ou tenus par quelqu'un d'ici."""
    camp = snapshot["campaign"]
    here, folk = camp.get("current_location_id", ""), set(_people(snapshot).values())
    return [t for t in (camp.get("director_meta") or {}).get("props") or [] if (t["who"] in folk if t["who"] else t["loc"] == here)]


class Ledger:
    """Relit chaque phrase d'un tour : montants, porte, objets."""

    def __init__(self, snapshot: dict[str, Any], facts: list[str], heard: str) -> None:
        camp = snapshot["campaign"]
        self.money = _Money(snapshot, facts, heard)
        self.heard = heard or ""
        self.door = ((camp.get("director_meta") or {}).get("doors") or {}).get(camp.get("current_location_id", ""), "")
        self.asked = bool(re.search(r"\bportes?\b", self.heard, re.I))
        self.people, self.things = _people(snapshot), copy.deepcopy(_around(snapshot))
        self.npcs = [n["name"] for n in snapshot.get("present_npcs") or []]
        self.owned = [(p["name"], i["name"], _noun(i["name"])) for p in snapshot["players"] for i in p.get("inventory") or []
                      if _noun(i["name"]) and not any(_noun(i["name"]) in f.casefold() for f in facts if f.startswith("🎒") and "perd" in f)]

    def fix(self, sentence: str, npc_id: str = "") -> str:
        """La phrase, sa version juste, ou '' s'il faut la taire."""
        if npc_id:
            return self.money.speech(npc_id, sentence)
        sentence = self.money.story(sentence)
        if sentence and self.door == "fermée" and not self.asked and _door(sentence) == "fermée":
            return _without_door(sentence)
        return sentence

    def fault(self, sentence: str) -> str:
        """Pourquoi cette phrase du récit est fausse, ou ''."""
        takes = _TAKES.search(sentence)
        if takes and not re.search(r"\b(?:ne|sans|tente|essaie|veut|faillit)\b|\bn['’]", sentence, re.I) and any(_named(n, sentence[:takes.start()]) for n in self.npcs):
            for owner, item, noun in self.owned:
                if re.search(rf"\b{re.escape(noun)}s?\b", sentence[takes.end():], re.I) and not (
                        re.search(rf"\b{re.escape(noun)}", self.heard, re.I) and _LETS_GO.search(self.heard)):
                    return f"{item} appartient à {owner} et reste dans son sac, personne ne le lui prend sans jet"
        for new in _read(sentence, self.people):
            old = next((t for t in self.things if _same(t["noun"], new["noun"])), None)
            if (old and old["who"] and new["who"] and old["who"] != new["who"] and _UNIQUE.search(new["noun"])
                    and not _named(old["who"], sentence) and new["noun"] not in self.heard.casefold()):
                return f"{old['name']} est dans les mains de {old['who']}, pas de {new['who']}"
        return ""

    def hear(self, sentence: str) -> None:
        """La phrase est publiée : elle devient vraie pour la suite du tour."""
        self.door = _door(sentence) or self.door
        for new in _read(sentence, self.people):
            _put(self.things, new)


def _pay(db: Any, npc_id: str, hero_id: str, amount: int) -> str:
    npc, hero = db.get_npc(npc_id), db.get_player(hero_id)
    db.update_npc(npc_id, {"gold": int(npc["gold"]) - amount})
    db.update_player(hero_id, {"gold": int(hero["gold"]) + amount})
    return f"🪙 {npc['name']} remet {amount} pièces d'or à {hero['name']}."


def record(engine: Any, campaign_id: str, before: dict[str, Any], heard: str, messages: list[dict[str, Any]], facts: list[str],
           *, actor: str = "", paid: bool = False) -> list[str]:
    """Après le tour : porte et objets retenus, et les pièces remises dans le récit passent vraiment d'une bourse à l'autre."""
    db = engine.db
    camp = db.get_campaign(campaign_id) or {}
    here = camp.get("current_location_id", "")
    snapshot = engine.get_snapshot(campaign_id)
    meta = copy.deepcopy(camp.get("director_meta") or {})
    book = Ledger(snapshot, [], heard)
    if before["campaign"].get("current_location_id") != here:
        book.door = ""  # On vient de passer : la porte est comme on l'a franchie.
    money, told = _Money(before, facts, heard), []
    book.door = _door(heard) if _door(heard) and not re.search(r"\?", heard) else book.door
    if not paid and not money.paid:
        for m in messages:
            sum_ = money.offered(m.get("speaker_id") or "", m.get("text") or "") if m.get("role") == "npc" else 0
            hero = next((p for p in before["players"] if p["id"] == actor), None)
            if sum_ > 1 and hero:
                told.append(_pay(db, m["speaker_id"], actor, sum_))
                paid = True
    for m in messages:
        if m.get("role") != "narrator":
            continue
        for sentence in re.split(r"(?<=[.!?…])\s+", m.get("text") or ""):
            book.hear(sentence)
            found = None if paid or money.paid else money.handed(sentence)
            giver = found and db.get_npc(found[0]["id"])
            if giver and (sum_ := min(attempts._count(found[2]), int(giver.get("gold") or 0))) > 1:
                told.append(_pay(db, giver["id"], found[1]["id"], sum_))
                paid = True
    meta.setdefault("doors", {})[here] = book.door
    held = [t for t in meta.get("props") or [] if t not in _around(snapshot)]
    meta["props"] = (held + [{**t, "loc": t.get("loc") or here} for t in book.things])[-_KEEP:]
    db.update_campaign(campaign_id, {"director_meta": meta})
    return told


def prompt(snapshot: dict[str, Any]) -> str:
    """Rappel au MJ : la porte et les objets sont comme on les a laissés."""
    camp = snapshot["campaign"]
    door = ((camp.get("director_meta") or {}).get("doors") or {}).get(camp.get("current_location_id", ""), "")
    lines = [f"la porte est {door}"] if door else []
    lines += [f"{t['name']} : " + (f"dans les mains de {t['who']}" if t["who"] else t["where"]) for t in _around(snapshot)]
    return ("\nPORTE ET OBJETS EN CE MOMENT : " + " ; ".join(lines) + ". Rien ne bouge seul : pour changer cela, quelqu'un doit le faire dans ton récit."
            if lines else "")


def found(note: str) -> str:
    """« Elle a trouvé dans sa chambre une lettre déchirée et l'a remise » : « Lettre déchirée »."""
    m = re.search(r"\b(?:trouv|vu|cach|laiss|pos)\w*\b.*?\bune?\s+(?P<thing>(?!chambre|pi[èe]ce)[^,.;:]+?)(?=\s+(?:et|qui|que|dans|sous|sur|derri[èe]re|pour)\b|[,.;:]|$)", note, re.I)
    words = (m["thing"].split() if m else [])[:7]
    return " ".join(words)[:1].upper() + " ".join(words)[1:] if words else ""
