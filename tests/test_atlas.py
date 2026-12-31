"""La carte se découvre : visites, lieux cités, et rien de ce que les joueurs ignorent."""
from __future__ import annotations

import json
import random
import tempfile
import unittest
from itertools import combinations
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import access, atlas, guide, main, party, rooms, tv
from backend.config import DATA_DIR
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.world_engine import WorldEngine

PLACES = [  # nom, connu de tous, sorties
    ("L'Auberge du Cerf", True, (1,)), ("Le Marché", True, (0, 2)), ("La Vieille Tour", False, (1, 3)),
    ("L'Autel", False, (2,)), ("Le Bois des Corbeaux", False, ()),
]


class AtlasTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Database(root / "partie.db")
        self.engine = WorldEngine(self.db, rng=random.Random(4))
        self.cid = seed_default_fantasy_campaign(self.db, heroes=True)["id"]
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM messages")
            conn.execute("DELETE FROM locations")
        self.ids = [f"lieu_{i}" for i in range(len(PLACES))]
        for i, (name, known, ways) in enumerate(PLACES):
            self.db.upsert_location(self.cid, {"id": self.ids[i], "name": name, "discovered": known, "connections": [self.ids[w] for w in ways]})
        self.go(0)

    def go(self, i: int) -> None:
        self.db.update_campaign(self.cid, {"current_location_id": self.ids[i]})

    def say(self, text: str, role: str = "narrator", at: int = 0) -> None:
        self.db.add_message(self.cid, {"role": role, "text": text, "location_id": self.ids[at]})

    def map(self) -> dict[str, str]:
        snap = WorldEngine.redact_snapshot_for_player(self.engine.get_snapshot(self.cid))
        return {p["name"]: p["state"] for p in snap["atlas"]["places"]}

    def test_it_opens_as_the_party_moves(self) -> None:
        self.assertEqual(self.map(), {"L'Auberge du Cerf": "here"})
        self.say("Allez donc au marché.", "npc")
        self.assertEqual(self.map(), {"L'Auberge du Cerf": "here", "Le Marché": "known"})
        self.say("Vous arrivez.", at=1)
        self.go(1)
        self.assertEqual(self.map(), {"L'Auberge du Cerf": "visited", "Le Marché": "here"})
        self.say("Au bout de la rue se dresse la vieille tour.", at=1)
        self.assertEqual(self.map()["La Vieille Tour"], "known")

    def test_an_exit_nobody_named_stays_unknown_everywhere(self) -> None:
        snap = self.engine.get_snapshot(self.cid)
        phone = {k: v for k, v in WorldEngine.redact_snapshot_for_player(snap).items() if k in ("locations", "current_location", "atlas", "guide")}
        for screen in (phone, tv.view_of(snap)):
            self.assertNotIn("Marché", json.dumps(screen, ensure_ascii=False))
            self.assertNotIn(self.ids[1], json.dumps(screen))
        self.assertEqual((snap["guide"]["ways"], snap["guide"]["more"]), ([], True))
        # Le groupe demande où aller : le MJ montre les passages, la carte peut les nommer.
        exits = party.crossroads(self.engine, snap, "On veut changer de lieu.")
        self.assertEqual([l["name"] for l in exits], ["Le Marché"])
        party.show_ways(self.db, self.cid, self.ids[0], exits)
        snap = self.engine.get_snapshot(self.cid)
        self.assertEqual(([w["name"] for w in snap["guide"]["ways"]], snap["guide"]["more"]), (["Le Marché"], False))
        self.assertEqual(self.map()["Le Marché"], "known")

    def test_asking_the_gm_names_the_exits_without_a_turn(self) -> None:
        for name, value in {"db": self.db, "engine": self.engine}.items():
            self.enterContext(patch.object(main, name, value))
            self.enterContext(patch.object(main.gm, name, value))
        self.enterContext(patch.object(main.gm, "_speak_narrator_card", AsyncMock(return_value="")))
        self.enterContext(patch.object(access, "table_key", lambda: "cle-de-test-suffisante"))
        phone = TestClient(main.app, base_url="https://192.168.1.10:8443", client=("192.168.1.50", 5000))
        phone.get("/?key=cle-de-test-suffisante")
        before = self.db.count_messages(self.cid)
        self.assertEqual(phone.post(f"/api/campaigns/{self.cid}/ways").json()["text"], "D'ici, vous pouvez aller : Le Marché.")
        self.assertEqual(self.map()["Le Marché"], "known")
        self.assertEqual(self.db.count_messages(self.cid), before)
        self.db.update_campaign(self.cid, {"combat": {"active": True, "combatants": []}})
        self.assertEqual(phone.post(f"/api/campaigns/{self.cid}/ways").status_code, 409)
        self.assertEqual(guide.directions([{"name": n} for n in ("La Cave", "Le Dortoir", "L'Écurie")]), "D'ici, vous pouvez aller : La Cave, Le Dortoir ou L'Écurie.")

    def test_the_goal_on_screen_names_its_place(self) -> None:
        self.db.update_campaign(self.cid, {"director_meta": {"goals": [{"flag": "a", "text": "Fouiller la vieille tour"}, {"flag": "b", "text": "Quitter L'Autel"}]}})
        self.assertEqual(set(self.map()), {"L'Auberge du Cerf", "La Vieille Tour"})
        self.engine.director.set_flag(self.cid, "a")
        self.assertEqual(set(self.map()), {"L'Auberge du Cerf", "La Vieille Tour", "L'Autel"})

    def test_a_place_someone_names_appears_without_a_road(self) -> None:
        self.say("Méfiez-vous du bois des corbeaux.", "npc")
        self.assertEqual(self.map()["Le Bois des Corbeaux"], "known")
        self.assertEqual(self.engine.get_snapshot(self.cid)["atlas"]["links"], [])

    def test_a_hidden_place_is_not_guessed(self) -> None:
        self.say("Un autel brisé, une tour au loin, des corbeaux dans le bois.")
        self.say("On cherche le bois des corbeaux et l'autel ?", "player")
        self.assertEqual(set(self.map()), {"L'Auberge du Cerf"})
        self.say("Personne n'approche de l'autel.", "npc")  # Un autel quelconque, vu d'ici.
        self.assertNotIn("L'Autel", self.map())
        self.say("Un gémissement monte de l'autel.", at=2)  # La pièce d'à côté : c'est bien celui-là.
        self.assertIn("L'Autel", self.map())

    def test_a_hyphen_does_not_make_a_name_rare(self) -> None:
        self.db.upsert_location(self.cid, {"id": "lieu_x", "name": "Le Sous-sol", "discovered": False, "connections": []})
        self.say("Le pick-up sort du sous-sol de la tour.")
        self.assertNotIn("Le Sous-sol", self.map())

    def test_a_proper_name_is_known_from_afar(self) -> None:
        self.say("Portez ceci à L'Autel.", "npc")
        self.assertIn("L'Autel", self.map())

    def test_a_common_word_followed_by_another_owner_is_someone_elses(self) -> None:
        self.db.upsert_location(self.cid, {"id": "lieu_x", "name": "L'Appartement de Naora", "discovered": True, "connections": []})
        self.say("L'appartement de Yuki est petit.")
        self.assertNotIn("L'Appartement de Naora", self.map())

    def test_a_sealed_way_leaves_no_trace(self) -> None:
        self.go(1)
        self.say("Derrière la grille, la vieille tour.", at=1)
        with patch.object(self.engine.director, "is_sealed", lambda _cid, l: l["id"] == self.ids[2]):
            shown = json.dumps(self.engine.get_snapshot(self.cid)["atlas"])
        self.assertNotIn("Tour", shown)
        self.assertNotIn(self.ids[2], shown)

    def test_undo_closes_the_map_again(self) -> None:
        before = self.map()
        self.db.push_undo(self.cid, "essai")
        atlas.note(self.db, self.cid, self.ids[1])
        self.say("Allez au bois des corbeaux.", "npc", at=1)
        self.go(1)
        self.assertEqual(set(self.map()), {"Le Marché", "Le Bois des Corbeaux"})
        self.db.pop_undo(self.cid)
        self.assertEqual(self.map(), before)

    def test_a_room_joins_the_map_and_nothing_else_moves(self) -> None:
        def spots() -> dict[str, tuple[int, int]]:
            return {p["id"]: (p["x"], p["y"]) for p in self.engine.get_snapshot(self.cid)["atlas"]["places"]}
        before = spots()
        rooms.enter(self.engine, self.cid, rooms.Aside("La cave"))
        after = spots()
        self.assertEqual(before, {k: v for k, v in after.items() if k in before})
        self.assertEqual(self.map()["La cave"], "here")
        room = next(p for p in self.engine.get_snapshot(self.cid)["atlas"]["places"] if p["name"] == "La cave")
        self.assertTrue(room["room"])

    def test_every_installed_scenario_is_readable(self) -> None:
        packs = [json.loads(f.read_text(encoding="utf-8")) for f in (DATA_DIR / "scenarios").glob("*.json")]
        maps = [p["locations"] for p in packs if isinstance(p, dict) and p.get("locations")]
        maps.append([{"key": i, "connects_to": w} for i, (_, _, w) in enumerate(PLACES)])
        for places in maps:
            ids = tuple(str(l["key"]) for l in places)
            pairs = frozenset(tuple(sorted((str(l["key"]), str(o)))) for l in places for o in l.get("connects_to") or [] if str(o) in ids and o != l["key"])
            at = atlas.layout(ids, pairs)
            roads = [(at[a], at[b]) for a, b in pairs]
            self.assertEqual(len(set(at.values())), len(ids))
            self.assertFalse([1 for a, b in roads for c in at.values() if atlas.over(a, b, c)])
            self.assertLessEqual(sum(atlas.crosses(*r, *s) for r, s in combinations(roads, 2)), 1)
            # Trois pièces ouvertes en cours de partie ne déplacent rien.
            grown = atlas.layout((*ids, "p1", "p2", "p3"), pairs | {(ids[0], "p1"), (ids[0], "p2"), (ids[-1], "p3")}, frozenset({"p1", "p2", "p3"}))
            self.assertEqual(at, {i: grown[i] for i in ids})

    def test_the_tv_gets_it_on_demand_and_in_small_pictures(self) -> None:
        for name, value in {"db": self.db, "engine": self.engine}.items():
            self.enterContext(patch.object(main, name, value))
        media = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (media / "decors").mkdir()
        from PIL import Image
        Image.new("RGB", (1600, 900), "#345").save(media / "decors" / "L'Auberge du Cerf.jpg")
        self.enterContext(patch.object(tv, "MEDIA_DIR", media))
        self.enterContext(patch.object(tv.screens, "campaign_id", self.cid))
        self.enterContext(patch.object(access, "table_key", lambda: "cle-de-test-suffisante"))
        self.say("Allez au marché.", "npc")
        places = {p["name"]: p for p in tv.view_of(self.engine.get_snapshot(self.cid))["atlas"]["places"]}
        self.assertEqual(places["Le Marché"]["image"], "")  # Pas encore de visage : personne n'y est allé.
        pc = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 5000))
        small = pc.get(places["L'Auberge du Cerf"]["image"] + "&mini=1")
        self.assertEqual((small.status_code, small.headers["content-type"]), (200, "image/jpeg"))
        self.assertLess(len(small.content), 30000)
        phone = TestClient(main.app, base_url="https://192.168.1.10:8443", client=("192.168.1.50", 5000))
        show = f"/api/campaigns/{self.cid}/atlas/show"
        self.assertEqual(phone.post(show).status_code, 401)
        phone.get("/?key=cle-de-test-suffisante")
        sent: list[dict] = []
        with patch.object(tv.screens, "send", sent.append):
            self.assertEqual(phone.post(show).json(), {"shown": False})
            with patch.object(tv.screens, "queues", {object(): None}):
                self.assertEqual(phone.post(show).json(), {"shown": True})
        self.assertEqual(sent, [{"type": "atlas"}])


if __name__ == "__main__":
    unittest.main()
