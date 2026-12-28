"""Écran télé : association, cloisonnement, contenu envoyé et suivi de la partie. Ni modèle, ni voix."""
from __future__ import annotations

import asyncio
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import access, battle_map, main, tv
from backend.config import settings
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.world_engine import WorldEngine

TV_IP = "192.168.1.60"


class ScreenTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Database(root / "partie.db")
        self.engine = WorldEngine(self.db, rng=random.Random(4))
        self.cid = seed_default_fantasy_campaign(self.db, heroes=True)["id"]
        for name, value in {"db": self.db, "engine": self.engine}.items():
            self.enterContext(patch.object(main, name, value))
        self.enterContext(patch.object(access, "table_key", lambda: "cle-de-test-suffisante"))
        self.enterContext(patch.object(tv, "MEDIA_DIR", root / "tele"))
        self.enterContext(patch.object(tv.pairing, "path", root / "teles.json"))
        self.enterContext(patch.object(tv.pairing, "pending", {}))
        self.enterContext(patch.object(tv.screens, "campaign_id", self.cid))
        self.media = root / "tele"
        self.pc = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 5000))

    def tele(self, ip: str = TV_IP) -> TestClient:
        return TestClient(tv.tv_only(main.app), base_url="http://192.168.1.10:8001", client=(ip, 5000))

    def paired(self) -> TestClient:
        tele = self.tele()
        code = tele.post("/api/tv/pair").json()["code"]
        self.assertEqual(self.pc.post("/api/tv/approve", json={"code": code}).status_code, 200)
        return tele

    # ---------- Accès ----------
    def test_a_tv_waits_for_the_gm(self) -> None:
        tele = self.tele()
        first = tele.post("/api/tv/pair").json()
        self.assertFalse(first["approved"])
        self.assertRegex(first["code"], r"^\d{4}$")
        self.assertEqual(tele.post("/api/tv/pair").json()["code"], first["code"])
        with self.assertRaises(WebSocketDisconnect), tele.websocket_connect("ws://192.168.1.10:8001/ws-tv") as ws:
            ws.receive_json()
        self.assertEqual(self.pc.get("/api/tv/host").json()["pending"], [first["code"]])
        self.pc.post("/api/tv/approve", json={"code": first["code"]})
        self.assertTrue(tele.post("/api/tv/pair").json()["approved"])
        self.assertFalse(self.tele("192.168.1.61").post("/api/tv/pair").json()["approved"])

    def test_a_tv_cannot_approve_itself_or_change_anything(self) -> None:
        tele = self.tele()
        code = tele.post("/api/tv/pair").json()["code"]
        for client in (tele, self.paired()):
            self.assertEqual(client.post("/api/tv/approve", json={"code": code}).status_code, 404)
            self.assertEqual(client.get("/api/tv/host").status_code, 404)
            self.assertEqual(client.get(f"/api/campaigns/{self.cid}").status_code, 404)
        # Même par la porte HTTPS des téléphones, le jeton de la télé n'ouvre pas la partie.
        lan = TestClient(main.app, base_url="https://192.168.1.10:8443", client=(TV_IP, 5000), cookies=tele.cookies)
        self.assertEqual(lan.get(f"/api/campaigns/{self.cid}").status_code, 401)
        self.assertEqual(lan.post("/api/tv/approve", json={"code": code}).status_code, 401)

    def test_a_phone_cannot_approve_a_tv(self) -> None:
        code = self.tele().post("/api/tv/pair").json()["code"]
        phone = TestClient(main.app, base_url="https://192.168.1.10:8443", client=("192.168.1.50", 5000))
        phone.get("/?key=cle-de-test-suffisante")
        self.assertEqual(phone.post("/api/tv/approve", json={"code": code}).status_code, 403)

    def test_forgetting_and_flooding(self) -> None:
        tele = self.paired()
        self.pc.post("/api/tv/forget")
        self.assertFalse(tele.get("/api/tv/status").json()["approved"])
        answers = [self.tele(f"10.0.0.{i}").post("/api/tv/pair").status_code for i in range(12)]
        self.assertEqual(answers.count(200), tv.MAX_PENDING)
        self.assertEqual(answers[-1], 429)

    def test_the_tv_port_serves_only_the_screen(self) -> None:
        tele = self.tele()
        self.assertIn("Écran télé", tele.get("/").text)
        self.assertEqual(tele.get("/static/tv.js").status_code, 200)
        for path in ("/api/campaigns", "/api/system/info", "/audio/x.wav", "/docs", "/openapi.json"):
            self.assertEqual(tele.get(path).status_code, 404, path)

    # ---------- Contenu ----------
    def test_no_secret_reaches_the_tv(self) -> None:
        snap = self.engine.get_snapshot(self.cid)
        with self.paired().websocket_connect("ws://192.168.1.10:8001/ws-tv") as ws:
            self.assertEqual(ws.receive_json()["type"], "hello")
            self.assertEqual(ws.receive_json()["type"], "options")
            view = ws.receive_json()["view"]
        sent = json.dumps(view, ensure_ascii=False)
        self.assertNotIn(snap["campaign"]["gm_secret_plot"][:40], sent)
        for npc in snap["npcs"]:
            speaker = json.dumps(tv.screens._speaker(npc["id"], npc["name"]), ensure_ascii=False)
            for field in ("secrets", "knows", "motivations", "crack_condition", "personality"):
                if npc[field]:
                    self.assertNotIn(npc[field][:30], sent + speaker)
        self.assertEqual(view["place"]["scene"], "taverne")

    def test_combat_shows_the_map(self) -> None:
        snap = self.engine.get_snapshot(self.cid)
        foe = {"id": "e1", "name": "Bandit", "kind": "npc", "x": 3, "y": 4, "hp": 9, "hp_max": 9, "alive": True, "damage": "1d6"}
        snap["combat"] = {"active": True, "round": 2, "turn_index": 0, "combatants": [foe],
                          "map": {"w": 12, "h": 9, "theme": "foret", "blocked": [[1, 1]], "reach": [[2, 2]]}}
        view = tv.view_of(snap)
        self.assertEqual(view["music"], "combat")
        self.assertEqual(view["combat"]["map"]["blocked"], [[1, 1]])
        self.assertNotIn("damage", view["combat"]["combatants"][0])

    def test_places_and_faces(self) -> None:
        for name, genre, scene in (
            ("L'Auberge du Cerf Borgne", "Fantasy", "taverne"), ("La Forge des Pierres-Rouges", "Fantasy", "forge"),
            ("Les Ruines de la Tour d'Écume", "Fantasy", "ruines"), ("Forêt près de Lochen", "Warhammer", "foret"),
            ("Quai 9", "Cyberpunk", "cyber"), ("La Zone Interdite", "Cyberpunk", "cyber"), ("Nulle part", "Fantasy", "plaine"),
        ):
            self.assertEqual(tv.scene_of({"name": name}, genre), scene, name)
        lyra = tv.look_of("Dame Lyra", "Émissaire elfe du Conseil")
        self.assertEqual((lyra["species"], lyra["outfit"], lyra["woman"]), ("elfe", "noble", True))
        self.assertEqual(tv.look_of("Aldo", "Chasseur de loups")["species"], "humain")
        self.assertEqual(tv.look_of("Loup gris")["species"], "bete")
        self.assertEqual(tv.look_of("Hob", "Ogre"), tv.look_of("Hob", "Ogre"))

    def test_music_zones(self) -> None:
        def zone(name: str, description: str = "") -> str:
            place = {"name": name, "description": description}
            return tv.zone_of(place, tv.scene_of(place, "fantasy"))
        self.assertEqual(zone("Château de Valombre"), "chateau")
        self.assertEqual(zone("Geôles du château"), "donjon")
        self.assertEqual(zone("Temple de la Lune"), "temple")
        self.assertEqual(zone("Boutique d'Elra"), "maison")
        self.assertEqual(zone("Salle des coffres"), "donjon")
        self.assertEqual(zone("Forêt noire"), "foret")

    def test_personal_pictures_and_music(self) -> None:
        for kind, name in (("portraits", "Bram l'Aubergiste.png"), ("musiques", "Combat 2.mp3")):
            (self.media / kind).mkdir(parents=True)
            (self.media / kind / name).write_bytes(b"contenu")
        url = tv.media_url("portraits", "BRAM L’AUBERGISTE")
        self.assertTrue(url)
        self.assertEqual(self.tele("192.168.1.99").get(url).status_code, 401)
        tele = self.paired()
        self.assertEqual(tele.get(url).content, b"contenu")
        self.assertEqual(tele.get("/tv/media/portraits/..%2F..%2Fpartie.db").status_code, 404)
        self.assertIn("Combat%202.mp3", tv.music_library()["combat"][0])
        for name in ("nature 1.mp3", "foret lac - Sirènes.ogg"):
            (self.media / "musiques" / name).write_bytes(b"contenu")
        library = tv.music_library()
        self.assertEqual(library["foret"], library["lac"])
        self.assertIn("Sir%C3%A8nes", library["foret"][0])
        self.assertIn("nature%201", library["plaine"][0])
        self.assertTrue(tv.music_library()["ville"][0].startswith("/static/"))
        for tracks in tv.music_library().values():
            if tracks[0].startswith("/static/"):
                self.assertEqual(tele.get(tracks[0]).status_code, 200)

    def test_a_room_without_its_own_picture_takes_the_right_kind(self) -> None:
        (self.media / "decors").mkdir(parents=True, exist_ok=True)
        for name in ("cave", "taverne", "chambre 1", "chambre 2", "ruelle 1", "ruelle 1 (nuit)", "coin tranquille", "salle du trone", "grande salle"):
            (self.media / "decors" / f"Passe-partout {name}.jpg").write_bytes(b"image")

        def seen(name: str, light: str = "jour", scene: str = "taverne", genre: str = "fantasy") -> str:
            return unquote(tv.backdrop_url({"name": name}, scene, light, genre))
        self.assertIn("Passe-partout cave.jpg", seen("La cave de l'auberge"))
        self.assertIn("Passe-partout taverne.jpg", seen("Auberge du Pont"))
        self.assertIn("Passe-partout chambre", seen("La chambre de Marthe"))
        self.assertEqual(seen("La chambre de Marthe"), seen("La chambre de Marthe", "nuit"))
        self.assertIn("ruelle 1 (nuit).jpg", seen("La ruelle", "crepuscule"))
        self.assertIn("ruelle 1.jpg", seen("À l'écart", scene="ville"))
        self.assertIn("coin tranquille", seen("À l'écart"))
        self.assertIn("salle du trone", seen("La Salle du Trône"))
        self.assertEqual("", seen("Le Vieux Chêne"))
        self.assertEqual("", seen("La cave", genre="cyberpunk"))

    def test_painted_map_and_night_scenery(self) -> None:
        snap = self.engine.get_snapshot(self.cid)
        here = snap["current_location"]["name"]
        for kind, name in (("decors", here), ("decors", f"{here} (nuit)"), ("cartes", here)):
            (self.media / kind).mkdir(parents=True, exist_ok=True)
            (self.media / kind / f"{name}.jpg").write_bytes(b"image")
        self.db.update_campaign(self.cid, {"time_of_day": "Midi"})
        self.assertNotIn("nuit", tv.view_of(self.engine.get_snapshot(self.cid))["place"]["image"])
        self.db.update_campaign(self.cid, {"time_of_day": "Nuit"})
        self.assertIn("nuit", tv.view_of(self.engine.get_snapshot(self.cid))["place"]["image"])

        self.engine.start_combat(self.cid, [{"name": "Bandit", "hp_max": 9, "ac": 10}])
        snap = self.engine.get_snapshot(self.cid)
        url = snap["combat"]["map"]["image"]
        self.assertTrue(url.startswith("/tv/media/cartes/"))
        self.assertEqual(tv.view_of(snap)["combat"]["map"]["image"], url)
        self.assertNotIn("image", self.db.get_campaign(self.cid)["combat"]["map"])
        # Le PC et un téléphone de la table la voient, un inconnu non.
        self.assertEqual(self.pc.get(url).status_code, 200)
        phone = TestClient(main.app, base_url="https://192.168.1.10:8443", client=("192.168.1.50", 5000))
        self.assertEqual(phone.get(url).status_code, 401)
        phone.get("/?key=cle-de-test-suffisante")
        self.assertEqual(phone.get(url).status_code, 200)

    def test_a_place_without_a_picture_gets_a_generic_one(self) -> None:
        (self.media / "cartes").mkdir(parents=True)
        for theme in ("ville", "foret", "ville futur"):
            (self.media / "cartes" / f"Passe-partout {theme}.jpg").write_bytes(b"image")
        self.assertIn("Passe-partout%20ville.jpg", tv.battle_ground("Ruelle", "ville", "Fantasy"))
        self.assertIn("ville%20futur", tv.battle_ground("Ruelle", "ville", "Cyberpunk"))
        self.assertIn("foret", tv.battle_ground("Bois", "foret", "Cyberpunk"))
        self.assertEqual(tv.battle_ground("Cave", "interieur", "Fantasy"), "")
        (self.media / "cartes" / "Ruelle.jpg").write_bytes(b"image")
        self.assertIn("/Ruelle.jpg", tv.battle_ground("Ruelle", "ville", "Fantasy"))
        for name, description, theme in (("Ruelle sombre", "Derrière l'auberge.", "ville"), ("Route du nord", "", "route"),
                                         ("Le Repaire", "Une grotte humide.", "grotte"), ("Lande", "", "plaine")):
            self.assertEqual(battle_map.theme_of(name, description), theme, name)

    def test_bystanders_reach_the_tv_without_their_secrets(self) -> None:
        self.engine.start_combat(self.cid, [{"name": "Bandit", "hp_max": 9, "ac": 10}])
        snap = self.engine.get_snapshot(self.cid)
        shown = tv.view_of(snap)["combat"]["map"]["bystanders"]
        self.assertEqual(len(shown), len(snap["present_npcs"]))
        self.assertTrue(shown)
        self.assertEqual({k for b in shown for k in b}, {"name", "x", "y", "image"})

    def test_cut_out_people_and_faces_on_tokens(self) -> None:
        for kind, name in (("silhouettes", "Bram l'Aubergiste"), ("jetons", "Zombie")):
            (self.media / kind).mkdir(parents=True)
            (self.media / kind / f"{name}.webp").write_bytes(b"image")
        bram = next(n for n in self.db.list_npcs(self.cid) if n["name"].startswith("Bram"))
        speaker = tv.screens._speaker(bram["id"], "Bram l'Aubergiste")
        self.assertTrue(speaker["cutout"].startswith("/tv/media/silhouettes/"))
        self.assertEqual(tv.screens._speaker("x", "Inconnu")["cutout"], "")

        self.engine.start_combat(self.cid, [{"name": "Zombie 2", "hp_max": 9, "ac": 10}, {"name": "Rat", "hp_max": 3, "ac": 10}])
        snap = self.engine.get_snapshot(self.cid)
        faces = {c["name"]: c["image"] for c in tv.view_of(snap)["combat"]["combatants"]}
        self.assertTrue(faces["Zombie 2"].startswith("/tv/media/jetons/"))
        self.assertEqual(faces["Rat"], "")
        self.assertTrue(all("image" not in c for c in self.db.get_campaign(self.cid)["combat"]["combatants"]))

    def test_everyone_in_the_scene_is_on_screen(self) -> None:
        npcs = self.db.list_npcs(self.cid)
        here = self.engine.get_snapshot(self.cid)["current_location"]["id"]
        known, stranger, hidden = npcs[:3]
        for npc in npcs:
            self.db.update_npc(npc["id"], {"location_id": "ailleurs"})
        self.db.update_npc(known["id"], {"location_id": here, "met_by_party": 1})
        self.db.update_npc(stranger["id"], {"location_id": here, "met_by_party": 0, "role": "Marchand", "public_role": ""})
        self.db.update_npc(hidden["id"], {"location_id": here, "met_by_party": 0, "role": "Espion du roi", "public_role": "Marin"})
        snap = self.engine.get_snapshot(self.cid)
        snap["players"][0].update(hp=0, cutout="/tv/media/silhouettes/peint.webp")
        cast = tv.view_of(snap)["cast"]
        self.assertEqual([p["name"] for p in cast["heroes"]], [p["name"] for p in snap["players"]])
        self.assertEqual((cast["heroes"][0]["cutout"], cast["heroes"][0]["out"]), ("/tv/media/silhouettes/peint.webp", True))
        # Un inconnu n'a que son titre ; celui dont la présence vendrait la mèche n'apparaît pas.
        self.assertEqual({p["name"] for p in cast["npcs"]}, {known["name"], "Marchand"})
        sent = json.dumps(cast, ensure_ascii=False)
        self.assertNotIn("Espion", sent)
        self.db.update_npc(hidden["id"], {"met_by_party": 1})
        shown = next(p for p in tv.view_of(self.engine.get_snapshot(self.cid))["cast"]["npcs"] if p["id"] == hidden["id"])
        self.assertEqual((shown["name"], shown["role"]), (hidden["name"], "Marin"))
        self.assertNotEqual(shown["look"]["outfit"], "ombre")

    # ---------- Direct ----------
    def test_the_acting_hero_steps_forward(self) -> None:
        queue = self.listen()
        tv.screens.publish(self.cid, {"type": "message", "message": {"role": "player", "speaker_id": "pj_1", "text": "Je parle."}})
        self.assertEqual(queue.get_nowait(), {"type": "hero", "id": "pj_1"})
        tv.screens.publish(self.cid, {"type": "message", "message": {"role": "system", "speaker_id": "x"}})
        self.assertTrue(queue.empty())

    def listen(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=tv.QUEUE_SIZE)
        self.dropped = False

        def drop() -> None:
            self.dropped = True

        self.enterContext(patch.object(tv.screens, "queues", {queue: drop}))
        return queue

    def test_extras_borrow_a_painted_face_but_named_people_never_do(self) -> None:
        for kind in ("jetons", "portraits"):
            (tv.MEDIA_DIR / kind).mkdir(parents=True, exist_ok=True)
            for k in (1, 2):
                (tv.MEDIA_DIR / kind / f"Passe-partout garde {k}.webp").write_bytes(b"x")
        first, second = (tv.face_url("jetons", n) for n in ("Premier garde", "Deuxième garde"))
        self.assertIn("garde%201", first)
        self.assertIn("garde%202", second)
        self.assertEqual(tv.face_url("jetons", "Garde1"), first)
        self.assertTrue(tv.face_url("jetons", "Garde borgne"))
        for name in ("Garde Perrine", "Perrine la garde", "Oda", "Villageois", ""):
            self.assertEqual(tv.face_url("jetons", name), "", name)
        self.assertEqual(tv.face_url("jetons", "Premier garde", "Cyberpunk"), "")
        self.assertIn("garde%201", tv.screens._speaker("tmp_1", "Garde1")["image"])

    def test_tv_waits_for_audio_unlock_and_releases_on_disconnect(self) -> None:
        with self.paired().websocket_connect("ws://192.168.1.10:8001/ws-tv") as ws:
            for _ in range(3):
                ws.receive_json()
            self.assertFalse(self.pc.get("/api/tv/host").json()["voice_ready"])
            for signal, expected in [("voice_on", True), ("voice_off", False), ("voice_on", True)]:
                ws.send_text(signal)
                for _ in range(25):
                    if self.pc.get("/api/tv/host").json()["voice_ready"] == expected:
                        break
                self.assertEqual(self.pc.get("/api/tv/host").json()["voice_ready"], expected)
        self.assertFalse(self.pc.get("/api/tv/host").json()["voice_ready"])

    def test_tv_audio_is_exclusive_with_pc_fallback(self) -> None:
        queue = self.listen()
        self.enterContext(patch.object(tv.screens, "audio_ready", {queue}))
        hub = main.ConnectionHub()
        pc = main.EventStream()
        hub._rooms[self.cid][pc] = {"role": "host"}
        packet = {"type": "voice_pcm_chunk", "pcm_b64": "AAEAAgAD", "sr": 16000, "fx": "deep",
                  "message_id": "m2", "speaker_id": "narrator", "secret": "privé"}
        asyncio.run(hub.broadcast(self.cid, packet))
        evt = queue.get_nowait()
        self.assertEqual((evt["pcm_b64"], evt["sr"], evt["fx"]), ("AAEAAgAD", 16000, "deep"))
        self.assertNotIn("secret", evt)
        self.assertEqual(pc.queue.get_nowait()["type"], "voice_tv")
        tv.screens.audio_ready.clear()
        asyncio.run(hub.broadcast(self.cid, packet))
        self.assertEqual(pc.queue.get_nowait(), packet)
        self.assertNotIn("pcm_b64", queue.get_nowait())

    def test_locked_screen_shows_face_words_and_length_but_no_sound(self) -> None:
        queue = self.listen()
        bram = next(n for n in self.db.list_npcs(self.cid) if n["name"].startswith("Bram"))
        base = {"message_id": "m1", "sentence_index": 0, "speaker_id": bram["id"], "speaker_name": bram["name"]}
        tv.screens.publish(self.cid, {**base, "type": "voice_pcm_chunk", "text": "Bonsoir.", "sr": 24000, "pcm_b64": "A" * 64000})
        evt = queue.get_nowait()
        self.assertEqual((evt["type"], evt["text"], evt["seconds"]), ("speech", "Bonsoir.", 1.0))
        self.assertEqual(evt["speaker"]["look"]["outfit"], "tavernier")
        self.assertNotIn("pcm_b64", evt)
        # La même phrase, archivée ensuite, n'est pas annoncée deux fois.
        tv.screens.publish(self.cid, {**base, "type": "voice_ready", "chunk_index": 0, "text": "Bonsoir.", "already_streamed": True})
        self.assertTrue(queue.empty())
        tv.screens.publish(self.cid, {"type": "voice_ready", "message_id": "m2", "speaker_id": "narrator",
                                      "speaker_name": "Maître du Jeu", "text": "La nuit tombe.", "already_streamed": False})
        self.assertIsNone(queue.get_nowait()["speaker"])
        tv.screens.publish(self.cid, {"type": "voice_stop"})
        self.assertEqual(queue.get_nowait(), {"type": "stop"})

    def test_silent_table_still_shows_the_words(self) -> None:
        queue = self.listen()
        with patch.dict(settings._data, tts_enabled=False):
            tv.screens.publish(self.cid, {"type": "message_stream_end", "message": {
                "id": "m1", "speaker_id": "narrator", "speaker_name": "Maître du Jeu", "text": "Un silence."}})
        self.assertEqual(queue.get_nowait()["text"], "Un silence.")

    def test_tv_follows_the_pc_and_never_blocks_it(self) -> None:
        queue = self.listen()
        tv.screens.publish("autre_partie", {"type": "voice_stop"})
        self.assertTrue(queue.empty())
        other = self.db.duplicate_campaign(self.cid, new_title="Copie")
        tv.screens.follow(other)
        self.assertEqual(queue.get_nowait()["type"], "stop")
        self.assertEqual(queue.get_nowait()["view"]["campaign"]["title"], "Copie")
        for _ in range(tv.QUEUE_SIZE + 5):
            tv.screens.publish(other, {"type": "voice_stop"})
        self.assertTrue(self.dropped)
        self.assertEqual(tv.screens.queues, {})

    def test_a_fugitive_is_not_shown_dead(self) -> None:
        snap = self.engine.get_snapshot(self.cid)
        foe = {"id": "e1", "name": "Bandit", "kind": "enemy", "x": 3, "y": 4, "hp": 9, "hp_max": 9, "alive": False, "fled": True}
        snap["combat"] = {"active": True, "combatants": [foe], "map": {"w": 12, "h": 9, "theme": "foret", "blocked": []}}
        self.assertTrue(tv.view_of(snap)["combat"]["combatants"][0]["fled"])

    def test_restarting_refreshes_the_tv(self) -> None:
        queue = self.listen()
        self.db.update_campaign(self.cid, {"day": 9})
        self.assertEqual(self.pc.post(f"/api/campaigns/{self.cid}/restart").status_code, 200)
        self.assertEqual(queue.get_nowait(), {"type": "stop"})
        self.assertTrue(queue.get_nowait()["view"]["clock"].startswith("Jour 1 "))

    def test_options_from_the_pc(self) -> None:
        before = tv.screens.options()
        try:
            res = self.pc.patch("/api/tv/options", json={"show": "decor", "volume": 20})
            self.assertEqual((res.json()["show"], res.json()["volume"]), ("decor", 20))
            self.assertEqual(self.pc.patch("/api/tv/options", json={"show": "n'importe"}).status_code, 422)
        finally:
            tv.screens.show, tv.screens.volume = before["show"], before["volume"]


if __name__ == "__main__":
    unittest.main()
