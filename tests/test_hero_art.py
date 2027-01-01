"""Portraits des héros peints au début de la partie : commande, ordre de passage avec le MJ, et secours."""
from __future__ import annotations

import asyncio
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import hero_art, tv  # noqa: E402
from backend.llama_service import llama_service  # noqa: E402
from backend.tts_service import tts_service  # noqa: E402


def hero(pid: str = "pj_1", **more) -> dict:
    return {"id": pid, "name": "Ana", "race": "Elfe", "archetype": "Magicienne", "backstory": "", "inventory": [], **more}


def painting() -> Image.Image:
    picture = Image.new("RGB", (896, 1152), (0, 255, 0))
    draw = ImageDraw.Draw(picture)
    draw.ellipse((340, 200, 560, 480), fill=(180, 120, 90))
    draw.rectangle((200, 470, 700, 1152), fill=(60, 40, 40))
    return picture


class FakePainter:
    def __init__(self, fail: str = "", wait: float = 0.0) -> None:
        self.fail, self.wait, self.ready, self.proc, self.log = fail, wait, False, None, []

    def open(self) -> None:
        if self.fail == "open":
            raise RuntimeError("Carte graphique occupée")
        self.ready = True
        self.log.append("open")

    def paint(self, item: dict, seed: int) -> Image.Image:
        threading.Event().wait(self.wait)
        if self.fail == "paint":
            raise TimeoutError("trop long")
        self.log.append("paint")
        return painting()

    def describe(self, ask: str) -> str:
        return ""

    def close(self) -> None:
        self.ready = False
        self.log.append("close")


class HeroArtTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.heroes = [hero()]
        self.loaded = False
        for p in (patch.object(tv, "MEDIA_DIR", Path(self.dir.name)),
                  patch.object(tts_service, "make_room", lambda _until: None),
                  patch.object(tts_service, "warmup", self._voice),
                  patch.object(hero_art, "KEEP_OPEN_S", 0.05),
                  patch.object(llama_service, "active_backend", lambda: "llama_cpp"),
                  patch.object(llama_service, "is_loaded", lambda: self.loaded),
                  patch.object(llama_service, "stop", self._stop),
                  patch.object(llama_service, "ensure_running", self._load)):
            p.start()
            self.addCleanup(p.stop)

    async def _stop(self) -> None:
        self.loaded = False
        self.studio.painter.log.append("mj parti")

    async def _voice(self) -> dict:
        self.studio.painter.log.append("voix")
        return {}

    async def _load(self) -> bool:
        await self.studio.before_llm()
        self.loaded = True
        self.studio.painter.log.append("mj chargé")
        return True

    def make(self, **kw) -> hero_art.Studio:
        self.studio = s = hero_art.Studio()
        s.available = lambda: True
        s.enabled, s.painter = True, FakePainter(**kw)
        s.players, s.current, s.started = lambda _c: self.heroes, lambda: "c1", lambda _c: False
        self.addAsyncCleanup(s.close)
        return s

    async def test_the_game_master_waits_for_every_portrait(self) -> None:
        s = self.make(wait=0.05)
        self.heroes.append(hero("pj_2", name="Bao", race="Nain"))
        s.request("c1", self.heroes[0])
        self.assertTrue(s.progress()["active"])
        await self._load()
        self.assertEqual(s.painter.log, ["open", "paint", "open", "paint", "close", "mj chargé"])
        self.assertTrue(all(hero_art.painted(h) for h in self.heroes))
        self.assertEqual(hero_art.dress(self.heroes[0])["art"], "pret")
        self.assertFalse(s.progress()["active"])

    async def test_a_failure_never_blocks_the_game(self) -> None:
        folder = Path(self.dir.name) / "jetons"
        folder.mkdir()
        (folder / "Passe-partout héros elfe.webp").write_bytes(b"x")
        for fail in ("open", "paint"):
            s = self.make(fail=fail)
            await asyncio.wait_for(self._load(), 5)
            await asyncio.wait_for(self._load(), 5)
            self.assertEqual(s.painter.log.count("mj chargé"), 2)
            shown = hero_art.dress(self.heroes[0])
            self.assertEqual(shown["art"], "attente")
            self.assertIn("Passe-partout", shown["image"])
            self.loaded = False

    async def test_an_endless_painting_is_abandoned(self) -> None:
        s = self.make(wait=1.5)
        with patch.object(hero_art, "MAX_WAIT_S", 0.2):
            await asyncio.wait_for(self._load(), 1.2)
        self.assertIn("mj chargé", s.painter.log)

    async def test_a_loaded_game_master_steps_aside_only_before_the_first_turn(self) -> None:
        s = self.make()
        self.loaded = True
        s.request("c1", self.heroes[0])
        await s.task
        self.heroes.append(hero("pj_2"))
        s.request("c1", self.heroes[1])  # le deuxième joueur valide : le peintre est resté là
        await s.task
        self.assertEqual(s.painter.log, ["mj parti", "open", "paint", "open", "paint"])
        await asyncio.sleep(0.3)
        self.assertEqual(s.painter.log[5:], ["close", "mj chargé", "voix"])
        self.assertFalse(s.progress()["active"])
        s = self.make()
        s.started = lambda _c: True
        late = hero("pj_9")
        self.heroes.append(late)
        s.request("c1", late)
        self.assertIsNone(s.task)
        self.assertEqual(s.paint_now("c1"), 1)
        await s.task
        self.assertTrue(hero_art.painted(late) and self.loaded)

    async def test_the_painter_settles_in_while_the_sheet_is_filled(self) -> None:
        s = self.make()
        self.loaded = True
        s.prepare("c1")
        await s.task
        self.assertFalse(s.progress()["active"])
        self.assertEqual(s.painter.log, ["mj parti", "open"])
        s.request("c1", self.heroes[0])
        s.begin("c1")
        await s.opening
        self.assertEqual(s.painter.log[2:], ["open", "paint", "close", "mj chargé", "voix"])
        s = self.make()
        s.started = lambda _c: True
        s.prepare("c1")
        self.assertIsNone(s.task)

    async def test_ready_heroes_keep_their_portrait_even_renamed(self) -> None:
        s = self.make()
        hero_art.finish(painting(), "green", hero_art.preset_stem(hero()))
        s.request("c1", hero(name="Zoé"))
        self.assertIsNone(s.task)
        self.assertTrue(hero_art.painted(hero()))

    def test_the_order_follows_the_sheet(self) -> None:
        item = hero_art.order(hero(race="Goblin", archetype="Mage", look="une cicatrice sur la joue",
                                   inventory=[{"name": "Bâton d'ambre", "kind": "weapon", "equipped": True}]))
        self.assertEqual(item["key"], "magenta")
        for words in ("goblin", "wizard", "staff", "scar on cheek", "Fully clothed"):
            self.assertIn(words, item["prompt"])
        self.assertIn("dark skin, long white hair", hero_art.order(hero(look="Peau sombre, longs cheveux blancs"))["prompt"])
        self.assertIn("woman", hero_art.order(hero())["prompt"])
        self.assertIn("half-elf", hero_art.order(hero(race="Demi-Elfe"))["prompt"])
        self.assertIn("science-fiction", hero_art.order(hero(), "Cyberpunk")["prompt"])

    def test_every_detail_reaches_the_painter(self) -> None:
        who = hero(race="Tieffelin", archetype="Barbare", look="peau violette, robe de bal verte et un violon; perroquet, ultra sexy",
                   inventory=[{"name": "Hache", "kind": "weapon", "equipped": True}])
        lines = hero_art.details(who)
        self.assertEqual(lines, ["peau violette", "robe de bal verte", "un violon", "parrot", "ultra sexy"])
        told = hero_art.read_details("1. purple skin\n2. green ball gown\n3. holding a violin\n5. very sexy", lines)
        self.assertEqual(told, ["purple skin", "green ball gown", "holding a violin", "parrot"])
        item = hero_art.order(who, "", told)
        self.assertIn("purple skin, green ball gown, holding a violin", item["prompt"])
        for gone in ("red skin", "barbarian", "axe", "sexy"):
            self.assertNotIn(gone, item["prompt"])
        self.assertEqual(item["key"], "blue")  # ni vert ni magenta : ils partiraient avec le fond
        self.assertIn("curved ram-like horns", hero_art.order(who, "", ["missing a horn"])["prompt"])

    def test_a_species_keeps_its_skin_when_described(self) -> None:
        orc = hero(race="Orc", archetype="Rôdeur", gender="femme", look="barbe grise")
        self.assertIn("inhuman grey-green skin", hero_art.order(orc, "", ["grey beard"])["prompt"])
        self.assertIn("inhuman blue skin", hero_art.order(orc, "", ["blue skin"])["prompt"])
        self.assertNotIn("inhuman", hero_art.order(hero(race="Humain"), "", ["grey beard"])["prompt"])
        self.assertNotIn("bare-chested", hero_art.read_details("1. always bare-chested", ["toujours torse nu"], True)[0])
        self.assertEqual(["bare-chested"], hero_art.read_details("1. bare-chested", ["torse nu"]))

    def test_the_description_comes_before_the_class(self) -> None:
        rat = hero(race="Skaven", archetype="Assassin", gender="homme", look="2 m, ultra musclé, entièrement rose",
                   inventory=[{"name": "Dague", "kind": "weapon", "equipped": True}])
        told = ["2 meters tall", "ultra muscular", "entirely pink"]
        for genre in ("", "Comédie chez les Trottemenus"):  # partout, même dans le monde des hommes-rats
            said = hero_art.order(rat, genre, told)["prompt"]
            for words in ("rat", "pink fur on the entire head", "towering giant", "enormous thick arms", "wearing clothes", "not a human"):
                self.assertIn(words, said)
            for gone in ("brown fur", "wiry", "dagger", "hood", "muted colors"):
                self.assertNotIn(gone, said)
        self.assertIn("Holding a dagger", hero_art.order(rat, "", [])["prompt"])  # sans description, l'image habituelle reste
        orc = hero(race="Orc", look="x")
        said = hero_art.order(orc, "", ["a huge red mustache", "entirely black suit"])["prompt"]
        self.assertNotIn("towering", said)
        self.assertNotIn("the whole body is", said)

    def test_an_invented_species_is_translated_too(self) -> None:
        painter = FakePainter()
        painter.describe = lambda ask: "1. orange\n2. lizard man" if "2. Homme-lézard" in ask else ""
        said = hero_art.commission(painter, hero(race="Homme-lézard", look="orange"))["prompt"]
        self.assertIn("lizard man", said)
        self.assertNotIn("Homme", said)

    def test_the_blue_background_goes_away(self) -> None:
        picture = Image.new("RGB", (896, 1152), (20, 40, 250))
        ImageDraw.Draw(picture).rectangle((250, 150, 650, 1152), fill=(150, 60, 150))
        cut = hero_art.build_images.cut_out(picture, "blue")
        self.assertEqual((cut.getpixel((450, 600))[3], cut.getpixel((100, 600))[3]), (255, 0))

    def test_recognisable_failures_are_refused(self) -> None:
        def picture(*shapes) -> Image.Image:
            figure = Image.new("RGBA", (896, 1152))
            for box, color in shapes:
                ImageDraw.Draw(figure).rectangle(box, fill=color)
            return figure

        body = ((250, 150, 650, 1152), (90, 60, 50, 255))
        hero_art.check(picture(body))
        for bad in ([], [((250, 400, 650, 1152), (90, 60, 50, 255))], [body, ((0, 500, 60, 1152), (240, 240, 240, 255))]):
            with self.assertRaises(RuntimeError):
                hero_art.check(picture(*bad))

    def test_the_automatic_tests_never_use_the_graphics_card(self) -> None:
        with patch.dict("os.environ", {"CHRONIQUES_DATA_DIR": "x"}):
            self.assertFalse(hero_art.Studio().enabled)


if __name__ == "__main__":
    unittest.main()