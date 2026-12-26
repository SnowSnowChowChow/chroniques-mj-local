"""Compose les six musiques d'ambiance de l'écran télé (synthèse numpy, puis encodage Ogg par FFmpeg).

À lancer hors partie, seulement pour les refaire : `python -m backend.build_ambiances`.
Chaque morceau est écrit dans un tampon circulaire : la fin s'enchaîne avec le début.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import FRONTEND_DIR

RATE = 44100
OUT_DIR = FRONTEND_DIR / "ambiances"


def hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


class Track:
    """Deux canaux circulaires : une note qui dépasse la fin continue au début."""

    def __init__(self, bpm: float, bars: int, beats: int = 4, seed: int = 1) -> None:
        self.beat = 60 / bpm
        self.beats, self.bars = beats, bars
        self.n = int(round(bars * beats * self.beat * RATE))
        self.dry = np.zeros((self.n, 2))
        self.wet = np.zeros((self.n, 2))
        self.rng = np.random.default_rng(seed)

    def add(self, at_beat: float, sound: np.ndarray, gain: float, pan: float = 0.0, send: float = 0.4) -> None:
        start = int(at_beat * self.beat * RATE)
        idx = (start + np.arange(len(sound))) % self.n
        angle = (pan + 1) * np.pi / 4
        stereo = sound[:, None] * np.array([np.cos(angle), np.sin(angle)]) * gain
        np.add.at(self.dry, idx, stereo)
        np.add.at(self.wet, idx, stereo * send)

    # ---- Instruments ----
    def pad(self, note: float, beats: float, bright: float = 0.35) -> np.ndarray:
        """Nappe de cordes : harmoniques désaccordées, attaque et fin lentes."""
        length = int(beats * self.beat * RATE * 1.35)
        t = np.arange(length) / RATE
        out = np.zeros(length)
        for detune in (-0.07, 0.0, 0.06):
            f = hz(note + detune)
            wobble = 0.0025 * np.sin(2 * np.pi * (4.2 + detune * 8) * t)
            for k in range(1, 8):
                if f * k < 6000:
                    out += np.sin(2 * np.pi * f * k * (t + wobble / f * 5) + self.rng.random() * 6) * bright ** (k - 1) / k ** 0.4
        attack = min(length // 3, int(1.6 * RATE))
        env = np.ones(length)
        env[:attack] = np.sin(np.linspace(0, np.pi / 2, attack)) ** 2
        fall = int(length * 0.32)
        env[-fall:] *= np.cos(np.linspace(0, np.pi / 2, fall)) ** 2
        return out * env / 6

    def pluck(self, note: float, seconds: float = 2.4, soft: float = 0.5) -> np.ndarray:
        """Luth ou harpe : les aigus s'éteignent avant les graves."""
        t = np.arange(int(seconds * RATE)) / RATE
        f = hz(note)
        out = sum(np.sin(2 * np.pi * f * k * (1 + 0.00035 * k * k) * t) * soft ** (k - 1) * np.exp(-t * (1.5 + k * 1.15))
                  for k in range(1, 9) if f * k < 9000)
        out *= np.minimum(1, t / 0.004) * np.minimum(1, (seconds - t) / 0.05)
        return out

    def flute(self, note: float, beats: float) -> np.ndarray:
        length = int(beats * self.beat * RATE * 1.08)
        t = np.arange(length) / RATE
        f = hz(note)
        phase = 2 * np.pi * f * t + 0.28 * np.minimum(1, t / 0.7) * np.sin(2 * np.pi * 4.9 * t)
        breath = np.convolve(self.rng.standard_normal(length), np.ones(12) / 12, "same") * 0.035
        env = np.minimum(1, t / 0.11) * np.minimum(1, (length / RATE - t) / 0.22)
        return (np.sin(phase) + 0.22 * np.sin(2 * phase) + 0.07 * np.sin(3 * phase) + breath) * env

    def bell(self, note: float, seconds: float = 6.0) -> np.ndarray:
        t = np.arange(int(seconds * RATE)) / RATE
        f = hz(note)
        parts = ((1, 1, 0.55), (2.76, 0.42, 0.9), (5.4, 0.18, 1.7), (0.5, 0.35, 0.4))
        return sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * d) for r, a, d in parts) * np.minimum(1, t / 0.006) * np.minimum(1, (seconds - t) / 0.3)

    def drum(self, low: float = 52, punch: float = 70, seconds: float = 0.9) -> np.ndarray:
        t = np.arange(int(seconds * RATE)) / RATE
        phase = 2 * np.pi * (low * t + punch / 26 * (1 - np.exp(-26 * t)))
        skin = np.convolve(self.rng.standard_normal(len(t)), np.ones(30) / 30, "same") * np.exp(-t * 42)
        return (np.sin(phase) * np.exp(-t * 5.6) + skin * 1.4) * np.minimum(1, (seconds - t) / 0.05)

    def shaker(self, seconds: float = 0.12) -> np.ndarray:
        noise = np.diff(self.rng.standard_normal(int(seconds * RATE) + 1))
        t = np.arange(len(noise)) / RATE
        return noise * np.exp(-t * 46) * np.minimum(1, t / 0.008)

    def brass(self, note: float, beats: float) -> np.ndarray:
        length = int(beats * self.beat * RATE * 1.1)
        t = np.arange(length) / RATE
        f = hz(note)
        env = np.minimum(1, t / 0.07) * np.minimum(1, (length / RATE - t) / 0.16)
        return sum(np.sin(2 * np.pi * f * k * t + k) * 0.62 ** (k - 1) * env ** (1 + k * 0.28) for k in range(1, 11) if f * k < 7000) * 0.5

    def noise(self, low: float, high: float, gain: float, swell: int = 3) -> None:
        """Fond bruité (vent, feu, machines) filtré dans le domaine circulaire, donc sans raccord."""
        freqs = np.fft.rfftfreq(self.n, 1 / RATE)
        band = np.exp(-((np.log2(np.maximum(freqs, 1)) - np.log2(np.sqrt(low * high))) / np.log2(high / low)) ** 2 * 3)
        t = np.arange(self.n) / self.n
        for ch in range(2):
            wave = np.fft.irfft(np.fft.rfft(self.rng.standard_normal(self.n)) * band, self.n)
            wave /= np.abs(wave).max()
            self.dry[:, ch] += wave * gain * (0.66 + 0.34 * np.sin(2 * np.pi * (swell * t + ch * 0.23)))

    def crackle(self, count: int, gain: float) -> None:
        for _ in range(count):
            size = int(self.rng.uniform(0.004, 0.03) * RATE)
            burst = self.rng.standard_normal(size) * np.exp(-np.linspace(0, 7, size))
            self.add(self.rng.uniform(0, self.bars * self.beats), burst, gain * self.rng.uniform(0.2, 1) ** 2, self.rng.uniform(-0.6, 0.1), 0.15)

    def master(self, room: float, loud: float = 0.1) -> np.ndarray:
        size = int(room * RATE)
        t = np.arange(size) / RATE
        out = self.dry.copy()
        for ch in range(2):
            ir = np.zeros(self.n)
            ir[:size] = np.convolve(self.rng.standard_normal(size), np.ones(7) / 7, "same") * np.exp(-t * 6.2 / room)
            ir /= np.sqrt((ir ** 2).sum())
            out[:, ch] += np.fft.irfft(np.fft.rfft(self.wet[:, ch]) * np.fft.rfft(ir), self.n)
        out -= out.mean(axis=0)
        out *= loud / np.sqrt((out ** 2).mean())
        return np.tanh(out * 1.15) / 1.15


def taverne() -> np.ndarray:
    """Danse tranquille à trois temps, luth, flûte et feu."""
    m = Track(104, 32, 3, 11)
    chords = [(50, 57, 62, 65), (48, 55, 60, 64), (53, 57, 60, 65), (45, 57, 61, 64)] * 2 + \
             [(50, 57, 62, 65), (55, 58, 62, 67), (48, 55, 60, 64), (50, 57, 62, 65)] * 2
    chords *= 2
    tune = [(0, 74, 2), (2, 76, 1), (3, 77, 2), (5, 76, 1), (6, 72, 2), (8, 69, 1), (9, 73, 3),
            (12, 74, 2), (14, 77, 1), (15, 79, 2), (17, 77, 1), (18, 76, 1.5), (19.5, 72, 1.5), (21, 74, 3)]
    for bar, chord in enumerate(chords):
        at = bar * 3
        m.add(at, m.pluck(chord[0] - 12, 2.2, 0.42), 0.55, -0.1, 0.25)
        for i, step in enumerate((0, 1, 1.5, 2, 2.5)):
            m.add(at + step + m.rng.uniform(0, 0.02), m.pluck(chord[(i * 2 + bar) % 4] + (12 if i % 2 else 0), 1.7), 0.24 + 0.06 * (i == 0), -0.35, 0.3)
        m.add(at, m.drum(78, 40, 0.4), 0.2, 0.1, 0.2)
        for step in (1, 2):
            m.add(at + step, m.shaker(), 0.05, 0.4, 0.2)
        m.add(at, m.pad(chord[1], 3), 0.1, 0.2, 0.5)
    for start in (24, 72):
        for at, note, beats in tune:
            m.add(start + at, m.flute(note, beats), 0.13, 0.3, 0.55)
    m.noise(90, 700, 0.045)
    m.crackle(420, 0.16)
    return m.master(1.3)


def nature() -> np.ndarray:
    """Voyage : nappes ouvertes, harpe espacée, flûte lointaine, vent."""
    m = Track(66, 20, 4, 22)
    chords = [(45, 52, 57, 60, 64), (41, 53, 57, 60, 64), (48, 55, 60, 64, 67), (43, 55, 59, 62, 69), (45, 52, 57, 60, 67)] * 4
    for bar, chord in enumerate(chords):
        at = bar * 4
        for i, note in enumerate(chord[:4]):
            m.add(at, m.pad(note, 4), 0.2, (i - 1.5) * 0.4, 0.6)
        for i in range(8):
            if m.rng.random() < 0.7:
                m.add(at + i * 0.5, m.pluck(chord[(i * 2 + bar) % 5] + 12, 3.2, 0.36), 0.15, 0.5 * np.sin(i), 0.7)
    for start in (16, 56):
        for at, note, beats in [(0, 76, 3), (3, 74, 1), (4, 72, 2), (6, 69, 2), (8, 72, 1.5), (9.5, 74, 1.5), (11, 76, 1), (12, 71, 4), (16, 69, 4)]:
            m.add(start + at, m.flute(note, beats), 0.1, -0.3, 0.9)
    m.noise(180, 900, 0.07, 4)
    return m.master(3.2)


def mystere() -> np.ndarray:
    """Souterrains : bourdon grave, cloches rares, dissonances lentes."""
    m = Track(50, 16, 4, 33)
    chords = [(38, 45, 50, 53), (38, 46, 50, 53), (38, 44, 50, 56), (37, 45, 49, 52)] * 4
    scale = [62, 65, 68, 69, 74, 77, 81]
    for bar, chord in enumerate(chords):
        at = bar * 4
        for i, note in enumerate(chord):
            m.add(at, m.pad(note, 4, 0.27), 0.27, (i - 1.5) * 0.45, 0.6)
        m.add(at, m.pad(26, 4, 0.5), 0.3, 0, 0.2)
        m.add(at + m.rng.choice([0.5, 1.5, 2]), m.bell(m.rng.choice(scale)), 0.085, m.rng.uniform(-0.8, 0.8), 1.0)
        if bar % 2:
            m.add(at + 3, m.bell(m.rng.choice(scale) + 12, 4), 0.035, m.rng.uniform(-0.8, 0.8), 1.2)
        if bar % 4 == 3:
            m.add(at + 2, m.drum(38, 20, 1.8), 0.4, 0, 0.9)
    m.noise(60, 260, 0.09, 3)
    return m.master(5.0)


def ville() -> np.ndarray:
    """Rues animées : pas de marche léger, cordes pincées en mode dorien."""
    m = Track(92, 24, 4, 44)
    chords = [(50, 57, 60, 65), (55, 59, 62, 67), (48, 55, 64, 67), (50, 57, 62, 65), (53, 57, 60, 69), (48, 55, 60, 64), (43, 55, 59, 62), (45, 57, 60, 64)] * 3
    motif = [0, 2, 1, 3, 2, 1, 3, 2]
    for bar, chord in enumerate(chords):
        at = bar * 4
        for step in (0, 2):
            m.add(at + step, m.pluck(chord[0] - 12 + (7 if step else 0), 1.8, 0.45), 0.42, 0, 0.25)
        for i, k in enumerate(motif):
            m.add(at + i * 0.5 + (0.06 if i % 2 else 0), m.pluck(chord[k] + 12, 1.4, 0.55), 0.16 + 0.05 * (i % 4 == 0), 0.4 if i % 2 else -0.4, 0.35)
        for i, note in enumerate(chord[1:]):
            m.add(at, m.pad(note, 4), 0.09, (i - 1) * 0.5, 0.5)
        m.add(at, m.drum(70, 40, 0.5), 0.26, 0, 0.25)
        m.add(at + 2.5, m.drum(92, 30, 0.35), 0.13, 0.15, 0.25)
        for i in range(8):
            m.add(at + i * 0.5, m.shaker(), 0.045 if i % 2 else 0.025, 0.5, 0.15)
    for start in (32, 64):
        for at, note, beats in [(0, 74, 1.5), (1.5, 76, 0.5), (2, 77, 2), (4, 79, 1), (5, 77, 1), (6, 74, 2), (8, 76, 1.5), (9.5, 74, 0.5), (10, 72, 2), (12, 69, 4)]:
            m.add(start + at, m.flute(note, beats), 0.1, 0.25, 0.5)
    return m.master(1.6)


def machine() -> np.ndarray:
    """Vaisseaux et mégapoles : basse pulsée, arpège synthétique, nappes froides."""
    m = Track(88, 24, 4, 55)
    chords = [(40, 52, 55, 59, 66), (36, 52, 55, 60, 64), (43, 50, 55, 59, 66), (38, 50, 54, 57, 64)] * 6

    def synth(note: float, seconds: float, bright: float) -> np.ndarray:
        t = np.arange(int(seconds * RATE)) / RATE
        f = hz(note)
        return sum(np.sin(2 * np.pi * f * k * t) / k * np.exp(-t * k * (1.8 - bright)) for k in range(1, 14) if f * k < 9000) * \
            np.minimum(1, t / 0.006) * np.minimum(1, (seconds - t) / 0.08)

    for bar, chord in enumerate(chords):
        at = bar * 4
        for i, note in enumerate(chord[1:]):
            m.add(at, m.pad(note, 4, 0.5), 0.17, (i - 1.5) * 0.5, 0.7)
        for i in range(8):
            m.add(at + i * 0.5, synth(chord[0] - (0 if i % 4 != 3 else 12), 0.42, 0.7), 0.24, 0, 0.1)
        if bar >= 4:
            for i in range(16):
                m.add(at + i * 0.25, synth(chord[1 + (i * 3 + bar) % 4] + 12, 0.3, 1.1), 0.05 + 0.02 * (i % 3 == 0), 0.7 * np.sin(i * 0.8), 0.7)
        if 8 <= bar < 22:
            m.add(at, m.drum(46, 60, 0.6), 0.36, 0, 0.15)
            m.add(at + 2.5, m.drum(46, 60, 0.5), 0.24, 0, 0.15)
            m.add(at + 2, m.shaker(0.22), 0.13, 0.1, 0.6)
    m.noise(70, 300, 0.05, 6)
    return m.master(2.6)


def combat() -> np.ndarray:
    """Tambours de guerre, ostinato grave et cuivres."""
    m = Track(126, 32, 4, 66)
    roots = [38, 38, 34, 36, 38, 38, 41, 33] * 4
    ostinato = [0, 0, 12, 0, 7, 0, 12, 10]
    for bar, root in enumerate(roots):
        at = bar * 4
        full = bar % 16 >= 4
        for i, step in enumerate(ostinato):
            m.add(at + i * 0.5, m.brass(root + 12 + step, 0.36), 0.2 if i % 4 else 0.3, -0.25, 0.25)
        for step, gain in ((0, 0.95), (1.5, 0.55), (2, 0.8), (3, 0.5), (3.5, 0.6)):
            m.add(at + step, m.drum(50, 80), gain * (0.62 if full else 0.45), 0, 0.35)
        if full:
            for i in range(16):
                m.add(at + i * 0.25, m.drum(120, 60, 0.22), 0.13 * (1.4 if i % 4 == 2 else 0.7), 0.35, 0.3)
            for step in (1, 3):
                m.add(at + step, m.shaker(0.3), 0.18, 0.2, 0.5)
        if bar % 8 == 7:
            for i in range(8):
                m.add(at + 2 + i * 0.25, m.drum(80, 70, 0.4), 0.2 + i * 0.06, 0.1, 0.4)
        for i, note in enumerate((root + 12, root + 19, root + 24)):
            m.add(at, m.pad(note, 4, 0.45), 0.13, (i - 1) * 0.6, 0.5)
    for start in (32, 96):
        for at, note, beats in [(0, 62, 3), (3, 65, 1), (4, 64, 3), (7, 60, 1), (8, 62, 2), (10, 65, 2), (12, 67, 2), (14, 69, 2), (16, 70, 3), (19, 69, 1), (20, 67, 2), (22, 65, 2), (24, 64, 4), (28, 61, 4)]:
            m.add(start + at, m.brass(note, beats), 0.24, 0.3, 0.6)
    return m.master(1.8, 0.13)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for compose in (taverne, nature, mystere, ville, machine, combat):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "brut.wav"
            audio = compose()
            sf.write(str(wav), audio, RATE)
            out = OUT_DIR / f"{compose.__name__}.ogg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "libopus", "-b:a", "96k", str(out)], check=True)
        jump = float(np.abs(audio[0] - audio[-1]).max())
        print(f"{out.name:14} {len(audio) / RATE:5.1f} s  {out.stat().st_size // 1024:5} Ko  crête {np.abs(audio).max():.2f}  raccord {jump:.3f}")


if __name__ == "__main__":
    main()
