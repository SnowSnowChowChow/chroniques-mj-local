"""Écran télé : une page en lecture seule qui suit la partie (décor, personnage qui parle, carte, musique).

La télé s'ouvre dans le navigateur d'un Fire Stick, sur un port HTTP qui ne sert que cet écran : aucune clé
à taper à la télécommande, aucun certificat à accepter. Elle affiche un code que le MJ autorise sur le PC.
Une télé autorisée ne peut rien faire dans la partie, et ne reçoit que les champs listés ici.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import secrets
import socket
import time
import unicodedata
from functools import lru_cache
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketState

from . import battle_map, calls, visible
from .config import CERTS_DIR, DATA_DIR, FRONTEND_DIR, VOICE_SPEAKERS, get_lan_ip, settings
from .voice_bank import voice_bank

COOKIE = "chroniques_tele"
MEDIA_DIR = DATA_DIR / "tele"
MEDIA_KINDS = {
    "portraits": {".png", ".jpg", ".jpeg", ".webp"},
    "decors": {".png", ".jpg", ".jpeg", ".webp"},
    "cartes": {".png", ".jpg", ".jpeg", ".webp"},
    "silhouettes": {".png", ".webp"},  # personnages détourés, posés dans le décor
    "jetons": {".png", ".webp"},  # visages ronds des pions de combat
    "musiques": {".mp3", ".ogg", ".m4a", ".wav"},
}
PENDING_TTL = 600
MAX_PENDING = 8
QUEUE_SIZE = 200


def plain(text: str) -> str:
    """« Bram l'Aubergiste » → « bram l aubergiste » : compare des noms sans accent ni ponctuation."""
    letters = unicodedata.normalize("NFKD", str(text or "")).lower()
    flat = "".join(ch for ch in letters if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[^\W_]+", flat))


# ===================== CE QUE LA TÉLÉ MONTRE =====================

# Le nom du lieu passe avant sa description : une auberge près d'une forêt reste une auberge.
_SCENES = (
    ("forge", r"forge\b|fonderie|hauts? fourneaux?"),
    ("taverne", r"auberge|taverne|saloon|cabaret|bar\b|foyer"),
    ("vaisseau", r"vaisseau|station|hangar|coursives?|croiseur|geoles? de la main|soute|passerelle"),
    ("cyber", r"cyber\w*|neon\w*|megalopole|gratte ciel|corporati\w*|2099|labo\w*"),
    ("grotte", r"grottes?|cavernes?|mines?\b|souterrains?|egouts?|tunnels?|profondeurs|crypte|catacombes?|caveau"),
    ("foret", r"forets?|bois\b|clairiere|jungle|marais|bosquet"),
    ("salle", r"salles?|chateau|manoir|temple|donjon|couloir|chapelle|biblioth\w*|mairie|bureau|etude|autel|"
              r"geoles?|prison|palais|maison|bric a brac|boutique|echoppe"),
    ("ville", r"ville|rues?|ruelles?|marche|place|quais?|port\b|village|bourg"),
    ("ruines", r"ruines?|tour\b|fleche|vestiges|tombeau|cimetiere"),
    ("lac", r"lac\b|mer\b|rivage|plage|ile\b|riviere|fleuve"),
    ("plaine", r"fermes?|champs?|plaine|route|collines?|campement|chemin"),
)
# Zone musicale → ambiance de repli, tant qu'aucun morceau ne porte le nom de la zone.
ZONES = {
    "taverne": "taverne", "forge": "taverne", "foret": "nature", "plaine": "nature", "lac": "nature",
    "ville": "ville", "chateau": "ville", "maison": "ville", "temple": "mystere", "donjon": "mystere",
    "grotte": "mystere", "ruines": "mystere", "vaisseau": "machine", "cyber": "machine", "combat": "combat",
}
_ROOMS = (
    ("temple", r"temple|chapelle|autel"), ("donjon", r"donjon|geoles?|prison|cachots?"),
    ("chateau", r"chateau|manoir|palais|trone"),
    ("maison", r"maison|boutique|echoppe|bric a brac|biblioth\w*|mairie|bureau|etude"),
)
_FUTURE = r"cyber\w*|futur\w*|spatial\w*|space|science fiction"


def scene_of(place: dict[str, Any], genre: str = "") -> str:
    future = bool(re.search(rf"\b(?:{_FUTURE})", plain(genre)))
    for text in (place.get("name"), place.get("description")):
        flat = plain(text)
        found = next((name for name, words in _SCENES if re.search(rf"\b(?:{words})", flat)), "")
        if found:
            return "cyber" if future and found in ("ville", "ruines", "plaine") else found
    return "cyber" if future else "plaine"


def zone_of(place: dict[str, Any], scene: str) -> str:
    """Zone musicale : le décor « salle » sert autant au palais qu'au cachot, la musique les distingue."""
    if scene != "salle":
        return scene
    for text in (place.get("name"), place.get("description")):
        flat = plain(text)
        found = next((name for name, words in _ROOMS if re.search(rf"\b(?:{words})\b", flat)), "")
        if found:
            return found
    return "donjon"


# Décors génériques « Passe-partout <type>.jpg », pour un lieu sans image à son nom. Le premier mot reconnu dans le nom l'emporte :
# « La cave de l'auberge » est une cave.
_BACKDROPS = (
    ("chambre", r"chambres?|chambree|mansarde"), ("dortoir", r"dortoirs?"), ("cave", r"caves?|sous sols?"),
    ("cuisine", r"cuisines?"), ("cellier", r"celliers?|garde manger"), ("reserve", r"reserves?|remises?|debarras"),
    ("grenier", r"greniers?|combles"), ("couloir", r"couloirs?|etages?|corridors?|paliers?"), ("escalier", r"escaliers?"),
    ("bureau", r"bureaux?|etude|cabinet"), ("bibliotheque", r"bibliotheques?|archives|scriptorium"), ("salon", r"salons?|boudoir|parloir"),
    ("salle a manger", r"salle a manger|refectoire"), ("bains", r"bains?|salle de bains?|thermes|etuves?"), ("atelier", r"ateliers?"),
    ("laboratoire", r"laboratoires?|labo"), ("armurerie", r"armurerie|salle d armes|arsenal"),
    ("caserne", r"casernes?|corps de garde|poste de garde|salle des gardes"), ("cellule", r"cellules?|cachots?|geoles?|prisons?"),
    ("passage secret", r"passages?(?: secrets?)?|cachette"), ("arriere-salle", r"arriere salle"), ("ecurie", r"ecuries?|etables?"),
    ("grange", r"granges?|fenil"), ("entrepot", r"entrepots?|hangars?|docks?"), ("boutique", r"boutiques?|arriere boutique|echoppes?|magasins?"),
    ("apothicaire", r"apothicaire\w*|herboristerie"), ("forge", r"forges?"), ("taverne", r"tavernes?|auberges?"),
    ("chapelle", r"chapelles?|temples?|eglises?|autels?|sanctuaires?"), ("crypte", r"cryptes?|catacombes?|tombeaux?|caveaux?|mausolees?"),
    ("salle du trone", r"salle du trone"), ("grande salle", r"grande salle|chateaux?|manoirs?|palais"), ("tour", r"tours?|tourelle|observatoire"),
    ("tunnel", r"tunnels?|mines?|souterrains?|galeries?|boyaux?"), ("egouts", r"egouts?"), ("grotte", r"grottes?|cavernes?|antres?"),
    ("cabine", r"cabines?"), ("cale", r"cales?|soutes?"), ("tente", r"tentes?|pavillons?"), ("cabane", r"cabanes?|huttes?|chaumieres?"),
    ("infirmerie", r"infirmeries?|hospices?|hopital|dispensaires?"), ("ruelle", r"ruelles?|impasses?"),
    ("rue", r"rues?|places?|marches?|villages?|villes?|bourgs?"), ("cour", r"cours?|arriere cour"), ("jardin", r"jardins?|vergers?|potagers?"),
    ("balcon", r"balcons?|terrasses?"), ("toit", r"toits?|toitures?"), ("clairiere", r"clairieres?|forets?|bois|sous bois"),
    ("campement", r"campements?|camps?|bivouacs?"), ("route", r"routes?|chemins?|sentiers?"), ("quai", r"quais?|ports?|jetees?|pontons?"),
    ("pont", r"ponts?"), ("cimetiere", r"cimetieres?"), ("ruines", r"ruines?|vestiges"), ("ferme", r"fermes?"),
    ("rempart", r"remparts?|murailles?|chemin de ronde"),
)
# « À l'écart » : le coin tranquille dépend de l'endroit d'où l'on s'éloigne.
_NOOKS = {"taverne": "coin tranquille", "forge": "reserve", "ville": "ruelle", "foret": "clairiere", "grotte": "tunnel", "salle": "couloir",
          "ruines": "ruines", "plaine": "route"}


def backdrop_url(place: dict[str, Any], scene: str, light: str = "", genre: str = "") -> str:
    """Décor générique du type de pièce, toujours le même pour un même lieu. '' : la télé dessine le sien."""
    if re.search(rf"\b(?:{_FUTURE})", plain(genre)):
        return ""
    flat = plain(place.get("name"))
    if flat == "a l ecart":
        kind = _NOOKS.get(scene, "")
    else:
        found = [(m.start(), -len(m[0]), name) for name, words in _BACKDROPS if (m := re.search(rf"\b(?:{words})\b", flat))]
        kind = min(found)[2] if found else ""
    if not kind:
        return ""
    stem = f"Passe-partout {kind}"
    count = 0
    while media_url("decors", f"{stem} {count + 1}"):
        count += 1
    if count:
        stem += f" {int(hashlib.sha1(flat.encode()).hexdigest()[:8], 16) % count + 1}"
    # Peint de jour ou de nuit seulement : le crépuscule prend la nuit.
    return media_url("decors", stem, "nuit" if light in ("nuit", "crepuscule") else light)


def weather_of(text: str) -> str:
    flat = plain(text)
    for name, words in (("pluie", r"pluie|averse|orage|tempete"), ("neige", r"neige|blizzard|gel\b"),
                        ("brume", r"brume|brouillard")):
        if re.search(rf"\b(?:{words})", flat):
            return name
    return ""


def light_of(time_of_day: str) -> str:
    flat = plain(time_of_day)
    if re.search(r"nuit|minuit", flat):
        return "nuit"
    if re.search(r"crepuscule|soir", flat):
        return "crepuscule"
    if re.search(r"aube|aurore", flat):
        return "aube"
    return "jour"


_SPECIES = (
    ("gobelin", r"gobelins?|gobeline|goblins?|kobold|lutin"), ("nain", r"nains?|naine|gnomes?"), ("elfe", r"elfes?|elfique"),
    ("geant", r"geante?s?|ogres?|ogresse|trolls?|orques?|orcs?"),
    ("spectre", r"spectr\w+|fantomes?|esprits?|revenant"),
    ("ondine", r"ondines?|sirenes?|nymphe"), ("robot", r"robots?|androides?|drones?|automate|golem"),
    # « chasseur de loups » est un humain.
    ("bete", r"(?<!de )(?<!des )(?<!aux )(?:loups?|ours|araignees?|dragons?|betes?|creatures?|monstres?|rats?|pelicans?|chiens?)"),
)
_OUTFITS = (
    ("mage", r"mages?|magicien\w*|chamane?|sorcier\w*|mentor|kastromancien|cultiste|necromancien|oracle"),
    ("pretre", r"pretres?|pretresse|clercs?|pere|moine|soeur|inquisiteur"),
    ("pirate", r"pirates?|corsaires?|flibustier"),
    ("forgeron", r"forgeron\w*|mecanicien\w*|ingenieur\w*|artificier|docker|artisan"),
    ("tavernier", r"aubergiste|tenanci\w+|tavernier|serveu\w+|cuisini\w+"),
    ("soldat", r"gardes?|soldats?|capitaine|commandant|chevalier|mercenaire|guerri\w+|milice|marines?|armure|"
               r"gladiat\w+|chef|paladin\w*|barbare"),
    ("noble", r"dame|lady|seigneur|roi|reine|prince\w*|noble|emissaire|bourgmestre|baron\w*|comte\w*|maire"),
    ("herboriste", r"herboriste|apothicaire|guerisseu\w+|druide\w*|rodeu\w+"),
    ("ombre", r"voleu\w+|roublard\w*|espion\w*|informateur|contact|assassin|eclaireu\w+|bandit\w*|brigand|contrebandi\w+"),
    ("paysan", r"paysan\w*|fermi\w+|bergere?|pecheu\w+|villageoi\w+"),
    ("marchand", r"marchande?|courtier|negociant\w*|brocanteur|erudit\w*"),
)
_WOMAN = (r"humaine|naine|roublarde|magicienne|paladine|dame|lady|reine|pretresse|sorciere|geante|gladiatrice|femme|fille|mere|soeur|ondines|baronne|comtesse|"
          r"princesse|serveuse|voleuse|espionne|guerriere|marchande|fermiere|sirene|emissaire elfe|garde du corps de")


def _word(table: tuple, text: str, default: str) -> str:
    return next((name for name, words in table if re.search(rf"\b(?:{words})\b", text)), default)


def look_of(name: str, role: str = "", personality: str = "", voice: str = "") -> dict[str, Any]:
    """Traits du portrait dessiné, tirés de ce que le joueur sait déjà. Toujours les mêmes pour un même nom."""
    who = plain(f"{name} {role}")
    seed = int(hashlib.sha1(plain(name).encode()).hexdigest()[:8], 16)
    known = (next((v for v in VOICE_SPEAKERS if v["id"] == voice), None) or voice_bank.get(voice) or {}) if voice else {}
    gender = str(known.get("gender") or "").upper()[:1]
    woman = gender == "F" if gender else bool(re.search(rf"\b(?:{_WOMAN})\b", who))
    traits = plain(personality)
    return {
        "seed": seed,
        "species": _word(_SPECIES, who, "humain"),
        "outfit": _word(_OUTFITS, who, "voyageur"),
        "woman": woman,
        "old": bool(re.search(r"\b(?:vieux|vieille|vieil|age|agee|mentor)\b", who)),
        "mood": "dur" if re.search(r"bourru|froid|cruel|colerique|hostile|mefian|glacial|dangereux|taciturne", traits)
        else "vif" if re.search(r"exuberant|blagueur|sarcasti|nerveux|ruse|charismatique", traits) else "calme",
    }


_FIGHTER = ("id", "name", "kind", "x", "y", "hp", "hp_max", "alive", "held_by", "fled", "fleeing", "yielded", "image")


def person(pid: str, name: str, genre: str, title: str = "", *, color: str = "", personality: str = "", voice: str = "",
           known: bool = True) -> dict[str, Any]:
    """Fiche visuelle d'un personnage. Un inconnu de la table n'a que son titre : son nom viendra quand il parlera."""
    return {
        "id": pid or plain(name), "name": name if known else title or visible.NEUTRAL, "role": title if known else "",
        "color": color or "#d4a853", "image": hero_url("portraits", pid) or face_url("portraits", name, genre),
        "cutout": hero_url("silhouettes", pid) or face_url("silhouettes", name, genre),
        # Le dessin suit le titre public : un vrai rôle encore caché se lirait sur le visage.
        "look": look_of(name, title, personality, voice),
    }


def cast_of(snap: dict[str, Any], genre: str) -> dict[str, list[dict[str, Any]]]:
    """Qui est dans la scène, d'après le moteur et jamais d'après le récit."""
    heroes = [person(p["id"], p["name"], genre, f"{p.get('race', '')} {p.get('archetype', '')}".strip(),
                     color=p.get("avatar_color", ""))
              # Le portrait peint pour ce héros passe avant une image trouvée à son nom.
              | {k: v for k, v in (("cutout", p.get("cutout")), ("image", p.get("portrait") or p.get("image"))) if v}
              | {"out": int(p.get("hp", 1)) <= 0}
              for p in snap.get("players") or []]
    npcs = [person(n["id"], n["name"], genre, n.get("title") or visible.title(n), color=n.get("avatar_color", ""),
                   personality=n.get("personality", ""), voice=n.get("voice_speaker", ""), known=bool(n.get("met_by_party")))
            for n in snap.get("present_npcs") or [] if not visible.unnoticed(n)]
    return {"heroes": heroes, "npcs": npcs}


def view_of(snap: dict[str, Any]) -> dict[str, Any]:
    """Résumé envoyé à la télé. Liste blanche : aucun texte du scénario n'y entre par défaut."""
    camp = snap["campaign"]
    here = snap.get("current_location") or {}
    combat = snap.get("combat") or {}
    genre = f"{camp.get('genre', '')} {camp.get('title', '')}"
    scene = scene_of(here, genre)
    light = light_of(camp.get("time_of_day", ""))
    view: dict[str, Any] = {
        "campaign": {"id": camp["id"], "title": camp["title"]},
        "place": {"id": here.get("id", ""), "name": here.get("name", ""), "scene": scene,
                  "image": media_url("decors", here.get("name", ""), light) or backdrop_url(here, scene, light, genre)},
        "clock": f"Jour {camp.get('day', 1)} · {camp.get('time_formatted') or camp.get('time_of_day', '')}",
        "light": light,
        "weather": weather_of(camp.get("weather", "")),
        "music": "combat" if combat.get("active") else zone_of(here, scene),
        "cast": cast_of(snap, genre),
        "combat": None,
        "ending": snap.get("ending"),
        "atlas": snap.get("atlas"),
        "goal": (snap.get("guide") or {}).get("goal", ""),
        "ways": [w["name"] for w in (snap.get("guide") or {}).get("ways") or []],
        "more": bool((snap.get("guide") or {}).get("more")),
    }
    if combat.get("active") and combat.get("map"):
        grid = combat["map"]
        view["combat"] = {
            "map": {k: grid.get(k) for k in ("w", "h", "theme", "blocked", "image")}
            | {"bystanders": [{k: b.get(k) for k in ("name", "x", "y", "image")} for b in grid.get("bystanders") or []]},
            "round": combat.get("round", 1),
            "turn_index": combat.get("turn_index", 0),
            "combatants": [{k: c[k] for k in _FIGHTER if k in c} for c in combat.get("combatants") or []],
        }
    return view


# ===================== FICHIERS PERSONNELS =====================


_listings: dict[Path, tuple[int, list[Path]]] = {}


def _media_files(kind: str) -> list[Path]:
    """Fichiers du dossier, relus seulement quand il change : chaque état de la partie cherche une quinzaine de visages."""
    folder = MEDIA_DIR / kind
    try:
        stamp = folder.stat().st_mtime_ns
    except OSError:
        return []
    # Deux images posées au même instant ont la même date : un dossier tout juste modifié est toujours relu.
    if _listings.get(folder, (0, []))[0] != stamp or time.time_ns() - stamp < 2_000_000_000:
        _listings[folder] = (stamp, sorted(
            p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in MEDIA_KINDS[kind]))
    return _listings[folder][1]


def _url(kind: str, path: Path) -> str:
    from urllib.parse import quote

    return f"/tv/media/{kind}/{quote(path.name)}?v={int(path.stat().st_mtime)}"


def media_url(kind: str, name: str, light: str = "") -> str:
    """Image déposée dans data/tele, reconnue à son nom de fichier (« Bram l'Aubergiste.png »).

    « Le Vieux Moulin (nuit).jpg » remplace « Le Vieux Moulin.jpg » quand la partie en est à ce moment du jour.
    """
    wanted = plain(name)
    if not wanted:
        return ""
    files = {plain(p.stem): p for p in reversed(_media_files(kind))}
    match = files.get(f"{wanted} {light}") if light else None
    match = match or files.get(wanted)
    return _url(kind, match) if match else ""


@lru_cache(maxsize=128)
def thumbnail(path: Path, _stamp: int) -> bytes:
    """Vignette carrée d'un décor, pour la carte : quinze images entières satureraient le Fire Stick."""
    from PIL import Image, ImageOps

    with Image.open(path) as img:
        img.draft("RGB", (480, 480))
        small = ImageOps.fit(img.convert("RGB"), (240, 240))
    out = io.BytesIO()
    small.save(out, "JPEG", quality=82)
    return out.getvalue()


def hero_stem(hero_id: str) -> str:
    return f"Héros {re.sub(r'[^A-Za-z0-9_-]', '', hero_id)}"


def hero_url(kind: str, hero_id: str) -> str:
    """Image d'un héros, rangée à son identifiant : deux héros du même nom ne se partagent pas un visage."""
    return media_url(kind, hero_stem(hero_id)) if hero_id else ""


# Figurants que l'histoire fait surgir sans prénom : « Premier garde », « Garde1 », « Villageoise ».
_EXTRAS = (
    ("trottemenu", r"trottemenus?"),
    ("invitee", r"invitee|convive masquee|danseuse"),
    ("invite", r"invites?|convives?|danseur|musicien"),
    ("servante", r"servante|soubrette|lingere"),
    ("valet", r"valets?|laquais|majordome|serviteur|cocher"),
    ("cuisinier", r"cuisiniers?|marmitons?|patissier|rotisseur"),
    ("garde", r"gardes?|soldats?|milicien|sentinelle|patrouilleur"),
    ("brigand", r"brigands?|bandits?|pillards?|voleur|malfrat|contrebandier"),
    ("villageoise", r"villageoise|paysanne|habitante|passante|cliente"),
    ("villageois", r"villageois|paysan|habitant|passant|client|marin|docker|pecheur"),
)
_RANKS = {"premier": 1, "premiere": 1, "deuxieme": 2, "second": 2, "seconde": 2, "troisieme": 3, "quatrieme": 4}
_LEADS = {"le", "la", "un", "une", "autre", "jeune", "vieux", "vieille", "grand", "grande"}


def face_url(kind: str, name: str, genre: str = "") -> str:
    """Image d'un personnage : la sienne, sinon celle d'un figurant du même métier, toujours la même pour un même nom.

    Un personnage qui a un prénom n'emprunte jamais le visage d'un figurant.
    """
    if url := media_url(kind, name) or media_url(kind, re.sub(r"\s*#?\d+$", "", name or "")):
        return url
    if re.search(rf"\b(?:{_FUTURE})", plain(genre)):
        return ""
    words = re.sub(r"(?<=[a-z])(?=\d)", " ", plain(name)).split()
    trade = _word(_EXTRAS, " ".join(words), "")
    # « Garde borgne » est un figurant ; « Garde Perrine » et « Perrine la villageoise » ont un prénom.
    plain_start = words and (words[0] in _RANKS or words[0] in _LEADS or _word(_EXTRAS, words[0], ""))
    if not trade or not plain_start or any(w[:1].isupper() and not _word(_EXTRAS, plain(w), "") for w in name.split()[1:]):
        return ""
    count = sum(plain(p.stem).startswith(f"passe partout {trade} ") for p in _media_files(kind))
    if not count:
        return ""
    rank = next((_RANKS.get(w) or int(w) for w in words if w in _RANKS or w.isdigit()), None)
    if rank is None:
        rank = int(hashlib.sha1(plain(name).encode()).hexdigest()[:8], 16)
    return media_url(kind, f"Passe-partout {trade} {(rank - 1) % count + 1}")


def battle_ground(place: str, theme: str, genre: str = "") -> str:
    """Fond peint du lieu, sinon un fond passe-partout du même genre. Vide : la carte dessine le terrain."""
    if url := media_url("cartes", place):
        return url
    future = bool(re.search(rf"\b(?:{_FUTURE})", plain(genre)))
    # Une rue pavée n'a rien à faire dans une mégalopole ; une forêt ou une grotte vont partout.
    built = future and theme in ("ville", "interieur", "route")
    return media_url("cartes", f"Passe-partout {theme}{' futur' if built else ''}")


def music_library() -> dict[str, list[str]]:
    """Morceaux de chaque zone : ceux du MJ pour la zone, sinon pour son ambiance, sinon celui fourni.

    « foret lac - Titre.ogg » sert aux deux zones ; sans tiret, seul le premier mot compte (« combat 2.mp3 »).
    """
    own: dict[str, list[str]] = {}
    for path in _media_files("musiques"):
        tags, dash, _ = path.stem.partition(" - ")
        words = plain(tags).split()
        for tag in dict.fromkeys(words if dash else words[:1]):
            own.setdefault(tag, []).append(_url("musiques", path))
    return {
        zone: own.get(zone) or own.get(mood) or [f"/static/ambiances/{mood}.ogg"]
        for zone, mood in ZONES.items()
    }


# ===================== TÉLÉS AUTORISÉES =====================


class Pairing:
    """La télé reçoit un jeton, affiche un code, et n'a accès à rien tant que le MJ n'a pas validé ce code."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pending: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def approved(self) -> list[str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [d for d in data if isinstance(d, str)] if isinstance(data, list) else []

    def _save(self, digests: list[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(digests), encoding="utf-8")

    def is_approved(self, token: str) -> bool:
        return bool(token) and self._digest(token) in self.approved()

    def _expire(self) -> None:
        limit = time.time() - PENDING_TTL
        self.pending = {d: p for d, p in self.pending.items() if p["at"] > limit}

    def code_for(self, token: str) -> str:
        self._expire()
        return self.pending.get(self._digest(token), {}).get("code", "") if token else ""

    def request(self, ip: str) -> tuple[str, str]:
        self._expire()
        # Une télé qui recharge la page remplace sa propre demande, elle n'en empile pas.
        self.pending = {d: p for d, p in self.pending.items() if p["ip"] != ip}
        if len(self.pending) >= MAX_PENDING:
            raise HTTPException(status_code=429, detail="Trop de télés en attente. Réessayez dans quelques minutes.")
        used = {p["code"] for p in self.pending.values()}
        code = next(c for c in iter(lambda: f"{secrets.randbelow(10000):04d}", None) if c not in used)
        token = secrets.token_urlsafe(24)
        self.pending[self._digest(token)] = {"code": code, "ip": ip, "at": time.time()}
        return token, code

    def approve(self, code: str) -> bool:
        self._expire()
        digest = next((d for d, p in self.pending.items() if p["code"] == code), None)
        if not digest:
            return False
        del self.pending[digest]
        self._save((self.approved() + [digest])[-10:])
        return True

    def forget_all(self) -> None:
        self.pending.clear()
        self._save([])


# ===================== DIFFUSION =====================


class Screens:
    """Télés connectées. Chacune a sa file : une télé lente ne retarde jamais la partie."""

    def __init__(self) -> None:
        self.queues: dict[asyncio.Queue, Callable[[], None]] = {}
        self.audio_ready: set[asyncio.Queue] = set()
        self.campaign_id = ""
        self.show: str = "auto"  # auto | decor | carte
        self.music = True
        self.volume = 60
        self.snapshot: Callable[[str], dict[str, Any]] | None = None
        self.latest: Callable[[], str] = lambda: ""
        self.genre: Callable[[str], str] = lambda _cid: ""
        self._said: set[str] = set()

    def options(self) -> dict[str, Any]:
        return {"type": "options", "show": self.show, "music": self.music, "volume": self.volume}

    def send(self, event: dict[str, Any]) -> bool:
        played_on_tv = False
        for queue, drop in list(self.queues.items()):
            try:
                if event.get("pcm_b64") and queue not in self.audio_ready:
                    queue.put_nowait({k: v for k, v in event.items() if k != "pcm_b64"})
                else:
                    queue.put_nowait(event)
                    played_on_tv |= bool(event.get("pcm_b64"))
            except asyncio.QueueFull:
                self.queues.pop(queue, None)
                self.audio_ready.discard(queue)
                drop()
        return played_on_tv

    def current_view(self) -> dict[str, Any] | None:
        cid = self.campaign_id or self.latest()
        try:
            return view_of(self.snapshot(cid)) if cid and self.snapshot else None
        except ValueError:
            return None

    def follow(self, campaign_id: str) -> None:
        """La télé suit la partie ouverte sur le PC."""
        if campaign_id == self.campaign_id:
            return
        self.campaign_id = campaign_id
        self._said.clear()
        if self.queues:
            self.send({"type": "stop"})
            if view := self.current_view():
                self.send({"type": "view", "view": view})

    def publish(self, campaign_id: str, payload: dict[str, Any]) -> bool:
        """Traduit un évènement de la partie en évènement télé. Ne lève jamais : la partie passe avant l'écran."""
        if not self.queues or campaign_id != (self.campaign_id or self.latest()):
            return False
        routed = False
        try:
            for event in self._translate(payload):
                routed |= self.send(event)
        except Exception:  # pragma: no cover - filet de sécurité
            import logging

            logging.getLogger("chroniques.tv").exception("Évènement ignoré par l'écran télé")
        return routed

    def _translate(self, evt: dict[str, Any]) -> list[dict[str, Any]]:
        kind = evt.get("type")
        out: list[dict[str, Any]] = []
        if kind == "voice_stop" or kind == "turn_undone":
            self._said.clear()
            out.append({"type": "stop"})
        if isinstance(evt.get("state"), dict):
            out.append({"type": "view", "view": view_of(evt["state"])})
        if kind == "voice_pcm_chunk":
            size = len(evt.get("pcm_b64") or "") * 3 // 4  # PCM 16 bits mono
            key = f"{evt.get('utterance_id') or evt.get('message_id')}"
            self._said.add(f"{evt.get('message_id')}:{evt.get('sentence_index', 0)}")
            sr = int(evt.get("sr") or 24000)
            speech = self._speech(evt, key, size / 2 / max(1, sr))
            speech.update(pcm_b64=evt.get("pcm_b64"), sr=sr, fx=evt.get("fx") or "none")
            out.append(speech)
        elif kind == "voice_ready" and not evt.get("already_streamed"):
            line = f"{evt.get('message_id')}:{evt.get('chunk_index', 0)}"
            if evt.get("text") and line not in self._said:
                self._said.add(line)
                out.append(self._speech(evt, line, self._reading_time(evt["text"])))
        elif kind == "message_stream_end" and not settings.get("tts_enabled", True):
            msg = evt.get("message") or {}
            if msg.get("text"):
                out.append(self._speech(msg, str(msg.get("id")), self._reading_time(msg["text"])))
        elif kind == "message" and (evt.get("message") or {}).get("role") == "player":
            # Le héros qui vient d'agir passe au premier plan, face à celui qui lui répondra.
            out.append({"type": "hero", "id": str(evt["message"].get("speaker_id") or "")})
            if calls.hung_up(str(evt["message"].get("text") or "")):
                out.append({"type": "hangup"})
        elif kind == "mechanics" and evt.get("rolls"):
            out.append({"type": "rolls", "rolls": [
                {k: r.get(k) for k in ("label", "expression", "total", "dc", "success",
                                       "is_critical_success", "is_critical_failure")}
                for r in evt["rolls"][-3:] if isinstance(r, dict)]})
        return out

    @staticmethod
    def _reading_time(text: str) -> float:
        return max(2.0, len(text) / 14)

    def _speech(self, evt: dict[str, Any], key: str, seconds: float) -> dict[str, Any]:
        speaker_id = str(evt.get("speaker_id") or "")
        name = str(evt.get("speaker_name") or "")
        ended = {"hangup": True} if calls.hung_up(str(evt.get("text") or "")) else {}
        return {**ended, "type": "speech", "key": key, "seconds": round(seconds, 3), "text": str(evt.get("text") or ""),
                "speaker": self._speaker(speaker_id, name)}

    def _speaker(self, speaker_id: str, name: str) -> dict[str, Any] | None:
        """Fiche visuelle de celui qui parle. None pour le narrateur, qui n'a pas de visage."""
        if not name or speaker_id in ("narrator", "gm", "") and plain(name) in ("maitre du jeu", "narrateur", "mj"):
            return None
        if heard := calls.kind(speaker_id):
            return {**person(speaker_id, name, "", {"phone": "Au téléphone", "speaker": "Haut-parleur"}[heard]), "image": "", "cutout": "", "call": heard}
        npc = (self.find_npc(speaker_id) if speaker_id else None) or {}
        genre = self.genre(self.campaign_id or self.latest())
        return person(speaker_id, name, genre, npc.get("title", visible.title(npc)), color=npc.get("avatar_color", ""),
                      personality=npc.get("personality", ""), voice=npc.get("voice_speaker", ""))

    find_npc: Callable[[str], dict[str, Any] | None] = staticmethod(lambda _id: None)


pairing = Pairing(CERTS_DIR / "teles.json")
screens = Screens()


# ===================== ROUTES =====================

router = APIRouter()

# Ouvertes sans clé : elles vérifient elles-mêmes le jeton de la télé (ou que l'appel vient du PC).
_OPEN = [
    ("GET", re.compile(r"/tv")),
    ("GET", re.compile(r"/tv/media/[a-z]+/[^/]+")),
    ("POST", re.compile(r"/api/tv/pair")),
    ("GET", re.compile(r"/api/tv/status")),
    ("GET", re.compile(r"/api/studio")),
    ("WS", re.compile(r"/ws-tv")),
]


def is_open(method: str, path: str) -> bool:
    return any(m == ("GET" if method == "HEAD" else method) and rx.fullmatch(path) for m, rx in _OPEN)


def tv_only(app: Any) -> Any:
    """Application réduite à l'écran télé, pour le port HTTP visible du réseau. Tout le reste y est introuvable."""

    async def wrapped(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"] in ("/", ""):
            scope = {**scope, "path": "/tv", "raw_path": b"/tv"}
        path = scope.get("path", "")
        method = "WS" if scope["type"] == "websocket" else scope.get("method", "")
        if is_open(method, path) or (method in ("GET", "HEAD") and path.startswith("/static/")):
            await app(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 4404})
        else:
            await Response("Introuvable", status_code=404)(scope, receive, send)

    return wrapped


def port_free(port: int) -> bool:
    """uvicorn arrête tout le programme si son port est pris : on vérifie avant, la télé reste facultative."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def _token(cookie_header: str) -> str:
    jar = SimpleCookie()
    try:
        jar.load(cookie_header or "")
    except Exception:
        return ""
    return jar[COOKIE].value if COOKIE in jar else ""


def _allowed(conn: Request | WebSocket) -> bool:
    return bool(getattr(conn.state, "is_gm", False)) or pairing.is_approved(_token(conn.headers.get("cookie", "")))


def _host_only(request: Request) -> None:
    if not getattr(request.state, "is_gm", False):
        raise HTTPException(status_code=403, detail="Réservé au PC de la table.")


@router.get("/tv")
async def tv_page() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "tv.html"), headers={"Cache-Control": "no-cache"})


@router.post("/api/tv/pair")
async def tv_pair(request: Request, response: Response) -> dict[str, Any]:
    if _allowed(request):
        return {"approved": True, "code": ""}
    code = pairing.code_for(_token(request.headers.get("cookie", "")))
    if not code:
        token, code = pairing.request(request.client.host if request.client else "")
        response.set_cookie(COOKIE, token, max_age=365 * 86400, httponly=True, samesite="lax")
    return {"approved": False, "code": code}


@router.get("/api/tv/status")
async def tv_status(request: Request) -> dict[str, Any]:
    return {"approved": _allowed(request), "code": pairing.code_for(_token(request.headers.get("cookie", "")))}


@router.get("/tv/media/{kind}/{name}")
async def tv_media(request: Request, kind: str, name: str, mini: bool = False) -> Response:
    # Un téléphone de la table affiche aussi le fond de la carte de combat.
    if not (_allowed(request) or getattr(request.state, "has_key", False)):
        raise HTTPException(status_code=401, detail="Télé non autorisée.")
    # On cherche le nom dans la liste du dossier : un chemin fabriqué ne correspond à rien.
    match = next((p for p in _media_files(kind) if p.name == name), None) if kind in MEDIA_KINDS else None
    if not match:
        raise HTTPException(status_code=404, detail="Fichier introuvable")
    if mini:
        return Response(await asyncio.to_thread(thumbnail, match, match.stat().st_mtime_ns), media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=86400"})
    return FileResponse(str(match), headers={"Cache-Control": "max-age=86400"})


class ApproveRequest(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")


class OptionsPatch(BaseModel):
    show: Literal["auto", "decor", "carte"] | None = None
    music: bool | None = None
    volume: int | None = Field(default=None, ge=0, le=100)


@router.get("/api/tv/host")
async def tv_host(request: Request) -> dict[str, Any]:
    _host_only(request)
    pairing._expire()
    return {
        "enabled": bool(settings.get("lan_enabled", True)) and screens_port.open,
        "address": f"{get_lan_ip()}:{screens_port.number}",
        "pending": [p["code"] for p in pairing.pending.values()],
        "known": len(pairing.approved()),
        "connected": len(screens.queues),
        "voice_ready": bool(screens.audio_ready),
        "media_dir": str(MEDIA_DIR),
        **{k: v for k, v in screens.options().items() if k != "type"},
    }


@router.post("/api/tv/approve")
async def tv_approve(request: Request, req: ApproveRequest) -> dict[str, Any]:
    _host_only(request)
    if not pairing.approve(req.code):
        raise HTTPException(status_code=404, detail="Ce code n'est affiché sur aucune télé, ou il a expiré.")
    return {"approved": True}


@router.post("/api/tv/forget")
async def tv_forget(request: Request) -> dict[str, Any]:
    _host_only(request)
    pairing.forget_all()
    for queue, drop in list(screens.queues.items()):
        screens.queues.pop(queue, None)
        screens.audio_ready.discard(queue)
        drop()
    return {"known": 0}


@router.patch("/api/tv/options")
async def tv_options(request: Request, patch: OptionsPatch) -> dict[str, Any]:
    _host_only(request)
    for key, value in patch.model_dump(exclude_none=True).items():
        setattr(screens, key, value)
    screens.send(screens.options())
    return screens.options()


class _Port:
    """Port réellement ouvert par le lanceur (fermé si l'accès Wi-Fi est coupé ou le port déjà pris)."""

    number = int(settings.get("tv_port", 8001))
    open = False


screens_port = _Port()


@router.websocket("/ws-tv")
async def tv_socket(ws: WebSocket) -> None:
    if not _allowed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)

    async def listen() -> None:
        while True:
            signal = await ws.receive_text()
            if signal == "voice_on":
                screens.audio_ready.add(queue)
            elif signal == "voice_off":
                screens.audio_ready.discard(queue)

    async def talk() -> None:
        while True:
            await ws.send_json(await queue.get())

    tasks = [asyncio.create_task(listen()), asyncio.create_task(talk())]
    screens.queues[queue] = lambda: [t.cancel() for t in tasks]
    queue.put_nowait({"type": "hello", "music": music_library()})
    queue.put_nowait(screens.options())
    if view := screens.current_view():
        queue.put_nowait({"type": "view", "view": view})
    try:
        # Une télé fermée ou trop lente termine l'une des deux tâches ; l'autre n'a plus lieu d'être.
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        screens.queues.pop(queue, None)
        screens.audio_ready.discard(queue)
        for task in tasks:
            task.cancel()
    done, _ = await asyncio.wait(tasks)
    for task in done:
        if not task.cancelled():
            task.exception()  # déconnexion ordinaire : rien à signaler
    if ws.client_state is WebSocketState.CONNECTED:
        try:
            await ws.close()
        except RuntimeError:
            pass  # la télé est partie entre-temps
