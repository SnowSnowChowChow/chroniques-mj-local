"""Façon de parler de chaque PNJ, tirée de son métier et de son âge.

Sans consigne propre, le modèle donne à tous la même voix : celle d'un sage qui parle par énigmes.
« Parle : … » dans `personality` remplace la façon trouvée ici.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

PLAIN = (
    "Les PNJ sont des gens ordinaires qui parlent pour être compris : mots de tous les jours, phrases courtes et complètes. "
    "Le PNJ répond D'ABORD à la question, en nommant clairement qui, quoi, où, combien. INTERDIT : énigme, proverbe, métaphore, "
    "sentence, sous-entendu mystérieux, phrase qui ne veut rien dire hors contexte. S'il cache quelque chose, il ment simplement, "
    "change de sujet ou dit qu'il ne veut pas en parler. Deux PNJ ne parlent jamais pareil : suis la ligne « Parle »")

# Du plus précis au plus général : « jeune livreur du marché » est un gamin avant d'être un marchand.
_MANNERS = (
    (r"esprit|fantome|spectre|revenant", "lentement, phrases très courtes, elle cherche ses souvenirs, mais ce qu'elle dit est clair"),
    (r"gobelins?|gobeline|orques?|orcs?|trolls?|ogres?|kobold", "mal et peu : trois ou quatre mots à la fois, direct, gourmand ou vantard"),
    (r"enfant|gamine?|adolescente?|apprentie?|livreur|page\b|jeune (?:recrue|garcon|fille)",
     "vite et familièrement, un peu vantard, saute du coq à l'âne, « j'vous jure »"),
    (r"serveu\w+|servante|serviteur|domestique|valet|bonne\b",
     "vite, simplement et poliment, de choses concrètes : les clients, les tables, les chambres, ce qu'on lui a demandé de faire"),
    (r"aubergiste|tavernier|taverniere|tenanci\w+|cuisini\w+", "franchement et familièrement, sans détour, comme à des habitués du comptoir"),
    (r"marins?|pecheu\w+|matelot|pirate|batelier|poissonni\w+", "fort et rudement, avale les « ne », jure un peu, raconte ce qu'il a vu dans l'ordre"),
    (r"mendiante?|vagabond\w*|clochard\w*", "tout bas, phrases hachées, mots pauvres, il pense d'abord à manger et à dormir"),
    (r"docker|paysan\w*|fermi\w+|berger\w*|ouvri\w+|mineur|bucheron\w*|forgeron\w*|artisan\w*|charretier|villageoi\w+",
     "peu et lentement, mots simples, oublie les « ne », ne parle que de ce qu'il connaît"),
    (r"capitaine|sergent|gardes?|soldats?|milice|mercenaire|guerri\w+|chef", "sec et court, comme on donne un ordre, vouvoie, veut des faits"),
    (r"marchande?|negociante?|courtier|boutiqui\w+|commercante?|vendeu\w+", "aimablement, ramène tout au prix, donne des chiffres"),
    (r"pretre|pretresse|moine|soeur|clerc|abbe|abbesse", "calmement et simplement, avec douceur, sans jamais prêcher"),
    (r"soignante?|guerisseu\w+|infirmi\w+|sage-femme", "doucement et concrètement, comme à un malade : ce qui fait mal, ce qu'il faut faire"),
    (r"nobles?|seigneur|dame|baron\w*|comte\w*|roi|reine|prince\w*|bourgmestre|maire", "avec politesse et hauteur, vouvoie, phrases bien construites"),
    (r"erudite?|savante?|mages?|magicien\w*|apothicaire|chirurgien\w*|medecin|bibliothecaire|archiviste|alchimiste|notaire",
     "avec précision, emploie le mot exact puis l'explique simplement"),
)
_ELSE = "comme n'importe qui dans la rue, avec des mots simples"


def _flat(text: str) -> str:
    return unicodedata.normalize("NFKD", (text or "").replace("œ", "oe")).encode("ascii", "ignore").decode("ascii").casefold()


def of(npc: dict[str, Any]) -> str:
    """« vite et familièrement, … » : la ligne « Parle » de ce personnage."""
    own = re.search(r"\bparle\s*:\s*([^.»]+)", npc.get("personality") or "", re.I)
    if own:
        return own[1].strip()
    role = _flat(npc.get("role") or "")
    # Le premier métier cité est le sien ; la suite dit souvent d'où il vient ou qui il sert.
    for text in (role.split(",")[0], role):
        hits = [(m.start(), how) for words, how in _MANNERS if (m := re.search(rf"\b(?:{words})\b", text))]
        if hits:
            return next(how for _, how in hits) if text == role else min(hits, key=lambda h: h[0])[1]
    return _ELSE
