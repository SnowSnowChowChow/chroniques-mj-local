"""Un dialogue se termine quand le PNJ n'a plus rien à apprendre, et se rouvre quand il y a du neuf."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene  # noqa: E402

from backend import topics  # noqa: E402

FIRST, SECOND = "Le vieux moulin brûle chaque dimanche.", "Un marchand borgne achète des cloches."


class TalkTests(Scene):
    def setUp(self) -> None:
        super().setUp()
        self.alone()
        self.odo = self.npc("Odo", role="Docker", knows=f"{FIRST} {SECOND}")

    def talk(self):
        return (self.db.get_campaign(self.cid)["director_meta"].get("talk") or {}).get(self.odo["id"]) or {}

    async def asks(self, text: str, reply: str):
        return await self.says(text, f"[PNJ:Odo|calme] {reply}\n[SUGGESTIONS] Interroger Odo encore | Regarder la mer")

    async def finish(self):
        await self.asks("Que sais-tu du moulin ?", "Le vieux moulin brûle chaque dimanche, je vous dis.")
        self.last = await self.asks("Et les cloches ?", "Un marchand borgne achète des cloches, voilà tout.")
        return self.last

    async def test_it_tracks_what_was_said(self) -> None:
        await self.asks("Que sais-tu du moulin ?", "Le vieux moulin brûle chaque dimanche, je vous dis.")
        self.assertEqual(self.talk()["told"], [0])
        await self.asks("Et ensuite ?", "Hum.")
        self.assertIn("DÉJÀ DIT : " + FIRST, self.prompts[-1])
        self.assertIn(f"il DIT en clair, avec les noms exacts : {SECOND}", self.prompts[-1])
        self.assertNotIn("met LUI-MÊME fin", self.prompts[-1])

    async def test_it_ends_then_stays_brief(self) -> None:
        self.npc("Mira", knows="La barque du passeur fuit la nuit.")
        result = await self.finish()
        # Sa dernière information et sa phrase de congé viennent dans le même tour.
        self.assertIn(f"avec les noms exacts : {SECOND}", self.prompts[-1])
        self.assertTrue(result["messages"][-1]["text"].endswith("J'ai dit tout ce que je savais. Mira en sait peut-être plus que moi."))
        self.assertEqual(result["suggested_actions"], ["Regarder la mer", "Parler à Mira"])
        await self.asks("Allez, dis-moi tout.", "Je ne sais rien de plus.")
        self.assertIn("Odo a déjà pris congé", self.prompts[-1])

    async def test_going_in_circles_ends_too(self) -> None:
        for _ in range(topics.SPIN + 3):  # Une information jamais dite est redemandée une fois chacune.
            await self.asks("Alors ?", "Bof.")
        await self.asks("Alors ?", "Bof bof.")
        self.assertRegex(self.prompts[-1], "met LUI-MÊME fin|a déjà pris congé")

    async def test_the_author_chooses_the_farewell(self) -> None:
        self.db.update_npc(self.odo["id"], {"personality": "Bourru. Prend congé : crache dans ses mains et reprend sa caisse."})
        await self.finish()
        self.db.add_social_fact(self.cid, {"kind": "act", "actor_name": "Lyana", "target_npc_id": self.odo["id"], "summary": "Lyana chante.",
                                           "status": "active", "location_id": self.here, "witness_npc_ids": []})
        await self.asks("Tu m'as entendue chanter ?", "Oui.")
        self.assertIn("de cette façon : crache dans ses mains et reprend sa caisse.", self.prompts[-1])

    async def test_news_reopens_the_talk(self) -> None:
        await self.finish()
        self.assertTrue(self.talk()["closed"])
        self.db.add_social_fact(self.cid, {"kind": "act", "actor_name": "Lyana", "target_npc_id": self.odo["id"], "summary": "Lyana a sauvé son frère.",
                                           "status": "active", "location_id": self.here, "witness_npc_ids": []})
        await self.asks("Ton frère est sauvé.", "Merci mille fois !")
        self.assertNotIn("pris congé", self.prompts[-1])

    async def test_direct_dialogue_gets_the_same_order(self) -> None:
        await self.finish()
        asked = []

        async def chat(**k):
            asked.append(k)
            return "Je n'en sais pas plus, bonne route."

        from unittest.mock import patch
        from backend.gm_orchestrator import llama_service
        said = []
        with patch.object(llama_service, "chat", chat):
            for _ in range(2):
                result = await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], "Odo, rien d'autre ?")
                self.assertEqual(result["messages"][0]["speaker_name"], "Odo")
                said.append(result["messages"][0]["text"])
        self.assertEqual(asked, [])  # Sa phrase est écrite d'avance : le modèle n'a rien à inventer.
        self.assertEqual(said[0], said[1])
        self.assertIn("J'ai dit tout ce que je savais.", said[0])

    async def test_speaking_of_someone_else_stays_his_line(self) -> None:
        result = await self.asks("Et l'auberge ?", "L'aubergiste exagère peut-être.")
        self.assertEqual([(m["role"], m["text"]) for m in result["messages"]], [("npc", "L'aubergiste exagère peut-être.")])

    async def test_nothing_is_made_up_once_all_is_said(self) -> None:
        self.db.update_npc(self.odo["id"], {"secrets": "Il a caché la clé sous le quai.", "crack_condition": "Persuasion DD 25"})
        await self.asks("Que sais-tu du moulin et des cloches ?", "Le vieux moulin brûle chaque dimanche. Un marchand borgne achète des cloches.")
        await self.asks("Autre chose ?", "Non.")
        self.assertIn(topics.NOTHING_MORE, self.prompts[-1])

    async def test_a_secret_needs_more_than_a_question(self) -> None:
        self.db.update_npc(self.odo["id"], {"secrets": "Il a caché la clé sous le quai.", "crack_condition": "Lui offrir un verre, ou Persuasion DD 12."})
        crack = '\n[STATE] {"secrets_cracked": ["Odo"]}'
        await self.says("Je demande à Odo s'il sait autre chose.", "[PNJ:Odo|gêné] Non, rien." + crack)
        self.assertNotIn("sous le quai", self.prompts[-1])
        self.assertFalse(self.db.get_npc(self.odo["id"])["secret_revealed"])
        await self.says("J'offre un verre à Odo.", "[PNJ:Odo|ému] Bon. La clé est cachée." + crack)
        self.assertIn("sous le quai", self.prompts[-1])
        self.assertTrue(self.db.get_npc(self.odo["id"])["secret_revealed"])

    async def test_success_and_undo(self) -> None:
        await self.finish()
        snap = self.engine.get_snapshot(self.cid)
        npc = snap["present_npcs"][0]
        self.assertEqual(topics.plan(self.engine, snap, npc, ["Jet de Persuasion : RÉUSSITE."])["end"], "")
        self.db.pop_undo(self.cid)
        self.assertFalse(self.talk()["closed"])


if __name__ == "__main__":
    unittest.main()
