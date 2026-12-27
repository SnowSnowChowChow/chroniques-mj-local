"""Poids des actes, réactions des témoins, moral des ennemis et lecture des phrases du joueur."""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_revision_v35 import Table  # noqa: E402

from backend import battle_map, blows, combat_intent, consequences  # noqa: E402
from backend.gm_orchestrator import _ideas, _same_idea, _worn_topics, llama_service  # noqa: E402
from backend.npc_dialogue import DialogueError  # noqa: E402


class Scene(Table):
    def setUp(self) -> None:
        super().setUp()
        self.prompts: list[str] = []
        self.here = self.db.get_campaign(self.cid)["current_location_id"]

    def dice(self, value: int) -> None:
        self.engine.rng = type("De", (random.Random,), {"randint": lambda _, a, b: min(b, value)})()

    async def says(self, text: str, answer: str = "[NARRATEUR] La scène continue.", **kwargs):
        async def stream(**k):
            self.prompts.append(k["user_prompt"])
            yield answer

        with patch.object(llama_service, "stream_chat", stream):
            return await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], text, **kwargs)

    def npc(self, name: str, **data):
        made = self.db.upsert_npc(self.cid, {"name": name, "role": "Villageois", "location_id": self.here, "hp": 10, "hp_max": 10,
                                             "personality": "Calme.", "relation": 0, **data})
        return made

    def alone(self) -> None:
        """Vide la pièce : chaque essai choisit ses témoins."""
        for n in self.db.list_npcs(self.cid):
            if n["location_id"] == self.here:
                self.db.update_npc(n["id"], {"location_id": "ailleurs"})

    def combat(self):
        return self.db.get_campaign(self.cid)["combat"]

    def rel(self, npc) -> int:
        return int(self.db.get_npc(npc["id"])["relation"])


class TargetTests(Scene):
    async def test_absent_person_can_be_mentioned_without_acting_here(self):
        self.npc("Gervais", location_id="ailleurs")
        self.db.add_message(self.cid, {"role": "narrator", "location_id": "ailleurs", "text": "Gervais se retourne."})
        res = await self.says("Je regarde autour de moi.",
                              "[NARRATEUR] On parle de Gervais. Derrière lui, Gervais se fige. Gervais reste en retrait. "
                              "Gervais, près de la table, a détourné les yeux. Gervais suit le groupe. "
                              "Une porte claque.\n[MEMORY] Gervais se trouve ici.")
        self.assertIn("ABSENTS cités dans le journal : Gervais", self.prompts[-1])
        self.assertEqual(" ".join(m["text"] for m in res["messages"]), "On parle de Gervais. Une porte claque.")

    def test_enemy_miss_does_not_count_as_player_failure(self):
        self.dice(1)
        rolls, _ = self.engine._enemy_attack(self.cid, {"name": "Brute"}, self.hero)
        self.assertFalse(rolls[0]["success"])
        director = self.engine.director
        with patch.object(director, "_pick_active_clock_for_trigger", return_value=None) as clock:
            director.process_turn_mechanics(self.cid, rolls=rolls)
            clock.assert_not_called()
            director.process_turn_mechanics(self.cid, rolls=[*rolls, {"success": False}])
            clock.assert_called_once_with(self.cid, "failed_roll")

    async def test_refused_purchase_never_gives_the_item(self):
        await self.says("Je regarde les marchandises.", "[NARRATEUR] Une lettre rouge est à vendre.")
        before = self.db.get_player(self.hero["id"])
        res = await self.says("J'achète la lettre rouge pour 500 pièces.",
                              '[NARRATEUR] Il prend la lettre rouge.\n[STATE] {"player_updates":'
                              '[{"gold_delta":-500},{"add_item":{"name":"Lettre rouge"}}]}')
        after = self.db.get_player(self.hero["id"])
        self.assertEqual((before["gold"], before["inventory"]), (after["gold"], after["inventory"]))
        self.assertTrue(any("Achat refusé" in f for f in res["facts"]))

    async def test_button_opens_combat_and_uses_the_selected_target(self):
        self.alone()
        other = self.npc("Linette")
        victim = self.npc("Aubin", hp_max=50, hp=50)
        self.dice(16)
        result = await self.says("J'attaque !", action_type="combat_attack", target_id=victim["id"])
        self.assertTrue(self.combat()["active"])
        self.assertLess(self.db.get_npc(victim["id"])["hp"], 50)
        self.assertEqual(self.db.get_npc(other["id"])["hp"], 10)
        self.assertEqual(len([r for r in result["rolls"] if "→ Aubin" in r["label"]]), 1)
        self.assertTrue(any("agression" in f for f in result["facts"]))
        self.engine.advance_world_minutes(self.cid, 11)
        self.assertFalse(any("gardes arrivent" in f for f in consequences.spread(self.engine, self.cid)))
        self.engine.stop_assault(self.cid)
        self.assertTrue(any("gardes arrivent" in f for f in consequences.spread(self.engine, self.cid)))

    async def test_button_with_only_text_does_not_make_a_skill_check(self):
        self.alone()
        self.npc("Mariette")
        self.dice(1)
        result = await self.says("Je tire un carreau sur Mariette.", action_type="combat_attack")
        self.assertTrue(any("→ Mariette" in r["label"] for r in result["rolls"]))
        self.assertFalse(any("skill" in r for r in result["rolls"]))

    async def test_missing_target_never_redirects_or_costs_a_turn(self):
        self.alone()
        here = self.npc("Lucie")
        away = self.npc("Gervais", location_id="ailleurs")
        self.db.add_message(self.cid, {"role": "npc", "speaker_id": here["id"], "text": "Bonjour."})
        before = self.db.count_messages(self.cid)
        for text, args in (
            ("Gervais, où es-tu ?", {}),
            ("J'attaque.", {"action_type": "combat_attack", "target_id": away["id"]}),
            ("Je pars tout seul au village.", {}),
        ):
            with self.subTest(text=text), self.assertRaises(DialogueError):
                await self.says(text, **args)
        self.assertEqual(before, self.db.count_messages(self.cid))
        self.assertFalse(self.combat().get("active"))
        self.assertEqual(self.prompts, [])
        # Frapper un absent en paroles : la table l'apprend dans le récit, et personne d'autre ne prend le coup.
        for text in ("J'attrape Gervais par le col et je lui mets un coup de poing.",
                     "Je regarde Gervais et je lui dis de partir. Je lui donne un coup d'épée."):
            result = await self.says(text)
            self.assertIn("Gervais n'est pas ici", " ".join(result["facts"]), text)
            self.assertFalse(self.combat().get("active"))
        self.assertEqual((self.rel(here), self.db.get_npc(here["id"])["hp"]), (0, 10))

    async def test_valid_pronoun_beats_previous_speaker(self):
        self.alone()
        first = self.npc("Lucie")
        self.npc("Gervais")
        self.db.add_message(self.cid, {"role": "npc", "speaker_id": first["id"], "text": "Bonjour."})
        result = await self.says("J'attrape Gervais par le col et je lui mets un coup de poing.")
        self.assertTrue(any("→ Gervais" in r["label"] for r in result["rolls"]))

    def test_expired_or_ambiguous_hint_keeps_initiative(self):
        self.engine.start_combat(self.cid, [{"name": "Brigand gris"}, {"name": "Brigand roux"}], first=self.hero["id"])
        before = self.combat()
        for hint in ("ancien_id", "Brigand"):
            rolls, facts = self.engine.execute_player_combat_action(self.cid, self.hero["id"], target_hint=hint)
            self.assertFalse(rolls)
            self.assertIn("Cible", facts[0])
            self.assertEqual(self.combat(), before)

    async def test_complete_local_encounter_with_npc_and_anonymous_foes(self):
        self.alone()
        chief = self.npc("Groz", hp_max=60, hp=60, role="Orque")
        self.db.upsert_story_node(self.cid, {"node_key": "test_groupe", "status": "active", "location_id": self.here,
            "encounter": {"enemies": ["Groz", {"name": "Orque pâle", "hp_max": 32}, "Orque gris", "Orque vert"]}})
        self.db.upsert_story_node(self.cid, {"node_key": "test_lointain", "status": "available", "location_id": "ailleurs",
            "encounter": {"enemies": ["Dragon rouge"]}})
        self.dice(16)
        result = await self.says("J'attaque Groz !")
        enemies = [c for c in self.combat()["combatants"] if c["kind"] == "enemy"]
        self.assertEqual({e["name"] for e in enemies}, {"Groz", "Orque pâle", "Orque gris", "Orque vert"})
        self.assertEqual(next(e for e in enemies if e["name"] == "Orque pâle")["hp"], 32)
        self.assertLess(self.db.get_npc(chief["id"])["hp"], 60)
        self.assertTrue(any("→ Groz" in r["label"] for r in result["rolls"]))

    async def test_creature_without_npc_sheet_can_be_targeted(self):
        self.alone()
        self.db.upsert_story_node(self.cid, {"node_key": "test_gardiens", "status": "active", "location_id": self.here,
            "encounter": {"enemies": ["Automate blanc", "Automate noir"]}})
        snapshot = self.engine.get_snapshot(self.cid)
        plural = "Je lève mon bouclier et je les attaque avec mon épée."
        self.assertEqual(self.gm._read_gesture(self.cid, snapshot, plural)[0], "attack")
        for text in ("Je tire sur l'automate noir.", "Les automates nous attaquent ! Je me bats contre l'automate noir."):
            gesture, target = self.gm._read_gesture(self.cid, snapshot, text)
            self.assertEqual((gesture, target["name"]), ("attack", "Automate noir"))
        result = await self.says("Je tire un carreau sur l'automate noir.")
        self.assertEqual(len([r for r in result["rolls"] if "Initiative — Automate" in r["label"]]), 2)
        self.assertTrue(self.combat()["active"])
        self.assertEqual(self.gm._read_gesture(self.cid, result["state"], plural)[0], "attack")
        combat = self.combat()
        for c in combat["combatants"]:
            if c["kind"] == "enemy":
                c.update(hp=0, alive=False)
        self.engine._end_turn(self.cid, combat, [])
        self.assertFalse(self.gm._encounter_targets(self.engine.get_snapshot(self.cid)))


class WeightTests(Scene):
    async def test_coffee_changes_nothing(self) -> None:
        before = {n["id"]: n["relation"] for n in self.db.list_npcs(self.cid)}
        result = await self.says("Je prends un café.")
        self.assertIn("0/5, geste banal", self.prompts[0])
        self.assertEqual(before, {n["id"]: n["relation"] for n in self.db.list_npcs(self.cid)})
        self.assertFalse(self.combat().get("active"))
        self.assertFalse([f for f in result["facts"] if "Gravité" in f])

    async def test_beheading_the_king_changes_everything(self) -> None:
        self.alone()
        king = self.npc("Aldric", role="Roi de Val-d'Ombre", hp=4, ac=5)
        page, knight = self.npc("Page Tomas"), self.npc("Dame Isaure", role="Chevalier de la garde")
        self.dice(15)
        result = await self.says("Je décapite le roi.")
        self.assertFalse(self.db.get_npc(king["id"])["is_alive"])
        self.assertTrue(any("Gravité 5/5 : meurtre" in f for f in result["facts"]), result["facts"])
        names = [c["name"] for c in self.combat()["combatants"] if c["kind"] == "enemy"]
        self.assertTrue(self.combat()["active"])
        self.assertIn("Dame Isaure", names)
        self.assertTrue(any("garde" in n for n in names))
        self.assertNotEqual(self.db.get_npc(page["id"])["location_id"], self.here)
        self.assertEqual(self.rel(page), -45)
        self.assertEqual(self.rel(knight), -45)
        self.assertIn("5/5", self.prompts[0])

    async def test_scale_is_graded(self) -> None:
        self.alone()
        victim = self.npc("Odo")
        losses = []
        for text in ("Odo, tu es un imbécile.", "Je crache sur Odo.", "J'attaque Odo."):
            self.db.update_npc(victim["id"], {"relation": 0})
            self.db.update_campaign(self.cid, {"combat": {"active": False}})
            self.dice(1)
            await self.says(text)
            losses.append(-self.rel(victim))
        self.assertEqual(losses, [4, 10, 15])

    async def test_murder_before_a_witness_is_known_later(self) -> None:
        self.alone()
        victim, seer, far = self.npc("Odo", hp=3, ac=5), self.npc("Mira"), self.npc("Lointain", location_id="ailleurs")
        self.dice(15)
        await self.says("J'attaque Odo.")
        self.assertEqual((self.rel(seer), self.rel(far)), (-25, 0))
        self.assertTrue(self.db.list_social_facts(self.cid, npc_id=seer["id"]))
        self.engine.advance_world_minutes(self.cid, 15)
        self.assertTrue(any("gardes arrivent" in f for f in consequences.spread(self.engine, self.cid)))
        self.engine.advance_world_minutes(self.cid, 60)
        self.assertTrue(any("se répand" in f for f in consequences.spread(self.engine, self.cid)))
        self.assertEqual(self.rel(far), -12)
        self.assertEqual(consequences.spread(self.engine, self.cid), [])
        await self.says("Je regarde le ciel.")
        self.assertIn("RÉPUTATION DU GROUPE : dangereux", self.prompts[-1])

    async def test_hidden_theft_is_not_seen_but_a_failed_one_is(self) -> None:
        for value, seen in ((18, False), (2, True)):
            self.alone()
            owner = self.npc(f"Marchand{value}")
            self.dice(value)
            answers = iter(("[ROLL: stat=DEX skill=Discrétion dc=12 reason=Vol]", "[NARRATEUR] La bourse bouge."))

            async def stream(**_):
                yield next(answers)

            with patch.object(llama_service, "stream_chat", stream):
                await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], f"Je vole la bourse de Marchand{value}.")
            self.assertEqual(self.rel(owner) < 0, seen)

    async def test_defending_oneself_is_no_crime(self) -> None:
        self.alone()
        bandit, seer = self.npc("Rufus", hp=2, ac=5), self.npc("Mira")
        self.engine.start_combat(self.cid, [{"name": "Rufus"}])
        combat = self.combat()
        combat["combatants"].sort(key=lambda c: c["id"] != self.hero["id"])
        combat["turn_index"] = 0
        self.db.update_campaign(self.cid, {"combat": combat})
        self.dice(15)
        await self.says("J'attaque Rufus.")
        self.assertFalse(self.db.get_npc(bandit["id"])["is_alive"])
        self.assertEqual(self.rel(seer), 0)

    async def test_accomplices_react_after_a_single_deadly_blow(self) -> None:
        self.alone()
        self.npc("Chef Groz", role="Chef gobelin", hp=2, ac=5)
        self.dice(15)
        await self.says("Je tue Groz.", '[NARRATEUR] Un gobelin borgne hurle.\n[STATE] {"enemies_join": ["Gobelin borgne", "Dragon"]}')
        self.assertEqual([c["name"] for c in self.combat()["combatants"] if c["kind"] == "enemy"], ["Gobelin borgne"])

    async def test_kindness_counts_once_a_day(self) -> None:
        self.alone()
        poor = self.npc("Odo")
        for _ in range(2):
            await self.says("Je donne une couverture à Odo.")
        self.assertEqual(self.rel(poor), 5)

    async def test_undo_erases_the_consequences(self) -> None:
        self.alone()
        self.npc("Odo", hp=3, ac=5)
        seer = self.npc("Mira")
        self.dice(15)
        await self.says("J'attaque Odo.")
        self.db.pop_undo(self.cid)
        self.assertEqual(self.rel(seer), 0)
        self.assertFalse((self.db.get_campaign(self.cid)["director_meta"] or {}).get("deeds"))


class FightScene(Scene):
    def fight(self, *foes) -> None:
        self.engine.start_combat(self.cid, list(foes), first=self.hero["id"])
        combat = self.combat()
        combat["combatants"].sort(key=lambda c: (c["kind"] != "player", c["id"] != self.hero["id"]))
        combat["turn_index"], combat["map"]["blocked"] = 0, []
        self.db.update_campaign(self.cid, {"combat": combat})
        for p in (self.hero, self.friend):
            self.db.update_player(p["id"], {"hp": p["hp_max"]})

    def foe(self, name: str):
        return next(c for c in self.combat()["combatants"] if c["name"] == name)

    def kill(self, name: str) -> None:
        combat = self.combat()
        next(c for c in combat["combatants"] if c["name"] == name).update(hp=0, alive=False)
        self.db.update_campaign(self.cid, {"combat": combat})

    def pass_round(self) -> list[str]:
        notes = []
        for p in (self.hero, self.friend):
            notes += self.engine.execute_player_combat_action(self.cid, p["id"], "defend")[1]
        return notes


class CrowdTests(FightScene):
    """Une agression en pleine rue : la victime est à côté, les passants sont dessinés sans gêner personne."""

    def crowd(self) -> dict[str, dict]:
        return {b["name"]: b for b in self.engine.get_snapshot(self.cid)["combat"]["map"]["bystanders"]}

    async def test_victim_is_close_and_passers_by_stand_aside(self) -> None:
        self.alone()
        self.npc("Odo", hp=60, hp_max=60, met_by_party=True)
        self.npc("Mira", met_by_party=True)
        self.npc("Ombre", met_by_party=False)
        self.dice(10)
        self.engine.start_combat(self.cid, [{"name": "Odo", "hp_max": 60}], first=self.hero["id"])
        hero, odo = self.foe(self.hero["name"]), self.foe("Odo")
        self.assertLessEqual(battle_map.distance(battle_map.pos(hero), battle_map.pos(odo)), 2)
        crowd = self.crowd()
        self.assertEqual(set(crowd), {"Mira", "Inconnu"})  # aucun nom que le groupe ne connaît pas
        self.assertNotIn("people", self.engine.get_snapshot(self.cid)["combat"]["map"])
        self.assertNotIn("Mira", [c["name"] for c in self.combat()["combatants"]])

    def test_they_never_block_the_way(self) -> None:
        self.alone()
        self.npc("Mira", met_by_party=True)
        self.fight({"name": "Brute", "hp_max": 60})
        spot = (self.crowd()["Mira"]["x"], self.crowd()["Mira"]["y"])
        combat = self.combat()
        me = next(c for c in combat["combatants"] if c["id"] == self.hero["id"])
        me.update(x=spot[0] - 1, y=spot[1])
        self.db.update_campaign(self.cid, {"combat": combat})
        self.assertIn(list(spot), self.engine.get_snapshot(self.cid)["combat"]["map"]["reach"])
        self.engine.move_fighter(self.cid, self.hero["id"], *spot)
        self.assertNotEqual((self.crowd()["Mira"]["x"], self.crowd()["Mira"]["y"]), spot)  # elle s'écarte

    async def test_who_joins_starts_from_their_place_and_who_flees_is_gone(self) -> None:
        self.alone()
        self.npc("Odo", hp=60, hp_max=60, ac=5, met_by_party=True)
        self.npc("Garde Brun", role="Garde", met_by_party=True)
        self.npc("Pip", personality="Peureux.", met_by_party=True)
        self.npc("Mira", met_by_party=True)
        self.dice(10)
        seats = {}
        enlist = self.engine.enlist

        def spy(*a, **k):
            seats.update(self.db.get_campaign(self.cid)["combat"]["map"]["people"])
            return enlist(*a, **k)

        with patch.object(self.engine, "enlist", spy):
            await self.says("J'attaque Odo.")
        guard = self.foe("Garde Brun")
        self.assertEqual(list(battle_map.pos(guard)), seats[guard["id"]])
        self.assertEqual(set(self.crowd()) - {"Pip"}, {"Mira"})
        pip = next(n for n in self.db.list_npcs(self.cid) if n["name"] == "Pip")
        self.assertEqual("Pip" in self.crowd(), pip["location_id"] == self.here)

    def test_every_crowded_map_stays_fair(self) -> None:
        for _ in range(40):
            combat = {"combatants": [{"id": "h", "kind": "player", "hp": 9}, {"id": "e", "kind": "enemy", "hp": 9}]}
            people = [f"p{i}" for i in range(12)]
            battle_map.ensure(combat, "Rue", "", people, ("h", ["e"]))
            cells = [*battle_map.bystanders(combat, people, {"p3"}).values(), *map(battle_map.pos, combat["combatants"]),
                     *map(tuple, combat["map"]["blocked"])]
            self.assertEqual(len(cells), len(set(cells)))
            self.assertEqual(len(battle_map.approach(combat, *combat["combatants"], 1)), 1)


class ImprovisedPlaceTests(Scene):
    """Le MJ ouvre une ruelle qui n'était pas prévue : le groupe y est vraiment, et la carte de combat aussi."""

    def answer(self, name: str) -> str:
        return (f'[NARRATEUR] Vous y êtes.\n[STATE] {{"move_to_location": "{name}", "new_locations": '
                f'[{{"name": "{name}", "description": "Des murs hauts et une flaque."}}], "elapsed_minutes": 2}}')

    def place(self):
        return self.engine.get_snapshot(self.cid)["current_location"]

    async def test_the_group_and_the_map_follow(self) -> None:
        await self.says("Je vais dans la ruelle derrière.", self.answer("Ruelle des Tanneurs"))
        self.assertIn("new_locations", self.prompts[0])
        self.assertEqual(self.place()["name"], "Ruelle des Tanneurs")
        self.engine.start_combat(self.cid, [{"name": "Bandit"}])
        self.assertEqual(self.combat()["map"]["theme"], "ville")
        self.assertTrue(self.engine.can_travel(self.cid, self.here)[0])

    async def test_no_new_place_without_a_reason(self) -> None:
        count = len(self.db.list_locations(self.cid))
        await self.says("J'observe la salle.", self.answer("Ruelle des Tanneurs"))
        self.assertEqual(self.place()["id"], self.here)
        with patch.object(self.engine.director, "is_sealed", lambda _cid, l: "Moulin" in l["name"]):
            self.db.upsert_location(self.cid, {"name": "Le Moulin Interdit", "discovered": False})
            await self.says("Je vais au moulin.", self.answer("Cave du Moulin"))
        self.assertEqual(self.place()["id"], self.here)
        self.engine.start_combat(self.cid, [{"name": "Bandit", "hp_max": 60}], first=self.hero["id"])
        await self.says("Je vais dans la ruelle.", self.answer("Ruelle des Tanneurs"))
        self.assertEqual(self.place()["id"], self.here)
        self.assertEqual(len(self.db.list_locations(self.cid)), count + 1)


class MoraleTests(FightScene):
    def gang(self) -> None:
        self.fight({"name": "Chef Groz", "hp_max": 9}, {"name": "Gobelin roux", "hp_max": 20}, {"name": "Gobelin gris", "hp_max": 20})
        self.kill("Chef Groz")

    def test_leader_killed_they_run_then_vanish(self) -> None:
        self.gang()
        self.dice(3)
        notes = self.pass_round()
        self.assertTrue(any("Le meneur" in n for n in notes))
        self.assertEqual(self.foe("Gobelin roux")["x"], battle_map.WIDTH - 1)
        self.assertTrue(self.combat()["active"])  # on peut encore les arrêter
        self.pass_round()
        self.assertTrue(self.foe("Gobelin roux")["fled"])
        self.assertFalse(self.combat()["active"])

    def test_leader_killed_they_take_revenge(self) -> None:
        self.gang()
        self.dice(19)
        self.assertTrue(any("venger" in n for n in self.pass_round()))
        self.assertEqual(self.foe("Gobelin roux")["attack_bonus"], 5)

    def test_cornered_foe_surrenders(self) -> None:
        self.gang()
        combat = self.combat()
        hero = next(c for c in combat["combatants"] if c["id"] == self.hero["id"])
        next(c for c in combat["combatants"] if c["name"] == "Gobelin roux").update(x=hero["x"] + 1, y=hero["y"])
        self.db.update_campaign(self.cid, {"combat": combat})
        self.dice(3)
        self.assertTrue(any("se rend à" in n for n in self.pass_round()))
        self.assertIn(self.foe("Gobelin roux")["id"], self.engine.captives(self.cid))

    def test_undead_never_break(self) -> None:
        self.fight({"name": "Chef Groz", "hp_max": 9}, {"name": "Squelette", "hp_max": 20})
        self.kill("Chef Groz")
        self.dice(1)
        self.assertFalse(any("craque" in n for n in self.pass_round()))

    async def test_words_can_scare(self) -> None:
        self.fight({"name": "Gobelin roux", "hp_max": 20}, {"name": "Gobelin gris", "hp_max": 20})
        self.dice(18)
        result = await self.says("Je hurle pour les intimider.")
        self.assertTrue(any("hésitent" in f for f in result["facts"]))


class UnderstandingTests(FightScene):
    async def test_spoken_distance(self) -> None:
        for text, meters in (("J'avance de 5 mètres.", 4.5), ("J'avance de trois mètres.", 3), ("J'avance.", 7.5)):
            self.db.update_campaign(self.cid, {"combat": {"active": False}})
            self.fight({"name": "Brute", "hp_max": 60})
            start = battle_map.pos(next(c for c in self.combat()["combatants"] if c["id"] == self.hero["id"]))
            await self.says(text)
            end = battle_map.pos(next(c for c in self.combat()["combatants"] if c["id"] == self.hero["id"]))
            self.assertEqual(battle_map.distance(start, end) * 1.5, meters, text)

    async def test_free_words_take_the_turn(self) -> None:
        for text, sign in (("Je lui donne un coup d'épée.", "Attaque ("), ("Je lui mets un coup de poing.", "mains nues"),
                           ("Je balance ma torche au visage de la brute.", "Objet lancé"), ("Je tire de nouveau.", "Attaque ("),
                           ("Je bois ma potion.", "Soin"), ("Je soigne Lyana.", "Soin")):
            self.db.update_campaign(self.cid, {"combat": {"active": False}})
            self.fight({"name": "Brute", "hp_max": 60})
            self.db.update_player(self.friend["id"], {"hp": 5})
            self.db.update_player(self.hero["id"], {"hp": 9})
            result = await self.says(text)
            self.assertTrue(any(sign in r["label"] for r in result["rolls"]), (text, result["facts"]))
            self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.friend["id"], text)

    async def test_spells_need_a_caster(self) -> None:
        self.fight({"name": "Brute", "hp_max": 60})
        result = await self.says("Je lance une boule de feu sur la brute.")
        self.assertTrue(any("n'est pas magicien" in f for f in result["facts"]))
        self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.hero["id"])
        self.db.update_player(self.hero["id"], {"archetype": "Mage"})
        result = await self.says("Je lance une boule de feu sur la brute.")
        self.assertTrue(any("Attaque (Trait de feu)" in r["label"] for r in result["rolls"]))

    def test_dictation_without_commas(self) -> None:
        jeremy = {"id": "j", "name": "Jeremy Wurst", "role": "Fils de fermier"}
        gobs = [{"id": "a", "name": "Vrik", "role": "Chaman gobelin"}, {"id": "b", "name": "Voleur Ricalu", "role": ""}]
        for text, foes, held, fight, wanted in (
            ("Je l'égorge ses inepties ne m'interesse pas", [jeremy], {"j"}, False, "execute"),
            ("Je ne l'égorge pas", [jeremy], {"j"}, False, ""),
            ("Je veux qu'il ne parle plus", [jeremy], set(), False, ""),
            ("Je charge avec ma H dégainée et je tente de décapiter un des deux goblins.", gobs, set(), True, "attack"),
            ("je tire de nouveau", [jeremy], set(), True, "attack"),
            ("Je tire sur la corde.", gobs, set(), True, ""), ("Je frappe à la porte.", gobs, set(), True, ""),
            ("Je lui donne un coup de main.", [jeremy], set(), False, ""),
            ("Je jette un coup d'œil sur Jeremy.", [jeremy], set(), False, ""),
        ):
            self.assertEqual(combat_intent.read(text, foes, foes[0]["id"], held, fighting=fight)[0], wanted, text)
        self.assertEqual(combat_intent.moves("Je me rends."), "")
        self.assertEqual(combat_intent.moves("Je me rends à la tour."), "move")


class CorrectionTests(FightScene):
    """Défauts vus en jouant avec le vrai Qwen."""

    def conds(self, player) -> list[str]:
        return self.db.get_player(player["id"])["conditions"]

    async def test_surrender_ends_the_fight_and_has_a_price(self) -> None:
        self.fight({"name": "Garde", "hp_max": 20})
        self.dice(15)
        first = await self.says("Je me rends.")
        self.assertTrue(self.combat()["active"])  # Lyana se bat encore
        self.assertFalse(any(f.startswith("🩸 Garde frappe " + self.hero["name"]) for f in first["facts"]))
        self.db.update_player(self.friend["id"], {"hp": 20})
        self.hero, self.friend = self.friend, self.hero
        result = await self.says("Je me rends aussi.")
        self.assertFalse(self.combat()["active"])
        self.assertTrue(any("prisonnier de Garde" in f for f in result["facts"]), result["facts"])
        self.assertIn("Prisonnier", self.conds(self.hero))
        self.assertFalse(any("VICTOIRE" in f for f in result["facts"]))
        await self.says("Je regarde mes gardiens.")
        self.assertIn("[REDDITION]", self.prompts[-1])
        self.assertIn("PRISONNIER :", self.prompts[-1])
        self.assertTrue(self.engine.release(self.cid, self.hero["id"]))
        self.assertNotIn("Prisonnier", self.conds(self.hero))

    async def test_whole_group_yields_and_escape_needs_a_success(self) -> None:
        self.fight({"name": "Garde", "hp_max": 20})
        await self.says("Nous nous rendons.")
        self.assertFalse(self.combat()["active"])
        self.assertIn("Prisonnier", self.conds(self.friend))
        for value, free in ((2, False), (18, True)):
            self.dice(value)
            answers = iter(("[ROLL: stat=DEX skill=Discrétion dc=12 reason=Évasion]", "[NARRATEUR] Les liens bougent."))

            async def stream(**_):
                yield next(answers)

            with patch.object(llama_service, "stream_chat", stream):
                await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], "Je me détache de mes liens.")
            self.assertEqual("Prisonnier" not in self.conds(self.hero), free)

    async def test_the_undead_take_no_prisoners(self) -> None:
        self.fight({"name": "Squelette", "hp_max": 20})
        result = await self.says("Je me rends.")
        self.assertTrue(any("pas de quartier" in f for f in result["facts"]))
        self.assertTrue(self.combat()["active"])

    def test_yield_words(self) -> None:
        for text, wanted in (("Je me rends.", "one"), ("On se rend !", "all"), ("Je dépose les armes.", "one"),
                             ("Je me rends à la forge.", ""), ("Je me rends compte du danger.", ""), ("Je ne me rends pas.", ""),
                             ("Je me rends aux gardes.", "one"), ("Je jette mon arme sur le garde.", "")):
            self.assertEqual(combat_intent.yields(text), wanted, text)

    async def test_murder_pays_nothing_but_monsters_do(self) -> None:
        for name, role, paid in (("Aldric", "Roi", False), ("Vrik", "Chaman gobelin", True), ("Rufus", "Bandit", True)):
            self.alone()
            self.db.update_campaign(self.cid, {"combat": {"active": False}, "director_meta": {}})
            self.npc(name, role=role, hp=1, ac=5)
            before = self.db.get_player(self.hero["id"])
            self.dice(15)
            result = await self.says(f"J'attaque {name}.")
            after = self.db.get_player(self.hero["id"])
            self.assertEqual((after["xp"], after["gold"]) != (before["xp"], before["gold"]), paid, result["facts"])

    async def test_each_goblin_speaks_under_its_own_name(self) -> None:
        self.fight({"name": "Gobelin gris", "hp_max": 20}, {"name": "Gobelin roux", "hp_max": 20}, {"name": "Chef Groz", "hp_max": 9})
        self.kill("Chef Groz")
        result = await self.says("Je dis bonjour.", "[PNJ:Gobelin roux|rage] Je vais te tuer !\n[PNJ:Chef Groz|rage] Je suis vivant !\n"
                                                    "[PNJ:Gobelin borgne|rage] Et moi, je te mords !")
        self.assertEqual([m["speaker_name"] for m in result["messages"]], ["Gobelin roux", "Gobelin borgne"])

    async def test_the_named_goblin_is_the_one_hit(self) -> None:
        self.fight({"name": "Gobelin gris", "hp_max": 20}, {"name": "Gobelin roux", "hp_max": 20})
        result = await self.says("J'attaque le gobelin roux.")
        self.assertTrue(any("→ Gobelin roux" in r["label"] for r in result["rolls"]), result["facts"])

    async def test_striking_a_corpse_invents_nothing(self) -> None:
        self.fight({"name": "Gobelin gris", "hp_max": 20}, {"name": "Chef Groz", "hp_max": 9})
        self.kill("Chef Groz")
        result = await self.says("J'attaque le chef Groz.")
        self.assertEqual(result["rolls"], [])
        self.assertTrue(any("est déjà mort" in f for f in result["facts"]))
        self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.hero["id"])
        self.assertIn("PERSONNE N'A FRAPPÉ LES HÉROS", self.prompts[-1])

    async def test_words_never_stick_together(self) -> None:
        async def stream(**_):
            for token in ("[NARRATEUR] Les gardes se lèvent ", "et la porte claque."):
                yield token

        with patch.object(llama_service, "stream_chat", stream):
            result = await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], "Je regarde la salle.")
        self.assertIn("se lèvent et la porte", result["messages"][0]["text"])


class FaithfulTests(FightScene):
    HIT = "⚔️ Lyana touche Gobelin roux avec Dagues (jet 11 vs CA 11) et inflige 9 dégâts (3/12 PV restants)."
    MISS = "🛡️ Lyana attaque Gobelin roux avec Dagues (jet 5 vs CA 11) mais le coup est paré ou esquivé."
    HURT = "🩸 Gobelin gris frappe Thorin (jet 25 vs CA 16) et inflige 6 dégâts (22/28 PV)."

    def watch(self, *facts):
        return blows.Watch(list(facts), ["Thorin", "Lyana"], ["Gobelin gris", "Gobelin roux"], True)

    def test_a_hit_is_never_told_as_a_miss(self) -> None:
        told = "Lyana se jette vers le gobelin roux — mais son arme fend l'air vide."
        self.assertEqual(self.watch(self.HIT, self.HURT).fix(told), "Le coup de Lyana porte et blesse Gobelin roux.")
        self.assertEqual(self.watch(self.MISS).fix(told), told)
        true = "La hache fend l'air et s'enfonce dans la poitrine du gobelin roux."
        self.assertEqual(self.watch(self.HIT).fix(true), true)

    def test_a_miss_is_never_told_as_a_wound(self) -> None:
        told = "La dague de Lyana entaille le bras du gobelin roux."
        self.assertEqual(self.watch(self.MISS).fix(told), "Le coup de Lyana manque Gobelin roux.")
        self.assertEqual(self.watch(self.HIT).fix(told), told)

    def test_no_invented_blow_on_a_hero(self) -> None:
        told = "La massue du roux percute l'épaule de Thorin."
        self.assertEqual(self.watch(self.HIT).fix(told), "")
        self.assertEqual(self.watch(self.HURT).fix(told), told)
        for kept in ("Le gobelin roux va frapper Thorin.", "Thorin frappe le gobelin roux.", "Le roux recule d'un pas.",
                     "Le gobelin gris lève sa massue vers Thorin."):
            self.assertEqual(self.watch(self.HIT).fix(kept), kept)

    def test_mixed_blows_are_not_confused(self) -> None:
        missed = "💨 Gobelin gris attaque Thorin (jet 8 vs CA 16) mais manque son coup !"
        told = "Thorin esquive la massue du gris."
        self.assertEqual(self.watch(self.HIT, missed).fix(told), told)

    async def test_the_table_hears_the_truth(self) -> None:
        self.fight({"name": "Brute", "hp_max": 60, "ac": 5})
        self.dice(15)
        result = await self.says("J'attaque la brute.", f"[NARRATEUR] L'arme de {self.hero['name']} fend le vide. La salle retient son 声明souffle.")
        text = " ".join(m["text"] for m in result["messages"])
        self.assertIn("porte et blesse Brute", text)
        self.assertNotIn("vide", text)
        self.assertIn("retient son souffle", text)
        self.assertIn("COUPS DE CE TOUR", self.prompts[-1])

    async def test_a_prisoner_does_not_walk_away(self) -> None:
        self.engine.imprison(self.cid, [self.hero["id"]], "la garde")
        for text, value, free in (("Je regarde mes liens.", 18, False), ("Je suis les gardes.", 18, False),
                                  ("Je pars à la forge.", 2, False), ("Je romps mes liens.", 18, True)):
            self.dice(value)
            result = await self.says(text)
            self.assertEqual("Prisonnier" not in self.db.get_player(self.hero["id"])["conditions"], free, (text, result["facts"]))


class RealTrialTests(FightScene):
    """Deuxième essai avec le vrai Qwen."""

    async def test_a_story_told_by_a_goblin_goes_to_the_narrator(self) -> None:
        self.fight({"name": "Gobelin gris", "hp_max": 20})
        result = await self.says("Je dis bonjour.", "[PNJ:Gobelin gris|rage] Le bras du gris tremble de colère.\n"
                                                    "[PNJ:Gobelin gris|rage] Je vais te manger, sale goblin !")
        self.assertEqual([(m["role"], m["text"]) for m in result["messages"]],
                         [("narrator", "Le bras du gris tremble de colère."), ("npc", "Je vais te manger, sale gobelin !")])

    async def test_an_escape_cancels_the_dungeon(self) -> None:
        self.engine.imprison(self.cid, [self.hero["id"]], "la garde")
        self.dice(18)
        result = await self.says("Je romps mes liens.")
        self.assertTrue(any("il est libre" in f for f in result["facts"]))
        self.assertNotIn("[REDDITION]", self.prompts[-1])


class TruceTests(Scene):
    """Un groupe qui baisse les armes devant un innocent met fin au combat."""

    async def test_lowering_weapons_ends_an_assault(self) -> None:
        self.alone()
        bard = self.npc("Lubin", role="Barde", hp=60, hp_max=60)
        await self.says("J'attaque Lubin.")
        self.assertTrue(self.db.get_campaign(self.cid)["combat"]["active"])
        self.assertIn("Choqué", self.db.get_npc(bard["id"])["mood"])
        result = await self.says("Je range mon arme.")
        self.assertFalse(self.db.get_campaign(self.cid)["combat"]["active"])
        self.assertTrue(any("le combat cesse" in f for f in result["facts"]))

    async def test_monsters_do_not_stop(self) -> None:
        self.alone()
        self.engine.start_combat(self.cid, [{"name": "Gobelin", "hp_max": 60}], first=self.hero["id"])
        await self.says("Je range mon arme.")
        self.assertTrue(self.db.get_campaign(self.cid)["combat"]["active"])


class RepetitionTests(unittest.TestCase):
    def test_same_idea_in_other_words(self) -> None:
        said = [_ideas("Quarante-deux rangées de choux piétinées cette nuit, et mon père m'accuse.")]
        self.assertTrue(_same_idea("Mon père m'accuse, la nuit, pour quarante-deux rangées de choux piétinés.", said))
        self.assertFalse(_same_idea("J'ai vu Jessica marcher vers le ruisseau avec les mains tendues.", said))

    def test_worn_topics_unless_asked(self) -> None:
        npc = [{"id": "j", "name": "Jeremy"}]
        messages = [{"role": "npc", "speaker_id": "j", "text": f"Encore des rangées piétinées, {i}."} for i in range(4)]
        self.assertIn("rangées", _worn_topics(npc, messages, "Que fais-tu là ?", set()))
        self.assertNotIn("rangées", _worn_topics(npc, messages, "Combien de rangées sont piétinées ?", set()))


if __name__ == "__main__":
    unittest.main()
