"""Configuration centralisée pour Chroniques — MJ IA Local."""
from __future__ import annotations

import os
import socket
from pathlib import Path
from typing import Any
import json

BASE_DIR = Path(__file__).resolve().parent.parent
INSTALL_DATA = BASE_DIR / "data"
DATA_DIR = Path(os.environ.get("CHRONIQUES_DATA_DIR") or INSTALL_DATA).resolve()
AUDIO_CACHE_DIR = DATA_DIR / "audio_cache"
VOICES_DIR = DATA_DIR / "voices"
MODELS_DIR = INSTALL_DATA / "models"
SCENARIOS_DIR = DATA_DIR / "scenarios"
LLAMA_CPP_DIR = INSTALL_DATA / "llama_cpp"
CERTS_DIR = DATA_DIR / "certs"
DB_PATH = DATA_DIR / "chroniques.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
FRONTEND_DIR = BASE_DIR / "frontend"

for _d in (DATA_DIR, AUDIO_CACHE_DIR, VOICES_DIR, MODELS_DIR, SCENARIOS_DIR, CERTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def discover_gguf_models() -> list[dict[str, Any]]:
    """Découvre les fichiers GGUF exécutables dans data/models/ (fusionne les shards 00001-of-0000N)."""
    found: list[dict[str, Any]] = []
    if not MODELS_DIR.exists():
        return found
    for p in sorted(MODELS_DIR.rglob("*.gguf")):
        name_low = p.name.lower()
        # Ignorer les shards secondaires, mmproj vision, tables ngram isolées et LoRAs
        if any(skip in name_low for skip in ("mmproj", "lora", "-ngram-")):
            continue
        if "-of-" in name_low and "-00001-of-" not in name_low:
            continue
        # Calculer taille totale si modèle multi-shards
        total_bytes = p.stat().st_size
        if "-00001-of-" in p.name:
            prefix = p.name.split("-00001-of-")[0]
            total_bytes = sum(s.stat().st_size for s in p.parent.glob(f"{prefix}-*-of-*.gguf"))
        rel = str(p.relative_to(MODELS_DIR)).replace("\\", "/")
        label = p.stem.replace("-00001-of-00002", "").replace("-00001-of-00003", "")
        found.append(
            {
                "path": str(p),
                "relative_path": rel,
                "name": label,
                "size_gb": round(total_bytes / (1024**3), 2),
            }
        )
    # Prioriser Qwen4 puis Gemma4 en tête de liste
    def _rank(item: dict[str, Any]) -> tuple[int, str]:
        n = item["name"].lower()
        if "qwen4" in n:
            return (0, n)
        if "gemma-4" in n or "gemma4" in n:
            return (1, n)
        return (2, n)

    found.sort(key=_rank)
    return found


def _default_gguf_path() -> str:
    env_p = os.environ.get("MJ_LLAMA_MODEL", "").strip()
    if env_p:
        return env_p
    models = discover_gguf_models()
    return models[0]["path"] if models else ""


def _default_llm_backend() -> str:
    env_b = os.environ.get("MJ_LLM_BACKEND", "").strip().lower()
    if env_b in ("llama_cpp", "ollama"):
        return env_b
    exe = LLAMA_CPP_DIR / "llama-server.exe"
    if exe.exists() and _default_gguf_path():
        return "llama_cpp"
    return "ollama"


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


def _default_tts_engine() -> str:
    env_t = os.environ.get("MJ_TTS_ENGINE", "").strip().lower()
    if env_t:
        return env_t
    bank_dir = DATA_DIR / "voice_bank"
    if bank_dir.exists() and any(bank_dir.glob("*.npz")):
        return "qwen3_bank"
    return "qwen3_custom"


DEFAULT_SETTINGS: dict[str, Any] = {
    # Moteur LLM : "llama_cpp" (MoE hybride GPU+RAM ultra-rapide) ou "ollama"
    "llm_backend": _default_llm_backend(),
    "llama_model_path": _default_gguf_path(),
    "llama_server_port": int(os.environ.get("MJ_LLAMA_PORT", "8089")),
    "llama_fit_target_mb": int(os.environ.get("MJ_LLAMA_FIT_TARGET_MB", "4900")),
    "llama_threads": int(os.environ.get("MJ_LLAMA_THREADS", "8")),
    # Ollama LLM & Embeddings
    "ollama_url": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
    "llm_model": os.environ.get("MJ_LLM_MODEL", "qwen3.5:9b"),
    "embed_model": os.environ.get("MJ_EMBED_MODEL", "embeddinggemma-2:270m"),
    "llm_temperature": 0.65,
    # Réflexion cachée du MJ avant chaque réponse, en jetons (62 par seconde environ). 0 : réponse immédiate.
    "llm_think_tokens": int(os.environ.get("MJ_THINK_TOKENS", "150")),
    # Le modèle traduit d'abord la phrase du joueur en action claire, que les règles lisent sans ambiguïté. Faux : lecture par mots.
    # `gm_cast` : essai où chaque PNJ parle dans une demande à part ; pas meilleur, laissé éteint.
    "gm_understand": os.environ.get("MJ_UNDERSTAND", "1") == "1",
    "gm_cast": os.environ.get("MJ_CAST", "0") == "1",
    # Suites des mauvaises actions : « douce », « normale » ou « dure ».
    "severity": os.environ.get("MJ_SEVERITY", "normale"),
    "llm_num_ctx": int(os.environ.get("MJ_LLM_NUM_CTX", "16384")),
    # TTS Multi-Voix Cinéma (GPU RTX 5070)
    # Modes: "qwen3_bank" (Banque de 18+ voix FR verrouillées .npz sur 0.6B-Base, ~2.3 Go VRAM),
    #        "qwen3_custom" (9 voix natives CustomVoice ~2.3 Go VRAM),
    #        "qwen3_clone" (clonage 0.6B-Base avec samples .wav par PNJ),
    #        "browser" (Web Speech API secours, 0 Go VRAM)
    "tts_engine": _default_tts_engine(),
    "tts_model_custom": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "tts_model_clone": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
    "tts_device": "cuda:0",
    "tts_enabled": True,
    "tts_stream_chunk_tokens": int(os.environ.get("MJ_TTS_STREAM_CHUNK", "10")),
    # STT Reconnaissance vocale (CPU Ryzen 9800X3D -> 0 Go VRAM)
    "stt_model": os.environ.get("MJ_STT_MODEL", "small"),
    "stt_device": "cpu",
    "stt_compute_type": "int8",
    "stt_language": "fr",
    # Audio & Table LAN
    # "host_only" : seule la machine hôte (enceintes du salon/PC) lit les voix du MJ
    # "all_clients" : chaque téléphone/PC joue l'audio
    "audio_broadcast_mode": "host_only",
    # Serveur réseau. False : le PC n'écoute plus que lui-même, les téléphones ne peuvent plus se connecter.
    "lan_enabled": os.environ.get("MJ_LAN", "1") != "0",
    "https_port": int(os.environ.get("MJ_HTTPS_PORT", "8443")),
    "http_port": int(os.environ.get("MJ_HTTP_PORT", "8000")),
    # Écran télé (Fire Stick) : port HTTP du réseau local qui ne sert que cette page.
    "tv_port": int(os.environ.get("MJ_TV_PORT", "8001")),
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
    "titan": {
        "label": "Titan (plus lent, légère résonance métallique)",
        "ffmpeg": "asetrate=24000*0.92,aresample=24000,aecho=1:0.8:7.3|11.9:0.35|0.245,bass=g=2.5:f=130",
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
