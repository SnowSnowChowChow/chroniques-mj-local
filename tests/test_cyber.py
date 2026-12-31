"""Un monde cyberpunk : ses propres héros, niveau de départ, actes fermés, combats prévus, fins écrites, soin sur le bon allié."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import FightScene as _Fight, Scene as _Scene  # noqa: E402
from test_revision_v35 import AccessTests as _Access  # noqa: E402

from backend import blows, cyber, ending, hero_art, ready_heroes, spellcraft, srd  # noqa: E402

NEON = {"genre": "Cyberpunk"}
FANTASY_WORDS = r"pi[èe]ces? d.or|sort\b|magi|elfe|\bnain|potion|clerc|dieu"


class RuleTests(unittest.TestCase):
    def test_each_world_only_offers_its_own_heroes(self) -> None:
        neon, usual = srd.catalog(cyber.WORLD), srd.catalog()
        self.assertEqual((len(neon["classes"]), len(neon["species"])), (8, 7))
        self.assertTrue(all(c["id"].startswith("cy_") for c in neon["classes"] + neon["species"]))
        self.assertFalse(any(c["id"].startswith("cy_") for c in usual["classes"] + usual["species"]))
        self.assertEqual(usual["words"], {})
        for wrong in ({"class_id": "cy_solo", "species_id": "elfe"}, {"class_id": "guerrier", "species_id": "cy_rue"}):
            with self.assertRaises(srd.RuleError):
                srd.make_hero(wrong)

    def test_nothing_in_the_neon_book_sounds_like_fantasy(self) -> None:
        book = srd.catalog(cyber.WORLD)
        for entry in [*book["classes"], *book["species"]]:
            self.assertNotRegex(str(entry).lower(), FANTASY_WORDS, entry["id"])

    def test_every_ready_hero_starts_at_level_five_with_all_they_learned(self) -> None:
        for spec in cyber.READY_HEROES:
            young = ready_heroes.sheet(spec)
            hero = srd.raise_to(young, 5)
            self.assertEqual((hero["level"], hero["hp"]), (5, hero["hp_max"]), spec["name"])
            self.assertGreater(hero["hp_max"], young["hp_max"] * 2)
            self.assertEqual(young["level"] if "level" in young else 1, 1)
            self.assertTrue(all(p["ready"] for p in srd.view(hero)["powers"]))

    def test_the_words_of_the_engine_follow_the_world(self) -> None:
        self.assertEqual(cyber.fit("+40 pièces d'or et une potion de soin", cyber.WORLD), "+40 eurodollars et une stim de soin")
        self.assertEqual(cyber.fit("+40 pièces d'or", ""), "+40 pièces d'or")
        self.assertEqual((cyber.world_of(NEON), cyber.world_of({"genre": "Dark Fantasy"}), cyber.world_of(None)), ("cyber", "", ""))

    def test_the_portrait_is_never_a_knight(self) -> None:
        for spec in cyber.READY_HEROES:
            asked = hero_art.order({**ready_heroes.sheet(spec), "name": spec["name"]}, "Cyberpunk")["prompt"].lower()
            self.assertIn("cyberpunk", asked)
            self.assertNotRegex(asked, r"fantasy|chainmail|sword and shield|wizard|priest")


class GunTests(unittest.TestCase):
    HIT = "🩸 Tireur Corbeau frappe Nova (jet 18 vs CA 14) et inflige 9 dégâts (20/40 PV)."
    MISS = "💨 Tireur Corbeau attaque Nova (jet 8 vs CA 14) mais manque son coup !"

    def test_a_told_shot_is_not_told_twice(self) -> None:
        for told in ("Le tireur crible Nova de balles.", "Une rafale du tireur fauche Nova.", "Le tireur tire et blesse Nova."):
            self.assertEqual(blows.untold([self.HIT], told), "", told)
        self.assertIn("Tireur Corbeau riposte", blows.untold([self.HIT], "La pluie redouble."))

    def test_a_bullet_that_landed_does_not_ricochet(self) -> None:
        watch = lambda fact: blows.Watch([fact], ["Nova"], ["Tireur Corbeau", "Brute Corbeau"], True)  # noqa: E731
        said = "La balle du tireur ricoche près de Nova."
        self.assertEqual(watch(self.HIT).fix(said), "Le coup de Tireur Corbeau porte et blesse Nova.")
        self.assertEqual(watch(self.MISS).fix(said), said)
        self.assertEqual(watch(self.MISS).fix("Le tireur crible Nova."), "")

    def test_two_of_the_same_gang_are_told_apart(self) -> None:
        self.assertTrue(blows._spoken("Tireur Corbeau", "Le tireur lève son arme."))
        self.assertFalse(blows._spoken("Brute Corbeau", "Le tireur lève son arme."))
        self.assertFalse(blows._spoken("Gobelin roux", "Le gobelin gris grogne."))


class FightTests(_Fight):
    def test_the_heal_goes_to_the_friend_that_was_named(self) -> None:
        self.db.update_player(self.hero["id"], {**srd.make_hero({"class_id": "clerc", "species_id": "nain"})})
        hero, friend = self.db.get_player(self.hero["id"]), next(p for p in self.db.list_players(self.cid) if p["id"] != self.hero["id"])
        self.db.update_player(friend["id"], {"name": "Milo", "hp": 5})
        self.db.update_player(hero["id"], {"hp": 1})
        hero, snap = self.db.get_player(hero["id"]), self.engine.get_snapshot(self.cid)
        for said, who in (("Je lance mon soin sur Milo", friend), ("Je lance mon soin sur Milau", friend), ("Je me soigne moi", hero), ("Je lance mes soins", hero)):
            self.assertEqual(spellcraft.aim(self.engine, snap, hero, "soins", said), who["id"], said)

    def test_the_planned_fight_keeps_its_strength_and_opens_the_way(self) -> None:
        self.db.upsert_story_node(self.cid, {"node_key": "n_quai", "title": "Quai", "location_id": self.here, "node_type": "encounter", "status": "active",
                                             "encounter": {"enemies": [{"name": "Garde du quai", "hp_max": 33, "ac": 15, "ranged": True}]}})
        meta = self.db.get_campaign(self.cid)["director_meta"]
        self.db.update_campaign(self.cid, {"director_meta": {**meta, "win_flags": {"n_quai": "quai_libre"}}})
        self.engine.start_combat(self.cid, [{"name": "Un garde", "hp_max": 6}], first=self.hero["id"])
        combat = self.combat()
        foe = next(c for c in combat["combatants"] if c["kind"] == "enemy")
        self.assertEqual((foe["name"], foe["hp_max"], foe.get("ranged"), combat["encounter_key"]), ("Garde du quai", 33, True, "n_quai"))
        foe.update(hp=0, alive=False)
        self.assertTrue(self.engine._check_combat_victory_or_defeat(self.cid, combat)[0])
        self.assertIn("quai_libre", {f["flag_key"] for f in self.db.list_story_flags(self.cid)})


class StoryTests(_Scene):
    def meta(self, **more) -> None:
        self.db.update_campaign(self.cid, {"director_meta": {**self.db.get_campaign(self.cid)["director_meta"], **more}})

    def test_a_gated_place_opens_with_its_first_scene(self) -> None:
        dock = self.db.upsert_location(self.cid, {"name": "Le Hangar", "discovered": False})
        self.db.upsert_story_node(self.cid, {"node_key": "n_avant", "title": "Avant", "location_id": self.here, "node_type": "clue", "status": "active", "unlock_flags": ["piste"]})
        self.db.upsert_story_node(self.cid, {"node_key": "n_hangar", "title": "Hangar", "location_id": dock["id"], "node_type": "clue", "status": "locked", "required_flags": ["piste"]})
        self.assertFalse(self.engine.director.is_sealed(self.cid, dock))
        self.meta(gated=True)
        self.assertTrue(self.engine.director.is_sealed(self.cid, dock))
        self.engine.director.set_flag(self.cid, "piste")
        self.engine.director.sync_graph(self.cid)
        self.assertFalse(self.engine.director.is_sealed(self.cid, dock))

    def test_the_written_ending_is_followed_and_nobody_turns_coat(self) -> None:
        self.meta(endings=[{"if": ["preuve"], "text": "La ville apprend tout."}, {"if": ["silence"], "text": "Personne ne saura."}])
        self.db.set_story_flag(self.cid, "preuve")
        text = ending.prompt(self.engine, self.cid)
        self.assertIn("La ville apprend tout.", text)
        self.assertNotIn("Personne ne saura.", text)
        self.assertIn("aucune trahison", text)

    def test_a_last_choice_concludes_by_itself_only_when_endings_are_written(self) -> None:
        for n in self.db.list_story_nodes(self.cid):
            self.db.update_story_node(n["id"], {"node_type": "clue"})
        self.db.upsert_story_node(self.cid, {"node_key": "n_fin", "title": "Et maintenant ?", "location_id": self.here, "node_type": "climax", "status": "active"})
        self.assertFalse(any(ending.settle(self.engine, self.cid) for _ in range(ending.LINGER + 2)))
        self.meta(endings=[{"if": [], "text": "Fin."}], final_calm=0)
        turns = [bool(ending.settle(self.engine, self.cid)) for _ in range(ending.LINGER)]
        self.assertEqual(turns, [False] * (ending.LINGER - 1) + [True])


class PhoneTests(_Access):
    def test_a_player_joins_at_the_level_of_the_adventure(self) -> None:
        meta = self.db.get_campaign(self.cid)["director_meta"]
        self.db.update_campaign(self.cid, {**NEON, "director_meta": {**meta, "start_level": 5}})
        ana, bob = self.phone(), self.phone()
        self.assertEqual({h["name"] for h in ana.get(self.url + "/heroes").json()["heroes"]}, {h["name"] for h in cyber.READY_HEROES})
        made = ana.post(self.url + "/players", json={"name": "Nova", "class_id": "cy_netrunner", "species_id": "cy_corpo"})
        self.assertEqual(made.status_code, 200, made.text)
        self.assertEqual((made.json()["player"]["level"], made.json()["player"]["gold"]), (5, cyber.START_GOLD))
        self.assertEqual(bob.post(self.url + "/players", json={"name": "Elrond", "class_id": "magicien", "species_id": "elfe"}).status_code, 409)
        self.assertEqual(bob.post(self.url + "/players/ready", json={}).json()["player"]["level"], 5)


if __name__ == "__main__":
    unittest.main()