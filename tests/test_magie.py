"""Règles de personnage, magie en jeu, héros préfaits et joueurs absents. Aucun modèle, aucune donnée réelle."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import FightScene as _Fight, Scene as _Scene  # noqa: E402
from test_revision_v35 import AccessTests as _Access  # noqa: E402

from backend import battle_map, main, ready_heroes, spellcraft, srd  # noqa: E402
from backend.npc_dialogue import DialogueError  # noqa: E402
from backend.world_engine import WorldEngine  # noqa: E402

FIGHTING = {"hp_max": 60, "ac": 12}


class Caster(_Fight):
    """Le premier héros de la table prend la classe voulue ; le second reste un guerrier."""

    def become(self, cls: str, species: str = "nain", **more) -> None:
        sheet = srd.make_hero({"class_id": cls, "species_id": species, **more})
        self.db.update_player(self.hero["id"], sheet)
        self.hero = self.db.get_player(self.hero["id"])

    def left(self, level: int = 1) -> int:
        hero = self.db.get_player(self.hero["id"])
        return srd.slots(srd.build_of(hero), hero["level"])[level]["left"]

    def turn(self) -> str:
        fighter = self.engine.current_fighter(self.cid)
        return fighter["id"] if fighter else ""

    def cast(self, spell: str, target: str = "", level: int = 0):
        return spellcraft.cast(self.engine, self.cid, self.hero, spell, target, level)


class CreationTests(_Scene):
    def test_every_class_and_species_makes_a_legal_hero(self) -> None:
        for cls, c in srd.CLASSES.items():
            for species in (s for s, v in srd.SPECIES.items() if v.get("world") == c.get("world")):
                for kit in c["kits"]:
                    hero = srd.make_hero({"class_id": cls, "species_id": species, "kit": kit})
                    self.assertTrue(8 <= hero["ac"] <= 20 and 15 <= hero["hp"] <= 60, (cls, species, hero["ac"], hero["hp"]))
                    self.assertTrue(any(i["kind"] == "weapon" and i["equipped"] for i in hero["inventory"]))
                    self.assertEqual(len(hero["build"]["spells"]), (c.get("prepared") or [0])[0], cls)
                    view = srd.view({**hero, "name": "Test", "level": 1})
                    self.assertEqual(view["caster"], bool(c.get("slots")))
                    self.assertTrue(all(p["ready"] for p in view["powers"]), (cls, species))

    def test_cheating_is_refused(self) -> None:
        good = {"class_id": "magicien", "species_id": "elfe"}
        for bad in ({"class_id": "dieu"}, {"base": dict.fromkeys(srd.STATS, 15)}, {"base": {"FOR": 15}},
                    {"bonus": {"INT": 3}}, {"spells": ["soins"] * 4}, {"spells": ["projectile"]},
                    {"cantrips": ["flamme_sacree", "trait_feu", "lumiere"]}, {"skills": ["Survie", "Athlétisme", "Tromperie", "Perception"]},
                    {"skills": ["Vol à main armée"]}, {"kit": "canon"}):
            with self.assertRaises(srd.RuleError, msg=bad):
                srd.make_hero({**good, **bad})

    def test_old_heroes_keep_everything_and_old_casters_get_spells(self) -> None:
        aldous = self.db.create_player(self.cid, {"name": "Aldous", "archetype": "Clerc", "race": "Nain", "hp_max": 23, "ac": 15,
                                                  "stats": {"FOR": 12, "DEX": 10, "CON": 14, "INT": 10, "SAG": 16, "CHA": 12}})
        view = srd.view(aldous)
        self.assertIn("Soins", [p["name"] for p in view["powers"]])
        self.assertEqual((aldous["hp_max"], srd.armor_class(aldous), view["slots"][0]["left"]), (23, 15, 2))
        for arch, race, cls in (("Roublard ", "Gnome", "roublard"), ("Ingénieur ", "Humain", ""), ("Aventurier", "Elfe magicienne", "magicien"),
                                ("Noble Impériale & Maître Sorcière", "Humaine", "magicien"), ("Mage", "Goblin", "magicien")):
            self.assertEqual(srd.build_of({"archetype": arch, "race": race})["class"], cls, arch)

    def test_levels_bring_hp_spells_and_slots(self) -> None:
        hero = {**srd.make_hero({"class_id": "magicien", "species_id": "humain"}), "name": "Aldric", "level": 1}
        before = set(hero["build"]["spells"])
        for level in range(2, 6):
            patch_, notes = srd.level_up(hero, level)
            self.assertGreaterEqual(patch_.pop("hp_gain"), 4)
            hero = {**hero, **patch_, "level": level}
        self.assertLess(before, set(hero["build"]["spells"]))
        self.assertIn("rayon_ardent", hero["build"]["spells"])
        self.assertEqual(hero["stats"]["INT"], 19)
        self.assertEqual({k: v["max"] for k, v in srd.slots(hero["build"], 5).items()}, {1: 4, 2: 3, 3: 2})


class MagicTests(Caster):
    async def test_a_spoken_cantrip_rolls_and_is_free(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING})
        self.dice(10)
        result = await self.says("Je lance un trait de feu sur la brute.")
        self.assertTrue(any("Attaque (Trait de feu)" in r["label"] for r in result["rolls"]), result["facts"])
        self.assertEqual(self.foe("Brute")["hp"], 50)
        self.assertEqual(self.left(), 2)
        self.assertEqual(self.turn(), self.friend["id"])
        self.assertIn("MAGIE", self.prompts[-1])

    async def test_missiles_never_miss_and_cost_a_slot(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", "hp_max": 60, "ac": 22})
        self.dice(1)
        await self.says("Je lance projectile magique sur la brute !")
        self.assertEqual((self.foe("Brute")["hp"], self.left()), (54, 1))

    async def test_no_slot_left_costs_nothing(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING})
        build = srd.build_of(self.hero)
        build["used"] = {"1": 2}
        self.db.update_player(self.hero["id"], {"build": build})
        result = await self.says("Je lance projectile magique sur la brute.")
        self.assertTrue(any("plus d'emplacement" in f for f in result["facts"]))
        self.assertEqual((self.turn(), self.foe("Brute")["hp"]), (self.hero["id"], 60))

    async def test_a_refused_spell_is_never_told_by_the_model(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING})
        combat = self.combat()
        combat["combatants"].sort(key=lambda c: (c["id"] != self.friend["id"], c["kind"] == "player"))
        combat["turn_index"] = 0
        self.db.update_campaign(self.cid, {"combat": combat})
        before, label = self.db.count_messages(self.cid), self.db.undo_label(self.cid)
        with patch.object(self.engine, "let_act"):
            for text in ("Je lance sommeil sur la brute.", "Je lance soins sur moi."):
                result = await self.says(text)
                self.assertTrue(result["assistant"]["text"] and not result["messages"], result)
        self.assertFalse(self.prompts)
        self.assertEqual((self.db.count_messages(self.cid), self.db.undo_label(self.cid), self.left()), (before, label, 2))

    async def test_questions_about_spells_are_read_on_the_sheet(self) -> None:
        self.become("magicien")
        for text in ("Combien de sorts il me reste ?", "Quels sorts je peux lancer ?", "Quels sont mes sorts ?"):
            result = await self.says(text)
            self.assertIn("2 sur 2 de niveau 1", (result.get("assistant") or {}).get("text", ""), text)
        self.assertFalse(self.prompts)

    async def test_unknown_spell_is_refused_by_name(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING})
        result = await self.says("Je lance éclair guidé sur la brute.")
        self.assertTrue(any("ne connaît pas Éclair guidé" in f and "Projectile magique" in f for f in result["facts"]), result["facts"])
        self.assertEqual(self.turn(), self.hero["id"])

    async def test_heal_in_and_out_of_combat(self) -> None:
        self.become("clerc")
        self.db.update_player(self.friend["id"], {"hp": 3})
        self.dice(5)
        await self.says(f"Je soigne {self.friend['name']}.")
        self.assertEqual(self.db.get_player(self.friend["id"])["hp"], 3 + 10 + 3)
        self.fight({"name": "Brute", **FIGHTING})
        self.db.update_player(self.friend["id"], {"hp": 0, "conditions": ["Inconscient"]})
        result = await self.says(f"Je lance mot de guérison sur {self.friend['name']}.")
        friend = self.db.get_player(self.friend["id"])
        self.assertTrue(friend["hp"] > 0 or any("ne connaît pas" in f for f in result["facts"]), result["facts"])
        await self.says(f"Je lance soins sur {self.friend['name']}.")
        friend = self.db.get_player(self.friend["id"])
        self.assertGreater(friend["hp"], 0)
        self.assertNotIn("Inconscient", friend["conditions"])

    async def test_a_fighter_still_uses_his_potion(self) -> None:
        self.become("guerrier")
        self.db.update_player(self.hero["id"], {"hp": 4})
        result = await self.says("Je bois ma potion de soin.")
        self.assertTrue(any("Potion" in f for f in result["facts"]), result["facts"])

    async def test_bonus_action_then_attack(self) -> None:
        self.become("barbare", "orc")
        self.fight({"name": "Brute", **FIGHTING})
        self.dice(10)
        result = await self.says("J'entre en rage et je frappe la brute !")
        facts = " ".join(result["facts"])
        self.assertIn("entre en rage", facts)
        self.assertIn("touche Brute avec Hache", facts)
        self.assertEqual(self.foe("Brute")["hp"], 60 - 10 - 3 - 2)

    def test_rage_halves_and_orc_stands(self) -> None:
        self.become("barbare", "orc")
        self.fight({"name": "Brute", **FIGHTING})
        self.cast("rage")
        self.assertEqual(self.turn(), self.hero["id"])
        hero = self.db.get_player(self.hero["id"])
        self.assertEqual(spellcraft.soak(self.engine, self.cid, hero, 10)[0], 5)
        damage, left, _ = spellcraft.soak(self.engine, self.cid, {**hero, "hp": 2}, 40)
        self.assertEqual(left, 1)
        self.assertEqual(spellcraft.soak(self.engine, self.cid, {**self.db.get_player(hero["id"]), "hp": 2}, 40)[1], 0)

    def test_sleep_holds_until_hurt_and_ends_with_concentration(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING}, {"name": "Squelette", **FIGHTING})
        self.dice(1)
        brute = self.foe("Brute")["id"]
        _, notes = self.cast("sommeil", brute)
        self.assertTrue(any("vacille" in n for n in notes), notes)
        notes = self.pass_round()
        self.assertTrue(any("Brute" in n and "dort" in n for n in notes), notes)
        self.assertFalse(any("Brute frappe" in n for n in notes))
        self.dice(15)
        self.engine.let_act(self.cid, self.hero["id"])
        _, notes = self.engine.execute_player_combat_action(self.cid, self.hero["id"], "attack", target_hint=brute)
        self.assertFalse(any(e["key"] == "endormi" for e in self.foe("Brute").get("effects") or []) and any("touche Brute" in n for n in notes))

    def test_undead_do_not_sleep(self) -> None:
        self.become("magicien")
        self.fight({"name": "Squelette", **FIGHTING})
        self.dice(1)
        _, notes = self.cast("sommeil", self.foe("Squelette")["id"])
        self.assertTrue(any("ne dort jamais" in n for n in notes), notes)

    def test_area_and_half_damage(self) -> None:
        self.become("magicien")
        self.fight({"name": "Rat gris", **FIGHTING}, {"name": "Rat noir", **FIGHTING})
        combat = self.combat()
        for c, spot in zip(sorted(combat["combatants"], key=lambda c: (c["kind"] != "player", c["id"] != self.hero["id"])),
                           ((2, 4), (0, 0), (4, 4), (5, 4))):
            c["x"], c["y"] = spot
        self.db.update_campaign(self.cid, {"combat": combat})
        self.dice(6)
        _, notes = self.cast("mains_brulantes", self.foe("Rat gris")["id"])
        self.assertEqual((self.foe("Rat gris")["hp"], self.foe("Rat noir")["hp"]), (42, 42), notes)

    def test_shield_saves_the_mage(self) -> None:
        self.become("magicien")
        self.fight({"name": "Brute", **FIGHTING, "attack_bonus": 3})
        self.dice(10)
        combat = self.combat()
        me = next(c for c in combat["combatants"] if c["id"] == self.hero["id"])
        _, notes = self.engine._enemy_attack(self.cid, self.foe("Brute"), me, combat)
        self.assertTrue(any("Bouclier" in n for n in notes), notes)
        self.assertEqual((self.db.get_player(self.hero["id"])["hp"], self.left()), (self.hero["hp_max"], 1))

    def test_sneak_attack_needs_a_friend_close(self) -> None:
        self.become("roublard")
        self.fight({"name": "Brute", **FIGHTING})
        combat, hero = self.combat(), self.db.get_player(self.hero["id"])
        foe, me, friend = (next(c for c in combat["combatants"] if c["id"] == i) for i in (self.foe("Brute")["id"], self.hero["id"], self.friend["id"]))
        foe["x"], foe["y"], friend["x"], friend["y"] = 5, 5, 5, 6
        weapon = {"stat": "DEX"}
        self.assertGreater(spellcraft.weapon_extra(self.engine, combat, hero, me, foe, weapon, "normal", False)[0], 0)
        friend["x"] = 0
        self.assertEqual(spellcraft.weapon_extra(self.engine, combat, hero, me, foe, weapon, "normal", False)[0], 0)

    async def test_out_of_combat_a_spell_opens_the_fight(self) -> None:
        self.become("magicien")
        self.alone()
        self.npc("Odo", hp=40, hp_max=40, met_by_party=True)
        self.dice(12)
        result = await self.says("Je lance un trait de feu sur Odo.")
        self.assertTrue(self.combat().get("active"), result["facts"])
        self.assertLess(self.foe("Odo")["hp"], 40)

    async def test_charm_does_not_open_a_fight_and_wears_off(self) -> None:
        self.become("barde")
        self.alone()
        odo = self.npc("Odo", met_by_party=True)
        self.dice(1)
        result = await self.says("Je lance charme-personne sur Odo.")
        self.assertFalse(self.combat().get("active"), result["facts"])
        self.assertGreaterEqual(self.rel(odo), 40)
        _, _, facts = self.engine.advance_world_minutes(self.cid, 90)
        self.assertTrue(any("n'est plus sous le charme" in f for f in facts), facts)
        self.assertLess(self.rel(odo), 0)

    async def test_light_and_doors_leave_the_story_to_the_gm(self) -> None:
        self.become("magicien", cantrips=["trait_feu", "lumiere", "main_mage"])
        self.alone()
        for text in ("Je lance lumière sur mon bâton.", "Je lance un trait de feu sur la porte."):
            result = await self.says(text)
            self.assertTrue(any(" lance " in f for f in result["facts"]), result["facts"])
            self.assertFalse(self.combat().get("active"))

    async def test_ordinary_words_are_not_magic(self) -> None:
        self.become("rodeur")
        rogue = {**srd.make_hero({"class_id": "roublard", "species_id": "humain"}), "name": "Nils", "level": 1}
        cleric = {**srd.make_hero({"class_id": "clerc", "species_id": "humain"}), "name": "Elara", "level": 1}
        for hero, text in ((self.hero, "Je tire une flèche de feu sur le gobelin."), (rogue, "Je lance ma dague sur lui."),
                           (rogue, "Je soigne Lyana avec une potion."), (cleric, "Je lève mon bouclier."), (cleric, "Est-ce que je peux lancer soins ?"),
                           (cleric, "Je ne lance pas de sort."), (rogue, "Je lance un regard noir au garde."), (cleric, "Je raconte la bénédiction du temple.")):
            self.assertEqual(spellcraft.wanted(text, hero), ("", ""), text)
        for text, spell in (("je lance flamme sacré sur le squelette", "flamme_sacree"), ("Je soigne Thorin", "soins"), ("je nous bénis", "benediction"),
                            ("Je lance le sort bouclier de la foi sur Milo", "bouclier_foi")):
            self.assertEqual(spellcraft.wanted(text, cleric)[0], spell, text)

    def test_rests(self) -> None:
        self.become("magicien")
        build = srd.build_of(self.hero)
        build["used"] = {"1": 2}
        self.db.update_player(self.hero["id"], {"hp": 1, "build": build})
        self.engine.rest_party(self.cid, "short")
        hero = self.db.get_player(self.hero["id"])
        self.assertTrue(1 < hero["hp"] and self.left() == 1)
        self.engine.rest_party(self.cid, "long")
        self.assertEqual((self.db.get_player(hero["id"])["hp"], self.left()), (hero["hp_max"], 2))

    def test_the_button_refuses_without_wasting_a_turn(self) -> None:
        self.become("guerrier")
        self.fight({"name": "Brute", **FIGHTING})
        with self.assertRaises(DialogueError):
            import asyncio
            asyncio.run(self.says("Je lance un sort.", action_type="cast", item_name="projectile"))
        self.assertEqual(self.turn(), self.hero["id"])


class PartyTests(_Access):
    """Un joueur, un héros. Les autres n'existent pas dans l'histoire."""

    def setUp(self) -> None:
        super().setUp()
        main.hub._turn_locks.clear()
        self.enterContext(patch.object(main.hub, "_last_seen", {}))
        self.engine.is_away = main.hub.is_away
        self.ana, self.bob, self.pc = self.phone(), self.phone(), self.client()

    def names(self, who=None) -> set[str]:
        return {p["name"] for p in (who or self.pc).get(self.url).json()["players"]}

    def test_a_new_game_starts_empty_and_one_button_is_enough(self) -> None:
        for p in (self.hero, self.friend):
            self.assertEqual(self.pc.delete(f"{self.url}/players/{p['id']}").status_code, 200)
        self.assertEqual(self.names(), set())
        offers = self.ana.get(self.url + "/heroes").json()["heroes"]
        self.assertEqual(len(offers), len(ready_heroes.READY_HEROES))
        self.assertEqual(self.ana.post(self.url + "/start").status_code, 403)
        first = self.ana.post(self.url + "/players/ready", json={}).json()["player"]
        second = self.bob.post(self.url + "/players/ready", json={}).json()["player"]
        self.assertNotEqual(srd.build_of(first)["class"], srd.build_of(second)["class"])
        self.assertEqual(self.names(), {first["name"], second["name"]})
        self.assertEqual(self.ana.get(self.url + "/me").json()["player_id"], first["id"])
        # Changer d'avis rend le préfait, sans laisser de fantôme.
        third = self.ana.post(self.url + "/players/ready", json={"name": "Milo"}).json()["player"]
        self.assertEqual(self.names(), {third["name"], second["name"]})
        self.assertEqual(self.pc.get(self.url).json()["idle_players"], [])
        self.assertFalse(self.pc.get(self.url).json()["started"])
        self.assertEqual(self.ana.post(self.url + "/start").status_code, 200)
        self.assertTrue(self.pc.get(self.url).json()["started"])

    def test_unplayed_heroes_leave_the_story_but_are_not_deleted(self) -> None:
        self.assertEqual(self.names(), {self.hero["name"], self.friend["name"]})
        mine = self.ana.post(self.url + "/players", json={"name": "Goubix", "class_id": "magicien", "species_id": "gobelin", "gender": "homme",
                                                          "look": "Petit, vert, lunettes."}).json()["player"]
        self.assertEqual((mine["gender"], mine["look"]), ("homme", "Petit, vert, lunettes."))
        state = self.pc.get(self.url).json()
        self.assertEqual([p["name"] for p in state["players"]], ["Goubix"])
        self.assertEqual({p["name"] for p in state["idle_players"]}, {self.hero["name"], self.friend["name"]})
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60}])
        fighters = [c["name"] for c in self.db.get_campaign(self.cid)["combat"]["combatants"] if c["kind"] == "player"]
        self.assertEqual(fighters, ["Goubix"])
        self.assertEqual(self.pc.post(f"{self.url}/players/{self.friend['id']}/claim").status_code, 200)
        self.assertEqual(self.names(), {"Goubix", self.friend["name"]})
        fighters = [c["name"] for c in self.db.get_campaign(self.cid)["combat"]["combatants"] if c["kind"] == "player"]
        self.assertEqual(set(fighters), {"Goubix", self.friend["name"]})

    def test_leaving_mid_fight_passes_the_turn(self) -> None:
        for phone, hero in ((self.ana, self.hero), (self.bob, self.friend)):
            phone.post(f"{self.url}/players/{hero['id']}/claim")
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60, "damage_dice": "1d4"}], first=self.hero["id"])
        self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.hero["id"])
        self.assertEqual(self.pc.post(f"{self.url}/players/{self.hero['id']}/release").status_code, 200)
        self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.friend["id"])
        self.pc.delete(f"{self.url}/players/{self.friend['id']}")
        self.assertEqual(self.names(), {self.hero["name"]})

    def test_the_fight_does_not_wait_for_someone_who_left(self) -> None:
        for phone, hero in ((self.ana, self.hero), (self.bob, self.friend)):
            phone.post(f"{self.url}/players/{hero['id']}/claim")
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 60, "damage_dice": "1d4"}], first=self.hero["id"])
        combat = self.db.get_campaign(self.cid)["combat"]
        order = {self.hero["id"]: 0, self.friend["id"]: 2}
        combat["combatants"].sort(key=lambda c: order.get(c["id"], 1))
        self.db.update_campaign(self.cid, {"combat": combat})
        self.assertEqual(self.engine.skip_away(self.cid, self.friend["id"]), ([], []))
        main.hub._last_seen[self.hero["id"]] -= main.AWAY_AFTER + 1
        _, notes = self.engine.skip_away(self.cid, self.friend["id"])
        self.assertTrue(any("n'est pas à la table" in n for n in notes))
        self.assertEqual(self.engine.current_fighter(self.cid)["id"], self.friend["id"])

    def test_a_connected_phone_is_present_even_if_the_pc_looks_at_the_hero(self) -> None:
        self.ana.post(f"{self.url}/players/{self.hero['id']}/claim")
        hero = self.db.get_player(self.hero["id"])
        self.enterContext(patch.object(main, "AWAY_AFTER", -1))
        with self.pc.websocket_connect(f"wss://localhost/ws/{self.cid}?role=host&player_id={hero['id']}") as ws:
            ws.receive_json()
            self.assertTrue(main.hub.is_away(self.cid, hero))
        with self.ana.websocket_connect(f"wss://192.168.1.10:8443/ws/{self.cid}?role=player") as ws:
            ws.receive_json()
            self.assertFalse(main.hub.is_away(self.cid, hero))

    def test_the_sheet_and_catalog_reach_the_phone(self) -> None:
        rules = self.ana.get("/api/system/info").json()["rules"]
        self.assertEqual(len(rules["classes"]), 8)
        reply = self.ana.post(self.url + "/players", json={"name": "Mia", "class_id": "clerc", "species_id": "humain", "spells": ["soins"]})
        self.assertEqual(reply.status_code, 409)
        self.assertIn("sorts", reply.json()["detail"])
        state = self.ana.post(self.url + "/players", json={"name": "Mia", "class_id": "clerc", "species_id": "humain"}).json()["state"]
        self.assertEqual(state["players"][0]["magic"]["slots"], [{"level": 1, "max": 2, "left": 2}])
