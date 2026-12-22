"""Non-régression de l'audit V3.5 : accès, règles, fins, promesses, annulation et compilateur.

Chaque test reproduit un défaut constaté. Aucun modèle, aucune voix, aucune donnée réelle.
"""
from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import access, main, off_game, scenario_compiler, social_memory
from backend.config import settings
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import (GMOrchestrator, _parse_state, _picked_up, _reality_notes,
                                     llama_service)
from backend.memory import MemoryManager
from backend.npc_dialogue import DialogueError
from backend.scenario_compiler import instantiate_scenario_pack, load_scenario_pack_by_id, normalize_scenario_pack
from backend.story_director import destruction_done, wish_done
from backend.world_engine import MAX_GOLD_GAIN, WorldEngine

PHONE = "192.168.1.50"


class Table(unittest.IsolatedAsyncioTestCase):
    """Une partie neuve dans un dossier temporaire."""

    def setUp(self) -> None:
        self.enterContext(patch.dict(settings._data, tts_enabled=False))
        self.enterContext(patch.object(MemoryManager, "_embed", AsyncMock(return_value=None)))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Database(root / "partie.db")
        self.engine = WorldEngine(self.db, rng=random.Random(4))
        self.cid = seed_default_fantasy_campaign(self.db)["id"]
        self.gm = GMOrchestrator(self.db, self.engine, MemoryManager(self.db))
        self.hero, self.friend = self.db.list_players(self.cid)[:2]

    async def play(self, text: str, answer: str, **kwargs):
        async def stream(**_):
            yield answer

        with patch.object(llama_service, "stream_chat", stream):
            return await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], text, **kwargs)


class AccessTests(Table):
    def setUp(self) -> None:
        super().setUp()
        for name, value in {"db": self.db, "engine": self.engine, "gm": self.gm}.items():
            self.enterContext(patch.object(main, name, value))
        self.enterContext(patch.object(access, "table_key", lambda: "cle-de-test-suffisante"))
        self.enterContext(patch.object(main, "table_key", lambda: "cle-de-test-suffisante"))
        self.url = f"/api/campaigns/{self.cid}"

    def client(self, host: str = "localhost", ip: str = "127.0.0.1") -> TestClient:
        return TestClient(main.app, base_url=f"https://{host}", client=(ip, 5000))

    def phone(self) -> TestClient:
        phone = self.client("192.168.1.10:8443", PHONE)
        phone.get("/?mode=player&key=cle-de-test-suffisante")
        return phone

    def test_unknown_device_is_refused(self) -> None:
        stranger = self.client("192.168.1.10:8443", PHONE)
        self.assertEqual(stranger.get("/").status_code, 200)
        self.assertEqual(stranger.get(self.url).status_code, 401)
        stranger.get("/?key=mauvaise")
        self.assertEqual(stranger.get(self.url).status_code, 401)

    def test_phone_plays_but_never_sees_secrets(self) -> None:
        phone = self.phone()
        secrets = [n["secrets"] for n in self.db.list_npcs(self.cid) if n["secrets"]]
        plot = self.db.get_campaign(self.cid)["gm_secret_plot"]
        self.assertTrue(secrets and plot)
        for reply in (phone.get(self.url), phone.get("/api/campaigns"), phone.post(self.url + "/rest", json={"kind": "short"})):
            self.assertEqual(reply.status_code, 200)
            self.assertNotIn(plot[:40], reply.text)
            self.assertFalse([s for s in secrets if s[:40] in reply.text])
        self.assertNotIn("Users", phone.get("/api/system/info").text)
        for verb, path in (("GET", self.url + "/director"), ("DELETE", self.url), ("POST", self.url + "/undo"),
                           ("POST", self.url + "/combat/end"), ("PATCH", "/api/system/settings"),
                           ("PATCH", f"{self.url}/players/{self.hero['id']}"), ("GET", "/api/backups")):
            self.assertEqual(phone.request(verb, path, json={}).status_code, 403, path)

    def test_phone_cannot_become_gm_by_websocket(self) -> None:
        phone = self.phone()
        with phone.websocket_connect(f"wss://192.168.1.10:8443/ws/{self.cid}?role=host") as ws:
            first = ws.receive_json()
            while first["type"] != "state_update":
                first = ws.receive_json()
            self.assertEqual(first["state"]["campaign"]["gm_secret_plot"], "")

    def test_other_websites_cannot_drive_the_table(self) -> None:
        table = self.client()
        self.assertEqual(table.get(self.url).status_code, 200)
        evil = {"origin": "https://site-malveillant.example"}
        self.assertEqual(table.post(self.url + "/undo", headers=evil).status_code, 403)
        # Un nom de domaine piégé qui pointe vers 127.0.0.1 n'est pas le PC de la table.
        self.assertEqual(self.client("piege.example").get(self.url).status_code, 401)

    def test_upload_name_cannot_choose_the_path(self) -> None:
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ecrase.wav"
        npc = self.db.list_npcs(self.cid)[0]
        self.client().post(f"/api/voices/upload/{npc['id']}",
                           files={"audio": (outside.as_posix(), b"pas un vrai son" * 100, "audio/wav")})
        self.assertFalse(outside.exists())

    def test_entities_belong_to_their_campaign(self) -> None:
        other = self.db.duplicate_campaign(self.cid)
        table = self.client()
        self.assertEqual(table.patch(f"/api/campaigns/{other}/players/{self.hero['id']}", json={"hp": 1}).status_code, 404)
        self.assertEqual(table.delete(f"/api/campaigns/{other}/players/{self.hero['id']}").status_code, 404)

    async def test_restart_keeps_the_old_game(self) -> None:
        await self.play("J'attends.", "Le feu crépite doucement dans la grande cheminée.")
        self.db.update_player(self.hero["id"], {"gold": 1})
        pc = self.client()
        fresh = pc.post(f"/api/campaigns/{self.cid}/restart").json()
        titles = [c["title"] for c in self.db.list_campaigns()]
        self.assertTrue(any("(ancienne partie)" in t for t in titles), titles)
        self.assertNotIn("J'attends.", [m["text"] for m in fresh["messages"]])
        self.assertNotEqual(fresh["players"][0]["gold"], 1)
        old = next(c for c in self.db.list_campaigns() if "(ancienne partie)" in c["title"])
        self.assertIn("J'attends.", [m["text"] for m in self.engine.get_snapshot(old["id"])["messages"]])
        first = pc.post("/api/scenarios/library/la_fleche_aveugle_au_ciel/load").json()["campaign"]["id"]
        second = pc.post(f"/api/campaigns/{first}/restart").json()["campaign"]["id"]
        self.assertNotEqual(first, second)
        self.assertTrue(self.db.get_campaign(first))
        self.assertEqual(self.phone().post(f"/api/campaigns/{first}/restart").status_code, 403)


class RuleTests(Table):
    def fight(self, **enemy) -> None:
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 90, "ac": 10, "damage_dice": "1d4", **enemy}])

    async def test_each_hero_waits_for_their_turn(self) -> None:
        self.fight()
        fighter = self.engine.current_fighter(self.cid)
        other = self.friend if fighter["id"] == self.hero["id"] else self.hero
        before = self.db.get_campaign(self.cid)["combat"]
        rolls, notes = self.engine.execute_player_combat_action(self.cid, other["id"])
        self.assertEqual(rolls, [])
        self.assertIn(fighter["name"], notes[0])
        self.assertEqual(before, self.db.get_campaign(self.cid)["combat"])
        with self.assertRaises(DialogueError):
            await self.gm.handle_player_turn(self.cid, other["id"], other["name"], "J'attaque", "combat_attack")

    async def test_potion_and_rest_outside_combat(self) -> None:
        self.db.update_player(self.hero["id"], {"hp": 0, "conditions": ["Inconscient"]})
        await self.play("Je bois une potion", "[NARRATEUR] La potion fait effet.", action_type="combat_item", item_name="potion")
        healed = self.db.get_player(self.hero["id"])
        self.assertGreater(healed["hp"], 0)
        self.assertEqual(healed["conditions"], [])
        self.engine.rest_party(self.cid, "long")
        self.assertEqual(self.db.get_player(self.hero["id"])["hp"], self.hero["hp_max"])

    async def test_rest_told_in_words(self) -> None:
        self.db.update_player(self.hero["id"], {"hp": 1})
        await self.play("Faut-il dormir ici ?", '[NARRATEUR] Peut-être.\n[STATE] {"elapsed_minutes": 480}')
        self.assertEqual(self.db.get_player(self.hero["id"])["hp"], 1)
        await self.play("Nous dormons jusqu'au matin.", '[NARRATEUR] La nuit passe.\n[STATE] {"elapsed_minutes": 480}')
        self.assertEqual(self.db.get_player(self.hero["id"])["hp"], self.hero["hp_max"])

    async def test_defeat_has_a_price_and_the_story_goes_on(self) -> None:
        for p in (self.hero, self.friend):
            self.db.update_player(p["id"], {"hp": 1})
        self.fight(attack_bonus=12, damage_dice="8d8")
        for _ in range(30):
            fighter = self.engine.current_fighter(self.cid)
            if not self.db.get_campaign(self.cid)["combat"]["active"]:
                break
            self.engine.execute_player_combat_action(self.cid, fighter["id"], action="defend")
        camp = self.db.get_campaign(self.cid)
        self.assertFalse(camp["combat"]["active"])
        self.assertEqual({p["hp"] for p in self.db.list_players(self.cid)}, {1})
        self.assertTrue(any("DÉFAITE" in e for e in camp["director_meta"]["pending_events"]))

    async def test_gold_needs_a_source_and_a_limit(self) -> None:
        gold = self.hero["gold"]
        state = '[STATE] {"player_updates": [{"gold_delta": 99999}]}'
        await self.play("Je regarde le ciel.", "[NARRATEUR] Le vent se lève.\n" + state)
        self.assertEqual(self.db.get_player(self.hero["id"])["gold"], gold)
        await self.play("Je prends la récompense.", "[NARRATEUR] Il vous tend une bourse.\n" + state)
        self.assertEqual(self.db.get_player(self.hero["id"])["gold"], gold + MAX_GOLD_GAIN)
        self.engine.apply_gm_intents(self.cid, self.hero["id"], {"player_updates": [{"gold_delta": -5000}]})
        self.assertEqual(self.db.get_player(self.hero["id"])["gold"], gold + MAX_GOLD_GAIN)

    async def test_malformed_model_values_do_not_crash(self) -> None:
        self.engine.start_combat(self.cid, [{"name": "Rat", "hp_max": "beaucoup", "ac": None, "damage_dice": "1d6 poison"}])
        self.engine.apply_gm_intents(self.cid, self.hero["id"], {
            "npc_updates": [{"npc_id": "npc_bram", "relation_delta": "+5 points"}],
            "player_updates": [{"hp_delta": "aucun", "gold_delta": None}, "texte"]})

    async def test_travel_follows_the_map(self) -> None:
        snap = instantiate_scenario_pack(self.db, self.engine, load_scenario_pack_by_id("la_fleche_aveugle_au_ciel"))
        self.cid, self.hero = snap["campaign"]["id"], snap["players"][0]
        places = {l["name"]: l["id"] for l in snap["locations"]}
        altar = next(i for n, i in places.items() if "24" in n)
        start = snap["campaign"]["current_location_id"]
        res = await self.play("Je vais au sommet.", f'[NARRATEUR] Vous montez.\n[STATE] {{"move_to_location": "{altar}"}}')
        self.assertEqual(res["state"]["campaign"]["current_location_id"], start)
        self.assertTrue(any("🧭" in f for f in res["facts"]))
        hall = next(i for n, i in places.items() if "Salle 1 " in n)
        res = await self.play("J'entre dans la tour.", f'[NARRATEUR] Vous entrez.\n[STATE] {{"move_to_location": "{hall}"}}')
        self.assertEqual(res["state"]["campaign"]["current_location_id"], hall)


class StoryTests(Table):
    def test_only_a_real_action_ends_the_story(self) -> None:
        broken = "La hache s'abat : l'autel vole en éclats."
        for text in ("Je détruis l'autel.", "Je renonce au vœu et je détruis l'autel.",
                     "Sans hésiter je brise l'autel !", "Je ne crains rien, je fracasse l'autel."):
            self.assertTrue(destruction_done(text, broken), text)
        for text in ("Comment pourrait-on détruire l'autel ?", "Je ne détruis pas l'autel.",
                     "Si je détruis l'autel, le lac vivra.", "Je refuse de briser l'autel.",
                     "Je pourrais détruire l'autel.", "Je promets de détruire l'autel."):
            self.assertFalse(destruction_done(text, broken), text)
        for story in ("Vous tentez de détruire l'autel.", "L'autel ne se brise pas.", "L'autel résiste et reste intact.",
                      "La brise souffle sur l'autel."):
            self.assertFalse(destruction_done("Je détruis l'autel.", story), story)
        self.assertTrue(wish_done("Je formule mon vœu !", "La foudre frappe et exauce votre souhait."))
        self.assertFalse(wish_done("Et si je fais un vœu ?", "La foudre frappe et exauce votre souhait."))

    async def test_model_cannot_announce_the_ending(self) -> None:
        snap = instantiate_scenario_pack(self.db, self.engine, load_scenario_pack_by_id("la_fleche_aveugle_au_ciel"))
        self.cid, self.hero = snap["campaign"]["id"], snap["players"][0]
        final = self.db.get_story_node_by_key(self.cid, "node_sommet_autel")
        self.engine.director.set_flag(self.cid, "altar_route_found")
        self.engine.apply_gm_intents(self.cid, self.hero["id"], {"move_to_location": final["location_id"]})
        title = snap["quests"][0]["title"]
        self.db.upsert_quest(self.cid, {"title": "Quête secondaire", "giver_npc_id": "mj_improvise"})
        claim = ('\n[STATE] {"nodes_resolved": ["node_sommet_autel"], '
                 f'"quest_updates": [{{"title": "{title}", "status": "completed"}}]}}')
        await self.play("Comment pourrait-on détruire l'autel ?", "[NARRATEUR] Les runes luisent." + claim)
        self.assertEqual(self.db.get_story_node(final["id"])["status"], "active")
        self.assertEqual({q["status"] for q in self.db.list_quests(self.cid)}, {"active"})
        await self.play("Je détruis l'autel !", "[NARRATEUR] L'autel se brise en deux." + claim)
        self.assertEqual({q["title"]: q["status"] for q in self.db.list_quests(self.cid)},
                         {title: "completed", "Quête secondaire": "active"})

    def record(self, text: str, **kwargs) -> list[str]:
        return social_memory.record_turn_social_events(
            self.db, self.engine.get_snapshot(self.cid), self.hero["name"], text, **kwargs)

    def test_promises(self) -> None:
        for text in ("Je te regarde.", "Je vous suis.", "Qui a brisé le serment ?", "Je te promets quoi, au juste ?",
                     "Je ne te promets rien."):
            self.record(text)
        self.assertEqual(self.db.list_social_facts(self.cid), [])
        for text in ("Bram, je te rapporterai la broche en or.", "Bram, je te rapporterai la broche en or."):
            self.record(text)
        self.assertEqual([f["kind"] for f in self.db.list_social_facts(self.cid)], ["promise"])

    def test_hostility(self) -> None:
        bram = self.db.get_npc("npc_bram")
        self.record("Je frappe à la porte.")
        self.record("Je n'attaque pas Bram.")
        self.assertEqual(self.db.get_npc("npc_bram")["relation"], bram["relation"])
        self.record("J'attaque Bram !")
        angry = self.db.get_npc("npc_bram")["relation"]
        self.assertLess(angry, bram["relation"])
        self.record("Je frappe Bram encore !", action_type="combat_attack")
        self.assertEqual(self.db.get_npc("npc_bram")["relation"], angry)

    def test_model_events_must_quote_the_player(self) -> None:
        quote = "vous reverrez votre fille, sur mon honneur"
        event = {"type": "promesse", "pnj": "Bram l'Aubergiste", "mots": quote}
        name = self.db.get_npc("npc_bram")["name"]
        event["pnj"] = name
        self.record("Je bois ma bière.", proposals=[event])
        self.record("Quoi ?", proposals="n'importe quoi")
        self.assertEqual(self.db.list_social_facts(self.cid), [])
        self.record(f"Bram, {quote}.", proposals=[event])
        self.assertEqual(len(self.db.list_social_facts(self.cid)), 1)


class MemoryOrderTests(unittest.TestCase):
    def test_voice_waits_while_the_model_loads(self) -> None:
        import threading
        from backend.tts_service import TTSService
        tts, placed, order = TTSService(), threading.Event(), []
        tts._model, tts._state = object(), "ready"
        tts.make_room(placed)
        self.assertIsNone(tts._model)
        job = tts._executor.submit(lambda: order.append("voix"))
        order.append("modèle")
        placed.set()
        job.result(timeout=5)
        self.assertEqual(order, ["modèle", "voix"])


class OffGameTests(Table):
    """Le joueur parle au MJ, pas au personnage en face."""

    async def ask(self, text: str, action_type: str = "ooc", reply: str = "") -> dict:
        self.prompts = []

        async def chat(**kwargs):
            self.prompts.append(kwargs["user_prompt"])
            return reply

        async def story(**_):
            raise AssertionError("une question hors jeu ne doit pas lancer de scène")
            yield ""

        with patch.object(llama_service, "chat", chat), patch.object(llama_service, "stream_chat", story):
            return await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], text, action_type)

    async def test_what_belongs_to_the_story(self) -> None:
        expected = {
            "Est-ce que tu peux me répéter l'histoire ?": "recap", "Raconte-moi l'histoire depuis le début": "recap",
            "OK, est-ce que tu peux me dire combien d'argent il me reste ?": "question",
            "Combien il me reste de points de vie ?": "question", "Mes PV ?": "question",
            "MJ, comment marche le repos ?": "question", "Question hors jeu : qui est Lyra ?": "question",
            "Hors RP, je suis bloqué": "hint", "Maître du jeu, où sommes-nous ?": "where",
            "Raconte-moi l'histoire de la tour": "", "Combien coûte une chambre ?": "", "Je compte mon argent.": "",
            "Peux-tu me dire où est le bailli ?": "", "Tu peux répéter ?": "", "Je demande combien il me reste à payer.": "",
        }
        for text, kind in expected.items():
            self.assertEqual(off_game.classify(text), kind, text)

    async def test_sheet_questions_are_exact_and_leave_no_trace(self) -> None:
        self.db.update_player(self.hero["id"], {"gold": 17, "hp": 9})
        before = self.engine.get_snapshot(self.cid)
        for text, mode in (("Est-ce que tu peux me dire combien d'argent il me reste, et mes points de vie ?", "ooc"),
                           ("Combien d'argent il me reste et mes points de vie ?", "narrative")):
            res = await self.ask(text, mode)
            self.assertEqual(res["assistant"]["text"],
                             f"{self.hero['name']} : 17 pièces d'or, 9 points de vie sur {self.hero['hp_max']}.")
            self.assertEqual((res["messages"], self.prompts), ([], []))
            self.assertEqual(res["assistant"]["question"], text)
        everything = (await self.ask("Mon argent, mes points de vie, etc ?"))["assistant"]["text"]
        self.assertRegex(everything, r"17 pièces d'or, 9 points de vie.*niveau 1.*Potion de soin")
        after = self.engine.get_snapshot(self.cid)
        self.assertEqual(len(after["messages"]), len(before["messages"]))
        self.assertEqual(after["campaign"]["world_minutes"], before["campaign"]["world_minutes"])
        self.assertEqual(after["undo_label"], before["undo_label"])

    async def test_open_question_never_sees_the_secrets(self) -> None:
        camp, bram = self.db.get_campaign(self.cid), self.db.get_npc("npc_bram")
        res = await self.ask("Qui est Bram ?", reply="Bram tient l'auberge. Il te conn")
        self.assertEqual(res["assistant"]["text"], "Bram tient l'auberge.")
        self.assertNotIn(bram["secrets"], self.prompts[0])
        self.assertNotIn(camp["gm_secret_plot"], self.prompts[0])
        await self.ask("Et sa cave ?", reply="Tu ne le sais pas encore.")
        self.assertIn("Bram tient l'auberge.", self.prompts[0])
        self.assertIn("Je n'arrive pas", (await self.ask("Pourquoi ?"))["assistant"]["text"])

    async def test_npc_addressed_by_name_still_answers(self) -> None:
        name = self.db.get_npc("npc_bram")["name"]
        res = await self.play(f"@{name}: où sommes-nous ?", "Dans mon auberge, pardi.")
        self.assertEqual([m["speaker_name"] for m in res["messages"]], [name])


class ModelOutputTests(Table):
    """Défauts vus en jouant avec le vrai Qwen."""

    async def test_glued_or_misspelled_tags_are_never_spoken(self) -> None:
        name = self.db.get_npc("npc_bram")["name"]
        answer = (f"[NARRATEUR]Bram se penche vers la table.[NPN:{name}|bas]J'ai peur de la nuit.[NARRATEUR]Il se tait."
                  '[STATE]{"clocks_tick":[],"elapsed_minutes":3}[MEMORY]Bram a peur.[SUGGESTIONS]Insister | Partir')
        for size in (1, 3, 7, len(answer)):
            async def stream(**_):
                for i in range(0, len(answer), size):
                    yield answer[i:i + size]

            minutes = self.db.get_campaign(self.cid)["world_minutes"]
            with patch.object(llama_service, "stream_chat", stream):
                res = await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], f"Je regarde {size} fois.")
            told = " ".join(m["text"] for m in res["messages"])
            self.assertNotRegex(told, r"[\[{|]|NARRATEUR|NPN|elapsed|Insister", f"morceaux de {size}")
            self.assertEqual(res["suggested_actions"], ["Insister", "Partir"])
            self.assertEqual(self.db.get_campaign(self.cid)["world_minutes"], minutes + 3)
            self.db.pop_undo(self.cid)

    async def test_engine_talk_is_never_spoken(self) -> None:
        res = await self.play("Je lève ma torche.", "[NARRATEUR] La lueur monte.]\n[PNJ:|]\n"
                                                   "[L'horloge [clk_rituel_brasero] passe de 5/6 à — minuit approche.]")
        self.assertEqual(" ".join(m["text"] for m in res["messages"]), "La lueur monte.")

    async def test_state_without_its_tag_is_read_and_not_spoken(self) -> None:
        minutes = self.db.get_campaign(self.cid)["world_minutes"]
        res = await self.play("Je regarde.", '[NARRATEUR] La salle est calme.\n\nclues_found: ["clue_cle_bram"]\n'
                                            'flags_set: []\nelapsed_minutes: 4\n\nMEMORY: Rien.\nSUGGESTIONS: Sortir | Parler')
        self.assertEqual([m["text"] for m in res["messages"]], ["La salle est calme."])
        self.assertEqual(res["suggested_actions"], ["Sortir", "Parler"])
        self.assertEqual(self.db.get_campaign(self.cid)["world_minutes"], minutes + 4)
        self.assertTrue([f for f in res["facts"] if "🔎" in f])
        self.assertEqual(_parse_state('{"elapsed_minutes": 5, "npc_updates": [{"name": "Br'), {"elapsed_minutes": 5})

    async def test_an_item_really_taken_reaches_the_sheet(self) -> None:
        async def names(text: str, story: str) -> list[str]:
            await self.play(text, "[NARRATEUR] " + story)
            return [i["name"] for i in self.db.get_player(self.hero["id"])["inventory"]]

        before = await names("Je cherche.", "La salle est calme.")
        self.assertEqual(await names("Je prends la clé de fer noir.", "Ses doigts se referment sur la clé."), before,
                         "la clé n'a pas encore été découverte")
        self.engine.director.discover_clue(self.cid, "clue_cle_bram")
        self.assertEqual(await names("Je prends la clé de fer noir.", "Bram refuse et retire la clé de la main tendue."), before)
        after = await names("Je tends la main pour saisir la clé de fer noir pour ouvrir.", "Le métal est froid. Thorin attrape la clé.")
        self.assertEqual(after, [*before, "Clé de fer noir"])
        self.assertEqual(await names("Je prends la clé.", "Il prend la clé dans sa main."), after)

    async def test_a_potion_drunk_in_free_text_is_used_once(self) -> None:
        def potions() -> int:
            return sum(i["quantity"] for i in self.db.get_player(self.hero["id"])["inventory"] if i["kind"] == "consumable")

        self.db.update_player(self.hero["id"], {"hp": 3})
        had = potions()
        await self.play("Je ne bois pas ma potion.", "[NARRATEUR] Il la range.")
        await self.play("Je bois une potion de résurrection.", "[NARRATEUR] La fiole n'existe pas.")
        self.assertEqual((potions(), self.db.get_player(self.hero["id"])["hp"]), (had, 3))
        await self.play("J'avale la potion de soin d'un trait et je continue.", "[NARRATEUR] La chaleur revient.")
        self.assertEqual(potions(), had - 1)
        self.assertGreater(self.db.get_player(self.hero["id"])["hp"], 3)

    async def test_talking_instead_of_fighting_still_opens_the_finale(self) -> None:
        wood, ruins = (self.engine.find_location(self.cid, x) for x in ("loc_bois", "loc_ruines"))
        self.db.update_campaign(self.cid, {"current_location_id": wood["id"]})
        prompt = self.gm._build_dynamic_user_prompt(self.engine.get_snapshot(self.cid), [], self.hero["id"],
                                                    self.hero["name"], "J'avance.", [], False)
        self.assertIn(f"FERMÉ : {ruins['name']}", prompt)
        blocked = await self.play("J'entre dans la Tour.", '[NARRATEUR] Il avance.\n[STATE] {"move_to_location": "loc_ruines"}')
        self.assertEqual(blocked["state"]["current_location"]["id"], wood["id"])
        self.assertIn("PAS entré", " ".join(self.db.get_campaign(self.cid)["director_meta"]["pending_events"]))
        self.engine.director.discover_clue(self.cid, "clue_passage_grizak")
        await self.play("Je remercie le gobelin.", "[NARRATEUR] Le vent tombe.")
        self.assertTrue(self.engine.can_travel(self.cid, ruins["id"])[0])

    async def test_lost_player_gets_a_plain_answer(self) -> None:
        for text in ("Où sommes-nous et que nous reste-t-il à faire ?", "On en est où ?", "Quelle est notre mission ?"):
            self.assertEqual(off_game.classify(text), "where", text)

        async def cut(**_):
            return "Vous êtes à l'auberge. Il reste à trouver le bailli. Ensuite, vous pour"

        with patch.object(llama_service, "chat", cut):
            res = await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], "Où sommes-nous ?")
        self.assertEqual(res["assistant"]["text"], "Vous êtes à l'auberge. Il reste à trouver le bailli.")
        for text in ("Où est Bram ?", "Je demande où sommes-nous.", "Quel est le secret de Bram ?"):
            self.assertEqual(off_game.classify(text), "", text)

    async def test_plain_statement_is_not_a_promise(self) -> None:
        name = self.db.get_npc("npc_bram")["name"]
        for text, kept in (("Nous dormons ici jusqu'au matin.", 0), ("On vous ramènera la clé, comptez dessus.", 1)):
            state = json.dumps({"social": [{"type": "promesse", "pnj": name, "mots": text.rstrip(".")}]}, ensure_ascii=False)
            await self.play(text, f"[NARRATEUR] {name} hoche la tête ({kept}).\n[STATE] {state}")
            self.assertEqual(len([f for f in self.db.list_social_facts(self.cid) if f["kind"] == "promise"]), kept, text)
        self.assertIn("480", " ".join(_reality_notes(self.hero, "Nous dormons ici jusqu'au matin.")))

    async def test_offered_gear_and_failed_roll_moves(self) -> None:
        src = ["Les ondines offrent la lame de défenseur et l'armure de plaques."]
        self.assertEqual(_picked_up(self.hero, "Je ramasse la lame de défenseur dans le bassin.",
                                    "Les doigts tirent la lame hors du limon.", src), "lame de défenseur")
        self.assertEqual(_picked_up(self.hero, "Je plonge les mains pour déterrer cette armure de plaques avant la nuit.",
                                    "L'armure de plaques remonte entière.", src), "armure de plaques")
        self.assertEqual(_picked_up(self.hero, "Je tends la main vers l'anneau éclatant pour le récupérer.",
                                    "L'anneau glisse et Thorin le passe à son poignet.", ["Un anneau brille."]), "anneau éclatant")
        self.assertEqual(_picked_up(self.hero, "Je prends une armure.", "Il enfile l'armure.", ["Une salle vide."]), "")
        snap = instantiate_scenario_pack(self.db, self.engine, load_scenario_pack_by_id("la_fleche_aveugle_au_ciel"))
        cid = snap["campaign"]["id"]
        rec = self.engine.director.reconcile_narration_with_state
        self.assertFalse(rec(cid, "Je franchis la porte de la Salle 1.", "La porte lui résiste.", had_failed_roll=True)[1])
        self.assertTrue(rec(cid, "Je franchis la porte de la Salle 1.", "Lyana franchit le seuil derrière lui.",
                            had_failed_roll=True)[1])

    async def test_a_told_move_is_recorded(self) -> None:
        snap = instantiate_scenario_pack(self.db, self.engine, load_scenario_pack_by_id("la_fleche_aveugle_au_ciel"))
        self.cid, self.hero = snap["campaign"]["id"], snap["players"][0]

        async def place(text: str, story: str) -> str:
            return (await self.play(text, "[NARRATEUR] " + story))["state"]["current_location"]["name"]

        self.assertIn("Campement", await place("Je demande où mène la Salle 1.", "Personne n'entre dans la Salle 1."))
        self.assertIn("Campement", await place("J'avance.", "Si Thorin franchit le seuil de la Salle 1, tout changera."))
        self.assertIn("Salle 1 ", await place("Je m'enfonce dans le hall sombre.", "Thorin franchit le seuil de la Salle 1."))
        prompt = self.gm._build_dynamic_user_prompt(self.engine.get_snapshot(self.cid), [], self.hero["id"],
                                                    self.hero["name"], "J'avance.", [], False)
        self.assertRegex(prompt, r"LIEU ENREGISTRÉ : Salle 1 .*identifiants : \w+ = ")
        self.assertNotRegex(prompt.split("LIEU ENREGISTRÉ")[1].split("🔒")[0], "Salle 24")

    async def test_an_npc_quoting_someone_keeps_the_floor(self) -> None:
        name = self.db.get_npc("npc_bram")["name"]
        res = await self.play("Je l'écoute.", f"[PNJ:{name}|bas] Le bailli m'a remis une clé. Il m'a dit : « Garde-la, Bram. » "
                                             "Et depuis, la cloche sonne toute seule.")
        self.assertEqual([m["speaker_name"] for m in res["messages"]], [name])
        res = await self.play("Je l'écoute encore.", f"[PNJ:{name}|bas] Il pose son torchon. « Tu veux savoir ? »")
        self.assertEqual([m["speaker_name"] for m in res["messages"]], ["Maître du Jeu", name])

    async def test_player_claims_are_checked_against_the_sheet(self) -> None:
        claims = {"Je sors mon pistolet laser de mon sac.": "pistolet laser", "Je me téléporte au repaire.": "téléporter",
                  "Je ramasse les 5000 pièces d'or.": "argent", "J'annonce que la quête est terminée.": "fini",
                  "Je bois une potion de résurrection.": "résurrection"}
        for text, word in claims.items():
            self.assertIn(word, " ".join(_reality_notes(self.hero, text)), text)
        for text in ("Je sors ma hache.", "Je bois une potion de soin.", "Je pose ma main sur la table.",
                     "Je prends la chope.", "Je sors de l'auberge.", "Je regarde le ciel."):
            self.assertEqual(_reality_notes(self.hero, text), [], text)

    async def test_model_cannot_rush_a_clock(self) -> None:
        clock = self.db.list_threat_clocks(self.cid)[0]
        for n in range(4):
            self.engine.director.apply_director_intents(self.cid, {"clocks_tick": [{"id": clock["clock_key"], "delta": 5}]})
            self.engine.director.finalize_turn(self.cid, made_progress=True, in_combat=False)
        self.assertEqual(self.db.list_threat_clocks(self.cid)[0]["segments_filled"], clock["segments_filled"] + 1)

    async def test_shared_names_do_not_reveal_a_clue(self) -> None:
        res = await self.play(
            "Je prends le sceau.",
            "[NARRATEUR] Le sceau du bailli est froid. Dame Lyra vous observe au nom du Conseil.\n"
            '[STATE] {"clues_found": ["[clue_invente] Le sceau a des rainures"], "flags_set": ["sceau_touche"]}')
        self.assertFalse([f for f in res["facts"] if "🔎" in f or "🏷️" in f])


class UndoTests(Table):
    async def test_undo_restores_everything(self) -> None:
        def photo():
            snap = self.engine.get_snapshot(self.cid)
            snap.pop("undo_label")
            return snap, self.db.list_memories(self.cid), self.db.list_social_facts(self.cid)

        await self.play("Je salue Bram.", "[NARRATEUR] Bram hoche la tête.")
        await self.gm.settle_background(self.cid)
        before = photo()
        forge = "La Forge des Pierres-Rouges"
        await self.play("Bram, je te promets de revenir. Je prends la bourse.",
                        "[NARRATEUR] Il vous tend une bourse de pièces.\n"
                        f'[STATE] {{"move_to_location": "{forge}", "elapsed_minutes": 90, "flags_set": ["bourse_prise"],'
                        '"player_updates": [{"gold_delta": 20, "hp_delta": -3}],'
                        '"npc_updates": [{"npc_id": "npc_bram", "relation_delta": 10}],'
                        '"quest_updates": [{"title": "Revenir"}]}\n[MEMORY] Une promesse a été faite.')
        await self.gm.settle_background(self.cid)
        self.assertNotEqual(before, photo())
        self.assertIn("je te promets", self.db.undo_label(self.cid))
        self.assertIsNotNone(self.db.pop_undo(self.cid))
        self.assertEqual(before, photo())

    async def test_undo_keeps_dialogues_voices_and_new_heroes(self) -> None:
        name = self.db.get_npc("npc_bram")["name"]
        await self.play(f"@{name} : Bonsoir.", f"[PNJ:{name}|calme] Bonsoir, étranger.")
        await self.play("J'attends.", "[NARRATEUR] Le feu crépite.")
        self.db.update_npc("npc_bram", {"voice_speaker": "voix_choisie"})
        newcomer = self.db.create_player(self.cid, {"name": "Nyx"})
        self.db.pop_undo(self.cid)
        self.assertEqual(self.db.get_npc("npc_bram")["voice_speaker"], "voix_choisie")
        self.assertIsNotNone(self.db.get_player(newcomer["id"]))
        with self.db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM npc_dialogues").fetchone()[0], 1)

    async def test_undo_is_bounded_and_private_to_its_campaign(self) -> None:
        copy = self.db.duplicate_campaign(self.cid)
        for n in range(14):
            self.db.push_undo(self.cid, f"tour {n}")
        self.assertIsNone(self.db.pop_undo(copy))
        labels = []
        while (label := self.db.pop_undo(self.cid)) is not None:
            labels.append(label)
        self.assertEqual(labels, [f"tour {n}" for n in range(13, 3, -1)])


class VoiceTests(Table):
    async def test_stop_voice_skips_the_rest_of_the_turn(self) -> None:
        spoken = []

        async def speak(text, **_):
            spoken.append(text)
            self.gm.stop_voice(self.cid)
            return {"audio_url": "", "streamed": True}

        answer = "[NARRATEUR] La porte grince longuement. Un vent froid traverse la grande salle. Personne ne bouge plus."
        events = []

        async def emit(evt):
            events.append(evt["type"])

        with (patch.dict(settings._data, tts_enabled=True),
              patch("backend.gm_orchestrator.tts_service.stream_utterance_pcm", speak)):
            await self.play("J'ouvre la porte.", answer, emit=emit)
            first_turn = len(spoken)
            await self.play("J'écoute.", answer.replace("porte", "trappe").replace("vent", "souffle"), emit=emit)
        self.assertEqual(first_turn, 1)
        self.assertEqual(len(spoken), 2)
        self.assertEqual(events.count("turn_complete"), 2)


class CompilerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(scenario_compiler, "DATA_DIR", self.root))

    async def test_interrupted_compilation_resumes(self) -> None:
        text = ("Bloc un. " * 700) + "\n\n" + ("Bloc deux. " * 700)
        calls = []

        async def flaky(**kwargs):
            calls.append(kwargs["user_prompt"])
            if len(calls) == 2:
                raise RuntimeError("Coupure")
            return "Résumé."

        with patch.object(llama_service, "chat", flaky):
            with self.assertRaises(RuntimeError):
                await scenario_compiler.compile_text_to_pack(text)
            first_block = calls[0]
            pack = await scenario_compiler.compile_text_to_pack(text)
        self.assertEqual(calls.count(first_block), 1)
        self.assertIn("L'IA n'a pas su lire", pack["compile_warnings"][0])

    def test_story_can_always_be_finished(self) -> None:
        pack = normalize_scenario_pack({"title": "Essai", "locations": [{"name": "A", "danger_level": "élevé"}], "story_nodes": [
            {"title": "Début", "unlock_flags": ["cle"]},
            {"title": "Porte", "required_flags": ["jamais_produit"]},
            {"title": "Fin", "required_flags": ["cle"], "clues": [{"text": "x", "dc": "dur"}]}]})
        notes = scenario_compiler.repair_story_graph(pack["story_nodes"], pack["threat_clocks"])
        self.assertEqual(len(notes), 2)
        self.assertEqual([n["status"] for n in pack["story_nodes"]], ["active", "available", "locked"])
        self.assertEqual(pack["story_nodes"][-1]["node_type"], "climax")

    def test_saving_keeps_the_previous_version(self) -> None:
        for pitch in ("ancien", "nouveau"):
            path = scenario_compiler.save_scenario_pack({"title": "Essai", "pitch": pitch}, self.root)
        self.assertIn("nouveau", path.read_text(encoding="utf-8"))
        self.assertIn("ancien", path.with_suffix(".json.bak").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
