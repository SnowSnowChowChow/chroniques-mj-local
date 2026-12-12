# Chroniques — Maître du Jeu IA Local (RTX 5070 + Multi-Voix + Wi-Fi LAN)

Un Maître du Jeu 100 % local inspiré de **Voyage.io**, conçu pour votre **NVIDIA RTX 5070 (12 Go VRAM)** et votre **Ryzen 7 9800X3D**, qui gère les combats, l'univers, la mémoire des PNJ, l'écoute micro multi-joueurs sur Wi-Fi et la narration/interprétation des personnages avec **des voix différentes**.

## Architecture optimisée pour 12 Go VRAM
| Rôle | Moteur | Matériel | VRAM estimée |
|---|---|---|---|
| **Cerveau MJ (Arbitre + Narrateur)** | Ollama `qwen3.5:9b` (commutable `gemma4:e4b`, `ministral-3:8b`, etc.) | GPU RTX 5070 | ~6,0 Go |
| **Mémoire Long Terme (RAG PNJ/Lore)** | Ollama `embeddinggemma-2:270m` + SQLite | GPU / RAM | ~0,3 Go |
| **Voix Cinéma Multi-PNJ (Streaming)** | `FasterQwen3TTS` (`Qwen3-TTS-12Hz-0.6B-CustomVoice` + **CUDA Graphs** `bfloat16`, RTF ~0,3×) + effets FFmpeg | GPU RTX 5070 | ~2,05 Go |
| **Oreilles (Reconnaissance vocale FR)** | `faster-whisper` (`small` int8 + vocabulaire campagne) | CPU | **0 Go** |
| **World Engine (Règles D20 & Combat)** | Moteur déterministe Python + SQLite | CPU | 0 Go |

## Installation rapide (depuis GitHub)
```bash
git clone https://github.com/SnowSnowChowChow/chroniques-mj-local.git
cd chroniques-mj-local
python -m venv --system-site-packages .venv
.\.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3.5:9b
ollama pull embeddinggemma-2:270m
```

## Lancement rapide
Double-cliquez sur **`launch.bat`** (ou lancez `.\launch.ps1` dans PowerShell).

Le serveur démarre deux accès simultanés :
- **Sur le PC hôte (Table)** : `http://localhost:8000` (aucune alerte certificat, micro direct).
- **Sur les téléphones en Wi-Fi** : `https://<IP_WIFI>:8443/?mode=player` (cliquez sur **📱 Wi-Fi** dans la barre supérieure pour afficher le QR Code).

### Connexion des téléphones (iPhone & Android)
1. Connectez chaque téléphone au **même Wi-Fi** que le PC.
2. Scannez le **QR Code** affiché dans la fenêtre **📱 Wi-Fi**.
3. À la première ouverture, acceptez l'avertissement de certificat local auto-signé (*Paramètres avancés → Continuer*) : le HTTPS est indispensable pour qu'iOS Safari et Android Chrome autorisent le **microphone**.
4. Choisissez votre personnage (ou créez-en un en 1 clic) et utilisez le bouton **Maintenir pour parler**.
5. Si Windows demande l'autorisation du pare-feu pour Python au premier lancement, cochez **Réseaux privés** et autorisez.

## Fonctionnalités clés
- **World Engine impartial (façon Voyage.io)** : 6 stats (`FOR/DEX/CON/INT/SAG/CHA`), compétences, jets D20 avec critiques (1 et 20), combat au tour par tour avec initiative, PV, CA, dégâts calculés par le moteur, inventaire, potions, XP et montée de niveau.
- **PNJ persistants & mémoire vectorielle** : chaque PNJ a ses motivations, ses secrets, sa jauge de relation (-100 à +100), sa mémoire long terme et sa propre voix.
- **Multi-voix Qwen3-TTS + Clonage** : 9 timbres distincts + direction émotionnelle générée par réplique + effets audio FFmpeg (Narrateur cinéma, Nain grave, Gobelin aigu, Monstre, Spectre, Radio Sci-Fi), et possibilité d'uploader un sample `.wav`/`.mp3` par PNJ pour passer en mode **Clonage Vocal** dans ⚙️.
- **Studio Créateur d'Univers Libre** : démarrez dans la campagne médiévale-fantastique *Les Cendres de Val-d'Ombre* ou générez n'importe quel univers (Dark Fantasy, Cyberpunk, Space Opera, Horreur 1925, Pirates ou idée libre) en 1 clic via Ollama.
