"""Les personnages rencontrés : qui a une fiche, et rien de ce que les joueurs ignorent."""
from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path

from backend import visible
from backend.config import DATA_DIR
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.world_engine import WorldEngine

HIDDEN = {"role": "Voleur de reliques", "personality": "Ment sans arrêt.", "motivations": "Fuir avec la relique.",
          "knows": "La relique est sous le puits.", "secrets": "Il a la relique.", "crack_condition": "Persuasion DD 12", "mood": "Sournois"}


class EncountersTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Database(root / "partie.db")
        self.engine = WorldEngine(self.db, rng=random.Random(4))
        self.cid = seed_default_fantasy_campaign(self.db, heroes=True)["id"]
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM messages")
            conn.execute("DELETE FROM npcs")
        self.here, self.away = [l["id"] for l in self.db.list_locations(self.cid)][:2]
        self.db.update_campaign(self.cid, {"current_location_id": self.here})
        self.thief = self.npc("Aldo", public_role="Colporteur", role_reveal="aldo_demasque", relation=-40,
                              public_look="Petit homme au grand sac.", **HIDDEN)

    def npc(self, name: str, **more) -> str:
        return self.db.upsert_npc(self.cid, {"name": name, "role": "Meunière", "location_id": self.here, "met_by_party": True, **more})["id"]

    def says(self, npc_id: str, at: str = "") -> None:
        self.db.add_message(self.cid, {"role": "npc", "speaker_id": npc_id, "text": "Bonjour.", "location_id": at or self.here})

    def tell(self, text: str, role: str = "narrator") -> None:
        self.db.add_message(self.cid, {"role": role, "speaker_id": role, "text": text, "location_id": self.here})

    def cards(self) -> dict[str, dict]:
        snap = WorldEngine.redact_snapshot_for_player(self.engine.get_snapshot(self.cid))
        return {c["name"]: c for c in snap["encounters"]}

    def test_sharing_a_room_is_not_a_meeting(self) -> None:
        self.assertEqual(self.cards(), {})
        self.tell("On cherche Aldo.", "player")
        self.assertEqual(self.cards(), {})
        self.tell("Aldo vous salue de la main.")
        self.assertEqual(set(self.cards()), {"Aldo"})

    def test_someone_only_mentioned_has_no_card(self) -> None:
        self.npc("Berthe", met_by_party=False, location_id=self.away)
        self.tell("Allez voir Berthe au moulin.")
        self.assertEqual(self.cards(), {})

    def test_nothing_hidden_gets_out(self) -> None:
        self.says(self.thief)
        card = self.cards()["Aldo"]
        self.assertEqual((card["title"], card["look"], card["attitude"]), ("Colporteur", "Petit homme au grand sac.", "Neutre"))
        shown = json.dumps(card, ensure_ascii=False)
        for value in HIDDEN.values():
            self.assertNotIn(value, shown)

    def test_the_card_follows_what_the_table_learns(self) -> None:
        self.says(self.thief)
        self.db.set_story_flag(self.cid, "aldo_demasque")
        card = self.cards()["Aldo"]
        self.assertEqual((card["title"], card["attitude"]), ("Voleur de reliques", "Hostile"))

    def test_where_he_went_stays_unknown(self) -> None:
        self.says(self.thief)
        self.db.update_npc(self.thief, {"location_id": self.away})
        card = self.cards()["Aldo"]
        self.assertFalse(card["here"])
        self.assertEqual(card["place"], self.db.get_location(self.here)["name"])

    def test_a_revealing_description_is_replaced(self) -> None:
        self.says(self.npc("Berthe", public_look="Meunière, en réalité un vampire."))
        look = self.cards()["Berthe"]["look"]
        self.assertTrue(look)
        self.assertNotIn("vampire", look)

    def test_undo_removes_the_card(self) -> None:
        self.db.push_undo(self.cid, "essai")
        self.says(self.thief)
        self.assertEqual(len(self.cards()), 1)
        self.db.pop_undo(self.cid)
        self.assertEqual(self.cards(), {})

    def test_a_copied_game_keeps_the_masks(self) -> None:
        self.says(self.thief)
        twin = next(n for n in self.db.list_npcs(self.db.duplicate_campaign(self.cid)) if n["name"] == "Aldo")
        self.assertEqual((twin["public_role"], twin["role_reveal"], twin["public_look"]),
                         ("Colporteur", "aldo_demasque", "Petit homme au grand sac."))

    def test_installed_descriptions_reveal_nothing(self) -> None:
        for file in (DATA_DIR / "scenarios").glob("*.json"):
            pack = json.loads(file.read_text(encoding="utf-8"))
            for n in (pack.get("npcs") or []) if isinstance(pack, dict) else []:
                self.assertFalse(visible.spoils(n.get("public_look", "")), f"{file.name}, personnage {n.get('key')}")


if __name__ == "__main__":
    unittest.main()
