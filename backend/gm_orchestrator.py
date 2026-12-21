"""Cerveau Maître du Jeu IA — Pipeline Streaming Bout-en-Bout (LLM Stream → FasterQwen3TTS Stream).

Architecture temps réel (~1,5 à 2,5 s avant la 1re voix sur RTX 5070) :
1. Un seul appel LLM streamé (via `llama-server` MoE hybride Qwen4/Gemma4 ou Ollama)
   avec préfixe système stable (97 % de réutilisation du KV cache GPU).
2. Si l'action requiert un jet de dé / action mécanique incertaine avant de narrer,
   le LLM émet `[ROLL: ...]` dès la 1re ligne (~0,35 s) → le World Engine Python
   exécute le vrai jet D20 déterministe, puis la narration streamée démarre aussitôt.
3. Dès qu'une première phrase `[NARRATEUR]` ou `[PNJ:Nom|émotion]` se complète en streaming
   (~1,0 s), elle part immédiatement dans la file GPU `FasterQwen3TTS` qui renvoie
   des paquets audio PCM16 sub-seconde (~0,33 s) pendant que le LLM écrit la suite !
4. Les mutations d'état (`[STATE]`), souvenirs RAG (`[MEMORY]`) et suggestions
   arrivent en fin de flux pendant que les voix sont déjà en train de jouer.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Awaitable, Callable

from .config import settings
from .database import Database, new_id
from .llama_service import llama_service
from .memory import MemoryManager
from .tts_service import tts_service
from . import npc_dialogue
from .voice_bank import voice_bank
from .world_engine import WorldEngine

logger = logging.getLogger("chroniques.gm")

EmitFn = Callable[[dict[str, Any]], Awaitable[None]]

# Regex permissives pour le parsing incrémental des balises (tolère Qwen4, Gemma4, Qwen3.5)
_RE_ROLL = re.compile(r"^\[(?:ROLL|JET)\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_COMBAT_START = re.compile(r"^\[COMBAT_START\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_COMBAT_ACTION = re.compile(r"^\[COMBAT_ACTION\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_STATE = re.compile(r"^\[STATE\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_MEMORY = re.compile(r"^\[MEMORY\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_SUGGESTIONS = re.compile(r"^\[SUGGESTIONS?\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_ACTION_IGNORE = re.compile(
    r"^\[/?(?:ACTION|R[ÉE]FLEXION|THINK|THOUGHT|ANALYSE|PENS[ÉE]E|PLAN|NOTE|INTERNE|RAISONNEMENT|ARBITRAGE|R[ÈE]GLES|SECRET|OOC|META|SYS|SYSTEM|DEBUG)\b[^\]]*\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NARRATOR = re.compile(
    r"^\[(?:NARRATEUR|NARR[A-Za-zÀ-ÿ]{1,8}|MJ|MA[ÎI]TRE\s+DU\s+JEU)\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NPC_EXPLICIT = re.compile(
    r"^\[(?:PNJ\s*:\s*|NARR[A-Za-zÀ-ÿ]*\\+)([^\]|:\n]{1,45})(?:\s*\|\s*([^\]\n]{1,60}))?\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NPC_PIPED = re.compile(
    r"^\[([^\]|:\n]{1,45})\s*\|\s*([^\]\n]{1,60})\]\s*(.*)$",
    re.IGNORECASE,
)
_IGNORED_SPEAKER_NAMES = {
    "réflexion", "reflexion", "think", "thought", "analyse", "pensée", "pensee",
    "plan", "note", "interne", "raisonnement", "arbitrage", "règles", "regles",
    "secret", "ooc", "meta", "system", "système", "action", "state", "memory",
    "suggestions", "suggestion", "roll", "jet", "debug",
}

# Découpe de phrases pour envoi immédiat au TTS pendant le stream
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
_SOFT_CLAUSE_SPLIT_RE = re.compile(r"(?<=[,;:])\s+")


def _parse_json_safe(raw: str) -> dict[str, Any] | None:
    txt = (raw or "").strip()
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


def _parse_kv_pairs(spec: str) -> dict[str, str]:
    """Parse `stat=CHA skill=Intimidation dc=14 reason=Faire craquer Bram`."""
    out: dict[str, str] = {}
    # Trouver toutes les clés `key=`
    matches = list(re.finditer(r"([a-zA-Z_]+)\s*=", spec))
    for i, m in enumerate(matches):
        key = m.group(1).lower().strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(spec)
        val = spec[start:end].strip().strip("|;,\"' ")
        out[key] = val
    return out


def _clean_spoken_chunk(text: str) -> str:
    t = re.sub(r"[*_`#]", "", text or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t


class GMOrchestrator:
    """Coordonne llama-server/Ollama en streaming, World Engine, RAG et FasterQwen3TTS sub-seconde."""

    def __init__(self, db: Database, engine: WorldEngine, memory: MemoryManager) -> None:
        self.db = db
        self.engine = engine
        self.memory = memory
        self._ephemeral_voices: dict[tuple[str, str], tuple[str, str, str]] = {}

    def _build_stable_system_prompt(self, camp: dict[str, Any]) -> str:
        """Préfixe système compact et 100 % stable → ~90 %+ de réutilisation du KV cache GPU !"""
        return f"""Tu es le Maître du Jeu vocal d'un JDR en FRANÇAIS (immersif, nerveux, sans censure ni morale sur les thèmes sombres).

UNIVERS : {camp['title']} ({camp['genre']} — {camp['tone']})
LORE : {camp['world_lore']}
TRAME SECRÈTE MJ (ne jamais divulguer directement) : {camp['gm_secret_plot']}

FORMAT STRICT (streaming vocal temps réel) :
1. UNIQUEMENT si l'action du joueur est risquée, discrète, physique, persuasive ou hostile ET qu'aucun résultat mécanique n'est fourni, réponds UNIQUEMENT cette balise courte (reason = 3 mots max) :
   [ROLL: stat=DEX skill=Discrétion dc=13 reason=Voler la clé]
   ou [COMBAT_START: reason=Embuscade | enemies=Brigand:14:13:4:1d6+2]
   ou [COMBAT_ACTION: type=attack target=Nom]
   (Ne demande PAS de jet pour discuter ou saluer.)
2. Sinon (ou si le Rapport Mécanique est fourni), narre directement avec ces balises (1 par ligne) :
   [NARRATEUR] Description sensorielle courte, fluide à l'oral (sans *astérisques* ni emojis).
   [PNJ:NomExact|émotion] Paroles UNIQUEMENT au discours direct (JAMAIS de description 3e personne dans un PNJ).
Ne fais jamais parler, choisir ou ressentir un personnage joueur à sa place. Décris les conséquences et laisse la décision ouverte. Ne crée ni équipement ni richesse sans source. Ne fais pas parler les morts ou les absents.
3. RYTHME & ANTI-SLOP : 2 à 3 répliques max, 50–120 mots au total, termine par une accroche claire. Respecte strictement les jets, PV, le DIRECTEUR D'HISTOIRE et les secrets PNJ : ne révèle JAMAIS [CACHE] tant que [CRAQUAGE] n'est pas satisfait par l'action ou un jet réussi. Si un ⚠️ ÉVÉNEMENT OBLIGATOIRE est donné, mets-le en scène immédiatement !
   INTERDIT absolu d'écrire une réflexion, analyse ou note interne (jamais de [réflexion], [analyse], [note], <think>) : commence TOUJOURS directement par [NARRATEUR], [PNJ:...] ou [ROLL:...].
4. En toute fin (APRÈS les répliques) :
   - Mets l'id `[clue_...]` dans `clues_found` dès qu'un indice est repéré, le nom du PNJ dans `secrets_cracked` dès que son secret craque, et `[node_...]` dans `nodes_resolved` si l'étape est conclue.
   - Estime `elapsed_minutes` (entier) selon le temps FICTIONNEL de l'action accomplie dans l'histoire (JAMAIS le temps réel de réflexion des joueurs) : combat=1, échange rapide=2-5, longue discussion/fouille=15-30, trajet à pied=60-300, repos court=60, nuit=480.
   [STATE] {{"move_to_location": "", "npc_updates": [], "player_updates": [], "quest_updates": [], "clues_found": [], "flags_set": [], "nodes_resolved": [], "secrets_cracked": [], "clocks_tick": [], "elapsed_minutes": 3}}
   [MEMORY] 1 phrase factuelle clé (ou vide).
   [SUGGESTIONS] Action 1 | Action 2 | Action 3"""

    def _build_dynamic_user_prompt(
        self,
        snapshot: dict[str, Any],
        recalled_memories: list[dict[str, Any]],
        actual_pid: str,
        actual_pname: str,
        player_text: str,
        facts: list[str],
        allow_roll: bool,
        director_events: list[str] | None = None,
    ) -> str:
        """Ordonné du PLUS STABLE (début -> KV cache hit) au PLUS DYNAMIQUE (fin -> seul delta préfillé)."""
        camp = snapshot["campaign"]
        loc = snapshot.get("current_location") or {}
        loc_map = {l["id"]: l["name"] for l in snapshot["locations"]}
        connected_names = [f"{loc_map.get(cid, cid)} ({cid})" for cid in (loc.get("connections") or [])]
        revealed = [
            f"{npc['name']} : {npc['secrets']}" for npc in snapshot.get("npcs", [])
            if npc.get("secret_revealed") and npc.get("secrets")
        ]

        # 1. Blocs quasi-stables en tête (maximise le LCP KV-cache entre deux tours dans la même scène !)
        npcs_lines = []
        for n in snapshot["present_npcs"]:
            knows_part = f" Sait: {n['knows']}." if n.get("knows") else ""
            if n.get("secret_revealed"):
                secret_part = f" [SECRET DÉVOILÉ]: {n['secrets']}"
            else:
                crack = f" [CRAQUAGE]: {n['crack_condition']}" if n.get("crack_condition") else ""
                secret_part = f" [CACHE]: {n['secrets']}{crack}" if n.get("secrets") else ""
            npcs_lines.append(
                f"- {n['name']} ({n['role']}, rel {n['relation']}, {n['mood']}) : {n['personality']}. "
                f"Veut: {n['motivations']}.{knows_part}{secret_part}"
            )

        quests_lines = [
            f"- {q['title']}: {q['description']}"
            for q in snapshot["quests"]
            if q["status"] == "active"
        ]

        players_lines = []
        for p in snapshot["players"]:
            inv_str = ", ".join(
                f"{i['name']}" + (f" ({i['damage']})" if i.get("damage") else "")
                for i in (p.get("inventory") or [])[:5]
            )
            stats_str = " ".join(f"{k}:{v}" for k, v in (p.get("stats") or {}).items())
            conds = f" [{','.join(p['conditions'])}]" if p.get("conditions") else ""
            players_lines.append(
                f"- {p['name']} ({p['race']} {p['archetype']} N.{p['level']}) PV {p['hp']}/{p['hp_max']} CA {p['ac']} Or {p['gold']}{conds} | {stats_str} | {inv_str}"
            )

        # Bloc Directeur d'Histoire (quasi-stable dans une scène donnée → reste dans le préfixe KV-cache !)
        director_block = self.engine.director.format_prompt_block(snapshot, immediate_events=None)
        director_section = f"\n{director_block}" if director_block else ""

        # 2. Mémoire Globale (Chronique glissante + RAG long terme) + Mémoire Instantanée de la scène en cours
        recap_txt = (camp.get("campaign_recap") or "").strip()
        recap_section = f"\nCHRONIQUE GLOBALE (RÉSUMÉ DE L'AVENTURE JUSQU'ICI) :\n{recap_txt}" if recap_txt else ""
        mem_block = " | ".join(m["content"] for m in recalled_memories[:6]) or "Aucun."

        # Mémoire instantanée complète de la scène / du combat / du dialogue en cours (jusqu'à 36 messages, zéro oubli !)
        all_msgs = snapshot.get("messages") or []
        cur_loc_id = loc.get("id", "")
        scene_msgs: list[dict[str, Any]] = []
        for m in reversed(all_msgs):
            if len(scene_msgs) >= 36:
                break
            same_loc = (not cur_loc_id) or (not m.get("location_id")) or (m.get("location_id") == cur_loc_id)
            # Toujours conserver au moins les 10 derniers messages (transition propre si on vient d'arriver)
            if same_loc or len(scene_msgs) < 10:
                scene_msgs.append(m)
            else:
                break
        scene_msgs.reverse()

        history_lines = []
        for m in scene_msgs:
            who = m.get("speaker_name") or m.get("role")
            roll_tag = ""
            if m.get("rolls"):
                r_short = ", ".join(f"{r.get('label', 'Dé')}={r.get('total')}" for r in m["rolls"][:2])
                roll_tag = f" [Dés: {r_short}]"
            history_lines.append(f"{who}: {m['text'][:600]}{roll_tag}")

        combat = snapshot.get("combat") or {"active": False}
        combat_block = "Aucun."
        if combat.get("active"):
            c_lines = []
            t_idx = int(combat.get("turn_index", 0))
            for i, c in enumerate(combat.get("combatants") or []):
                marker = "<-TOUR" if i == t_idx else ""
                c_lines.append(
                    f"  {c['name']}({c['kind']}) PV:{c['hp']}/{c['hp_max']} CA:{c['ac']} {'OK' if c.get('alive', True) else 'KO'} {marker}"
                )
            recent_clog = (combat.get("log") or [])[-8:]
            clog_txt = (" | Journal combat: " + " ; ".join(recent_clog)) if recent_clog else ""
            combat_block = f"Round {combat.get('round', 1)}: " + " ; ".join(c_lines) + clog_txt

        facts_block = (
            " | ".join(facts)
            if facts
            else ("Aucun jet résolu (émets [ROLL: ...] si incertain/risqué)." if allow_roll else "Interaction fluide, commence par [NARRATEUR] ou [PNJ:].")
        )
        events_line = (
            f"\n⚠️ ÉVÉNEMENT OBLIGATOIRE (DIRECTEUR/HORLOGE) : {' | '.join(director_events)}"
            if director_events
            else ""
        )
        clock_str = camp.get("time_formatted") or ""
        clock_label = f"J{camp['day']} {clock_str} ({camp['time_of_day']})" if clock_str else f"J{camp['day']} {camp['time_of_day']}"

        return f"""LIEU : {loc.get('name', 'Inconnu')} (Danger {loc.get('danger_level', 1)}/5, {clock_label}, {camp['weather']}) — {loc.get('description', '')} Sorties: {', '.join(connected_names) or 'Aucune'}.
PNJ PRÉSENTS :
{chr(10).join(npcs_lines) or 'Aucun.'}
QUÊTES :
{chr(10).join(quests_lines) or 'Aucune.'}
PJ :
{chr(10).join(players_lines) or 'Aucun.'}{director_section}{recap_section}
SECRETS DÉJÀ APPRIS PAR LE GROUPE : {' | '.join(revealed) or 'Aucun.'}
SOUVENIRS LONG TERME (RAG) : {mem_block}
Respecte qui a fait chaque promesse. Les faits du moteur priment sur les résumés.
Si le joueur part, ne transforme pas son action en dialogue. Pour tout trajet accompli, indique dans [STATE] move_to_location avec l'identifiant de destination et elapsed_minutes en minutes.
MÉMOIRE INSTANTANÉE DE LA SCÈNE ({len(history_lines)} répliques) :
{chr(10).join(history_lines) or '(Début)'}
COMBAT : {combat_block}{events_line}
ACTION ({actual_pname}) : "{player_text}"
MÉCANIQUE : {facts_block}"""

    def _resolve_speaker_identity(
        self,
        snapshot: dict[str, Any],
        raw_name: str,
    ) -> tuple[str, str, str]:
        """Résout un nom issu d'une balise `[PNJ:Nom]` vers `(role, speaker_id, speaker_name)`."""
        clean = raw_name.strip().strip("\"' ")
        low = clean.lower()
        if not clean or low in ("narrateur", "narrator", "mj", "gm", "maître du jeu", "maitre du jeu"):
            return "narrator", "narrator", "Maître du Jeu"

        # Chercher dans les PNJ présents puis tous les PNJ
        low_ns = low.replace(" ", "")
        for pool in (snapshot.get("present_npcs") or [], snapshot.get("npcs") or []):
            for n in pool:
                n_low = n["name"].lower()
                if (
                    n_low == low
                    or low in n_low
                    or low_ns in n_low.replace(" ", "")
                    or n_low.split()[0] == low.split()[0]
                ):
                    return "npc", n["id"], n["name"]

        # Chercher dans les ennemis du combat actif
        combat = snapshot.get("combat") or {}
        for c in combat.get("combatants") or []:
            c_low = c["name"].lower()
            if c_low == low or low in c_low or low_ns in c_low.replace(" ", "") or c_low.split()[0] == low.split()[0]:
                return "npc", c["id"], c["name"]

        return "npc", new_id("tmp"), clean

    def _resolve_voice_for_speaker(
        self,
        campaign_id: str,
        speaker_id: str,
        speaker_name: str,
    ) -> tuple[str, str, str, str]:
        """Retourne (qwen_speaker, default_style, fx, ref_audio) pour une réplique."""
        camp = self.db.get_campaign(campaign_id)
        narr = (camp or {}).get("narrator_voice") or {}

        if speaker_id in ("", "narrator", "mj", "gm") or speaker_name.lower() in ("maître du jeu", "narrateur", "mj"):
            raw_sp = narr.get("speaker", "narrateur_cinema" if voice_bank.has_ready_bank() else "Ryan")
            sp = voice_bank.resolve_voice_id(raw_sp, "narrateur") if (settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank()) else raw_sp
            return (
                sp,
                narr.get("style", "Voix grave, cinématique et expressive de narrateur."),
                narr.get("fx", "narrator"),
                "",
            )

        npc = self.db.get_npc(speaker_id)
        if not npc:
            for cand in self.db.list_npcs(campaign_id):
                if cand["name"].lower() == speaker_name.lower() or speaker_name.lower() in cand["name"].lower():
                    npc = cand
                    break
        if npc:
            raw_sp = npc.get("voice_speaker", "aubergiste_bourru" if voice_bank.has_ready_bank() else "Uncle_Fu")
            if settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank():
                sp = voice_bank.resolve_voice_id(raw_sp, f"{npc['name']} {npc.get('role', '')}")
            else:
                sp = raw_sp
            return (
                sp,
                npc.get("voice_style", "Ton naturel et expressif"),
                npc.get("voice_fx", "none"),
                npc.get("voice_ref_audio", ""),
            )

        combat = (camp or {}).get("combat") or {}
        for c in combat.get("combatants") or []:
            if c["id"] == speaker_id or c["name"].lower() == speaker_name.lower():
                return (
                    c.get("voice_speaker", "Dylan"),
                    f"Voix combative et expressive de {c['name']}",
                    c.get("voice_fx", "none"),
                    "",
                )

        cache_key = (campaign_id, speaker_name.lower().strip())
        if cache_key not in self._ephemeral_voices:
            self._ephemeral_voices[cache_key] = self.engine.pick_voice_for_npc(campaign_id, speaker_name)
        sp, style, fx = self._ephemeral_voices[cache_key]
        return sp, style, fx, ""

    def _parse_roll_intercept(self, line: str, actual_pid: str) -> dict[str, Any] | None:
        """Convertit une ligne `[ROLL: ...]`, `[COMBAT_START: ...]` ou `[COMBAT_ACTION: ...]` en plan WorldEngine."""
        m = _RE_ROLL.match(line)
        if m:
            kv = _parse_kv_pairs(m.group(1))
            stat = (kv.get("stat") or "DEX").upper()[:3]
            if stat not in ("FOR", "DEX", "CON", "INT", "SAG", "CHA"):
                stat = "DEX"
            skill = kv.get("skill") or kv.get("comp") or ""
            try:
                dc = int(re.search(r"\d+", kv.get("dc") or kv.get("dd") or "12").group(0))  # type: ignore[union-attr]
            except Exception:
                dc = 12
            mode = kv.get("mode", "normal").lower()
            if mode not in ("normal", "advantage", "disadvantage"):
                mode = "normal"
            reason = kv.get("reason") or kv.get("raison") or skill or "Action risquée"
            return {
                "skill_checks": [
                    {
                        "player_id": actual_pid,
                        "stat": stat,
                        "skill": skill,
                        "dc": max(5, min(25, dc)),
                        "mode": mode,
                        "reason": reason,
                    }
                ]
            }

        m = _RE_COMBAT_ACTION.match(line)
        if m:
            kv = _parse_kv_pairs(m.group(1))
            return {
                "combat_action": {
                    "player_id": actual_pid,
                    "type": kv.get("type", "attack").lower(),
                    "target": kv.get("target") or kv.get("cible") or "",
                    "weapon_or_item": kv.get("item") or kv.get("weapon") or "",
                }
            }

        m = _RE_COMBAT_START.match(line)
        if m:
            spec = m.group(1)
            kv = _parse_kv_pairs(spec)
            reason = kv.get("reason") or "Affrontement"
            enemies_raw = kv.get("enemies") or kv.get("ennemis") or ""
            enemies: list[dict[str, Any]] = []
            for chunk in re.split(r"[,;]", enemies_raw):
                parts = [p.strip() for p in chunk.split(":") if p.strip()]
                if not parts:
                    continue
                name = parts[0]
                hp_max = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 14
                ac = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 13
                atk = int(parts[3]) if len(parts) > 3 and parts[3].lstrip("+-").isdigit() else 4
                dmg = parts[4] if len(parts) > 4 else "1d6+2"
                enemies.append(
                    {
                        "name": name,
                        "role": "Ennemi",
                        "hp_max": hp_max,
                        "ac": ac,
                        "attack_bonus": atk,
                        "damage_dice": dmg,
                        "xp_reward": 40,
                        "gold_reward": 10,
                    }
                )
            if not enemies:
                enemies.append(
                    {
                        "name": "Adversaire",
                        "role": "Combattant",
                        "hp_max": 14,
                        "ac": 13,
                        "attack_bonus": 4,
                        "damage_dice": "1d6+2",
                        "xp_reward": 40,
                        "gold_reward": 10,
                    }
                )
            return {"start_combat": {"reason": reason, "enemies": enemies}}

        return None

    async def _run_streamed_pass(
        self,
        campaign_id: str,
        snapshot: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        actual_pid: str,
        rolls_for_first_msg: list[dict[str, Any]],
        allow_roll: bool,
        emit: EmitFn,
        t_turn_start: float,
        interlocutor: dict | None = None,
    ) -> dict[str, Any]:
        """Exécute une passe LLM streamée couplée en parallèle au worker FasterQwen3TTS sub-seconde."""
        loc_id = snapshot["campaign"].get("current_location_id", "")
        tts_enabled = bool(settings.get("tts_enabled", True))
        tts_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        timings: dict[str, Any] = {
            "t_first_token": None,
            "t_first_sentence": None,
            "t_first_audio": None,
            "backend": llama_service.active_backend(),
            "model": llama_service.active_model_label(),
        }

        saved_messages: list[dict[str, Any]] = []
        first_url_by_msg: dict[str, str] = {}

        async def _tts_worker() -> None:
            while True:
                job = await tts_queue.get()
                if job is None:
                    break
                msg_id = job["message_id"]
                sp_id = job["speaker_id"]
                sp_name = job["speaker_name"]
                emotion = job["emotion"]
                sentence_txt = job["text"]
                sent_idx = job["sentence_index"]

                q_speaker, def_style, fx, ref_audio = self._resolve_voice_for_speaker(
                    campaign_id, sp_id, sp_name
                )
                instruct = f"{def_style}. Émotion : {emotion}." if emotion else def_style

                async def _on_pcm(pkt: dict[str, Any]) -> None:
                    if timings["t_first_audio"] is None:
                        timings["t_first_audio"] = round(time.perf_counter() - t_turn_start, 3)
                        logger.info(
                            "⚡ 1er paquet audio prêt en %.3fs (TTFT=%.3fs, TTFS=%.3fs, TTS_first=%.3fs)",
                            timings["t_first_audio"],
                            timings["t_first_token"] or 0.0,
                            timings["t_first_sentence"] or 0.0,
                            pkt.get("elapsed_sec", 0.0),
                        )
                    await emit(
                        {
                            "type": "voice_pcm_chunk",
                            "message_id": msg_id,
                            "sentence_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "voice_speaker": q_speaker,
                            **pkt,
                        }
                    )

                res = await tts_service.stream_utterance_pcm(
                    text=sentence_txt,
                    speaker=q_speaker,
                    instruct=instruct,
                    fx=fx,
                    ref_audio=ref_audio,
                    on_pcm_chunk=_on_pcm,
                )

                audio_url = res.get("audio_url", "")
                if audio_url:
                    if msg_id not in first_url_by_msg:
                        first_url_by_msg[msg_id] = audio_url
                        self.db.update_message_audio(msg_id, audio_url)
                    # Informer le frontend de l'URL archivée (pour bouton Réécouter) sans relancer la lecture si déjà streamé
                    await emit(
                        {
                            "type": "voice_ready",
                            "message_id": msg_id,
                            "chunk_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "text": sentence_txt,
                            "audio_url": audio_url,
                            "engine": res.get("engine", "browser"),
                            "voice_speaker": q_speaker,
                            "elapsed_sec": res.get("elapsed_sec", 0.0),
                            "already_streamed": bool(res.get("streamed", False)),
                        }
                    )
                elif not res.get("streamed"):
                    # Fallback navigateur si Qwen3-TTS en mode browser ou erreur
                    await emit(
                        {
                            "type": "voice_ready",
                            "message_id": msg_id,
                            "chunk_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "text": sentence_txt,
                            "audio_url": "",
                            "engine": res.get("engine", "browser"),
                            "voice_speaker": q_speaker,
                            "elapsed_sec": res.get("elapsed_sec", 0.0),
                            "already_streamed": False,
                        }
                    )

        tts_task = asyncio.create_task(_tts_worker()) if tts_enabled else None

        # État du parseur incrémental
        cur_msg: dict[str, Any] | None = None
        cur_spoken_pending: str = ""
        cur_sentence_idx: int = 0
        line_buf: str = ""
        in_meta_mode: str = ""  # "" | "state" | "memory" | "suggestions" | "ignore"
        meta_state_raw: str = ""
        meta_memory_raw: str = ""
        meta_suggestions_raw: str = ""
        intercept_plan: dict[str, Any] | None = None
        any_spoken_emitted: bool = False
        first_msg_rolls_used: bool = False

        async def _enqueue_sentence(text_piece: str) -> None:
            nonlocal cur_sentence_idx, any_spoken_emitted
            if cur_msg is None:
                return
            clean = _clean_spoken_chunk(text_piece).strip('"«» ')
            if not clean:
                return
            any_spoken_emitted = True
            if timings["t_first_sentence"] is None:
                timings["t_first_sentence"] = round(time.perf_counter() - t_turn_start, 3)
            if tts_enabled:
                await tts_queue.put(
                    {
                        "message_id": cur_msg["id"],
                        "speaker_id": cur_msg["speaker_id"],
                        "speaker_name": cur_msg["speaker_name"],
                        "emotion": cur_msg["emotion"],
                        "text": clean,
                        "sentence_index": cur_sentence_idx,
                    }
                )
            cur_sentence_idx += 1

        async def _start_speaker(role: str, sp_id: str, sp_name: str, emotion: str) -> None:
            nonlocal cur_msg, cur_spoken_pending, cur_sentence_idx, first_msg_rolls_used
            # Si le même personnage continue (ex. plusieurs [NARRATEUR] d'affilée), ne pas couper sa voix !
            await _append_spoken_delta("", flush=True)
            if cur_msg is not None and cur_msg["speaker_id"] == sp_id:
                if cur_msg["text"] and not cur_msg["text"].endswith((" ", "\n")):
                    cur_msg["text"] += " "
                    cur_spoken_pending += " "
                    await emit({"type": "message_stream_delta", "message_id": cur_msg["id"], "delta": " "})
                return
            await _finish_current_speaker()
            rolls_here = rolls_for_first_msg if not first_msg_rolls_used else []
            first_msg_rolls_used = True
            cur_msg = {
                "id": new_id("msg"),
                "role": role,
                "speaker_id": sp_id,
                "speaker_name": sp_name,
                "emotion": emotion.strip(),
                "text": "",
                "rolls": rolls_here,
                "location_id": loc_id,
            }
            cur_spoken_pending = ""
            cur_sentence_idx = 0

        pending_line = ""

        async def _append_spoken_delta(delta: str, flush: bool = False) -> None:
            nonlocal pending_line
            if delta and cur_msg is None:
                await _start_speaker("narrator", "narrator", "Maître du Jeu", "grave et immersif")
            pending_line += delta
            while pending_line:
                end = re.search(r"[.!?…](?:\s|$)", pending_line)
                if not end and not flush:
                    return
                cut = end.end() if end else len(pending_line)
                sentence, pending_line = pending_line[:cut], pending_line[cut:]
                if not npc_dialogue.overrides_player(sentence, snapshot["players"]):
                    await _publish_delta(sentence)

        async def _publish_delta(delta: str) -> None:
            nonlocal cur_spoken_pending
            if not delta:
                return
            if cur_msg is None:
                await _start_speaker("narrator", "narrator", "Maître du Jeu", "grave et immersif")
            assert cur_msg is not None
            if not cur_msg["text"]:
                if not delta.strip():
                    return
                await emit({"type": "message_stream_start", "message": dict(cur_msg)})
            cur_msg["text"] += delta
            cur_spoken_pending += delta
            await emit({"type": "message_stream_delta", "message_id": cur_msg["id"], "delta": delta})

            # Stratégie anti-changement de voix :
            # 1) Pour la 1re phrase du tour, on envoie dès sa fin pour garder ~1,8s avant la 1re voix.
            # 2) Ensuite (l'audio joue déjà !), on garde toute la réplique du personnage en UN SEUL flux
            #    continu FasterQwen3TTS (découpe uniquement si >= 360 car.) pour ne jamais réinitialiser le timbre.
            if timings["t_first_sentence"] is None:
                parts = _SENTENCE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                if len(parts) == 2 and len(parts[0].strip()) >= 28:
                    await _enqueue_sentence(parts[0])
                    cur_spoken_pending = parts[1]
                elif len(cur_spoken_pending) >= 120:
                    c_parts = _SOFT_CLAUSE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                    if len(c_parts) == 2 and len(c_parts[0].strip()) >= 42:
                        await _enqueue_sentence(c_parts[0])
                        cur_spoken_pending = c_parts[1]
            elif len(cur_spoken_pending) >= 360:
                parts = _SENTENCE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                if len(parts) == 2 and len(parts[0].strip()) >= 80:
                    await _enqueue_sentence(parts[0])
                    cur_spoken_pending = parts[1]

        async def _finish_current_speaker() -> None:
            nonlocal cur_msg, cur_spoken_pending
            if cur_msg is None:
                return
            await _append_spoken_delta("", flush=True)
            if cur_spoken_pending.strip():
                await _enqueue_sentence(cur_spoken_pending)
                cur_spoken_pending = ""
            final_txt = _clean_spoken_chunk(cur_msg["text"]).strip('"«» ')
            if final_txt:
                cur_msg["text"] = final_txt
                saved = self.db.add_message(campaign_id, cur_msg)
                if cur_msg["id"] in first_url_by_msg:
                    saved["audio_url"] = first_url_by_msg[cur_msg["id"]]
                    self.db.update_message_audio(saved["id"], saved["audio_url"])
                saved_messages.append(saved)
                await emit({"type": "message_stream_end", "message": saved})
            cur_msg = None

        async def _process_line_header(line: str, is_complete_line: bool) -> bool:
            """Traite une ligne qui commence par `[` dès que `]` est reçu (ou fin de ligne).
            Retourne True si on doit interrompre le stream (cas `[ROLL: ...]`)."""
            nonlocal in_meta_mode, meta_state_raw, meta_memory_raw, meta_suggestions_raw, intercept_plan
            stripped = line.strip()
            if not stripped:
                return False

            # 1. Interception mécanique (uniquement avant toute parole si allow_roll=True)
            if allow_roll and not any_spoken_emitted and cur_msg is None:
                plan = self._parse_roll_intercept(stripped, actual_pid)
                if plan:
                    intercept_plan = plan
                    return True

            # 2. Balises de fin de tour (non parlées)
            m = _RE_STATE.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "state"
                meta_state_raw += m.group(1) + ("\n" if is_complete_line else "")
                return False

            m = _RE_MEMORY.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "memory"
                meta_memory_raw += m.group(1) + (" " if is_complete_line else "")
                return False

            m = _RE_SUGGESTIONS.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "suggestions"
                meta_suggestions_raw += m.group(1) + (" " if is_complete_line else "")
                return False

            if _RE_ACTION_IGNORE.match(stripped) or _RE_ROLL.match(stripped):
                await _finish_current_speaker()
                in_meta_mode = "ignore"
                return False

            # 3. Balise [NARRATEUR]
            m = _RE_NARRATOR.match(stripped)
            if m:
                in_meta_mode = ""
                await _start_speaker("narrator", "narrator", "Maître du Jeu", "grave et immersif")
                rest = m.group(1)
                if rest:
                    await _append_spoken_delta(rest + (" " if is_complete_line else ""))
                return False

            # 4. Balise [PNJ:Nom|émotion] ou [Nom|émotion] (jamais un mot méta comme [réflexion])
            m = _RE_NPC_EXPLICIT.match(stripped) or _RE_NPC_PIPED.match(stripped)
            if m:
                raw_name = m.group(1).strip()
                if raw_name.lower() in _IGNORED_SPEAKER_NAMES:
                    await _finish_current_speaker()
                    in_meta_mode = "ignore"
                    return False
                in_meta_mode = ""
                emo = m.group(2) or "expressif"
                rest = m.group(3)
                role, sp_id, sp_name = self._resolve_speaker_identity(snapshot, raw_name)
                if role == "npc" and any(n["id"] == sp_id and (not n["is_alive"] or
                        n["location_id"] != loc_id) for n in snapshot["npcs"]):
                    await _finish_current_speaker()
                    in_meta_mode = "ignore"
                    return False
                if any(raw_name.casefold() in (p["name"].casefold(), p["name"].split()[0].casefold())
                       for p in snapshot["players"]):
                    await _finish_current_speaker()
                    in_meta_mode = "ignore"
                    return False
                await _start_speaker(role, sp_id, sp_name, emo)
                if rest:
                    await _append_spoken_delta(rest + (" " if is_complete_line else ""))
                return False

            # Balise inconnue du type [blabla] en début de ligne : ignorer silencieusement si c'est une note interne
            if stripped.startswith("[") and "]" in stripped:
                tag_inner = stripped[1:stripped.index("]")].strip().lower()
                if any(w in tag_inner for w in _IGNORED_SPEAKER_NAMES):
                    await _finish_current_speaker()
                    in_meta_mode = "ignore"
                    return False

            # Pas une balise reconnue : traiter comme texte normal
            if in_meta_mode == "state":
                meta_state_raw += line
            elif in_meta_mode == "memory":
                meta_memory_raw += line
            elif in_meta_mode == "suggestions":
                meta_suggestions_raw += line
            elif in_meta_mode != "ignore":
                await _append_spoken_delta(line)
            return False

        # ===================== BOUCLE DE STREAMING LLM =====================
        line_started_with_bracket = False
        header_resolved = False

        async def tokens():
            if interlocutor:
                answer = await llama_service.chat(system_prompt=system_prompt, user_prompt=user_prompt,
                                                  max_tokens=128, temperature=0.55)
                line = npc_dialogue.spoken_line(answer, json.loads(user_prompt)["paroles"])
                if not line or npc_dialogue.overrides_player(line, snapshot["players"]):
                    line = "Je préfère ne pas me prononcer."
                await _start_speaker("npc", interlocutor["id"], interlocutor["name"], interlocutor["mood"])
                await _append_spoken_delta(" ".join(line.split()))
                timings["t_first_token"] = round(time.perf_counter() - t_turn_start, 3)
                return
            async for token in llama_service.stream_chat(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=float(settings.get("llm_temperature", 0.78)),
                max_tokens=460,
            ):
                yield token

        try:
            async for tok in tokens():
                if timings["t_first_token"] is None:
                    timings["t_first_token"] = round(time.perf_counter() - t_turn_start, 3)

                # Traiter les retours à la ligne proprement token par token
                segments = tok.split("\n")
                for seg_i, seg in enumerate(segments):
                    is_newline = seg_i < len(segments) - 1

                    if not header_resolved:
                        line_buf += seg
                        s_lstrip = line_buf.lstrip()
                        if not s_lstrip:
                            if is_newline:
                                line_buf = ""
                            continue

                        if s_lstrip.startswith("["):
                            line_started_with_bracket = True
                            upper_prefix = s_lstrip[:18].upper()
                            is_roll_tag = any(k in upper_prefix for k in ("[ROLL", "[JET", "[COMBAT_"))
                            # Dès que `]` arrive, résoudre IMMÉDIATEMENT la balise (y compris [ROLL: ...] sans attendre \n !)
                            if "]" in s_lstrip:
                                should_stop = await _process_line_header(line_buf, is_newline)
                                line_buf = ""
                                header_resolved = not is_newline
                                if should_stop:
                                    break
                            elif is_newline or len(line_buf) > (420 if is_roll_tag else 120):
                                should_stop = await _process_line_header(line_buf, is_newline)
                                line_buf = ""
                                header_resolved = not is_newline
                                if should_stop:
                                    break
                        else:
                            # La ligne ne commence pas par `[` → flux direct !
                            header_resolved = not is_newline
                            chunk_out = line_buf + (" " if is_newline else "")
                            line_buf = ""
                            if in_meta_mode == "state":
                                meta_state_raw += chunk_out + ("\n" if is_newline else "")
                            elif in_meta_mode == "memory":
                                meta_memory_raw += chunk_out
                            elif in_meta_mode == "suggestions":
                                meta_suggestions_raw += chunk_out
                            elif in_meta_mode != "ignore":
                                await _append_spoken_delta(chunk_out)
                    else:
                        # Suite d'une ligne déjà résolue
                        chunk_out = seg + (" " if is_newline else "")
                        if in_meta_mode == "state":
                            meta_state_raw += seg + ("\n" if is_newline else "")
                        elif in_meta_mode == "memory":
                            meta_memory_raw += chunk_out
                        elif in_meta_mode == "suggestions":
                            meta_suggestions_raw += chunk_out
                        elif in_meta_mode != "ignore" and chunk_out:
                            await _append_spoken_delta(chunk_out)

                        if is_newline:
                            header_resolved = False
                            line_started_with_bracket = False
                            line_buf = ""

                if intercept_plan is not None:
                    break

            # Vider un éventuel reliquat en fin de flux
            if intercept_plan is None and line_buf.strip():
                await _process_line_header(line_buf, True)
            if intercept_plan is None:
                await _finish_current_speaker()
        except Exception as exc:
            logger.exception("Erreur pendant le stream LLM: %s", exc)
            if not saved_messages and intercept_plan is None:
                err_msg = self.db.add_message(
                    campaign_id,
                    {
                        "role": "narrator",
                        "speaker_id": "narrator",
                        "speaker_name": "Maître du Jeu",
                        "emotion": "calme",
                        "text": f"Le moteur IA local n'a pas pu répondre ({exc}). Vérifiez llama-server / Ollama.",
                        "rolls": rolls_for_first_msg,
                        "location_id": loc_id,
                    },
                )
                saved_messages.append(err_msg)
                await emit({"type": "message", "message": err_msg})
        finally:
            if tts_task is not None:
                await tts_queue.put(None)
                await tts_task

        state_patch = _parse_json_safe(meta_state_raw) or {}
        suggestions = [
            s.strip(" -•\"'")
            for s in re.split(r"\||;", meta_suggestions_raw)
            if s.strip(" -•\"'")
        ][:4]

        return {
            "intercept_plan": intercept_plan,
            "messages": saved_messages,
            "state_patch": state_patch,
            "memory_note": meta_memory_raw.strip(),
            "suggested_actions": suggestions,
            "timings": timings,
        }

    async def handle_player_turn(
        self,
        campaign_id: str,
        player_id: str | None,
        player_name: str,
        player_text: str,
        action_type: str = "narrative",
        target_id: str | None = None,
        item_name: str | None = None,
        emit: EmitFn | None = None,
    ) -> dict[str, Any]:
        """Traite un tour complet en streaming bout-en-bout (LLM stream → FasterQwen3TTS PCM stream)."""
        t_turn_start = time.perf_counter()

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        self.engine.director.sync_graph(campaign_id)
        snapshot = self.engine.get_snapshot(campaign_id)
        camp = snapshot["campaign"]
        loc_id = camp.get("current_location_id", "")

        player = self.db.get_player(player_id) if player_id else None
        if player and player["campaign_id"] != campaign_id:
            raise npc_dialogue.DialogueError("Ce personnage ne fait pas partie de cette campagne.")
        if not player and snapshot["players"]:
            low = (player_name or "").lower().strip()
            player = next((p for p in snapshot["players"] if p["name"].lower() == low), snapshot["players"][0])
        actual_pid = player["id"] if player else ""
        actual_pname = player["name"] if player else (player_name or "Joueur")
        interlocutor, speech = (npc_dialogue.addressed(snapshot, player_text)
                                 if action_type == "narrative" else (None, player_text))
        quotes = []
        if action_type == "narrative" and re.match(
            r"^\s*(?:quel(?:le)?s?\b|qu['’]ai-je\b|rappelle[- ]moi\b|à qui\b|que (?:t['’])?ai-je\b)",
            player_text, re.I,
        ) and re.search(r"\b(?:ai-je|promis(?:e|es|s)?|promesses?|juré|engagements?)\b", player_text, re.I):
            quotes = self.memory.commitments(campaign_id, actual_pid, player_text)
        turn_director_events = [] if quotes or interlocutor else self.engine.director.consume_pending_events(campaign_id)

        # 1. Enregistrer et diffuser immédiatement le message du joueur
        player_msg = self.db.add_message(
            campaign_id,
            {
                "role": "player",
                "speaker_id": actual_pid,
                "speaker_name": actual_pname,
                "text": player_text,
                "location_id": loc_id,
            },
        )
        await _emit({"type": "message", "message": player_msg})
        await _emit(
            {
                "type": "gm_status",
                "status": "thinking",
                "detail": f"Le MJ ({llama_service.active_model_label()}) répond en direct...",
            }
        )

        # 2. Mémoire RAG (fast-path CPU/lexical, 0 Go VRAM)
        entity_ids = [loc_id] + [n["id"] for n in snapshot["present_npcs"]]
        recalled = [] if interlocutor else await self.memory.recall(
            campaign_id=campaign_id,
            query=f"{actual_pname}: {player_text}",
            entity_ids=entity_ids,
            top_k=6,
        )

        rolls: list[dict[str, Any]] = []
        facts: list[str] = []
        allow_roll = True

        started_in_combat = bool((snapshot.get("combat") or {}).get("active"))
        # 3. Si action de combat explicite via bouton UI → exécution déterministe immédiate (0 ms LLM)
        if action_type in ("combat_attack", "combat_item", "combat_defend", "combat_flee") and (snapshot.get("combat") or {}).get("active"):
            old_round = int((snapshot.get("combat") or {}).get("round", 1))
            act_map = {
                "combat_attack": "attack",
                "combat_item": "item",
                "combat_defend": "defend",
                "combat_flee": "flee",
            }
            c_rolls, c_notes = self.engine.execute_player_combat_action(
                campaign_id=campaign_id,
                player_id=actual_pid,
                action=act_map[action_type],
                target_hint=target_id,
                weapon_or_item=item_name or "",
            )
            rolls.extend(c_rolls)
            facts.extend(c_notes)
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            new_round = int((snapshot.get("combat") or {}).get("round", old_round))
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id,
                rolls=c_rolls,
                combat_round_advanced=(new_round > old_round),
            )
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            snapshot = self.engine.get_snapshot(campaign_id)
            if rolls or facts:
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        # 4. Passe principale streamée (1 passe si pas de jet ; 2e passe ultra-rapide sur KV-cache si [ROLL:])
        if interlocutor:
            allow_roll = False
            system_prompt, user_prompt = npc_dialogue.dialogue_context(
                self.db, interlocutor, actual_pname, speech,
                race=(player or {}).get("race", ""),
                place=(snapshot.get("current_location") or {}).get("name", ""),
            )
        elif quotes:
            allow_roll = False
            system_prompt = (
                "Tu consultes le journal de campagne. Réponds en français au joueur en une phrase "
                "commençant par [NARRATEUR]. Cite fidèlement ses paroles, le destinataire et tous les "
                "détails matériels. Aucune invention, aucune scène, aucune autre balise."
            )
            user_prompt = (
                f"Déclarations de {actual_pname} dans l'ordre : {json.dumps(quotes, ensure_ascii=False)}"
                f"\nQuestion sur ces déclarations : {player_text}"
            )

        else:
            system_prompt = self._build_stable_system_prompt(snapshot["campaign"])
            user_prompt = self._build_dynamic_user_prompt(
                snapshot=snapshot,
                recalled_memories=recalled,
                actual_pid=actual_pid,
                actual_pname=actual_pname,
                player_text=player_text,
                facts=facts,
                allow_roll=allow_roll,
                director_events=turn_director_events,
            )

        pass_res = await self._run_streamed_pass(
            interlocutor=interlocutor,
            campaign_id=campaign_id,
            snapshot=snapshot,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            actual_pid=actual_pid,
            rolls_for_first_msg=rolls,
            allow_roll=allow_roll,
            emit=_emit,
            t_turn_start=t_turn_start,
        )

        # Si le LLM a demandé un [ROLL:] / [COMBAT_START:] en ligne 1 (~0,35 s) :
        if pass_res.get("intercept_plan"):
            old_round = int((snapshot.get("combat") or {}).get("round", 0))
            p_rolls, p_facts = self.engine.apply_gm_intents(campaign_id, actual_pid, pass_res["intercept_plan"])
            rolls.extend(p_rolls)
            facts.extend(p_facts)
            mid_snap = self.engine.get_snapshot(campaign_id)
            new_round = int((mid_snap.get("combat") or {}).get("round", old_round))
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id,
                rolls=p_rolls,
                combat_round_advanced=(new_round > old_round and old_round > 0),
            )
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            snapshot = self.engine.get_snapshot(campaign_id)
            if rolls or facts:
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

            user_prompt_p2 = self._build_dynamic_user_prompt(
                snapshot=snapshot,
                recalled_memories=recalled,
                actual_pid=actual_pid,
                actual_pname=actual_pname,
                player_text=player_text,
                facts=facts,
                allow_roll=False,
                director_events=turn_director_events,
            )
            pass_res = await self._run_streamed_pass(
                campaign_id=campaign_id,
                snapshot=snapshot,
                system_prompt=system_prompt,
                user_prompt=user_prompt_p2,
                actual_pid=actual_pid,
                rolls_for_first_msg=rolls,
                allow_roll=False,
                emit=_emit,
                t_turn_start=t_turn_start,
            )

        saved_messages = pass_res["messages"]
        if interlocutor and saved_messages and saved_messages[0]["speaker_id"] == interlocutor["id"]:
            npc_dialogue.record(self.db, interlocutor, actual_pname, speech, saved_messages[0]["text"])
            pass_res["state_patch"] = {"elapsed_minutes": 1}
        if not saved_messages:
            fallback = self.db.add_message(
                campaign_id,
                {
                    "role": "narrator",
                    "speaker_id": "narrator",
                    "speaker_name": "Maître du Jeu",
                    "emotion": "calme",
                    "text": " ".join(facts[:3]) or "Un silence lourd s'installe un instant autour de vous. Que faites-vous ?",
                    "rolls": rolls,
                    "location_id": loc_id,
                },
            )
            saved_messages.append(fallback)
            await _emit({"type": "message", "message": fallback})

        # 5. Appliquer les mises à jour d'état de fin de tour ([STATE]) + Directeur d'Histoire + Horloge fictionnelle
        state_patch = {} if quotes else pass_res.get("state_patch") or {}
        end_facts: list[str] = []
        end_rolls: list[dict[str, Any]] = []
        end_director_events: list[str] = []
        moved_loc = False
        time_hour_ticks = 0
        made_story_progress = False
        was_in_combat = started_in_combat or bool((snapshot.get("combat") or {}).get("active"))
        if started_in_combat and action_type.startswith("combat_"):
            state_patch["elapsed_minutes"] = 1

        if state_patch:
            # Ne pas re-déclencher de skill_checks en fin de tour
            state_patch.pop("skill_checks", None)
            state_patch.pop("combat_action", None)
            # Une proposition du modèle seule ne prouve pas l'existence d'un objet.
            sources = [(snapshot.get("current_location") or {}).get("description", "")]
            sources.extend(c["text"] for node in snapshot["director"]["nodes"]
                           if node["location_id"] == loc_id
                           for c in node.get("clues", []) if c.get("found") and c.get("text"))
            owned = {str(item.get("name", "")).casefold() for item in (player or {}).get("inventory", [])}
            for update in state_patch.get("player_updates") or []:
                if not isinstance(update, dict):
                    continue
                item = update.get("add_item")
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip().casefold()
                    if (len(name) < 3 or name in owned or not any(name in src.casefold() for src in sources)
                            or re.search(r"\b(ne|pas|jamais|sans)\b", player_text, re.I)
                            or not re.search(r"\b(prends|ramasse|récupère|achète|saisis|emporte|accepte)\b", player_text, re.I)):
                        update.pop("add_item")
                    else:
                        owned.add(name)
                        update["add_item"] = {"name": item["name"], "quantity": 1}
                if (not re.search(r"\b(donne|jette|utilise|consomme|vends|abandonne|pose)\b", player_text, re.I)
                        or re.search(r"\b(ne|pas|jamais|sans)\b", player_text, re.I)):
                    update.pop("remove_item", None)
            old_loc_id = (self.db.get_campaign(campaign_id) or camp).get("current_location_id", "")

            # Extraire elapsed_minutes / advance_time pour gérer horloge + ticks temporels proprement
            raw_elapsed = state_patch.pop("elapsed_minutes", None)
            raw_adv_flag = bool(state_patch.pop("advance_time", False))

            extra_rolls, extra_facts = self.engine.apply_gm_intents(campaign_id, actual_pid, state_patch)
            end_rolls.extend(extra_rolls)
            end_facts.extend(extra_facts)

            fresh_after_intents = self.db.get_campaign(campaign_id) or camp
            new_loc_id = fresh_after_intents.get("current_location_id", "")
            moved_loc = bool(new_loc_id and new_loc_id != old_loc_id)
            in_combat_mid = bool((fresh_after_intents.get("combat") or {}).get("active"))

            # Calculer le temps fictionnel écoulé (plafonné à 1 min/tour en combat actif)
            mins_to_apply = 0
            if raw_elapsed is not None:
                try:
                    mins_to_apply = max(0, int(raw_elapsed))
                except Exception:
                    mins_to_apply = 0
            elif raw_adv_flag:
                mins_to_apply = 1 if in_combat_mid else 180
            elif moved_loc and not in_combat_mid:
                mins_to_apply = 30
            elif in_combat_mid:
                mins_to_apply = 1

            if mins_to_apply > 0:
                _, time_hour_ticks, t_facts = self.engine.advance_world_minutes(
                    campaign_id, mins_to_apply, in_combat=in_combat_mid or was_in_combat
                )
                end_facts.extend(t_facts)

            dir_facts, dir_events, dir_prog = self.engine.director.apply_director_intents(campaign_id, state_patch)
            end_facts.extend(dir_facts)
            end_director_events.extend(dir_events)
            made_story_progress = dir_prog or moved_loc

            if moved_loc or time_hour_ticks > 0:
                t_facts, t_events = self.engine.director.process_turn_mechanics(
                    campaign_id,
                    rolls=[],
                    moved_location=moved_loc,
                    time_clock_ticks=time_hour_ticks,
                )
                end_facts.extend(t_facts)
                end_director_events.extend(t_events)

        fresh_camp = self.db.get_campaign(campaign_id) or camp
        in_combat_now = bool((fresh_camp.get("combat") or {}).get("active"))
        combat_just_ended = was_in_combat and not in_combat_now
        stag_facts, _ = ([], []) if quotes else self.engine.director.finalize_turn(
            campaign_id,
            made_progress=(made_story_progress or bool(turn_director_events) or combat_just_ended),
            in_combat=in_combat_now,
            new_events=end_director_events,
        )
        end_facts.extend(stag_facts)

        if end_rolls or end_facts:
            rolls.extend(end_rolls)
            facts.extend(end_facts)
            await _emit({"type": "mechanics", "rolls": end_rolls, "facts": end_facts})

        # 6. Enregistrer la note en mémoire RAG + mettre à jour la Chronique Globale glissante en tâche de fond
        memory_note = "" if quotes else pass_res.get("memory_note") or ""
        if memory_note:
            fresh_loc_id = fresh_camp.get("current_location_id", loc_id)
            asyncio.create_task(
                self.memory.remember(
                    campaign_id=campaign_id,
                    content=memory_note,
                    entity_id=fresh_loc_id,
                    kind="event",
                    importance=4 if (rolls or facts) else 3,
                )
            )

        msg_count = self.db.count_messages(campaign_id)
        last_recap_at = int(fresh_camp.get("recap_last_msg_count", 0))
        if not quotes and not interlocutor and (moved_loc or combat_just_ended or made_story_progress or msg_count - last_recap_at >= 18):
            if msg_count - last_recap_at >= 6:
                asyncio.create_task(self._refresh_campaign_recap(campaign_id, msg_count))

        final_snapshot = self.engine.get_snapshot(campaign_id)
        timings = pass_res.get("timings") or {}
        timings["t_total"] = round(time.perf_counter() - t_turn_start, 3)

        await _emit(
            {
                "type": "turn_complete",
                "suggested_actions": pass_res.get("suggested_actions") or [],
                "state": final_snapshot,
                "timings": timings,
            }
        )
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})

        return {
            "player_message": player_msg,
            "rolls": rolls,
            "facts": facts,
            "messages": saved_messages,
            "suggested_actions": pass_res.get("suggested_actions") or [],
            "state": final_snapshot,
            "timings": timings,
        }

    async def _refresh_campaign_recap(self, campaign_id: str, msg_count: int) -> None:
        """Met à jour en tâche de fond la Chronique Globale glissante (`campaign_recap`, ~180 mots max)."""
        try:
            camp = self.db.get_campaign(campaign_id)
            if not camp:
                return
            old_recap = (camp.get("campaign_recap") or "").strip()
            recent_msgs = self.db.list_messages(campaign_id, limit=24)
            if not recent_msgs:
                return
            excerpt = "\n".join(
                f"{m.get('speaker_name') or m.get('role')}: {m['text'][:220]}"
                for m in recent_msgs[-18:]
            )
            flags = [f["label"] or f["flag_key"] for f in self.db.list_story_flags(campaign_id)]
            prompt = f"""Mets à jour la CHRONIQUE GLOBALE de la campagne « {camp['title']} » en FRANÇAIS (factuel, 120 à 200 mots max, au passé composé).
Conserve tous les faits majeurs (alliances, trahisons, morts, promesses, indices, lieux clés) sans détails superflus.

ANCIEN RÉSUMÉ :
{old_recap or '(Début de la campagne)'}

FAITS ÉTABLIS (FLAGS) : {', '.join(flags[-12:]) or 'Aucun'}

ÉVÉNEMENTS RÉCENTS :
{excerpt}"""
            new_recap = await llama_service.chat(
                system_prompt="Tu es un chroniqueur JDR factuel. Retourne uniquement le résumé mis à jour en français (pas de titre ni commentaire).",
                user_prompt=prompt,
                temperature=0.25,
                max_tokens=320,
            )
            clean = (new_recap or "").strip()[:1400]
            if clean:
                self.db.update_campaign(
                    campaign_id,
                    {"campaign_recap": clean, "recap_last_msg_count": msg_count},
                )
        except Exception as exc:
            logger.debug("Mise à jour chronique glissante ignorée: %s", exc)
