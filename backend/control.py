"""Contrôle de chaque phrase avant que les joueurs ne la voient.

Le jeu connaît le résultat : ce qui a pris feu, cédé, été volé, trouvé ou manqué. Une phrase qui dit le contraire n'est pas
publiée ; le MJ reprend une seule fois, avec la raison. Une phrase douteuse mais pas clairement fausse passe.
"""
from __future__ import annotations

import re
from typing import Any

_NOT = re.compile(r"\b(?:ne|n['’]\w+|sans|jamais|ni|pas)\b|\bn['’]", re.I)
_MAYBE = re.compile(r"\b(?:si|pourrai\w*|faudrai\w*|risqu\w*|avant\s+(?:de|que)|comme\s+si|presque|faillit|faill\w*)\b|\?", re.I)

_FIRE_OUT = re.compile(
    r"\b(?:feu|flammes?|incendie|torche|bois|poutres?|rideaux?|paille|murs?)\b[^.!?]{0,60}\b(?:ne\s+pren\w+\s+(?:pas|rien)|n['’]accroch\w+\s+pas|refus\w+\s+de|"
    r"s['’][ée]tei\w+|meur\w+|[ée]touff\w+|mourir|trop\s+humides?|sans\s+(?:prendre|br[ûu]ler))|\b(?:[ée]tein\w*|[ée]touff\w*|[ée]cras\w*)\s+(?:le\s+feu|les?\s+flammes?|la\s+flamme|la\s+torche)",
    re.I)
_FAILS = re.compile(r"\b(?:[ée]chou\w+|en\s+vain|sans\s+succ[èe]s|n['’]y\s+(?:arriv|parvien)\w+\s+pas|rat(?:e|ent)\s+(?:son|sa|le|la)|n['’]obtien\w+\s+rien)\b", re.I)
_LOCK_HOLDS = re.compile(r"\b(?:serrure|porte|coffre\w*|tiroir|cadenas|verrou|grille|trappe|elle|il)\b[^.!?]{0,40}\b(?:r[ée]siste\w*|ne\s+(?:c[èe]de|bouge|s['’]ouvre|bronche)\w*\s+pas|"
                         r"reste\s+(?:close|clos|ferm[ée]e?|bloqu[ée]e?)|tient\s+bon)", re.I)
_LOCK_GIVES = re.compile(r"\b(?:serrure|porte|coffre\w*|tiroir|cadenas|verrou|grille|trappe|p[êe]ne|m[ée]canisme)\b[^.!?]{0,40}\b(?:c[èe]de|s['’]ouvre|saute|pivote|claque\s+et\s+s['’]ouvre)\b", re.I)
_CAUGHT = re.compile(r"\b(?:repren\w+|r[ée]cup[èe]r\w+|arrach\w+|rattrap\w+)\b[^.!?]{0,40}\b(?:bourse|bien|affaires?|objet|chapeau|pi[èe]ces?|dû)\b|\brend\b[^.!?]{0,20}\b(?:bourse|chapeau|objet)", re.I)
_TOOK = re.compile(r"\b(?:gliss\w+|empoch\w+|gard\w+|fourr\w+|dispara[îi]\w*)\b[^.!?]{0,40}\b(?:sa\s+poche|son\s+sac|sa\s+besace|sa\s+manche|sous\s+(?:son|sa)\s+\w+)\b", re.I)
_FINDS = re.compile(r"\b(?:trouv\w+|d[ée]couvr\w+|d[ée]nich\w+|met\w*\s+la\s+main\s+sur|rep[èe]r\w+|tombe\s+sur)\b", re.I)
_FINDS_NOT = re.compile(r"\bne\s+(?:trouv|d[ée]couvr|rep[èe]r|voi|d[ée]niche)\w*\s+(?:rien|aucun\w*)|\brien\s+(?:d['’]utile|de\s+plus|d['’]int[ée]ressant|[àa]\s+trouver)", re.I)
_KEEPS_DRY = re.compile(r"\b(?:retien\w*|rattrap\w*|emp[êe]ch\w*|tir\w*\s+en\s+arri[èe]re|s['’]arr[êe]te\s+au\s+bord)\b", re.I)

# Un fait du jeu, ce que le récit ne peut plus dire, et la vérité à rappeler.
_RULES: tuple[tuple[re.Pattern[str], tuple[re.Pattern[str], ...], str], ...] = (
    (re.compile(r"^🔥 Le feu (?:prend vraiment|gagne)"), (_FIRE_OUT,), "le feu a pris et il brûle encore"),
    (re.compile(r"^🔓 Ouvert pour de bon"), (_LOCK_HOLDS, _FAILS), "c'est ouvert"),
    (re.compile(r"^🔒 Rien ne cède"), (_LOCK_GIVES,), "c'est toujours fermé"),
    (re.compile(r"^(?:🪙|🎒) .+ vole "), (_CAUGHT, _FAILS), "le vol a réussi et l'objet reste au voleur"),
    (re.compile(r"^👀 Pris sur le fait"), (_TOOK,), "le vol a raté, il n'a rien pris"),
    (re.compile(r"^🔎 Indice découvert"), (_FINDS_NOT, _FAILS), "la recherche a réussi"),
    (re.compile(r"^💧 .+ est à l'eau"), (_KEEPS_DRY,), "il a sauté et il est bien dans l'eau"),
    (re.compile(r"^🧗 .+ passe"), (_FAILS,), "il est passé"),
)


_CROWD = re.compile(r"\b(?:les\s+(?:autres\s+)?(?:clients?|habitu[ée]s|buveurs|convives|badauds|villageois)|toute\s+la\s+salle|la\s+salle\s+(?:enti[èe]re|se)|"
                    r"l['’]assembl[ée]e|la\s+foule|autour\s+des\s+tables)\b", re.I)


class Gate:
    """Une seule reprise par réponse : au-delà, la phrase fausse est simplement retirée."""

    def __init__(self, facts: list[str], ears: Any = None) -> None:
        self.rules = [(bad, truth) for sign, bad, truth in _RULES if any(sign.search(f) for f in facts)]
        self.empty_search = any(f.startswith("🔍 Rien trouvé") for f in facts) and not any(f.startswith("🔎") for f in facts)
        self.ears = ears
        self.wrong: tuple[str, str] | None = None
        self.used = False
        self.told = ""
        self.private = False  # Le groupe est à l'écart : la salle qu'il a quittée n'assiste à rien.

    def fault(self, sentence: str, npc_id: str = "") -> str:
        """Pourquoi cette phrase est fausse, ou ''."""
        if npc_id:
            return self.ears.leak(npc_id, sentence) if self.ears else ""
        if _MAYBE.search(sentence):
            return ""
        if self.private and _CROWD.search(sentence):
            return "le groupe est à l'écart, personne d'autre ne voit ni n'entend la scène"
        for patterns, truth in self.rules:
            if any(p.search(sentence) for p in patterns):
                return truth
        if self.empty_search and _FINDS.search(sentence) and not _NOT.search(sentence):
            return "la recherche a échoué, il n'a rien trouvé"
        return ""

    def repeats(self, sentence: str) -> bool:
        """Après une reprise, le MJ redit parfois ce que la table a déjà entendu."""
        words = " ".join(re.findall(r"\w+", sentence.casefold()))
        return bool(self.told and words) and words in self.told

    def refuse(self, sentence: str, why: str) -> None:
        """La phrase ne sort pas. La première fois, le MJ reprend."""
        if not self.used and self.wrong is None:
            self.wrong = (sentence, why)

    def again(self, told: str) -> str:
        """Consigne de reprise, ou '' s'il n'y a rien à corriger."""
        if not self.wrong:
            return ""
        (sentence, why), self.wrong, self.used = self.wrong, None, True
        self.told = " ".join(re.findall(r"\w+", told.casefold()))
        return (f"\n⛔ À CORRIGER : tu allais écrire « {sentence[:200]} ». C'est FAUX : {why}. "
                + (f"Les joueurs ont déjà entendu : « {told[-500:]} ». Continue juste après, sans le répéter. " if told else "Recommence. ")
                + "Respecte exactement le résultat du jeu, puis termine par [STATE], [MEMORY], [SUGGESTIONS].")
