"""Configuration centralisée pour Chroniques — MJ IA Local."""
from __future__ import annotations

import os
import socket
from pathlib import Path
from typing import Any
import json

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
AUDIO_CACHE_DIR = DATA_DIR / "audio_cache"
VOICES_DIR = DATA_DIR / "voices"
CERTS_DIR = DATA_DIR / "certs"
DB_PATH = DATA_DIR / "chroniques.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
FRONTEND_DIR = BASE_DIR / "frontend"

for _d in (DATA_DIR, AUDIO_CACHE_DIR, VOICES_DIR, CERTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def get_lan_ip() -> str:
    """Détecte l'adresse IP LAN principale (Wi-Fi / Ethernet) pour les téléphones."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"


DEFAULT_SETTINGS: dict[str, Any] = {
    # Ollama LLM & Embeddings
    "ollama_url": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
    "llm_model": os.environ.get("MJ_LLM_MODEL", "qwen3.5:9b"),
    "embed_model": os.environ.get("MJ_EMBED_MODEL", "embeddinggemma-2:270m"),
    "llm_temperature": 0.78,
    "llm_num_ctx": 4096,
    # TTS Multi-Voix Cinéma (GPU RTX 5070)
    # Modes: "qwen3_custom" (9 voix FR expressives GPU ~2.8 Go),
    #        "qwen3_clone" (clonage 0.6B-Base avec samples .wav),
    #        "browser" (Web Speech API secours, 0 Go VRAM)
    "tts_engine": os.environ.get("MJ_TTS_ENGINE", "qwen3_custom"),
    "tts_model_custom": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "tts_model_clone": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
    "tts_device": "cuda:0",
    "tts_enabled": True,
    # STT Reconnaissance vocale (CPU Ryzen 9800X3D -> 0 Go VRAM)
    "stt_model": os.environ.get("MJ_STT_MODEL", "small"),
    "stt_device": "cpu",
    "stt_compute_type": "int8",
    "stt_language": "fr",
    # Audio & Table LAN
    # "host_only" : seule la machine hôte (enceintes du salon/PC) lit les voix du MJ
    # "all_clients" : chaque téléphone/PC joue l'audio
    "audio_broadcast_mode": "host_only",
    # Serveur réseau
    "https_port": int(os.environ.get("MJ_HTTPS_PORT", "8443")),
    "http_port": int(os.environ.get("MJ_HTTP_PORT", "8000")),
}


class SettingsManager:
    """Charge et persiste la configuration modifiable depuis l'interface."""

    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    self._data.update(stored)
            except Exception:
                pass
        return self._data

    def save(self) -> None:
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k in DEFAULT_SETTINGS:
                self._data[k] = v
        self.save()
        return dict(self._data)

    def all(self) -> dict[str, Any]:
        return dict(self._data)


settings = SettingsManager()


# Catalogue des 9 voix natives Qwen3-TTS CustomVoice + profils d'effets FFmpeg
VOICE_SPEAKERS: list[dict[str, str]] = [
    {
        "id": "Ryan",
        "label": "Ryan — Masculin grave & cinématique",
        "gender": "M",
        "archetype": "Narrateur, chevalier, seigneur, capitaine",
    },
    {
        "id": "Uncle_Fu",
        "label": "Uncle_Fu — Masculin mûr, rauque & chaleureux",
        "gender": "M",
        "archetype": "Aubergiste, sage, vieil érudit, vétéran",
    },
    {
        "id": "Eric",
        "label": "Eric — Masculin énergique & bourru",
        "gender": "M",
        "archetype": "Forgeron, nain, mercenaire, garde",
    },
    {
        "id": "Aiden",
        "label": "Aiden — Masculin jeune & clair",
        "gender": "M",
        "archetype": "Éclaireur, barde, apprenti, marchand agile",
    },
    {
        "id": "Dylan",
        "label": "Dylan — Masculin vif & rusé",
        "gender": "M",
        "archetype": "Voleur, espion, gobelin, escroc",
    },
    {
        "id": "Serena",
        "label": "Serena — Féminin noble & assuré",
        "gender": "F",
        "archetype": "Reine, elfe, magicienne, diplomate",
    },
    {
        "id": "Vivian",
        "label": "Vivian — Féminin doux & mystérieux",
        "gender": "F",
        "archetype": "Herboriste, oracle, guérisseuse, espionne",
    },
    {
        "id": "Ono_Anna",
        "label": "Ono_Anna — Féminin vif & expressif",
        "gender": "F",
        "archetype": "Aventurière, voleuse, messagère, fée",
    },
    {
        "id": "Sohee",
        "label": "Sohee — Féminin chaleureux & calme",
        "gender": "F",
        "archetype": "Prêtresse, marchande, conteuse, alliée",
    },
]

VOICE_FX_PRESETS: dict[str, dict[str, str]] = {
    "none": {"label": "Naturelle (aucun effet)", "ffmpeg": ""},
    "narrator": {
        "label": "Narrateur cinéma (chaleur + légère ampleur)",
        "ffmpeg": "equalizer=f=120:width_type=h:width=100:g=2.5,aecho=0.8:0.88:28:0.12",
    },
    "deep": {
        "label": "Grave / Nain / Colosse",
        "ffmpeg": "asetrate=24000*0.88,aresample=24000,atempo=1.12,equalizer=f=100:width_type=h:width=120:g=3",
    },
    "monster": {
        "label": "Monstre / Dragon / Démon",
        "ffmpeg": "asetrate=24000*0.76,aresample=24000,atempo=1.22,aecho=0.8:0.85:45:0.28,equalizer=f=90:width_type=h:width=100:g=5",
    },
    "goblin": {
        "label": "Gobelin / Lutin (aigu & nerveux)",
        "ffmpeg": "asetrate=24000*1.20,aresample=24000,atempo=0.88",
    },
    "ethereal": {
        "label": "Spectre / Esprit / Divinité",
        "ffmpeg": "aecho=0.8:0.9:60|120:0.35|0.22,highpass=f=220",
    },
    "radio": {
        "label": "Radio / Comlink / Robot (Sci-Fi)",
        "ffmpeg": "highpass=f=450,lowpass=f=3200,acompressor=threshold=-20dB:ratio=4",
    },
}
