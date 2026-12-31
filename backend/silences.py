"""Une réplique dite en entier, sans blancs parasites. Les mots ne sont jamais touchés."""
from __future__ import annotations

import re

import numpy as np

LONGEST = 80  # centièmes de seconde : au-delà, ce n'est plus une pause mais un raté du modèle (jusqu'à 7 s entendues)
LEAD = 8  # gardés avant le premier mot : le modèle en laisse parfois 160

LONGEST_PART = 220  # caractères dits d'un seul souffle : au-delà, le modèle de voix se fatigue et sa limite de durée approche
BREATH = 0.25  # secondes entre deux morceaux


def room_for(part: str) -> int:
    """Durée permise au modèle, en jetons de 0,08 s. Jamais plafonnée : une voix lente (7 caractères par seconde) finit sa phrase."""
    return max(84, int(len(part) * 1.8) + 64)


def spoken_parts(text: str, longest: int = LONGEST_PART) -> list[str]:
    """La réplique entière en morceaux, coupée aux fins de phrase, sinon aux virgules, sinon entre deux mots."""
    parts: list[str] = []
    rest = text.strip()
    while len(rest) > longest:
        head = rest[:longest + 1]
        ends = next((e for e in ([m.end() for m in re.finditer(mark, head) if m.end() >= longest // 4]
                                 for mark in (r"[.!?…]+[»\"]?\s", r"[,;:]\s", r"\s")) if e), [longest])
        parts.append(rest[:ends[-1]].strip())
        rest = rest[ends[-1]:].strip()
    return [*parts, rest] if rest else parts


class Silences:
    """Retire le blanc du début et plafonne les trous du milieu. Un objet par réplique, un appel par paquet de son.

    `long` : durée visée des vraies pauses ; `short` : silence ajouté aux petites, en secondes. Une bouche fermée n'est pas une pause.
    """

    def __init__(self, sr: int = 24000, long: float = 0.0, short: float = 0.0) -> None:
        self.long, self.short = long, short
        self.step = sr // 100
        self.rest = np.zeros(0, dtype=np.float32)
        self.lead: list[np.ndarray] | None = []  # avant le premier mot
        self.loud = 0.0  # niveau le plus fort entendu jusqu'ici
        self.quiet = 0  # centièmes de seconde de silence en cours

    def __call__(self, chunk: np.ndarray, last: bool = False) -> np.ndarray:
        data = np.concatenate([self.rest, np.asarray(chunk, dtype=np.float32).reshape(-1)])
        whole = len(data) // self.step * self.step
        self.rest = data[whole:]
        out: list[np.ndarray] = []
        for frame in data[:whole].reshape(-1, self.step):
            level = float(np.sqrt(np.mean(frame * frame)))
            self.loud = max(self.loud, level)
            if self.lead is not None:
                self.lead = [*self.lead, frame][-LEAD - 1:]
                if self.loud > 0.01:
                    out, self.lead = self.lead, None
                continue
            if level < max(0.003, self.loud * 0.03):
                self.quiet += 1
                if self.quiet <= LONGEST:
                    out.append(frame)
                continue
            heard, self.quiet = self.quiet / 100, 0
            more = max(0.0, self.long - heard) if heard >= 0.24 else self.short if heard >= 0.12 else 0.0
            if more:
                out.append(np.zeros(int(more * 100) * self.step, dtype=np.float32))
            out.append(frame)
        if last and len(self.rest):
            out.append(self.rest)
            self.rest = self.rest[:0]
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
