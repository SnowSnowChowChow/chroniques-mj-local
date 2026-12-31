"""Partie jouée à six : chaque test reprend un défaut entendu à table, avec des noms neutres."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene  # noqa: E402

from backend import blows, brevity, combat_intent, consequences, ending, gm_orchestrator, party, visible  # noqa: E402
from backend.gm_orchestrator import _not_french  # noqa: E402


class BlowTests(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        self.dice(15)

    async def test_free_words_really_wound(self) -> None:
        for text in ("J'enfonce la torche dans Aubin.", "Attaque Aubin, je lui enfonce ma dague dans l'œil, encore une fois.",
                     "Je découpe Aubin en deux.", "Plante ma dague dans le crâne d'Aubin.", "Je lance ma dague dans l'œil d'Aubin."):
            self.db.update_campaign(self.cid, {"combat": {"active": False}, "director_meta": {}})
            victim = self.npc("Aubin", hp=60, hp_max=60, ac=8)
            result = await self.says(text)
            self.assertLess(self.db.get_npc(victim["id"])["hp"], 60, (text, result["facts"]))
            self.db.update_npc(victim["id"], {"is_alive": False, "name": "Ancien"})

    async def test_a_body_part_points_to_the_last_named_foe(self) -> None:
        gesture, target = combat_intent.read("Je me décale pour prendre Aubin de côté et je visse sa tête avec mon maillet.",
                                             [{"id": "a", "name": "Aubin"}, {"id": "b", "name": "Marthe"}])
        self.assertEqual((gesture, (target or {}).get("id")), ("attack", "a"))

    async def test_a_roll_asked_for_a_blow_becomes_an_attack(self) -> None:
        victim = self.npc("Aubin", hp=60, hp_max=60, ac=8)
        result = await self.says("Je lui fous mon bâton où je pense.",
                                 "[ROLL: stat=FOR skill=Mêlée dc=12 reason=Frapper Aubin avec le bâton]")
        self.assertLess(self.db.get_npc(victim["id"])["hp"], 60, result["facts"])

    async def test_a_threat_strikes_nobody(self) -> None:
        marthe, aubin = self.npc("Marthe"), self.npc("Aubin")
        self.db.add_message(self.cid, {"role": "npc", "speaker_id": aubin["id"], "speaker_name": "Aubin", "location_id": self.here, "text": "Non."})
        await self.says("Je tente d'intimider Marthe avec mon couteau et la somme de tout me dire ou je l'égorge.")
        self.assertFalse(self.combat().get("active"))
        self.assertEqual([self.db.get_npc(n["id"])["hp"] for n in (marthe, aubin)], [10, 10])

    async def test_ordinary_words_are_not_blows(self) -> None:
        people = [{"id": "a", "name": "Aubin"}]
        for text in ("Je jette un œil dans la chambre d'Aubin.", "Je découpe le pain pour la table.", "J'enfonce la porte d'Aubin.",
                     "Je menace d'égorger Aubin.", "Garde, tue Aubin."):
            self.assertEqual(combat_intent.read(text, people)[0], "", text)

    async def test_a_bystander_can_be_attacked_during_a_fight(self) -> None:
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60}])
        fight = self.combat()
        fight["combatants"].sort(key=lambda c: c["id"] != self.hero["id"])
        self.db.update_campaign(self.cid, {"combat": {**fight, "turn_index": 0}})
        victim = self.npc("Aubin", hp=60, hp_max=60, ac=8)
        result = await self.says("J'attaque Aubin !")
        self.assertIn(victim["id"], [c["id"] for c in self.combat()["combatants"]], result["facts"])
        self.assertTrue(any("Gravité" in f for f in result["facts"]), result["facts"])

    async def test_out_of_reach_is_told_and_no_hit_is_invented(self) -> None:
        facts = ["👣 Thorin se déplace de 9 m vers Brute.", "📏 Brute est encore à 6 m de Thorin : trop loin pour l'atteindre ce tour-ci."]
        self.assertIn("trop loin", blows.orders(facts))
        self.assertIn("trop loin", blows.describe(facts))
        watch = blows.Watch(facts, ["Thorin"], ["Brute"], True)
        self.assertEqual(watch.fix("La lame de Thorin frappe Brute en pleine poitrine."), "")
        self.assertTrue(watch.fix("Thorin court vers la brute."))
        missed = blows.Watch(["🛡️ Thorin attaque Brute avec Torche (jet 7 vs CA 12) mais le coup est paré ou esquivé."], ["Thorin"], ["Brute"], True)
        line = "Thorin s'approche de Brute et enfonce la flamme contre sa poitrine."
        self.assertNotEqual(missed.fix(line), line)

    async def test_nobody_dies_in_words_only(self) -> None:
        self.npc("Marthe")
        result = await self.says("Je la regarde.", "[NARRATEUR] Le vent souffle. Marthe s'affaisse, sans vie. Une chope roule.")
        self.assertNotIn("Marthe", " ".join(m["text"] for m in result["messages"]))


class ThreatTests(Scene):
    """Une menace se joue aux dés, puis chacun répond selon son caractère."""

    def setUp(self) -> None:
        super().setUp()
        self.alone()

    async def threat(self, dice: int, text: str = "Je menace Aubin avec ma dague.", **npc):
        self.dice(dice)
        npc = self.npc("Aubin", hp=60, hp_max=60, **npc)
        return self.db.get_npc(npc["id"]), await self.says(text)

    async def test_a_fighter_strikes_back(self) -> None:
        _, result = await self.threat(1, role="Mercenaire")
        self.assertTrue(self.combat().get("active"), result["facts"])

    async def test_a_coward_runs(self) -> None:
        npc, _ = await self.threat(1, role="Commis", personality="Peureux.")
        self.assertFalse(self.combat().get("active"))
        self.assertNotEqual(self.db.get_npc(npc["id"])["location_id"], self.here)

    async def test_a_villager_calls_for_help(self) -> None:
        _, result = await self.threat(1)
        self.assertTrue(any("appelle à l'aide" in f for f in result["facts"]), result["facts"])

    async def test_a_good_threat_makes_anyone_yield(self) -> None:
        npc, result = await self.threat(20, "Parle Aubin, ou je t'égorge.", role="Mercenaire")
        self.assertTrue(any("cède" in f for f in result["facts"]), result["facts"])
        self.assertFalse(self.combat().get("active"))
        self.assertEqual(self.db.get_npc(npc["id"])["hp"], 60)

    async def test_a_slap_angers_a_fighter(self) -> None:
        _, result = await self.threat(1, "Je mets une gifle à Aubin.", role="Mercenaire")
        self.assertTrue(self.combat().get("active"), result["facts"])

    async def test_plain_blows_have_real_dice(self) -> None:
        for text in ("Je tape Aubin.", "Je mets une droite à Aubin.", "Je tabasse Aubin."):
            self.db.update_campaign(self.cid, {"combat": {"active": False}, "director_meta": {}})
            npc, result = await self.threat(15, text, ac=5)
            self.assertLess(self.db.get_npc(npc["id"])["hp"], 60, (text, result["facts"]))
            self.db.update_npc(npc["id"], {"is_alive": False, "name": "Ancien"})

    def test_friendly_words_are_not_blows(self) -> None:
        for text in ("Je tape sur l'épaule d'Aubin.", "Je tape à la porte d'Aubin.", "Je range ma dague.", "Je sors ma dague."):
            self.assertEqual(combat_intent.read(text, [{"id": "a", "name": "Aubin"}])[0], "", text)
            self.assertFalse(combat_intent.threatens(text), text)

    async def test_the_attack_button_may_aim_at_a_friend(self) -> None:
        self.dice(15)
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60}], first=self.hero["id"])
        before = self.db.get_player(self.friend["id"])["hp"]
        result = await self.says(f"J'attaque {self.friend['name']} !", action_type="combat_attack", target_id=self.friend["id"])
        self.assertLess(self.db.get_player(self.friend["id"])["hp"], before, result["facts"])


class HeroTests(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        self.dice(15)
        self.first = self.friend["name"].split()[0]

    def sheet(self, who):
        return self.db.get_player(who["id"])

    async def test_a_hero_hit_loses_his_own_hit_points(self) -> None:
        before = self.sheet(self.friend)["hp"]
        result = await self.says(f"Je donne un coup d'épée à {self.first}.")
        self.assertLess(self.sheet(self.friend)["hp"], before, result["facts"])
        self.assertFalse(self.combat().get("active"))

    async def test_a_hero_never_becomes_an_enemy(self) -> None:
        for name in (self.first, self.friend["name"]):
            self.engine.start_combat(self.cid, [{"name": name}])
            self.assertFalse(self.combat().get("active"))
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60}])
        self.engine.join_combat(self.cid, [self.friend["name"]], f"{self.friend['name']} se retourne.")
        self.engine.enlist(self.cid, [{"name": self.first}], "test")
        self.assertEqual([c["name"] for c in self.combat()["combatants"] if c["kind"] == "enemy"], ["Brute"])

    async def test_a_downed_hero_is_alive_and_gets_up(self) -> None:
        self.db.update_player(self.friend["id"], {"hp": 1})
        result = await self.says(f"J'attaque {self.first}.", f"[NARRATEUR] Le coup porte. {self.first} est mort.")
        self.assertEqual(self.sheet(self.friend)["hp"], 0)
        self.assertTrue(any("INCONSCIENT" in f for f in result["facts"]))
        self.assertIn("VIVANT", self.prompts[-1])
        for _ in range(3):
            await self.says("Je regarde le feu.")
        self.assertEqual(self.sheet(self.friend)["hp"], 1)

    async def test_gold_and_objects_reach_the_other_sheet(self) -> None:
        self.db.update_player(self.hero["id"], {"gold": 12})
        self.db.update_player(self.friend["id"], {"gold": 3, "inventory": [{"name": "Carnet", "kind": "misc", "quantity": 1}]})
        await self.says(f"Je donne tout mon argent à {self.first} et je m'assois.",
                        '[NARRATEUR] La bourse change de mains.\n[STATE] {"player_updates":[{"gold_delta":-11}]}')
        self.assertEqual((self.sheet(self.hero)["gold"], self.sheet(self.friend)["gold"]), (0, 15))
        await self.says(f"Je prends le carnet des mains de {self.first}.")
        self.assertIn("Carnet", [i["name"] for i in self.sheet(self.hero)["inventory"]])
        self.assertEqual(self.sheet(self.friend)["inventory"], [])
        await self.says("Brûle le carnet.")
        self.assertNotIn("Carnet", [i["name"] for i in self.sheet(self.hero)["inventory"]])

    async def test_a_kiss_is_not_a_gift(self) -> None:
        gold = self.sheet(self.hero)["gold"]
        self.assertEqual(party.exchange(self.db, self.sheet(self.hero), self.db.list_players(self.cid), f"Je donne un coup à {self.first}."), [])
        self.assertEqual(party.exchange(self.db, self.sheet(self.hero), self.db.list_players(self.cid), f"Je ne donne pas mon or à {self.first}."), [])
        self.assertEqual(self.sheet(self.hero)["gold"], gold)

    async def test_no_potion_is_wasted(self) -> None:
        bag = self.sheet(self.hero)["inventory"]
        result = await self.says("Je bois ma potion.")
        self.assertEqual(self.sheet(self.hero)["inventory"], bag, result["facts"])

    def test_dictation(self) -> None:
        self.assertEqual(party.heard("Garde, tu es Robert.", ["Robert"]), "Garde, tue Robert.")
        self.assertEqual(party.heard("Dis, tu es Robert ?", ["Robert"]), "Dis, tu es Robert ?")
        self.assertEqual(party.heard("Je sais que tu es Robert.", ["Robert"]), "Je sais que tu es Robert.")


class PlaceTests(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        self.cave = self.db.upsert_location(self.cid, {"name": "Le Puits Sec", "danger_level": 3, "discovered": True, "connections": [self.here]})
        self.hall = self.db.upsert_location(self.cid, {"name": "La Rotonde", "danger_level": 3, "discovered": True, "connections": [self.cave["id"]]})

    def place(self) -> str:
        return self.db.get_campaign(self.cid)["current_location_id"]

    async def test_a_named_place_is_reached_even_if_the_model_forgets(self) -> None:
        await self.says("On va au puits et je regarde ce qui a changé.")
        self.assertEqual(self.place(), self.cave["id"])
        await self.says("On va à la rotonde.")
        self.assertEqual(self.place(), self.hall["id"])

    async def test_leaving_the_cave_goes_back_among_people(self) -> None:
        self.db.update_location(self.here, {"danger_level": 1}) if hasattr(self.db, "update_location") else self.db.upsert_location(
            self.cid, {**self.db.get_location(self.here), "danger_level": 1})
        self.db.update_campaign(self.cid, {"current_location_id": self.hall["id"]})
        await self.says("On s'en va de là, on retourne à la ville.")
        self.assertEqual(self.place(), self.here)

    async def test_a_question_moves_nobody(self) -> None:
        await self.says("Est-ce qu'on va à la rotonde ?")
        await self.says("Je ne vais pas à la rotonde.")
        self.assertEqual(self.place(), self.here)

    async def test_someone_next_door_answers_and_is_here(self) -> None:
        n = self.npc("Gervais", location_id=self.cave["id"], met_by_party=True)
        res = await self.says("J'interroge Gervais sur son départ.", "[NARRATEUR] Gervais avance.\n[PNJ:Gervais|calme] Je suis parti tôt.")
        self.assertIn("Gervais", [m["speaker_name"] for m in res["messages"]])
        self.assertEqual(self.db.get_npc(n["id"])["location_id"], self.here)

    async def test_someone_far_away_stays_there(self) -> None:
        n = self.npc("Gervais", location_id=self.hall["id"], met_by_party=True)
        res = await self.says("J'interroge Gervais sur son départ.", "[PNJ:Gervais|calme] Je suis parti tôt.")
        self.assertNotIn("Gervais", [m["speaker_name"] for m in res["messages"]])
        self.assertEqual(self.db.get_npc(n["id"])["location_id"], self.hall["id"])

    async def test_the_group_chooses_its_way(self) -> None:
        for name in ("La Galerie Basse", "La Crypte Bleue"):
            made = self.db.upsert_location(self.cid, {"name": name, "danger_level": 3, "discovered": False, "connections": []})
            here = self.db.get_location(self.cave["id"])
            self.db.upsert_location(self.cid, {**here, "connections": [*here["connections"], made["id"]]})
        self.db.update_campaign(self.cid, {"current_location_id": self.cave["id"]})
        await self.says("On avance en suivant les traces.", '[NARRATEUR] Deux passages.\n[STATE] {"move_to_location": "La Crypte Bleue"}')
        self.assertIn("PASSAGES", self.prompts[-1])
        self.assertEqual(self.place(), self.cave["id"])

    async def test_shown_ways_are_asked_only_once(self) -> None:
        for name, danger in (("La Galerie Basse", 2), ("La Crypte Bleue", 5)):
            made = self.db.upsert_location(self.cid, {"name": name, "danger_level": danger, "discovered": False, "connections": []})
            here = self.db.get_location(self.cave["id"])
            self.db.upsert_location(self.cid, {**here, "connections": [*here["connections"], made["id"]]})
        self.db.update_campaign(self.cid, {"current_location_id": self.cave["id"]})
        await self.says("On suit les traces.")
        self.assertIn("La Crypte Bleue (de loin le plus dangereux)", self.prompts[-1])
        self.assertNotIn("La Galerie Basse (de loin", self.prompts[-1])
        self.assertLessEqual({"La Crypte Bleue", "La Galerie Basse"}, {p["name"] for p in self.engine.get_snapshot(self.cid)["atlas"]["places"]})
        await self.says("On prend le passage d'où vient la lueur.", '[NARRATEUR] Le froid monte.\n[STATE] {"move_to_location": "La Crypte Bleue"}')
        self.assertEqual(self.place(), made["id"])

    async def test_nobody_calls_the_guards_from_a_cave(self) -> None:
        self.npc("Gervais", hp=40, hp_max=40, ac=5, location_id=self.cave["id"])
        self.npc("Linette", location_id=self.cave["id"])
        self.db.update_campaign(self.cid, {"current_location_id": self.cave["id"]})
        await self.says("J'attaque Gervais.")
        self.engine.stop_assault(self.cid)
        self.db.update_campaign(self.cid, {"combat": {"active": False}, "current_location_id": self.here})
        self.engine.advance_world_minutes(self.cid, 90)
        self.assertEqual(consequences.spread(self.engine, self.cid), [])

    async def test_opened_doors_and_fallen_foes_stay_so(self) -> None:
        await self.says("J'ouvre la cage de gauche.", "[NARRATEUR] La cage de gauche s'ouvre en grinçant.")
        self.engine.start_combat(self.cid, [{"name": "Rat géant", "hp_max": 4}])
        combat = self.combat()
        for c in combat["combatants"]:
            if c["kind"] == "enemy":
                c.update(hp=0, alive=False)
        combat["active"] = False
        self.db.update_campaign(self.cid, {"combat": combat})
        await self.says("Je regarde autour de moi.")
        await self.says("J'attends.")
        self.assertIn("la cage de gauche", self.prompts[-1])
        self.assertIn("DÉJÀ VAINCUS ICI : Rat géant", self.prompts[-1])

    async def test_a_whole_day_goes_by(self) -> None:
        before = self.db.get_campaign(self.cid)
        await self.says("On part pêcher toute la journée.", '[NARRATEUR] Le jour passe.\n[STATE] {"elapsed_minutes": 5}')
        after = self.db.get_campaign(self.cid)
        self.assertGreaterEqual((after["day"] - before["day"]) * 1440 + after["world_minutes"] - before["world_minutes"], 480)
        await self.says("On part pêcher toute la journée et on revient le lendemain.", "[NARRATEUR] Le jour passe.")
        later = self.db.get_campaign(self.cid)
        self.assertEqual((later["day"], later["world_minutes"]), (after["day"] + 1, 480))

    async def test_a_named_road_opens_no_fight(self) -> None:
        await self.says("On va à la rotonde.", "[COMBAT_START: reason=Agir | enemies=Zombie:14:13:3:1d6]")
        self.assertFalse(self.combat().get("active"))
        self.engine.start_combat(self.cid, [{"name": "None"}])
        self.assertFalse(self.combat().get("active"))

    async def test_a_fire_really_takes(self) -> None:
        await self.says("Je mets le feu à l'auberge.")
        self.assertIn("Le feu PREND", self.prompts[-1])


class EndingTests(Scene):
    def test_the_story_ends_when_the_culprit_died_elsewhere(self) -> None:
        lair = self.db.upsert_location(self.cid, {"name": "La Tour Creuse", "discovered": True})
        boss = self.npc("Ozgur")
        self.db.upsert_story_node(self.cid, {"node_key": "node_fin", "title": "Fin", "location_id": lair["id"], "node_type": "climax",
                                             "status": "available", "encounter": {"enemies": [{"name": "Ozgur"}, {"name": "Rat"}]}})
        self.assertEqual(self.engine.director.close_settled_finale(self.cid), ([], []))
        self.db.update_npc(boss["id"], {"is_alive": False, "hp": 0})
        _, events = self.engine.director.close_settled_finale(self.cid)
        self.assertIn("ÉPILOGUE", events[0])
        self.assertEqual(self.engine.director.close_settled_finale(self.cid), ([], []))

    def test_a_death_on_the_first_evening_settles_nothing(self) -> None:
        lair = self.db.upsert_location(self.cid, {"name": "La Tour Creuse", "discovered": False})
        boss = self.npc("Ozgur")
        node = self.db.upsert_story_node(self.cid, {
            "node_key": "node_fin", "title": "Fin", "location_id": lair["id"], "node_type": "climax", "status": "locked",
            "required_flags": ["verite"], "encounter": {"enemies": [{"name": "Ozgur"}]}})
        self.db.update_npc(boss["id"], {"is_alive": False, "hp": 0})
        for _ in range(4):
            self.assertEqual(self.engine.director.close_settled_finale(self.cid), ([], []))
            self.assertEqual(ending.settle(self.engine, self.cid), [])
        self.db.update_story_node(node["id"], {"status": "available"})  # Le groupe a compris : l'affaire se conclut.
        self.assertTrue(self.engine.director.close_settled_finale(self.cid)[1])

    def test_an_opening_scene_is_done_once_the_group_leaves_for_the_next(self) -> None:
        nxt = self.db.upsert_location(self.cid, {"name": "Le Gué", "discovered": True})
        self.db.upsert_story_node(self.cid, {"node_key": "node_a", "title": "Offre", "location_id": self.here, "node_type": "scene",
                                             "status": "active", "connected_nodes": ["node_b"]})
        self.db.upsert_story_node(self.cid, {"node_key": "node_b", "title": "Gué", "location_id": nxt["id"], "node_type": "clue", "status": "available"})
        self.engine.director.pass_scene(self.cid, self.here, nxt["id"])
        self.assertEqual(next(n["status"] for n in self.db.list_story_nodes(self.cid) if n["node_key"] == "node_a"), "resolved")


class ScreenTests(Scene):
    def test_only_results_are_shown(self) -> None:
        shown = visible.facts(["Jet de Perception pour Thorin : d20(12) +1 = 13 contre DD 10 → RÉUSSITE.", "🔎 Indice découvert (La cave) : il ment",
                               "🏷️ Fait établi : la clé.", "🚨 HORLOGE DÉCLENCHÉE — Rituel", "🧭 Nouvelle piste débloquée : La crypte.",
                               "👤 Nouveau PNJ en scène : Marthe (espionne du comte).", "⚔️ Thorin touche Brute avec Épée (jet 15 vs CA 12)."])
        self.assertEqual(len(shown), 3)
        self.assertEqual(shown[1], "👤 Nouveau PNJ en scène : Marthe.")

    def test_titles_say_nothing_before_the_truth(self) -> None:
        npc = {"role": "Barde de passage, espion du duc", "public_role": "", "secret_revealed": False}
        self.assertEqual(visible.title(npc), "Barde de passage")
        self.assertEqual(visible.title({**npc, "public_role": "Musicien"}), "Musicien")
        self.assertEqual(visible.title({**npc, "secret_revealed": True}), npc["role"])
        self.assertEqual(visible.title({**npc, "role_reveal": "duc_connu"}, {"duc_connu"}), npc["role"])
        self.assertEqual(visible.title({"role": "Spectre d'une reine"}), visible.NEUTRAL)
        self.assertEqual(visible.title({"role": "Aubergiste"}), "Aubergiste")

    def test_a_phone_never_receives_the_true_title(self) -> None:
        self.alone()
        self.npc("Marthe", role="Servante, espionne du duc", met_by_party=True)
        self.npc("Isolde", role="Spectre d'une reine")
        out = self.engine.redact_snapshot_for_player(self.engine.get_snapshot(self.cid))
        text = str({k: out[k] for k in ("npcs", "present_npcs", "combat")})
        self.assertNotIn("espionne", text)
        self.assertNotIn("Isolde", text)

    def test_a_sealed_way_gives_no_hint(self) -> None:
        self.assertNotIn("découverte", self.engine.can_travel(self.cid, "inconnu")[1])


class LengthTests(Scene):
    LONG = ("[NARRATEUR] La chaise craque sous ton poids. Le feu baisse dans l'âtre. Une goutte tombe du toit. Le chat s'étire. "
            "Dehors, un volet claque. La soupe refroidit. Quelqu'un tousse au fond.")

    async def test_a_simple_action_gets_two_whole_sentences(self) -> None:
        self.alone()
        res = await self.says("Je m'assois.", self.LONG)
        self.assertEqual([m["text"] for m in res["messages"]],
                         ["La chaise craque sous ton poids. Le feu baisse dans l'âtre."])

    async def test_the_state_after_the_cut_is_kept(self) -> None:
        self.alone()
        before = self.db.get_campaign(self.cid)["world_minutes"]
        await self.says("Je m'assois.", self.LONG + '\n[STATE] {"elapsed_minutes": 12}')
        self.assertEqual(self.db.get_campaign(self.cid)["world_minutes"], before + 12)

    async def test_the_game_master_picks_a_format(self) -> None:
        self.alone()
        res = await self.says("Je m'assois encore.", f"[FORMAT: expéditif]\n{self.LONG}")
        self.assertEqual(res["messages"][0]["text"], "La chaise craque sous ton poids. Le feu baisse dans l'âtre.")
        rich = ("[FORMAT: grande scène]\n[NARRATEUR] Un cor sonne au loin. Des cavaliers franchissent le pont. Leurs capes claquent. "
                "Les enfants courent se cacher. Un vieillard tombe à genoux. La reine lève la main.")
        res = await self.says("Je tends la main.", rich)
        self.assertEqual(res["messages"][0]["text"], rich.split("] ", 1)[1].split("[NARRATEUR] ")[-1])

    async def test_thoughts_never_reach_the_table(self) -> None:
        async def stream():
            for token in ("<thi", "nk>Le coupable", " est Aubin</th", "ink>[FOR", "MAT: normal]\n[NARR", "ATEUR] Il pleut."):
                yield token
        budget = brevity.Budget(free=True)
        self.assertEqual("".join([t async for t in brevity.formatted(stream(), budget)]), "[NARRATEUR] Il pleut.")
        self.assertEqual(budget.sentences, 4)

    def test_shut_doors_are_understood(self) -> None:
        for text in ("La poignée ne tourne pas. Le verrou est enclenché depuis l'extérieur.", "La porte résiste, puis plus rien.",
                     "La grille refuse de s'ouvrir.", "La porte est fermée à clé."):
            self.assertTrue(party.shut(text), text)
        for text in ("Le verrou résiste une seconde, puis cède avec un claquement.", "La porte n'est pas verrouillée.",
                     "Vous franchissez le seuil. Au fond, une grille est verrouillée.", "La salle est vide.",
                     "Une autre porte est fermée à clé.", "La porte bat contre la roche. L'air est froid."):
            self.assertFalse(party.shut(text), text)

    async def test_a_shut_door_keeps_the_party_outside(self) -> None:
        self.alone()
        made = self.db.upsert_location(self.cid, {"name": "La Remise", "danger_level": 1, "discovered": True, "connections": [self.here]})
        here = self.db.get_location(self.here)
        self.db.upsert_location(self.cid, {**here, "connections": [*here["connections"], made["id"]]})
        state = '\n[STATE] {"move_to_location": "La Remise"}'
        await self.says("J'ouvre la porte.", "[NARRATEUR] La poignée ne tourne pas. Le verrou est enclenché." + state)
        self.assertEqual(self.db.get_campaign(self.cid)["current_location_id"], self.here)
        await self.says("J'ouvre la porte.", "[NARRATEUR] Le battant s'ouvre sur des caisses." + state)
        self.assertEqual(self.db.get_campaign(self.cid)["current_location_id"], made["id"])

    async def test_no_door_stops_a_known_way(self) -> None:
        self.alone()
        made = self.db.upsert_location(self.cid, {"name": "La Remise", "danger_level": 1, "discovered": True, "connections": [self.here]})
        here = self.db.get_location(self.here)
        self.db.upsert_location(self.cid, {**here, "connections": [*here["connections"], made["id"]]})
        res = await self.says("Je vais à la Remise.", "[NARRATEUR] La porte est fermée à clé. Des caisses montent jusqu'au plafond.")
        self.assertEqual(self.db.get_campaign(self.cid)["current_location_id"], made["id"])
        self.assertNotIn("clé", " ".join(m["text"] for m in res["messages"]))

    async def test_a_companion_lends_the_torch(self) -> None:
        self.db.update_player(self.friend["id"], {"inventory": [{"id": "t", "name": "Torche de résine", "kind": "misc", "quantity": 1}]})
        res = await self.says("J'allume la torche.")
        self.assertTrue(any("torche" in f and "s'allume" in f for f in res["facts"]), res["facts"])
        self.assertEqual(party.light([], "J'allume la torche."), [])

    async def test_fire_really_takes(self) -> None:
        self.npc("Aubin")
        res = await self.says("Je mets le feu à l'auberge.")
        self.assertTrue(any("Le feu prend vraiment" in f for f in res["facts"]), res["facts"])

    async def test_an_empty_answer_is_asked_again(self) -> None:
        self.alone()
        res = await self.says("Je regarde le ciel.", "[STATE] {}")
        self.assertGreaterEqual(len(self.prompts), 2)
        self.assertTrue(res["messages"])

    async def test_useless_openings_and_tics_go(self) -> None:
        self.alone()
        name = self.hero["name"].split()[0]
        res = await self.says("Je lui demande son nom.", f"[NARRATEUR] {name} s'avance et pose sa question. Sa lance baisse de deux centimètres.")
        self.assertEqual([m["text"] for m in res["messages"]], ["Sa lance baisse."])
        res = await self.says("Je regarde le ciel.", f"[NARRATEUR] {name} regarde le ciel gris.")
        self.assertEqual([m["text"] for m in res["messages"]], [f"{name} regarde le ciel gris."])
        self.assertEqual(brevity.tidy("Il recule d'un pas, puis avance d'un pas lourd."), "Il recule, puis avance d'un pas lourd.")

    def test_strong_moments_get_more_room(self) -> None:
        simple = brevity.plan("Je m'assois.", []).words
        self.assertGreater(brevity.plan("Je fouille la pièce.", []).words, simple)
        self.assertGreater(brevity.plan("J'attaque.", ["🏆 VICTOIRE !"]).words, simple)
        self.assertGreater(brevity.plan("Je vais au port.", [], arriving=True).words, simple)

    def test_a_fight_goes_straight_to_the_result(self) -> None:
        hit = "⚔️ Robert touche Gaspar avec Épée (jet 15 vs CA 12) et inflige 5 dégâts"
        plain = brevity.plan("J'attaque Gaspar.", [hit], fighting=True)
        self.assertLessEqual(plain.words, 24)
        self.assertFalse(plain.allow("npc", "Tu vas mourir."))
        self.assertIn("UNE seule phrase", plain.order())
        down = brevity.plan("J'attaque Gaspar.", [hit + " — VAINCU !"], fighting=True)
        crit = brevity.plan("J'attaque Gaspar.", [hit.replace("Robert", "COUP CRITIQUE ! Robert")], fighting=True)
        over = brevity.plan("J'attaque Gaspar.", [hit, "🏆 VICTOIRE !"], fighting=True)
        self.assertTrue(plain.words < down.words == crit.words < over.words)
        fumble = brevity.plan("J'attaque Gaspar.", ["💥 ÉCHEC CRITIQUE ! Robert attaque Gaspar avec Épée (d20=1)"], fighting=True)
        self.assertEqual(fumble.words, plain.words)
        self.assertTrue(brevity.plan("Rends-toi, Gaspar !", [], fighting=True, talking=True).allow("npc", "Jamais."))
        self.assertFalse(brevity.plan("Je vais au port.", [], fighting=True, arriving=True).fight)

    def test_the_next_hero_is_named_only_when_the_turn_passes(self) -> None:
        order = [{"id": "a", "name": "Robert", "kind": "player", "hp": 5}, {"id": "b", "name": "Lise", "kind": "player", "hp": 5}]
        fight = {"active": True, "combatants": order, "turn_index": 1}
        self.assertEqual(gm_orchestrator._next_up(fight, "a"), "Lise")
        self.assertEqual(gm_orchestrator._next_up(fight, "b"), "")
        self.assertEqual(gm_orchestrator._next_up({**fight, "active": False}, "a"), "")
        for said in ("À Lise de jouer.", "C'est à Lise d'agir.", "À Lise."):
            self.assertTrue(gm_orchestrator._RE_NEXT_UP.search(said), said)
        self.assertFalse(gm_orchestrator._RE_NEXT_UP.search("À terre, Gaspar lâche son arme et recule."))

    async def test_leaks_are_silenced(self) -> None:
        self.alone()
        self.npc("Marthe")
        res = await self.says("Je lui dis de se taire et de sortir.",
                              "[NARRATEUR] He opens the door and walks to the cellar.\nMarthe:TerrifiéeFatiguée\n"
                              "[PNJ:Marthe|calme] Se taire et de sortir. Je reste ici.")
        said = " ".join(m["text"] for m in res["messages"])
        self.assertEqual(said, "Je reste ici.")
        self.assertFalse(_not_french("Il pose la main sur la porte et attend."))


if __name__ == "__main__":
    unittest.main()