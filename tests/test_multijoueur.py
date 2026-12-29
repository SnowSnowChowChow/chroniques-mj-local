"""Plusieurs téléphones à la même table : un appareil, un héros. Aucun modèle, aucune voix, aucune donnée réelle."""
from __future__ import annotations

import asyncio
import io
import shutil
import unittest
import wave
from datetime import datetime
from unittest.mock import AsyncMock, patch

from backend import hero_sheet, main
from backend.default_campaign import PLAYER_TEMPLATES
from backend.gm_orchestrator import llama_service
from test_revision_v35 import AccessTests as _Access

STATS = {"FOR": 14, "DEX": 13, "CON": 14, "INT": 12, "SAG": 12, "CHA": 12}


class PhoneTests(_Access):
    def setUp(self) -> None:
        super().setUp()
        main.hub._turn_locks.clear()  # Un verrou reste lié à la boucle du test qui l'a créé.
        self.ana, self.bob, self.pc = self.phone(), self.phone(), self.client()
        self.h1, self.h2 = (f"{self.url}/players/{p['id']}" for p in (self.hero, self.friend))

    def test_one_phone_one_hero(self) -> None:
        self.assertEqual(self.ana.get(self.url + "/me").json()["player_id"], "")
        self.assertEqual(self.ana.post(self.h1 + "/claim").status_code, 200)
        refused = self.bob.post(self.h1 + "/claim")
        self.assertEqual(refused.status_code, 409)
        self.assertIn(self.hero["name"], refused.json()["detail"])
        self.assertEqual(self.ana.get(self.url + "/me").json()["player_id"], self.hero["id"])
        # Changer de héros rend le premier disponible.
        self.assertEqual(self.ana.post(self.h2 + "/claim").status_code, 200)
        self.assertEqual(self.bob.post(self.h1 + "/claim").status_code, 200)
        claimed = {p["name"]: p["claimed"] for p in self.pc.get(self.url).json()["players"]}
        self.assertEqual(set(claimed.values()), {True})

    def test_test_session_is_optional_and_controlled_from_the_table(self) -> None:
        self.enterContext(patch.object(main, "feedback_recorder", main.feedback.Feedback()))
        path = self.url + "/feedback"
        self.ana.post(self.h1 + "/claim")
        hero = {"player_id": self.hero["id"]}
        self.assertTrue(self.ana.get(path + "/status").json()["enabled"])  # Là d'office, même après un redémarrage.
        self.assertEqual(self.pc.post(path + "/status?enabled=false").status_code, 200)
        self.assertFalse(self.ana.get(path + "/status").json()["enabled"])
        self.assertEqual(self.ana.post(path + "/begin", data=hero).status_code, 409)
        self.assertEqual(self.ana.post(path + "/status?enabled=true").status_code, 403)
        self.assertEqual(self.pc.post(path + "/status?enabled=true").status_code, 200)
        self.assertTrue(self.ana.get(path + "/status").json()["enabled"])
        self.assertEqual(self.bob.post(path + "/begin", data=hero).status_code, 403)
        self.assertEqual(self.ana.get(path).status_code, 403)
        self.assertEqual(self.ana.get(path + "/audio/123").status_code, 403)
        self.assertEqual(self.pc.get(path).json()["notes"], [])

    @unittest.skipUnless(shutil.which("ffmpeg"), "Décodage des notes vocales avec FFmpeg")
    def test_audio_note_keeps_start_turn_even_if_someone_plays(self) -> None:
        self.enterContext(patch.object(main, "feedback_recorder", main.feedback.Feedback()))
        path = self.url + "/feedback"
        self.ana.post(self.h1 + "/claim")
        self.bob.post(self.h2 + "/claim")
        self.pc.post(path + "/status?enabled=true")
        hero = {"player_id": self.hero["id"]}
        other = {"player_id": self.friend["id"]}
        action = self.db.add_message(self.cid, {"role": "player", "speaker_name": self.friend["name"], "text": "Je guette."})
        self.db.add_message(self.cid, {"role": "narrator", "text": "La nuit tombe."})
        first = self.ana.post(path + "/begin", data=hero).json()
        self.assertEqual(first["turn"], 1)
        self.assertIsNotNone(datetime.fromisoformat(first["started_at"]).utcoffset())
        self.db.add_message(self.cid, {"role": "player", "text": "Je ferme la porte."})
        second = self.bob.post(path + "/begin", data=other).json()
        self.assertEqual(second["turn"], 2)
        self.pc.post(path + "/status?enabled=false")
        before = self.db.count_messages(self.cid)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            stream.writeframes(b"\x00\x00" * 8000)
        def send(client, person, token):
            return client.post(path + "/audio", data={**person, "token": token},
                               files={"audio": ("note.wav", buffer.getvalue(), "audio/wav")})
        self.assertEqual(send(self.bob, other, first["id"]).status_code, 409)
        self.assertEqual(send(self.bob, other, second["id"]).status_code, 200)
        reply = send(self.ana, hero, first["id"])
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["turn"], 1)
        self.assertEqual(send(self.ana, hero, first["id"]).status_code, 409)
        self.assertEqual(self.db.count_messages(self.cid), before)
        notes = self.pc.get(path).json()["notes"]
        self.assertEqual(len(notes), 2)
        note = next(n for n in notes if n["id"] == first["id"])
        self.assertEqual((note["turn"], note["player"], note["action_id"]), (1, self.hero["name"], action["id"]))
        self.assertEqual(note["started_at"], first["started_at"])
        self.assertEqual(note["duration"], 0.5)
        audio = path + "/audio/" + note["id"]
        self.assertEqual(self.pc.get(audio).content[:4], b"RIFF")
        self.assertEqual(self.bob.get(audio).status_code, 403)
        self.assertNotIn(note["id"], self.ana.get(self.url).text)

    def test_device_id_never_leaves_the_server(self) -> None:
        self.ana.post(self.h1 + "/claim")
        device = self.ana.cookies.get("chroniques_appareil")
        self.assertTrue(device)
        for who in (self.pc, self.bob):
            self.assertNotIn(device, who.get(self.url).text)

    def test_only_the_gm_releases_a_hero(self) -> None:
        self.ana.post(self.h1 + "/claim")
        self.assertEqual(self.bob.post(self.h1 + "/release").status_code, 403)
        self.assertEqual(self.pc.post(self.h1 + "/release").status_code, 200)
        self.assertEqual(self.bob.post(self.h1 + "/claim").status_code, 200)

    def test_a_phone_only_speaks_for_its_hero(self) -> None:
        turn = AsyncMock(return_value={"facts": []})
        with patch.object(self.gm, "handle_player_turn", turn):
            body = {"text": "J'ouvre la porte.", "player_id": self.hero["id"], "player_name": "Un autre"}
            self.assertEqual(self.ana.post(self.url + "/action", json=body).status_code, 403)
            self.ana.post(self.h1 + "/claim")
            self.assertEqual(self.ana.post(self.url + "/action", json=body).status_code, 200)
            self.assertEqual(turn.await_args.kwargs["player_name"], self.hero["name"])
            self.assertEqual(self.bob.post(self.url + "/action", json=body).status_code, 403)
            self.assertEqual(self.pc.post(self.url + "/action", json=body).status_code, 200)
            self.bob.post(self.h2 + "/claim")
            self.assertEqual(self.bob.post(self.url + "/action", json=body).status_code, 403)
            with patch.object(main.stt_service, "transcribe", AsyncMock(return_value={"text": "Bonjour."})):
                sent = self.bob.post(self.url + "/voice-action", files={"audio": ("v.webm", b"x" * 900)})
            self.assertEqual(sent.status_code, 200)
            self.assertEqual(turn.await_args.kwargs["player_id"], self.friend["id"])
            # À relire : le texte revient au téléphone, sans jouer le tour ni rien montrer à la table.
            before, shown = turn.await_count, AsyncMock()
            with patch.object(main.stt_service, "transcribe", AsyncMock(return_value={"text": " Bonjour. "})), patch.object(main.hub, "broadcast", shown):
                draft = self.bob.post(self.url + "/voice-action", files={"audio": ("v.webm", b"x" * 900)}, data={"draft": "true"})
            self.assertEqual(draft.json(), {"transcript": "Bonjour.", "empty": False})
            self.assertEqual((turn.await_count, shown.await_count), (before, 0))
        roll = {"player_id": self.hero["id"], "expression": "1d20"}
        self.assertEqual(self.bob.post(self.url + "/roll", json=roll).status_code, 403)
        move = {"player_id": self.hero["id"], "x": 1, "y": 1}
        self.assertEqual(self.bob.post(self.url + "/combat/move", json=move).status_code, 403)

    def test_sheet_is_edited_by_its_player_only(self) -> None:
        self.ana.post(self.h1 + "/claim")
        good = {"name": "Borin", "backstory": "Fils de la forge.", "avatar_color": "#112233"}
        self.assertEqual(self.bob.patch(self.h1 + "/sheet", json=good).status_code, 403)
        gold = self.hero["gold"]
        self.assertEqual(self.ana.patch(self.h1 + "/sheet", json={**good, "gold": 9999, "hp": 999}).status_code, 200)
        hero = self.db.get_player(self.hero["id"])
        self.assertEqual((hero["name"], hero["gold"], hero["hp"]), ("Borin", gold, self.hero["hp"]))
        self.assertEqual(self.ana.patch(self.h1 + "/sheet", json={"name": self.friend["name"].upper()}).status_code, 409)
        self.assertEqual(self.ana.patch(self.h1 + "/sheet", json={"name": "   "}).status_code, 409)
        self.assertEqual(self.ana.patch(self.h1 + "/sheet", json={"avatar_color": "red;x"}).status_code, 422)

    def test_renamed_in_combat(self) -> None:
        self.engine.start_combat(self.cid, [{"name": "Brute", "hp_max": 90, "damage_dice": "1d4"}])
        self.ana.post(self.h1 + "/claim")
        self.ana.patch(self.h1 + "/sheet", json={"name": "Borin"})
        names = [c["name"] for c in self.db.get_campaign(self.cid)["combat"]["combatants"]]
        self.assertIn("Borin", names)

    def test_bag(self) -> None:
        self.ana.post(self.h1 + "/claim")
        bag = lambda who: {i["name"]: i for i in self.db.get_player(who["id"])["inventory"]}
        potion = next(i for i in bag(self.hero).values() if i["kind"] == "consumable")
        before = bag(self.friend).get(potion["name"], {}).get("quantity", 0)
        do = lambda **body: self.ana.post(self.h1 + "/items", json=body).status_code
        self.assertEqual(do(item=potion["id"], action="give", target_id=self.friend["id"]), 200)
        self.assertEqual(bag(self.hero)[potion["name"]]["quantity"], potion["quantity"] - 1)
        self.assertEqual(bag(self.friend)[potion["name"]]["quantity"], before + 1)
        self.assertEqual(do(item=potion["id"], action="give", target_id=self.hero["id"]), 409)
        armor = next(i for i in bag(self.hero).values() if i["kind"] == "armor")
        self.assertEqual(do(item=armor["id"], action="drop"), 409)
        self.assertEqual(do(item=armor["id"], action="equip"), 409)
        self.assertEqual(do(item="inconnu", action="drop"), 409)
        self.assertEqual(self.bob.post(self.h1 + "/items", json={"item": potion["id"], "action": "drop"}).status_code, 403)

    def test_equip_one_weapon(self) -> None:
        bag = hero_sheet.equip(PLAYER_TEMPLATES[1]["inventory"], "w_arc")
        self.assertEqual([i["name"] for i in bag if i.get("equipped")], ["Arc court de chasse"])

    def test_hero_created_on_a_phone_is_fair(self) -> None:
        make = lambda **body: self.ana.post(self.url + "/players", json={"name": "Zoé", "stats": STATS, **body})
        self.assertEqual(make(stats={**STATS, "FOR": 40}).status_code, 409)
        self.assertEqual(make(stats=dict.fromkeys(STATS, 17)).status_code, 409)
        self.assertEqual(make(proficient_skills=["Piratage du serveur"]).status_code, 409)
        self.assertEqual(make(name=self.hero["name"].lower()).status_code, 409)
        reply = make(hp_max=999, ac=30, gold=5000, inventory=[{"name": "Canon", "kind": "weapon", "damage": "99d99"}],
                     weapon_name="Pistolet laser", weapon_stat="DEX", proficient_skills=["Technologie"])
        self.assertEqual(reply.status_code, 200)
        zoe = reply.json()["player"]
        self.assertEqual((zoe["hp_max"], zoe["hp"], zoe["ac"], zoe["gold"]), (22, 22, 13, 25))
        self.assertEqual([i["name"] for i in zoe["inventory"]], ["Pistolet laser", "Potion de soin mineure"])
        self.assertEqual(self.ana.get(self.url + "/me").json()["player_id"], zoe["id"])

    def test_every_ready_made_hero_fits_the_budget(self) -> None:
        for tpl in PLAYER_TEMPLATES:
            hero = hero_sheet.fair_hero({k: tpl[k] for k in ("stats", "proficient_skills")}, tpl)
            self.assertEqual((hero["hp_max"], hero["gold"]), (tpl["hp_max"], tpl["gold"]))

    def test_undo_keeps_who_plays_whom(self) -> None:
        self.db.push_undo(self.cid, "Tour")
        self.ana.post(self.h1 + "/claim")
        self.pc.post(self.url + "/undo")
        self.assertEqual(self.ana.get(self.url + "/me").json()["player_id"], self.hero["id"])

    async def test_two_players_at_once_both_get_their_turn(self) -> None:
        async def stream(**_):
            await asyncio.sleep(0.05)
            yield "[NARRATEUR] Le vent se lève."

        events: list[dict] = []
        with patch.object(llama_service, "stream_chat", stream), \
                patch.object(main.hub, "broadcast", AsyncMock(side_effect=lambda _, e: events.append(e))):
            fake = lambda: type("R", (), {"state": type("S", (), {"is_gm": True})(), "cookies": {}})()
            say = lambda p, t: main.player_text_action(fake(), self.cid, main.PlayerActionRequest(player_id=p["id"], player_name=p["name"], text=t))
            await asyncio.gather(say(self.hero, "Je regarde le ciel."), say(self.friend, "Je regarde le sol."))
        texts = [m["text"] for m in self.db.list_messages(self.cid) if m["role"] == "player"]
        self.assertEqual(texts[-2:], ["Je regarde le ciel.", "Je regarde le sol."])
        self.assertTrue(any(e.get("status") == "queued" and self.friend["name"] in e["detail"] for e in events))

    async def test_sheet_waits_for_the_turn(self) -> None:
        lock = main.hub.get_turn_lock(self.cid)
        gm = type("R", (), {"state": type("S", (), {"is_gm": True})(), "cookies": {}})()
        await lock.acquire()
        edit = asyncio.create_task(main.edit_sheet(gm, self.cid, self.hero["id"], main.SheetRequest(race="Géant")))
        await asyncio.sleep(0.05)
        self.assertFalse(edit.done())
        lock.release()
        await edit
        self.assertEqual(self.db.get_player(self.hero["id"])["race"], "Géant")

    def test_restart_warns_the_phones(self) -> None:
        with patch.object(main.hub, "broadcast", AsyncMock()) as sent:
            self.pc.post(self.url + "/restart")
        self.assertIn("table_moved", [c.args[1]["type"] for c in sent.await_args_list])

    async def test_slow_backup_link_is_closed(self) -> None:
        link = main.EventStream()
        with self.assertRaises(asyncio.QueueFull):
            for _ in range(3000):
                await link.send_json({})
        self.assertTrue(link.closed)

    def test_backup_link_needs_the_key(self) -> None:
        stranger = self.client("192.168.1.10:8443", "192.168.1.77")
        self.assertEqual(stranger.get(self.url + "/events").status_code, 401)


# Ne pas rejouer ici les tests d'accès de la V3.5.
for _name in [n for n in dir(_Access) if n.startswith("test_")]:
    setattr(PhoneTests, _name, None)
del _Access
