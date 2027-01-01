"""Peint le portrait des héros au début de la partie, sur la carte graphique du PC, avant de charger le MJ.

La carte ne peut pas contenir le MJ et le peintre à la fois. L'atelier travaille donc quand le MJ n'est pas encore
là, et `llama_service` attend qu'il ait fini (`before_llm`). Une peinture ratée ne bloque jamais la partie : le héros
garde un visage peint de son espèce.

    python -m backend.hero_art --presets    peint d'avance les héros prêts à jouer et un visage par espèce
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import zlib
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from . import build_images, cyber, rats, tv
from .config import DB_PATH, settings
from .database import Database
from .default_campaign import PLAYER_TEMPLATES

logger = logging.getLogger("chroniques.hero_art")

STYLE = ("{world} character portrait, painterly digital oil painting, visible brushwork, dramatic chiaroscuro on the figure, "
         "muted colors, waist-up framing cropped at the hips, whole head and hair visible, both shoulders and arms fully inside the frame, "
         "looking toward the viewer, "
         "isolated cut-out figure on a plain uniform flat pure bright {key} chroma key background, no shadow on the background, "
         "no text, no border, no watermark.")
# Nom du fichier de secours, mots reconnus dans la fiche, description.
SPECIES = (
    ("demi elfe", r"demi elfe\w*|semi elfe", "half-elf with slightly pointed ears and fine features"),
    ("elfe", r"elf\w*|drow", "slender elf with long pointed ears and fine angular features"),
    ("nain", r"nain\w*", "stocky broad-shouldered dwarf with strong features"),
    ("halfelin", r"halfelin\w*|hobbit\w*", "small halfling with curly hair and a round friendly face, adult"),
    ("gnome", r"gnome\w*", "small middle-aged gnome with a mature lined face, lively bright eyes and slightly pointed ears"),
    ("gobelin", r"gobelin\w*|goblin\w*|hobgobelin\w*", "small goblin with dull olive skin, very large pointed ears, long nose and sly yellow eyes"),
    ("orc", r"(?:demi )?(?:orc|orque)s?", "powerful orc with grey-green skin, heavy jaw and short lower tusks"),
    ("goliath", r"goliath\w*|geante?", "huge muscular goliath with stone-grey skin and dark tribal markings on the face"),
    ("drakeide", r"drakeide\w*|dragon\w*", "dragonborn, a humanoid with a real living dragon head, long scaled snout, scaly skin and reptilian eyes, not a helmet, not a mask"),
    ("tieffelin", r"tieff?elin\w*|tiefling", "tiefling with dusky red skin, curved ram-like horns and glowing eyes"),
    ("homme rat", r"(?:hommes?|femmes?|peuple) rats?|rate?s?|raton\w*|skaven\w*",
     "upright humanoid rat with a real animal rat head, long whiskered muzzle, large round rat ears, big front teeth, brown fur, clawed hands"),
    ("humain", r"humain\w*", "human"),
)
CLASSES = (
    (r"barbar\w*|berserk\w*", "a fierce barbarian in furs and leather straps"),
    (r"roublard\w*|voleu\w*|assassin\w*|espion\w*", "a nimble rogue in fitted dark leather armour with a hood lowered on the shoulders"),
    (r"rodeu\w*|pisteu\w*|chasseu\w*|archer\w*", "a ranger in worn leather armour and a weathered travelling cloak"),
    (r"clerc\w*|pretre\w*|soigneu\w*|guerisseu\w*", "a cleric in a chainmail shirt under pale vestments with a sun-shaped holy symbol"),
    (r"paladin\w*", "a paladin in polished plate armour"),
    (r"druid\w*", "a druid in layered hides and bark-coloured wool with bone and wood charms"),
    (r"bard\w*|menestrel\w*", "a bard in a colourful worn doublet with a lute strapped on the back"),
    (r"mage\w*|magicien\w*|sorci\w*|ensorcel\w*|occultiste\w*", "a wizard in a long embroidered robe with a spellbook at the belt"),
    (r"moine\w*|monial\w*", "a martial monk in simple wrapped robes"),
    (r"ingenieu\w*|artificie\w*|mecanicien\w*|forgeron\w*", "an engineer in a thick leather apron with tools"),
    (r"guerrie\w*|soldat\w*|chevalie\w*|mercenaire\w*|garde", "a seasoned warrior in chainmail and a leather harness"),
)
# Tenues d'un monde de néons et d'implants.
FUTURE_CLASSES = (
    (r"solo", "a veteran mercenary in heavy grey tactical body armour with glowing seams"),
    (r"chrome\w*", "a street brawler with two massive chrome cybernetic arms and a sleeveless armoured vest"),
    (r"infiltre\w*", "a stealth operative in a matte black plated infiltration suit with thin neon lines"),
    (r"nomade\w*", "a desert road nomad in a worn armoured leather biker jacket, scarf and goggles"),
    (r"netrunner\w*", "a hacker in a dark padded netrunner suit with thin glowing cables plugged into the neck and a wrist computer"),
    (r"medtech\w*", "a street medic in a white armoured vest with a faded red cross, syringes on the belt"),
    (r"techie\w*", "a tinkerer engineer in an armoured work apron full of tools, a tiny drone on the shoulder"),
    (r"rockeu\w*", "a rebel rock singer in a studded armoured stage jacket with an electric guitar on the back"),
)
WEAPONS = (
    (r"hach\w*", "an axe"), (r"dagues?|couteaux?|poignards?", "a dagger"), (r"arbaletes?", "a crossbow"),
    (r"arcs?", "a bow"), (r"masses?|gourdins?|massues?", "a mace"), (r"marteaux?|maillets?", "a hammer"),
    (r"lances?|hallebardes?|piques?", "a spear"), (r"batons?|baguettes?|sceptres?", "a wooden staff"),
    (r"lames? de bras", "nothing, long blades sliding out of the metal forearms"), (r"epees?|rapieres?|lames?|sabres?|cimeterres?|katanas?", "a sword"), (r"pistolets?|fusils?|blasters?", "a firearm"),
)
# Le peintre suit mal une description en français : les mots d'apparence les plus courants lui sont traduits.
WORDS = tuple((re.compile(rf"\b(?:{fr})\b", re.I), en) for fr, en in (
    (r"cheveux|chevelure", "hair"), (r"barbes?", "beard"), (r"moustaches?", "moustache"), (r"yeux|regard", "eyes"), (r"peau", "skin"),
    (r"écailles?", "scales"), (r"cornes?", "horns"), (r"oreilles?", "ears"), (r"nez", "nose"), (r"cicatrices?|balafres?", "scar"),
    (r"tatouages?|tatouée?s?", "tattoos"), (r"boucles|bouclée?s?|frisée?s?", "curly"), (r"nattée?s?|tressée?s?|tresses?|nattes?", "braided"),
    (r"ébouriffée?s?", "messy"), (r"rasée?s?|chauves?", "shaved bald"), (r"lunettes", "glasses"), (r"défenses", "tusks"),
    (r"blond(?:e|s|es)?", "blond"), (r"rou(?:x|sse|sses)", "ginger red"), (r"brun(?:e|s|es)?|châtains?", "brown"),
    (r"noir(?:e|s|es)?", "black"), (r"blanc(?:he|s|hes)?", "white"), (r"gris(?:e|es)?", "grey"), (r"rouges?", "red"), (r"bleu(?:e|s|es)?", "blue"),
    (r"vert(?:e|s|es)?", "green"), (r"jaunes?", "yellow"), (r"violet(?:te|s|tes)?", "purple"), (r"dorée?s?", "golden"),
    (r"cuivrée?s?", "copper"), (r"sombres?|foncée?s?", "dark"), (r"clair(?:e|s|es)?|pâles?", "pale"), (r"long(?:ue|s|ues)?", "long"),
    (r"court(?:e|s|es)?", "short"), (r"grand(?:e|s|es)?", "large"), (r"petit(?:e|s|es)?", "small"), (r"énormes?", "huge"),
    (r"jeunes?", "young"), (r"vieux|vieille|âgée?", "old"), (r"mince|maigre|fine?", "slim"), (r"trapue?", "stocky"), (r"musclée?", "muscular"),
    (r"capes?|manteau", "cloak"), (r"capuche", "hood"), (r"robe", "robe"), (r"veste", "jacket"), (r"chapeau", "hat"), (r"fourrures?", "fur"),
    (r"cotte de mailles|chemise de mailles", "chainmail"), (r"armure", "armour"), (r"cuir", "leather"), (r"épaules?", "shoulders"),
    (r"visage", "face"), (r"joue", "cheek"), (r"souriante?|sourire", "smiling"), (r"homme", "man"), (r"femme", "woman"),
    (r"avec|aux?|à la", "with"), (r"et", "and"), (r"sur l[ae']s?|sur", "on"), (r"dans l[ae]", "on the"), (r"colorée?", "colourful"),
))
_NOUNS = "hair|beard|moustache|eyes|skin|scales|horns|cloak|robe|jacket|hat|armour"
_TRAITS = ("curly|braided|messy|blond|ginger red|brown|black|white|grey|red|blue|green|yellow|purple|golden|copper|dark|pale|long|short|"
           "large|small|colourful|leather")
_WOMAN = (r"femme|fille|elle|guerriere|voleuse|magicienne|sorciere|pretresse|druidesse|rodeuse|chasseuse|barde femme|roublarde|"
          r"paladine|humaine|naine|halfeline|tieffeline|gobeline|drakeide femme|ancienne|nee|soeur|heritiere|aventuriere|guerisseuse|erudite|eclaireuse")
_MAN = r"homme|garcon|il|guerrier|voleur|magicien|sorcier|pretre|rodeur|chasseur|humain|nain|ancien|frere|heritier|aventurier|guerisseur|erudit|eclaireur"

# Le joueur écrit en français, avec ses mots et ses fautes. Le modèle de texte du peintre traduit détail par détail :
# en lui demandant une fiche entière, il oublie et invente.
BRIEF = """You translate the French notes a player wrote about a fantasy hero into English, for a portrait painter.
Translate each numbered line literally and completely, with its exact colours. Correct typos. Add nothing. Write English only. A mood or character trait becomes a facial expression.

Hero: orc man warrior
1. gros nez casé
2. tusks en or
3. un oeil crevé caché sous un bandeau
4. habillé d'un kilt a carreaux bleu
5. rusé
Answer:
1. big broken nose
2. golden tusks
3. one blind eye hidden under an eye patch
4. dressed in a blue checkered kilt
5. cunning expression

Hero: {who}
{lines}
Answer:
"""
# Mots que le modèle traduit mal : donnés d'avance en anglais.
_TRICKY = tuple((re.compile(rf"\b(?:{fr})\b", re.I), en) for fr, en in (
    (r"d[ée]fenses?", "tusk"), (r"tresses?|nattes?", "braids"), (r"chignon", "hair bun"), (r"perroquet", "parrot"), (r"balafres?", "scar")))
_UNFIT = re.compile(r"\b(?:nude|naked|topless|sexy|sexual\w*|seducti\w*|sensual\w*|lingerie|bikini|underwear|breasts?|cleavage|busty|child|kid|baby face)\b", re.I)
_DRESSED = re.compile(r"\b(?:dress(?:ed)?|gown|robes?|coat|shirt|armou?r|jacket|apron|tunic|(?:chain)?mail|kilt|suit|uniform|doublet|vest|"
                      r"clothe[sd]|clothing|outfit|costume|furs|rags|toga|kimono|overalls|sweater)\b", re.I)
_HELD = re.compile(r"\b(?:holding|holds|carrying|wielding|in (?:his |her |the |its )?(?:hands?|arms)|swords?|axes?|hammer|mace|dagger|knife|bow|crossbow|"
                   r"spear|staff|wand|shield|violin|lute|guitar|flute|harp|drum|book|ladle|sabre|saber|rapier|scythe|whip|pistol|torch|lantern)\b", re.I)
_BARE = re.compile(r"\b(?:bare[- ]?(?:chest|breast|torso)(?:ed)?|(?:chest|torso) (?:bare|exposed|uncovered)|shirtless|without (?:a )?(?:shirt|top))\b", re.I)
_LOST = re.compile(r"\b(?:missing|lost|without|no|broken|cut|torn)\b", re.I)

# Ce que le joueur dit de la taille, de la carrure ou de la couleur de tout le corps efface l'allure habituelle de l'espèce.
_BUILD = re.compile(r"\b(?:tall|short|small|tiny|huge|giant|gigantic|towering|massive|big|large|(?:\w+[- ])?muscular|muscled|muscles|buff|brawny|burly|stocky|"
                    r"thin|slim|skinny|lean|slender|scrawny|gaunt|bony|fat|obese|chubby|plump|round|[\d.,]+ ?(?:m|cm|met(?:er|re)s?|feet|foot))\b", re.I)
_PART = re.compile(r"\b(?:hair|beard|m(?:o)?ustache|eye\w*|nose|ears?|teeth|tooth|fangs?|tusks?|horns?|tail|hands?|feet|snout|mouth|smile|grin|lips|scars?|hat|hood|"
                   r"cloak|cape|boots|belt|necklace|rings?|earrings?|glasses|tattoos?|wings?|bag|parrot|on (?:his|her|its|the))\b", re.I)
_TALL = re.compile(r"\b(?:tall|huge|giant|gigantic|towering|massive|(?:[2-9]|1[.,][89]\d?) ?(?:m|met(?:er|re)s?))\b", re.I)
_BRAWNY = re.compile(r"\b(?:\w+[- ])?(?:muscular|muscled|muscles|buff|brawny)\b", re.I)
_SHAPES = (
    (_BRAWNY, "Bodybuilder physique: enormous thick arms, huge shoulders and neck."),
    (re.compile(r"\b(?:thin|skinny|slim|lean|slender|scrawny|gaunt|bony)\b", re.I), "Emaciated scrawny body: narrow sloping shoulders, stick-thin arms, hollow cheeks, no muscles at all."),
    (re.compile(r"\b(?:fat|obese|chubby|plump)\b", re.I), "Very fat round body with a big belly and a double chin."),
)
_BUILDS = r"\b(?:slender|stocky broad-shouldered|small middle-aged|small|powerful|huge muscular|wiry|slim|sturdy|thin|big heavy|weathered|elegant)\b "
_COLOR = (r"(?:(?:bright|dark|light|pale|deep|hot|neon|pastel|midnight|sky|blood|emerald) )?(?:pink|red|orange|yellow|green|blue|turquoise|purple|violet|"
          r"white|black|gr[ae]y|golden|gold|silver|brown|rainbow)")
_ALL_OVER = re.compile(rf"\b(?:entirely|completely|fully|totally|wholly|all|solid) (?:in )?({_COLOR})\b|"
                       rf"\b({_COLOR}) (?:all over|from head to toe|everywhere|(?:entire |whole )?body)\b", re.I)

START_S, EACH_S, WAKE_S = 15.0, 20.0, 12.0  # premières estimations, remplacées par les durées mesurées
IMAGE_LIMIT_S = 90
MAX_WAIT_S = 240  # au-delà, la partie passe avant les portraits
KEEP_OPEN_S = 150  # le peintre reste prêt un moment : un autre joueur finit souvent sa fiche juste après
KINDS = {"silhouettes": "webp", "portraits": "jpg", "jetons": "webp"}


def _species(race: str) -> tuple[str, str]:
    flat = tv.plain(race)
    return next(((n, d) for n, words, d in SPECIES if re.search(rf"\b(?:{words})\b", flat)), ("", ""))


def _clean(text: str, size: int) -> str:
    return re.sub(r"[\"{}<>\[\]\s]+", " ", str(text or "")).strip()[:size]


def _english(text: str) -> str:
    for words, english in WORDS:
        text = words.sub(english, text)
    # « skin dark » → « dark skin » : l'adjectif français suit le nom, et le peintre le raterait.
    return re.sub(rf"\b({_NOUNS})((?: (?:{_TRAITS}))+)\b", lambda m: f"{m[2].strip()} {m[1]}", text)


def _gender(player: dict[str, Any]) -> str:
    """Celui de la fiche, sinon celui que disent l'espèce, la classe et l'histoire. Vide : le peintre choisit."""
    told = tv.plain(player.get("gender", ""))[:1]
    if told in ("f", "h", "m"):
        return "woman" if told == "f" else "man"
    for text in (f"{player.get('archetype', '')} {player.get('race', '')}", player.get("backstory", "")):
        flat = tv.plain(text)
        woman, man = (len(re.findall(rf"\b(?:{w})\b", flat)) for w in (_WOMAN, _MAN))
        if woman > man:
            return "woman"
        if man > woman and text == player.get("backstory"):
            return "man"
    return ""


def details(player: dict[str, Any]) -> list[str]:
    """« Petit, cicatrice et cape rouge » → les détails un par un."""
    look = _clean(player.get("look"), 500)
    for words, english in _TRICKY:
        look = words.sub(english, look)
    return [part.strip(" -*") for part in re.split(r"[,;.!]+| et (?=(?:un|une|des|les|la|le)\b)", look) if part.strip(" -*")][:20]


def brief(player: dict[str, Any], lines: list[str]) -> str:
    who = " ".join(filter(None, (_species(player.get("race", ""))[0] or _clean(player.get("race"), 40), _gender(player),
                                 _clean(player.get("archetype"), 40))))
    return BRIEF.format(who=who, lines="\n".join(f"{n}. {line}" for n, line in enumerate(lines, 1)))


def read_details(text: str, lines: list[str], woman: bool = False) -> list[str]:
    """Un détail anglais par détail français. Une ligne oubliée est traduite mot à mot, une ligne déplacée est retirée."""
    told = dict(re.findall(r"(?m)^\s*(\d+)[.)] *(.+?)\s*$", str(text or "")))
    out = []
    for n, line in enumerate(lines, 1):
        said = _clean(re.sub(r"[^\x20-\x7e]+", " ", told.get(str(n), "")), 160).strip(" .") or _english(line)
        said = re.sub(r"\b(?:(?:little|small|young) )?girl\b", "young adult woman", re.sub(r"\b(?:(?:little|small|young) )?boy\b", "young adult man", said))
        if woman:
            said = _BARE.sub("bare arms and midriff, chest wrapped in cloth bands", said)
        if not _UNFIT.search(said):
            out.append(said)
    return out


def _build(told: list[str]) -> str:
    """Taille et carrure : « 2 m, ultra musclé », mais pas « énorme moustache »."""
    return ", ".join(p for p in told if _BUILD.search(p) and not any(x.search(p) for x in (_PART, _DRESSED, _HELD)))


def _all_over(told: list[str]) -> str:
    """« Entièrement rose » → « pink » : la couleur de tout le corps, sauf si le joueur parle de sa tenue."""
    found = next((m for part in told if not _DRESSED.search(part) and (m := _ALL_OVER.search(part))), None)
    return (found[1] or found[2]).lower() if found else ""


def _body(described: str, told: list[str]) -> str:
    """L'allure de l'espèce, sans les traits que le joueur a décrits lui-même : une peau violette remplace la peau rouge."""
    head, _, rest = described.partition(" with ")
    own = " ".join(part for part in told if not _LOST.search(part)).lower()
    kept = [part for part in re.split(r", | and ", rest) if part
            and not any(word in part and word in own for word in ("skin", "eyes", "hair", "horn", "ears", "nose", "tusk", "face", "fur", "scale", "teeth"))
            and not (_all_over(told) and re.search(r"\bskin\b|\bfur\b", part))]
    if _build(told):
        head = re.sub(_BUILDS, "", head)
    kept = [part for part in told if re.search(r"\bskin\b", part)][:1] + kept  # dite deux fois, la couleur de peau est respectée
    return f"{head} with {', '.join(kept)}" if kept else head


def background(told: str, name: str) -> str:
    """Couleur du fond à retirer : jamais une couleur que porte le héros, sinon elle partirait avec."""
    if not (name in ("gobelin", "orc", "drakeide") or re.search(r"green|emerald|olive|teal|turquoise|moss|lea(?:f|ves)", told, re.I)):
        return "green"
    if not re.search(r"pink|purple|violet|magenta|fuchsia|lilac|lavender|mauve", told, re.I):
        return "magenta"
    return "green" if re.search(r"blue|azure|turquoise|teal", told, re.I) else "blue"


def order(player: dict[str, Any], genre: str = "", told: list[str] | None = None, people: str = "") -> dict[str, Any]:
    """Commande passée au peintre. Seule l'espèce est imposée : ce que le joueur a écrit passe avant l'image habituelle de sa classe.
    `people` : en anglais, le nom d'une espèce que le jeu ne connaît pas."""
    future = bool(re.search(rf"\b(?:{tv._FUTURE})", tv.plain(genre)))
    if told is None:
        told = read_details("", details(player), _gender(player) == "woman")
    name, body = _species(player.get("race", ""))
    race, job = _clean(player.get("race"), 40), _clean(player.get("archetype"), 40)
    flat = tv.plain(job)
    world = cyber.world_of({"genre": genre})
    neon = world == cyber.WORLD
    if world == rats.WORLD:
        name, body = "rat", next((d for words, d in rats.BODIES if re.search(rf"\b(?:{words})\b", tv.plain(race))), "anthropomorphic rat person with brown fur")
    if future and not name:
        name, body, race = "humain", "human", ""
    outfit = next((d for words, d in (FUTURE_CLASSES if neon else rats.OUTFITS if world else CLASSES) if re.search(rf"\b(?:{words})\b", flat)), "")
    if future and not neon or not outfit:
        outfit = f"an adventurer whose trade is « {job or 'aventurier'} », dressed accordingly"
    bag = player.get("inventory") or []
    held = next((tv.plain(i.get("name", "")) for i in bag if i.get("kind") == "weapon" and i.get("equipped")), "")
    weapon = next((w for words, w in WEAPONS if re.search(rf"\b(?:{words})\b", held)), "")
    armor = next((_clean(i.get("name"), 40) for i in bag if i.get("kind") == "armor"), "")
    look, past = ", ".join(told), _clean(player.get("backstory"), 240)
    kin = "rat-folk " if name == "rat" else re.split(r" with |, ", body)[0].split()[-1] + " " if name not in ("", "humain") else ""
    parts = [f"One single adult {_gender(player)} {kin}hero, {_body(body, told) or f'of the species « {people or race} »'}."]
    color, build = _all_over(told), _build(told)
    bare = look and not _DRESSED.search(look) and (color or _BRAWNY.search(build))  # la tenue laisse voir ce que le joueur a demandé
    if color:
        hide = {"homme rat": "fur", "rat": "fur", "drakeide": "scales"}.get(name, "skin")
        look = f"the whole body is {color}: {color} {hide} on the entire head, face, ears, neck, arms and hands, {look}"
    elif look:
        hide = "fur" if name in ("homme rat", "rat") else "skin"
        skin = re.search(rf"[\w-]+(?: \w+)? {hide}\b", body)  # répétée avec le reste, sinon un orc décrit sans sa peau devient humain
        if skin and (hide == "fur" or not re.search(r"\b(?:scales?|fur)\b", look, re.I)):
            own = next((part for part in told if re.search(rf"\b{hide}\b", part, re.I) and not _DRESSED.search(part)), skin[0].removeprefix("with ").removeprefix("teeth, "))
            look = f"inhuman {own} covering the whole face, neck and hands, {look}"
    if look:
        parts.append(f"Most important, exact appearance, every detail clearly visible, even if unusual or absurd: {look}.")
    if _TALL.search(build):
        parts.append("A towering giant seen from slightly below, filling the frame.")
    for words, body_shape in _SHAPES:
        if words.search(build):
            parts.append(body_shape)
    if build and _gender(player) == "woman":  # sinon une géante musclée est peinte en homme
        parts.append("Clearly female, with a feminine face.")
    dressed = _DRESSED.search(look)
    # Une cicatrice ou des yeux verts ne changent pas la tenue du métier ; un corps, un objet ou un habit décrit la remplace.
    free = bool(build or color or dressed or _HELD.search(look))
    if free and not dressed:  # décrit sans tenue : habits simples nommés un à un (sinon il est peint nu), le métier n'est qu'une touche
        top = ("street jacket without sleeves over a dark top" if bare else "street jacket over a dark top") if neon else \
            "closed sleeveless leather vest" if bare else "linen shirt under a worn leather vest"
        parts.append(f"Always wearing clothes of another color than the body: a plain {top}, thick dark trousers and a wide belt, "
                     f"with one small accessory that hints at the trade of {outfit.split(' in ')[0].split(' with ')[0]}.")
    elif not dressed:
        parts.append(f"Dressed as {outfit}" + (f", with {armor}." if armor else "."))
    if weapon and not free:
        parts.append(f"Holding {weapon} low in front of the body, below the shoulders.")
    if past and not look:
        parts.append(f"Background in French, only for mood and attitude: {past}.")
    if kin:
        parts.append(f"Unmistakably {'an' if kin[0] in 'aeiou' else 'a'} {kin.strip()}, not a human.")
    parts.append("Fully clothed with the chest covered, head and face fully visible.")
    green_job = not free and re.search(r"\b(?:druid\w*|rodeu\w*)\b", flat)
    key = background(f"{'green ' if green_job else ''}{look}", name)
    style = STYLE.format(world="Cyberpunk, neon-lit, high-tech science-fiction" if neon else "Dark science-fiction" if future else "Whimsical storybook fantasy comedy" if world else "Dark fantasy", key=key)
    if look:  # des couleurs ternes contrediraient un héros rose vif
        style = style.replace("muted colors", "true vivid colors for everything described")
    return {"prompt": " ".join(parts).replace("  ", " ") + " " + style, "key": key}


def _file(kind: str, stem: str) -> Path:
    return tv.MEDIA_DIR / kind / f"{stem}.{KINDS[kind]}"


def _stem(player: dict[str, Any]) -> str:
    return tv.hero_stem(player["id"])


def painted(player: dict[str, Any]) -> bool:
    return all(_file(kind, _stem(player)).is_file() for kind in KINDS)


def preset_stem(hero: dict[str, Any]) -> str:
    """Nom des images d'un héros prêt à jouer : tiré de son apparence, donc valable même si le joueur le renomme."""
    told = "|".join(tv.plain(hero.get(k) or "") for k in ("race", "archetype", "gender", "look", "backstory"))
    return f"Prêt à jouer {hashlib.sha1(told.encode()).hexdigest()[:12]}"


def borrow_preset(player: dict[str, Any]) -> bool:
    """Un héros prêt à jouer, même renommé, reçoit son portrait peint d'avance."""
    ready = preset_stem(player)
    if not all(_file(kind, ready).is_file() for kind in KINDS):
        return False
    for kind in KINDS:
        shutil.copyfile(_file(kind, ready), _file(kind, _stem(player)))
    return True


def dress(player: dict[str, Any], genre: str = "") -> dict[str, Any]:
    """Ajoute à la fiche les images à montrer : les siennes, sinon le visage peint de son espèce."""
    if painted(player):
        urls = {kind: tv.hero_url(kind, player["id"]) for kind in KINDS}
        state = "pret"
    else:
        spare = "" if re.search(rf"\b(?:{tv._FUTURE})", tv.plain(genre)) else _species(player.get("race", ""))[0]
        urls = {kind: tv.media_url(kind, f"Passe-partout héros {spare}") if spare else "" for kind in KINDS}
        state = "attente"
    player.update(image=urls["jetons"], portrait=urls["portraits"], cutout=urls["silhouettes"], art=state)
    return player


def find_face(figure: Image.Image) -> list[float]:
    """Où découper le visage : sous le sommet du personnage, au milieu de la tête et non d'une arme tenue à côté."""
    alpha = np.asarray(figure.getchannel("A"), dtype=np.float32) / 255
    high, wide = alpha.shape
    middle = alpha[:, int(wide * 0.2):int(wide * 0.8)]
    # Une pointe de lance est étroite : la tête commence là où le corps devient large.
    rows = np.flatnonzero((middle > 0.5).sum(axis=1) > wide * 0.1)
    top = int(rows[0]) if rows.size else int(high * 0.08)
    band = middle[top:top + int(high * 0.14)].sum(axis=0)
    center = (float((band * np.arange(band.size)).sum() / band.sum()) + int(wide * 0.2)) / wide if band.sum() else 0.5
    return [round(min(0.75, max(0.25, center)), 3), round(min(0.6, top / high + 0.115), 3), 0.42]


def check(figure: Image.Image) -> None:
    """Refuse les ratés reconnaissables : fond non retiré, tête absente, cadre blanc peint autour du héros."""
    pixels = np.asarray(figure)
    solid = pixels[..., 3] > 128
    if not 0.12 < solid.mean() < 0.92:
        raise RuntimeError(f"Détourage impossible ({solid.mean():.0%} de l'image).")
    high, wide = solid.shape
    rows = np.flatnonzero(solid[:, int(wide * 0.2):int(wide * 0.8)].sum(axis=1) > wide * 0.1)
    if not rows.size or rows[0] > high * 0.25:
        raise RuntimeError("Tête absente de l'image.")
    edge = np.concatenate([solid[:, :wide // 12], solid[:, -wide // 12:]], axis=1)
    light = np.concatenate([pixels[:, :wide // 12, :3], pixels[:, -wide // 12:, :3]], axis=1).min(axis=2) > 190
    if (edge & light).mean() > 0.08:
        raise RuntimeError("Cadre blanc peint autour du héros.")


def finish(picture: Image.Image, key: str, stem: str) -> None:
    """Détoure la peinture, puis en tire le portrait et le visage rond du pion."""
    figure = build_images.cut_out(picture, key)
    check(figure)
    dest = {kind: _file(kind, stem) for kind in KINDS}
    for path in dest.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    figure.save(dest["silhouettes"], quality=90)
    build_images.portrait_of(dest["silhouettes"], dest["portraits"])
    build_images.face_token(dest["portraits"], find_face(figure), dest["jetons"])


def commission(painter: Any, player: dict[str, Any], genre: str = "") -> dict[str, Any]:
    """Lit la description du joueur, puis rédige la commande. Sans lecture possible, les mots courants sont traduits un à un."""
    lines = details(player)
    said, race = "", _clean(player.get("race"), 40)
    foreign = [race] if race and not _species(race)[0] else []  # espèce inventée : traduite elle aussi
    if lines or foreign:
        try:
            said = painter.describe(brief(player, lines + foreign))
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Description de %s non lue : %s", player.get("name", ""), exc)
    woman = _gender(player) == "woman"
    people = re.search(rf"(?m)^\s*{len(lines) + 1}[.)] *(.+?)\s*$", str(said or "")) if foreign else None
    return order(player, genre, read_details(said, lines, woman), _clean(people[1], 60) if people else "")


def paint_hero(painter: Any, item: dict[str, Any], seed: int, stem: str) -> None:
    """Une peinture ratée est refaite une fois."""
    for last in (False, True):
        try:
            return finish(painter.paint(item, seed + last), item["key"], stem)
        except RuntimeError as exc:
            if last:
                raise
            logger.info("Portrait à refaire : %s", exc)


class Painter:
    """ComfyUI, démarré au besoin. Un ComfyUI déjà ouvert par l'utilisateur sert aussi, et n'est jamais arrêté."""

    def __init__(self) -> None:
        self.proc: Any = None
        self.log: Any = None
        self.ready = False
        self.lock = threading.Lock()  # ouvrir et ranger ne se croisent jamais

    def open(self) -> None:
        with self.lock:
            self._open()

    def close(self) -> None:
        with self.lock:
            self._close()

    def _open(self) -> None:
        if self.ready and build_images._alive():
            return
        if not build_images._alive():
            for _ in range(20):  # la mémoire du MJ ou de la voix met quelques secondes à se libérer
                free = build_images.free_vram_mb()
                if free >= build_images.FREE_MB:
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError(f"Carte graphique occupée ({free} Mo libres).")
            self.log = tempfile.TemporaryFile()
            self.proc = build_images._start(self.log)
        self.ready = True

    def paint(self, item: dict[str, Any], seed: int) -> Image.Image:
        return build_images.paint(item["prompt"], seed, build_images.SIZES["silhouettes"], IMAGE_LIMIT_S)

    def describe(self, ask: str) -> str:
        return build_images.write(ask)

    def _close(self) -> None:
        proc, self.proc, was_ready, self.ready = self.proc, None, self.ready, False
        if proc:
            proc.terminate()
            try:
                proc.wait(20)
            except Exception:
                proc.kill()
        elif was_ready:
            try:
                build_images._call("/free", {"unload_models": True, "free_memory": True})
            except (OSError, urllib.error.URLError):
                pass
        if self.log:
            self.log.close()
            self.log = None


class Studio:
    """File d'attente des portraits. Tout se passe dans la boucle du serveur, seul le peintre a son propre fil."""

    def __init__(self) -> None:
        # Les essais automatiques ont leur propre dossier de données : ils ne doivent jamais occuper la carte.
        self.enabled = os.environ.get("CHRONIQUES_PAINT", "0" if os.environ.get("CHRONIQUES_DATA_DIR") else "1") == "1"
        self.painter = Painter()
        self.steps: list[dict[str, Any]] = []
        self.failed: set[str] = set()
        self.durations: list[float] = []
        self.busy = False
        self.stopped = False
        self.campaign_id = ""
        self.since = 0.0
        self.task: asyncio.Task | None = None
        self.opening: asyncio.Task | None = None
        self.closing: asyncio.Task | None = None
        self.voice_hold: threading.Event | None = None
        self.owed = False  # le MJ a laissé sa place avant la partie : il revient quand plus personne ne crée de héros
        self.gate = asyncio.Lock()
        self.leaving = asyncio.Lock()
        self.players: Callable[[str], list[dict[str, Any]]] = lambda _cid: []
        self.genre: Callable[[str], str] = lambda _cid: ""
        self.current: Callable[[], str] = lambda: ""
        self.started: Callable[[str], bool] = lambda _cid: True
        self.changed: Callable[[str], Any] | None = None  # prévient les écrans qu'un portrait est prêt

    def available(self) -> bool:
        return self.enabled and (build_images.COMFY_DIR / "main.py").is_file()

    # ---------- commandes ----------

    def missing(self, campaign_id: str) -> list[dict[str, Any]]:
        return [p for p in self.players(campaign_id) if not painted(p) and not borrow_preset(p)] if campaign_id else []

    def request(self, campaign_id: str, player: dict[str, Any], redo: bool = False) -> None:
        """À appeler quand un héros est créé, ou quand son apparence change (`redo`). Ne bloque pas, ne lève jamais."""
        try:
            self.failed.discard(player["id"])
            if borrow_preset(player) or not self.available() or (painted(player) and not redo):
                return
            from .llama_service import llama_service

            if llama_service.active_backend() == "llama_cpp" and (llama_service.is_loaded() or llama_service.is_loading()):
                if self.started(campaign_id):
                    return  # partie en cours : peint au prochain lancement, ou quand le MJ le demande
                self.owed = True
                self._launch(campaign_id, [player], swap=True)
            else:
                self._launch(campaign_id, [player])
        except Exception:
            logger.exception("Portrait non commandé")

    def prepare(self, campaign_id: str) -> None:
        """Un joueur ouvre la création de héros : le peintre s'installe pendant qu'il remplit sa fiche."""
        from .llama_service import llama_service

        if (not self.available() or llama_service.active_backend() != "llama_cpp" or self.started(campaign_id)
                or self.painter.ready or (self.task and not self.task.done())):
            return
        swap = llama_service.is_loaded() or llama_service.is_loading()
        self.owed = self.owed or swap
        self._launch(campaign_id, [], swap=swap)

    def paint_now(self, campaign_id: str) -> int:
        """Demande du MJ en cours de partie : le MJ IA est mis de côté, puis rechargé."""
        from .llama_service import llama_service

        self.failed.clear()
        todo = self.missing(campaign_id) if self.available() else []
        if todo:
            self._launch(campaign_id, todo, swap=llama_service.is_loaded())
        return len(todo)

    def begin(self, campaign_id: str) -> None:
        """« Tout le monde est là » : peint les portraits qui manquent, puis charge le MJ. Ne bloque pas."""
        from .llama_service import llama_service

        async def go() -> None:
            if llama_service.is_loaded():
                if not self.started(campaign_id):
                    self.paint_now(campaign_id)
            else:
                await self._reload()

        if self.enabled and llama_service.active_backend() == "llama_cpp":
            self.opening = asyncio.get_running_loop().create_task(go())

    def _launch(self, campaign_id: str, players: list[dict[str, Any]], swap: bool = False) -> None:
        if not self.busy and not any(s["state"] == "attente" for s in self.steps):
            self.steps, self.since = [], time.time()
        self.campaign_id = campaign_id
        for p in players:
            step = {"id": p["id"], "name": p["name"], "state": "attente", "player": dict(p), "genre": self.genre(campaign_id),
                    "campaign_id": campaign_id}
            same = next((i for i, s in enumerate(self.steps) if s["id"] == p["id"] and s["state"] != "peinture"), None)
            if same is None:
                self.steps.append(step)
            else:
                self.steps[same] = step
        if not self.task or self.task.done():
            if not swap:
                self._begin()
            self.task = asyncio.get_running_loop().create_task(self._run(swap))

    def _begin(self) -> None:
        self.busy = True

    # ---------- travail ----------

    async def _run(self, swap: bool) -> None:
        from .llama_service import llama_service

        stay = not swap or self.owed  # avant la partie, le peintre attend les héros suivants au lieu de rappeler le MJ
        try:
            if swap:
                for _ in range(120):  # laisse finir la phrase en cours
                    if not llama_service.is_busy():
                        break
                    await asyncio.sleep(0.5)
                self._begin()
                await llama_service.stop()
            if self.closing:
                self.closing.cancel()
            if not self.steps:  # personne à peindre encore : le peintre s'installe d'avance
                await self._quiet_voice()
                try:
                    await asyncio.to_thread(self.painter.open)
                except Exception as exc:
                    logger.warning("Peintre non préparé : %s", exc)
            while step := next((s for s in self.steps if s["state"] == "attente"), None):
                began = time.time()
                step.update(state="peinture", began=began)
                try:
                    await self._quiet_voice()
                    cold = not self.painter.ready
                    await asyncio.to_thread(self.painter.open)
                    item = await asyncio.to_thread(commission, self.painter, step["player"], step["genre"])
                    seed = zlib.crc32(f"{step['id']}{began}".encode())
                    await asyncio.to_thread(paint_hero, self.painter, item, seed, tv.hero_stem(step["id"]))
                    step["state"] = "pret"
                    if not cold:
                        self.durations.append(time.time() - began)
                    logger.info("Portrait de %s peint en %.0f s", step["name"], time.time() - began)
                except Exception as exc:
                    logger.warning("Portrait de %s non peint : %s", step["name"], exc)
                    step["state"] = "echec"
                    self.failed.add(step["id"])
                    if not self.painter.ready:  # la carte est prise : inutile d'insister pour les suivants
                        for other in self.steps:
                            if other["state"] == "attente":
                                other["state"] = "echec"
                                self.failed.add(other["id"])
                if self.changed:
                    try:
                        await self.changed(step["campaign_id"])
                    except Exception:
                        logger.exception("Écrans non prévenus")
        finally:
            if not stay:
                await self._release()
            self.busy = False
            if stay and not self.stopped:
                self.closing = asyncio.get_running_loop().create_task(self._close_later())
        if not stay and any(s["state"] == "attente" for s in self.steps):  # arrivé pendant le rangement
            await self._run(True)
        elif not stay:
            await self._reload()

    async def _reload(self) -> None:
        """Rappelle le MJ, puis la voix : dans cet ordre, les deux tiennent sur la carte et la première phrase n'attend pas."""
        from .llama_service import llama_service
        from .tts_service import tts_service

        self.owed = False
        if await llama_service.ensure_running() and settings.get("tts_enabled", True) and settings.get("tts_engine") != "browser":
            try:
                await tts_service.warmup()
            except Exception as exc:
                logger.warning("Voix non préparée : %s", exc)

    async def _quiet_voice(self) -> None:
        """La voix occupe aussi la carte : elle attend que le peintre ait rangé ses affaires."""
        if self.voice_hold is None:
            from .tts_service import tts_service

            self.voice_hold = threading.Event()
            await asyncio.to_thread(tts_service.make_room, self.voice_hold)

    async def _release(self) -> None:
        async with self.leaving:  # la minuterie et le retour du MJ peuvent ranger au même instant : une seule fois suffit
            try:
                if self.painter.ready or self.painter.proc:
                    await asyncio.to_thread(self.painter.close)
            finally:
                if self.voice_hold:
                    self.voice_hold.set()
                    self.voice_hold = None

    async def _close_later(self) -> None:
        await asyncio.sleep(KEEP_OPEN_S)
        if not self.busy:
            await self._release()
            if self.owed and not self.stopped:
                self.steps = []  # retour discret : l'écran de chargement ne s'affiche pas
                self.opening = asyncio.get_running_loop().create_task(self._reload())

    async def before_llm(self) -> None:
        """Appelé avant de charger le MJ : finit les portraits en attente, puis lui laisse toute la carte."""
        from .llama_service import llama_service

        if asyncio.current_task() is self.task:
            return
        async with self.gate:
            if not llama_service.is_loaded() and self.available():
                campaign = self.current()
                known = self.failed | {s["id"] for s in self.steps if s["state"] in ("attente", "peinture")}
                if todo := [p for p in self.missing(campaign) if p["id"] not in known]:
                    self._launch(campaign, todo)
            if self.busy and self.task:
                try:
                    await asyncio.wait_for(self._idle(), MAX_WAIT_S)
                except asyncio.TimeoutError:
                    logger.warning("Portraits trop longs : la partie commence sans eux.")
                    for step in self.steps:
                        if step["state"] in ("attente", "peinture"):
                            step["state"] = "echec"
                            self.failed.add(step["id"])
                    self.task.cancel()
                    self.busy = False
            if self.painter.ready or self.painter.proc or self.voice_hold:
                await self._release()

    async def _idle(self) -> None:
        while self.busy:
            await asyncio.sleep(0.2)

    async def close(self) -> None:
        self.stopped = True
        for task in (self.task, self.closing, self.opening):
            if task and not task.done():
                task.cancel()
        await self._release()

    # ---------- progression ----------

    def progress(self) -> dict[str, Any]:
        """État de l'écran « Création de l'univers en cours »."""
        from .llama_service import llama_service

        # Le rangement du peintre dure quelques secondes : l'écran ne doit pas s'éteindre entre lui et le MJ.
        waking = llama_service.is_loading() or self.gate.locked() or bool(self.opening and not self.opening.done())
        active = bool(self.steps) and (self.busy or waking)
        if self.steps and not active and llama_service.is_loaded():
            self.steps = []
        each = sum(self.durations) / len(self.durations) if self.durations else EACH_S
        done = sum(s["state"] in ("pret", "echec") for s in self.steps)
        left = (len(self.steps) - done) * each + (0 if self.painter.ready else START_S if self.busy else 0)
        left = left + WAKE_S if self.busy else WAKE_S
        now = time.time()
        if current := next((s for s in self.steps if s["state"] == "peinture"), None):
            left -= min(now - current.get("began", now), each * 0.9)
        spent = max(0.0, now - self.since)
        steps = []
        for s in self.steps:
            image = ""
            if s["state"] in ("pret", "echec"):
                image = tv.hero_url("portraits", s["id"]) or dress(dict(s["player"]), s["genre"])["portrait"]
            steps.append({"name": s["name"], "state": s["state"], "image": image})
        return {"active": active, "campaign_id": self.campaign_id, "steps": steps, "waking": waking and not self.busy,
                "seconds_left": round(left), "percent": round(100 * spent / (spent + left))}


studio = Studio()


# ===================== PEINTURE D'AVANCE =====================


def presets() -> list[tuple[str, dict[str, Any]]]:
    """Héros prêts à jouer du jeu et des scénarios chargés, puis un visage par espèce."""
    heroes = list(PLAYER_TEMPLATES)
    try:
        from .ready_heroes import READY_HEROES, sheet

        heroes += [sheet(h) for h in [*READY_HEROES, *cyber.READY_HEROES, *rats.READY_HEROES]]
    except ImportError:
        pass
    if DB_PATH.is_file():
        db = Database(DB_PATH)
        for camp in db.list_campaigns():
            heroes += ((db.get_campaign(camp["id"]) or {}).get("director_meta") or {}).get("ready_heroes") or []
    jobs = list({preset_stem(h): h for h in heroes}.items())
    jobs += [(f"Passe-partout héros {name}", {"race": name, "archetype": "Voyageur en tenue de cuir et cape de voyage"})
             for name, _, _ in SPECIES]
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--presets", action="store_true", required=True)
    parser.add_argument("--only", default="")
    parser.add_argument("--redo", action="store_true")
    args = parser.parse_args()
    todo = [(stem, who) for stem, who in presets() if args.only.lower() in f"{stem} {who.get('name', '')}".lower()
            and (args.redo or not all(_file(k, stem).is_file() for k in KINDS))]
    painter = Painter()
    try:
        for n, (stem, who) in enumerate(todo, 1):
            began = time.time()
            painter.open()
            item = commission(painter, who, {"cy_": "Cyberpunk", "ra_": "Trottemenus"}.get(str(who.get("class_id", ""))[:3], ""))
            paint_hero(painter, item, zlib.crc32(stem.encode()) + (int(began) if args.redo else 0), stem)
            print(f"[{n}/{len(todo)}] {stem} {who.get('name', '')} ({time.time() - began:.0f} s)", flush=True)
    finally:
        painter.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
