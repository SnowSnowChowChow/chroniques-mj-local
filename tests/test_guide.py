"""Le groupe sait toujours quoi faire : but affiché, coup de pouce, personnages à leur place, et des gens qui ont une âme."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene  # noqa: E402

from backend import attempts, combat_intent, consequences, ending, guide, npc_dialogue, party, souls, topics, tv  # noqa: E402


class GuideScene(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        for n in self.db.list_story_nodes(self.cid):
            self.db.update_story_node(n["id"], {"status": "resolved"})
        for l in self.db.list_locations(self.cid):  # Une carte à nous : l'ancienne n'est plus reliée à rien.
            self.db.upsert_location(self.cid, {**l, "connections": [], "danger_level": 1})
        self.quay = self.place("Les Quais Brumeux")
        self.hall = self.place("La Salle Commune")
        self.rite = self.place("La Salle d'Invocation", discovered=False, danger_level=3)
        self.join(self.here, self.quay, self.hall)
        self.join(self.hall, self.rite)

    def place(self, name: str, **data) -> str:
        return self.db.upsert_location(self.cid, {"name": name, "description": "", "atmosphere": "", "danger_level": 1, "connections": [],
                                                  "discovered": True, **data})["id"]

    def join(self, a: str, *others: str) -> None:
        here = next(l for l in self.db.list_locations(self.cid) if l["id"] == a)
        self.db.upsert_location(self.cid, {**here, "connections": [*here["connections"], *others]})

    def node(self, key: str, place: str, **data):
        return self.db.upsert_story_node(self.cid, {"node_key": key, "title": key, "location_id": place, "node_type": "scene", "status": "available",
                                                    "summary": "", "clues": [], "required_flags": [], "unlock_flags": [], **data})

    def meta(self, **data):
        meta = {**(self.db.get_campaign(self.cid)["director_meta"] or {}), **data}
        if data:
            self.db.update_campaign(self.cid, {"director_meta": meta})
        return meta

    def snap(self):
        return self.engine.get_snapshot(self.cid)

    def stuck(self, turns: int = guide.STUCK, helped: int = 0) -> None:
        self.meta(stuck={"mark": guide._mark(self.engine, self.cid), "turns": turns, "helped": helped})


class PlaceTests(GuideScene):
    def goes(self, text: str) -> str:
        found = party.destination(self.engine, self.snap(), text)
        return found["name"] if found else ""

    def test_the_full_name_wins_even_unknown(self) -> None:
        self.db.update_campaign(self.cid, {"current_location_id": self.hall})
        self.assertEqual(self.goes("On va à la salle d'invocation."), "La Salle d'Invocation")
        for text in ("Aller vers l'invocation", "Monter vers la Salle d'Invocation", "Reprendre le couloir vers la Salle d'Invocation"):
            self.assertEqual(self.goes(text), "La Salle d'Invocation")
        self.assertEqual(self.goes("On va ici : La Salle d'Invocation."), "La Salle d'Invocation")

    def test_the_only_way_in_needs_no_name(self) -> None:
        rite = next(l for l in self.db.list_locations(self.cid) if l["id"] == self.rite)
        self.db.upsert_location(self.cid, {**rite, "discovered": True, "danger_level": 1, "connections": [self.hall]})
        self.db.update_campaign(self.cid, {"current_location_id": self.rite})
        self.assertEqual(self.goes("J'entre dans la tour."), "La Salle Commune")

    def test_every_exit_button_is_understood(self) -> None:
        for name in ("Les Quais Brumeux", "La Salle Commune"):
            self.assertEqual(self.goes(f"On va ici : {name}."), name)


class ScreenTests(GuideScene):
    def test_goal_and_ways_reach_the_screens(self) -> None:
        self.meta(goals=[{"flag": "a_su", "text": "Trouver qui a volé la cloche"}, {"flag": "b_su", "text": "Rendre la cloche"}])
        view = tv.view_of(self.snap())
        self.assertEqual(view["goal"], "Trouver qui a volé la cloche")
        self.assertEqual((view["ways"], view["more"]), ([], True))  # Personne ne les a encore nommées.
        self.db.add_message(self.cid, {"role": "narrator", "text": "D'ici : Les Quais Brumeux, La Salle Commune.", "location_id": self.here})
        view = tv.view_of(self.snap())
        self.assertEqual((set(view["ways"]), view["more"]), ({"Les Quais Brumeux", "La Salle Commune"}, False))
        self.engine.director.set_flag(self.cid, "a_su")
        self.assertEqual(tv.view_of(self.snap())["goal"], "Rendre la cloche")


class StuckTests(GuideScene):
    def setUp(self) -> None:
        super().setUp()
        self.node("quai", self.quay, clues=[{"id": "c1", "text": "Une corde coupée", "flag": "corde", "skill": "Investigation", "dc": 10}])

    def test_silence_until_really_stuck(self) -> None:
        self.stuck(guide.STUCK - 1)
        self.assertIsNone(guide.nudge(self.engine, self.snap()))

    async def test_someone_here_changes_tone(self) -> None:
        self.npc("Odo")
        self.stuck()
        res = await self.says("Je regarde le plafond.", "[NARRATEUR] Le plafond est noir de suie.")
        last = res["messages"][-1]
        self.assertEqual(last["speaker_name"], "Odo")
        self.assertIn("les Quais Brumeux", last["text"])
        self.assertEqual(guide.helped(self.meta()), 1)

    def test_first_a_hint_then_a_clear_word(self) -> None:
        self.npc("Odo")
        self.stuck()
        first = guide.nudge(self.engine, self.snap())["text"]
        self.assertEqual(first, "Et les Quais Brumeux, vous y avez pensé ?")
        self.stuck(guide.STUCK * 2, helped=1)
        self.assertIn("Allez aux Quais Brumeux", guide.nudge(self.engine, self.snap())["text"])
        self.stuck(guide.LOST)
        self.assertIsNone(guide.nudge(self.engine, self.snap()))
        self.assertIn("Allez aux Quais Brumeux", guide.nudge(self.engine, self.snap(), "", "On est perdus, on ne sait pas où aller.")["text"])

    async def test_alone_the_gm_says_it_out_of_character(self) -> None:
        self.stuck()
        hint = guide.nudge(self.engine, self.snap())
        self.assertIsNone(hint["npc"])
        self.assertIn("les Quais Brumeux", hint["text"])
        await self.says("Je regarde le plafond.", "[NARRATEUR] Le plafond est noir de suie.")
        self.assertEqual(guide.helped(self.meta()), 1)

    def test_the_answer_right_here_comes_first(self) -> None:
        clue = {"text": "Joshua avoue avoir vu la corde", "flag": "su", "skill": "Persuasion", "dc": 10}
        self.node("fin", self.rite, node_type="climax", status="locked", required_flags=["su"])
        self.node("ailleurs", self.quay, clues=[{**clue, "id": "c2"}])
        self.node("ici", self.here, clues=[{**clue, "id": "c3"}])
        self.npc("Mira Tavel")
        self.npc("Joshua Tavel")
        self.assertEqual(guide.lead(self.engine, self.snap())["who"]["name"], "Joshua Tavel")

    def test_an_enemy_never_helps(self) -> None:
        self.npc("Odo", relation=-40)
        self.stuck()
        self.assertIsNone(guide.nudge(self.engine, self.snap())["npc"])

    def test_progress_resets_the_count(self) -> None:
        self.stuck(9, 1)
        self.engine.director.set_flag(self.cid, "neuf")
        self.assertEqual(guide.follow(self.engine, self.cid), 0)
        self.assertEqual(guide.helped(self.meta()), 0)


class GatherTests(GuideScene):
    def setUp(self) -> None:
        super().setUp()
        self.odo = self.npc("Odo Brann", location_id="ailleurs")
        self.meta(needs={"porte": ["Odo Brann"]})

    def where(self) -> str:
        return self.db.get_npc(self.odo["id"])["location_id"]

    def test_the_needed_one_is_there_once(self) -> None:
        self.node("porte", self.quay)
        self.assertEqual(guide.gather(self.engine, self.cid, self.quay), ["Odo Brann"])
        self.assertEqual(self.where(), self.quay)
        self.db.update_npc(self.odo["id"], {"location_id": "ailleurs"})
        self.assertEqual(guide.gather(self.engine, self.cid, self.quay), [])

    def test_never_a_dead_man_nor_a_locked_scene(self) -> None:
        self.node("porte", self.quay, status="locked")
        self.assertEqual(guide.gather(self.engine, self.cid, self.quay), [])
        self.node("porte", self.quay)
        self.db.update_npc(self.odo["id"], {"is_alive": False})
        self.assertEqual(guide.gather(self.engine, self.cid, self.quay), [])

    def test_the_climax_names_its_actors(self) -> None:
        self.meta(needs={})
        self.node("fin", self.quay, node_type="climax", summary="La mer monte. Odo attend au bout du quai.")
        self.assertEqual(guide.gather(self.engine, self.cid, self.quay), ["Odo Brann"])

    def test_he_walks_in_when_the_group_already_waits(self) -> None:
        self.node("porte", self.here)
        guide.turn_over(self.engine, self.cid)
        self.assertEqual(self.where(), self.here)
        self.assertTrue(any("[ARRIVÉE] Odo Brann" in e for e in self.meta()["pending_events"]))

    async def test_travel_brings_him_before_the_story(self) -> None:
        self.node("porte", self.quay)
        await self.says("On va ici : Les Quais Brumeux.", "[NARRATEUR] Vous arrivez sur les quais.")
        self.assertEqual(self.snap()["current_location"]["id"], self.quay)
        self.assertEqual(self.where(), self.quay)
        self.assertIn("Odo Brann", self.prompts[-1])


class ClockTests(GuideScene):
    def test_a_far_threat_sleeps_while_the_group_is_safe(self) -> None:
        self.node("rite", self.rite, unlock_flags=["rite_su"])
        clock = {"trigger_flag": "rite_su", "stop_flag": ""}
        self.assertTrue(self.engine.director.asleep(self.cid, clock))
        self.db.update_campaign(self.cid, {"current_location_id": self.rite})
        self.assertFalse(self.engine.director.asleep(self.cid, clock))
        self.assertFalse(self.engine.director.asleep(self.cid, {"trigger_flag": "inconnu", "stop_flag": ""}))


class SpokenTests(GuideScene):
    """Ce qu'un personnage avoue ou ce qu'un héros a dans son sac compte, sans jet de plus."""

    def setUp(self) -> None:
        super().setUp()
        self.db.update_campaign(self.cid, {"current_location_id": self.hall})
        self.odo = self.npc("Odo", location_id=self.hall, secrets="Il a caché le registre volé sous le plancher du grenier.")
        self.node("salle", self.hall, status="active", node_type="revelation", clues=[
            {"id": "aveu", "text": "Odo avoue que le registre volé est caché sous le plancher du grenier", "flag": "registre_connu", "skill": "Persuasion", "dc": 12},
            {"id": "cle", "text": "La clé prise à Odo ouvre le grenier", "flag": "grenier_ouvert", "skill": "Discrétion", "dc": 12, "item": "Clé du grenier"}])

    def flags(self) -> set[str]:
        return {f["flag_key"] for f in self.db.list_story_flags(self.cid)}

    def test_a_confession_is_the_clue(self) -> None:
        director = self.engine.director
        self.assertEqual(director.heard(self.cid, self.odo, "Il pleut encore, et le plancher craque.", False), [])
        self.assertTrue(director.heard(self.cid, self.odo, "D'accord. Le registre volé est caché au grenier, sous le plancher.", False))
        self.assertIn("registre_connu", self.flags())

    def test_someone_else_telling_it_proves_nothing(self) -> None:
        lise = self.npc("Lise", location_id=self.hall)
        self.assertEqual(self.engine.director.heard(self.cid, lise, "Le registre volé est caché au grenier, sous le plancher.", False), [])

    def test_the_stolen_key_opens_the_way(self) -> None:
        self.assertEqual(self.engine.director.holding(self.cid), [])
        self.db.update_npc(self.odo["id"], {"inventory": [{"id": "k", "name": "Clé du grenier", "kind": "misc", "quantity": 1}]})
        text = "J'essaie de piquer la clé à la ceinture d'Odo sans qu'il me voie."
        self.assertEqual(combat_intent.read(text, [self.odo])[0], "")
        a = attempts.read(text, self.snap())
        self.assertEqual(a.kind, "vol")
        self.assertIn("Clé du grenier", attempts._steal(self.db, self.hero, a))
        self.assertTrue(self.engine.director.holding(self.cid))
        self.assertIn("grenier_ouvert", self.flags())

    def test_nobody_defends_the_one_they_fear_or_the_unmasked(self) -> None:
        brute = {"id": "b", "name": "Bran", "role": "Voyageur", "role_reveal": "bran_demasque"}
        afraid = {"id": "1", "motivations": "Protéger les siens. Il a peur de Bran."}
        mate = {"id": "2", "role": "Complice de Bran", "motivations": ""}
        other = {"id": "3", "role": "Garde", "motivations": "Protéger Bran."}
        for npc, flags, expected in ((afraid, set(), True), (other, set(), False), (other, {"bran_demasque"}, True), (mate, {"bran_demasque"}, False)):
            self.assertEqual(consequences._no_friend(npc, brute, flags), expected, npc["id"])

    def test_once_it_is_over_nobody_goes_back_to_the_first_leads(self) -> None:
        odo = self.npc("Odo", location_id=self.hall, knows="Le voleur dort au moulin. Il revient chaque nuit.")
        self.assertTrue(topics.plan(self.engine, self.snap(), odo, [], "Que sais-tu ?")["left"])
        self.meta(ending={"kind": "reussite", "stage": "proche", "since": 0})
        self.assertEqual(topics.plan(self.engine, self.snap(), odo, [], "Que sais-tu ?")["left"], [])


class SoulTests(GuideScene):
    KNOWS = "La cloche a été volée par Mathurin. Le grenier ferme à minuit."

    def plan(self, npc, text: str, facts=None):
        snap = self.snap()
        return topics.plan(self.engine, snap, next(n for n in snap["present_npcs"] if n["id"] == npc["id"]), facts, text)

    def talked(self, npc, **state) -> None:
        self.meta(talk={npc["id"]: {"told": [], "heard": [], "turns": 1, "idle": 0, "closed": 0, "news": None, "owed": False, **state}})

    def test_he_who_needs_help_speaks_first(self) -> None:
        lise = self.npc("Lise", motivations="Retrouver son frère.", knows=self.KNOWS)
        p = self.plan(lise, "Bonjour.")
        self.assertEqual(len(p["give"]), 1)
        self.assertIn("Retrouver son frère", p["mood"])

    def test_the_reserved_one_teases_then_gives(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS, crack_condition="Lui offrir du tabac")
        self.talked(odo)
        first = self.plan(odo, "Belle soirée.")
        self.assertEqual(first["give"], [])
        self.assertIn("Tu sais quelque chose", first["mood"])
        self.talked(odo, idle=1)
        self.assertTrue(self.plan(odo, "Belle soirée.")["give"])

    def test_once_the_secret_is_out_he_leaves(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS, secrets="Il a ouvert le grenier avec la clé volée.",
                       crack_condition="Le rassurer", personality="Bourru. Prend congé : « J'ai du travail. »")
        self.talked(odo)
        p = self.plan(odo, "Je te promets de t'aider, parle.")
        self.assertEqual((p["end"], p["secret"], p["give"]), ("last", True, []))
        self.assertTrue(p["line"].startswith("J'ai du travail."))
        self.assertTrue(topics.delivered(p, "J'ai ouvert le grenier avec la clé volée."))
        self.assertFalse(topics.delivered(p, "Laisse-moi tranquille."))
        # Ensuite : le reste de ce qu'il sait en une fois, puis toujours la même phrase, sans consulter le modèle.
        self.db.update_npc(odo["id"], {"secret_revealed": 1})
        self.talked(odo, closed=1)
        rest = self.plan(odo, "Autre chose ?")
        self.assertEqual((rest["end"], len(rest["give"])), ("last", 2))
        self.assertTrue(self.plan(odo, "Belle soirée.")["mute"])
        self.talked(odo, closed=1, told=[0, 1])
        self.assertTrue(self.plan(odo, "Autre chose ?")["mute"])

    SECRET = "Il a tué le passeur au couteau. Son complice garde la barque volée dans la crique. La clé du cadenas pend à sa ceinture."

    async def test_one_lucky_roll_is_not_the_whole_story(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS, secrets=self.SECRET, crack_condition="Intimidation DD 14")
        self.talked(odo)
        won = ["🎲 Jet de Intimidation pour Lyana : RÉUSSITE."]
        p = self.plan(odo, "Parle !", won)
        self.assertEqual((p["avow"], p["whole"], p["end"]), ("Il a tué le passeur au couteau.", False, ""))
        before = self.snap()
        said = [{"role": "npc", "speaker_id": odo["id"], "text": "Oui, j'ai tué le passeur, au couteau."}]
        topics.record(self.engine, before, said, won, [], {}, {odo["id"]: p})
        # Le dé ne vaut qu'une fois : demander la suite ne suffit pas, il faut encore le faire plier.
        self.assertFalse(self.plan(odo, "Et ensuite ?")["secret"])
        p = self.plan(odo, "Parle !", won)
        self.assertIn("complice", p["avow"])
        topics.record(self.engine, self.snap(), [{**said[0], "text": "Mon complice garde la barque volée dans la crique."}], won, [], {}, {odo["id"]: p})
        p = self.plan(odo, "Parle !", won)
        self.assertEqual((p["whole"], p["end"]), (True, "last"))

    def test_trust_lets_the_rest_follow(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS, secrets=self.SECRET, crack_condition="Le rassurer")
        self.talked(odo, bared=1, trust=True)
        self.assertIn("complice", self.plan(odo, "Et ensuite, que s'est-il passé ?")["avow"])
        self.assertFalse(self.plan(odo, "Belle soirée.")["secret"])

    def test_only_the_one_who_was_swayed_confesses(self) -> None:
        odo = self.npc("Odo", secrets=self.SECRET, crack_condition="Persuasion DD 14")
        for facts, expected in ((["Jet de Persuasion pour Lyana : RÉUSSITE.", "🗨️ Mira se laisse convaincre."], False),
                                (["Jet de Perception pour Lyana : RÉUSSITE."], False), (["🗨️ Odo se laisse convaincre."], True)):
            self.assertEqual(self.plan(odo, "Alors ?", facts)["secret"], expected, facts)

    def test_the_right_question_gets_the_answer(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS)
        self.talked(odo)
        self.assertEqual(self.plan(odo, "Et Mathurin ?")["give"], ["La cloche a été volée par Mathurin."])

    def test_he_shows_he_hides_something_and_what_would_help(self) -> None:
        odo = self.npc("Odo", motivations="Garder sa place.", knows=self.KNOWS, secrets="Il a ouvert le grenier.", crack_condition="Lui offrir du tabac")
        self.talked(odo)
        mood = self.plan(odo, "Tu caches quelque chose.")["mood"]
        self.assertIn("Tu caches quelque chose", mood)
        self.assertNotIn("tabac", mood)  # Ce qui le ferait parler ne se devine qu'après un vrai refus.
        mood = self.plan(odo, "Allez, parle !", ["🗨️ Odo ne marche pas."])["mood"]
        self.assertIn("lui offrir du tabac", mood)
        self.assertNotIn("ouvert le grenier", mood)

    def test_kindness_opens_the_one_who_waits_for_it(self) -> None:
        roy = {"name": "Roy", "relation": 0, "secrets": "Il a rêvé.", "crack_condition": "Lui parler avec respect et empathie (Persuasion DD 11)."}
        self.assertTrue(topics.may_crack(roy, "Je vous jure que je ne vous jugerai pas."))
        self.assertFalse(topics.may_crack(roy, "Dites-moi la vérité !"))
        self.assertFalse(topics.may_crack({**roy, "crack_condition": "Montrer le registre"}, "Je vous jure que je ne vous jugerai pas."))

    def test_his_own_directions_are_not_contradicted(self) -> None:
        roy = {"name": "Roy", "relation": 0, "personality": "Doux. Prend congé : « Allez voir Jeremy. »"}
        step = {"who": "Hans Clock", "where": "Mairie de Lochen"}
        self.assertEqual(topics.stock({"npc": roy, "step": step, "names": ["Jeremy Wurst"]}), "Allez voir Jeremy.")
        self.assertTrue(topics.stock({"npc": {**roy, "personality": ""}, "step": step}).endswith("Hans Clock en sait peut-être plus que moi."))

    def test_no_dice_when_the_right_words_were_said(self) -> None:
        odo = self.npc("Odo", secrets="Il a ouvert le grenier.", crack_condition="Lui promettre la sécurité de sa famille, Persuasion DD 25")
        a = attempts.Attempt("persuasion", target=self.db.get_npc(odo["id"]), stat="CHA", skill="Persuasion", dc=25)
        rolls, facts, _ = attempts.resolve(self.engine, self.cid, self.hero, a, "Je te promets de protéger ta famille.", self.snap())
        self.assertEqual(rolls, [])
        self.assertIn("se laisse convaincre", facts[0])

    def test_straight_to_the_point(self) -> None:
        self.assertEqual(npc_dialogue.straight("Franchement, voilà : le puits est vide. D'ailleurs, il pue."), "Le puits est vide. Il pue.")
        self.assertEqual(npc_dialogue.straight("Par ma barbe, la corde est usée.", "Par ma barbe, je l'ai vu."), "La corde est usée.")
        self.assertEqual(npc_dialogue.straight("Bon pain, bon vin."), "Bon pain, bon vin.")
        heroes = [{"name": "Thorin"}]
        self.assertTrue(npc_dialogue.allowed("Tu promets de nous aider. Le puits est vide.", heroes, "Je te promets.").startswith("Tu promets"))
        self.assertEqual(npc_dialogue.allowed("Tu acceptes. Le puits est vide.", heroes), "Le puits est vide.")

    def test_a_proof_is_never_named(self) -> None:
        self.assertNotIn("registre", souls.lever({"crack_condition": "Montrer le registre du grenier"}))

    def test_the_third_refusal_opens_the_lead(self) -> None:
        odo = self.npc("Odo", knows=self.KNOWS, secrets="Il a ouvert le grenier.", crack_condition="Persuasion DD 25")
        worn = [attempts._worn_down(self.db, self.cid, odo["id"]) for _ in range(souls.ENOUGH)]
        self.assertEqual(worn, [False] * (souls.ENOUGH - 1) + [True])

    def test_an_owed_secret_is_told_at_the_next_question(self) -> None:
        odo = self.npc("Odo", knows=self.KNOWS, secrets="Il a ouvert le grenier.", crack_condition="Persuasion DD 25")
        self.talked(odo, owed=True)
        self.assertTrue(self.plan(odo, "Alors ?")["secret"])


class DefeatTests(GuideScene):
    def test_no_defeat_without_help(self) -> None:
        for q in self.db.list_quests(self.cid):
            self.db.upsert_quest(self.cid, {**q, "status": "active"})
        self.node("fin", self.quay, node_type="climax", status="locked", required_flags=["cle"])
        clock = self.db.list_threat_clocks(self.cid)[0]
        self.db.update_threat_clock(clock["id"], {"status": "triggered"})
        ending.judge(self.engine, self.cid, "")  # Pose le repère de la dernière avancée.
        self.meta(total_turns=int(self.meta().get("progress_turn", 0)) + ending.LOST_AFTER)
        self.stuck(ending.LOST_AFTER, helped=0)
        self.assertEqual(ending.judge(self.engine, self.cid, ""), "")
        self.stuck(ending.LOST_AFTER, helped=2)
        self.assertEqual(ending.judge(self.engine, self.cid, ""), "echec")


if __name__ == "__main__":
    unittest.main()
