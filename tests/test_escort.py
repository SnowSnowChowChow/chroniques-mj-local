"""Se faire guider : celui qui sait emmène le groupe et arrive avec lui, celui qui ne peut pas le dit et ne disparaît pas."""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene as _Scene  # noqa: E402

from backend import escort  # noqa: E402


class EscortTests(_Scene):
    def setUp(self) -> None:
        super().setUp()
        self.bar = self.db.upsert_location(self.cid, {"name": "Le Corbeau", "description": "Un bar.", "danger_level": 2,
                                                      "connections": [self.here], "discovered": False})
        here = self.db.get_location(self.here)
        self.db.upsert_location(self.cid, {**here, "connections": [*(here.get("connections") or []), self.bar["id"]]})
        nodes = self.db.list_story_nodes(self.cid)
        for n in nodes:
            self.db.update_story_node(n["id"], {"node_type": "clue"})
        self.guide = next(n for n in self.db.list_npcs(self.cid) if n["is_alive"])
        for n in self.db.list_npcs(self.cid):
            if n["id"] != self.guide["id"]:
                self.db.update_npc(n["id"], {"location_id": "ailleurs"})
        self.db.update_npc(self.guide["id"], {"location_id": self.here, "relation": 5, "met_by_party": True})
        self.name = self.guide["name"]
        self.db.upsert_story_node(self.cid, {"node_key": "n_bar", "title": "Le bar", "location_id": self.bar["id"], "node_type": "revelation",
                                             "status": "locked", "required_flags": ["plan_bar"]})
        self.source = self.db.upsert_story_node(self.cid, {
            "node_key": "n_plan", "title": "Le plan", "location_id": self.here, "node_type": "revelation", "status": "active",
            "clues": [{"id": "c_plan", "text": f"{self.name} explique par où entrer", "flag": "plan_bar", "skill": "Persuasion", "dc": 12}]})
        meta = copy.deepcopy(self.db.get_campaign(self.cid)["director_meta"] or {})
        self.db.update_campaign(self.cid, {"director_meta": {**meta, "gated": True}})

    def where(self) -> tuple[str, str]:
        return self.db.get_campaign(self.cid)["current_location_id"], self.db.get_npc(self.guide["id"])["location_id"]

    def ask(self, text: str):
        snap = self.engine.get_snapshot(self.cid)
        return escort.wanted(self.engine, snap, text, next((n for n in snap["present_npcs"] if n["id"] == self.guide["id"]), None))

    def test_what_counts_as_asking_for_a_guide(self) -> None:
        for yes in ("Ok, emmène-nous au Corbeau, on te suit.", f"Nous allons au Corbeau en suivant {self.name}.", "Tu peux nous guider au Corbeau ?",
                    f"Je prends {self.name} en filature pour le suivre jusqu'au Corbeau.", "On te suit au Corbeau."):
            self.assertTrue(self.ask(yes) and self.ask(yes).place, yes)
        for no in ("Je suis fatigué.", "Tu connais le Corbeau ?", "Je ne te suis pas au Corbeau.", "Bonjour."):
            self.assertIsNone(self.ask(no), no)

    async def test_the_guide_opens_the_way_and_arrives_with_the_group(self) -> None:
        self.assertTrue(self.engine.director.is_sealed(self.cid, self.db.get_location(self.bar["id"])))
        bar = next(n for n in self.db.list_story_nodes(self.cid) if n["node_key"] == "n_bar")
        self.db.update_story_node(bar["id"], {"clues": [{"id": "c_cave", "text": "Une trappe mène à la cave", "flag": "cave"}]})
        await self.says("Ok, emmène-nous au Corbeau, on te suit.", '[NARRATEUR] Vous arrivez. [STATE]{"clues_found": ["c_cave"]}[/STATE]',
                        target_id=self.guide["id"])
        self.assertNotIn("cave", {f["flag_key"] for f in self.db.list_story_flags(self.cid)})
        self.assertEqual(self.where(), (self.bar["id"], self.bar["id"]))
        self.assertIn("ENCORE LÀ", self.prompts[0])
        self.db.update_campaign(self.cid, {"current_location_id": self.here})
        self.db.update_npc(self.guide["id"], {"location_id": self.bar["id"]})
        escort.settle(self.engine, self.cid)
        self.assertEqual(self.where(), (self.here, self.here))

    async def test_who_cannot_guide_says_so_and_stays(self) -> None:
        self.db.update_story_node(self.source["id"], {"clues": [
            {"id": "c_plan", "text": "Un vieux plan traîne sous la table", "flag": "plan_bar", "skill": "Investigation", "dc": 12}]})
        await self.says(f"Je prends {self.name} en filature pour le suivre jusqu'au Corbeau.")
        self.assertEqual(self.where(), (self.here, self.here))
        self.assertIn("RESTE ICI", self.prompts[0])

    async def test_asking_the_way_gets_an_offer_not_a_departure(self) -> None:
        npc = self.db.get_npc(self.guide["id"])
        found = escort.asked_way(self.engine, self.engine.get_snapshot(self.cid), "Toi là, comment on va au Corbeau ?", npc)
        self.assertIn("propose", escort.order(found))
        self.assertIsNone(escort.asked_way(self.engine, self.engine.get_snapshot(self.cid), "Tu bois quoi au Corbeau ?", npc))
        escort.settle(self.engine, self.cid, found)
        self.assertEqual(self.where(), (self.here, self.here))

    def test_nobody_replaces_the_absent_one_we_wanted_to_follow(self) -> None:
        absent = next(n for n in self.db.list_npcs(self.cid) if n["id"] != self.guide["id"])
        self.assertIsNone(self.ask(f"Je prends {absent['name']} en filature jusqu'au Corbeau."))

    async def test_an_offended_guide_refuses(self) -> None:
        self.db.update_npc(self.guide["id"], {"relation": -20})
        self.db.set_story_flag(self.cid, "plan_bar")
        self.db.update_location(self.bar["id"], {"discovered": True}) if hasattr(self.db, "update_location") else None
        await self.says("Emmène-nous au Corbeau, on te suit.", '[NARRATEUR] Il refuse. [STATE]{"move_to_location": "' + self.bar["id"] + '"}[/STATE]')
        self.assertEqual(self.where(), (self.here, self.here))
        self.assertIn("confiance", self.ask("Emmène-nous au Corbeau.").refusal)


del _Scene

if __name__ == "__main__":
    unittest.main()
