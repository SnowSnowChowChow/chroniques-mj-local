"""En coulisses : aucune consigne lue à voix haute, le bon genre, et un lieu touché à l'écran mène au bon endroit."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent.parent)]
from backend import backstage, party, relecture, understand  # noqa: E402

FLAT = {"id": "flat", "name": "L'Appartement de Lina", "connections": ["market"], "discovered": 1}
MARKET = {"id": "market", "name": "Le Marché", "connections": ["flat"], "discovered": 1}
ROOF = {"id": "roof", "name": "Le Toit", "connections": [], "discovered": 1}
LINA = {"id": "lina", "name": "Lina", "location_id": "roof", "is_alive": 1, "met_by_party": 1}
HERO = {"id": "h", "name": "Karl"}
SNAP = {"campaign": {"id": "c", "current_location_id": "market"}, "current_location": MARKET, "locations": [FLAT, MARKET, ROOF],
        "npcs": [LINA], "present_npcs": [], "players": [HERO], "combat": {}}


class SpokenTests(unittest.TestCase):
    def test_labels_are_never_read_aloud(self) -> None:
        self.assertEqual(backstage.clean("NARRATEUR Karl enfonce l'aiguille."), "Karl enfonce l'aiguille.")
        for title in ("DÉPLACEMENT", "DÉPART", "ARRIVÉE AU MARCHÉ :"):
            self.assertEqual(backstage.clean(title), "")
        self.assertEqual(backstage.clean("🧭 TRAJET : le pont grince."), "Le pont grince.")
        for kept in ("STOP !", "Le combat reprend.", "MJ Lina rit."[3:], "FUYEZ !"):
            self.assertEqual(backstage.clean(kept), kept)

    def test_game_words_are_refused_but_card_tricks_pass(self) -> None:
        self.assertTrue(backstage.leak("La réserve reste hors de portée ce tour-ci."))
        self.assertTrue(backstage.leak("La pièce n'est pas encore une option pour le groupe."))
        self.assertFalse(backstage.leak("Ce tour de cartes amuse la salle."))
        self.assertFalse(backstage.leak("Un joueur de dés lève les yeux vers la tour."))

    def test_a_closed_way_is_not_walled_up(self) -> None:
        self.assertTrue(backstage.forever("Le toit est muré depuis deux mois."))
        self.assertTrue(backstage.forever("Une dalle de béton scelle le haut de l'échelle."))
        self.assertFalse(backstage.forever("La porte est fermée à clé."))

    def test_arrival_and_staying_do_not_mix(self) -> None:
        self.assertTrue(backstage.stays("Le groupe reste sur le marbre."))
        self.assertFalse(backstage.stays("Le groupe arrive au studio."))

    def test_a_captain_is_not_told_by_himself(self) -> None:
        self.assertTrue(backstage.by_role("Le capitaine reste contre le mur, bras croisés.", "Capitaine Militech"))
        self.assertFalse(backstage.by_role("La rue est fermée.", "Capitaine Militech"))


class GenderTests(unittest.TestCase):
    def test_heroes_and_people(self) -> None:
        self.assertIn("femme", backstage.hero({"gender": "femme"}))
        self.assertEqual(backstage.hero({"gender": ""}), "")
        self.assertIn("homme", backstage.npc({"public_look": "Grand costaud moustachu en combinaison orange"}))
        self.assertIn("femme", backstage.npc({"public_look": "Jeune femme maigre, un vieux sac au dos"}))
        self.assertEqual(backstage.npc({"public_look": "Silhouette pâle"}), "")


class TravelTests(unittest.TestCase):
    def test_a_place_named_after_someone_is_still_a_place(self) -> None:
        text = "On va ici : L'Appartement de Lina."
        record = {"sens": "", "actions": [{"action": "aller", "personne": "personne", "objet": "appartement de Lina", "lieu": FLAT["name"]}]}
        self.assertEqual(understand.read(record, SNAP, HERO, text).acts[0].place, FLAT["name"])

        async def never(**_):
            raise AssertionError("un lieu touché à l'écran ne se devine pas")
        with patch.object(understand.llama_service, "chat", never):
            self.assertEqual(asyncio.run(understand.understand(SNAP, HERO, text)).text, "")

    def test_looking_for_someone_still_finds_the_person(self) -> None:
        record = {"sens": "", "actions": [{"action": "aller", "personne": "personne", "objet": "Lina", "lieu": FLAT["name"]}]}
        act = understand.read(record, SNAP, HERO, "On va chercher Lina.").acts[0]
        self.assertEqual((act.who["name"], act.place), ("Lina", ""))

    def test_stepping_out_does_not_cross_the_town(self) -> None:
        record = {"sens": "", "actions": [{"action": "aller", "personne": "personne", "objet": "couloir", "lieu": ROOF["name"]}]}
        self.assertEqual(understand.read(record, SNAP, HERO, "Sortir par le couloir et voir le fourgon").acts[0].place, "")
        self.assertEqual(understand.read(record, SNAP, HERO, "On monte sur le toit").acts[0].place, ROOF["name"])

    def test_the_gm_only_leads_next_door_or_where_asked(self) -> None:
        names = lambda text: {l["id"] for l in party.nearby(SNAP, text)}  # noqa: E731
        self.assertNotIn("roof", names("Je sors par le couloir."))
        self.assertIn("flat", names("Je sors par le couloir."))
        self.assertIn("roof", names("On monte sur le toit."))


class RefusedTests(unittest.TestCase):
    def test_both_versions_are_kept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(relecture, "REFUSED", Path(tmp) / "x" / "r.jsonl"):
            relecture.note("[NARRATEUR]\nLe ganger sangle fort.", 0.9, "[NARRATEUR]\nLe ganger saigne fort.", "[NARRATEUR]\nLe ganger saigne fort.")
            row = json.loads(relecture.REFUSED.read_text(encoding="utf-8"))
        self.assertEqual((row["gardee"], row["refusee"], row["seconde"]), ("seconde", ["Le ganger sangle fort."], ["Le ganger saigne fort."]))

    def test_gear_is_not_an_invented_word(self) -> None:
        for word in ("taser", "nanites", "cyberdeck"):
            self.assertEqual(relecture.invented([f"Le {word} claque."], relecture._game_words(), lambda t, w=word: [w]), [])

    def test_the_judge_reads_gear_in_plain_french(self) -> None:
        self.assertEqual(relecture.plain("Le stim agit, les Stims manquent, le cyberdeck chauffe."), "Le remède agit, les remèdes manquent, le clavier chauffe.")
        self.assertEqual(relecture.plain("Il stimule la foule."), "Il stimule la foule.")


if __name__ == "__main__":
    unittest.main()
