# Suivi du Projet — Chroniques (MJ IA Local)

**Dernière mise à jour :** 21 décembre 2026  
**Dépôt GitHub :** https://github.com/SnowSnowChowChow/chroniques-mj-local  
**Machine cible :** NVIDIA RTX 5070 (12 Go VRAM) · AMD Ryzen 7 9800X3D · 32 Go DDR5 RAM

---

## 1. État actuel (V3 — Opérationnelle)

| Brique | État | Implémentation actuelle | Performances mesurées (RTX 5070) |
|---|---|---|---|
| **Cerveau MJ (LLM)** | ✅ Terminé | `llama-server` b13548 CUDA 13.5 (`--fit on --fit-target 4200`, `-np 1`, KV-cache q8_0, thinking off, `json_mode` contraint) avec **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** par défaut *(GGUF Gemma 4 supprimé, 15,64 Go libérés)* + repli **Ollama** | 47–52 tok/s à chaud, 1er token ~1,2–1,5 s, ~8,0–8,6 Go VRAM + 11,7 Go RAM |
| **Streaming bout-en-bout** | ✅ Terminé | Orchestrateur 1-passe streamé ([gm_orchestrator.py](../backend/gm_orchestrator.py)) → interception instantanée `[ROLL:]` / `[COMBAT_START:]` → file GPU parallèle `FasterQwen3TTS` → lecteur **WebAudio PCM16 gapless** ([app.js](../frontend/app.js)) | **1re voix audible en `1,8–2,3 s`** à chaud (`~3,4–3,5 s` avec vrai jet D20 World Engine) |
| **Base de 200 Voix FR verrouillées** | ✅ Terminé | **200 voix françaises** (archétypes physiques, espèces, accents multiculturels, 5 univers) indexées en SQLite `voice_catalog`, casting PNJ à la volée par univers ; socle initial de 18 voix générées via `Qwen3-TTS-1.7B-VoiceDesign` + double contrôle qualité (**Whisper FR** + **hauteur vocale F0 Hz**), empreintes ICL pré-extraites en `.npz` (~6,5 Ko/voix) chargées en RAM pour **`Qwen3-TTS-12Hz-0.6B-Base`** CUDA Graphs | **1er paquet audio en `0,30–0,34 s`** (`RTF ~0,33×`), ~2,1–2,3 Go VRAM, timbre verrouillé d'une phrase et d'un tour à l'autre |
| **Directeur d'Histoire (`Story Director`)** | ✅ Terminé | Moteur déterministe ([story_director.py](../backend/story_director.py) + tables SQLite `story_nodes`, `threat_clocks`, `story_flags`) : graphe de nœuds/indices/flags, horloges de menace *Blades in the Dark* (échecs, temps, anti-stagnation), fiches PNJ enrichies (`veut` / `sait` / `cache` + `condition de craquage`) et onglet UI **📜 Scénario** (avec bascule **👁️ Vue MJ**) | **0 Go VRAM**, < 1 ms/tour, préfixe KV-cache préservé |
| **Compilateur de Scénarios Humains** | ✅ Terminé | Pipeline hors-partie ([scenario_compiler.py](../backend/scenario_compiler.py)) : extraction PDF multi-colonnes (`pymupdf`), Markdown/TXT/JSON, détection EN→FR, 4 passes JSON contraintes sur `Qwen 4` partageant le même KV-cache + casting auto des 18 voix FR + bibliothèque 1 clic (**📚 Scénarios**) | Compilation complète d'un PDF anglais → Pack FR jouable en **~90 s** (100 % local), 2 scénarios CC prêts à jouer |
| **World Engine (Règles D20)** | ✅ Terminé | Moteur déterministe Python + SQLite ([world_engine.py](../backend/world_engine.py), [dice.py](../backend/dice.py)) : 6 stats, compétences, critiques 1/20, combat/initiative, inventaire, quêtes, relations PNJ | 0 Go VRAM, exécution < 1 ms |
| **Mémoire Long Terme (RAG)** | ✅ Terminé | SQLite + `embeddinggemma-2:270m` forcé sur CPU (`num_gpu=0`) + fast-path lexical ([memory.py](../backend/memory.py)) | **0 Go VRAM** (laisse 100 % du GPU à Qwen 4 + TTS) |
| **Reconnaissance vocale (STT)** | ✅ Terminé | `faster-whisper` (`small` int8 sur CPU Ryzen 9800X3D) + vocabulaire dynamique de campagne ([stt_service.py](../backend/stt_service.py)) | **0 Go VRAM**, ~0,4–0,5 s |
| **Interface Web & Serveur LAN** | ✅ Terminé | FastAPI + WebSockets temps réel, texte streamé mot-à-mot, onglets Combat / Scénario / PNJ / Monde, modale **📚 Scénarios**, mode Table PC (`http://localhost:8000`) et mode Joueur Mobile HTTPS | Multi-appareils mis en pause volontairement pour prioriser l'expérience solo/scénario |

> **Coexistence GPU vérifiée :** `Qwen4-35B-A3B` (`~8,0 Go`) + `FasterQwen3TTS 0.6B-Base` CUDA Graphs (`~2,1–2,3 Go`) + Windows = **`~11,2–11,4 Go / 12,2 Go VRAM`** (~600–750 Mo de marge propre, zéro OOM, libération complète à l'arrêt).

---

## 2. Journal des jalons réalisés

### V1 — 12 décembre 2026 (`4e787f6`)
- Création complète du socle **Chroniques** : World Engine déterministe, base SQLite, campagne par défaut *Les Cendres de Val-d'Ombre*, Studio créateur d'univers, RAG `embeddinggemma-2:270m`, STT `faster-whisper`, TTS `FasterQwen3TTS` CUDA Graphs (`0.6B-CustomVoice`), serveur LAN HTTP/HTTPS + QR Code et interface Web responsive.
- Passage initial sur `qwen3.5:9b` (Ollama) + streaming phrase-par-phrase (~9,4 s avant 1re voix).
- Publication initiale sur GitHub.

### V2 — 20–21 décembre 2026
- **Benchmark comparatif de 3 LLM débridés/locaux** sur 5 scènes JDR FR (voir [BENCHMARK_LLM.md](BENCHMARK_LLM.md)) : victoire nette de **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** en hybride VRAM+RAM face à `Gemma-4-26B-A4B-uncensored` (`Q4_K_M`) et `qwen3.5:9b`.
- **Intégration `llama-server` MoE hybride** ([llama_service.py](../backend/llama_service.py)) avec gestion VRAM intelligente (`--fit-target 4200` avant TTS / `1400` si TTS déjà chargé) et sélection du moteur/modèle GGUF dans ⚙️.
- **Vrai streaming bout-en-bout** : orchestrateur 1-passe avec préfixe KV-cache stable, interception immédiate de `[ROLL:]`, streaming PCM16 sub-seconde (`chunk_size=10` → 800 ms d'audio dès `0,33 s`) et lecteur WebAudio API gapless avec effets zéro latence.
- **Banque de 18 Voix Françaises Verrouillées** ([voice_bank.py](../backend/voice_bank.py), [build_voice_bank.py](../backend/build_voice_bank.py)) :
  - Génération de 18 archétypes français distincts + validation automatique Whisper FR + validation acoustique F0 (Hz) pour garantir le genre/registre exact (ex. `narrateur_cinema` à `95,2 Hz`, `monstre_abyssal` à `75,6 Hz`, `dame_noble` à `216,2 Hz`).
  - Pré-extraction des 18 empreintes ICL en `.npz` pour `Qwen3-TTS-12Hz-0.6B-Base` (défaut automatique `qwen3_bank`).
  - Fusion des répliques consécutives d'un même personnage + température TTS verrouillée (`0,45`) pour supprimer toute dérive de voix entre phrases.
- **Filtrage anti-réflexion interne** : blocage strict des balises `[réflexion]`, `[analyse]`, `[think]`, `[note]`, etc. pour qu'elles ne soient jamais affichées comme PNJ ni lues à voix haute.
- **Veille scénarios humains (anti-slop)** : sélection des meilleurs scénarios gratuits FR & EN dans [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md).

### V3 — 21 décembre 2026 *(Directeur d'Histoire & Scénarios Humains)*
- **Directeur d'Histoire déterministe** ([story_director.py](../backend/story_director.py) + migration SQLite sans perte dans [database.py](../backend/database.py)) :
  - Tables `story_nodes`, `threat_clocks`, `story_flags` et fiches PNJ enrichies (`motivations` / `knows` / `secrets` / `crack_condition` / `secret_revealed`).
  - Déblocage automatique du graphe par *flags*, découverte d'indices (`clues_found`), horloges de menace *Blades in the Dark* (échecs D20, temps, déplacements, détecteur anti-stagnation au bout de 3 tours inactifs) et injection directe d'événements obligatoires dans le prompt MJ tout en préservant le préfixe KV-cache.
  - Campagne par défaut *Les Cendres de Val-d'Ombre* enrichie avec 5 nœuds, 2 horloges et conditions de craquage PNJ.
- **Compilateur / Importateur de Scénarios Humains** ([scenario_compiler.py](../backend/scenario_compiler.py)) :
  - Lecture PDF multi-colonnes (`pymupdf`), Markdown, TXT et packs JSON + détection automatique EN → FR.
  - Pipeline en **4 passes JSON contraintes** (`response_format: json_object`) partageant le même préfixe KV-cache GPU sur `Qwen4-35B-A3B` (vérifié en direct sur *The Sky-Blind Spire* : ~90 s sans troncature) + mode heuristique hors-ligne + CLI (`python -m backend.scenario_compiler`).
  - API REST (`/api/scenarios/library`, `/api/scenarios/import`, `/api/campaigns/{id}/director/...`) et interface Web (**📚 Scénarios** + onglet **📜 Scénario** avec bascule anti-spoiler **👁️ Vue MJ**).
- **Premiers vrais scénarios humains Creative Commons prêts à jouer** dans `data/scenarios/` et préchargés dans `data/chroniques.db` :
  - ***La Flèche Aveugle au Ciel*** (*The Sky-Blind Spire*, Michael Prescott, CC BY-NC 3.0 — 9 lieux, 5 PNJ, 8 nœuds, 3 horloges, voix FR verrouillées).
  - ***Lady Blackbird — Évasion de la Main du Chagrin*** (John Harper, CC BY-NC-SA 4.0 — 6 lieux, 6 PNJ, 6 nœuds, 3 horloges, 2 PJ prétirés, voix FR verrouillées).
- **Nettoyage disque** : suppression du GGUF Gemma 4 (`15,64 Go` libérés).
- **50 scénarios humains téléchargés** (10 × Cyberpunk, Fantasy, Warhammer, Cthulhu, Médiéval-Fantastique) dans `data/scenarios/sources/`, catalogue filtrable et compilation 1 clic dans **📚 Scénarios** (voir [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md)).
- **200 voix FR verrouillées** : `voice_catalog_200.py`, `.wav` + `.npz`, table SQLite, matcher universe-aware, **🎙️ Explorateur des 200 Voix** dans ⚙️. Audit Whisper FR + F0 ; quelques voix limites restent perfectibles.
- **Mémoire 3 niveaux, contexte `16 384` tokens** : scène instantanée (jusqu'à 36 messages + journal de combat, sans RAG au milieu d'une scène), chronique glissante `campaign_recap`, état SQLite déterministe + RAG CPU.
- **Horloge de temps de fiction** : `elapsed_minutes` interprété par le MJ (jamais le temps réel des joueurs), tour de combat plafonné à 1 min, voyage 5 h = 300 min, horloges de menace liées au temps.
- Tests : `test_world_engine`, `test_api`, `test_story_director` OK.

---

## 3. Ce qu'il reste à faire (Roadmap priorisée)

### Priorité 1 — Scénarios humains & Directeur d'Histoire (anti-slop) ✅ Terminé !
- [x] **Directeur d'Histoire déterministe (`Story Director`)** : graphe de nœuds (`story_nodes`), horloges de menace (`threat_clocks`), *flags* (`story_flags`) et fiches PNJ enrichies (`veut`, `sait`, `cache` + `condition_craquage`).
- [x] **Compilateur / Importateur de vrais scénarios (PDF / Markdown / TXT / JSON)** : pipeline 4 passes JSON contraintes avec traduction FR automatique, casting des 18 voix FR, API et UI **📚 Scénarios**.
- [x] **Premiers vrais scénarios humains chargés** : *La Flèche Aveugle au Ciel* (*The Sky-Blind Spire*) et *Lady Blackbird* prêts à lancer dans la base et la bibliothèque.

### Priorité 2 — Polissage Voix, Cerveau & Immersion *(prochaine étape)*
- [x] ~~Supprimer le GGUF Gemma 4 pour libérer ~16 Go~~ *(fait : 15,64 Go libérés)*.
- [ ] **Test optionnel `Qwen4-35B-A3B` en `UD-Q2_K_XL` (+3 Go)** : vérifier si ce cran au-dessus gomme les rares micro-fautes d'orthographe du `UD-IQ2_XS` tout en gardant la même vitesse.
- [ ] **UI d'ajout de voix perso dans la Banque FR** : brancher un bouton dans ⚙️ vers `POST /api/voices/bank/upload` pour importer directement des voix créées avec *VoiceStudio* ou des extraits `.wav`/`.mp3`.
- [ ] **Ambiance sonore / musique locale** (piste *ACE Music* ou boucles locales par lieu/combat) et/ou portraits/illustrations de scènes.
- [ ] **Affinage VAD `faster-whisper`** : ajuster `vad_filter` dans [stt_service.py](../backend/stt_service.py) si des phrases vocales très courtes (< 1,5 s) sont encore coupées.

### Priorité 3 — Multi-utilisateurs & Distance *(mis de côté pour plus tard)*
- [ ] **Mode multi-joueurs LAN Wi-Fi** : essais réels à plusieurs téléphones autour d'une table.
- [ ] **Jeu à distance sur Internet** : bouton **🌐 Partager sur Internet** via Cloudflare Tunnel (`cloudflared`) + mot de passe de table optionnel.
- [ ] **Export / sauvegarde / duplication de campagnes**.

---

## 4. Documents liés
- [BENCHMARK_LLM.md](BENCHMARK_LLM.md) — Benchmark complet RTX 5070 (Qwen 4 vs Gemma 4 vs Qwen 3.5) et audit acoustique des 18 voix FR.
- [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md) — Catalogue des meilleurs scénarios humains gratuits (FR & EN) prêts à adapter.
- [README.md](../README.md) — Guide d'installation et de lancement rapide.
