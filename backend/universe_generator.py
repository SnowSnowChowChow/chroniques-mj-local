"""Studio Créateur d'Univers Libre via Ollama (Fantasy, Sci-Fi, Cyberpunk, Horreur, etc.)."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .config import settings
from .database import Database, new_id
from .world_engine import AVATAR_PALETTE, WorldEngine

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
      "secrets": "Ce qu'il/elle cache",
      "relation": 5,
      "mood": "Inquiet",
      "voice_hint": "homme/femme + âge + timbre + style"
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
Génère 4 lieux et 4 PNJ variés (dont 2 dans loc_1)."""

        url = f"{settings.get('ollama_url').rstrip('/')}/api/chat"
        model = settings.get("llm_model", "gemma4:e4b-it-q4_K_M")
        is_reasoning = any(k in model.lower() for k in ("gemma4", "qwen3", "qwen4", "deepseek-r1"))
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "options": {"temperature": 0.8, "num_ctx": 8192, "num_predict": 1800},
            "messages": [
                {"role": "system", "content": "Tu réponds uniquement en JSON valide en français, sans texte autour."},
                {"role": "user", "content": prompt},
            ],
        }
        if is_reasoning:
            payload["think"] = False
        else:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 400 and "think" in payload:
                    payload.pop("think", None)
                    payload["format"] = "json"
                    resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    content = (resp.json().get("message") or {}).get("content", "")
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
                    "secrets": "Il détient un indice capital sur la menace principale.",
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

    camp_id = new_id("camp")
    # Créer la campagne
    is_scifi = any(w in genre.lower() for w in ("sci-fi", "science", "cyber", "space", "futur"))
    camp = db.create_campaign(
        {
            "id": camp_id,
            "title": title,
            "genre": genre,
            "tone": tone,
            "pitch": pitch,
            "world_lore": generated.get("world_lore", pitch),
            "gm_secret_plot": generated.get("gm_secret_plot", ""),
            "time_of_day": generated.get("time_of_day", "Crépuscule"),
            "weather": generated.get("weather", "Clair"),
            "narrator_voice": {
                "speaker": "Ryan",
                "style": f"Voix cinématique et immersive de Maître du Jeu pour un univers {genre}, diction claire en français.",
                "fx": "narrator",
            },
        }
    )

    # Mapper les clés de lieux -> IDs réels
    raw_locs = generated.get("locations") or []
    key_to_id: dict[str, str] = {}
    for i, loc in enumerate(raw_locs):
        k = loc.get("key") or f"loc_{i+1}"
        key_to_id[k] = new_id("loc")

    first_loc_id = ""
    for i, loc in enumerate(raw_locs):
        k = loc.get("key") or f"loc_{i+1}"
        lid = key_to_id[k]
        if not first_loc_id:
            first_loc_id = lid
        conns = [key_to_id[c] for c in (loc.get("connects_to") or []) if c in key_to_id]
        db.upsert_location(
            camp_id,
            {
                "id": lid,
                "name": loc.get("name", f"Lieu {i+1}"),
                "description": loc.get("description", ""),
                "atmosphere": loc.get("atmosphere", ""),
                "danger_level": int(loc.get("danger_level", 1)),
                "connections": conns,
                "discovered": bool(loc.get("discovered", i < 3)),
            },
        )

    db.update_campaign(camp_id, {"current_location_id": first_loc_id})

    # Créer les PNJ avec voix uniques assignées
    npc_name_to_id: dict[str, str] = {}
    for i, npc in enumerate(generated.get("npcs") or []):
        lkey = npc.get("location_key", "loc_1")
        lid = key_to_id.get(lkey, first_loc_id)
        hint = f"{npc.get('name', '')} {npc.get('role', '')} {npc.get('voice_hint', '')} {npc.get('personality', '')}"
        if is_scifi and any(w in hint.lower() for w in ("ia", "robot", "android", "drone", "radio")):
            hint += " radio"
        sp, style, fx = engine.pick_voice_for_npc(camp_id, hint)
        created = db.upsert_npc(
            camp_id,
            {
                "name": npc.get("name", f"PNJ {i+1}"),
                "role": npc.get("role", "Personnage"),
                "location_id": lid,
                "personality": npc.get("personality", ""),
                "motivations": npc.get("motivations", ""),
                "secrets": npc.get("secrets", ""),
                "relation": int(npc.get("relation", 0)),
                "mood": npc.get("mood", "Neutre"),
                "met_by_party": lid == first_loc_id,
                "voice_speaker": sp,
                "voice_style": npc.get("voice_hint") or style,
                "voice_fx": fx,
                "avatar_color": AVATAR_PALETTE[i % len(AVATAR_PALETTE)],
            },
        )
        npc_name_to_id[created["name"].lower()] = created["id"]

    # Quête initiale
    sq = generated.get("starting_quest")
    if isinstance(sq, dict) and sq.get("title"):
        db.upsert_quest(
            camp_id,
            {
                "title": sq["title"],
                "description": sq.get("description", ""),
                "status": "active",
                "objectives": sq.get("objectives", []),
                "reward": sq.get("reward", ""),
            },
        )

    # Scène d'introduction
    intro_narr = generated.get("intro_narration") or f"L'aventure commence dans {title}."
    db.add_message(
        camp_id,
        {
            "role": "narrator",
            "speaker_id": "narrator",
            "speaker_name": "Maître du Jeu",
            "emotion": "immersif et cinématique",
            "text": intro_narr,
            "location_id": first_loc_id,
        },
    )

    intro_npc = generated.get("intro_npc_line")
    if isinstance(intro_npc, dict) and intro_npc.get("text"):
        nname = intro_npc.get("npc_name", "")
        nid = npc_name_to_id.get(nname.lower(), "")
        if not nid and npc_name_to_id:
            nid = next(iter(npc_name_to_id.values()))
        npc_obj = db.get_npc(nid) if nid else None
        db.add_message(
            camp_id,
            {
                "role": "npc",
                "speaker_id": npc_obj["id"] if npc_obj else "narrator",
                "speaker_name": npc_obj["name"] if npc_obj else (nname or "Maître du Jeu"),
                "emotion": intro_npc.get("emotion", "expressif"),
                "text": intro_npc["text"],
                "location_id": first_loc_id,
            },
        )

    return engine.get_snapshot(camp_id)
