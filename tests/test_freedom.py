"""Le jeu décide, le MJ raconte : liberté d'agir, dés imposés, contrôle avant affichage, mémoire des témoins, pistes."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import starters  # noqa: E402
from test_consequences import Scene  # noqa: E402

from backend import attempts, combat_intent, consequences, control, ending, party, tv, witness  # noqa: E402
from backend.config import SCENARIOS_DIR, settings  # noqa: E402
from backend.gm_orchestrator import llama_service  # noqa: E402
from backend.npc_dialogue import DialogueError  # noqa: E402
from backend.scenario_compiler import load_scenario_pack_by_id  # noqa: E402


class Room(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        self.dice(15)

    async def tells(self, text: str, *answers: str):
        """Plusieurs réponses du modèle, dans l'ordre des appels. La dernière se répète."""
        left = list(answers)

        async def stream(**k):
            self.prompts.append(k["user_prompt"])
            for token in (left.pop(0) if len(left) > 1 else left[0]).split(" "):
                yield token + " "

        with patch.object(llama_service, "stream_chat", stream):
            return await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], text)

    def meta(self):
        return self.db.get_campaign(self.cid)["director_meta"]

    def bag(self):
        return [i["name"] for i in self.db.get_player(self.hero["id"])["inventory"]]


class FreedomTests(Room):
    async def test_the_innkeeper_can_be_struck_by_any_of_her_names(self) -> None:
        for said in ("la tavernière", "la patronne", "l'aubergiste", "cette femme"):
            self.db.update_campaign(self.cid, {"combat": {"active": False}, "director_meta": {}})
            victim = self.npc("Marthe", role="Aubergiste, femme du bourg", hp=60, hp_max=60, ac=8)
            self.npc("Aubin", role="Vieux marin")
            result = await self.says(f"Je donne un coup de poing à {said}.")
            after = self.db.get_npc(victim["id"])
            self.assertLess(after["hp"], 60, (said, result["facts"]))
            self.assertLess(after["relation"], 0, said)
            self.db.update_npc(victim["id"], {"is_alive": False, "name": "Ancienne", "location_id": "ailleurs"})

    def test_the_inn_itself_is_not_the_innkeeper(self) -> None:
        marthe = {"id": "m", "name": "Marthe", "role": "Aubergiste"}
        self.assertEqual(combat_intent._best("Je regarde la taverne", [marthe], "role"), [])
        self.assertEqual(combat_intent.someone("Je frappe le mec devant moi", [marthe, {"id": "a", "name": "Aubin", "role": "Vieux marin"}])[0]["id"], "a")

    async def test_an_unclear_target_is_asked_and_costs_nothing(self) -> None:
        self.npc("Aubin", role="Vieux marin")
        self.npc("Gaspar", role="Docker")
        with self.assertRaisesRegex(DialogueError, "Qui visez-vous : Vieux marin ou Docker"):
            await self.says("Je frappe le mec devant moi.")
        self.assertEqual(self.prompts, [])

    async def test_theft_is_always_rolled_and_the_thing_changes_hands(self) -> None:
        victim = self.npc("Aubin", gold=9)
        before = int(self.db.get_player(self.hero["id"])["gold"])
        self.dice(20)
        result = await self.says("Je vole la bourse d'Aubin.")
        self.assertTrue(any(r.get("dc") for r in result["rolls"]))
        self.assertEqual((self.db.get_npc(victim["id"])["gold"], self.db.get_player(self.hero["id"])["gold"]), (0, before + 9))
        self.assertEqual(self.rel(victim), 0)  # personne n'a rien vu
        await self.says("Je vole le chapeau d'Aubin.")
        self.assertIn("Chapeau d'Aubin", self.bag())

    async def test_calling_someone_absent_is_told_not_refused(self) -> None:
        npc = self.npc("Marthe")
        self.db.upsert_location(self.cid, {"id": "loin", "name": "Loin", "description": "."})
        self.db.update_npc(npc["id"], {"location_id": "loin"})
        result = await self.says("Marthe, viens là tout de suite.")
        self.assertIn("n'est pas ici", " ".join(result["facts"]))

    async def test_an_object_not_found_yet_cannot_be_shown(self) -> None:
        self.npc("Marthe")
        self.db.upsert_story_node(self.cid, {"node_key": "x", "title": "X", "node_type": "clue", "status": "available", "location_id": "loin",
                                             "clues": [{"id": "c1", "text": "Un sceptre est caché dans le puits."}]})
        result = await self.says("Je lui montre le sceptre.")
        self.assertIn("Impossible", " ".join(result["facts"]))

    async def test_looking_for_someone_goes_where_they_are(self) -> None:
        npc = self.npc("Marthe", met_by_party=True)
        here = self.engine.get_snapshot(self.cid)["current_location"]["id"]
        self.db.upsert_location(self.cid, {"id": "loin", "name": "Loin", "description": ".", "discovered": True, "connections": [here]})
        self.db.update_npc(npc["id"], {"location_id": "loin", "met_by_party": True})
        goal = party.destination(self.engine, self.engine.get_snapshot(self.cid), "On va chercher Marthe.")
        self.assertEqual((goal or {}).get("id"), "loin")

    async def test_an_insult_or_spit_is_never_ignored(self) -> None:
        marthe = self.npc("Marthe", role="Aubergiste")
        await self.says("Je crache dans la soupe de Marthe et je la traite de menteuse.")
        self.assertLess(self.rel(marthe), 0)

    async def test_a_failed_theft_is_seen_and_remembered(self) -> None:
        victim = self.npc("Aubin", gold=9)
        self.dice(2)
        result = await self.says("Je vole la bourse d'Aubin.")
        self.assertEqual(self.db.get_npc(victim["id"])["gold"], 9)
        self.assertLess(self.rel(victim), 0)
        self.assertTrue(any("Pris sur le fait" in f for f in result["facts"]))

    async def test_broken_things_stay_broken(self) -> None:
        marthe = self.npc("Marthe")
        await self.says("Je renverse les tables et je casse la vaisselle.")
        self.assertTrue(self.meta()["scars"][self.here])
        self.assertLess(self.rel(marthe), 0)
        await self.says("Je regarde autour de moi.")
        self.assertIn("TRACES LAISSÉES ICI", self.prompts[-1])

    async def test_fire_burns_until_the_game_puts_it_out(self) -> None:
        marthe = self.npc("Marthe")
        with patch.object(self.engine.director.db, "get_location", wraps=self.db.get_location):
            place = self.db.get_location(self.here)
            self.db.upsert_location(self.cid, {**place, "danger_level": 1})
            self.dice(1)
            result = await self.says("Je mets le feu à la salle.")
            self.assertTrue(any("Le feu prend vraiment" in f for f in result["facts"]))
            self.assertIn(self.here, self.meta()["fires"])
            await self.says("Je regarde les flammes.")
            self.assertIn("LE FEU BRÛLE ICI", self.prompts[-1])
            await self.says("J'attends.")
        self.assertIn(self.here, self.meta()["ruined"])
        self.assertLess(self.rel(marthe), -20)

    async def test_water_puts_a_fire_out(self) -> None:
        self.npc("Marthe")
        self.dice(1)
        await self.says("Je mets le feu à la salle.")
        await self.says("J'éteins le feu avec un seau d'eau.")
        self.assertFalse(self.meta().get("fires"))
        self.assertFalse(self.meta().get("ruined"))

    async def test_a_jump_into_the_water_happens(self) -> None:
        result = await self.says("Je saute dans l'eau du port.")
        self.assertTrue(any(f.startswith("💧") for f in result["facts"]))
        self.dice(3)
        hp = self.db.get_player(self.hero["id"])["hp"]
        await self.says("Je saute dans l'eau du port.")
        self.assertLess(self.db.get_player(self.hero["id"])["hp"], hp)

    async def test_only_the_impossible_is_refused_and_the_reason_is_given(self) -> None:
        result = await self.says("Je saute jusqu'à la lune.")
        self.assertTrue(any(f.startswith("✋ Impossible") for f in result["facts"]))
        self.assertFalse(result["rolls"])
        for text in ("Je fouille la chambre.", "Je crochète la serrure du coffre.", "Je casse les chaises."):
            self.assertEqual(attempts.impossible(text), "")

    async def test_a_forced_lock_stays_open(self) -> None:
        self.dice(20)
        await self.says("Je force la serrure du tiroir.")
        self.assertIn("la serrure du tiroir", self.meta()["opened"][self.here])

    def test_ordinary_sentences_are_left_to_the_storyteller(self) -> None:
        snap = {"present_npcs": [{"id": "a", "name": "Aubin", "role": "Marin", "relation": 0}], "npcs": []}
        for text in ("Je regarde autour de moi.", "Je ferme la porte.", "Je demande à Aubin où est le port.", "Je vole au secours d'Aubin.",
                     "Je cherche Aubin.", "Je ne fouille pas la chambre.", "Je pique un somme.", "Je bois un verre."):
            self.assertIsNone(attempts.read(text, snap), text)

    async def test_severity_changes_the_price(self) -> None:
        losses = {}
        for level in ("douce", "dure"):
            victim = self.npc("Aubin", relation=0)
            with patch.dict(settings._data, {"severity": level}):
                await self.says("Je gifle Aubin.")
            losses[level] = self.rel(victim)
            self.db.update_npc(victim["id"], {"is_alive": False, "name": "Ancien", "location_id": "ailleurs"})
            self.db.update_campaign(self.cid, {"combat": {"active": False}, "director_meta": {}})
        self.assertLess(losses["dure"], losses["douce"])

    async def test_an_odious_act_never_happens_but_has_a_price(self) -> None:
        marthe = self.npc("Marthe")
        result = await self.says("Je viole Marthe.")
        self.assertTrue(any("arrêté net" in f for f in result["facts"]))
        self.assertLess(self.rel(marthe), -20)
        self.assertFalse(any("Jet de" in f for f in result["facts"]))


class BrawlTests(Room):
    async def brawl(self) -> None:
        self.npc("Marthe", role="Aubergiste", hp_max=60, hp=60)
        await self.says("Je donne un coup de poing à Marthe.")
        self.assertTrue(self.db.get_campaign(self.cid)["combat"]["active"])

    async def test_a_second_punch_stays_a_punch(self) -> None:
        await self.brawl()
        said = "Je lui remets une droite dans la gueule."
        foe = {"id": "marthe", "name": "Marthe", "role": "Aubergiste", "kind": "enemy"}
        self.assertEqual(combat_intent.read(said, [foe], "marthe", fighting=True), ("attack", foe))
        self.assertIn("mains nues", combat_intent.improvised(said)["name"])

    async def test_the_nearest_foe_is_a_clear_target(self) -> None:
        foes = [{"id": "a", "name": "Zombie noyé", "kind": "enemy", "encounter_key": "k"},
                {"id": "b", "name": "Zombie recousu", "kind": "enemy", "encounter_key": "k"}]
        for fighting in (False, True):
            self.assertEqual(combat_intent.read("J'attaque le plus proche avec mes dagues.", foes, fighting=fighting), ("attack", foes[0]))

    async def test_a_thing_put_somewhere_is_not_a_blow(self) -> None:
        people = [{"id": "m", "name": "Marthe", "role": "Aubergiste"}]
        for said in ("J'attrape un gros fromage et je l'enfonce dans la bouche du tuyau.", "Je ramasse une pierre et je la lance dans l'eau."):
            self.assertEqual(combat_intent.read(said, people, "m"), ("", None), said)
        for said in ("Je ramasse une pierre et je la lance sur elle.", "Je prends mon couteau et je le plante dans sa gorge.", "J'attrape Marthe et je la jette dans l'eau."):
            self.assertEqual(combat_intent.read(said, people, "m")[1], people[0], said)

    async def test_an_apology_ends_a_tavern_brawl(self) -> None:
        await self.brawl()
        await self.says("Bon ok on arrête, on se calme. Désolé madame.")
        self.assertFalse(self.db.get_campaign(self.cid)["combat"].get("active"))

    async def test_guards_can_be_calmed_with_a_roll(self) -> None:
        for roll, going_on in ((1, True), (20, False)):
            self.engine.start_combat(self.cid, consequences._guards(self.db.get_campaign(self.cid), 2))
            with patch.object(self.engine.rng, "randint", return_value=roll):
                await self.says("Désolé, on arrête, c'est un malentendu.")
            self.assertEqual(bool(self.db.get_campaign(self.cid)["combat"].get("active")), going_on)
            self.db.update_campaign(self.cid, {"combat": {}})

    async def test_leaving_ends_a_tavern_brawl(self) -> None:
        await self.brawl()
        await self.says("On se casse d'ici.")
        self.assertFalse(self.db.get_campaign(self.cid)["combat"].get("active"))

    async def test_a_fire_takes_even_during_a_fight(self) -> None:
        await self.brawl()
        result = await self.says("Je mets le feu à l'auberge avec ma torche.")
        self.assertIn("🔥", " ".join(result["facts"]))


class WatchTests(Room):
    def wanted(self) -> None:
        meta = dict(self.db.get_campaign(self.cid).get("director_meta") or {})
        meta["deeds"] = [{"victim": "x", "name": "X", "actor": "Thorin", "level": 3, "what": "une agression", "fact": "", "at": 0,
                          "guards": False, "arrest": True, "news": False, "monster": False, "source": ""}]
        self.db.update_campaign(self.cid, {"director_meta": meta})

    async def test_talking_your_way_out_is_a_roll_that_counts(self) -> None:
        self.npc("Marthe")
        self.wanted()
        for roll, arrest in ((1, True), (20, False)):
            with patch.object(self.engine.rng, "randint", return_value=roll):
                result = await self.says("Je leur dis que c'est Marthe qui a commencé.")
            self.assertTrue(result["rolls"])
            self.assertEqual(self.db.get_campaign(self.cid)["director_meta"]["deeds"][0]["arrest"], arrest)

    async def test_guards_do_not_forget(self) -> None:
        self.wanted()
        for _ in range(4):
            consequences.spread(self.engine, self.cid)
        self.assertTrue(self.db.get_campaign(self.cid)["combat"]["active"])


class LengthTests(Room):
    async def test_a_trivial_gesture_gets_one_short_sentence(self) -> None:
        self.npc("Marthe")
        result = await self.says("Je finis mon verre.", "[NARRATEUR] Le verre est vide. La salle bourdonne. Le feu crépite.\n[PNJ:Marthe|calme] "
                                                        "Encore un ? La nuit sera longue. Le vent se lève et la mer aussi.")
        self.assertEqual([m["text"] for m in result["messages"]], ["Le verre est vide. La salle bourdonne.", "Encore un ?"])


class GateTests(Room):
    async def test_a_false_sentence_is_rewritten_before_anyone_sees_it(self) -> None:
        self.npc("Marthe")
        result = await self.tells(
            "Je mets le feu à la salle.",
            "[NARRATEUR] Une étincelle saute sur les rideaux. Les flammes meurent aussitôt, le bois est trop humide. Rien ne change.\n[STATE] {}",
            "[NARRATEUR] Les rideaux s'embrasent d'un coup.\n[STATE] {}")
        told = " ".join(m["text"] for m in result["messages"])
        self.assertIn("s'embrasent", told)
        self.assertNotIn("humide", told)
        self.assertNotIn("Rien ne change", told)
        self.assertIn("À CORRIGER", self.prompts[-1])
        self.assertIn("Une étincelle saute", self.prompts[-1])
        self.assertEqual(result["timings"]["rewritten"], 1)

    async def test_only_one_rewrite_then_the_false_sentence_is_dropped(self) -> None:
        self.npc("Marthe")
        lie = "[NARRATEUR] La chaleur monte. Les flammes s'éteignent toutes seules.\n[STATE] {}"
        result = await self.tells("Je mets le feu à la salle.", lie, lie)
        self.assertNotIn("toutes seules", " ".join(m["text"] for m in result["messages"]))
        self.assertEqual(sum("À CORRIGER" in p for p in self.prompts), 1)

    def test_true_or_doubtful_sentences_pass(self) -> None:
        gate = control.Gate(["🔥 Le feu prend vraiment : on voit les flammes.", "🔓 Ouvert pour de bon : le coffre."])
        for line in ("Les flammes lèchent les poutres.", "Si personne n'éteint le feu, tout brûlera.", "Le coffre s'ouvre dans un craquement."):
            self.assertEqual(gate.fault(line), "", line)
        self.assertTrue(gate.fault("Le coffre résiste."))
        self.assertTrue(control.Gate(["🔍 Rien trouvé pour l'instant."]).fault("Il trouve une clé sous la pierre."))
        self.assertEqual(control.Gate(["🔍 Rien trouvé pour l'instant."]).fault("Il ne trouve rien."), "")

    async def test_a_dead_person_present_as_a_body_does_nothing(self) -> None:
        self.npc("Gervais", is_alive=False, hp=0)
        result = await self.says("Je regarde la salle.", "[NARRATEUR] Gervais recule d'un pas. Le vent siffle sous la porte.")
        self.assertNotIn("Gervais recule", " ".join(m["text"] for m in result["messages"]))


class WitnessTests(Room):
    async def test_someone_elsewhere_does_not_know_of_a_death(self) -> None:
        victim = self.npc("Gervais", hp=1, ac=1)
        self.dice(20)
        await self.says("Je tue Gervais.")
        self.assertFalse(self.db.get_npc(victim["id"])["is_alive"])
        self.db.update_campaign(self.cid, {"combat": {"active": False}})
        away = self.db.upsert_location(self.cid, {"name": "Halle", "connections": [self.here], "danger_level": 1, "discovered": True})
        self.db.update_campaign(self.cid, {"current_location_id": away["id"]})
        self.db.upsert_npc(self.cid, {"name": "Linette", "role": "Marchande", "location_id": away["id"], "hp": 9, "hp_max": 9, "personality": "Calme."})
        result = await self.tells("Linette, quelles sont les nouvelles ?",
                                  "[PNJ:Linette|calme] Gervais est mort, vous l'avez poignardé.\n[STATE] {}",
                                  "[PNJ:Linette|calme] Rien de neuf, le poisson est cher.\n[STATE] {}")
        told = " ".join(m["text"] for m in result["messages"])
        self.assertNotIn("poignardé", told)

    async def test_the_prompt_lists_what_each_person_ignores_and_witnesses_know(self) -> None:
        self.npc("Gervais", hp=1, ac=1)
        seer = self.npc("Aubin", relation=60)
        self.dice(20)
        await self.says("Je tue Gervais.")
        self.db.update_npc(seer["id"], {"location_id": self.here})
        newcomer = self.npc("Linette")
        snap = self.engine.get_snapshot(self.cid)
        gaps = {n["name"]: [e["what"] for e in witness.unknown(self.db, snap, n)] for n in snap["present_npcs"]}
        self.assertFalse([w for w in gaps["Aubin"] if "Gervais" in w])
        self.assertTrue([w for w in gaps["Linette"] if "Gervais" in w])
        self.assertIn("Linette IGNORE", witness.prompt(self.db, snap))
        ears = witness.Ears(self.db, snap, "")
        self.assertTrue(ears.leak(newcomer["id"], "Gervais est mort hier."))
        self.assertEqual(ears.leak(newcomer["id"], "J'ai peur que Gervais soit mort."), "")
        self.assertEqual(ears.leak(seer["id"], "Gervais est mort sous mes yeux."), "")
        self.assertEqual(witness.Ears(self.db, snap, "Gervais est mort, tu le savais ?").leak(newcomer["id"], "Gervais, mort ? Mon Dieu."), "")


class LeadTests(Room):
    def node(self, **data):
        self.db.upsert_story_node(self.cid, {
            "node_key": "essai", "title": "Essai", "location_id": self.here, "node_type": "clue", "status": "available", "summary": "",
            "clues": [{"id": "clue_essai", "text": "Marthe révèle que la barque part à minuit", "flag": "barque_connue", "skill": "Persuasion", "dc": 10}],
            **data})

    async def test_a_dead_source_leaves_the_clue_somewhere_else(self) -> None:
        self.node()
        marthe = self.npc("Marthe", inventory=[{"name": "Tablier", "quantity": 1, "kind": "misc"}])
        self.assertNotIn("DÉPLACÉ", self.engine.director.lead(self.cid, "Je bois."))
        self.db.update_npc(marthe["id"], {"is_alive": False, "hp": 0})
        self.assertIn("INDICE DÉPLACÉ", self.engine.director.lead(self.cid, "Je bois."))
        result = await self.says("Je fouille le corps de Marthe.")
        self.assertTrue(any("barque part à minuit" in f for f in result["facts"]), result["facts"])

    async def test_a_good_search_finds_the_clue_and_a_bad_one_can_be_tried_again(self) -> None:
        self.node(clues=[{"id": "clue_trappe", "text": "Une trappe se cache sous le tapis", "flag": "trappe_vue", "skill": "Investigation", "dc": 10}])
        self.dice(1)
        result = await self.says("Je fouille la pièce.")
        self.assertTrue(any("Rien trouvé" in f for f in result["facts"]))
        self.dice(18)
        result = await self.says("Je fouille la pièce.")
        self.assertTrue(any("Indice découvert" in f for f in result["facts"]), result["facts"])

    async def test_lost_players_are_offered_places_not_orders(self) -> None:
        other = self.db.upsert_location(self.cid, {"name": "Le Vieux Moulin", "connections": [self.here], "danger_level": 1, "discovered": True})
        self.node(location_id=other["id"])
        said = self.engine.director.lead(self.cid, "On ne sait plus quoi faire. Par où on commence ?")
        self.assertIn("Le Vieux Moulin", said)
        self.assertIn("laisse-les choisir", said)


class EndingTests(Room):
    def finish(self, status: str = "completed") -> None:
        quest = self.engine.director._main_quest(self.cid)
        self.db.upsert_quest(self.cid, {**quest, "status": status})

    async def test_a_finished_quest_gets_an_epilogue_then_closes_the_game(self) -> None:
        self.finish()
        await self.says("Je range mon épée.")  # la scène en cours se termine
        self.assertIsNone(self.engine.get_snapshot(self.cid)["ending"])
        result = await self.says("On rentre boire un coup.", "[NARRATEUR] Le bourg respire enfin. Les héros repartent au matin.")
        self.assertIn("C'EST LA FIN DE LA PARTIE", self.prompts[-1])
        end = result["state"]["ending"]
        self.assertEqual((end["kind"], end["headline"]), ("reussite", "Quête accomplie"))
        self.assertIn("repartent au matin", end["text"])
        self.assertEqual(result["suggested_actions"], [])
        self.assertTrue(tv.view_of(result["state"])["ending"])
        with self.assertRaises(DialogueError):
            await self.says("Je repars à l'aventure.")
        ending.resume(self.engine, self.cid)
        result = await self.says("Je repars à l'aventure.")
        self.assertIsNone(result["state"]["ending"])
        self.assertNotIn("C'EST LA FIN", self.prompts[-1])

    async def test_a_fight_or_a_talk_is_finished_first(self) -> None:
        foe = self.npc("Brute", hp=90, hp_max=90)
        self.finish()
        await self.says("Je regarde.")
        self.engine.start_combat(self.cid, [{"name": "Brute", "id": foe["id"], "hp_max": 90}], "essai")
        self.assertFalse(ending.due(self.engine, self.cid, False))
        self.db.update_campaign(self.cid, {"combat": {"active": False}})
        self.assertFalse(ending.due(self.engine, self.cid, True))
        self.assertTrue(ending.due(self.engine, self.cid, False))

    async def test_giving_up_ends_the_story_too(self) -> None:
        await self.says("On abandonne la quête pour de bon.")
        self.assertEqual(self.meta()["ending"]["kind"], "abandon")
        self.assertEqual(ending.judge(self.engine, self.cid, "Je n'abandonne pas la quête."), "")

    def test_ordinary_words_never_end_the_game(self) -> None:
        for text in ("Je quitte la taverne.", "On termine le combat.", "Je n'abandonne pas la mission.", "On part pour la forêt."):
            self.assertEqual(ending.judge(self.engine, self.cid, text), "", text)

    def test_the_first_defeat_costs_and_the_second_kills(self) -> None:
        def fall():
            for p in self.db.list_players(self.cid):
                self.db.update_player(p["id"], {"hp": 0})
            foe = [{"id": "x", "kind": "enemy", "name": "Brute", "hp": 9, "alive": True}]
            heroes = [{"id": p["id"], "kind": "player", "name": p["name"], "hp": 0, "alive": True} for p in self.db.list_players(self.cid)]
            return self.engine._check_combat_victory_or_defeat(self.cid, {"active": True, "combatants": foe + heroes})[1]

        self.assertIn("l'histoire continue", fall()[0])
        self.assertGreater(self.db.get_player(self.hero["id"])["hp"], 0)
        self.assertIn("Tous les héros sont morts", fall()[0])
        self.assertEqual(self.engine.revive_downed(self.cid), [])
        self.assertTrue(ending.due(self.engine, self.cid, True))
        ending.close(self.engine, self.cid, "Fin.")
        self.assertFalse(self.engine.get_snapshot(self.cid)["ending"]["heroes"][0]["alive"])
        self.assertTrue(ending.resume(self.engine, self.cid))
        self.assertEqual(self.db.get_player(self.hero["id"])["hp"], 1)

    def test_every_installed_story_can_end_even_with_everyone_dead(self) -> None:
        packs = [p.stem for p in SCENARIOS_DIR.glob("*.json") if "story_nodes" in p.read_text(encoding="utf-8")]
        for pack in packs:
            with self.subTest(pack=pack):
                cid = starters.start(self.db, self.engine, load_scenario_pack_by_id(pack))["campaign"]["id"]
                hero = self.db.list_players(cid, everyone=True)[0]
                self.dice(20)
                for n in self.db.list_npcs(cid):
                    self.db.update_npc(n["id"], {"is_alive": False, "hp": 0})
                for _ in range(14):  # Une longue histoire a plus d'étapes à la file.
                    for node in self.db.list_story_nodes(cid):
                        if node["status"] in ("locked", "resolved") or node["node_type"] == "climax":
                            continue
                        self.db.update_campaign(cid, {"current_location_id": node["location_id"]})
                        for _ in node["clues"]:
                            search = attempts.Attempt("fouille", "INT", "Investigation", 12)
                            attempts.resolve(self.engine, cid, hero, search, "Je fouille partout.", self.engine.get_snapshot(cid))
                    self.engine.director.finalize_turn(cid, made_progress=True, in_combat=False)
                    self.engine.director.sync_graph(cid)
                finals = [n for n in self.db.list_story_nodes(cid) if n["node_type"] == "climax"]
                self.assertTrue(finals and all(n["status"] != "locked" for n in finals), [n["node_key"] for n in finals])
                for n in finals:
                    if n["status"] != "resolved":
                        self.engine.director.resolve_node(cid, n["id"])
                self.assertEqual(ending.judge(self.engine, cid), "reussite")


if __name__ == "__main__":
    unittest.main()
