"""Les blancs parasites de la voix : retirés sans toucher aux mots. Aucun modèle n'est lancé."""
from __future__ import annotations

import unittest

import numpy as np

from backend.silences import Silences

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


if __name__ == "__main__":
    unittest.main()
