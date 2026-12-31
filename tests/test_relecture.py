"""Chaque réponse est relue avant de sortir : refaite une fois au plus, jamais appliquée deux fois, jamais bloquante."""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import test_consequences  # noqa: E402

from backend import relecture  # noqa: E402
from backend.llama_service import llama_service  # noqa: E402

GOOD = "[NARRATEUR]\nMelric pose son verre et recule.\n[STATE]\n{\"clues\": [\"bon\"]}\n[MEMORY]\nrien"
BAD = "[NARRATEUR]\nMelric gargonne près du comptoir.\n[STATE]\n{\"clues\": [\"mauvais\"]}\n[MEMORY]\nrien"
MARKS = {"gargonne": 1.9, "sangle": 0.9}


async def mark(raw: str, known: str) -> float:
    return max((v for k, v in MARKS.items() if k in raw), default=0.0)


class Engine:
    """Comme le vrai moteur : une seule demande à la fois."""

    def __init__(self, *answers) -> None:
        self.answers, self.asked, self.lock = list(answers), [], asyncio.Lock()

    async def ask(self, cooler):
        async with self.lock:
            self.asked.append(cooler)
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            for i in range(0, len(answer), 7):
                yield answer[i:i + 7]


def play(*answers, reader=None):
    engine = Engine(*answers)

    async def run() -> str:
        with patch.object(relecture, "score", mark), patch.object(relecture, "note"), patch.dict(relecture.settings._data, {"gm_reread": True}):
            source = (reader or relecture.Reread("")).stream(engine.ask)
            return "".join([t async for t in source])
    return asyncio.run(asyncio.wait_for(run(), 5)), engine.asked


class RereadTests(unittest.TestCase):
    def test_a_good_answer_passes_untouched(self) -> None:
        self.assertEqual(play(GOOD), (GOOD, [None]))

    def test_a_bad_answer_is_redone_and_only_one_state_comes_out(self) -> None:
        out, asked = play(BAD, GOOD)
        self.assertEqual((out, asked), (GOOD, [None, relecture.COOLER]))
        self.assertEqual(out.count("[STATE]"), 1)

    def test_the_less_bad_of_two_is_kept(self) -> None:
        self.assertEqual(play(BAD.replace("gargonne", "sangle"), BAD)[0], BAD.replace("gargonne", "sangle"))

    def test_only_one_retry_per_turn(self) -> None:
        with patch.dict(relecture.settings._data, {"gm_reread": True}):
            reader = relecture.Reread("")
        self.assertEqual(len(play(BAD, BAD, reader=reader)[1]), 2)
        self.assertEqual(play(BAD, reader=reader), (BAD, [None]))

    def test_a_dice_request_is_never_redone(self) -> None:
        roll = "Melric gargonne.\n[ROLL: Force]\n"
        self.assertEqual(play(roll), (roll, [None]))

    def test_a_failed_retry_keeps_the_first(self) -> None:
        self.assertEqual(play(BAD, RuntimeError("panne"))[0], BAD)

    def test_without_checkers_everything_passes(self) -> None:
        with patch.object(relecture, "_speller", False), patch.object(relecture, "_judge", False):
            self.assertEqual(relecture._score(BAD, ""), 0.0)

    def test_names_and_scenario_words_are_not_invented(self) -> None:
        def faults(text: str) -> list[str]:
            return [w for w in ("Melric", "gargonne", "ganger") if w in text]
        self.assertEqual(relecture.invented(["Melric gargonne devant le ganger."], "Un ganger garde la porte.", faults), ["gargonne"])


class WholeTurnTests(unittest.IsolatedAsyncioTestCase):
    """Un vrai tour de jeu, dés et fiche compris : refait ou non, il laisse la partie dans le même état."""
    setUp, tearDown = test_consequences.Table.setUp, test_consequences.Table.tearDown
    dice = test_consequences.Scene.dice

    async def turn(self, text: str, *answers: str) -> dict:
        left, asked = list(answers), []

        async def stream(**k):
            asked.append(k["temperature"])
            yield left.pop(0)

        with patch.object(llama_service, "stream_chat", stream), patch.object(relecture, "score", mark), patch.object(relecture, "note"), \
                patch.dict(relecture.settings._data, {"gm_reread": True}):
            result = await self.gm.handle_player_turn(self.cid, self.hero["id"], self.hero["name"], text)
        self.assertEqual(left, [])
        snap = self.engine.get_snapshot(self.cid)
        hero = next(p for p in snap["players"] if p["id"] == self.hero["id"])
        return {"rolls": [r["label"] for r in result["rolls"]], "asked": len(asked), "text": " ".join(sorted(m["text"] for m in snap["messages"])),
                "hp": hero["hp"], "items": sorted((i["name"], i.get("qty", 1)) for i in hero["inventory"]),
                "groz": self.db.get_npc(self.groz["id"])["hp"], "minutes": snap["campaign"].get("world_time_minutes")}

    async def test_dice_blows_and_state_count_once(self) -> None:
        end = '\n[STATE] {"player_updates": [{"add_item": {"name": "Clé rouillée"}}], "elapsed_minutes": 10}\n[MEMORY] Une clé.'
        good, bad = "[NARRATEUR] Le coup porte et Groz recule." + end, "[NARRATEUR] Groz gargonne du sang." + end
        seen = []
        for answers in ((good,), (bad, good)):
            self.tearDown()
            self.setUp()
            self.groz = self.db.upsert_npc(self.cid, {"name": "Groz", "role": "Brute", "hp": 60, "hp_max": 60, "relation": 0,
                                                       "location_id": self.db.get_campaign(self.cid)["current_location_id"]})
            self.dice(15)
            seen.append(await self.turn("J'attaque Groz.", *answers))
        once, twice = seen
        self.assertEqual((once.pop("asked"), twice.pop("asked")), (1, 2))
        self.assertTrue(once["rolls"])
        self.assertLess(once["groz"], 60)
        self.assertNotIn("gargonne", twice["text"])
        self.assertEqual(once, twice)


if __name__ == "__main__":
    unittest.main()