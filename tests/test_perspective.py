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
        self.cid = seed_default_fantasy_campaign(self.db, heroes=True)["id"]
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
            r = await self.turn("Bram, notre code sera TILLEUL-45. Et toi, que sais-tu ?")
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

    async def test_voice_separation_crash_guard_and_gm_assistant(self):
        # 1. Garde anti-crash si encounter.enemies contient une string (ex: ["Duk-Duk"])
        self.db.upsert_story_node(
            self.cid,
            {
                "node_key": "node_str_enemy",
                "title": "Tombeau",
                "location_id": self.db.get_campaign(self.cid)["current_location_id"],
                "status": "active",
                "summary": "Défense du tombeau",
                "encounter": {"reason": "Défense", "enemies": ["Bram l'Aubergiste"]},
            },
        )
        snap = self.engine.get_snapshot(self.cid)
        block = self.engine.director.format_prompt_block(snap)
        self.assertIn("Bram l'Aubergiste:", block)

        # 2. Séparation automatique : didascalies 3e personne -> MJ, paroles « ... » -> PNJ,
        #    et « NomPNJ: ... » en milieu de [NARRATEUR] -> bascule vers le PNJ + reset ignore
        async def mixed_stream(**kwargs):
            yield "[RÉFLEXION] Note interne à ignorer sur une seule ligne\n"
            yield "[PNJ:Bram l'Aubergiste|méfiant] Tu me fais répéter ? » Il pose l'éponge, s'essuie les mains sur son tablier. « Ça fait trois nuits que ce bourg déraille.\n"
            yield "[NARRATEUR] Les poutres craquent au-dessus du comptoir. Bram l'Aubergiste: Vous comptez nous aider ou juste boire ?\n"

        with patch.object(llama_service, "stream_chat", mixed_stream):
            res = await self.turn("Que se passe-t-il ici ?")

        msgs = res["messages"]
        self.assertGreaterEqual(len(msgs), 4)
        # 1re réplique : parole de Bram
        self.assertEqual(msgs[0]["role"], "npc")
        self.assertIn("Tu me fais répéter", msgs[0]["text"])
        # 2e réplique : geste 3e personne remis sur la voix du Maître du Jeu !
        self.assertEqual(msgs[1]["role"], "narrator")
        self.assertIn("pose l'éponge", msgs[1]["text"])
        # 3e réplique : suite de parole de Bram
        self.assertEqual(msgs[2]["role"], "npc")
        self.assertIn("trois nuits", msgs[2]["text"])
        # Dernière réplique : bascule auto de « Bram l'Aubergiste: ... » depuis [NARRATEUR] vers Bram !
        self.assertEqual(msgs[-1]["role"], "npc")
        self.assertEqual(msgs[-1]["speaker_id"], "npc_bram")
        self.assertIn("Vous comptez nous aider", msgs[-1]["text"])

        # 3. Demande hors-jeu au MJ (« Là, je parle au MJ... résumé ») + Indice subtil MJ
        with patch.object(llama_service, "chat", AsyncMock(return_value="Voici le point clair sur votre aventure.")):
            ooc_res = await self.turn("Là, je parle au MJ, je comprends pas trop l'histoire, fais-moi un résumé.")
            self.assertIn("assistant", ooc_res)
            self.assertEqual(ooc_res["assistant"]["kind"], "recap")
            self.assertIn("point clair", ooc_res["assistant"]["text"])

        with patch.object(
            llama_service,
            "chat",
            AsyncMock(return_value="Observez la serrure et interrogez l'aubergiste.\n[SUGGESTIONS] Parler à Bram | Inspecter la porte"),
        ):
            hint_res = await self.gm.generate_subtle_hint(self.cid)
            self.assertEqual(hint_res["kind"], "hint")
            self.assertEqual(len(hint_res["suggested_actions"]), 2)


if __name__ == "__main__":
    unittest.main()
