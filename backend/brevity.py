"""Longueur du récit. Une action simple mérite une ou deux phrases ; une arrivée ou une fin, un peu plus.

La consigne seule ne suffit pas : le modèle l'oublie. Les phrases en trop sont retirées entières, jamais coupées.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from . import blows, combat_intent

_LOOK = re.compile(r"\b(?:regard|observ|inspect|fouill|explor|examin|cherch|décri|écout)\w*", re.IGNORECASE)
_READ = re.compile(r"\b(?:lis|lire|lit|lisons|feuillet\w*|déchiffr\w*|ouvr\w*\s+(?:le|la|ce|cette)\s+(?:livre|lettre|carnet|journal|grimoire))\b", re.IGNORECASE)
_TELL = re.compile(r"\b(?:racont|expliqu|interrog|révèl|révél|détaill|questionn)\w*|\bpourquoi\b|\bcomment\s+(?:ça|se|as|avez|est)|"
                   r"\bqui\s+(?:es|êtes|est)\b|\bqu['’]est[- ]ce\b|\bdis(?:-|\s)(?:moi|nous)\b|\btout(?:e)?\s+(?:ce\s+que|l['’]histoire)", re.IGNORECASE)
_BIG = ("🏆", "☠️ DÉFAITE", "🩶", "🏳️")


@dataclass
class Budget:
    """Phrases et mots permis pour le récit et pour les paroles des PNJ."""

    sentences: int = 2
    words: int = 40
    npc_sentences: int = 3
    npc_words: int = 45
    why: str = ""
    fight: bool = False  # Un échange de coups : l'action, son résultat, et on passe au joueur suivant.
    free: bool = False  # Rien n'impose la longueur : le MJ choisit un format, le jeu en fixe la taille.
    _used: dict[str, list[int]] = field(default_factory=lambda: {"narrator": [0, 0], "npc": [0, 0]})
    _closed: set[str] = field(default_factory=set)

    def allow(self, who: str, sentence: str) -> bool:
        """Vrai si la phrase entre dans le budget. La première passe toujours ; après un refus, la voix se tait."""
        if who in self._closed:
            return False
        count = len(re.findall(r"\w+(?:['’-]\w+)*", sentence))
        used = self._used[who]
        most, words = (self.sentences, self.words) if who == "narrator" else (self.npc_sentences, self.npc_words)
        if not most:
            return False
        # Un PNJ finit son idée : une phrase de plus si elle tient dans ses mots (« Compliments et vin. » seul ne veut rien dire).
        most += who == "npc" and not self.fight and words >= 20
        if used[0] and (used[0] >= most or used[1] + count > words):
            self._closed.add(who)
            return False
        used[0], used[1] = used[0] + 1, used[1] + count
        return True

    @property
    def empty(self) -> bool:
        """Rien n'a encore été dit dans ce tour."""
        return not any(u[0] for u in self._used.values())

    def choose(self, name: str) -> None:
        """Format annoncé par le MJ. Ignoré quand la situation impose déjà le sien."""
        size = next((v for k, v in FORMATS.items() if k[:5] == _plain(name)[:5]), None)
        if self.free and size:
            self.sentences, self.words, self.npc_sentences, self.npc_words = size

    def order(self) -> str:
        if self.fight:
            size = "UNE seule phrase courte" if self.sentences <= 2 and not self.why else f"{self.sentences} phrases courtes au maximum ({self.why})"
            voices = ("Celui à qui le joueur parle répond en quelques mots, personne d'autre ne parle" if self.npc_sentences > 1 else
                      "Une seule réplique de six mots au plus, si elle compte" if self.npc_sentences else
                      "PERSONNE NE PARLE : n'écris aucun [PNJ], ni menace, ni moquerie")
            return (f"LONGUEUR : combat rapide. {size}, {self.words - 4} mots au plus : qui frappe, et ce que le coup produit, riposte comprise. "
                    f"Ce qui dépasse est supprimé. {voices}. Ni décor, ni bruit au loin, ni témoins, ni gestes sans effet, "
                    "ni ce que la cible fait après le coup. N'annonce pas à qui de jouer, le jeu le dit.")
        if self.free:
            room = ("choisis d'abord le format et écris-le seul sur la première ligne, par exemple [FORMAT: expéditif]. "
                    + " ; ".join(f"{k} = {_HELP[k]}, récit de {v[0]} phrases et {v[1]} mots au plus" for k, v in FORMATS.items())
                    + ". Dans le doute, prends le plus court")
        elif self.why:
            room = f"il y a de la matière ({self.why}) : développe avec des détails précis, jusqu'à {self.sentences} phrases et {self.words} mots"
        else:
            room = f"une phrase suffit, {self.sentences} au maximum et {self.words} mots"
        return (f"LONGUEUR : {room}. Ce qui dépasse est supprimé. "
                "Entre tout de suite dans le vif : la première phrase donne le résultat, ou la parole du PNJ si on lui parle. "
                "Pas de phrase d'introduction, ne raconte pas que le héros parle, s'avance ou pose sa question : le joueur vient de le dire. "
                "Chaque phrase apporte un fait nouveau et utile, sinon arrête-toi. "
                "Ne redécris ni un lieu déjà connu, ni les corps, ni l'ambiance, ni les témoins un par un.")


# phrases du récit, mots du récit, phrases des PNJ, mots des PNJ
FORMATS = {"expeditif": (2, 32, 1, 20), "dialogue": (1, 25, 5, 85), "normal": (4, 65, 3, 45), "grande scene": (8, 150, 3, 60)}
_HELP = {"expeditif": "geste simple", "dialogue": "un PNJ répond", "normal": "action avec des conséquences",
         "grande scene": "moment rare et marquant, tableau plein de détails"}
_RE_FORMAT = re.compile(r"^\s*\[\s*FORMAT\s*:\s*([^\]\n]+)\]\s*", re.IGNORECASE)


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", (text or "").strip().casefold()).encode("ascii", "ignore").decode("ascii")


async def formatted(tokens: AsyncIterator[str], budget: Budget) -> AsyncIterator[str]:
    """Retire la ligne [FORMAT: …] et toute réflexion échappée, avant que quoi que ce soit ne soit lu ou affiché."""
    held, started, hidden = "", False, False
    async for token in tokens:
        held += token
        while held:
            if hidden:
                end = held.find("</think>")
                if end < 0:
                    held = held[-8:]
                    break
                held, hidden = held[end + 8:], False
                continue
            begin = held.find("<think>")
            if begin >= 0:
                ready, held, hidden = held[:begin], held[begin + 7:], True
            else:
                cut = held.rfind("<")
                keep = cut if cut >= 0 and "<think>".startswith(held[cut:]) else len(held)
                ready, held = held[:keep], held[keep:]
            if not started:
                ready = ready.lstrip()
                if ready.startswith("[") and "]" not in ready and len(ready) < 60:
                    held = ready + held
                    if not hidden:
                        break
                    ready = ""
                found = _RE_FORMAT.match(ready)
                if found:
                    budget.choose(found[1])
                    ready = ready[found.end():]
                started = bool(ready)
            if ready:
                yield ready
            if not hidden:
                break
    if held and not hidden:
        yield held


_TINY = re.compile(r"\s+(?:de|d['’]|sur)\s*(?:un|une|deux|trois|quatre|cinq|dix|quelques|\d+)\s+(?:cm|mm|centimètres?|millimètres?)\b", re.IGNORECASE)
_STEP = re.compile(r"(\b(?:recul|avanc|rapproch|approch)\w*)\s+d['’]un\s+(?:demi-)?pas(?=\s*[,.;:!?—]|\s+(?:et|vers|en|pour|comme|sans|dans|sur|derrière)\b)", re.IGNORECASE)


def tidy(sentence: str) -> str:
    """« Sa lance baisse de deux centimètres », « il recule d'un pas » : mesures creuses que Qwen colle partout."""
    return _STEP.sub(r"\1", _TINY.sub("", sentence))


_IDLE = (r"(?:prononc|l[âa]ch|crach|di[st]\b|demand|r[ée]p[èe]t|articul|interrog|interpell|murmur|cri|hurl|parl|proclam|fix|regard|d[ée]visag|inspir|hauss)\w*|"
         r"pos\w*\s+(?:la|sa)\s+question|lanc\w*\s+(?:la|sa|ses|une)\s+(?:phrase|question|mots|paroles)|"
         r"se\s+(?:tourn|retourn|pench|redress|racl)\w*|s['’](?:avanc|approch|[ée]cart)\w*|l[èe]v\w*\s+(?:la|les|un|le)\s+(?:t[êe]te|yeux|menton|doigt|main)")


def idle_opening(sentence: str, heroes: list[str]) -> bool:
    """« Gontrand s'avance et pose sa question » : le joueur vient de le dire, la phrase n'apporte rien."""
    names = "|".join(re.escape(n.split()[0]) for n in heroes if n.split())
    return bool(names) and bool(re.match(rf"(?:{names})\b(?:\s+[A-ZÉ]\w+)?\s+(?:{_IDLE})", sentence, re.IGNORECASE))


def refrains(texts: list[str], known: set[str]) -> list[str]:
    """Groupes de trois mots revenus dans plusieurs messages récents : ce sont des tics, à ne pas reprendre."""
    seen: dict[str, int] = {}
    for text in texts:
        words = re.findall(r"[\wÀ-ÿ]+", text.casefold())
        for group in {tuple(words[i:i + 3]) for i in range(len(words) - 2)}:
            if sum(len(w) >= 5 and w not in known for w in group) >= 2:
                seen[" ".join(group)] = seen.get(" ".join(group), 0) + 1
    return [g for g, n in sorted(seen.items(), key=lambda kv: -kv[1]) if n >= 2][:5]


_SAY = re.compile(r"[?«]|\b(?:dis|dit|cri\w*|hurl\w*|parl\w*|demand\w*|propos\w*|ordonn\w*|supplie\w*|rends?-toi|rendez-vous|salu\w*|appell\w*|promet\w*)\b", re.I)
_KEY = re.compile(r"(?<!ÉCHEC )CRITIQUE !|VAINCU|INCONSCIENT|Jets d'initiative|entre dans le combat")


def _clash(facts: list[str], hits: int, *, busy: bool, events: bool, talking: bool) -> Budget:
    """Un échange de coups tient en une phrase. Un moment fort en prend deux, la fin du combat trois."""
    sentences, words, why = 2, 24, ""  # Deux phrases minuscules valent une phrase.
    if any(f.startswith(_BIG) for f in facts):
        sentences, words, why = 3, 48, "fin d'un combat ou reddition"
    elif events:
        sentences, words, why = 2, 36, "une phrase pour l'action, une pour l'événement"
    elif any(_KEY.search(f) for f in facts):
        sentences, words, why = 2, 36, "un moment fort"
    elif hits > 2 or busy:
        sentences, words, why = 2, 36, "plusieurs actions à résoudre"
    # Un ennemi ne parle que si on lui parle ; l'ouverture et la fin du combat laissent un cri.
    cry = events or why.startswith("fin") or any("Jets d'initiative" in f for f in facts)
    said = (2, 24) if talking else (1, 12) if cry else (0, 0)
    return Budget(sentences, words, *said, why=why, fight=True)


def plan(text: str, facts: list[str], *, fighting: bool = False, events: bool = False, arriving: bool = False,
         discovering: bool = False, choices: int = 0, level: int = 0, trivial: bool = False, talking: bool = False) -> Budget:
    """Place accordée au tour : une phrase pour un geste banal, un vrai récit quand il se passe beaucoup de choses."""
    said, why, room = text or "", [], 0
    hits, parts = len(blows.read(facts)), len(combat_intent.affirmed_clauses(said))
    if (fighting or hits) and not (discovering or arriving or choices):
        return _clash(facts, hits, busy=parts >= 3 or bool(_READ.search(said) or _LOOK.search(said)), events=events,
                      talking=talking or bool(_SAY.search(said)))
    if any(f.startswith(_BIG) for f in facts):
        why, room = ["fin d'un combat ou grand tournant"], 3
    if discovering:
        why, room = [*why, "un lieu découvert pour la première fois"], room + 4
    elif arriving or combat_intent.moves(said):
        room += 1
    if choices:
        why, room = [*why, "plusieurs passages à montrer"], room + max(2, choices)
    if _READ.search(said):
        why, room = [*why, "un texte à révéler"], room + 3
    elif _LOOK.search(said):
        why, room = [*why, "quelque chose à découvrir"], room + 2
    if events:
        why, room = [*why, "un événement en plus de l'action"], room + 2
    if level >= 3:
        why, room = [*why, "un acte grave et ses conséquences"], room + 2
    if hits > 2:
        why, room = [*why, "plusieurs coups à raconter"], room + min(3, hits - 2)
    if parts >= 3:
        why, room = [*why, "plusieurs actions à résoudre"], room + 1
    sentences = min(8, 2 + room)
    # Le récit d'un combat reste nerveux : ses phrases sont plus courtes.
    budget = Budget(sentences, min(150, 40 + 19 * room) if not (fighting or hits) else min(110, 38 + 16 * room), why=", ".join(why))
    if fighting or hits:
        budget.npc_sentences, budget.npc_words = 2, 24
    elif _TELL.search(said):
        budget.npc_sentences, budget.npc_words = 5, 90
    if trivial and not (why or facts or fighting or arriving):
        return Budget(2, 20, 1, 14, "")  # « Je finis mon verre » : deux phrases courtes, et on rend la main.
    budget.free = not (why or fighting or hits or arriving)
    return budget
