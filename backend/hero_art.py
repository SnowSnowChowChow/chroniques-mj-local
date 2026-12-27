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

from . import build_images, tv
from .config import DB_PATH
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
WEAPONS = (
    (r"hach\w*", "an axe"), (r"dagues?|couteaux?|poignards?", "a dagger"), (r"arbaletes?", "a crossbow"),
    (r"arcs?", "a bow"), (r"masses?|gourdins?|massues?", "a mace"), (r"marteaux?|maillets?", "a hammer"),
    (r"lances?|hallebardes?|piques?", "a spear"), (r"batons?|baguettes?|sceptres?", "a wooden staff"),
    (r"epees?|rapieres?|lames?|sabres?|cimeterres?", "a sword"), (r"pistolets?|fusils?|blasters?", "a firearm"),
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

START_S, EACH_S, WAKE_S = 15.0, 18.0, 12.0  # premières estimations, remplacées par les durées mesurées
IMAGE_LIMIT_S = 90
MAX_WAIT_S = 240  # au-delà, la partie passe avant les portraits
KEEP_OPEN_S = 45  # le peintre reste prêt un moment : un autre joueur finit souvent sa fiche juste après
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


def order(player: dict[str, Any], genre: str = "") -> dict[str, Any]:
    """Commande passée au peintre, à partir de ce que le joueur a écrit sur sa fiche."""
    future = bool(re.search(rf"\b(?:{tv._FUTURE})", tv.plain(genre)))
    name, body = _species(player.get("race", ""))
    race, job = _clean(player.get("race"), 40), _clean(player.get("archetype"), 40)
    flat = tv.plain(job)
    dress = next((d for words, d in CLASSES if re.search(rf"\b(?:{words})\b", flat)), "")
    if future or not dress:
        dress = f"an adventurer whose trade is « {job or 'aventurier'} », dressed accordingly"
    bag = player.get("inventory") or []
    held = next((tv.plain(i.get("name", "")) for i in bag if i.get("kind") == "weapon" and i.get("equipped")), "")
    weapon = next((w for words, w in WEAPONS if re.search(rf"\b(?:{words})\b", held)), "")
    armor = next((_clean(i.get("name"), 40) for i in bag if i.get("kind") == "armor"), "")
    look, past = _english(_clean(player.get("look"), 200)), _clean(player.get("backstory"), 240)
    parts = [f"One single adult {_gender(player)} hero, {body or f'of the species « {race} »'}, {dress}."]
    if look:
        parts.append(f"Most important, exact appearance: {look}.")
    if armor:
        parts.append(f"Wearing: {armor}.")
    if weapon:
        parts.append(f"Holding {weapon} low in front of the body, below the shoulders.")
    if past:
        parts.append(f"Background in French, only for mood and attitude: {past}.")
    parts.append("Fully clothed with the chest covered, head and face fully visible.")
    greens = name in ("gobelin", "orc", "drakeide") or re.search(r"\b(?:vert\w*|emeraude|druid\w*|rodeu\w*)\b", tv.plain(f"{job} {look} {player.get('look', '')} {race}"))
    key = "magenta" if greens else "green"
    style = STYLE.format(world="Dark science-fiction" if future else "Dark fantasy", key=key)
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
        self.gate = asyncio.Lock()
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

            if llama_service.active_backend() == "llama_cpp" and llama_service.is_loaded():
                if self.started(campaign_id):
                    return  # partie en cours : peint au prochain lancement, ou quand le MJ le demande
                self._launch(campaign_id, [player], swap=True)
            else:
                self._launch(campaign_id, [player])
        except Exception:
            logger.exception("Portrait non commandé")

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
                await llama_service.ensure_running()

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
            while step := next((s for s in self.steps if s["state"] == "attente"), None):
                began = time.time()
                step.update(state="peinture", began=began)
                try:
                    await self._quiet_voice()
                    cold = not self.painter.ready
                    await asyncio.to_thread(self.painter.open)
                    item = order(step["player"], step["genre"])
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
            if swap:
                await self._release()
            self.busy = False
            if not swap and not self.stopped:
                self.closing = asyncio.get_running_loop().create_task(self._close_later())
        if swap and any(s["state"] == "attente" for s in self.steps):  # arrivé pendant le rangement
            await self._run(True)
        elif swap:
            await llama_service.ensure_running()

    async def _quiet_voice(self) -> None:
        """La voix occupe aussi la carte : elle attend que le peintre ait rangé ses affaires."""
        if self.voice_hold is None:
            from .tts_service import tts_service

            self.voice_hold = threading.Event()
            await asyncio.to_thread(tts_service.make_room, self.voice_hold)

    async def _release(self) -> None:
        try:
            await asyncio.to_thread(self.painter.close)
        finally:
            if self.voice_hold:
                self.voice_hold.set()
                self.voice_hold = None

    async def _close_later(self) -> None:
        await asyncio.sleep(KEEP_OPEN_S)
        if not self.busy:
            await self._release()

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
        for task in (self.task, self.closing):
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

        heroes += [sheet(h) for h in READY_HEROES]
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
            item = order(who)
            paint_hero(painter, item, zlib.crc32(stem.encode()) + (int(began) if args.redo else 0), stem)
            print(f"[{n}/{len(todo)}] {stem} {who.get('name', '')} ({time.time() - began:.0f} s)", flush=True)
    finally:
        painter.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
