"""Le ton des PNJ : l'émotion annoncée par le modèle, l'empreinte de voix choisie et les pauses. Aucun modèle n'est lancé."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend import npc_dialogue, tones
from backend.silences import Silences

SR = 24000


def sound(seconds: float, level: float = 0.3) -> np.ndarray:
    return (level * np.sin(np.arange(int(SR * seconds)) * 0.05)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(SR * seconds), dtype=np.float32)


class ToneTests(unittest.TestCase):
    def test_words_give_a_tone(self) -> None:
        for text, tone in (("Souriant mais terrifié", "peur"), ("effrayée", "peur"), ("joyeux", "joie"), ("enjoué", "joie"),
                           ("moqueur", "mesquin"), ("Mesquine", "mesquin"), ("furieux", "colere"), ("En colère et triste", "colere"),
                           ("triste", "tristesse"), ("neutre", ""), ("expressif", ""), ("", ""), ("sans peur", ""),
                           ("pas très content", ""), ("un gaillard discret", ""), ("Détendu en apparence", "")):
            self.assertEqual(tones.of(text), tone, text)

    def test_the_announced_feeling_is_never_spoken(self) -> None:
        for raw, felt, line in (
            ("(effrayé) Fermez la porte !", "effrayé", "Fermez la porte !"),
            ("[joyeuse] Entrez donc.", "joyeuse", "Entrez donc."),
            ("« (moqueur) Encore vous ? »", "moqueur", "Encore vous ?"),
            ("(neutre) Le pont est fermé.", "neutre", "Le pont est fermé."),
            ("(En colère) : Dehors !", "en colère", "Dehors !"),
        ):
            self.assertEqual(tones.split(raw)[0], felt, raw)
            self.assertEqual(npc_dialogue.spoken_line(raw), line, raw)
        self.assertEqual(tones.split("Le pont est fermé (depuis hier)."), ("", "Le pont est fermé (depuis hier)."))
        self.assertEqual(tones.split("(Bram) Le pont est fermé."), ("", "(Bram) Le pont est fermé."))

    def test_a_feeling_repeated_later_is_not_spoken_either(self) -> None:
        for raw, line in (
            ("(effrayé) La porte a cédé. (effrayé) Ils sont partis. (effrayé) Je dormais…", "La porte a cédé. Ils sont partis. Je dormais…"),
            ("La porte a cédé. [en colère] Dehors !", "La porte a cédé. Dehors !"),
            ("(vexée) Tant pis. (vexée)", "Tant pis."),
            ("(triste) Il est parti (triste). Voilà.", "Il est parti. Voilà."),
            ("(neutre) « Entrez. (joyeux) Buvez ! »", "Entrez. Buvez !"),
            ("(neutre) Le pont est fermé (depuis hier). C'est *vraiment* long.", "Le pont est fermé (depuis hier). C'est *vraiment* long."),
        ):
            self.assertEqual(npc_dialogue.spoken_line(raw), line, raw)
        self.assertEqual(tones.split("(vexée) Tant pis.")[0], "vexée")

    def test_a_voice_without_tones_keeps_its_own_print(self) -> None:
        with patch.object(tones, "TONES_DIR", Path(self.enterContext(tempfile.TemporaryDirectory()))):
            self.assertEqual(tones.prompt("voix", "peur"), (None, ""))
            before = tones.revision("voix", "peur")
            np.savez(tones.TONES_DIR / "voix__peur.npz", ref_code=np.zeros((4, 16), int), ref_spk_embedding=np.ones(8), ref_text=np.array("Non…"))
            prompt, text = tones.prompt("voix", "peur", device="cpu")
            self.assertEqual((text, prompt["icl_mode"]), ("Non…", [True]))
            self.assertNotEqual(tones.revision("voix", "peur"), before)
            self.assertEqual(tones.revision("voix", ""), "")
            self.assertEqual(tones.freedom("voix", "peur"), {"temperature": 0.45, "top_p": 0.82})
            np.savez(tones.TONES_DIR / "voix__joie.npz", ref_code=np.zeros((4, 16), int), ref_spk_embedding=np.ones(8), ref_text=np.array("Oh !"),
                     temperature=0.7)
            self.assertEqual(tones.freedom("voix", "joie"), {"temperature": 0.7, "top_p": 0.9})
            self.assertEqual(tones.freedom("voix", "colere"), {"temperature": 0.45, "top_p": 0.82})


class PauseTests(unittest.TestCase):
    def run_through(self, tone: str, audio: np.ndarray, size: int = 7000) -> np.ndarray:
        pauses = Silences(SR, *tones.PAUSES.get(tone, (0.0, 0.0)))
        parts = [audio[i:i + size] for i in range(0, len(audio), size)]
        return np.concatenate([pauses(p, last=i == len(parts) - 1) for i, p in enumerate(parts)])

    def test_a_marked_pause_grows_and_the_words_stay_whole(self) -> None:
        audio = np.concatenate([sound(0.5), silence(0.3), sound(0.5)])
        slow = self.run_through("tristesse", audio)
        self.assertAlmostEqual((len(slow) - len(audio)) / SR, 0.5, delta=0.05)
        np.testing.assert_array_equal(slow[slow != 0], audio[audio != 0])

    def test_angry_and_neutral_voices_are_left_alone(self) -> None:
        audio = np.concatenate([sound(0.5), silence(0.3), sound(0.503)])
        for tone in ("", "colere", "joie"):
            np.testing.assert_array_equal(self.run_through(tone, audio), audio)

    def test_a_closed_mouth_consonant_is_not_a_pause(self) -> None:
        audio = np.concatenate([sound(0.5), silence(0.08), sound(0.5)])
        self.assertEqual(len(self.run_through("peur", audio)), len(audio))

    def test_no_added_wait_at_the_start_nor_at_the_end(self) -> None:
        audio = np.concatenate([silence(1.6), sound(0.5), silence(0.3)])
        self.assertAlmostEqual(len(self.run_through("tristesse", audio)) / SR, 0.88, delta=0.02)

    def test_a_stuck_silence_is_cut(self) -> None:
        audio = np.concatenate([sound(0.5), silence(6), sound(0.5)])
        self.assertLess(len(self.run_through("", audio)) / SR, 1.85)



class BodyTests(unittest.TestCase):
    AUDIO = (0.5 * np.sin(np.arange(SR * 2) * 0.04) * np.abs(np.sin(np.arange(SR * 2) * 0.0004))).astype(np.float32)

    def test_a_voice_cut_in_packets_sounds_the_same_as_in_one_piece(self) -> None:
        for tone in tones.BODY:
            body = tones.Body(tone)
            pieces = np.concatenate([body(self.AUDIO[i:i + 5000]) for i in range(0, len(self.AUDIO), 5000)])
            np.testing.assert_allclose(pieces, tones.Body(tone)(self.AUDIO), atol=1e-6)
            self.assertEqual(len(pieces), len(self.AUDIO))
            self.assertLess(np.abs(tones.Body(tone)(self.AUDIO * 1.9)).max(), 0.99)

    def test_fear_trembles_and_a_calm_voice_is_untouched(self) -> None:
        np.testing.assert_array_equal(tones.Body("")(self.AUDIO), self.AUDIO)
        self.assertGreater(np.abs(tones.Body("peur")(self.AUDIO) - self.AUDIO).max(), 0.05)
        level = lambda a: float(np.sqrt(np.mean(a * a)))
        self.assertGreater(level(tones.Body("colere")(self.AUDIO)), 1.3 * level(self.AUDIO))
        self.assertLess(level(tones.Body("tristesse")(self.AUDIO)), 0.8 * level(self.AUDIO))


if __name__ == "__main__":
    unittest.main()
