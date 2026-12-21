"""Banque de Voix Françaises Verrouillées (empreintes .npz pré-calculées pour Qwen3-TTS-0.6B-Base).

Chaque voix de la banque possède :
- Un extrait de référence propre en français natif (`data/voice_bank/<id>.wav`, 5–8 s, 24 kHz mono)
- Sa transcription exacte vérifiée par Whisper (`ref_text`)
- Son empreinte acoustique pré-extraite (`data/voice_bank/<id>.npz` : `ref_code` + `ref_spk_embedding`)

En partie, `FasterQwen3TTS` (`0.6B-Base` CUDA Graphs) charge directement le `.npz` depuis la RAM
(< 1 ms, zéro ré-encodage audio) en mode ICL : chaque personnage garde exactement le même timbre
et un vrai accent français natif d'une phrase et d'un tour à l'autre.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from .config import DATA_DIR

logger = logging.getLogger("chroniques.voice_bank")

VOICE_BANK_DIR = DATA_DIR / "voice_bank"
VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
VOICE_BANK_INDEX = VOICE_BANK_DIR / "bank.json"

# Catalogue des 18 archétypes français haute distinction (générés via VoiceDesign 1.7B + QA Whisper)
FRENCH_VOICE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "narrateur_cinema",
        "label": "Narrateur Cinéma — Homme grave, posé & théâtral",
        "gender": "M",
        "archetype": "Maître du Jeu, narrateur principal, dark fantasy, épique",
        "tags": ["narrator", "mj", "fantasy", "grave", "cinema"],
        "default_fx": "narrator",
        "f0_range": [80, 128],
        "instruct": (
            "A 48-year-old French man with a very deep, rich, warm, resonant bass-baritone male voice. "
            "Slow, calm, authoritative cinematic dark-fantasy audiobook narrator with a deep chest voice."
        ),
        "ref_text": (
            "La pluie de cendres tombe sans bruit sur les toits d'ardoise, tandis que les lanternes "
            "vacillent dans la brume épaisse du crépuscule."
        ),
    },
    {
        "id": "narrateur_horreur",
        "label": "Narrateur Suspense — Homme sombre, feutré & tendu",
        "gender": "M",
        "archetype": "Narrateur horreur, Cthulhu, enquête, thriller nocturne",
        "tags": ["narrator", "horreur", "cthulhu", "enquete", "sombre"],
        "default_fx": "none",
        "f0_range": [82, 132],
        "instruct": (
            "A 52-year-old French man with a very low, dark, hushed, slightly raspy bass male voice "
            "speaking close to the microphone, eerie calm suspenseful thriller narrator."
        ),
        "ref_text": (
            "Derrière la porte condamnée du sous-sol, quelque chose gratte lentement le bois humide "
            "en attendant que vous osiez approcher la lampe."
        ),
    },
    {
        "id": "narratrice_conteuse",
        "label": "Narratrice Conteuse — Femme claire, chaleureuse & posée",
        "gender": "F",
        "archetype": "Narratrice principale alternative, conte, féerie, aventure",
        "tags": ["narrator", "conteuse", "femme", "aventure"],
        "default_fx": "narrator",
        "instruct": (
            "Femme française de 38 ans, voix médium chaleureuse, posée, expressive et parfaitement "
            "articulée de narratrice professionnelle de roman fantastique."
        ),
        "ref_text": (
            "Aux confins des terres oubliées, les anciennes pierres gardent encore la mémoire "
            "des serments prêtés sous la lumière pâle des étoiles."
        ),
    },
    {
        "id": "aubergiste_bourru",
        "label": "Aubergiste Bourru — Homme mûr, rauque & chaleureux",
        "gender": "M",
        "archetype": "Aubergiste, vétéran, vieux marin, marchand bourru, Bram",
        "tags": ["aubergiste", "bram", "vieux", "veteran", "marin", "bourru", "taverne"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 58 ans, voix grave, légèrement rauque et fatiguée par l'âge, "
            "ton bourru mais humain d'un vieil aubergiste qui a trop vu de mauvais jours."
        ),
        "ref_text": (
            "Assieds-toi près du feu, mon garçon, et baisse d'un ton si tu veux pas attirer "
            "les oreilles indiscrètes de la milice ce soir."
        ),
    },
    {
        "id": "nain_forgeron",
        "label": "Nain Forgeron — Homme rocailleux, fort & massif",
        "gender": "M",
        "archetype": "Nain, forgeron, colosse, guerrier lourd, Torin, Thorin",
        "tags": ["nain", "forgeron", "colosse", "guerrier", "torin", "thorin", "marteau"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 48 ans, voix très grave, rocailleuse, robuste et énergique "
            "de forgeron ou de guerrier massif, articulation franche et directe."
        ),
        "ref_text": (
            "Cet acier n'a jamais plié sous le marteau, et ce ne sont pas trois brigands "
            "mal armés qui vont me faire reculer d'un seul pas."
        ),
    },
    {
        "id": "inquisiteur_glacial",
        "label": "Inquisiteur Glacial — Homme froid, autoritaire & tranchant",
        "gender": "M",
        "archetype": "Inquisiteur, seigneur cruel, antagoniste noble, assassin froid",
        "tags": ["inquisiteur", "malcor", "seigneur", "mechant", "noble", "assassin", "froid"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 42 ans, voix posée, glaciale, sèche et autoritaire d'aristocrate "
            "impitoyable, diction chirurgicale avec un calme menaçant."
        ),
        "ref_text": (
            "Vous confondez ma patience avec de la clémence. Remettez-moi cette lettre maintenant, "
            "ou je ferai parler chaque témoin de cette ruelle."
        ),
    },
    {
        "id": "erudit_vieux",
        "label": "Vieil Érudit — Homme âgé, lent, sage & réfléchi",
        "gender": "M",
        "archetype": "Vieux sage, archiviste, mage âgé, alchimiste, médecin",
        "tags": ["vieux", "sage", "mage", "archiviste", "alchimiste", "erudit", "medecin", "bailli"],
        "default_fx": "none",
        "instruct": (
            "Vieil homme français de 72 ans, voix douce, fatiguée, légèrement tremblante et posée "
            "de savant ou d'archiviste âgé, rythme lent et réfléchi."
        ),
        "ref_text": (
            "J'ai passé quarante hivers à déchiffrer ces manuscrits poussiéreux, et crois-moi, "
            "certains secrets méritent de rester enfouis sous la pierre."
        ),
    },
    {
        "id": "voleur_nerveux",
        "label": "Voleur Rusé — Jeune homme vif, nerveux & sarcastique",
        "gender": "M",
        "archetype": "Voleur, contact louche, espion, escroc, Vex, informateur",
        "tags": ["voleur", "vex", "contact", "espion", "escroc", "malin", "nerveux", "roublard"],
        "default_fx": "none",
        "instruct": (
            "Jeune homme français de 27 ans, voix vive, légèrement nasillarde, rapide et malicieuse "
            "de roublard des bas-fonds, ton sarcastique et sur ses gardes."
        ),
        "ref_text": (
            "Hé, on se calme ! Je vends des informations, pas des miracles. Si tu veux passer "
            "les égouts vivant, faudra allonger la monnaie d'abord."
        ),
    },
    {
        "id": "jeune_eclaireur",
        "label": "Jeune Éclaireur — Jeune homme clair, franc & dynamique",
        "gender": "M",
        "archetype": "Jeune aventurier, barde, apprenti, messager, éclaireur",
        "tags": ["jeune", "eclaireur", "barde", "apprenti", "messager", "aventurier"],
        "default_fx": "none",
        "instruct": (
            "Jeune homme français de 22 ans, voix claire, légère, dynamique et sincère, "
            "ton vif et alerte de jeune aventurier ou d'éclaireur."
        ),
        "ref_text": (
            "J'ai repéré des traces fraîches près de la vieille tour ce matin ! Si on part tout de suite, "
            "on peut les rattraper avant la tombée de la nuit."
        ),
    },
    {
        "id": "capitaine_milice",
        "label": "Capitaine de Garde — Homme ferme, sec & militaire",
        "gender": "M",
        "archetype": "Capitaine, sergent, garde, chevalier, soldat, mercenaire",
        "tags": ["capitaine", "sergent", "garde", "milice", "chevalier", "soldat", "mercenaire"],
        "default_fx": "none",
        "f0_range": [88, 138],
        "instruct": (
            "A 40-year-old military captain man with a deep, firm, commanding, dry baritone male voice. "
            "Authoritative, stern, direct soldier accustomed to barking orders."
        ),
        "ref_text": (
            "Halte ! Montrez vos mains et déclinez vos noms immédiatement. Le couvre-feu est déclaré "
            "dans tout le quartier jusqu'au lever du jour."
        ),
    },
    {
        "id": "gobelin_hysterique",
        "label": "Gobelin Sournois — Voix aiguë, rapide & grinçante",
        "gender": "M",
        "archetype": "Gobelin, lutin, créature rusée, fou, Skrix",
        "tags": ["gobelin", "skrix", "lutin", "imp", "kobold", "fou", "creature"],
        "default_fx": "none",
        "instruct": (
            "Voix masculine très aiguë, grinçante, rapide, sournoise et nerveuse de petite créature "
            "rusée ou de gobelin excité, parler saccadé et théâtral en français."
        ),
        "ref_text": (
            "Héhé, pas touche au coffre brillant ! Les grands lourdauds n'ont rien vu dans le noir, "
            "mais moi j'entends tout et je pique tout !"
        ),
    },
    {
        "id": "monstre_abyssal",
        "label": "Entité Abyssale — Voix très grave, lente & caverneuse",
        "gender": "M",
        "archetype": "Démon, dragon, golem, mort-vivant, boss, monstre",
        "tags": ["monstre", "demon", "dragon", "golem", "boss", "mort-vivant", "abyssal"],
        "default_fx": "none",
        "f0_range": [68, 118],
        "instruct": (
            "An ancient male demon overlord with an extremely deep, booming, cavernous, low-pitched "
            "guttural bass male voice, slow, heavy, and deeply menacing."
        ),
        "ref_text": (
            "Mortels imprudents, vous avez brisé le sceau de ma prison. Vos petites lames "
            "ne vous protégeront pas de la nuit qui approche."
        ),
    },
    {
        "id": "dame_noble",
        "label": "Dame Noble / Elfe — Femme altière, calme & assurée",
        "gender": "F",
        "archetype": "Dame noble, reine, émissaire elfe, magicienne, diplomate, Lyra",
        "tags": ["dame", "lyra", "elfe", "reine", "noble", "magicienne", "emissaire", "diplomate"],
        "default_fx": "none",
        "f0_range": [182, 255],
        "instruct": (
            "A 35-year-old aristocratic French woman with a clearly feminine, poised, elegant, "
            "slightly haughty female voice, refined and confident noblewoman."
        ),
        "ref_text": (
            "Je n'ai pas traversé la province pour écouter des rumeurs de taverne. "
            "Dites-moi exactement ce que vous savez, et choisissez bien vos mots."
        ),
    },
    {
        "id": "espionne_railleuse",
        "label": "Espionne Railleuse — Femme grave, sèche & ironique",
        "gender": "F",
        "archetype": "Espionne, mercenaire, voleuse, netrunner cyberpunk, Vespera",
        "tags": ["espionne", "vespera", "voleuse", "mercenaire", "cyberpunk", "railleuse", "assassine"],
        "default_fx": "none",
        "instruct": (
            "Femme française de 31 ans, voix grave et veloutée, sèche, ironique et confiante, "
            "ton pragmatique d'espionne ou de mercenaire aguerrie."
        ),
        "ref_text": (
            "Trente secondes pour me convaincre ? T'es ambitieux pour un type qui saigne déjà "
            "sur le parquet. Parle vite, la patrouille tourne au coin de la rue."
        ),
    },
    {
        "id": "sorciere_mystique",
        "label": "Sorcière / Oracle — Femme âgée, murmurée & mystérieuse",
        "gender": "F",
        "archetype": "Herboriste, sorcière, oracle, voyante, spectre, Mère Morwen",
        "tags": ["sorciere", "morwen", "herboriste", "oracle", "voyante", "spectre", "mystique"],
        "default_fx": "none",
        "f0_range": [175, 250],
        "instruct": (
            "A 60-year-old older French woman with a clearly feminine, hushed, slightly raspy, "
            "mysterious female voice, slow eerie fortune-teller and herbalist cadence."
        ),
        "ref_text": (
            "Les racines de la forêt murmurent votre nom depuis l'aube. Buvez cette décoction "
            "si vous voulez voir ce qui se cache derrière le voile."
        ),
    },
    {
        "id": "aventuriere_vive",
        "label": "Aventurière Vive — Jeune femme lumineuse & énergique",
        "gender": "F",
        "archetype": "Aventurière, éclaireuse, jeune rebelle, messagère, Lyana",
        "tags": ["aventuriere", "lyana", "jeune", "rebelle", "messagere", "fée", "fille"],
        "default_fx": "none",
        "instruct": (
            "Jeune femme française de 23 ans, voix fraîche, vive, expressive et énergique, "
            "ton alerte et audacieux de jeune aventurière."
        ),
        "ref_text": (
            "On ne va quand même pas rester plantés ici à attendre qu'ils nous encerclent ! "
            "Passez par les toits, je couvre vos arrières."
        ),
    },
    {
        "id": "pretresse_douce",
        "label": "Prêtresse / Guérisseuse — Femme douce, apaisante & claire",
        "gender": "F",
        "archetype": "Prêtresse, guérisseuse, alliée, marchande bienveillante",
        "tags": ["pretresse", "guerisseuse", "soin", "alliee", "marchande", "douce", "claire"],
        "default_fx": "none",
        "instruct": (
            "Femme française de 34 ans, voix douce, chaleureuse, rassurante et limpide "
            "de guérisseuse ou de prêtresse bienveillante."
        ),
        "ref_text": (
            "Ne bougez pas, laissez-moi nettoyer cette blessure avant qu'elle ne s'infecte. "
            "Vous êtes en sécurité ici jusqu'à demain matin."
        ),
    },
    {
        "id": "ia_froide",
        "label": "IA / Androïde — Femme calme, neutre & précise",
        "gender": "F",
        "archetype": "IA de vaisseau, androïde, système cyberpunk, voix synthétique",
        "tags": ["ia", "robot", "androide", "vaisseau", "systeme", "scifi", "radio"],
        "default_fx": "radio",
        "instruct": (
            "Femme française de 30 ans, voix parfaitement neutre, calme, lisse, sans émotion "
            "et très articulée d'intelligence artificielle ou d'interface de vaisseau spatial."
        ),
        "ref_text": (
            "Alerte détectée dans le secteur inférieur. Probabilité de survie estimée à "
            "trente-deux pour cent. Veuillez confirmer votre itinéraire."
        ),
    },
]

# Correspondance automatique des anciens IDs CustomVoice (Ryan, Uncle_Fu, etc.) vers la Banque FR
LEGACY_SPEAKER_MAP: dict[str, str] = {
    "Ryan": "narrateur_cinema",
    "Uncle_Fu": "aubergiste_bourru",
    "Eric": "nain_forgeron",
    "Aiden": "jeune_eclaireur",
    "Dylan": "voleur_nerveux",
    "Serena": "dame_noble",
    "Vivian": "sorciere_mystique",
    "Ono_Anna": "aventuriere_vive",
    "Sohee": "pretresse_douce",
}


class VoiceBankManager:
    """Charge la Banque de Voix FR verrouillées (`data/voice_bank/`) et ses empreintes `.npz` en RAM."""

    def __init__(self, bank_dir: Path = VOICE_BANK_DIR) -> None:
        self.bank_dir = bank_dir
        self.bank_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.bank_dir / "bank.json"
        self._entries: dict[str, dict[str, Any]] = {}
        self._npz_cache: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        """Recharge `bank.json` et détecte aussi tout nouveau `.wav` déposé manuellement dans `data/voice_bank/`."""
        self._entries.clear()
        self._npz_cache.clear()
        preset_map = {p["id"]: p for p in FRENCH_VOICE_PRESETS}

        saved_entries: dict[str, dict[str, Any]] = {}
        if self.index_path.exists():
            try:
                raw = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    saved_entries = raw
                elif isinstance(raw, list):
                    saved_entries = {e["id"]: e for e in raw if isinstance(e, dict) and e.get("id")}
            except Exception as exc:
                logger.warning("Erreur lecture bank.json: %s", exc)

        # 1. Enregistrer les entrées connues de bank.json qui ont au moins un .wav ou .npz
        for vid, entry in saved_entries.items():
            wav_p = self.bank_dir / f"{vid}.wav"
            npz_p = self.bank_dir / f"{vid}.npz"
            if not wav_p.exists() and not npz_p.exists():
                continue
            preset = preset_map.get(vid, {})
            merged = {
                "id": vid,
                "label": entry.get("label") or preset.get("label") or f"Voix perso — {vid}",
                "gender": entry.get("gender") or preset.get("gender") or "M",
                "archetype": entry.get("archetype") or preset.get("archetype") or "Voix personnalisée",
                "tags": entry.get("tags") or preset.get("tags") or [],
                "default_fx": entry.get("default_fx") or preset.get("default_fx") or "none",
                "ref_text": entry.get("ref_text") or preset.get("ref_text") or "",
                "wav_path": str(wav_p) if wav_p.exists() else "",
                "npz_path": str(npz_p) if npz_p.exists() else "",
                "locked": npz_p.exists(),
                "custom": vid not in preset_map,
            }
            self._entries[vid] = merged

        # 2. Auto-découvrir les .wav ajoutés manuellement par l'utilisateur (ex. exportés de VoiceStudio)
        for wav_p in sorted(self.bank_dir.glob("*.wav")):
            vid = wav_p.stem
            if vid in self._entries:
                continue
            npz_p = self.bank_dir / f"{vid}.npz"
            preset = preset_map.get(vid, {})
            self._entries[vid] = {
                "id": vid,
                "label": preset.get("label") or f"Voix perso — {vid}",
                "gender": preset.get("gender") or "M",
                "archetype": preset.get("archetype") or "Échantillon importé",
                "tags": preset.get("tags") or [],
                "default_fx": preset.get("default_fx") or "none",
                "ref_text": preset.get("ref_text") or "",
                "wav_path": str(wav_p),
                "npz_path": str(npz_p) if npz_p.exists() else "",
                "locked": npz_p.exists(),
                "custom": vid not in preset_map,
            }

    def save_index(self) -> None:
        serializable = {}
        for vid, e in self._entries.items():
            serializable[vid] = {
                "id": vid,
                "label": e.get("label", vid),
                "gender": e.get("gender", "M"),
                "archetype": e.get("archetype", ""),
                "tags": e.get("tags", []),
                "default_fx": e.get("default_fx", "none"),
                "ref_text": e.get("ref_text", ""),
            }
        self.index_path.write_text(json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8")

    def has_ready_bank(self) -> bool:
        return any(e.get("locked") for e in self._entries.values())

    def list_voices(self) -> list[dict[str, Any]]:
        order = {p["id"]: i for i, p in enumerate(FRENCH_VOICE_PRESETS)}
        items = list(self._entries.values())
        items.sort(key=lambda e: (order.get(e["id"], 999), e["id"]))
        return items

    def resolve_voice_id(self, speaker_or_id: str, hint: str = "") -> str:
        """Convertit un ID de voix banque, un ancien preset CustomVoice (`Ryan`, `Uncle_Fu`...), ou un indice textuel."""
        if not self._entries:
            return ""
        if speaker_or_id in self._entries:
            return speaker_or_id
        mapped = LEGACY_SPEAKER_MAP.get(speaker_or_id, "")
        if mapped and mapped in self._entries:
            return mapped
        if hint:
            picked = self.pick_voice_for_hint(hint)
            if picked:
                return picked
        if "narrateur_cinema" in self._entries:
            return "narrateur_cinema"
        return next(iter(self._entries.keys()))

    def get(self, voice_id: str) -> dict[str, Any] | None:
        vid = self.resolve_voice_id(voice_id)
        return self._entries.get(vid)

    def pick_voice_for_hint(self, hint: str, exclude_ids: set[str] | None = None) -> str:
        """Choisit la voix française la plus adaptée à un nom/rôle/personnalité de PNJ."""
        if not self._entries:
            return ""
        excl = exclude_ids or set()
        low = (hint or "").lower()

        best_id = ""
        best_score = -1
        for vid, entry in self._entries.items():
            # Éviter d'assigner le narrateur cinéma à un PNJ lambda si d'autres choix existent
            score = 0
            if vid.startswith("narrat") and "narrat" not in low and "maître" not in low:
                score -= 20
            if vid in excl:
                score -= 8
            for tag in entry.get("tags") or []:
                if tag in low:
                    score += 10
            want_f = any(w in low for w in ("femme", "reine", "dame", "elfe", "fille", "prêtresse", "sorcière", "voleuse", "espionne", "herboriste", "lyra", "lyana", "vespera", "morwen"))
            want_m = any(w in low for w in ("homme", "roi", "nain", "forgeron", "garde", "aubergiste", "vieux", "guerrier", "capitaine", "gobelin", "orque", "bandit", "bram", "torin", "thorin", "vex", "malcor", "inquisiteur"))
            if want_f and not want_m and entry.get("gender") == "F":
                score += 6
            elif want_m and not want_f and entry.get("gender") == "M":
                score += 6
            if score > best_score:
                best_score = score
                best_id = vid
        return best_id or next(iter(self._entries.keys()))

    def load_voice_clone_prompt(self, voice_id: str, device: str = "cuda", dtype: Any = None) -> tuple[dict[str, Any] | None, str]:
        """Charge depuis la RAM (ou le `.npz` disque) le `voice_clone_prompt` prêt pour FasterQwen3TTS."""
        import torch

        entry = self.get(voice_id)
        if not entry:
            return None, ""
        vid = entry["id"]
        npz_path_str = entry.get("npz_path", "")
        if not npz_path_str or not Path(npz_path_str).exists():
            return None, entry.get("ref_text", "")

        if vid not in self._npz_cache:
            arrs = np.load(npz_path_str, allow_pickle=False)
            ref_code_np = arrs["ref_code"].astype(np.int64)
            ref_spk_np = arrs["ref_spk_embedding"].astype(np.float32)
            ref_text = str(arrs["ref_text"].item()) if "ref_text" in arrs else entry.get("ref_text", "")
            self._npz_cache[vid] = {
                "ref_code_np": ref_code_np,
                "ref_spk_np": ref_spk_np,
                "ref_text": ref_text,
            }

        cached = self._npz_cache[vid]
        dev = torch.device(device if (device.startswith("cuda") and torch.cuda.is_available()) else "cpu")
        ref_code_t = torch.from_numpy(cached["ref_code_np"]).to(device=dev, dtype=torch.long)
        spk_dtype = dtype if dtype is not None else torch.float32
        ref_spk_t = torch.from_numpy(cached["ref_spk_np"]).to(device=dev, dtype=spk_dtype)

        vcp = {
            "ref_code": [ref_code_t],
            "ref_spk_embedding": [ref_spk_t],
            "x_vector_only_mode": [False],
            "icl_mode": [True],
        }
        return vcp, cached["ref_text"]

    def save_extracted_prompt(
        self,
        voice_id: str,
        ref_code: Any,
        ref_spk_embedding: Any,
        ref_text: str,
    ) -> Path:
        """Sauvegarde les tenseurs extraits dans `data/voice_bank/<voice_id>.npz` (sans pickle)."""
        code_np = ref_code.detach().cpu().numpy().astype(np.int32)
        spk_np = ref_spk_embedding.detach().cpu().float().numpy().astype(np.float32)
        out_npz = self.bank_dir / f"{voice_id}.npz"
        np.savez_compressed(
            str(out_npz),
            ref_code=code_np,
            ref_spk_embedding=spk_np,
            ref_text=np.array(ref_text),
        )
        if voice_id in self._entries:
            self._entries[voice_id]["npz_path"] = str(out_npz)
            self._entries[voice_id]["locked"] = True
            self._entries[voice_id]["ref_text"] = ref_text
        self._npz_cache.pop(voice_id, None)
        return out_npz


voice_bank = VoiceBankManager()
