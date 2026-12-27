"""Longueur du récit. Une action simple mérite une ou deux phrases ; une arrivée ou une fin, un peu plus.

La consigne seule ne suffit pas : le modèle l'oublie. Les phrases en trop sont retirées entières, jamais coupées.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import blows, combat_intent

_LOOK = re.compile(r"\b(?:regard|observ|inspect|fouill|explor|examin|cherch|lis\b|lire|décri|écout|racont)\w*", re.IGNORECASE)
_BIG = ("🏆", "☠️ DÉFAITE", "🩶", "🏳️")


@dataclass
class Budget:
    """Phrases et mots permis pour le récit et pour les paroles des PNJ."""

    sentences: int = 2
    words: int = 40
    npc_sentences: int = 3
    npc_words: int = 45
    _used: dict[str, list[int]] = field(default_factory=lambda: {"narrator": [0, 0], "npc": [0, 0]})
    _closed: set[str] = field(default_factory=set)

    def allow(self, who: str, sentence: str) -> bool:
        """Vrai si la phrase entre dans le budget. La première passe toujours ; après un refus, la voix se tait."""
        if who in self._closed:
            return False
        count = len(re.findall(r"\w+(?:['’-]\w+)*", sentence))
        used = self._used[who]
        most, words = (self.sentences, self.words) if who == "narrator" else (self.npc_sentences, self.npc_words)
        if used[0] and (used[0] >= most or used[1] + count > words):
            self._closed.add(who)
            return False
        used[0], used[1] = used[0] + 1, used[1] + count
        return True

    def order(self) -> str:
        return (f"LONGUEUR : récit de {self.sentences} phrases et {self.words} mots AU MAXIMUM, tout ce qui dépasse est supprimé. "
                "Commence par le résultat de l'action. Un PNJ ne parle que s'il a quelque chose à dire, en une ou deux phrases. "
                "Ne redécris ni le lieu, ni les corps, ni l'ambiance, ni les témoins un par un.")


def plan(text: str, facts: list[str], *, fighting: bool = False, events: bool = False,
         arriving: bool = False) -> Budget:
    """Budget du tour, d'après l'action et ce que le moteur vient de décider."""
    if any(f.startswith(_BIG) for f in facts):
        return Budget(4, 75)
    hits = len(blows.read(facts))
    if fighting or hits:
        n = min(4, max(2, hits))
        budget = Budget(n, min(75, 20 + 18 * n), 2, 24)
    elif arriving or combat_intent.moves(text):
        budget = Budget(4, 70)
    elif _LOOK.search(text or ""):
        budget = Budget(3, 55)
    else:
        budget = Budget()
    if events:
        budget.sentences, budget.words = budget.sentences + 1, budget.words + 20
    return budget
