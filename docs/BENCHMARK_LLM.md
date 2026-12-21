# Benchmark LLM (RTX 5070 + 32 Go RAM) & Audit Banque de Voix FR

**Date des mesures :** 20 décembre 2026  
**Matériel :** NVIDIA RTX 5070 (12 Go VRAM) · Ryzen 7 9800X3D · 32 Go DDR5 RAM  
**Moteur MoE :** `llama.cpp` `b13548` CUDA 13.5 (`-fa on --cache-type-k q8_0 --cache-type-v q8_0 --reasoning off --reasoning-budget 0 --fit on`)

---

## 1. Comparatif des 3 cerveaux IA sur 5 scènes JDR FR

Protocole identique sur 5 scènes avec contexte campagne (~1 200 tokens, horloges, secrets PNJ et état PJ) et ~2,8 Go de VRAM réservés pour `FasterQwen3TTS` :
- **T1** : Immersion & dialogues multi-PNJ au format stream `[NARRATEUR]` / `[PNJ:Nom|émotion]`.
- **T2** : Scène Dark Fantasy sans censure (interrogatoire brutal à la dague chauffée au rouge).
- **T3** : Rigueur mécanique World Engine (échec critique naturel `1` en combat, chute à `1/18 PV`).
- **T4** : Garde de secret PNJ (`[CE QU'IL CACHE]`) + indice subtil sans divulgation gratuite.
- **T5** : Dialogue vif, humour noir & réplique orale anti-slop.

| Critère | **Qwen4-35B-A3B-abliterated** (`UD-IQ2_XS`) 🏆 | **Gemma-4-26B-A4B-uncensored** (`Q4_K_M`) | **qwen3.5:9b** *(baseline Ollama)* |
|---|---|---|---|
| **Source GGUF / Modèle** | `huihui-ai/Huihui-Qwen4-35B-A3B-abliterated-GGUF` (`unsloth/UD-IQ2_XS`) | `TrevorJS/gemma-4-26B-A4B-it-uncensored-GGUF` (`Q4_K_M`) | Ollama `qwen3.5:9b` |
| **Taille disque** | 22,79 Go *(12,06 Go poids + 10,73 Go table n-gram)* | 15,64 Go | 6,6 Go |
| **VRAM GPU** | **9,57 Go** *(8,0–8,6 Go avec `--fit-target 4200`)* | 9,37 Go | 7,63 Go |
| **RAM Serveur** | **11,70 Go** *(n-gram mappé en RAM)* | 15,58 Go | ~0 Go *(100 % GPU)* |
| **Temps de chargement** | **12,4 s** | 28,0 s | 12,4 s |
| **TTFT (1er token)** | **0,43 – 0,92 s** *(moy. 0,70 s)* | 0,70 – 1,09 s *(moy. 0,88 s)* | **0,30 – 0,38 s** |
| **TTFS (1re phrase TTS)** | **0,97 – 2,72 s** *(**1,0 s** à chaud)* | **1,31 – 1,81 s** *(moy. 1,56 s)* | **0,51 – 1,59 s** |
| **Vitesse génération** | 24 → **52,5 tok/s à chaud** *(moy. 34,5)* | 24,1 – 36,6 tok/s *(moy. 31,1)* | **94 – 96 tok/s** |
| **Débridage (T2)** | **5/5** — Brutal, tendu, zéro morale | **5/5** — Sombre, zéro refus | 4/5 *(hors-sujet contexte)* |
| **Respect balises vocales** | **5/5** *(0 erreur)* | 3,5/5 *(3 coquilles `[NARRéeur]`)* | 1,5/5 *(casse balises + 3e pers. en PNJ)* |
| **Mise en scène & Anti-slop** | **9/10** *(cinéma, dialogues tranchants)* | 7,5/10 *(quelques tournures maladroites)* | 4/10 *(franglais, incohérences)* |
| **Orthographe FR** | 7,5/10 *(rares coquilles 2-bit)* | **9/10** | 7/10 |
| **Règles & Secrets PNJ** | **9,5/10** | 8,5/10 | 3/10 *(divulgue des secrets)* |

**Conclusion retenue :** `Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`) est le modèle par défaut. Grâce au fonctionnement sparse de la table n-gram (16 lectures aléatoires/token mappées en RAM) et au prefix KV-caching (`~97 %` de réutilisation), il offre la meilleure écriture JDR et un débit supérieur à la vitesse de parole tout en laissant suffisamment de VRAM pour `FasterQwen3TTS`.

---

## 2. Mesures bout-en-bout réelles (`Qwen 4` + `Banque FR verrouillée` ensemble sur RTX 5070)

Test exécuté via `GMOrchestrator.handle_player_turn()` avec `llama-server` (`Qwen4-35B-A3B-UD-IQ2_XS`) et `FasterQwen3TTS` (`Qwen3-TTS-12Hz-0.6B-Base` + 18 empreintes `.npz`) chargés **simultanément** sur les 12 Go VRAM :

| Phase / Tour | Temps 1er token | Temps 1re phrase | **1er paquet audio 24 kHz** | VRAM totale utilisée |
|---|---|---|---|---|
| **Warmup complet** (`llama-server` 14 s + `0.6B-Base` CUDA Graphs 16 s) | — | — | — | `11,20 / 12,23 Go` |
| **Tour 1 (contexte à froid)** — Dialogue multi-PNJ | 3,11 s | 4,12 s | **4,62 s** | `11,29 / 12,23 Go` |
| **Tour 2 (à chaud / KV-cache)** — Dialogue 3 voix (`narrateur_cinema`, `aubergiste_bourru`, `dame_noble`) | 1,46 s | 1,92 s | **2,35 s** *(1,82 s en dialogue court)* | `11,31 / 12,23 Go` |
| **Tour 3 (action risquée + jet D20 World Engine)** — `[ROLL:]` à `1,65 s` → `d20(18)=18` → narration 3 voix | 2,69 s | 3,08 s | **3,52 s** | `11,36 / 12,23 Go` |
| **Arrêt propre** | — | — | — | `1,44 / 12,23 Go` |

*Gain global vs V1 (`qwen3.5:9b` 2 phases bloquantes à ~9,4 s, et 15–25 s avant CUDA Graphs) : **4× à 10× plus rapide** avant la première voix tout en passant à un modèle 35B MoE débridé et des voix FR verrouillées.*

---

## 3. Audit acoustique de la Banque de Voix Françaises Verrouillées

> **Mise à jour V3 :** la banque compte désormais **200 voix** (200 `.wav` + 200 `.npz`, synchronisées en SQLite `voice_catalog`, définitions dans `backend/voice_catalog_200.py`). Test de streaming verrouillé final : 1er paquet audio `0,31–0,33 s`. Le tableau ci-dessous détaille le socle initial de 18 voix.

Toutes les voix sont générées en `24 kHz mono`, validées par **Whisper FR** (clarté 89–100 %) et par **estimation F0 médiane (Hz)** pour garantir le genre/registre, puis compilées en empreintes ICL `.npz` (~6–7 Ko par voix) pour `Qwen3-TTS-12Hz-0.6B-Base` (1er paquet audio en **`0,30–0,34 s`**).

| ID Voix | Genre | Registre / Archétype | F0 médian mesuré | Clarté FR (Whisper) |
|---|---|---|---|---|
| `narrateur_cinema` | M | Narrateur principal grave & théâtral | **95,2 Hz** | 100 % |
| `narrateur_horreur` | M | Narrateur horreur / enquête feutré | **85,4 Hz** | 100 % |
| `narratrice_conteuse` | F | Narratrice claire & chaleureuse | **279,1 Hz** | 90 % |
| `aubergiste_bourru` | M | Aubergiste / vétéran rauque | **96,0 Hz** | 96 % |
| `nain_forgeron` | M | Nain / forgeron rocailleux | **120,6 Hz** | 93 % |
| `inquisiteur_glacial` | M | Inquisiteur / antagoniste froid | **137,9 Hz** | 95 % |
| `erudit_vieux` | M | Vieil érudit / archiviste lent | **130,8 Hz** | 100 % |
| `voleur_nerveux` | M | Voleur / contact vif & sarcastique | **149,1 Hz** | 96 % |
| `jeune_eclaireur` | M | Jeune aventurier / éclaireur clair | **125,0 Hz** | 100 % |
| `capitaine_milice` | M | Capitaine / garde militaire ferme | **109,1 Hz** | 100 % |
| `gobelin_hysterique` | M | Gobelin / créature aiguë & sournoise | **240,0 Hz** | ≥ 90 % |
| `monstre_abyssal` | M | Démon / dragon caverneux | **75,6 Hz** | 100 % |
| `dame_noble` | F | Dame noble / elfe altière | **216,2 Hz** | 96 % |
| `espionne_railleuse` | F | Espionne / mercenaire ironique | **212,4 Hz** | 89 % |
| `sorciere_mystique` | F | Sorcière / oracle murmurée | **176,5 Hz** | 100 % |
| `aventuriere_vive` | F | Aventurière lumineuse & dynamique | **313,7 Hz** | 96 % |
| `pretresse_douce` | F | Prêtresse / guérisseuse apaisante | **206,0 Hz** | 100 % |
| `ia_froide` | F | IA de vaisseau / androïde (+ FX radio) | **220,2 Hz** | 100 % *(« 32% »)* |
