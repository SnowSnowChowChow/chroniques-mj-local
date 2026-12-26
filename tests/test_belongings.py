"""Fiches des PNJ : ce qu'ils portent sert en combat, puis se retrouve sur leur corps, une seule fois."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene  # noqa: E402

from backend import belongings  # noqa: E402
from backend.scenario_compiler import normalize_scenario_pack  # noqa: E402
from backend.world_engine import WorldEngine  # noqa: E402


class GearTests(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()

    def guard(self, **data):
        return self.npc("Sergent Brune", **{
            "role": "Sergent de la garde", "hp": 18, "hp_max": 18, "ac": 14, "attack_bonus": 3, "damage_dice": "1d8", "gold": 8,
            "inventory": belongings.clean([{"name": "Masse d'armes", "damage": "1d8"}, "Corne d'alerte"]), **data})

    def bag(self):
        return [i["name"] for i in self.db.get_player(self.hero["id"])["inventory"]]

    async def test_a_guard_fights_with_what_he_carries(self) -> None:
        guard = self.guard()
        self.dice(13)
        await self.says("J'attaque le sergent Brune.")
        foe = next(c for c in self.combat()["combatants"] if c["id"] == guard["id"])
        self.assertEqual((foe["hp_max"], foe["ac"], foe["damage_dice"], foe["weapon"]), (18, 14, "1d8", "Masse d'armes"))
        me = next(c for c in self.combat()["combatants"] if c["id"] == self.hero["id"])
        self.dice(20)
        _, notes = self.engine._enemy_attack(self.cid, foe, me)
        self.assertIn("avec : masse d'armes", notes[0])

    async def test_a_dead_bystander_is_searched_once(self) -> None:
        self.npc("Odo", hp=1, ac=5, gold=5, inventory=belongings.clean([
            {"name": "Couteau", "damage": "1d4", "stat": "DEX"}, {"name": "Poings", "damage": "1d4", "kind": "natural"}]))
        gold = self.hero["gold"]
        self.dice(15)
        result = await self.says("J'attaque Odo.")
        self.assertEqual(self.db.get_player(self.hero["id"])["gold"], gold)
        self.assertTrue(any("je fouille le corps" in f for f in result["facts"]), result["facts"])
        self.db.update_campaign(self.cid, {"combat": {"active": False}})
        await self.says("Je fouille la pièce.")
        self.assertNotIn("Couteau", self.bag())
        self.assertIn("MORT, son corps est ici", self.prompts[-1])
        await self.says("Je fouille le corps d'Odo.",
                        '[NARRATEUR] Tu prends la bourse et le couteau.\n[STATE] {"player_updates": [{"gold_delta": 50}]}')
        self.assertIn("Couteau", self.bag())
        self.assertNotIn("Poings", self.bag())
        self.assertEqual(self.db.get_player(self.hero["id"])["gold"], gold + 5)
        again = await self.says("Je fouille encore le corps d'Odo.")
        self.assertTrue(any("plus rien" in f for f in again["facts"]))
        self.assertEqual(self.bag().count("Couteau"), 1)

    async def test_one_item_can_be_taken_and_the_living_keep_theirs(self) -> None:
        guard = self.guard()
        await self.says("Je fouille le sergent Brune.")
        self.assertNotIn("Masse d'armes", self.bag())
        self.db.update_npc(guard["id"], {"hp": 0, "is_alive": False})
        await self.says("Je ramasse la corne du sergent.")
        self.assertIn("Corne d'alerte", self.bag())
        self.assertNotIn("Masse d'armes", self.bag())

    def test_players_do_not_see_what_people_carry(self) -> None:
        self.guard()
        seen = WorldEngine.redact_snapshot_for_player(self.engine.get_snapshot(self.cid))
        self.assertEqual([(n["inventory"], n["gold"]) for n in seen["present_npcs"]], [([], 0)])

    def test_pack_format_accepts_names_and_full_sheets(self) -> None:
        pack = normalize_scenario_pack({"title": "Essai", "npcs": [
            {"name": "Odo", "gold": 4, "equipment": ["Corde", {"name": "Dague", "damage": "1d4"}, {"rien": 1}, None]}]})
        odo = next(n for n in pack["npcs"] if n["name"] == "Odo")
        self.assertEqual(([i["name"] for i in odo["equipment"]], odo["equipment"][1]["kind"], odo["gold"]), (["Corde", "Dague"], "weapon", 4))


if __name__ == "__main__":
    unittest.main()
