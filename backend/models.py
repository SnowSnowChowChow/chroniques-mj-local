"""Modèles Pydantic pour les API REST et WebSockets de Chroniques."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


Gender = Literal["", "homme", "femme"]


class CreatePlayerRequest(BaseModel):
    """Avec `class_id` et `species_id`, la fiche suit les règles de srd.py. Sans eux, création libre d'origine."""

    name: str = Field(..., min_length=1, max_length=60)
    archetype: str = "Aventurier"
    race: str = "Humain"
    backstory: str = ""
    avatar_color: str = "#d4a853"
    stats: dict[str, int] | None = None
    proficient_skills: list[str] | None = None
    hp_max: int | None = None
    ac: int | None = None
    gold: int | None = None
    inventory: list[dict[str, Any]] | None = None
    template_id: str | None = None
    weapon_name: str = Field(default="", max_length=40)
    weapon_stat: Literal["FOR", "DEX", "INT"] = "FOR"
    look: str = Field(default="", max_length=500)
    gender: Gender = ""
    class_id: str = ""
    species_id: str = ""
    kit: str = ""
    base: dict[str, int] | None = None
    bonus: dict[str, int] | None = None
    cantrips: list[str] | None = None
    spells: list[str] | None = None


class ReadyHeroRequest(BaseModel):
    name: str = Field(default="", max_length=60)


class SheetRequest(BaseModel):
    """Ce qu'un joueur peut changer seul : l'identité de son héros, jamais ses chiffres."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    archetype: str | None = Field(default=None, min_length=1, max_length=60)
    race: str | None = Field(default=None, min_length=1, max_length=60)
    backstory: str | None = Field(default=None, max_length=2000)
    avatar_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    look: str | None = Field(default=None, max_length=500)
    gender: Gender | None = None


class ItemRequest(BaseModel):
    item: str = Field(..., min_length=1, max_length=120)
    action: Literal["equip", "drop", "give"]
    target_id: str = ""


class UpdatePlayerRequest(BaseModel):
    name: str | None = None
    hp: int | None = None
    hp_max: int | None = None
    ac: int | None = None
    gold: int | None = None
    xp: int | None = None
    conditions: list[str] | None = None
    backstory: str | None = None


class CreateCampaignRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=100)
    genre: str = "Fantasy Médiévale"
    tone: str = "Sombre, immersif et héroïque"
    pitch: str = Field(..., min_length=10, max_length=4000)
    starting_players_count: int = 2
    generate_with_ai: bool = True


class PlayerActionRequest(BaseModel):
    player_id: str | None = None
    player_name: str = "Joueur"
    text: str = Field(..., min_length=1, max_length=2000, pattern=r"\S")
    action_type: Literal["narrative", "combat_attack", "combat_item", "combat_defend", "combat_flee", "cast", "ooc"] = "narrative"
    target_id: str | None = None
    item_name: str | None = None


class TalkRequest(BaseModel):
    player_id: str | None = None
    npc_id: str = ""  # Vide : ne parler à personne en particulier.


class ManualRollRequest(BaseModel):
    player_id: str | None = None
    player_name: str = "Joueur"
    expression: str = "1d20"
    label: str = "Jet libre"
    mode: Literal["normal", "advantage", "disadvantage"] = "normal"
    dc: int | None = None


class MoveLocationRequest(BaseModel):
    location_id: str
    elapsed_minutes: int = Field(default=0, ge=0, le=720)


class RestRequest(BaseModel):
    kind: Literal["short", "long"] = "short"


class UpdateNpcVoiceRequest(BaseModel):
    voice_speaker: str
    voice_style: str = ""
    voice_fx: str = "none"


class VoicePreviewRequest(BaseModel):
    speaker: str = "Ryan"
    style: str = "Ton grave, posé et cinématique"
    fx: str = "none"
    text: str = "Les torches vacillent tandis que la porte ancienne s'ouvre lentement devant vous."


class SettingsPatchRequest(BaseModel):
    llama_model_path: str | None = None
    llama_fit_target_mb: int | None = None
    embed_model: str | None = None
    llm_temperature: float | None = None
    llm_think_tokens: int | None = Field(default=None, ge=0, le=2000)
    gm_understand: bool | None = None
    severity: str | None = Field(default=None, pattern="^(douce|normale|dure)$")
    tts_engine: str | None = None
    tts_enabled: bool | None = None
    stt_model: str | None = None
    stt_device: str | None = None
    audio_broadcast_mode: str | None = None
    lan_enabled: bool | None = None


class TickClockRequest(BaseModel):
    delta: int = 1
    reason: str = ""


class SetStoryFlagRequest(BaseModel):
    flag_key: str = Field(..., min_length=1, max_length=80)
    label: str = ""


class FighterMove(BaseModel):
    player_id: str
    x: int
    y: int
