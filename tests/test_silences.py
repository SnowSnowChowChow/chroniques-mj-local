"""Les blancs parasites de la voix : retirés sans toucher aux mots. Aucun modèle n'est lancé."""
from __future__ import annotations

import unittest

import numpy as np

from backend.silences import LONGEST_PART, Silences, room_for, spoken_parts

SR = 24000


def sound(seconds: float) -> np.ndarray:
    return (0.3 * np.sin(np.arange(int(SR * seconds)) * 0.05 + 0.01)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(SR * seconds), dtype=np.float32)


class SilenceTests(unittest.TestCase):
    def run_through(self, *parts: np.ndarray, size: int = 7000) -> np.ndarray:
        audio, cut = np.concatenate(parts), Silences(SR)
        return np.concatenate([cut(audio[i:i + size], last=i + size >= len(audio)) for i in range(0, len(audio), size)])

    def test_a_natural_pause_is_left_alone(self) -> None:
        parts = (sound(0.5), silence(0.6), sound(0.503))
        np.testing.assert_array_equal(self.run_through(*parts), np.concatenate(parts))

    def test_a_stuck_silence_is_cut_and_the_words_stay_whole(self) -> None:
        heard = self.run_through(sound(0.5), silence(7), sound(0.5))
        self.assertAlmostEqual(len(heard) / SR, 1.8, delta=0.02)
        np.testing.assert_array_equal(heard[heard != 0], np.concatenate([sound(0.5), sound(0.5)]))

    def test_the_first_word_does_not_wait(self) -> None:
        self.assertAlmostEqual(len(self.run_through(silence(1.6), sound(0.5))) / SR, 0.58, delta=0.02)



class WholeLineTests(unittest.TestCase):
    LINE = ("Le pont est fermé depuis lundi, et personne ne sait quand il rouvrira. J'ai vu deux hommes passer par la rivière hier soir. "
            "Ils portaient un coffre, une lanterne et des cordes. Le plus grand boitait. Demandez au passeur, il travaille près du moulin. "
            "Il parle peu, mais il voit tout. Ne lui dites pas que je vous envoie.")

    def test_a_long_line_keeps_every_word_and_stops_between_sentences(self) -> None:
        parts = spoken_parts(self.LINE)
        self.assertGreater(len(parts), 1)
        self.assertEqual(" ".join(parts), self.LINE)
        self.assertTrue(all(len(p) <= LONGEST_PART and p[-1] == "." for p in parts))

    def test_a_short_line_stays_in_one_piece(self) -> None:
        self.assertEqual(spoken_parts("Le pont est fermé."), ["Le pont est fermé."])
        self.assertEqual(spoken_parts(" "), [])

    def test_a_line_without_any_stop_still_loses_nothing(self) -> None:
        for line in ("mot " * 200, "un deux, " * 90, "a" * 700):
            parts = spoken_parts(line)
            self.assertTrue(all(len(p) <= LONGEST_PART + 1 for p in parts))
            self.assertEqual("".join("".join(parts).split()), "".join(line.split()))

    def test_a_slow_voice_has_time_to_finish(self) -> None:
        for part in spoken_parts(self.LINE):
            self.assertGreater(room_for(part) * 0.08, len(part) / 7)


if __name__ == "__main__":
    unittest.main()
