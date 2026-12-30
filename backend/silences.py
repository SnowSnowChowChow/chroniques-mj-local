"""Les blancs que le modèle de voix laisse dans une réplique, retirés au fil du son. Les mots ne sont jamais touchés."""
from __future__ import annotations

import numpy as np

LONGEST = 80  # centièmes de seconde : au-delà, ce n'est plus une pause mais un raté du modèle (jusqu'à 7 s entendues)
LEAD = 8  # gardés avant le premier mot : le modèle en laisse parfois 160


class Silences:
    """Retire le blanc du début et plafonne les trous du milieu. Un objet par réplique, un appel par paquet de son."""

    def __init__(self, sr: int = 24000) -> None:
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
            self.quiet = self.quiet + 1 if level < max(0.003, self.loud * 0.03) else 0
            if self.quiet <= LONGEST:
                out.append(frame)
        if last and len(self.rest):
            out.append(self.rest)
            self.rest = self.rest[:0]
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
