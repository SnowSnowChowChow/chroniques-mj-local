"""RELIRE : toute réponse du MJ est contrôlée avant d'être dite ou affichée.

Deux contrôles, sur le processeur : le correcteur français de Windows trouve les mots inventés, un petit modèle français
entraîné sur les vraies erreurs du MJ trouve les phrases absurdes. Une réponse refusée est refaite une seule fois, plus
sagement, et la moins mauvaise des deux est gardée. Rien n'est appliqué au jeu avant ce choix. Si un contrôle manque ou
tombe en panne, la réponse passe : le jeu ne s'arrête jamais pour ça.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, AsyncIterator, Callable

from . import srd
from .config import DATA_DIR, MODELS_DIR, settings

logger = logging.getLogger("chroniques.relecture")
LIMIT = 0.5  # au-dessus, la réponse est refusée
COOLER = 0.4  # température de la seconde tentative
MODEL = MODELS_DIR / "juge_mj"
REFUSED = DATA_DIR / "erreurs_mj" / "refusees.jsonl"  # Pour vérifier plus tard si chaque refus était mérité.
_worker = ThreadPoolExecutor(1, thread_name_prefix="relecture")  # Le correcteur de Windows veut toujours le même fil.
_speller: Any = None
_judge: Any = None
_words = ""
_META = re.compile(r"\[\s*(?:STATE|MEMORY|SUGGESTIONS?)\b", re.I)
# Mots du jeu que le juge, nourri de français ordinaire, prend pour des erreurs : il lit leur équivalent courant.
_PLAIN = {"stim": "remède", "stims": "remèdes", "cyberdeck": "clavier", "cyberdecks": "claviers"}
_DICE = re.compile(r"\[\s*(?:ROLL|JET|COMBAT_)", re.I)


class _Speller:
    """Correcteur orthographique de Windows (fr-FR), appelé sans rien installer."""

    def __init__(self) -> None:
        import ctypes as C
        import uuid
        from ctypes import wintypes as W

        def guid(s: str) -> Any:
            return (C.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)

        self.C, self.W = C, W
        self.ole = ole = C.OleDLL("ole32")
        ole.CoInitializeEx(None, 0)
        factory, self.checker = C.c_void_p(), C.c_void_p()
        ole.CoCreateInstance(guid("7AB36653-1796-484B-BDFA-E74F1DB7C1DC"), None, 1,
                             guid("8E018A9D-2415-4677-BF08-794EA61F94BB"), C.byref(factory))
        if self._call(factory, 5, (C.c_wchar_p, C.c_void_p), "fr-FR", C.byref(self.checker)) or not self.checker:
            raise OSError("Le français n'est pas installé dans le correcteur de Windows.")
        self._call(factory, 2, ())

    def _call(self, obj: Any, slot: int, types: tuple[Any, ...], *args: Any) -> int:
        C = self.C
        table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p))).contents
        return C.WINFUNCTYPE(C.c_long, C.c_void_p, *types)(table[slot])(obj, *args)

    def close(self) -> None:
        self._call(self.checker, 2, ())
        self.ole.CoUninitialize()

    def faults(self, text: str) -> list[str]:
        C, found, errors = self.C, [], self.C.c_void_p()
        if self._call(self.checker, 4, (C.c_wchar_p, C.c_void_p), text, C.byref(errors)) or not errors:
            return []
        while True:
            one = C.c_void_p()
            if self._call(errors, 3, (C.c_void_p,), C.byref(one)) or not one:
                break
            start, size = self.W.ULONG(), self.W.ULONG()
            self._call(one, 3, (C.c_void_p,), C.byref(start))
            self._call(one, 4, (C.c_void_p,), C.byref(size))
            self._call(one, 2, ())
            found.append(text[start.value:start.value + size.value])
        self._call(errors, 2, ())
        return found


class _Judge:
    def __init__(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.torch = torch
        self.tokens = AutoTokenizer.from_pretrained(str(MODEL), local_files_only=True)
        self.model = AutoModelForSequenceClassification.from_pretrained(str(MODEL), local_files_only=True).eval()

    def scores(self, texts: list[str]) -> list[float]:
        with self.torch.inference_mode():
            batch = self.tokens(texts, return_tensors="pt", padding=True, truncation=True, max_length=256)
            return self.model(**batch).logits.softmax(-1)[:, 1].tolist()


def spoken(raw: str) -> list[str]:
    """Ce que la table va entendre : sans les balises ni la fiche de fin de tour."""
    raw = _META.split(raw)[0]
    return [" ".join(p.split()) for p in re.split(r"\[[^\]]*\]", raw) if len(p.split()) > 2]


def invented(texts: list[str], known: str, faults: Callable[[str], list[str]]) -> list[str]:
    """Mots inconnus du français, sauf les noms propres et les mots que le scénario emploie lui-même."""
    low, out = known.casefold(), []
    for text in texts:
        for word in faults(text.replace("…", ".")):
            word = word.strip("'’.")
            if not re.search(r"[a-zà-ÿ]", word) or word[:1].isupper() or word.casefold() in low:
                continue
            if "-" in word and not any(faults(p) for p in word.split("-") if len(p) > 2):
                continue  # « Lâchez-moi » : chaque morceau est bon.
            out.append(word)
    return out


def plain(text: str) -> str:
    return re.sub(r"\b(?:stim|cyberdeck)s?\b", lambda m: _PLAIN[m[0].casefold()], text, flags=re.I)


def _game_words() -> str:
    """Pouvoirs, matériel et drogues du jeu : « taser » et « nanites » sont inconnus de Windows, pas des joueurs."""
    global _words
    if not _words:
        _words = f"{srd.POWERS} {srd.CLASSES}".casefold()
    return _words


def note(first: str, mark: float, second: str, kept: str) -> None:
    """Garde les deux versions d'une réponse refusée. Une panne d'écriture ne gêne pas la partie."""
    try:
        REFUSED.parent.mkdir(parents=True, exist_ok=True)
        with REFUSED.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"quand": time.strftime("%Y-%m-%d %H:%M:%S"), "note": round(mark, 2), "refusee": spoken(first), "seconde": spoken(second),
                                  "gardee": "seconde" if kept == second else "refusee"}, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("Réponse refusée non enregistrée : %s", exc)


def _load() -> None:
    global _speller, _judge
    if _speller is None:
        try:
            _speller = _Speller() if sys.platform == "win32" else False
        except Exception as exc:
            _speller = False
            logger.warning("Correcteur français indisponible : %s", exc)
    if _judge is None:
        try:
            _judge = _Judge() if (MODEL / "config.json").exists() else False
        except Exception as exc:
            _judge = False
            logger.warning("Juge des réponses indisponible : %s", exc)


def _score(raw: str, known: str) -> float:
    _load()
    texts = spoken(raw)
    if not texts:
        return 0.0
    try:
        words = invented(texts, f"{known} {_game_words()}", _speller.faults) if _speller else []
        worst = max(_judge.scores([plain(t) for t in texts])) if _judge else 0.0
    except Exception as exc:
        logger.warning("Relecture impossible, la réponse passe : %s", exc)
        return 0.0
    if words:
        logger.info("Mots inconnus : %s", words)
    return worst + (1.0 if words else 0.0)


def _close() -> None:
    """Rend le correcteur à Windows sur son propre fil : sinon Python plante en se fermant."""
    global _speller
    if _speller:
        _speller.close()
    _speller = False


# Avant l'arrêt des fils de travail, d'où ce crochet plutôt que texit.
threading._register_atexit(lambda: _worker.submit(_close).result(5))  # type: ignore[attr-defined]


async def score(raw: str, known: str) -> float:
    return await asyncio.get_running_loop().run_in_executor(_worker, _score, raw, known)


async def warmup() -> None:
    if settings.get("gm_reread", True):
        await score("La pluie tombe sur le toit de l'auberge.", "")


class Reread:
    """Une seule seconde tentative par tour, quel que soit le nombre de demandes au modèle."""

    def __init__(self, known: str) -> None:
        self.known, self.left = known, 1 if settings.get("gm_reread", True) else 0
        self.redone = False

    async def refused(self, raw: str) -> float:
        """La note de la réponse si elle est à refaire, sinon 0."""
        if not self.left:
            return 0.0
        mark = await score(raw, self.known)
        if mark <= LIMIT:
            return 0.0
        self.left, self.redone = 0, True
        logger.info("Réponse refusée (%.2f), refaite : %s", mark, " / ".join(spoken(raw))[:300])
        return mark

    async def stream(self, ask: Callable[[float | None], AsyncIterator[str]]) -> AsyncIterator[str]:
        """Retient le récit jusqu'à la fiche de fin, le relit, puis le laisse partir. Un jet demandé passe tel quel."""
        source = ask(None)
        try:
            if not self.left:
                async for token in source:
                    yield token
                return
            draft = await _until_meta(source)
            mark = 0.0 if _DICE.search(draft) else await self.refused(draft)
            if mark:
                # Le moteur ne sert qu'une demande à la fois : la première se termine avant que la seconde commence.
                draft += "".join([token async for token in source])
                first, second = draft, ""
                try:
                    second = "".join([token async for token in ask(COOLER)])
                    if spoken(second) and not _DICE.search(second) and await score(second, self.known) < mark:
                        draft = second
                except Exception as exc:
                    logger.warning("Seconde tentative impossible, la première est gardée : %s", exc)
                note(first, mark, second, draft)
            yield draft
            async for token in source:
                yield token
        finally:
            await source.aclose()

async def _until_meta(source: AsyncIterator[str]) -> str:
    text = ""
    async for token in source:
        text += token
        if _META.search(text) or _DICE.search(text):
            break
    return text
