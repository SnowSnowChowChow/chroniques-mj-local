"""Le ton d'un personnage : la voix reste la sienne, seule l'intonation suit l'émotion du moment.

Le modèle de voix du jeu (Qwen3-TTS 0.6B Base) imite l'intonation de l'extrait de référence qu'on lui donne.
Chaque voix peut donc avoir, à côté de son empreinte neutre, une empreinte par ton (`data/voice_bank/tons/<voix>__<ton>.npz`) :
l'extrait est joué avec l'émotion, l'identité du locuteur reste celle d'origine.
Une voix sans ces fichiers parle comme avant.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from .silences import Silences
from .voice_bank import VOICE_BANK_DIR

TONES_DIR = VOICE_BANK_DIR / "tons"

# Dans l'ordre : le premier ton reconnu l'emporte (« souriant mais terrifié » a peur).
_WORDS: tuple[tuple[str, str], ...] = (
    ("peur", r"terrifi|terroris|effray|effroi|apeur|peur|paniqu|affol|angoiss|craint|horrifi|trembl|tétanis|épouvant"),
    ("colere", r"col[èe]re|furi|fâch|énerv|enrag|rage|hargn|outr[ée]|indign|menaç|agressi|exaspér|irrit|hostile"),
    ("tristesse", r"trist|désespér|abattu|chagrin|pleur|larme|endeuil|deuil|mélancol|accabl|résign|honteu|coupable|épuis|navr"),
    ("mesquin", r"mesquin|moqu|narquoi|sarcas|ironi|sournoi|mielleu|railleu|cruel|méprisan|dédaign|cyni|perfid|perver|goguenard|sadique"),
    ("joie", r"joy|enjou|heureu|ravi|content|gai(?!ll)|jovial|enthousias|amus|soulag|souria|radieu|excit|émerveill|triomph"),
)
_RES = tuple((tone, re.compile(rf"(?<!\w)(?:{words})", re.I)) for tone, words in _WORDS)
_DENIED = re.compile(r"(?<!\w)(?:sans|pas|peu|aucune?|ni)\s+(?:de |d['’]|la |en |très )?\w+", re.I)

# (durée visée des vraies pauses, silence ajouté aux petites), en secondes.
PAUSES: dict[str, tuple[float, float]] = {"peur": (0.60, 0.10), "tristesse": (0.80, 0.14), "mesquin": (0.75, 0.12)}

# Ce que le corps ajoute : tremblement (demi-tons, Hz), tremblement du volume, niveau (dB), présence au-dessus de 1,8 kHz (dB), force.
BODY: dict[str, tuple[float, float, float, float, float, float]] = {
    "peur": (0.45, 6.8, 0.22, -1.0, 1.0, 0.0),
    "joie": (0.0, 0.0, 0.0, 1.5, 2.0, 0.0),
    "mesquin": (0.0, 0.0, 0.0, 0.0, 1.0, 0.0),
    "colere": (0.0, 0.0, 0.0, 4.0, 3.5, 1.6),
    "tristesse": (0.16, 4.6, 0.08, -3.0, -4.0, 0.0),
}

ASK = (" Commence TOUJOURS ta réponse par ce que ton personnage ressent à cet instant, entre parenthèses, une seule fois, un seul mot parmi : "
       "neutre, effrayé, joyeux, moqueur, furieux, triste. Le mot vient de ce qui se passe et de ce qu'on te dit, pas de ton caractère "
       "habituel ; « neutre » si rien ne te touche. Exemple de forme : (neutre) Le pont est fermé.")
_TAG = re.compile(r"^\s*(?:\[PNJ:[^\]]+\]\s*)?[«\"]?\s*[(\[*]+\s*([A-Za-zÀ-ÿ' ’-]{3,40}?)\s*[)\]*]+\s*[:,.]?\s*")

# Le même mot répété plus loin. Une parenthèse de plusieurs mots (« depuis hier ») ou un nom propre font partie de la réplique.
_AGAIN = re.compile(r"\s*([(\[*])\s*(en colère|[a-zà-ÿ][a-zà-ÿ'’-]{2,20})\s*[)\]*]\s*[:,]?")


def of(emotion: str) -> str:
    """« Souriant mais terrifié » donne « peur ». Vide : ton neutre."""
    felt = _DENIED.sub(" ", emotion or "")
    return next((tone for tone, words in _RES if words.search(felt)), "")


def split(answer: str) -> tuple[str, str]:
    """« (effrayé) Fermez la porte. » : l'émotion annoncée, puis la réplique seule."""
    found = _TAG.match(answer or "")
    if not found:
        return "", answer
    word = found[1].strip().lower()
    if not of(word) and not re.match(r"neutre|calme", word) and not _AGAIN.fullmatch(f"({found[1].strip()})"):
        return "", answer
    quote = "«" if "«" in found[0] else '"' if '"' in found[0] else ""
    return word, quote + answer[found.end():]


def bare(line: str) -> str:
    """La réplique sans aucun mot d'émotion : le modèle le répète parfois devant chaque phrase."""
    line = _AGAIN.sub(lambda m: m[0] if m[1] == "*" and not of(m[2]) else " ", split(line)[1])
    return re.sub(r"([.!?…])\s+[.,](?=\s|$)", r"\1", re.sub(r"\s+([.,])", r"\1", re.sub(r"[ \t]{2,}", " ", line))).strip()


def file_of(voice_id: str, tone: str) -> Path | None:
    path = TONES_DIR / f"{voice_id}__{tone}.npz"
    return path if voice_id and tone and path.is_file() else None


def revision(voice_id: str, tone: str) -> str:
    """À mettre dans la clé des sons gardés : un ton refait ne doit pas ressortir l'ancien son."""
    path = file_of(voice_id, tone)
    return f"{tone}{path.stat().st_mtime_ns if path else ''}" if tone else ""


_loaded: dict[tuple[str, int], tuple[np.ndarray, np.ndarray, str, float]] = {}


def _load(voice_id: str, tone: str) -> tuple[np.ndarray, np.ndarray, str, float] | None:
    path = file_of(voice_id, tone)
    if path is None:
        return None
    key = (path.name, path.stat().st_mtime_ns)
    if key not in _loaded:
        with np.load(path, allow_pickle=False) as z:
            _loaded[key] = (z["ref_code"].astype(np.int64), z["ref_spk_embedding"].astype(np.float32), str(z["ref_text"].item()),
                            float(z["temperature"]) if "temperature" in z.files else 0.45)
    return _loaded[key]


def prompt(voice_id: str, tone: str, device: str = "cuda", dtype: Any = None) -> tuple[dict[str, Any] | None, str]:
    """L'empreinte de ce ton, prête pour le modèle, ou None si cette voix ne l'a pas."""
    found = _load(voice_id, tone)
    if found is None:
        return None, ""
    import torch

    code, speaker, text, _ = found
    return {
        "ref_code": [torch.from_numpy(code).to(device)],
        "ref_spk_embedding": [torch.from_numpy(speaker).to(device=device, dtype=dtype or torch.float32)],
        "x_vector_only_mode": [False],
        "icl_mode": [True],
    }, text


def freedom(voice_id: str, tone: str) -> dict[str, float]:
    """La part de hasard laissée au modèle : celle avec laquelle cette empreinte a été choisie à l'écoute."""
    found = _load(voice_id, tone)
    heat = found[3] if found else 0.45
    return {"temperature": heat, "top_p": 0.82 if heat < 0.6 else 0.9}


class Body:
    """La peur fait trembler, la colère force, la tristesse adoucit. Calculé au fil du son, sans attente ni raccord audible."""

    def __init__(self, tone: str, sr: int = 24000) -> None:
        self.shape = BODY.get(tone)
        if not self.shape:
            return
        semitones, rate = self.shape[:2]
        self.sr, self.at = sr, 0
        # Un retard qui varie de D échantillons déplace la hauteur de 2·pi·rate·D/sr.
        self.depth = (2 ** (semitones / 12) - 1) * sr / (2 * np.pi * rate) if semitones else 0.0
        self.past = np.zeros(int(2 * self.depth) + 4)
        k = np.tan(np.pi * 1800 / sr)
        self.gain, self.pole = 1 / (1 + k), (1 - k) / (1 + k)
        self.last_in = self.last_out = 0.0

    def _high(self, x: np.ndarray) -> np.ndarray:
        """Passe-haut du premier ordre à 1,8 kHz."""
        from scipy.signal import lfilter

        out, _ = lfilter([self.gain, -self.gain], [1.0, -self.pole], x, zi=[self.pole * self.last_out - self.gain * self.last_in])
        self.last_in, self.last_out = float(x[-1]), float(out[-1])
        return out

    def __call__(self, chunk: np.ndarray) -> np.ndarray:
        x = np.asarray(chunk, dtype=np.float32).reshape(-1)
        if not self.shape or not len(x):
            return x
        _, rate, swell, level, bright, push = self.shape
        x = x.astype(np.float64)
        t = (self.at + np.arange(len(x))) / self.sr
        self.at += len(x)
        if self.depth:
            uneven = (1 + 0.35 * np.sin(2 * np.pi * 0.9 * t)) / 1.35  # jamais tout à fait régulier
            whole = np.concatenate([self.past, x])
            where = len(self.past) + np.arange(len(x)) - 1 - self.depth * (1 + uneven * np.sin(2 * np.pi * rate * t))
            low = np.floor(where).astype(int)
            part = where - low
            self.past = whole[-len(self.past):]
            x = whole[low] * (1 - part) + whole[low + 1] * part
            x *= 1 - swell * (0.5 + 0.5 * np.sin(2 * np.pi * rate * t + 1.1))
        x = (x + (10 ** (bright / 20) - 1) * self._high(x)) * 10 ** (level / 20)
        if push:
            x = np.tanh(push * x) / np.tanh(push) * 0.9
        loud = np.abs(x) > 0.8  # arrondi en douceur : jamais de son écrêté
        x[loud] = np.sign(x[loud]) * (0.8 + 0.18 * np.tanh((np.abs(x[loud]) - 0.8) / 0.18))
        return x.astype(np.float32)


class Acting:
    """Tout ce que le ton fait au son d'une réplique. Sans ton : seulement les blancs parasites en moins."""

    def __init__(self, tone: str = "", sr: int = 24000) -> None:
        self.body, self.cut = Body(tone, sr), Silences(sr, *PAUSES.get(tone, (0.0, 0.0)))

    def __call__(self, chunk: np.ndarray, last: bool = False) -> np.ndarray:
        return self.cut(self.body(chunk), last=last)
