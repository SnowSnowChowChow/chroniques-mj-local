"""Une vraie partie demarre sans heros. Les essais ont besoin de deux aventuriers deja en scene."""
from __future__ import annotations

from typing import Any

from backend.database import Database, new_id
from backend.default_campaign import PLAYER_TEMPLATES
from backend.scenario_compiler import instantiate_scenario_pack
from backend.world_engine import WorldEngine


def add_two(db: Database, campaign_id: str) -> None:
    for tpl in PLAYER_TEMPLATES[:2]:
        db.create_player(campaign_id, {**tpl, "id": new_id("pj")})


def start(db: Database, engine: WorldEngine, pack: dict[str, Any]) -> dict[str, Any]:
    cid = instantiate_scenario_pack(db, engine, pack)["campaign"]["id"]
    add_two(db, cid)
    return engine.get_snapshot(cid)
