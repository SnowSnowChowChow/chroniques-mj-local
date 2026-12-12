"""Cerveau Maître du Jeu IA (Orchestrateur 2 phases sur Ollama + Mémoire RAG + Multi-voix).

Phase 1 (Arbitre / Règles) :
    Analyse l'action du joueur dans le contexte du monde, décide quels jets de dés,
    actions de combat ou mutations d'état doivent être exécutés par le World Engine.
Phase 2 (Narrateur & Acteur Multi-PNJ) :
    Reçoit les résultats objectifs du World Engine (jamais inventés par le LLM) et
    écrit une scène vivante découpée en répliques (Narrateur + PNJ présents), chacune
    dotée de son speaker_id et de son émotion pour Qwen3-TTS.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

import httpx

from .config import settings
from .database import Database
from .memory import MemoryManager
from .tts_service import tts_service
from .world_engine import WorldEngine

logger = logging.getLogger("chroniques.gm")

EmitFn = Callable[[dict[str, Any]], Awaitable[None]]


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


class GMOrchestrator:
    """Coordonne Ollama, le World Engine, la mémoire RAG et la génération multi-voix."""

    def __init__(self, db: Database, engine: WorldEngine, memory: MemoryManager) -> None:
        self.db = db
        self.engine = engine
        self.memory = memory

    async def _ollama_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        json_mode: bool = True,
        max_tokens: int = 900,
    ) -> str:
        url = f"{settings.get('ollama_url').rstrip('/')}/api/chat"
        model = settings.get("llm_model", "gemma4:e4b-it-q4_K_M")
        num_ctx = int(settings.get("llm_num_ctx", 8192))
        low_model = model.lower()
        is_reasoning_family = any(k in low_model for k in ("gemma4", "qwen3", "qwen4", "deepseek-r1", "qwq"))

        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": num_ctx,
                "num_predict": max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        # Pour Gemma 4 / Qwen 3.5 / Qwen 4 : désactiver 'think' évite 30-120s de latence vocale
        # et évite le bug Ollama entre think=false et format="json" (on parse le JSON proprement).
        if is_reasoning_family:
            payload["think"] = False
        elif json_mode:
            payload["format"] = "json"

        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 400 and "think" in payload:
                payload.pop("think", None)
                if json_mode:
                    payload["format"] = "json"
                resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return ((data.get("message") or {}).get("content") or "").strip()

    def _build_world_context_text(
        self,
        snapshot: dict[str, Any],
        recalled_memories: list[dict[str, Any]],
    ) -> str:
        camp = snapshot["campaign"]
        loc = snapshot.get("current_location") or {}
        loc_map = {l["id"]: l["name"] for l in snapshot["locations"]}
        connected_names = [loc_map.get(cid, cid) for cid in (loc.get("connections") or [])]

        players_lines = []
        for p in snapshot["players"]:
            inv_str = ", ".join(
                f"{i['name']} x{i.get('quantity', 1)}" + (f" ({i['damage']})" if i.get("damage") else "")
                for i in (p.get("inventory") or [])
            )
            stats_str = " ".join(f"{k}:{v}" for k, v in (p.get("stats") or {}).items())
            conds = f" | États: {', '.join(p['conditions'])}" if p.get("conditions") else ""
            players_lines.append(
                f"- [{p['id']}] {p['name']} ({p['race']} {p['archetype']} Niv.{p['level']}) "
                f"PV {p['hp']}/{p['hp_max']} CA {p['ac']} Or {p['gold']} | {stats_str}{conds} | Sac: {inv_str}"
            )

        npcs_lines = []
        for n in snapshot["present_npcs"]:
            npcs_lines.append(
                f"- [{n['id']}] {n['name']} ({n['role']}) | Relation: {n['relation']} ({n['relation_label']}) "
                f"| Humeur: {n['mood']} | Personnalité: {n['personality']} "
                f"| Motivations: {n['motivations']} | Secret (ne pas révéler gratuitement): {n['secrets']}"
            )

        other_npcs = [n for n in snapshot["npcs"] if n not in snapshot["present_npcs"] and n["is_alive"]]
        other_npcs_str = ", ".join(
            f"{n['name']} ({loc_map.get(n['location_id'], '?')}, rel {n['relation']})" for n in other_npcs[:8]
        )

        quests_lines = [
            f"- {q['title']} [{q['status']}]: {q['description']}"
            for q in snapshot["quests"]
            if q["status"] == "active"
        ]

        combat = snapshot.get("combat") or {"active": False}
        combat_block = "Aucun combat actif."
        if combat.get("active"):
            c_lines = []
            t_idx = int(combat.get("turn_index", 0))
            for i, c in enumerate(combat.get("combatants") or []):
                marker = "👉 TOUR ACTUEL" if i == t_idx else ""
                c_lines.append(
                    f"  {i+1}. [{c['id']}] {c['name']} ({c['kind']}) Init:{c['initiative']} "
                    f"PV:{c['hp']}/{c['hp_max']} CA:{c['ac']} {'VIVANT' if c.get('alive', True) else 'VAINCU'} {marker}"
                )
            combat_block = f"COMBAT ACTIF (Tour/Round {combat.get('round', 1)}):\n" + "\n".join(c_lines)

        mem_block = "\n".join(f"- {m['content']}" for m in recalled_memories) or "Aucun souvenir particulier."

        recent_msgs = snapshot["messages"][-10:]
        history_lines = []
        for m in recent_msgs:
            who = m.get("speaker_name") or m.get("role")
            history_lines.append(f"{who}: {m['text']}")

        return f"""=== UNIVERS ===
Campagne : {camp['title']} ({camp['genre']} — Ton : {camp['tone']})
Temps : Jour {camp['day']}, {camp['time_of_day']} | Météo : {camp['weather']}
Lore : {camp['world_lore']}
TRAME SECRÈTE DU MJ (jamais divulguée directement) : {camp['gm_secret_plot']}

=== LIEU ACTUEL ===
[{loc.get('id', '')}] {loc.get('name', 'Inconnu')} (Danger {loc.get('danger_level', 1)}/5)
Description : {loc.get('description', '')}
Ambiance : {loc.get('atmosphere', '')}
Lieux accessibles : {', '.join(connected_names) or 'Aucun connu'}

=== PERSONNAGES JOUEURS ===
{chr(10).join(players_lines) or 'Aucun PJ'}

=== PNJ PRÉSENTS DANS LA SCÈNE ===
{chr(10).join(npcs_lines) or 'Aucun PNJ présent'}
Autres PNJ connus ailleurs : {other_npcs_str or 'Aucun'}

=== QUÊTES ACTIVES ===
{chr(10).join(quests_lines) or 'Aucune'}

=== ÉTAT DU COMBAT ===
{combat_block}

=== SOUVENIRS PERTINENTS (MÉMOIRE LONG TERME) ===
{mem_block}

=== HISTORIQUE RÉCENT ===
{chr(10).join(history_lines) or '(Début de partie)'}"""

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
            return (
                narr.get("speaker", "Ryan"),
                narr.get("style", "Voix grave, cinématique et expressive de narrateur."),
                narr.get("fx", "narrator"),
                "",
            )

        # Chercher dans les PNJ de la campagne
        npc = self.db.get_npc(speaker_id)
        if not npc:
            for cand in self.db.list_npcs(campaign_id):
                if cand["name"].lower() == speaker_name.lower() or speaker_name.lower() in cand["name"].lower():
                    npc = cand
                    break
        if npc:
            return (
                npc.get("voice_speaker", "Uncle_Fu"),
                npc.get("voice_style", "Ton naturel et expressif"),
                npc.get("voice_fx", "none"),
                npc.get("voice_ref_audio", ""),
            )

        # Chercher dans les ennemis du combat actif
        combat = (camp or {}).get("combat") or {}
        for c in combat.get("combatants") or []:
            if c["id"] == speaker_id or c["name"].lower() == speaker_name.lower():
                return (
                    c.get("voice_speaker", "Dylan"),
                    f"Voix combative et expressive de {c['name']}",
                    c.get("voice_fx", "none"),
                    "",
                )

        # Nouveau personnage ponctuel : choisir une voix distincte
        sp, style, fx = self.engine.pick_voice_for_npc(campaign_id, speaker_name)
        return sp, style, fx, ""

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
        """Traite un tour complet : enregistre l'action, résout les règles, narre & synthétise les voix."""

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        snapshot = self.engine.get_snapshot(campaign_id)
        camp = snapshot["campaign"]
        loc_id = camp.get("current_location_id", "")

        # Identifier le joueur exact
        player = self.db.get_player(player_id) if player_id else None
        if not player and snapshot["players"]:
            low = (player_name or "").lower().strip()
            player = next((p for p in snapshot["players"] if p["name"].lower() == low), snapshot["players"][0])
        actual_pid = player["id"] if player else ""
        actual_pname = player["name"] if player else (player_name or "Joueur")

        # 1. Enregistrer le message du joueur et diffuser aussitôt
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
        await _emit({"type": "gm_status", "status": "thinking", "detail": "Le MJ arbitre votre action..."})

        # 2. Mémoire RAG : récupérer les souvenirs pertinents
        entity_ids = [loc_id] + [n["id"] for n in snapshot["present_npcs"]]
        recalled = await self.memory.recall(
            campaign_id=campaign_id,
            query=f"{actual_pname}: {player_text}",
            entity_ids=entity_ids,
            top_k=6,
        )

        rolls: list[dict[str, Any]] = []
        facts: list[str] = []

        # 3. Phase 1 : Résolution mécanique déterministe
        # Si action de combat explicite envoyée depuis un bouton UI, exécution directe sans attendre Phase 1 !
        if action_type in ("combat_attack", "combat_item", "combat_defend", "combat_flee") and (snapshot.get("combat") or {}).get("active"):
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
        else:
            # Appel Phase 1 Arbitre (Ollama JSON)
            world_ctx = self._build_world_context_text(snapshot, recalled)
            phase1_system = """Tu es le Moteur d'Arbitrage impartial d'un jeu de rôle (façon Voyage.io / D&D 5e léger).
Tu analyses ce que le joueur vient de dire et tu décides UNIQUEMENT des conséquences mécaniques à exécuter par le moteur Python.
Règles strictes :
- N'invente AUCUN résultat de dé : demande simplement le jet dans "skill_checks".
- Ne demande un jet de compétence QUE si l'action est incertaine, risquée, persuasive, discrète, d'observation ou physique (pas pour simplement saluer ou poser une question banale).
- Si un combat est déjà actif et que le joueur attaque, utilise un objet, se défend ou fuit, remplis "combat_action".
- Si la situation dégénère clairement en combat armé et qu'aucun combat n'est actif, remplis "start_combat" avec 1 à 3 ennemis équilibrés (PV 10 à 24, CA 11 à 15, attack_bonus 2 à 5, damage_dice "1d6+1" ou "1d8+2").
- Si le joueur se déplace vers un lieu existant, mets son nom ou id dans "move_to_location".
- Mets à jour les relations PNJ dans "npc_updates" quand le joueur aide, menace, charme, insulte ou trahit un PNJ.
- Réponds UNIQUEMENT en JSON valide."""

            phase1_user = f"""{world_ctx}

=== ACTION DU JOUEUR ===
Joueur : [{actual_pid}] {actual_pname}
Action / Parole : "{player_text}"

Retourne un JSON respectant ce schéma (omets ou laisse vide les champs inutiles) :
{{
  "skill_checks": [
    {{"player_id": "{actual_pid}", "stat": "FOR|DEX|CON|INT|SAG|CHA", "skill": "Perception", "dc": 12, "mode": "normal|advantage|disadvantage", "reason": "courte raison"}}
  ],
  "combat_action": null,
  "start_combat": null,
  "move_to_location": "",
  "new_locations": [],
  "new_npcs": [],
  "npc_updates": [
    {{"npc_id": "id_ou_nom", "relation_delta": 0, "mood": ""}}
  ],
  "player_updates": [],
  "quest_updates": [],
  "advance_time": false
}}
Exemples pour combat_action si combat actif : {{"player_id": "{actual_pid}", "type": "attack|item|defend|flee", "target": "nom_ennemi", "weapon_or_item": ""}}
Exemple pour start_combat si un combat débute : {{"reason": "Embuscade gobeline", "enemies": [{{"name": "Gobelin Éclaireur", "role": "Pillards", "hp_max": 12, "ac": 13, "attack_bonus": 4, "damage_dice": "1d6+2", "xp_reward": 40, "gold_reward": 12}}]}}"""

            try:
                raw_p1 = await self._ollama_chat(phase1_system, phase1_user, temperature=0.3, json_mode=True)
                plan = _parse_json_safe(raw_p1) or {}
            except Exception as exc:
                logger.warning("Phase 1 Ollama erreur (poursuite narrative): %s", exc)
                plan = {}

            rolls, facts = self.engine.apply_gm_intents(campaign_id, actual_pid, plan)

        # Rafraîchir l'état du monde après les mutations déterministes et diffuser aux appareils !
        fresh_snapshot = self.engine.get_snapshot(campaign_id)
        if rolls or facts:
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
        await _emit({"type": "state_update", "state": fresh_snapshot})

        # 4. Phase 2 : Narration & Dialogues Multi-Voix
        await _emit({"type": "gm_status", "status": "narrating", "detail": "Le MJ met la scène en voix..."})
        world_ctx_after = self._build_world_context_text(fresh_snapshot, recalled)
        facts_text = "\n".join(f"- {f}" for f in facts) if facts else "- Aucun jet de dé requis : interaction fluide."

        present_speakers = [
            f'- speaker_id="narrator", speaker_name="Maître du Jeu" (pour la narration, les descriptions et l\'action)'
        ]
        for n in fresh_snapshot["present_npcs"]:
            present_speakers.append(
                f'- speaker_id="{n["id"]}", speaker_name="{n["name"]}" ({n["role"]}, humeur: {n["mood"]})'
            )
        if (fresh_snapshot.get("combat") or {}).get("active"):
            for c in fresh_snapshot["combat"].get("combatants") or []:
                if c["kind"] == "enemy" and c.get("alive", True):
                    present_speakers.append(
                        f'- speaker_id="{c["id"]}", speaker_name="{c["name"]}" (Ennemi en combat, {c["hp"]}/{c["hp_max"]} PV)'
                    )

        phase2_system = f"""Tu es un Maître du Jeu d'exception pour une partie de jeu de rôle VOCALE en FRANÇAIS (style Voyage.io + théâtre audio immersif).
Ton objectif :
1. Respecter SCRUPULEUSEMENT le Rapport Mécanique Impartial ci-dessous (ne jamais contredire un échec, un coup manqué, des dégâts ou des PV).
2. Faire vivre le monde et interpréter chaque PNJ avec sa propre personnalité, ses secrets et sa relation envers le groupe.
3. Écrire pour être LU À VOIX HAUTE : phrases courtes, percutantes, naturelles, SANS astérisques (*action*), SANS didascalies entre parenthèses, SANS emojis.
4. Séparer STRICTEMENT la narration ("narrator") des dialogues parlés par chaque PNJ (chacun a sa propre voix IA distincte !). Dans une réplique de PNJ (speaker_id différent de "narrator"), écris UNIQUEMENT les paroles directes prononcées par le personnage à la 1re personne — JAMAIS de narration ou description d'action à la 3e personne (ex: pas de "Il essuie son verre..." ni "Elle murmure..." dans la bouche d'un PNJ ; mets ces actions dans "narrator").
5. RYTHME VOCAL NERVEUX : 2 répliques (3 maximum), 1 à 2 phrases par réplique (~35 à 85 mots au total) pour une réponse ultra-dynamique, en terminant par une accroche ou une question claire pour les joueurs.
6. Répondre UNIQUEMENT en JSON valide sans texte autour."""

        phase2_user = f"""{world_ctx_after}

=== ACTION QUE VIENT DE FAIRE LE JOUEUR ===
{actual_pname} : "{player_text}"

=== RAPPORT MÉCANIQUE IMPARTIAL (FAITS ABSOLUS À RESPECTER) ===
{facts_text}

=== PERSONNAGES AUTORISÉS À PARLER ===
{chr(10).join(present_speakers)}

Retourne UNIQUEMENT ce JSON :
{{
  "lines": [
    {{
      "speaker_id": "narrator",
      "speaker_name": "Maître du Jeu",
      "emotion": "courte direction vocale en français (ex: grave et tendu, épique, mystérieux)",
      "text": "Texte parlé fluide en français sans astérisques ni emojis."
    }},
    {{
      "speaker_id": "id_du_pnj_si_un_pnj_parle",
      "speaker_name": "Nom du PNJ",
      "emotion": "direction vocale du personnage (ex: inquiet et bourru, sarcastique, furieux)",
      "text": "Dialogue direct du PNJ sans guillemets inutiles."
    }}
  ],
  "memory_note": "Une phrase factuelle résumant ce qui s'est passé d'important pour la mémoire long terme.",
  "suggested_actions": ["Suggestion courte 1", "Suggestion courte 2", "Suggestion courte 3"]
}}"""

        lines_data: list[dict[str, Any]] = []
        memory_note = ""
        suggested_actions: list[str] = []

        try:
            raw_p2 = await self._ollama_chat(
                phase2_system,
                phase2_user,
                temperature=float(settings.get("llm_temperature", 0.78)),
                json_mode=True,
            )
            parsed = _parse_json_safe(raw_p2)
            if parsed and isinstance(parsed.get("lines"), list) and parsed["lines"]:
                lines_data = [l for l in parsed["lines"] if isinstance(l, dict) and (l.get("text") or "").strip()]
                memory_note = str(parsed.get("memory_note") or "").strip()
                suggested_actions = [str(s) for s in (parsed.get("suggested_actions") or [])[:4]]
            elif raw_p2:
                lines_data = [
                    {
                        "speaker_id": "narrator",
                        "speaker_name": "Maître du Jeu",
                        "emotion": "immersif et posé",
                        "text": raw_p2[:600],
                    }
                ]
        except Exception as exc:
            logger.exception("Erreur Phase 2 Ollama: %s", exc)
            lines_data = [
                {
                    "speaker_id": "narrator",
                    "speaker_name": "Maître du Jeu",
                    "emotion": "calme",
                    "text": (
                        f"Impossible de joindre Ollama ({settings.get('llm_model')}). "
                        f"Vérifiez qu'Ollama tourne bien en local. Erreur : {exc}"
                    ),
                }
            ]

        if not lines_data:
            lines_data = [
                {
                    "speaker_id": "narrator",
                    "speaker_name": "Maître du Jeu",
                    "emotion": "calme et attentif",
                    "text": "Un silence lourd s'installe un instant autour de vous. Que décidez-vous de faire ensuite ?",
                }
            ]

        # 5. Sauvegarder les répliques, les diffuser en texte immédiatement, puis générer les voix en cascade
        saved_messages: list[dict[str, Any]] = []
        fresh_loc_id = fresh_snapshot["campaign"].get("current_location_id", loc_id)

        for idx, line in enumerate(lines_data):
            sp_id = str(line.get("speaker_id") or "narrator")
            sp_name = str(line.get("speaker_name") or "Maître du Jeu")
            emotion = str(line.get("emotion") or "expressif et naturel")
            txt = str(line.get("text") or "").strip().strip('"«» ')
            role = "narrator" if sp_id in ("narrator", "mj", "gm", "") else "npc"

            msg = self.db.add_message(
                campaign_id,
                {
                    "role": role,
                    "speaker_id": sp_id,
                    "speaker_name": sp_name,
                    "emotion": emotion,
                    "text": txt,
                    "rolls": rolls if idx == 0 else [],
                    "location_id": fresh_loc_id,
                },
            )
            saved_messages.append(msg)
            await _emit({"type": "message", "message": msg})

        # 6. Synthèse multi-voix en STREAMING PHRASE PAR PHRASE (1re phrase audible immédiatement !)
        if settings.get("tts_enabled", True):
            await _emit({"type": "gm_status", "status": "voicing", "detail": "Synthèse vocale Qwen3-TTS GPU (streaming)..."})
            for msg in saved_messages:
                q_speaker, def_style, fx, ref_audio = self._resolve_voice_for_speaker(
                    campaign_id, msg["speaker_id"], msg["speaker_name"]
                )
                instruct = f"{def_style}. Émotion : {msg['emotion']}." if msg.get("emotion") else def_style
                first_url_saved = False

                async def _on_sentence(chunk_idx: int, sentence_txt: str, tts_res: dict[str, Any]) -> None:
                    nonlocal first_url_saved
                    audio_url = tts_res.get("audio_url", "")
                    if audio_url and not first_url_saved:
                        self.db.update_message_audio(msg["id"], audio_url)
                        msg["audio_url"] = audio_url
                        first_url_saved = True
                    await _emit(
                        {
                            "type": "voice_ready",
                            "message_id": msg["id"],
                            "chunk_index": chunk_idx,
                            "speaker_id": msg["speaker_id"],
                            "speaker_name": msg["speaker_name"],
                            "text": sentence_txt,
                            "audio_url": audio_url,
                            "engine": tts_res.get("engine", "browser"),
                            "voice_speaker": q_speaker,
                            "elapsed_sec": tts_res.get("elapsed_sec", 0.0),
                        }
                    )

                await tts_service.synthesize_streaming(
                    text=msg["text"],
                    speaker=q_speaker,
                    instruct=instruct,
                    fx=fx,
                    ref_audio=ref_audio,
                    on_chunk=_on_sentence,
                )

        # 7. Enregistrer en mémoire vectorielle long terme
        if memory_note:
            await self.memory.remember(
                campaign_id=campaign_id,
                content=memory_note,
                entity_id=fresh_loc_id,
                kind="event",
                importance=4 if (rolls or facts) else 3,
            )

        final_snapshot = self.engine.get_snapshot(campaign_id)
        await _emit(
            {
                "type": "turn_complete",
                "suggested_actions": suggested_actions,
                "state": final_snapshot,
            }
        )
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})

        return {
            "player_message": player_msg,
            "rolls": rolls,
            "facts": facts,
            "messages": saved_messages,
            "suggested_actions": suggested_actions,
            "state": final_snapshot,
        }
