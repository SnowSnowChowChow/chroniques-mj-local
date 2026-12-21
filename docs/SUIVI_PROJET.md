# Suivi du Projet — Chroniques (MJ IA Local)

**Dernière mise à jour :** 21 décembre 2026  
**Dépôt GitHub :** https://github.com/SnowSnowChowChow/chroniques-mj-local  
**Machine cible :** NVIDIA RTX 5070 (12 Go VRAM) · AMD Ryzen 7 9800X3D · 32 Go DDR5 RAM

---

## 1. État actuel (V2 — Opérationnelle)

| Brique | État | Implémentation actuelle | Performances mesurées (RTX 5070) |
|---|---|---|---|
| **Cerveau MJ (LLM)** | ✅ Terminé | `llama-server` b13548 CUDA 13.5 (`--fit on --fit-target 4200`, `-np 1`, KV-cache q8_0, thinking off) avec **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** par défaut + **`Gemma-4-26B-A4B-uncensored` (`Q4_K_M`)** et repli **Ollama** commutables dans ⚙️ | 47–52 tok/s à chaud, 1er token ~1,2–1,5 s, ~8,0–8,6 Go VRAM + 11,7 Go RAM |
| **Streaming bout-en-bout** | ✅ Terminé | Orchestrateur 1-passe streamé ([gm_orchestrator.py](../backend/gm_orchestrator.py)) → interception instantanée `[ROLL:]` / `[COMBAT_START:]` → file GPU parallèle `FasterQwen3TTS` → lecteur **WebAudio PCM16 gapless** ([app.js](../frontend/app.js)) | **1re voix audible en `1,8–2,3 s`** à chaud (`~3,4–3,5 s` avec vrai jet D20 World Engine) |
| **Banque de Voix FR verrouillées** | ✅ Terminé | **18 voix françaises natives** générées via `Qwen3-TTS-1.7B-VoiceDesign` + double contrôle qualité (**Whisper FR** + **hauteur vocale F0 Hz**), empreintes ICL pré-extraites en `.npz` (~6,5 Ko/voix) chargées en RAM pour **`Qwen3-TTS-12Hz-0.6B-Base`** CUDA Graphs | **1er paquet audio en `0,30–0,34 s`** (`RTF ~0,33×`), ~2,1–2,3 Go VRAM, timbre verrouillé d'une phrase et d'un tour à l'autre |
| **World Engine (Règles D20)** | ✅ Terminé | Moteur déterministe Python + SQLite ([world_engine.py](../backend/world_engine.py), [dice.py](../backend/dice.py)) : 6 stats, compétences, critiques 1/20, combat/initiative, inventaire, quêtes, relations PNJ | 0 Go VRAM, exécution < 1 ms |
| **Mémoire Long Terme (RAG)** | ✅ Terminé | SQLite + `embeddinggemma-2:270m` forcé sur CPU (`num_gpu=0`) + fast-path lexical ([memory.py](../backend/memory.py)) | **0 Go VRAM** (laisse 100 % du GPU à Qwen 4 + TTS) |
| **Reconnaissance vocale (STT)** | ✅ Terminé | `faster-whisper` (`small` int8 sur CPU Ryzen 9800X3D) + vocabulaire dynamique de campagne ([stt_service.py](../backend/stt_service.py)) | **0 Go VRAM**, ~0,4–0,5 s |
| **Interface Web & Serveur LAN** | ✅ Terminé | FastAPI + WebSockets temps réel, texte streamé mot-à-mot, mode Table PC (`http://localhost:8000`) et mode Joueur Mobile HTTPS (`https://<IP>:8443/?mode=player` + QR Code) | Multi-appareils mis en pause volontairement pour prioriser l'expérience solo/scénario |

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

---

## 3. Ce qu'il reste à faire (Roadmap priorisée)

### Priorité 1 — Scénarios humains & Directeur d'Histoire (anti-slop)
- [ ] **Directeur d'Histoire déterministe (`Story Director`)** :
  - Graphe de **Nœuds** (lieux clés, indices, révélations, conditions de déblocage via *flags* d'état).
  - **Horloges de Menace (*Clocks* façon *Blades in the Dark*)** : compteurs qui avancent en coulisses pour forcer des rebondissements et empêcher toute stagnation.
  - Fiches PNJ enrichies (`ce_qu_il_veut`, `ce_qu_il_sait`, `ce_qu_il_cache` + condition de craquage).
- [ ] **Compilateur / Importateur de vrais scénarios (PDF / Markdown)** : pipeline hors-partie qui analyse un scénario écrit par un humain (même en anglais → traduit proprement en FR) et génère automatiquement lieux, PNJ avec voix de la banque assignée, nœuds, indices, horloges et rencontres.
- [ ] **Charger un premier vrai scénario de référence** issu de [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md) (ex. *The Sky-Blind Spire*, *La Maison Corbitt*, *Lair of the Lamb*, *Lady Blackbird* ou la mini-campagne *AideDD*).

### Priorité 2 — Polissage Voix, Cerveau & Immersion
- [ ] **Test optionnel `Qwen4-35B-A3B` en `UD-Q2_K_XL` (+3 Go)** : vérifier si ce cran au-dessus gomme les rares micro-fautes d'orthographe du `UD-IQ2_XS` tout en gardant la même vitesse (et supprimer le GGUF Gemma 4 si non utilisé pour libérer ~16 Go).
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
