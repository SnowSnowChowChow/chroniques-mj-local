# Chroniques — Maître du Jeu IA Local (RTX 5070 + Qwen 4 MoE + 200 Voix FR Verrouillées)

Un Maître du Jeu vocal **100 % local** inspiré de **Voyage.io**, optimisé pour une **NVIDIA RTX 5070 (12 Go VRAM)** + **Ryzen 7 9800X3D** + **32 Go RAM**. Il arbitre les règles D20 et combats de manière déterministe, pilote un **Directeur d'Histoire** anti-slop avec **mémoire à 3 niveaux (16 384 tokens)** et **horloge de temps de fiction interprété**, écoute les joueurs au micro et interprète chaque PNJ à la volée avec sa propre voix issue d'une **base de 200 voix françaises verrouillées** en streaming sub-seconde (**~1,8 à 2,3 s** avant la 1re voix).

> 📋 **Suivi du projet & Roadmap :** [docs/SUIVI_PROJET.md](docs/SUIVI_PROJET.md) · **Benchmarks RTX 5070 :** [docs/BENCHMARK_LLM.md](docs/BENCHMARK_LLM.md) · **Scénarios humains gratuits :** [docs/SCENARIOS_HUMAINS.md](docs/SCENARIOS_HUMAINS.md)

[Audit et essai à trois héros du 26 décembre](docs/AUDIT_26_DECEMBRE.md) · [Parties de 100 tours et dialogues PNJ](docs/VALIDATION_100.md) · [Validation des 50 tours et guide des sauvegardes](docs/VALIDATION_50.md) · [Audit initial](docs/AUDIT_PROJET.md)

Les campagnes, PDF, voix et modèles restent locaux dans le dossier `data/`. Un clone GitHub seul ne restaure pas ces fichiers.

## Remarques vocales pendant une session de test

1. Sur le PC, ouvrez la partie et choisissez **Session de test** puis **Démarrer la session**.
2. Chaque joueur sélectionne son héros et appuie sur **🎙 Remarque** au-dessus des micros de jeu. Sur téléphone, ouvrez la page en HTTPS et autorisez le micro. Attendez l’affichage du compteur avant de parler.
3. Appuyez sur **Envoyer** ou **Annuler**. Après deux minutes, l’envoi est automatique. La remarque ne joue aucun tour et ne part pas au MJ IA.
4. Sur le PC, ouvrez **Test en cours · Remarques** puis **Actualiser** pour écouter les notes. **Terminer la session** masque le bouton. Un redémarrage du serveur désactive aussi la collecte.

Le PC fixe l’heure et le tour au début de la prise. Le tour compte les actions de tous les joueurs depuis le début de la campagne, avec 0 avant la première. Les fichiers WAV et JSON restent dans `data/remarques/`, classés par session et exclus des sauvegardes de campagne. Seul le PC peut les réécouter dans l’application.

---

## Architecture optimisée pour 12 Go VRAM + 32 Go RAM

| Rôle | Moteur | Matériel | VRAM estimée |
|---|---|---|---|
| **Cerveau MJ (Arbitre + Narrateur)** | `llama-server` MoE hybride **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)**, contexte **16 384 tokens** (`--fit`), jamais remplacé par un autre modèle | RTX 5070 + DDR5 RAM (`--fit`) | ~8,0–8,6 Go |
| **Voix Cinéma Multi-PNJ (Base 200 Voix FR)** | `FasterQwen3TTS` (`Qwen3-TTS-12Hz-0.6B-Base` + **CUDA Graphs** `bfloat16` + **200 voix FR `.npz`** indexées en SQLite `voice_catalog`, streaming PCM16 `0,33 s` / paquet) + effets WebAudio zéro latence | GPU RTX 5070 | ~2,1–2,3 Go |
| **Mémoire 3 Niveaux (Scène + Chronique + RAG)** | Scène instantanée (36 messages + combat), chronique glissante `campaign_recap`, SQLite déterministe (`story_flags`/`story_nodes`/`threat_clocks`) + Ollama `embeddinggemma-2:270m` (`num_gpu=0`) | CPU / RAM | **0 Go** |
| **Oreilles (Reconnaissance vocale FR)** | `faster-whisper` (`small` int8 + vocabulaire campagne) | CPU | **0 Go** |
| **World Engine & Story Director (D20 + Temps)** | Moteur déterministe Python + SQLite (D20, combat, horloge de temps de fiction `elapsed_minutes`, horloges de menace *Blades in the Dark*) | CPU | **0 Go** |

---

## Installation rapide (depuis GitHub)

```bash
git clone https://github.com/SnowSnowChowChow/chroniques-mj-local.git
cd chroniques-mj-local
python -m venv --system-site-packages .venv
.\.venv\Scripts\pip install -r requirements.txt
```

### 1. Le MJ : Qwen 4
- **MoE hybride GPU + RAM via `llama.cpp`** : placez les binaires Windows CUDA `llama.cpp` dans `data/llama_cpp/` et votre GGUF dans `data/models/` (`Qwen4-35B-A3B-abliterated` `UD-IQ2_XS`). Chroniques les détecte et démarre `llama-server.exe` automatiquement en `16 384` tokens de contexte.
- **S'il ne démarre pas**, aucun autre modèle ne prend sa place : un bandeau rouge dit pourquoi (carte graphique pleine et par quels programmes, fichier absent, mémoire du PC pleine…), rien n'est joué, et « Réessayer » le relance. Un port déjà pris est contourné tout seul.
- **Mémoire de l'histoire (facultatif)** : Ollama sert seulement à retrouver les souvenirs par le sens. Sans lui, la recherche se fait par mots.
  ```bash
  ollama pull embeddinggemma-2:270m
  ```

### 2. Générer la Base de 200 Voix Françaises Verrouillées (`.npz` + SQLite)
Une seule commande hors-partie génère les **200 voix FR** (avec archétypes physiques, espèces et accents multiculturels, contrôle qualité Whisper FR + vérification acoustique F0 Hz), pré-extrait leurs empreintes `.npz` pour `Qwen3-TTS-12Hz-0.6B-Base` et synchronise la table SQLite `voice_catalog` :
```bash
.\.venv\Scripts\python.exe backend\build_voice_bank.py
```
*(Vous pouvez aussi déposer vos propres extraits `.wav` — par ex. créés avec VoiceStudio — dans `data/voice_bank/` puis lancer `.\.venv\Scripts\python.exe backend\build_voice_bank.py --extract-only`.)*

---

## Lancement rapide

Double-cliquez sur **`launch.bat`** (ou lancez `.\launch.ps1` dans PowerShell), puis cliquez une fois sur **⚡ Charger IA** en haut à droite pour préchauffer dans l'ordre optimal `llama-server` → `FasterQwen3TTS` CUDA Graphs → `Whisper`.

Le serveur démarre deux accès simultanés :
- **Sur le PC hôte (Table)** : `http://localhost:8000` (aucune alerte certificat, micro direct).
- **Sur les téléphones en Wi-Fi (optionnel)** : cliquez sur **📱 Wi-Fi** et scannez le QR Code. Il contient la clé de la table : sans elle, l'accès est refusé. Acceptez une fois le certificat auto-signé local pour activer le micro sur iOS/Android. Les téléphones ne voient ni les secrets du scénario ni les commandes du MJ. L'accès Wi-Fi peut être coupé dans ⚙️.

### Jouer à plusieurs, chacun sur son téléphone
1. Ouvrez la partie sur le PC. Chaque joueur scanne le QR Code, puis touche **Tester mon micro**.
2. Il crée son héros en trois étapes (espèce, classe, nom) ou prend un héros tout prêt d'un bouton. Ce héros est réservé à son téléphone, même s'il recharge la page.
3. Il maintient **action** ou **question** pour parler. Si deux joueurs parlent en même temps, le MJ les traite l'un après l'autre.
4. Dans **Ma Fiche**, il modifie son personnage et peut équiper, donner ou jeter un objet. Les fiches des autres sont en lecture seule.

5. Quand chacun a son héros, touchez **Tout le monde est là : commencer**.

Une partie démarre sans héros imposé, et ceux que personne ne joue restent hors de l'histoire. Le PC peut en jouer un, le **libérer** ou le **retirer**. Un joueur parti ne bloque pas le combat : son héros se défend en attendant.

Classes, espèces, sorts et écarts avec les règles officielles : [docs/REGLES_DND.md](docs/REGLES_DND.md).

### Écran télé (Fire Stick)
La télé montre le décor du lieu, les personnages et les sous-titres, les jets de dés et la carte de combat. Elle joue la musique d'ambiance et les voix de synthèse du MJ et des PNJ.

Tous les personnages présents restent à l'écran, héros à gauche et autres personnages à droite, d'après ce que le jeu sait de la scène. Celui qui parle avance et s'éclaire, avec le héros à qui il répond. Au-delà de 8 héros ou de 6 autres personnages, la télé garde ceux qui ont parlé en dernier et indique combien d'autres sont là. En combat, la carte prend la place et seul celui qui parle apparaît.

Quand le groupe découvre un lieu ou en change, la carte des lieux connus s'affiche une dizaine de secondes, dès que personne ne parle et hors combat.

1. Sur le PC, cliquez sur **📺 Télé** : la fenêtre donne l'adresse à taper, du type `192.168.1.16:8001`.
2. Sur le Fire Stick, ouvrez le navigateur (**Internet**, aussi appelé Silk) et tapez cette adresse. Si une recherche s'ouvre à la place, ajoutez `http://` devant.
3. La télé affiche un code à quatre chiffres. Autorisez-le sur le PC. Elle sera reconnue les fois suivantes.
4. Appuyez sur **OK** de la télécommande pour activer les voix, la musique et le plein écran à chaque ouverture de la page.
5. Sur le PC, **📺 Télé** indique où sortent les voix en direct. En mode audio par défaut, le PC prend le relais quand la télé est déconnectée ou en attente du premier appui. Le volume de la musique est indépendant des voix. Les préécoutes et les relectures de fichiers depuis le PC restent locales.

Si la télé se met en veille : Paramètres du Fire Stick, **Affichage et sons**, **Écran de veille**, puis **Jamais**.

**Vos propres images et musiques** remplacent les dessins et morceaux fournis. Déposez-les dans `data/tele/` :
- `portraits/Bram l'Aubergiste.png` : le nom du fichier est celui du PNJ.
- `decors/La Forge des Pierres-Rouges.jpg` : le nom du fichier est celui du lieu (16:9 conseillé). `La Forge des Pierres-Rouges (nuit).jpg` prend sa place la nuit (aussi `(aube)`, `(jour)` et `(crepuscule)`).
- `cartes/La Forge des Pierres-Rouges.jpg` : le sol de la carte de combat dans ce lieu, vu de dessus (4:3). Il s'affiche sur la télé, le PC et les téléphones.
- `silhouettes/Bram l'Aubergiste.webp` : le personnage détouré (fond transparent, PNG ou WebP). Quand il parle, il se tient dans le décor du lieu, teinté par sa lumière. Sans ce fichier, son portrait s'affiche dans un médaillon.
- `jetons/Bram l'Aubergiste.webp` : son visage, en rond, sur son pion de combat. Un ennemi « Zombie 2 » prend l'image « Zombie ».
- `musiques/combat 1.mp3`, `musiques/combat 2.mp3` : le premier mot est la zone (`taverne`, `forge`, `foret`, `plaine`, `lac`, `ville`, `chateau`, `maison`, `temple`, `donjon`, `grotte`, `ruines`, `vaisseau`, `cyber`, `combat`) ou une ambiance de repli (`taverne`, `nature`, `ville`, `mystere`, `machine`). Pour plusieurs zones, séparez-les du titre par un tiret : `foret lac - Sirènes.ogg`. Plusieurs morceaux d'une même zone alternent.

Pour peindre toutes les images d'un scénario, silhouettes et jetons compris, avec ComfyUI et Z-Image Turbo, s'ils sont installés sur le PC : `python -m backend.build_images data/scenarios/images/<scénario>.json`, hors partie. Le format du fichier est décrit en tête de [build_images.py](backend/build_images.py).

Cet écran n'utilise ni la carte graphique ni le modèle. Son port (`MJ_TV_PORT`, 8001 par défaut) ne sert que cette page : aucune fiche, aucune action et aucun secret du scénario n'y passent.

### Pendant la partie
- **🎭 Action** : votre héros agit ou parle dans l'histoire. Maintenez le bouton (ou Espace) pour parler, ou écrivez puis **Agir** (Entrée).
- **💬 Question** : vous parlez au MJ hors jeu (argent, points de vie, règles, rappel de l'histoire). Aucun PNJ ne répond et le temps n'avance pas. Maintenez le bouton, ou écrivez puis **Question** (Maj + Entrée). En mains-libres, commencez par « MJ, … ».
- **Relire avant d'envoyer** : quand vous relâchez le bouton, la phrase reconnue arrive dans la zone de texte. Corrigez-la si besoin, puis touchez **Envoyer** ou **Annuler** (Entrée ou Échap au clavier). En mains-libres, elle part toujours directement.
- **🗺️ Carte des lieux** (dans ☰ sur un téléphone) : les lieux visités et ceux dont un personnage ou le MJ a parlé, y compris les pièces découvertes en jouant. Une sortie que personne n'a encore nommée n'y figure pas : **🧭 Où peut-on aller ?** la demande au MJ. Touchez un lieu pour vous y rendre, ou **📺 Montrer sur la télé**.
- **👥 Personnages rencontrés** (« Rencontres » sur le PC, dans ☰ sur un téléphone) : portrait, rôle connu, descriptif, attitude envers le groupe et dernier endroit où on l'a vu. Une fiche apparaît quand le personnage parle ou que le récit le nomme. Ses secrets n'y figurent jamais. Le descriptif vient du champ `public_look` du scénario.
- **🔄 Recommencer** : relance la même histoire depuis le début, avec des héros neufs. L'ancienne partie reste dans la liste. Pour une autre histoire : **📚 Scénarios**, puis **▶ Lancer**.
- **Annuler le tour** : revient avant la dernière action (10 tours au maximum) : récit, dés, objets, horloge et indices.
- **Couper le MJ** : arrête la voix en cours sans toucher à la partie.
- **Repos** : court ou long. Le temps passe et les menaces avancent.
- **📖 Résumé MJ** ou « Où en sommes-nous ? » : le MJ rappelle la situation sans faire avancer l'histoire.

### Lancer les tests
Les tests n'utilisent ni le modèle ni la voix. Le dossier indiqué par `CHRONIQUES_DATA_DIR` protège vos vraies parties ; il lui faut une copie des scénarios et de la banque de voix :
```powershell
$env:CHRONIQUES_DATA_DIR = "$env:TEMP\chroniques-tests"
New-Item -ItemType Directory -Force "$env:CHRONIQUES_DATA_DIR\scenarios"
Copy-Item data\scenarios\*.json "$env:CHRONIQUES_DATA_DIR\scenarios\"
Copy-Item -Recurse -Force data\voice_bank "$env:CHRONIQUES_DATA_DIR\"
$env:PYTHONPATH = "."; $env:MJ_LLM_BACKEND = "off"; $env:OLLAMA_URL = "http://127.0.0.1:9"; $env:MJ_TTS_ENGINE = "browser"
.\.venv\Scripts\python.exe -X utf8 tests\test_revision_v35.py
```
Même commande pour les autres fichiers `tests/test_*.py`. La partie libre de 100 tours avec le vrai modèle est décrite dans [docs/VALIDATION_100.md](docs/VALIDATION_100.md).

---

## Fonctionnalités clés

- **Streaming bout-en-bout (`~1,8–2,3 s` avant la 1re voix)** : un seul appel LLM streamé avec préfixe KV-cache stable, interception instantanée des jets `[ROLL: ...]`, streaming audio PCM16 sub-seconde (`0,33 s` par paquet de 800 ms) et lecture WebAudio API gapless.
- **Base de 200 Voix Françaises Verrouillées + Casting à la volée** : 200 profils référencés en SQLite (`voice_catalog`) avec archétypes physiques et accents naturels en français (nains bruts, elfes distingués, accents japonais/chinois/coréens/américains/africains/maghrébins/européens pour Cthulhu & Cyberpunk, créatures Warhammer, IA/robots), attribués automatiquement aux PNJ selon l'univers + **🎙️ Explorateur des 200 Voix** dans ⚙️.
- **Mémoire 3 Niveaux anti-hallucination (16 384 tokens)** : distinction stricte entre la **mémoire instantanée** (jusqu'à 36 messages complets de la scène/dialogue/combat en cours + journal de combat, zéro perte par RAG au milieu d'un échange) et la **mémoire globale** (SQLite déterministe + chronique glissante `campaign_recap` + RAG CPU long terme).
- **Horloge de temps de fiction interprété (`elapsed_minutes`)** : le MJ interprète la durée diégétique de chaque action — jamais le temps réel de réflexion des joueurs (un tour de combat est plafonné à `1 min` max ; un voyage de 5 h avance `+300 min` et fait progresser les horloges de menace proportionnellement).
- **World Engine impartial (façon Voyage.io)** : 6 stats (`FOR/DEX/CON/INT/SAG/CHA`), compétences, jets D20 avec critiques (1 et 20), combat au tour par tour avec initiative, PV, CA, dégâts calculés en Python, inventaire, potions, XP et montée de niveau.
- **Directeur d'Histoire & Catalogue de 50 Scénarios Humains (Anti-Slop)** : 50 vrais PDF classés en 5 catégories (**Cyberpunk, Fantasy, Warhammer, Cthulhu, Médiéval-Fantastique**) compilables en 1 clic avec `Qwen 4` + 2 scénarios Creative Commons prêts (*La Flèche Aveugle au Ciel*, *Lady Blackbird*) pilotés par un graphe de nœuds, des indices, des *flags*, des horloges de menace (*Blades in the Dark*) et des secrets PNJ avec conditions de craquage.
- **Studio Créateur d'Univers Libre** : démarrez dans *Les Cendres de Val-d'Ombre* ou créez n'importe quel univers (Dark Fantasy, Cyberpunk, Space Opera, Horreur 1925, Pirates) en 1 clic.

## Règles de jeu

This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0 International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.
