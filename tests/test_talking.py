"""Plusieurs personnes dans la pièce : chaque héros parle à une seule, et l'échange reste avec elle."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import test_understand  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from backend import access, attempts, brevity, main, npc_dialogue, recall, souls, talking, topics  # noqa: E402


act = test_understand.act


class TalkingTests(unittest.TestCase):
    def setUp(self) -> None:
        test_understand.Table.setUp(self)
        self.other = self.db.create_player(self.cid, {"name": "Brac", "race": "Nain", "archetype": "Clerc"})
        self.snap = self.engine.get_snapshot(self.cid)

    tearDown, meaning = test_understand.Table.tearDown, test_understand.Table.meaning

    def hold(self, hero, npc, chosen=False) -> None:
        talking.hold(self.db, self.cid, hero["id"], npc["id"] if npc else "", chosen)
        self.snap = self.engine.get_snapshot(self.cid)

    def to(self, text, who):
        return (self.meaning(text, act("parler", who)).to or {}).get("name")

    def test_the_talk_stays_with_the_same_person(self) -> None:
        self.hold(self.hero, self.marthe)
        self.assertEqual(self.to("Et toi, tu dormais où ?", "Paul"), "Marthe")  # Le modèle s'est trompé de personne.
        self.assertEqual(self.to("Tu dormais où ?", "personne"), "Marthe")
        self.assertIsNone(self.to("Bon, on fait quoi ?", "personne"))  # Une question à la table reste à la table.
        self.assertEqual(self.to("Je demande au sergent ce qu'il a vu.", "Paul"), "Paul")
        self.assertEqual(self.to("Je vais voir Paul.", "Paul"), "Paul")
        self.assertEqual(self.to("Brac, tu en penses quoi ?", "Brac"), None)

    def test_a_touched_portrait_receives_every_word(self) -> None:
        self.hold(self.hero, self.paul, chosen=True)
        self.assertEqual(self.to("Bonsoir.", "personne"), "Paul")
        self.assertEqual(self.to("Bon, on fait quoi ?", "Marthe"), "Paul")
        self.hold(self.hero, None)
        self.assertEqual(self.to("Bon, on fait quoi ?", "Marthe"), "Marthe")

    def test_a_players_phone_may_choose(self) -> None:
        """Avec les droits d'un vrai téléphone : ce qui n'est pas ouvert aux joueurs dans access.py est refusé."""
        for name, value in {"db": self.db, "engine": self.engine}.items():
            self.enterContext(patch.object(main, name, value))
        self.enterContext(patch.object(access, "table_key", lambda: "cle-de-test-suffisante"))
        phone = TestClient(main.app, base_url="https://192.168.1.10:8443", client=("192.168.1.50", 5000))
        talk = f"/api/campaigns/{self.cid}/talk"
        self.assertEqual(phone.post(talk, json={"player_id": self.hero["id"], "npc_id": self.paul["id"]}).status_code, 401)
        phone.get("/?key=cle-de-test-suffisante")
        phone.post(f"/api/campaigns/{self.cid}/players/{self.hero['id']}/claim").raise_for_status()
        answer = phone.post(talk, json={"player_id": self.hero["id"], "npc_id": self.paul["id"]})
        self.assertEqual((answer.status_code, answer.json()), (200, {"npc_id": self.paul["id"]}))
        seen = phone.get(f"/api/campaigns/{self.cid}").json()["talk_to"]
        self.assertEqual((seen["with"][self.hero["id"]], seen["chosen"]), (self.paul["id"], [self.hero["id"]]))
        self.assertEqual(phone.post(talk, json={"player_id": self.other["id"], "npc_id": self.paul["id"]}).status_code, 403)  # Un autre héros que le sien.
        self.assertEqual(phone.post(talk, json={"player_id": self.hero["id"], "npc_id": ""}).status_code, 200)
        self.assertEqual(phone.get(f"/api/campaigns/{self.cid}").json()["talk_to"]["chosen"], [])

    def test_two_heroes_two_talks(self) -> None:
        self.hold(self.hero, self.marthe)
        self.hold(self.other, self.paul)
        self.assertEqual(attempts.facing(self.snap, self.hero["id"])["name"], "Marthe")
        self.assertEqual(attempts.facing(self.snap, self.other["id"])["name"], "Paul")
        self.assertEqual(self.snap["talk_to"]["with"], {self.hero["id"]: self.marthe["id"], self.other["id"]: self.paul["id"]})

    def test_it_ends_when_the_person_is_gone(self) -> None:
        self.hold(self.hero, self.marthe)
        self.db.update_npc(self.marthe["id"], {"location_id": "loc_mill"})
        self.snap = self.engine.get_snapshot(self.cid)
        self.assertIsNone(talking.partner(self.snap, self.hero["id"]))
        self.assertEqual([p["name"] for p in self.snap["talk_to"]["people"]], ["Paul"])  # Seul dans la pièce, on peut encore le toucher.

    def test_touched_or_only_guessed(self) -> None:
        self.hold(self.hero, self.marthe)
        self.assertEqual(self.snap["talk_to"]["chosen"], [])  # Le jeu a deviné : un premier contact confirme, il n'annule pas.
        self.hold(self.hero, self.marthe, chosen=True)
        self.assertEqual(self.snap["talk_to"]["chosen"], [self.hero["id"]])

    def test_portraits_hide_what_the_table_ignores(self) -> None:
        self.db.upsert_npc(self.cid, {"name": "Vosk", "role": "Assassin caché", "public_role": "Colporteur", "location_id": "loc_inn"})
        people = self.engine.get_snapshot(self.cid)["talk_to"]["people"]
        self.assertEqual([p["name"] for p in people], ["Marthe", "Paul"])
        self.assertNotIn("secret", str(people).casefold())

    def test_news_is_not_a_question(self) -> None:
        told = "Informé Marthe qu'il s'agit de Paul qui a brûlé le moulin."
        self.assertTrue(souls.informs(told))
        self.assertTrue(recall._TELLS.search(told))
        for text in ("Dis-moi qui a brûlé le vieux moulin.", "Je voudrais savoir où dort le sergent.", "Qui a brûlé le vieux moulin hier ?", "Bonsoir Marthe."):
            self.assertFalse(souls.informs(text), text)
        plan = topics.plan(self.engine, self.snap, self.db.get_npc(self.marthe["id"]), [], told)
        self.assertEqual((plan["give"], plan["end"]), ([], ""))
        self.assertEqual(topics.plan(self.engine, self.snap, self.db.get_npc(self.marthe["id"]), [], "Non, on s'en fout, merci.")["give"], [])

    def test_the_story_does_not_turn_into_a_choir(self) -> None:
        self.assertIn("Un seul PNJ prend la parole", talking.prompt(self.snap, self.hero["id"], "Alba"))
        self.hold(self.hero, self.marthe)
        self.assertIn("c'est Marthe", talking.prompt(self.snap, self.hero["id"], "Alba"))

    def test_a_promise_goes_to_the_one_you_talk_to(self) -> None:
        self.hold(self.hero, self.marthe)
        self.assertEqual((self.meaning("Tu peux nous faire confiance, je te le jure.", act("autre", "personne")).to or {}).get("name"), "Marthe")
        self.assertIsNone(self.meaning("Je ramasse la chaise.", act("autre", "personne")).to)
        self.assertIsNone(self.meaning("Brac, tu peux me faire confiance.", act("autre", "personne")).to)
    def test_an_idea_is_not_cut_in_half(self) -> None:
        budget = brevity.Budget(2, 32, 1, 20)
        self.assertTrue(budget.allow("npc", "Compliments et vin."))
        self.assertTrue(budget.allow("npc", "Ça ne sauvera pas le petit."))
        self.assertFalse(budget.allow("npc", "Posez-lui des questions."))
        four = "Je le connais mal. Il passe ici. J'ai arrêté un messager. Un acheteur vient à l'aube."
        self.assertEqual(npc_dialogue.spoken_line(four, keep=3, words=40), four)
        self.assertNotIn("aube", npc_dialogue.spoken_line(four, keep=3, words=12))
        self.assertNotIn("aube", npc_dialogue.spoken_line(four, keep=3))

    def test_a_disguised_npc_does_not_introduce_himself_as_a_crook(self) -> None:
        import json
        villain = {**self.marthe, "role": "Chef des braconniers", "public_role": "Chasseur de passage", "motivations": "Vendre sa prise."}
        _, prompt = npc_dialogue.dialogue_context(self.db, villain, "Thorin", "Qui es-tu ?")
        card = json.loads(prompt)["fiche"]
        self.assertEqual(card["role"], "Chasseur de passage")
        self.assertNotIn("motivations", card)
        self.assertIn("Chef des braconniers", card["ce que tu caches, ne le dis jamais et mens si on te le demande"])

    def test_a_clue_nobody_said_is_not_written_down(self) -> None:
        clue = "Odeline avoue que Melric se disait peintre et qu'elle lui a montré la clairière des licornes"
        self.assertFalse(topics.heard(clue, "Melric descend à la cave avec du lait."))
        self.assertTrue(topics.heard(clue, "Il se disait peintre. Je lui ai montré la clairière des licornes."))
        self.assertTrue(topics.heard("Une clé de fer ouvre la grille", ""))

if __name__ == "__main__":
    unittest.main()