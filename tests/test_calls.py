"""Au téléphone ou dans un haut-parleur, on entend quelqu'un sans le voir : pas de visage inventé."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from test_consequences import Scene as _Scene  # noqa: E402

from backend import calls, tv  # noqa: E402


class VoiceTests(unittest.TestCase):
    def kind(self, name: str, told: str, asked: str = "", past: list | None = None) -> str:
        return calls.kind(calls.voice_of("tmp_1", name, told, asked, past))

    def test_who_is_only_heard(self) -> None:
        for name, told, asked, expected in (
            ("Voix de la Guilde", "La boîte vocale coupe. Avant que Nova raccroche, son téléphone se remet à sonner. Un numéro inconnu.", "Appeler Irma par téléphone", "phone"),
            ("Garde du quai", "Dans le haut-parleur, la voix des deux gardes grésille : ils entendent Nova dehors. Un bruit de métal se lève.", "J'écoute l'appel en cours", "phone"),
            ("Haut-parleur du port", "Une voix saturée éclate au plafond.", "J'avance", "speaker"),
            ("Officier", "Une voix éclate dans les haut-parleurs de l'atelier.", "J'avance", "speaker"),
            ("Serveur", "Le serveur pose un verre sur la table.", "Je commande à boire", ""),
            ("Serveur", "Nova trouve un téléphone fissuré dans sa poche. Le serveur pose un verre.", "Je fouille", ""),
            ("Passant", "Nova raccroche. Un passant s'arrête.", "Je raccroche le téléphone", ""),
        ):
            self.assertEqual(self.kind(name, told, asked), expected, (name, told))

    def test_a_call_goes_on_until_someone_hangs_up(self) -> None:
        past = [{"role": "npc", "speaker_id": "tel_9", "speaker_name": "Voix", "text": "Vingt mille."}, {"role": "player", "text": "Pourquoi ?"}]
        self.assertEqual(self.kind("Voix", "Un silence.", "Pourquoi ?", past), "phone")
        opened = [{"role": "narrator", "text": "Quelqu'un décroche. La ligne est ouverte des deux côtés."}, {"role": "player", "text": "On boit un verre."}]
        self.assertEqual(self.kind("Garde du quai", "Dans le haut-parleur, la voix du garde grésille.", "On boit un verre.", opened), "phone")
        self.assertEqual(self.kind("Voix", "La pluie tombe.", "", [*past, {"role": "player", "text": "Je coupe la liaison."}]), "")

    def test_a_known_person_keeps_their_own_id(self) -> None:
        self.assertEqual(calls.voice_of("npc_1", "Irma", "Son téléphone sonne."), "npc_1")

    def test_the_tv_gets_a_device_and_no_face(self) -> None:
        shown = tv.screens._speaker("tel_1", "Garde")
        self.assertEqual((shown["call"], shown["image"], shown["cutout"], shown["name"]), ("phone", "", "", "Garde"))
        self.assertNotIn("call", tv.screens._speaker("tmp_1", "Garde"))


class TurnTests(_Scene):
    async def test_the_caller_is_marked_in_the_story(self) -> None:
        result = await self.says("J'attends.", "[NARRATEUR] Le téléphone sonne. Un numéro inconnu.\n[PNJ:Voix de la Guilde|poli] Bonsoir, nous voulons la caisse.")
        said = [m for m in result["messages"] if m["role"] == "npc"]
        self.assertEqual([calls.kind(m["speaker_id"]) for m in said], ["phone"])


del _Scene

if __name__ == "__main__":
    unittest.main()
