# Chroniques — Maître du Jeu IA Local (RTX 5070 + Qwen 4 MoE + 18 Voix FR Verrouillées)

Un Maître du Jeu vocal **100 % local** inspiré de **Voyage.io**, optimisé pour une **NVIDIA RTX 5070 (12 Go VRAM)** + **Ryzen 7 9800X3D** + **32 Go RAM**. Il arbitre les règles D20 et combats de manière déterministe, mémorise l'univers et les secrets des PNJ, écoute les joueurs au micro et interprète chaque personnage avec **sa propre voix française verrouillée** en streaming sub-seconde (**~1,8 à 2,3 s** avant la 1re voix).

> 📋 **Suivi du projet & Roadmap :** [docs/SUIVI_PROJET.md](docs/SUIVI_PROJET.md) · **Benchmarks RTX 5070 :** [docs/BENCHMARK_LLM.md](docs/BENCHMARK_LLM.md) · **Scénarios humains gratuits :** [docs/SCENARIOS_HUMAINS.md](docs/SCENARIOS_HUMAINS.md)

---

## Architecture optimisée pour 12 Go VRAM + 32 Go RAM

| Rôle | Moteur | Matériel | VRAM estimée |
|---|---|---|---|
| **Cerveau MJ (Arbitre + Narrateur)** | `llama-server` MoE hybride **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** ou **`Gemma-4-26B-A4B-uncensored` (`Q4_K_M`)** *(commutable Ollama)* | RTX 5070 + DDR5 RAM (`--fit`) | ~8,0–8,6 Go |
| **Voix Cinéma Multi-PNJ (Banque FR verrouillée)** | `FasterQwen3TTS` (`Qwen3-TTS-12Hz-0.6B-Base` + **CUDA Graphs** `bfloat16` + **18 voix FR `.npz`**, streaming PCM16 `0,33 s` / paquet) + effets WebAudio zéro latence | GPU RTX 5070 | ~2,1–2,3 Go |
| **Mémoire Long Terme (RAG PNJ/Lore)** | Ollama `embeddinggemma-2:270m` (`num_gpu=0`) + SQLite | CPU / RAM | **0 Go** |
| **Oreilles (Reconnaissance vocale FR)** | `faster-whisper` (`small` int8 + vocabulaire campagne) | CPU | **0 Go** |
| **World Engine (Règles D20 & Combat)** | Moteur déterministe Python + SQLite | CPU | **0 Go** |

---

## Installation rapide (depuis GitHub)

```bash
git clone https://github.com/SnowSnowChowChow/chroniques-mj-local.git
cd chroniques-mj-local
python -m venv --system-site-packages .venv
.\.venv\Scripts\pip install -r requirements.txt
```

### 1. Cerveau LLM (au choix)
- **Mode recommandé (MoE hybride GPU + RAM via `llama.cpp`)** : placez les binaires Windows CUDA `llama.cpp` dans `data/llama_cpp/` et votre GGUF dans `data/models/` (ex. `Qwen4-35B-A3B-abliterated` `UD-IQ2_XS` ou `Gemma-4-26B-A4B-uncensored` `Q4_K_M`). Chroniques les détecte et démarre `llama-server.exe` automatiquement.
- **Mode Ollama (alternatif / repli)** :
  ```bash
  ollama pull qwen3.5:9b
  ollama pull embeddinggemma-2:270m
  ```

### 2. Générer la Banque de 18 Voix Françaises Verrouillées (`.npz`)
Une seule commande hors-partie génère les 18 voix FR (avec contrôle qualité Whisper FR + vérification acoustique F0 Hz) et pré-extrait leurs empreintes `.npz` pour `Qwen3-TTS-12Hz-0.6B-Base` :
```bash
.\.venv\Scripts\python.exe backend\build_voice_bank.py
```
*(Vous pouvez aussi déposer vos propres extraits `.wav` — par ex. créés avec VoiceStudio — dans `data/voice_bank/` puis lancer `.\.venv\Scripts\python.exe backend\build_voice_bank.py --extract-only`.)*

---

## Lancement rapide

Double-cliquez sur **`launch.bat`** (ou lancez `.\launch.ps1` dans PowerShell), puis cliquez une fois sur **⚡ Charger IA** en haut à droite pour préchauffer dans l'ordre optimal `llama-server` → `FasterQwen3TTS` CUDA Graphs → `Whisper`.

Le serveur démarre deux accès simultanés :
- **Sur le PC hôte (Table)** : `http://localhost:8000` (aucune alerte certificat, micro direct).
- **Sur les téléphones en Wi-Fi (optionnel)** : `https://<IP_WIFI>:8443/?mode=player` (cliquez sur **📱 Wi-Fi** pour le QR Code ; acceptez une fois le certificat auto-signé local pour activer le micro sur iOS/Android).

---

## Fonctionnalités clés

- **Streaming bout-en-bout (`~1,8–2,3 s` avant la 1re voix)** : un seul appel LLM streamé avec préfixe KV-cache stable, interception instantanée des jets `[ROLL: ...]`, streaming audio PCM16 sub-seconde (`0,33 s` par paquet de 800 ms) et lecture WebAudio API gapless.
- **Banque de 18 Voix Françaises Verrouillées** : 3 narrateurs (`narrateur_cinema`, `narrateur_horreur`, `narratrice_conteuse`) et 15 archétypes PNJ distincts ancrés sur des empreintes ICL `.npz` en RAM — zéro changement de timbre entre phrases et vrai accent français natif.
- **World Engine impartial (façon Voyage.io)** : 6 stats (`FOR/DEX/CON/INT/SAG/CHA`), compétences, jets D20 avec critiques (1 et 20), combat au tour par tour avec initiative, PV, CA, dégâts calculés en Python, inventaire, potions, XP et montée de niveau.
- **PNJ persistants & mémoire vectorielle** : motivations, secrets protégés, jauge de relation (-100 à +100), mémoire long terme RAG CPU et voix attribuée individuellement.
- **Studio Créateur d'Univers Libre** : démarrez dans *Les Cendres de Val-d'Ombre* ou créez n'importe quel univers (Dark Fantasy, Cyberpunk, Space Opera, Horreur 1925, Pirates) en 1 clic.
