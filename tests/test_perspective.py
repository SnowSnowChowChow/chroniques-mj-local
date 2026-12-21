"""Contrôles des limites de connaissance et des décisions du joueur, sans GPU."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.config import settings
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator, llama_service
from backend.memory import MemoryManager
from backend.npc_dialogue import DialogueError, dialogue_context, spoken_line
from backend.world_engine import WorldEngine


class PerspectiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(Path(tmp.name) / "game.db")
        self.cid = seed_default_fantasy_campaign(self.db)["id"]
        self.engine = WorldEngine(self.db)
        self.memory = MemoryManager(self.db)
        self.memory._embed = AsyncMock(return_value=None)
        self.gm = GMOrchestrator(self.db, self.engine, self.memory)
        self.player = self.db.list_players(self.cid)[0]
        self.enterContext(patch.dict(settings._data, tts_enabled=False))

    def turn(self, text, **kwargs):
        return self.gm.handle_player_turn(self.cid, self.player["id"], self.player["name"], text, **kwargs)

    async def test_private_context(self):
        self.assertNotEqual(spoken_line("Quel code ?", "Quel code ?"), "Quel code ?")
        self.db.update_npc("npc_bram", {"secrets":"CACHÉ-51", "knows":"CHÊNE-44"})
        self.db.update_campaign(self.cid, {"campaign_recap":"MÉTA-77"})
        with patch.object(llama_service, "chat", AsyncMock(return_value='Reçu. [STATE] {"elapsed_minutes":700}')) as chat:
            r = await self.turn("Bram, notre code sera TILLEUL-45.")
            self.assertEqual(r["messages"][0]["speaker_id"], "npc_bram")
            self.assertEqual(r["messages"][0]["text"], "Reçu.")
            prompt = chat.await_args.kwargs["user_prompt"]
            self.assertIn("CHÊNE-44", prompt)
            self.assertNotIn("CACHÉ-51", prompt)
            self.assertNotIn("MÉTA-77", prompt)
            await self.turn("@Dame Lyra de Val-Claire : Quel est mon code ?")
            self.assertNotIn("TILLEUL-45", chat.await_args.kwargs["user_prompt"])
        reopened = Database(self.db.path)
        _, prompt = dialogue_context(reopened, reopened.get_npc("npc_bram"), "Thorin", "Mon code ?")
        self.assertIn("TILLEUL-45", prompt)
        with self.assertRaises(DialogueError):
            await self.turn("@Kaelen Martel-Rouge : Où es-tu ?")

    async def test_stream_and_invented_loot(self):
        async def chunks(**kwargs):
            yield "[NARRATEUR] Tu déci"
            yield "des de trahir Bram. La porte grince.\n"
            yield '[STATE] {"player_updates":[{"add_item":{"name":"Diamant magique"}}]}\n'

        events = []
        async def emit(evt):
            events.append(evt)

        with patch.object(llama_service, "stream_chat", chunks):
            r = await self.turn("Je regarde autour de moi.", emit=emit)
        self.assertNotIn("trahir", json.dumps(events, ensure_ascii=False))
        self.assertIn("porte grince", r["messages"][0]["text"])
        self.assertEqual(self.db.get_player(self.player["id"])["inventory"], self.player["inventory"])

    async def test_dead_and_locked(self):
        self.db.update_npc("npc_bram", {"is_alive":False,"hp":0})
        with self.assertRaises(DialogueError):
            await self.turn("@Bram l'Aubergiste : Bonjour")
        c, _, _ = self.engine.start_combat(self.cid, [{"name":"Bram l'Aubergiste"}])
        self.assertFalse(c.get("active"))
        director = self.engine.director
        self.assertIsNone(director.resolve_node(self.cid,"node_tour_brasero")[0])
        director.apply_director_intents(self.cid, {"flags_set":["spire_located"]})
        self.assertFalse(self.db.has_story_flag(self.cid,"spire_located"))
        director.resolve_node(self.cid,"node_bois_embuscade")
        self.assertTrue(self.db.has_story_flag(self.cid,"spire_located"))


if __name__ == "__main__":
    unittest.main()
