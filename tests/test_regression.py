"""Contrôles hors GPU des scénarios, sauvegardes, combats et souvenirs."""
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import backup
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator
from backend.memory import MemoryManager
from backend.scenario_compiler import _split_into_chunks, _condense_source, llama_service
from backend.world_engine import WorldEngine


class Regression(unittest.IsolatedAsyncioTestCase):
    async def test_cold_start_and_promises(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "memory.db")
            cid = seed_default_fantasy_campaign(db, heroes=True)["id"]
            m = MemoryManager(db)
            m._embed = AsyncMock(side_effect=[None, [1., 0.], [0., 1.]])
            await m.remember(cid, "broche")
            await m.remember(cid, "discrétion")
            self.assertTrue(all(row["embedding_blob"] for row in db.list_memories(cid)))
            pid = db.list_players(cid)[0]["id"]
            quote = "Je promets à Bram de rapporter la broche."
            db.add_message(cid, dict(role="player", speaker_id=pid, text=quote))
            query = "Quelle promesse ai-je faite à Bram ?"
            self.assertEqual(m.commitments(cid, pid, query), [quote])
            self.assertFalse(m.commitments(cid, "autre", query))
            self.assertFalse(m.commitments(cid, pid, "Je parle à Bram."))

    async def test_complete_source(self):
        text = "Introduction\n\n" + "A" * 345000 + "\n\nDERNIER_INDICE"
        chunks = _split_into_chunks(text)
        self.assertEqual("".join(chunks), text)
        self.assertGreater(len(chunks), 36)
        self.assertLessEqual(max(map(len, chunks)), 9500)
        seen = []

        async def summary(**kwargs):
            body = kwargs["user_prompt"].split("TEXTE SOURCE :\n", 1)[1]
            seen.append(body)
            return "résumé " * 300 + ("DERNIER_INDICE" if "DERNIER_INDICE" in body else "")

        with patch.object(llama_service, "chat", summary):
            result = await _condense_source(text)
        self.assertEqual(seen[:len(chunks)], chunks)
        self.assertIn("DERNIER_INDICE", result)
        self.assertLessEqual(len(result), 11500)
        with patch.object(llama_service, "chat", AsyncMock(return_value=" ")):
            with self.assertRaisesRegex(RuntimeError, "bloc 1/"):
                await _condense_source(text)

    def test_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "chroniques.db")
            cid = seed_default_fantasy_campaign(db, heroes=True)["id"]
            backup.daily(root)
            backup.daily(root)
            self.assertEqual(len(list((root / "backups").glob("*.db"))), 1)
            file = root / "scenarios" / "test.json"
            file.parent.mkdir()
            file.write_text("{}")
            archive = backup.export(root)
            dest = backup.restore(archive, root / "copy")
            self.assertEqual((dest / "scenarios/test.json").read_text(), "{}")
            self.assertEqual(Database(dest / "chroniques.db").get_campaign(cid), db.get_campaign(cid))
            with self.assertRaises(FileExistsError):
                backup.restore(archive, dest)

    async def test_combat_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "game.db")
            cid = seed_default_fantasy_campaign(db, heroes=True)["id"]
            memory = MemoryManager(db)
            engine = WorldEngine(db, rng=random.Random(75))
            gm = GMOrchestrator(db, engine, memory)
            player = db.list_players(cid)[0]
            memory._embed = AsyncMock(return_value=[1.0, 0.0])
            await memory.remember(cid, "broche turquoise Orme")
            for _ in range(8):
                await memory.remember(cid, "un bruit dans la rue")
            for vec in ([1., 0.], None):
                memory._embed.return_value = vec
                found = await memory.recall(cid, "broche turquoise")
                self.assertIn("Orme", found[0]["content"])
            engine.start_combat(cid, [{"name":"Pillard", "hp_max":1, "ac":6, "damage_dice":"1d2"}])
            before = db.get_campaign(cid)["world_minutes"]
            gm._run_streamed_pass = AsyncMock(return_value={"messages":[], "state_patch":{"elapsed_minutes":300}})
            with patch.object(gm, "_refresh_campaign_recap", AsyncMock()):
                result = await gm.handle_player_turn(cid, (engine.current_fighter(cid) or player)["id"], player["name"], "Je frappe", "combat_attack")
            self.assertEqual(db.get_campaign(cid)["world_minutes"], before + 1)
            self.assertTrue(result["messages"])
            self.assertNotIn("silence lourd", result["messages"][0]["text"])


if __name__ == "__main__":
    unittest.main()
