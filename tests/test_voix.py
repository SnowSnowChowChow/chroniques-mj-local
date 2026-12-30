"""Choix automatique des voix : genre, espèce, accent et âge. Le catalogue suffit, aucun fichier audio n'est lu."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.database import Database
from backend.voice_bank import NARRATOR_VOICE, VoiceBankManager, detect_universe_slug, voice_bank, wanted_gender


class VoiceChoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bank = VoiceBankManager(Path(self.enterContext(tempfile.TemporaryDirectory())))
        for entry in self.bank.list_catalog():  # les 200 voix, comme si elles étaient générées
            self.bank._entries[entry["id"]] = {**entry, "locked": True}

    def pick(self, hint: str, **options) -> dict:
        return self.bank.get(self.bank.pick_voice_for_hint(hint, **options))

    def test_gender_follows_the_name_and_role_first(self) -> None:
        for hint, gender in (
            ("Hans Clock Bourgmestre de Lochen", "M"), ("Horst Tappert Tenancier chaleureux du Sanglier rôti", "M"),
            ("Capitaine Hollas Commandant du croiseur, il traque Lady Blackbird", "M"),
            ("Naomi Bishop Garde du corps de Lady Blackbird", "F"), ("Père Patrick Roy", "M"),
            ("journaliste homme", "M"), ("femme garde", "F"), ("Une gobeline rusée", "F"), ("Kale Voix masculine vive", "M"),
        ):
            self.assertEqual(wanted_gender(hint), gender, hint)
            self.assertEqual(self.pick(hint)["gender"], gender, hint)
        self.assertEqual(wanted_gender("Un voyageur froid et adroit"), "")

    def test_a_word_inside_another_does_not_count(self) -> None:
        self.assertEqual(self.pick("homme voyageur simple et froid")["species"], "humain")
        self.assertTrue(self.pick("homme voyageur simple et froid")["accent"].startswith("francais"))
        self.assertNotEqual(self.pick("bandit gobelin")["accent"], "chinois")
        self.assertEqual(self.pick("sorcier humain")["species"], "humain")
        self.assertEqual(detect_universe_slug("Un dommage en Italie"), "")

    def test_real_clues_still_count(self) -> None:
        for hint, field, value in (
            ("nain brasseur jovial", "species", "nain"), ("orque chef brutal", "species", "orque"),
            ("deux gobelins", "species", "gobelin"), ("détective japonaise", "accent", "japonais"),
            ("guerrière nordique", "accent", "nordique"),
        ):
            self.assertEqual(self.pick(hint)[field], value, hint)
        self.assertEqual(detect_universe_slug("Horreur lovecraftienne"), "cthulhu")

    def test_the_chosen_narrator_needs_its_voice_file(self) -> None:
        self.assertEqual(self.bank.narrator_voice(), "")
        self.bank._entries[NARRATOR_VOICE] = {"id": NARRATOR_VOICE, "gender": "M", "locked": True}
        self.assertEqual(self.bank.narrator_voice(), NARRATOR_VOICE)
        self.assertNotEqual(self.pick("homme garde")["id"], NARRATOR_VOICE)

    def test_every_game_speaks_with_the_table_voice(self) -> None:
        old = {"speaker": "narrateur_cinema", "style": "grave", "fx": "narrator"}
        self.assertEqual(self.bank.table_narrator(old), old)  # voix de la table absente : rien ne change
        self.bank._entries[NARRATOR_VOICE] = {"id": NARRATOR_VOICE, "locked": True, "default_fx": "titan"}
        self.assertEqual(self.bank.table_narrator(old), {"speaker": NARRATOR_VOICE, "style": "grave", "fx": "titan"})
        self.assertEqual(self.bank.table_narrator({**old, "chosen": True})["speaker"], "narrateur_cinema")

    def test_a_game_keeps_the_voice_picked_on_screen(self) -> None:
        entry = {"id": NARRATOR_VOICE, "locked": True, "default_fx": "titan"}
        with patch.dict(voice_bank._entries, {NARRATOR_VOICE: entry}):
            db = Database(self.bank.bank_dir / "parties.db")
            old = {"speaker": "narrateur_cinema", "style": "", "fx": "narrator"}
            camp = db.create_campaign({"title": "Ancienne", "narrator_voice": old})
            self.assertEqual(camp["narrator_voice"]["speaker"], NARRATOR_VOICE)
            self.assertEqual(db.list_campaigns()[0]["narrator_voice"]["fx"], "titan")
            db.update_campaign(camp["id"], {"narrator_voice": {**old, "chosen": True}})
            self.assertEqual(db.get_campaign(camp["id"])["narrator_voice"]["speaker"], "narrateur_cinema")

    def test_two_characters_do_not_share_a_voice(self) -> None:
        used: set[str] = set()
        for _ in range(12):
            voice = self.pick("garde de la ville", exclude_ids=used)
            self.assertNotIn(voice["id"], used)
            self.assertEqual(voice["gender"], "M")
            used.add(voice["id"])


if __name__ == "__main__":
    unittest.main()
