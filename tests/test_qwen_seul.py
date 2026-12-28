"""Le MJ est Qwen 4 ou rien : aucun remplaçant, une cause claire, et un tour jamais perdu."""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

os.environ.setdefault("CHRONIQUES_DATA_DIR", tempfile.mkdtemp())

from fastapi.testclient import TestClient  # noqa: E402

from backend import access, config, ending, llama_service as module, llm_health, main, names, npc_dialogue  # noqa: E402
from backend.gm_orchestrator import GMOrchestrator  # noqa: E402
from backend.llama_service import LlamaServerManager, ModelDown, llama_service  # noqa: E402

MODEL = "Qwen4-35B-A3B-UD-IQ2_XS-00001-of-00002.gguf"
CARD = (11000, 12227)


class FakeServer(unittest.TestCase):
    """Un faux llama-server : on choisit ce qu'il fait au démarrage."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "llama-server.exe").write_bytes(b"x")
        self.model = root / MODEL
        self.model.write_bytes(b"x")
        self.second = root / MODEL.replace("00001-of", "00002-of")
        self.second.write_bytes(b"x")
        self.gm, self.alerts = LlamaServerManager(), []
        self.card = CARD

        async def alert(text, blocking):
            self.alerts.append((text, blocking))

        self.gm.on_alert = alert
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        for p in (patch.object(module, "LLM_OFF", False), patch.object(module, "LLAMA_CPP_DIR", root), patch.object(module, "DATA_DIR", root),
                  patch.dict(module.settings._data, {"llama_model_path": str(self.model), "llama_server_port": self.port}),
                  patch.object(module, "discover_gguf_models", lambda: []),
                  patch("backend.hero_art.studio.before_llm", AsyncMock()),
                  patch("backend.tts_service.tts_service.make_room", lambda until: None),
                  patch.object(llm_health, "vram_mb", lambda: self.card), patch.object(llm_health, "vram_users", lambda: ["jeu (6,0 Go)"]),
                  patch.object(llm_health, "ram_info", lambda: {"free_gb": 12.0})):
            p.start()
            self.addCleanup(p.stop)

    def start(self, code, timeout_s=20):
        real = subprocess.Popen

        def popen(cmd, **kw):
            self.cmd = cmd
            return real([sys.executable, "-c", code, cmd[cmd.index("--port") + 1], str(self.model)], **kw)

        async def go():
            try:
                return await self.gm.ensure_running(timeout_s)
            finally:
                await asyncio.sleep(0.2)
                await self.gm.stop()

        with patch.object(module.subprocess, "Popen", popen):
            return asyncio.run(go())

    SERVER = ("import sys,json\nfrom http.server import *\n"
              "class H(BaseHTTPRequestHandler):\n"
              " def do_GET(s):\n  s.send_response(200);s.end_headers();s.wfile.write(json.dumps({'model_path':sys.argv[2]}).encode())\n"
              "HTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()")

    def test_a_full_card_is_named_with_the_programs_on_it(self):
        self.card = (700, 12227)
        self.assertFalse(self.start("print('ggml_cuda: failed to allocate CUDA0 buffer: out of memory'); raise SystemExit(1)"))
        text, blocking = self.alerts[-1]
        self.assertTrue(blocking)
        self.assertIn("carte graphique est pleine : 0,7 Go libres sur 11,9 Go", text)
        self.assertIn("jeu (6,0 Go)", text)

    def test_an_unknown_stop_shows_its_last_words_without_any_path(self):
        self.assertFalse(self.start(r"print('0.01 E srv  cannot open C:\\Users\\moi\\Videos\\MJ JDR\\data\\x.gguf now'); raise SystemExit(3)"))
        self.assertIn("code 3", self.alerts[-1][0])
        self.assertNotIn("Users", self.alerts[-1][0])

    def test_too_long_frees_the_card(self):
        self.assertFalse(self.start("import time; time.sleep(60)", timeout_s=1))
        self.assertIn("en 1 secondes", self.alerts[-1][0])
        self.assertFalse(self.gm.is_loaded())

    def test_missing_files(self):
        self.second.unlink()
        self.assertFalse(asyncio.run(self.gm.ensure_running()))
        self.assertIn("Il manque 1 fichier", self.alerts[-1][0])
        self.assertEqual("error", self.gm.status()["state"])
        self.model.unlink()
        self.assertFalse(asyncio.run(self.gm.ensure_running()))
        self.assertIn("introuvable", self.alerts[-1][0])

    def test_a_busy_port_is_walked_around(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", self.port))
            other.listen()
            self.assertTrue(self.start(self.SERVER))
        self.assertNotEqual(str(self.port), self.cmd[self.cmd.index("--port") + 1])

    def test_another_model_on_the_port_is_never_used(self):
        async def serves(name):
            with patch.object(self.gm, "_is_health_ok", AsyncMock(return_value=True)):
                class Reply:
                    def json(self):
                        return {"model_path": name}
                with patch("httpx.AsyncClient.get", AsyncMock(return_value=Reply())):
                    return await self.gm._serves(self.port, str(self.model))
        self.assertTrue(asyncio.run(serves(f"D:/ailleurs/{MODEL}")))
        self.assertFalse(asyncio.run(serves("D:/ailleurs/qwen3.5-9b.gguf")))

    def test_little_room_is_a_warning_and_recovery_clears_the_alert(self):
        self.assertFalse(self.start("raise SystemExit(1)"))
        self.card = (5000, 12227)
        self.assertTrue(self.start(self.SERVER))
        self.assertEqual(("", False), self.alerts[-2])
        self.assertIn("lentement", self.alerts[-1][0])
        self.assertFalse(self.alerts[-1][1])

    def test_no_other_model_is_ever_chosen(self):
        other = Path(self.tmp.name) / "gemma-4-26B.gguf"
        other.write_bytes(b"x")
        with patch.dict(module.settings._data, {"llama_model_path": str(other)}):
            self.assertEqual("", self.gm._resolve_model_path())
        with patch.object(config, "MODELS_DIR", Path(self.tmp.name)):
            self.assertEqual([MODEL.replace("-00001-of-00002.gguf", "")], [m["name"] for m in config.discover_gguf_models()])

        async def talk():
            return [t async for t in self.gm.stream_chat("s", "u")]

        self.model.unlink()
        with patch("httpx.AsyncClient.stream", side_effect=AssertionError("aucun appel")), self.assertRaises(ModelDown):
            asyncio.run(talk())


class Table(unittest.TestCase):
    def setUp(self):
        self.db, self.engine = main.db, main.engine
        self.cid = self.db.create_campaign({"title": "Panne", "gm_secret_plot": "x"})["id"]
        self.db.upsert_location(self.cid, {"id": "panne_loc", "name": "Auberge", "discovered": True})
        self.db.update_campaign(self.cid, {"current_location_id": "panne_loc"})
        self.hero = self.db.create_player(self.cid, {"name": "Alba", "race": "Humaine", "archetype": "Guerrière"})

    def test_a_turn_is_not_spent_while_the_gm_is_down(self):
        down = AsyncMock(side_effect=ModelDown("Le MJ (Qwen 4) ne démarre pas. Raison."))
        before = self.db.list_messages(self.cid)
        with patch.object(llama_service, "require", down), self.assertRaises(npc_dialogue.DialogueError) as error:
            asyncio.run(main.gm.handle_player_turn(self.cid, self.hero["id"], "Alba", "J'ouvre la porte."))
        self.assertIn("Raison.", str(error.exception))
        self.assertIn("Rien n'a été joué", str(error.exception))
        self.assertEqual(before, self.db.list_messages(self.cid))
        self.assertFalse(self.db.pop_undo(self.cid))

    def test_phones_see_why_and_settings_offer_no_other_model(self):
        self.assertIsInstance(main.gm, GMOrchestrator)
        with TestClient(main.app, base_url="http://localhost:8000", client=("127.0.0.1", 5000)) as client:
            info = client.get("/api/system/info").json()
        self.assertIn("error", info["llm"])
        self.assertNotIn("llm_model", info["settings"])
        self.assertNotIn("llm_backend", info["settings"])

    def test_a_phone_may_carry_on_after_the_ending(self):
        path = f"/api/campaigns/{self.cid}/ending/continue"
        self.assertTrue(any(m == "POST" and r.fullmatch(path) for m, r in access._PLAYER_ROUTES))
        self.assertFalse(any(m == "POST" and r.fullmatch(path.replace("continue", "autre")) for m, r in access._PLAYER_ROUTES))


class Vocabulary(unittest.TestCase):
    def test_the_nearest_names_come_first_and_none_is_cut(self):
        places = [{"id": f"l{i}", "name": f"Lieu numéro {i:02d} au nom vraiment long", "discovered": False, "connections": []} for i in range(20)]
        places[15]["connections"] = ["l17"]
        npcs = [{"name": "Lointain", "location_id": "l1"}, {"name": "Présente", "location_id": "l15"}]
        said = names.vocabulary({"title": "Titre", "current_location_id": "l15"}, [{"name": "Alba"}], npcs, places)
        self.assertLessEqual(len(said), 400)
        self.assertEqual(["Alba", "Présente", places[15]["name"], places[17]["name"], "Titre", "Lointain"], said.split(", ")[:6])
        self.assertTrue(set(said.split(", ")) <= {"Alba", "Titre", "Présente", "Lointain", *(p["name"] for p in places)})


if __name__ == "__main__":
    unittest.main()
