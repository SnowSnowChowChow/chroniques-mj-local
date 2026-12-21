# Suivi du Projet — Chroniques (MJ IA Local)

**Dernière mise à jour :** 21 décembre 2026  
**Dépôt GitHub :** https://github.com/SnowSnowChowChow/chroniques-mj-local  
**Machine cible :** NVIDIA RTX 5070 (12 Go VRAM) · AMD Ryzen 7 9800X3D · 32 Go DDR5 RAM

---

## 1. État actuel (V3.2)

**[Reprise rapide · PNJ et 100 tours](VALIDATION_100.md)** — Qwen4 inchangé. Commencer par reproduire le tour 100 sur une nouvelle copie de la Flèche.

### Six améliorations à traiter après la V3.2

| Priorité | Objectif | Comment le vérifier |
|---|---|---|
| P1 | Synchroniser la narration et la sauvegarde | Détruire l’autel sans intervention du script. Après redémarrage, la quête doit être résolue une seule fois. |
| P1 | Mémoriser les témoins, rumeurs et promesses | Un témoin se rappelle une promesse. Un absent ne la connaît qu’après transmission et peut citer sa source. |
| P1 | Jouer 100 tours libres et tester plusieurs fins | Laisser les joueurs choisir les déplacements et les actions. Rejouer la bifurcation finale pour comparer le vœu et la destruction de l’autel. |
| P2 | Faire agir les PNJ selon leurs motivations | Face à une promesse rompue, vérifier que chaque PNJ réagit selon ses intérêts et ce qu’il sait, sans décider pour le joueur. |
| P2 | Poursuivre l’écoute des 200 voix en jeu | Comparer à l’aveugle les timbres proches, vérifier le naturel et l’archétype sur plusieurs répliques, puis régénérer et réécouter les voix qui posent problème. |
| P3 | Renforcer les ambiances sonores | Tester les transitions entre lieux et combats avec le micro ouvert. Vérifier que les voix restent intelligibles. |

| Contrôle | Résultat et limite |
|---|---|
| PNJ | Mémoire individuelle persistante en dialogue direct. 100 tours guidés dont 85 dialogues, cinq PNJ et deux combats. La résolution finale a nécessité une confirmation. |
| Import | Les 323 blocs des 50 PDF restituent tout le texte extrait. Qwen4 a conservé le dénouement d’un test de sept blocs. La fidélité des 50 scénarios reste à vérifier en jeu. |
| Continuité | 50 tours, quatre lieux, deux combats et reprise au tour 26. Les deux questions finales ont échoué initialement puis réussi après correction sur une copie de la partie. |
| Voix et ambiance | 20 références renouvelées sur 200. Cinq ambiances testées par programme. L’écoute avec le micro ouvert reste à faire. |
| Sauvegardes | Copie SQLite au premier démarrage du jour. Export ZIP complet restauré dans un dossier de test. Les modèles et exécutables restent sur la machine. |

[Résultats détaillés et restauration](VALIDATION_50.md) · [Audit initial](AUDIT_PROJET.md)


| Brique | État | Implémentation actuelle | Performances mesurées (RTX 5070) |
|---|---|---|---|
| **Cerveau MJ (LLM)** | ✅ Terminé | `llama-server` b13548 CUDA 13.5 (`--fit on --fit-target 4200`, `-np 1`, KV-cache q8_0, thinking off, `json_mode` contraint) avec **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** par défaut *(GGUF Gemma 4 supprimé, 15,64 Go libérés)* + repli **Ollama** | 47–52 tok/s à chaud, 1er token ~1,2–1,5 s, ~8,0–8,6 Go VRAM + 11,7 Go RAM |
| **Streaming bout-en-bout** | ✅ Terminé | Orchestrateur 1-passe streamé ([gm_orchestrator.py](../backend/gm_orchestrator.py)) → interception instantanée `[ROLL:]` / `[COMBAT_START:]` → file GPU parallèle `FasterQwen3TTS` → lecteur **WebAudio PCM16 gapless** ([app.js](../frontend/app.js)) | **1re voix audible en `1,8–2,3 s`** à chaud (`~3,4–3,5 s` avec vrai jet D20 World Engine) |
| **Base de 200 Voix FR verrouillées** | ✅ Terminé | **200 voix françaises** (archétypes physiques, espèces, accents multiculturels, 5 univers) indexées en SQLite `voice_catalog`, casting PNJ à la volée par univers ; socle initial de 18 voix générées via `Qwen3-TTS-1.7B-VoiceDesign` + double contrôle qualité (**Whisper FR** + **hauteur vocale F0 Hz**), empreintes ICL pré-extraites en `.npz` (~6,5 Ko/voix) chargées en RAM pour **`Qwen3-TTS-12Hz-0.6B-Base`** CUDA Graphs | **1er paquet audio en `0,30–0,34 s`** (`RTF ~0,33×`), ~2,1–2,3 Go VRAM, timbre verrouillé d'une phrase et d'un tour à l'autre |
| **Directeur d'Histoire (`Story Director`)** | ✅ Terminé | Moteur déterministe ([story_director.py](../backend/story_director.py) + tables SQLite `story_nodes`, `threat_clocks`, `story_flags`) : graphe de nœuds/indices/flags, horloges de menace *Blades in the Dark* (échecs, temps, anti-stagnation), fiches PNJ enrichies (`veut` / `sait` / `cache` + `condition de craquage`) et onglet UI **📜 Scénario** (avec bascule **👁️ Vue MJ**) | **0 Go VRAM**, < 1 ms/tour, préfixe KV-cache préservé |
| **Compilateur de Scénarios Humains** | ✅ Terminé | Pipeline hors-partie ([scenario_compiler.py](../backend/scenario_compiler.py)) : extraction PDF multi-colonnes (`pymupdf`), Markdown/TXT/JSON, détection EN→FR, 4 passes JSON contraintes sur `Qwen 4` partageant le même KV-cache + casting dans la banque de 200 voix + bibliothèque 1 clic (**📚 Scénarios**) | Compilation complète d'un PDF anglais → Pack FR jouable en **~90 s** (100 % local), 2 scénarios CC prêts à jouer |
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
- **Mémoire 3 niveaux, contexte `16 384` tokens** : scène instantanée (jusqu'à 36 messages + journal de combat, avec recherche de souvenirs), chronique glissante `campaign_recap`, état SQLite déterministe + RAG CPU.
- **Horloge de temps de fiction** : `elapsed_minutes` interprété par le MJ (jamais le temps réel des joueurs), tour de combat plafonné à 1 min, trajet manuel de 5 h validé à 300 min, horloges de menace liées au temps.
- Tests : `test_world_engine`, `test_api`, `test_story_director` OK.

---

## 3. Ce qu'il reste à faire (Roadmap priorisée)

### Priorité 1 — Cohérence du MJ et mémoire des PNJ

- [x] Isoler la mémoire des dialogues directs et vérifier la reprise après 50 tours sur 100.
- [x] Tester un scénario humain jusqu’au choix final, avec contrôle des prérequis, de la cécité au bleu et de la confirmation manuelle.
- [x] Ajouter des protections contre les décisions imposées, les objets inventés et le retour des PNJ morts. Ces contrôles restent partiels.
1. [ ] Comparer narration et SQLite avant chaque validation, signaler les écarts et refaire la fin sans validation du script.
2. [ ] Modéliser les témoins, les rumeurs et les sources des informations. Tester objets confiés, dettes, mensonges et changements de relation.
3. [ ] Restaurer le parcours des salles numérotées et les conséquences du vœu. Valider ensuite un module long avec références aux pages.
4. [ ] Reprendre une compilation interrompue au dernier bloc validé et afficher sa progression.

### Priorité 2 — Confort de jeu et immersion

- [ ] Tester les voix en dialogue avec micro, bruit de fond et interruptions. Vérifier la distinction des PNJ proches et le retour du son après prise de parole.
- [ ] Ajouter une interface de sauvegarde avec aperçu de la partie, date, taille et restauration dans une copie.

- [x] **Revue vocale du 21 décembre** — extrait écouté pour les 200 voix, 20 références remplacées et testées sur une réplique commune en synthèse. 200 WAV distincts, 200 empreintes lisibles, index et SQLite concordants. 185 références passent les seuils automatiques, 10 sont hors plage de hauteur et 5 sous 80 % de mots retrouvés. Les alertes ne mesurent pas directement le naturel. [Comparatif avant, après et en jeu](../data/comparatif.html) et [banque complète](../data/ecoute.html) disponibles en local. Originaux dans `data/avant_revue/`. Relancer avec `python -m backend.audit_voice_bank`.
- [x] **[Validation de 50 tours et mode d’emploi des sauvegardes](VALIDATION_50.md)** — découpage sans perte des 50 PDF, reprise à mi-parcours, deux combats, rappel des engagements, sauvegarde quotidienne et export complet, ambiances Web Audio.
- [x] ~~Supprimer le GGUF Gemma 4 pour libérer ~16 Go~~ *(fait : 15,64 Go libérés)*.
- [ ] **UI d'ajout de voix perso dans la Banque FR** : brancher un bouton dans ⚙️ vers `POST /api/voices/bank/upload` pour importer directement des voix créées avec *VoiceStudio* ou des extraits `.wav`/`.mp3`.
- [ ] **Musique locale et portraits** — cinq ambiances procédurales disponibles.
- [ ] **Affinage VAD `faster-whisper`** : ajuster `vad_filter` dans [stt_service.py](../backend/stt_service.py) si des phrases vocales très courtes (< 1,5 s) sont encore coupées.

### Priorité 3 — Accès à plusieurs joueurs
- [ ] Avant tout partage, contrôler les permissions côté serveur et vérifier que les secrets du MJ restent absents des données envoyées aux joueurs.
- [ ] **Mode multi-joueurs LAN Wi-Fi** : essais réels à plusieurs téléphones autour d'une table.
- [ ] **Jeu à distance sur Internet** : bouton **🌐 Partager sur Internet** via Cloudflare Tunnel (`cloudflared`) + mot de passe de table optionnel.
- [ ] **Duplication sélective d’une campagne** — export et restauration de la base complète disponibles.

---

## 4. Documents liés
- [BENCHMARK_LLM.md](BENCHMARK_LLM.md) — Benchmark complet RTX 5070 (Qwen 4 vs Gemma 4 vs Qwen 3.5) et audit acoustique des 18 voix FR.
- [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md) — Catalogue des meilleurs scénarios humains gratuits (FR & EN) prêts à adapter.
- [README.md](../README.md) — Guide d'installation et de lancement rapide.
