"""La fiche du modèle devient une phrase que les règles lisent à coup sûr."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("CHRONIQUES_DATA_DIR", tempfile.mkdtemp())

from backend import attempts, blows, combat_intent, consequences, manner, names, npc_dialogue, party, understand  # noqa: E402
from backend.config import settings  # noqa: E402
from backend.database import Database  # noqa: E402
from backend.gm_orchestrator import GMOrchestrator  # noqa: E402
from backend.llama_service import llama_service  # noqa: E402
from backend.memory import MemoryManager  # noqa: E402
from backend.world_engine import WorldEngine  # noqa: E402


def act(action, who="personne", what="", place="", amount=0):
    return {"action": action, "personne": who, "objet": what, "lieu": place, "somme": amount}


class Table(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        self.engine = WorldEngine(self.db)
        self.cid = self.db.create_campaign({"title": "Essai", "gm_secret_plot": "TRAME"})["id"]
        self.inn = self.db.upsert_location(self.cid, {"id": "loc_inn", "name": "Auberge du Pont", "discovered": True, "connections": ["loc_mill"]})
        self.db.upsert_location(self.cid, {"id": "loc_mill", "name": "Vieux moulin", "discovered": True, "connections": ["loc_inn"]})
        self.db.update_campaign(self.cid, {"current_location_id": "loc_inn"})
        self.marthe = self.db.upsert_npc(self.cid, {"name": "Marthe", "role": "Tavernière", "location_id": "loc_inn", "knows": "Le pont est coupé.",
                                                    "secrets": "Elle cache une lettre.", "met_by_party": True})
        self.paul = self.db.upsert_npc(self.cid, {"name": "Paul", "role": "Sergent", "location_id": "loc_inn", "met_by_party": True})
        self.hero = self.db.create_player(self.cid, {"name": "Alba", "race": "Humaine", "archetype": "Guerrière", "gold": 30, "inventory": [
            {"id": "i1", "name": "Épée longue", "kind": "weapon", "damage": "1d8", "equipped": True}]})
        self.snap = self.engine.get_snapshot(self.cid)

    def tearDown(self):
        self.tmp.cleanup()

    def meaning(self, text, *acts):
        return understand.read({"sens": "s", "actions": list(acts)}, self.snap, self.hero, text)

    def test_a_hero_strikes_with_the_weapon_in_hand(self):
        self.assertEqual("J'attaque Paul.", self.meaning("Je frappe Paul.", act("frapper", "Paul", "poing")).text)
        self.assertIn("poing", self.meaning("Je frappe Paul du poing.", act("frapper", "Paul", "poing")).text)

    def test_every_deed_is_read_by_the_rules(self):
        people = self.snap["present_npcs"]
        for text, record, gesture in (
                ("Je lui refais le portrait.", act("frapper", "Marthe"), "attack"),
                ("Je le ceinture.", act("maîtriser", "Paul"), "seize")):
            read = combat_intent.read(self.meaning(text, record).text, people)
            self.assertEqual((gesture, record["personne"]), (read[0], read[1]["name"]), text)
        for text, record, kind in (
                ("Ma main glisse dans sa poche.", act("voler", "Paul", "sa bourse"), "vol"),
                ("Je vide les tiroirs.", act("fouiller", what="tiroirs"), "fouille"),
                ("Je laisse traîner mes oreilles.", act("guetter", what="la salle"), "fouille"),
                ("Il nous raconte des bobards ?", act("jauger", "Paul"), "intuition"),
                ("On s'éclipse.", act("se cacher"), "discrétion"),
                ("Mes outils font le reste.", act("crocheter", what="coffre"), "serrure"),
                ("D'un coup d'épaule !", act("forcer", what="la porte du fond"), "serrure"),
                ("Hop, par-dessus.", act("grimper"), "escalade"),
                ("Je pique une tête.", act("se jeter à l'eau"), "eau"),
                ("Les chopes volent.", act("casser", what="les verres"), "saccage"),
                ("Cinquante chacun.", act("marchander", "Marthe", amount=50), "marchandage"),
                ("Qu'elle nous fasse crédit.", act("marchander", "Marthe", "crédit"), "marchandage"),
                ("Allez, laisse-nous passer.", act("convaincre", "Paul"), "persuasion"),
                ("C'était pas moi.", act("mentir", "Paul"), "mensonge"),
                ("Je lui fais les yeux doux.", act("charmer", "Marthe"), "charme")):
            read = attempts.read(self.meaning(text, record).text, self.snap)
            self.assertEqual(kind, read and read.kind, f"{text} → {self.meaning(text, record).text}")
        self.assertEqual("menace", consequences.read_words(self.meaning("Parle ou gare.", act("menacer", "Paul")).text)[1])
        self.assertEqual("insulte", consequences.read_words(self.meaning("Quel nul.", act("insulter", "Paul")).text)[1])
        self.assertEqual("incendie", consequences.read_words(self.meaning("Ça va chauffer.", act("incendier", what="la salle")).text)[1])
        self.assertEqual("Vieux moulin", party.destination(self.engine, self.snap, self.meaning(
            "On lève le camp, cap sur le moulin.", act("aller", place="Vieux moulin")).text)["name"])
        self.assertEqual("", self.meaning("J'entre dans la grotte.", act("aller", what="la grotte", place="Vieux moulin")).text)
        self.assertEqual("", self.meaning("Je lui donne tout mon argent.", act("donner", "Paul", "tout son argent", amount=20)).text)
        self.assertTrue(self.meaning("On devait rapporter quoi, déjà ?", act("parler")).asks)
        self.assertFalse(self.meaning("Paul, tu sais quoi ?", act("parler", "Paul")).asks)
        self.assertTrue(combat_intent.yields(self.meaning("C'est bon, vous nous avez.", act("se rendre")).text))
        self.assertFalse(combat_intent.yields(self.meaning("Rends-toi Paul, c'est terminé !", act("se rendre", "Paul")).text))
        self.snap["combat"] = {"active": True, "combatants": []}
        self.assertTrue(combat_intent.truce(self.meaning("Stop les conneries.", act("cesser")).text))
        self.assertEqual("flee", combat_intent.moves(self.meaning("On décroche.", act("fuir")).text))
        self.assertEqual("defend", combat_intent.stance(self.meaning("Derrière le rocher !", act("se défendre")).text))

    def test_the_sum_and_the_share_are_kept(self):
        read = attempts.read(self.meaning("Nous voulons cinquante par personne.", act("marchander", "Marthe", amount=50)).text, self.snap)
        self.assertEqual((50, True), (read.extra["asked"], read.extra["each"]))

    def test_talking_never_strikes(self):
        meaning = self.meaning("Tu crois qu'on devrait attaquer Paul ?", act("parler", "Marthe"))
        self.assertEqual("Marthe", meaning.to["name"])
        self.assertEqual("", combat_intent.read(meaning.text, self.snap["present_npcs"])[0])

    def test_nobody_absent_can_be_named(self):
        kinds = understand.schema([p["name"] for p in understand._people(self.snap, self.hero)], [])
        self.assertEqual(["Marthe", "Paul", "personne"], kinds["properties"]["actions"]["items"]["properties"]["personne"]["enum"])

    def test_a_failure_leaves_the_words_of_the_player(self):
        async def broken(**_):
            raise RuntimeError("éteint")
        with patch.object(llama_service, "chat", broken):
            meaning = asyncio.run(understand.understand(self.snap, self.hero, "Je frappe Paul."))
        self.assertEqual(("", []), (meaning.text, meaning.acts))

    def play(self, text, record, answers, story=""):
        """Un tour entier avec un faux modèle : la fiche, le récit, puis les répliques."""
        seen = []

        async def chat(system_prompt, user_prompt, schema=None, **_):
            seen.append((system_prompt, user_prompt))
            return json.dumps(record, ensure_ascii=False) if schema else answers.pop(0) if answers else ""

        async def stream(system_prompt, user_prompt, **_):
            seen.append((system_prompt, user_prompt))
            yield story

        async def silent(_):
            return None

        gm = GMOrchestrator(self.db, self.engine, MemoryManager(self.db))
        with patch.object(llama_service, "chat", chat), patch.object(llama_service, "stream_chat", stream), \
                patch.dict(settings._data, {"tts_enabled": False, "gm_understand": True, "gm_cast": True, "llm_think_tokens": 0}):
            out = asyncio.run(gm.handle_player_turn(self.cid, self.hero["id"], "Alba", text, emit=silent))
        return out, seen

    def test_a_question_without_a_name_goes_straight_to_the_npc(self):
        out, seen = self.play("Et sinon, t'as pas vu un truc louche ?", {"sens": "elle interroge Marthe", "actions": [act("parler", "Marthe")]},
                              ["Le pont est coupé depuis hier."])
        self.assertEqual([("Marthe", "Le pont est coupé depuis hier.")], [(m["speaker_name"], m["text"]) for m in out["messages"]])
        self.assertEqual("Et sinon, t'as pas vu un truc louche ?", out["player_message"]["text"])
        self.assertNotIn("TRAME", "".join(seen[-1]))

    def test_the_story_only_points_and_the_npc_finds_the_words(self):
        out, seen = self.play("Je lui refais le portrait.", {"sens": "elle frappe Marthe", "actions": [act("frapper", "Marthe")]},
                              ["Lâche-moi tout de suite !"],
                              "[NARRATEUR] Le poing part vers la tavernière.\n[PNJ:Paul|furieux] ordonne d'arrêter\n[STATE] {\"move_to_location\": \"\"}\n[MEMORY]\n[SUGGESTIONS] A | B")
        self.assertIn(("Paul", "Lâche-moi tout de suite !"), [(m["speaker_name"], m["text"]) for m in out["messages"]])
        self.assertFalse(any("ordonne" in m["text"] for m in out["messages"]))
        self.assertIn("ordonne d'arrêter", seen[-1][1])
        self.assertNotIn("TRAME", "".join(seen[-1]))
        self.assertNotIn("cache une lettre", "".join(seen[-1]))

    def test_a_name_said_in_full_wins(self):
        wolves = [{"id": i, "kind": "enemy", "name": n, "hp": 5, "alive": True} for i, n in (("w1", "Loup gris"), ("w2", "Loup noir"))]
        self.snap["combat"] = {"active": True, "combatants": wolves}
        self.assertEqual("J'attaque Loup noir.", self.meaning("J'attaque Loup noir", act("frapper", "Loup gris")).text)
        self.assertEqual("J'attaque Loup noir.", self.meaning("J'attaque Loup noir", act("frapper")).text)
        self.assertEqual("", self.meaning("J'attaque le noir", act("frapper")).text)
        self.assertEqual("J'attaque le plus proche.", self.meaning("J'attaque", act("frapper")).text)
        self.assertEqual("J'attaque Loup gris.", self.meaning("Je le frappe", act("frapper", "Loup gris")).text)
        self.snap["combat"] = {}
        self.assertEqual("", self.meaning("On quitte la cour pour l'Auberge du Pont", act("aller", what="la cour", place="Vieux moulin")).text)

    def test_a_beaten_foe_is_judged_by_the_game(self):
        foe = {"id": "enemy_1", "kind": "enemy", "name": "Premier brigand", "role": "Ennemi", "hp": 4, "hp_max": 9, "ac": 12, "alive": True, "location_id": "loc_inn"}
        self.db.update_campaign(self.cid, {"combat": {"active": False, "combatants": [foe]}, "director_meta": {
            "captives": {"enemy_1": {"name": "Premier brigand", "by": self.hero["id"], "by_name": "Alba"}}}})
        gm = GMOrchestrator(self.db, self.engine, MemoryManager(self.db))
        gesture, target = gm._read_gesture(self.cid, self.engine.get_snapshot(self.cid), "J'attaque encore.")
        self.assertEqual(("attack", "enemy_1", True), (gesture, target["id"], target["held"]))
        facts = []
        for _ in range(6):
            if "enemy_1" in self.engine.captives(self.cid):
                facts += gm._resolve_gesture(self.cid, self.hero, "attack", target, "J'attaque encore.")[1]
        self.assertIn("VAINCU", facts[-1])
        self.assertTrue(blows.read(facts)[-1]["down"])
        self.assertNotIn("enemy_1", self.engine.captives(self.cid))
        out, _ = self.play("J'attaque Premier brigand.", {"sens": "elle frappe", "actions": [act("frapper", "Premier brigand")]}, ["Non."])
        self.assertTrue(any("déjà mort" in f for f in out["facts"]), out["facts"])

    def test_what_is_not_here_cannot_be_opened_or_burnt(self):
        snap = self.engine.get_snapshot(self.cid)
        self.assertEqual("impossible", attempts.read("Je crochète les cages.", snap).kind)
        self.assertEqual("impossible", attempts.read("Je mets le feu au moulin.", {**snap, "locations": [{"id": "x", "name": "Moulin"}, *snap["locations"]]}).kind)
        self.assertEqual("serrure", attempts.read("Je crochète la porte.", snap).kind)
        snap["current_location"]["description"] = "Trois cages pendent au plafond."
        self.assertEqual("serrure", attempts.read("Je crochète les cages.", snap).kind)

    def test_a_name_never_changes(self):
        known = ["Sœur Maëve", "Capitaine Bernard", "Marthe", "Le Marché de Bourg"]
        self.assertEqual("Je m'appelle Maëve.", names.right("Je m'appelle Maïque... non, Maële.", known, "Sœur Maëve"))
        self.assertEqual("Je m'appelle pas comme ça.", names.right("Je m'appelle pas comme ça.", known, "Marthe"))
        self.assertEqual("Sœur Maëve sort.", names.right("Sœur Maïque sort.", known))
        self.assertEqual("Voilà Bernard, au Marché, avec Madame Marthe.", names.right("Voilà Bernart, au Marché, avec Madame Marthe.", known))

    def test_a_quoted_word_is_not_the_whole_answer(self):
        say = npc_dialogue.spoken_line
        self.assertEqual("Il a parlé d'un livre, rien de plus.", say("Il a parlé d'un « livre », rien de plus."))
        self.assertEqual("Il a dit trois pièces par tête.", say("Il a dit « trois pièces par tête »."))
        self.assertEqual("Je ne sais rien.", say("Elle hausse les épaules. « Je ne sais rien. »"))
        self.assertEqual("Non", say("« Non », dit-elle en reculant."))

    def test_each_trade_has_its_own_lines(self):
        self.assertNotEqual(manner.lines({"role": "Sergent"}), manner.lines({"role": "Mendiant"}))
        _, user = npc_dialogue.dialogue_context(self.db, self.db.get_npc(self.paul["id"]), "Alba", "Salut", examples=True)
        self.assertIn(manner.lines({"role": "Sergent"})[0], user)


if __name__ == "__main__":
    unittest.main()
