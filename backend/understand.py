"""Comprendre avant de décider : le modèle traduit la phrase du joueur en fiche, le moteur tranche ensuite.

Le modèle ne décide de rien ici. Il choisit des actions dans une liste fermée et des cibles parmi les personnes
réellement présentes : la grammaire de llama-server interdit toute autre réponse. La fiche devient une phrase simple
et sans ambiguïté (« J'attaque Marthe. »), que les règles du jeu lisent à coup sûr. La phrase d'origine reste celle
qui est affichée, racontée et entendue par les PNJ.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import attempts, combat_intent, srd, talking
from .llama_service import llama_service

logger = logging.getLogger("chroniques.understand")

NOBODY = "personne"
NOWHERE = "aucun de ces lieux"
SPEECH = ("parler", "marchander", "convaincre", "mentir", "charmer", "menacer", "insulter")
# Ce que chaque action veut dire, dans les mots d'un joueur.
ACTIONS = {
    "parler": "poser une question, répondre, saluer, demander un avis ou un service, raconter, accuser. C'est le cas ordinaire dès qu'on parle à quelqu'un",
    "marchander": "réclamer plus d'argent, un rabais, un crédit ou une avance, proposer un prix",
    "convaincre": "pousser quelqu'un qui n'en a pas envie à faire quelque chose de précis",
    "mentir": "dire une chose fausse à quelqu'un, se faire passer pour un autre, rejeter la faute sur un innocent",
    "charmer": "séduire, draguer",
    "menacer": "promettre du mal si la personne ne cède pas, pointer une arme pour faire peur",
    "insulter": "injurier quelqu'un",
    "frapper": "donner un coup, tirer, attaquer, blesser, tuer, avec ou sans arme. « objet » = l'arme, ou « poing » pour un coup à mains nues. « personne » = celui qui reçoit le coup ; un animal ou une chose va dans « objet » et personne n'est visé",
    "maîtriser": "saisir, ceinturer, immobiliser, ligoter, prendre en otage",
    "relâcher": "libérer quelqu'un que l'on tient",
    "lancer un sort": "utiliser sa magie. « objet » = le nom exact du sort dans la liste",
    "voler": "prendre en cachette ce qui appartient à quelqu'un. « objet » = ce qui est visé",
    "fouiller": "chercher activement un objet, un indice ou un passage. « objet » = l'endroit fouillé",
    "dépouiller": "prendre les affaires d'un mort ou d'un prisonnier",
    "guetter": "écouter à une porte, tendre l'oreille, suivre des traces, repérer des pièges. « objet » = ce qui est guetté",
    "jauger": "deviner si quelqu'un ment ou cache quelque chose, d'après son visage ou sa voix",
    "se cacher": "se faufiler, passer sans bruit, se dissimuler",
    "crocheter": "ouvrir une serrure avec des outils. « objet » = la porte, le coffre, la cage",
    "forcer": "enfoncer ou arracher une porte, un coffre, une grille qui résiste. « objet » = laquelle. Ouvrir une porte pour passer, c'est aller",
    "grimper": "escalader, sauter de haut ou par-dessus",
    "se jeter à l'eau": "plonger, nager",
    "casser": "briser du mobilier ou un décor. « objet » = quoi",
    "incendier": "mettre le feu. « objet » = à quoi",
    "éteindre": "éteindre un feu",
    "donner": "remettre un objet ou de l'argent. « objet » = quoi, « somme » = combien de pièces",
    "acheter": "payer, commander à boire ou à manger, acheter. « objet » = quoi",
    "prendre": "ramasser un objet posé là. « objet » = quoi",
    "boire une potion": "se soigner soi-même avec une potion",
    "soigner": "soigner quelqu'un d'autre",
    "aller": "quitter ce lieu pour un autre, partir, entrer quelque part, suivre une piste jusqu'à un lieu. « lieu » = le lieu de la liste, ou « objet » = l'endroit s'il n'y est pas. S'approcher de quelqu'un qui est déjà ici n'est PAS aller : c'est lui parler",
    "revenir": "ressortir de la pièce où l'on s'est isolé, redescendre, rejoindre les autres",
    "fuir": "quitter un combat en courant",
    "se rendre": "se livrer, déposer les armes devant l'ennemi ou la garde",
    "cesser": "arrêter de se battre, se calmer, ranger son arme, s'excuser après une bagarre",
    "se défendre": "parer, se mettre à couvert ou attendre pendant un combat",
    "impossible": "un pouvoir que personne n'a : se téléporter, voler dans les airs, remonter le temps",
    "autre": "tout le reste : regarder, s'asseoir, dormir, rire, allumer une torche, réfléchir, parler sans viser personne",
}
_FEW = """EXEMPLES (noms inventés)
« Je lui en colle une » après une dispute avec Paul → {"sens":"il frappe Paul","actions":[{"action":"frapper","personne":"Paul","objet":"poing","lieu":"aucun de ces lieux","somme":0}]}
« Et toi, t'as rien vu ? » alors que Jeanne vient de parler → {"sens":"il demande à Jeanne ce qu'elle a vu","actions":[{"action":"parler","personne":"Jeanne","objet":"","lieu":"aucun de ces lieux","somme":0}]}
« Trente pièces et c'est réglé » → {"sens":"il réclame trente pièces à Paul","actions":[{"action":"marchander","personne":"Paul","objet":"","lieu":"aucun de ces lieux","somme":30}]}
« J'essaie de lui faire les poches » → {"sens":"il vole la bourse de Paul","actions":[{"action":"voler","personne":"Paul","objet":"sa bourse","lieu":"aucun de ces lieux","somme":0}]}
« Je pousse la table contre la porte et je lui dis de tout avouer ou je cogne » → {"sens":"il bloque la porte et menace Paul","actions":[{"action":"autre","personne":"personne","objet":"la table","lieu":"aucun de ces lieux","somme":0},{"action":"menacer","personne":"Paul","objet":"","lieu":"aucun de ces lieux","somme":0}]}
« Je shoote dans le chien de Paul » → {"sens":"il donne un coup de pied au chien de Paul","actions":[{"action":"frapper","personne":"personne","objet":"le chien de Paul","lieu":"aucun de ces lieux","somme":0}]}
« Je file voir Jeanne, elle me plaît » alors que Jeanne est ici → {"sens":"il aborde Jeanne","actions":[{"action":"parler","personne":"Jeanne","objet":"","lieu":"aucun de ces lieux","somme":0}]}
« On met les voiles, cap sur le moulin » → {"sens":"le groupe part au moulin","actions":[{"action":"aller","personne":"personne","objet":"le moulin","lieu":"Vieux moulin","somme":0}]}"""
SYSTEM = (
    "Tu lis la phrase d'un joueur de jeu de rôle et tu la traduis en fiche. Tu ne racontes rien, tu ne juges pas si ça réussit. "
    "Écris d'abord « sens » : ce que le héros fait, à qui, en douze mots au plus. Puis une action, ou deux si la phrase en contient "
    "vraiment deux. Remplace « il », « elle », « lui », « toi », « vous » par la bonne personne : d'abord celle qui vient de parler ou de subir la "
    "dernière action. Une action que le joueur refuse, imagine, évoque ou pose en question (« on y va ou pas ? ») n'est PAS faite : c'est « parler ». Mais « on part », « on l'attache », « allons-y » : le groupe le FAIT, "
    "ce n'est pas une proposition. Une plaisanterie "
    "ou une expression ne se prend pas au mot. La phrase vient d'une dictée : un nom mal écrit désigne la personne qui lui ressemble. "
    "« personne » = la personne visée, ou « personne » si nul n'est visé.\nACTIONS\n"
    + "\n".join(f"- {name} : {what}" for name, what in ACTIONS.items()) + "\n" + _FEW)


@dataclass
class Act:
    kind: str
    who: dict[str, Any] | None = None
    what: str = ""
    place: str = ""
    amount: int = 0


@dataclass
class Meaning:
    """La fiche. `text` : la phrase que lisent les règles ; vide, elles lisent celle du joueur."""

    sense: str = ""
    acts: list[Act] = field(default_factory=list)
    text: str = ""
    asks: bool = False  # Une question lancée à la table ou au MJ, sans personnage pour y répondre.
    to: dict[str, Any] | None = None  # Le PNJ présent à qui l'on parle, sans rien faire d'autre.
    listener: dict[str, Any] | None = None  # Le PNJ présent à qui l'on parle tout en agissant.
    seconds: float = 0.0


def _people(snapshot: dict[str, Any], hero: dict[str, Any]) -> list[dict[str, Any]]:
    """Tous ceux que la phrase peut viser : présents, adversaires, autres héros, puis connus mais absents."""
    seen, out = {hero["name"]}, []
    foes = [c for c in (snapshot.get("combat") or {}).get("combatants") or [] if c["kind"] == "enemy"]
    away = [n for n in snapshot.get("npcs") or [] if n.get("met_by_party") and n.get("is_alive", True)]
    for person in [*(snapshot.get("present_npcs") or []), *foes, *snapshot["players"], *away]:
        if person["name"] not in seen:
            seen.add(person["name"])
            out.append(person)
    return out


def _places(snapshot: dict[str, Any]) -> list[str]:
    here = snapshot.get("current_location") or {}
    near = here.get("connections") or []
    heard = " ".join(m["text"] for m in (snapshot.get("messages") or [])[-12:]).casefold()
    # Un passage jamais vu n'est proposé que si le récit l'a déjà nommé : sinon le modèle choisirait à la place du joueur.
    return [l["name"] for l in snapshot["locations"] if l["id"] != here.get("id") and (
        l.get("discovered") or l["id"] in near and l["name"].casefold() in heard)]


def schema(people: list[str], places: list[str]) -> dict[str, Any]:
    act = {"type": "object", "additionalProperties": False, "required": ["action", "personne", "objet", "lieu", "somme"], "properties": {
        "action": {"enum": list(ACTIONS)}, "personne": {"enum": [*people, NOBODY]}, "objet": {"type": "string", "maxLength": 60},
        "lieu": {"enum": [NOWHERE, *places]}, "somme": {"type": "integer", "minimum": 0, "maximum": 9999}}}
    return {"type": "object", "additionalProperties": False, "required": ["sens", "actions"], "properties": {
        "sens": {"type": "string", "maxLength": 110}, "actions": {"type": "array", "minItems": 1, "maxItems": 2, "items": act}}}


def scene(snapshot: dict[str, Any], hero: dict[str, Any], text: str) -> str:
    """Le strict nécessaire pour savoir de qui et de quoi l'on parle."""
    here = snapshot.get("current_location") or {}
    combat = snapshot.get("combat") or {}
    down = [c["name"] for c in combat.get("combatants") or [] if c["kind"] == "enemy" and not (c.get("alive", True) and int(c["hp"]) > 0)]
    lines = [f"LIEU : {here.get('name', '')}. Autres lieux : {' ; '.join(_places(snapshot)) or 'aucun'}.",
             "PNJ ICI : " + (" ; ".join(f"{n['name']} ({n.get('title') or n.get('role', '')})" for n in snapshot.get("present_npcs") or []) or "aucun")]
    if combat.get("active"):
        lines.append("COMBAT EN COURS contre : " + ", ".join(c["name"] for c in combat["combatants"] if c["kind"] == "enemy" and c["name"] not in down))
    if down:
        lines.append(f"À terre : {', '.join(down)}")
    lines.append(f"HÉROS QUI PARLE : {hero['name']}. Ses compagnons : {', '.join(p['name'] for p in snapshot['players'] if p['id'] != hero['id']) or 'aucun'}.")
    lines.append(f"Il porte : {', '.join(str(i.get('name')) for i in hero.get('inventory') or []) or 'rien'}.")
    spells = [srd.POWERS[p]["name"] for p in srd.known(srd.build_of(hero))]
    if spells:
        lines.append(f"Ses sorts : {', '.join(spells)}.")
    last = [f"{m.get('speaker_name') or 'MJ'} : {m['text'][-260:]}" for m in (snapshot.get("messages") or [])[-5:]]
    lines.append("DERNIERS ÉCHANGES\n" + ("\n".join(last) or "(début)"))
    facing, mate = attempts.facing(snapshot), talking.partner(snapshot, hero.get("id", ""))
    if mate:
        lines.append(f"{hero['name']} EST EN CONVERSATION AVEC {mate['name']} : « tu », « toi », « vous », « lui » désignent {mate['name']}, "
                     "sauf si la phrase nomme quelqu'un d'autre")
    elif facing:
        lines.append(f"Dernier PNJ à avoir parlé : {facing['name']}")
    return "\n".join(lines) + f"\nPHRASE DE {hero['name']} : « {text} »"


def _clean(thing: str) -> str:
    return re.sub(r"[«»\"\n]", " ", thing or "").strip(" .,;:!?")


def _the(thing: str) -> str:
    """« coffre » → « le coffre » : une règle attend un article devant l'objet."""
    if not thing or re.match(r"(?:le|la|les|un|une|des|son|sa|ses|mon|ma|mes|ce|cet|cette|du|de)\b|[ld]['’]", thing, re.I):
        return thing
    return ("l'" if thing[0].casefold() in "aeiouyéèêh" else "le ") + thing


def _phrase(act: Act, hero: dict[str, Any], snapshot: dict[str, Any], text: str) -> str:
    """La phrase simple que les règles du jeu savent lire. '' : la phrase du joueur leur convient mieux."""
    who = act.who["name"] if act.who else ""
    what = _clean(act.what)
    fighting = bool((snapshot.get("combat") or {}).get("active"))
    if act.kind == "frapper":
        weapon = combat_intent.weapon_named(f"{what} {text}", hero.get("inventory") or [])
        # « Je frappe Roque » : le modèle répond parfois « poing » sans qu'on l'ait dit. Le héros se bat alors avec son arme.
        fist = re.compile(r"poing|pied|t[êe]te|gifle|coude|genou", re.I)
        plain = re.search(r"\b(?:attaqu|frapp|cogn|charg|bless|tu(?:e|er)\b|bondi)\w*", text, re.I) and not fist.search(text)
        bare = combat_intent.improvised(text) or fist.search(what) and not plain
        tail = f" avec {weapon}" if weapon else " d'un coup de poing" if bare else ""
        foes = [c for c in (snapshot.get("combat") or {}).get("combatants") or [] if c["kind"] == "enemy"]
        if not who and combat_intent._best(text, foes):
            return ""  # La fiche a perdu la cible que le joueur a pourtant nommée.
        return f"J'attaque {who}{tail}." if who else f"J'attaque le plus proche{tail}." if fighting else ""
    if act.kind == "maîtriser":
        return f"J'attrape {who} et je l'immobilise." if who else ""
    if act.kind == "relâcher":
        return f"Je relâche {who}." if who else ""
    if act.kind == "lancer un sort":
        names = {srd.POWERS[p]["name"].casefold(): srd.POWERS[p]["name"] for p in srd.known(srd.build_of(hero))}
        spell = names.get(what.casefold())
        return f"Je lance {spell}" + (f" sur {who}." if who else ".") if spell else ""
    if act.kind == "voler":
        return f"Je vole {_the(what) or 'la bourse'}" + (f" à {who}." if who else ".")
    if act.kind == "fouiller":
        return f"Je fouille {_the(what) or 'la pièce'}" + (f" de {who}." if who and who.split()[0].casefold() not in what.casefold() else ".")
    if act.kind == "dépouiller":
        return f"Je fouille {who} et je prends tout." if who else ""
    if act.kind == "guetter":
        if re.search(r"\b(?:perception|regard|observ|scrut|voir|yeux)\w*", text, re.I) and not re.search(r"pi[èe]ge|trace|empreinte", text, re.I):
            return "Je regarde pour voir si quelque chose est caché ici."
        if re.search(r"pi[èe]ge", f"{what} {text}", re.I):
            return "Je vérifie s'il y a des pièges."
        if re.search(r"trace|empreinte|roue|piste", f"{what} {text}", re.I):
            return "Je suis les traces."
        return "J'écoute à la porte." if re.search(r"porte|cloison|mur", f"{what} {text}", re.I) else "Je tends l'oreille."
    if act.kind == "jauger":
        return f"Je jauge {who}." if who else ""
    if act.kind == "se cacher":
        return "Je me cache sans faire de bruit."
    if act.kind == "crocheter":
        return f"Je crochète {_the(what) or 'la serrure'}."
    if act.kind == "forcer":
        pushed = re.search(r"\b(?:forc|d[ée]fonc|enfonc|arrach|fracass|[ée]paule|pied|b[ée]lier|cass|bris)", text, re.I)
        return f"Je force {_the(what)}." if pushed and re.search(attempts._LOCK, what, re.I) else ""
    if act.kind == "grimper":
        return "Je grimpe."
    if act.kind == "se jeter à l'eau":
        return "Je plonge dans l'eau."
    if act.kind == "casser":
        return f"Je casse {_the(what)}." if what else ""
    if act.kind == "incendier":
        return f"Je mets le feu à {_the(what) or 'la salle'}."
    if act.kind == "éteindre":
        return "J'éteins le feu."
    if act.kind == "donner":
        if not act.amount and re.search(r"\b(?:argent|or|bourse|pi[èe]ces?|sous|[ée]cus?)\b", what, re.I):
            return ""  # « tout mon argent » : les mots du joueur disent la somme, pas la fiche.
        gift = f"{act.amount} pièces d'or" if act.amount else _the(what)
        return f"Je donne {gift} à {who}." if who and gift else ""
    if act.kind == "boire une potion":
        return "Je bois une potion."
    if act.kind == "soigner":
        return f"Je soigne {who}." if who else ""
    if act.kind == "aller":
        away = who and act.who["id"] not in {n["id"] for n in [*(snapshot.get("present_npcs") or []), *snapshot["players"]]}
        return f"On va à {act.place}." if act.place else f"On va chercher {who}." if away else ""
    if act.kind == "revenir":
        return "On ressort de la pièce, on retourne dans la salle."
    if act.kind == "fuir":
        return "Je m'enfuis."
    if act.kind == "se rendre":
        if re.search(r"\brend(?:s[- ]toi|ez[- ]vous)\b", text, re.I):
            return ""  # « Rends-toi ! » s'adresse à l'ennemi : le héros, lui, garde ses armes.
        return "On se rend, on pose les armes." if re.search(r"\b(?:on|nous)\b", text, re.I) else "Je me rends."
    if act.kind == "cesser":
        return "On arrête le combat, on se calme." if fighting else ""
    if act.kind == "se défendre":
        return "Je me défends."
    if act.kind == "marchander" and who:
        sum_ = f" {act.amount} pièces d'or" + (" chacun" if attempts._EACH.search(text) else "") if act.amount else ""
        if attempts._ADVANCE.search(f"{what} {text}"):
            return f"Je réclame une avance{' de' + sum_ if sum_ else ''} à {who}."
        if attempts._CHEAPER.search(f"{what} {text}") or re.search(r"cr[ée]dit|rabais", f"{what} {text}", re.I):
            return f"Je réclame un rabais{' :' + sum_ if sum_ else ''} à {who}."
        return f"Je réclame{sum_ or ' davantage de pièces'} à {who}."
    if act.kind == "convaincre":
        return f"J'essaie de convaincre {who}." if who else ""
    if act.kind == "mentir":
        return f"Je mens à {who}." if who else ""
    if act.kind == "charmer":
        return f"Je séduis {who}." if who else ""
    if act.kind == "menacer":
        return f"Je menace {who}." if who else ""
    if act.kind == "insulter":
        return f"{who}, je l'insulte." if who else ""
    return ""


def called_out(snapshot: dict[str, Any], text: str) -> dict[str, Any] | None:
    """« Ça veut dire quoi, Oda ? » : le nom lancé dans la phrase dit à qui l'on parle, sans qu'il faille deviner."""
    found = []
    for n in snapshot.get("present_npcs") or []:
        first = _first(n)
        m = re.search(rf"(?P<before>\S*)\s*\b{re.escape(first)}\s*(?=[,?!:]|\.?\s*$)", text or "", re.I)
        if m and not re.fullmatch(r"(?:de|d['’]|du|à|au|avec|pour|chez|sur|et|ou|que|qu['’]|voir|vers|contre|par|sans|entre|comme|est|vieux|l['’]|\w+(?:e|es|ons|ez|er|ent))",
                                  m["before"].rstrip(), re.I):
            found.append(n)
    return found[0] if len(found) == 1 else None


def read(record: dict[str, Any], snapshot: dict[str, Any], hero: dict[str, Any], text: str) -> Meaning:
    """La fiche du modèle, vérifiée contre la scène."""
    named = called_out(snapshot, text)
    people = {p["name"]: p for p in _people(snapshot, hero)}
    here = {n["id"] for n in snapshot.get("present_npcs") or []}
    heroes = {p["id"] for p in snapshot["players"]}
    acts: list[Act] = []
    for raw in (record.get("actions") or [])[:2]:
        if raw.get("action") in ACTIONS:
            place = str(raw.get("lieu") or "")
            if raw.get("somme") and not _SUM.search(text):
                raw["somme"] = 0  # Une somme que le joueur n'a pas dite.
            act = Act(raw["action"], people.get(raw.get("personne")), str(raw.get("objet") or ""), "" if place == NOWHERE else place, int(raw.get("somme") or 0))
            act.who = _exactly(list(people.values()), act.who, text, act.kind in ("frapper", "maîtriser", "menacer", "voler", "lancer un sort"))
            spot = _spelled([l["name"] for l in snapshot["locations"]], text)
            if act.kind == "aller" and spot:
                # Un lieu dit en toutes lettres l'emporte sur celui que le modèle a choisi ; celui où l'on est déjà n'est pas un départ.
                act.place = "" if spot == (snapshot.get("current_location") or {}).get("name") else spot
                act.what = act.what if act.place else ""
            if act.who and act.who["id"] in heroes and act.kind in ("frapper", "maîtriser", "voler", "lancer un sort") and not _said(act.who, text):
                act.who = None  # On ne frappe pas un compagnon par erreur de pronom : il faut l'avoir nommé.
            if (act.kind == "autre" and not act.who and not _looks_like_a_deed(text) and re.search(r"\b(?:tu|toi|te|vous)\b|\bt['’]", text, re.I)
                    and (mate := talking.partner(snapshot, hero.get("id", "")))
                    and not any(_said(p, text) for p in people.values() if p["id"] != mate["id"])):
                act = Act("parler", mate)  # « Tu peux nous faire confiance » : c'est à lui qu'on le dit, pas à la salle.
            if named and act.kind in ("parler", "jauger"):
                act = Act("parler", named)  # On l'appelle par son nom : c'est bien à cette personne que l'on parle.
            elif act.kind in SPEECH:
                act.who = talking.listener(snapshot, hero.get("id", ""), act.who, text)
            if act.kind == "aller" and (there := next((n for n in snapshot.get("present_npcs") or [] if _said(n, act.what)), None)) and not re.search(
                    r"\b(?:chambre|maison|chez|cave|bureau)\b", act.what, re.I):
                act = Act("parler", there)  # « Je vais voir Élise », et elle est là.
            if act.kind == "aller" and act.place and not _pointed(act.place, f"{act.what} {text}") and not _LEAVES.search(text):
                act.place = ""  # Le modèle doit choisir dans une liste : si rien ne désigne ce lieu, ce n'est pas celui du joueur.
            if act.kind == "aller" and act.place and not _pointed(act.place, f"{act.what} {text}") and not _BACK.search(text) and act.place not in {
                    l["name"] for l in snapshot["locations"] if l["id"] in ((snapshot.get("current_location") or {}).get("connections") or [])}:
                act.place = ""  # « Sortir voir le fourgon » ne traverse pas la ville : un lieu lointain doit être nommé.
            if act.kind == "aller" and not act.place:
                act.place = _described(snapshot, act.what)
            if act.kind == "aller" and act.place:
                away = next((n for n in snapshot.get("npcs") or [] if n["id"] not in here and n.get("met_by_party") and _said(n, act.what)), None)
                if away and act.place != spot and not re.search(r"\b(?:chambre|maison|chez|cave|bureau)\b", act.what, re.I):
                    act.who, act.place = away, ""  # « On va chercher Rodrik » : là où il est, pas là où il dort.
                elif re.search(r"\b(?:droite|gauche|tout\s+droit|plus\s+(?:loin|bas|haut)|au\s+fond)\b", text, re.I):
                    act.place = ""  # Une direction n'est pas un lieu : les règles et le récit montreront les passages.
            if not any(a.kind == act.kind and a.who == act.who for a in acts):
                acts.append(act)
    if len(acts) == 2 and acts[0].kind == "aller" and acts[1].kind in SPEECH and acts[1].who and acts[1].who["id"] in here:
        acts = acts[1:]  # Il traverse la salle pour lui parler, il ne quitte pas les lieux.
    if not acts:
        return Meaning()
    meaning = Meaning(str(record.get("sens") or "").strip(), acts)
    listeners = [a.who for a in acts if a.kind in SPEECH and a.who and a.who["id"] in here]
    if listeners and all(a.kind in SPEECH for a in acts) and len({w["id"] for w in listeners}) == 1:
        meaning.to = listeners[0]
    elif listeners:
        meaning.listener = listeners[-1]
    else:
        meaning.listener = next((a.who for a in acts if a.kind in ("acheter", "donner") and a.who and a.who["id"] in here), None)
    meaning.asks = all(a.kind == "parler" and not (a.who and a.who["id"] in here) for a in acts) and bool(
        re.search(r"\?|\b(?:demand|quoi|comment|pourquoi|combien|o[ùu]|qui|quel)", f"{text} {meaning.sense}", re.I))
    parts = [_phrase(a, hero, snapshot, text) for a in acts]
    lost = any(a.kind == "aller" and not p for a, p in zip(acts, parts))
    if lost and all(a.kind == "aller" or not p for a, p in zip(acts, parts)):
        pass  # Où il va n'est pas sûr : les mots du joueur en disent plus que la fiche.
    elif any(parts):
        # Une action que les règles ne connaissent pas garde les mots du joueur ; parler n'en a pas besoin.
        plain = [p or (f"On va dans {_the(_clean(a.what))}." if a.kind == "aller" and a.what else "") for p, a in zip(parts, acts)]
        plain = [p for p in plain if p]
        meaning.text = " ".join(plain)
    elif all(a.kind in ("parler", "autre", "acheter") for a in acts) and _looks_like_a_deed(text):
        # « On va leur casser la figure, tu crois ? » : ses mots feraient croire à un geste qu'il n'a pas fait.
        meaning.text = f"Je parle à {meaning.to['name']}." if meaning.to else ""
    return meaning


_SUM = re.compile(r"\d|\b(?:une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|trente|quarante|cinquante|"
                  r"soixante|cent|mille|\w+aines?)\b", re.I)
_LEAVES = re.compile(r"\b(?:sor[st]\w*|quitt\w*|re(?:tourn|part|sort|vien|vena|descend|mont)\w*|rentr\w*|barr\w*|cass\w*|d[ée]croch\w*|fui\w*|ville|village|bourg)\b", re.I)

_BACK = re.compile(r"\b(?:re(?:tourn|part|vien|vena|descend|mont)\w*|rentr\w*|fui\w*|ville|village|bourg)\b", re.I)


def _pointed(place: str, text: str) -> bool:
    """Un mot du nom du lieu se retrouve-t-il dans la phrase ?"""
    stems = {w[:5] for w in re.findall(r"[^\W\d_]{4,}", place.casefold())}
    return bool(stems & {w[:5] for w in re.findall(r"[^\W\d_]{4,}", (text or "").casefold())})


def _described(snapshot: dict[str, Any], what: str) -> str:
    """« La grotte », « la falaise » : le seul lieu connu et voisin dont la description porte ce mot."""
    here = snapshot.get("current_location") or {}
    if any(w in (here.get("description") or "").casefold() for w in re.findall(r"[^\W\d_]{5,}", what.casefold())):
        return ""  # C'est ici même : les règles savent s'il y a un passage plus loin.
    near = [l for l in snapshot["locations"] if l["id"] in (here.get("connections") or []) and l.get("discovered")
            and any(re.search(rf"\b{re.escape(w)}", l.get("description") or "", re.I) for w in re.findall(r"[^\W\d_]{5,}", what))]
    return near[0]["name"] if len(near) == 1 else ""


def _spelled(names: list[str], text: str) -> str:
    """Le seul nom complet écrit dans la phrase, s'il n'y en a qu'un."""
    found = [n for n in names if " " in n and n.casefold() in (text or "").casefold()]
    return found[0] if len(found) == 1 else ""


def _exactly(people: list[dict[str, Any]], who: dict[str, Any] | None, text: str, aimed: bool = False) -> dict[str, Any] | None:
    """« J'attaque Loup gris » alors que le modèle a choisi Loup noir : à prénom égal, le nom complet dit par le joueur l'emporte."""
    said = _spelled([p["name"] for p in people], text)
    # Viser quelqu'un en toutes lettres et en toucher un autre, que personne n'a nommé : jamais.
    if said and (aimed if not who else who["name"] != said and (
            _first(who).casefold() == said.split()[0].casefold() or aimed and not _said(who, text))):
        return next(p for p in people if p["name"] == said)
    return who


def _first(person: dict[str, Any]) -> str:
    return next((w for w in re.findall(r"\w+", person["name"]) if len(w) >= 3 and w.casefold() not in ("les", "une", "des", "vieux", "vieille", "sœur", "père", "mère")),
                person["name"])


def _said(person: dict[str, Any], text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(_first(person))}", text or "", re.I))


def _looks_like_a_deed(text: str) -> bool:
    words = "|".join((combat_intent._KILL, combat_intent._HIT, combat_intent._GRAB))
    return bool(re.search(rf"\b(?:{words})", text or "", re.I))


async def understand(snapshot: dict[str, Any], hero: dict[str, Any], text: str) -> Meaning:
    """Une courte demande au modèle, sans réflexion. En cas de panne, les règles lisent la phrase comme avant."""
    start = time.perf_counter()
    if (way := re.fullmatch(r"On va ici : (.+)\.", text.strip())) and way[1] in {l["name"] for l in snapshot["locations"]}:
        return Meaning()  # Un lieu touché à l'écran : rien à deviner, et « L'Appartement de Naora » n'est pas Naora.
    try:
        raw = await llama_service.chat(
            system_prompt=SYSTEM, user_prompt=scene(snapshot, hero, text), temperature=0.0, max_tokens=190,
            schema=schema([p["name"] for p in _people(snapshot, hero)], _places(snapshot)))
        meaning = read(json.loads(raw[raw.index("{"):raw.rindex("}") + 1]), snapshot, hero, text)
    except Exception as exc:
        logger.warning("Phrase non traduite, lecture par mots : %s", exc)
        meaning = Meaning()
    meaning.seconds = round(time.perf_counter() - start, 2)
    logger.info("Compris en %.1fs : « %s » → %s | %s", meaning.seconds, text, meaning.sense, meaning.text or "(mots du joueur)")
    return meaning
