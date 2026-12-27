"""Tests unitaires du World Engine, du moteur de dés, SQLite et des certificats TLS."""
from __future__ import annotations

import random
import tempfile
from pathlib import Path

from backend.certs import ensure_tls_certificate
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.dice import roll_d20_check, roll_expression, stat_modifier
from backend.world_engine import WorldEngine


def test_dice_engine() -> None:
    rng = random.Random(42)
    r = roll_expression("2d6+3", label="Dégâts", rng=rng)
    assert len(r.rolls) == 2
    assert r.modifier == 3
    assert r.total == sum(r.rolls) + 3

    adv = roll_expression("1d20+2", mode="advantage", dc=12, rng=random.Random(7))
    assert len(adv.rolls) == 2
    assert adv.kept == [max(adv.rolls)]

    chk = roll_d20_check(stat_score=16, proficient=True, level=1, dc=15, rng=random.Random(10))
    assert chk.modifier == stat_modifier(16) + 2  # +3 +2 = +5
    assert chk.success in (True, False)


def test_world_engine_combat_and_mutations() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "test.db")
        engine = WorldEngine(db, rng=random.Random(123))
        camp = seed_default_fantasy_campaign(db, heroes=True)
        cid = camp["id"]

        snap = engine.get_snapshot(cid)
        assert snap["campaign"]["title"] == "Les Cendres de Val-d'Ombre"
        assert len(snap["players"]) == 2
        assert len(snap["npcs"]) >= 5
        assert len(snap["locations"]) == 5

        p1 = snap["players"][0]

        # Test skill check
        roll_d, summary = engine.execute_skill_check(cid, p1["id"], stat="FOR", skill="Athlétisme", dc=12)
        assert "total" in roll_d
        assert p1["name"] in summary

        # Test start combat + attacks until victory
        combat, init_rolls, notes = engine.start_combat(
            cid,
            enemies=[
                {
                    "name": "Gobelin Test",
                    "hp_max": 6,
                    "ac": 8,
                    "attack_bonus": 1,
                    "damage_dice": "1d4",
                    "xp_reward": 200,
                    "gold_reward": 20,
                }
            ],
            reason="Test Embuscade",
        )
        assert combat["active"] is True
        assert len(init_rolls) >= 3

        # Exécuter des attaques jusqu'à la fin du combat (max 15 coups)
        for _ in range(15):
            cur = engine.get_snapshot(cid)["combat"]
            if not cur.get("active"):
                break
            fighter = engine.current_fighter(cid) or p1
            engine.execute_player_combat_action(cid, fighter["id"], action="attack", target_hint="Gobelin Test")

        after = engine.get_snapshot(cid)
        assert after["combat"]["active"] is False

        # Test consommable soin
        db.update_player(p1["id"], {"hp": 10})
        heal_rolls, heal_notes = engine.use_consumable(cid, p1["id"], "potion")
        assert len(heal_rolls) == 1
        assert db.get_player(p1["id"])["hp"] > 10

        # Test mutations GM (relation PNJ + nouveau PNJ + horloge + déplacement)
        _, facts = engine.apply_gm_intents(
            cid,
            p1["id"],
            {
                "npc_updates": [{"npc_id": "npc_bram", "relation_delta": 15, "mood": "Reconnaissant"}],
                "new_npcs": [{"name": "Capitaine Vane", "role": "Garde du rempart", "personality": "Sévère"}],
                "move_to_location": "La Forge des Pierres-Rouges",
                "advance_time": True,
            },
        )
        assert len(facts) >= 3
        bram = db.get_npc("npc_bram")
        assert bram["relation"] == 25
        assert bram["mood"] == "Reconnaissant"
        fresh = engine.get_snapshot(cid)
        assert fresh["current_location"]["name"] == "La Forge des Pierres-Rouges"
        assert any(n["name"] == "Capitaine Vane" for n in fresh["npcs"])


def test_tls_certificate() -> None:
    cert_path, key_path = ensure_tls_certificate("192.168.1.17")
    assert cert_path.exists() and cert_path.stat().st_size > 200
    assert key_path.exists() and key_path.stat().st_size > 200


if __name__ == "__main__":
    test_dice_engine()
    test_world_engine_combat_and_mutations()
    test_tls_certificate()
    print("ALL WORLD ENGINE & TLS TESTS PASSED!")
