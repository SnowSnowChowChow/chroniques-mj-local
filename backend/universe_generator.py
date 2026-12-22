"""Studio Créateur d'Univers Libre via Ollama (Fantasy, Sci-Fi, Cyberpunk, Horreur, etc.)."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from .database import Database
from .llama_service import llama_service
from .scenario_compiler import instantiate_scenario_pack, normalize_scenario_pack
from .story_director import slugify_key
from .world_engine import WorldEngine

logger = logging.getLogger("chroniques.generator")


def _extract_json_block(text: str) -> dict[str, Any] | None:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


async def generate_custom_campaign(
    db: Database,
    engine: WorldEngine,
    title: str,
    genre: str,
    tone: str,
    pitch: str,
    generate_with_ai: bool = True,
) -> dict[str, Any]:
    """Crée une nouvelle campagne complète (avec génération IA structurée par Ollama)."""
    generated: dict[str, Any] | None = None

    if generate_with_ai:
        prompt = f"""Tu es un architecte d'univers de jeu de rôle expert.
Crée un univers jouable en FRANÇAIS au format JSON strict pour une campagne de JDR.

Titre : {title}
Genre : {genre}
Ton : {tone}
Idée / Pitch : {pitch}

Retourne UNIQUEMENT un objet JSON valide respectant exactement cette structure :
{{
  "world_lore": "Paragraphe d'histoire et de contexte du monde (4-6 phrases)",
  "gm_secret_plot": "Trame secrète du Maître du Jeu avec rebondissements et coupables (3-5 phrases)",
  "time_of_day": "Crépuscule",
  "weather": "Description météo / ambiance",
  "locations": [
    {{
      "key": "loc_1",
      "name": "Nom du lieu de départ",
      "description": "Description visuelle riche (2-3 phrases)",
      "atmosphere": "Sons, odeurs, ambiance",
      "danger_level": 1,
      "connects_to": ["loc_2", "loc_3"],
      "discovered": true
    }},
    {{
      "key": "loc_2",
      "name": "Deuxième lieu",
      "description": "...",
      "atmosphere": "...",
      "danger_level": 2,
      "connects_to": ["loc_1", "loc_4"],
      "discovered": true
    }},
    {{
      "key": "loc_3",
      "name": "Troisième lieu",
      "description": "...",
      "atmosphere": "...",
      "danger_level": 2,
      "connects_to": ["loc_1", "loc_4"],
      "discovered": true
    }},
    {{
      "key": "loc_4",
      "name": "Lieu dangereux / clé",
      "description": "...",
      "atmosphere": "...",
      "danger_level": 4,
      "connects_to": ["loc_2", "loc_3"],
      "discovered": false
    }}
  ],
  "npcs": [
    {{
      "name": "Nom du PNJ 1",
      "role": "Rôle précis",
      "location_key": "loc_1",
      "personality": "Traits de caractère et façon de parler",
      "motivations": "Ce qu'il/elle veut",
      "knows": "Ce qu'il/elle sait de façon publique ou partageable",
      "secrets": "Ce qu'il/elle cache",
      "crack_condition": "Condition concrète pour qu'il/elle révèle son secret (preuve, service ou jet DD 12)",
      "relation": 5,
      "mood": "Inquiet",
      "voice_hint": "homme/femme + âge + timbre + style"
    }}
  ],
  "story_nodes": [
    {{
      "node_key": "node_1",
      "title": "Scène d'ouverture",
      "location_key": "loc_1",
      "node_type": "scene",
      "status": "active",
      "summary": "Enjeu concret immédiat",
      "clues": [{{"id": "clue_1", "text": "Premier indice concret", "flag": "piste_1", "skill": "Investigation", "dc": 11}}],
      "required_flags": [],
      "unlock_flags": ["acte_1_ok"],
      "connected_nodes": ["node_2"],
      "gm_notes": "Astuce de mise en scène"
    }},
    {{
      "node_key": "node_2",
      "title": "Confrontation finale",
      "location_key": "loc_4",
      "node_type": "climax",
      "status": "locked",
      "summary": "Dénouement face à la menace principale",
      "clues": [{{"id": "clue_2", "text": "Point faible de la menace", "flag": "menace_vaincue", "skill": "Perception", "dc": 13}}],
      "required_flags": ["piste_1"],
      "unlock_flags": ["menace_vaincue"],
      "connected_nodes": [],
      "encounter": {{"reason": "Affrontement final", "enemies": [{{"name": "Antagoniste", "hp_max": 24, "ac": 14, "attack_bonus": 4, "damage_dice": "1d8+2"}}]}},
      "gm_notes": "Autoriser négociation, ruse ou combat"
    }}
  ],
  "threat_clocks": [
    {{
      "clock_key": "clk_menace",
      "title": "Escalade de la Menace",
      "description": "La faction adverse progresse si les héros tardent ou échouent.",
      "segments_max": 4,
      "hidden": false,
      "advance_on": ["failed_roll", "time_advance", "stagnation"],
      "milestones": [{{"at": 2, "event": "Un signe concret montre que l'ennemi resserre son étau."}}],
      "trigger_event": "La menace frappe directement le groupe !",
      "trigger_flag": "menace_declenchee",
      "stop_flag": "menace_vaincue"
    }}
  ],
  "starting_quest": {{
    "title": "Titre de la quête initiale",
    "description": "Enjeu clair",
    "objectives": ["Objectif 1", "Objectif 2", "Objectif 3"],
    "reward": "Récompense adaptée à l'univers"
  }},
  "intro_narration": "Narration d'ouverture immersive de 3 à 4 phrases au présent.",
  "intro_npc_line": {{
    "npc_name": "Nom du PNJ 1",
    "emotion": "émotion de la réplique",
    "text": "Première réplique parlée par ce PNJ aux joueurs (2 phrases)."
  }}
}}
Génère 4 lieux, 4 PNJ variés (dont au moins 1 dans loc_1), 3 à 4 story_nodes (dont le dernier en climax verrouillé) et 2 threat_clocks."""

        try:
            content = await llama_service.chat(
                system_prompt="Tu réponds uniquement en JSON valide en français, sans texte autour.",
                user_prompt=prompt,
                temperature=0.65,
                max_tokens=2600,
                json_mode=True,
            )
            generated = _extract_json_block(content)
        except Exception as exc:
            logger.warning("Génération IA univers échouée, utilisation du squelette propre: %s", exc)

    # Squelette fallback si Ollama hors ligne ou JSON invalide
    if not generated or not generated.get("locations"):
        generated = {
            "world_lore": pitch,
            "gm_secret_plot": "Une faction secrète tire les ficelles derrière les événements récents.",
            "time_of_day": "Crépuscule",
            "weather": "Atmosphère chargée",
            "locations": [
                {
                    "key": "loc_1",
                    "name": "Le Point de Ralliement",
                    "description": f"Un lieu central emblématique de l'univers {title}, où les voyageurs échangent rumeurs et contrats.",
                    "atmosphere": "Murmures tendus et lumière tamisée.",
                    "danger_level": 1,
                    "connects_to": ["loc_2"],
                    "discovered": True,
                },
                {
                    "key": "loc_2",
                    "name": "La Zone Interdite",
                    "description": "Un secteur redouté où se cachent les réponses au mystère principal.",
                    "atmosphere": "Silence pesant et danger latent.",
                    "danger_level": 3,
                    "connects_to": ["loc_1"],
                    "discovered": True,
                },
            ],
            "npcs": [
                {
                    "name": "Vex le Contact",
                    "role": "Informateur local",
                    "location_key": "loc_1",
                    "personality": "Pragmatique, nerveux et bien renseigné.",
                    "motivations": "Trouver des alliés fiables sans attirer l'attention.",
                    "knows": f"La Zone Interdite recèle l'origine des troubles qui frappent {title}.",
                    "secrets": "Il détient la clé d'accès directe vers le cœur de la Zone Interdite.",
                    "crack_condition": "Gagner sa confiance ou réussir Persuasion / Intuition DD 11.",
                    "relation": 10,
                    "mood": "Pressé",
                    "voice_hint": "homme mûr, voix grave et méfiante",
                }
            ],
            "starting_quest": {
                "title": f"Les Premiers Signes — {title}",
                "description": pitch,
                "objectives": ["Parler aux témoins locaux", "Explorer la piste principale", "Confronter la menace"],
                "reward": "Réputation & équipement rare",
            },
            "intro_narration": f"Bienvenue dans {title}. {pitch} Vous vous retrouvez au cœur de l'action alors que les premiers signes du danger se manifestent.",
            "intro_npc_line": {
                "npc_name": "Vex le Contact",
                "emotion": "pressé et grave",
                "text": "Enfin vous voilà ! Nous n'avons pas beaucoup de temps... vous êtes prêts à entendre la vérité ?",
            },
        }

    # Garantir des nœuds Directeur d'Histoire, une horloge et le format Pack V3 complet
    locs_gen = generated.get("locations") or []
    if not generated.get("story_nodes"):
        nodes_auto: list[dict[str, Any]] = []
        for idx, l in enumerate(locs_gen):
            if not isinstance(l, dict):
                continue
            lkey = l.get("key") or f"loc_{idx + 1}"
            is_last = idx == len(locs_gen) - 1 and len(locs_gen) > 1
            flag_k = slugify_key(f"piste_{idx + 1}")
            nodes_auto.append(
                {
                    "node_key": slugify_key(f"node_{idx + 1}_{l.get('name', 'scene')}"),
                    "title": l.get("name", f"Étape {idx + 1}"),
                    "location_key": lkey,
                    "node_type": "climax" if is_last else "scene",
                    "status": "locked" if is_last else ("active" if idx == 0 else "available"),
                    "summary": l.get("description", pitch)[:240],
                    "clues": [
                        {
                            "id": f"clue_{idx + 1}",
                            "text": f"Indice crucial découvert à {l.get('name', lkey)}",
                            "flag": "univers_resolu" if is_last else flag_k,
                            "skill": "Investigation",
                            "dc": 11 + idx,
                        }
                    ],
                    "required_flags": [slugify_key("piste_1")] if is_last else [],
                    "unlock_flags": ["univers_resolu"] if is_last else [flag_k],
                    "connected_nodes": [],
                    "gm_notes": l.get("atmosphere", ""),
                }
            )
        for idx in range(len(nodes_auto) - 1):
            nodes_auto[idx]["connected_nodes"] = [nodes_auto[idx + 1]["node_key"]]
        generated["story_nodes"] = nodes_auto

    if not generated.get("threat_clocks"):
        generated["threat_clocks"] = [
            {
                "clock_key": "clk_menace_univers",
                "title": "Escalade de la Menace",
                "description": "Les forces adverses avancent leur pion à chaque échec ou perte de temps.",
                "segments_max": 4,
                "hidden": False,
                "advance_on": ["failed_roll", "time_advance", "stagnation"],
                "milestones": [{"at": 2, "event": "La pression monte : des éclaireurs adverses repèrent votre trace."}],
                "trigger_event": "La menace principale passe à l'attaque directe !",
                "trigger_flag": "menace_declenchee",
                "stop_flag": "univers_resolu",
            }
        ]

    for npc in generated.get("npcs") or []:
        if isinstance(npc, dict):
            if not npc.get("knows"):
                npc["knows"] = npc.get("motivations") or f"Connaît les rumeurs locales de {title}."
            if npc.get("secrets") and not npc.get("crack_condition"):
                npc["crack_condition"] = "Gagner sa confiance par un service concret ou réussir Persuasion DD 12."

    quests_list = generated.get("quests") or []
    sq = generated.get("starting_quest")
    if isinstance(sq, dict) and sq.get("title") and not quests_list:
        quests_list = [sq]

    pack = normalize_scenario_pack(
        {
            "pack_id": slugify_key(title),
            "title": title,
            "original_title": title,
            "author": "Studio Univers IA",
            "license": "Création locale",
            "genre": genre,
            "tone": tone,
            "pitch": pitch,
            "world_lore": generated.get("world_lore", pitch),
            "gm_secret_plot": generated.get("gm_secret_plot", ""),
            "time_of_day": generated.get("time_of_day", "Crépuscule"),
            "weather": generated.get("weather", "Atmosphère chargée"),
            "locations": locs_gen,
            "npcs": generated.get("npcs") or [],
            "story_nodes": generated.get("story_nodes") or [],
            "threat_clocks": generated.get("threat_clocks") or [],
            "quests": quests_list,
            "intro_narration": generated.get("intro_narration") or f"L'aventure commence dans {title}.",
            "intro_npc_line": generated.get("intro_npc_line"),
        }
    )
    return instantiate_scenario_pack(db, engine, pack)
