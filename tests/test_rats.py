"""Le monde des Trottemenus : ses propres héros, ses mots, ses portraits, sans toucher aux autres mondes."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from backend import cyber, hero_art, rats, ready_heroes, spellcraft, srd, tv  # noqa: E402

GENRE = "Comédie chez les Trottemenus"


class RatTests(unittest.TestCase):
    def test_each_world_only_offers_its_own_heroes(self) -> None:
        book = srd.catalog(rats.WORLD)
        self.assertEqual((len(book["classes"]), len(book["species"])), (6, 7))
        for world in ("", cyber.WORLD):
            other = srd.catalog(world)
            self.assertFalse(any(c["id"].startswith("ra_") for c in other["classes"] + other["species"]))
        with self.assertRaises(srd.RuleError):
            srd.make_hero({"class_id": "ra_cabotin", "species_id": "elfe"})

    def test_the_genre_chooses_the_world(self) -> None:
        self.assertEqual([cyber.world_of({"genre": g}) for g in (GENRE, "Cyberpunk", "Dark Fantasy")], ["rats", "cyber", ""])
        self.assertEqual(cyber.fit("Il boit une potion de soin.", rats.WORLD), "Il boit une fiole de remontant.")

    def test_every_ready_hero_is_playable_and_looks_like_a_rat(self) -> None:
        for spec in rats.READY_HEROES:
            hero = srd.raise_to(ready_heroes.sheet(spec), 3)
            self.assertEqual((hero["level"], hero["hp"], hero["gold"]), (3, hero["hp_max"], rats.START_GOLD), spec["name"])
            self.assertIn("rat person", hero_art.order({**hero, "name": spec["name"]}, GENRE)["prompt"])

    def test_every_trick_answers_to_its_own_name(self) -> None:
        for job in srd.catalog(rats.WORLD)["classes"]:
            for trick in [*job["small"], *job["spells"]]:
                hero = {"name": "Test", "level": 1, **srd.make_hero({"class_id": job["id"], "species_id": "ra_salon"})}
                key = "cantrips" if trick in job["small"] else "spells"
                hero["build"][key] = [trick["id"]]
                self.assertEqual(spellcraft.wanted(f"J'utilise {trick['name']} sur lui.", hero)[0], trick["id"], trick["name"])

    def test_a_passer_by_borrows_a_face_of_the_same_trade(self) -> None:
        with patch.object(tv, "_media_files", return_value=[Path(f"Passe-partout {t} 1.jpg") for t in ("invité", "invitée", "trottemenu")]), \
                patch.object(tv, "media_url", side_effect=lambda _kind, name: name if name.startswith("Passe-partout") else ""):
            for name, face in (("Un invité", "invite"), ("Une invitée", "invitee"), ("Vieux trottemenu", "trottemenu")):
                self.assertEqual(tv.face_url("portraits", name, GENRE), f"Passe-partout {face} 1")


if __name__ == "__main__":
    unittest.main()
