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
    (r"esprit|fantome|spectre|revenant", "lentement, phrases très courtes, elle cherche ses souvenirs, mais ce qu'elle dit est clair",
     ("« J'ai froid. Il y avait… une porte. Oui. Une porte. »", "« Je ne sais plus mon nom. »")),
    (r"gobelins?|gobeline|orques?|orcs?|trolls?|ogres?|kobold", "mal et peu : trois ou quatre mots à la fois, direct, gourmand ou vantard",
     ("« Toi donner manger. Moi parler. »", "« Moi grand chef ! Presque. »")),
    (r"enfant|gamine?|adolescente?|apprentie?|livreur|page\b|jeune (?:recrue|garcon|fille)",
     "vite et familièrement, un peu vantard, saute du coq à l'âne, « j'vous jure »",
     ("« J'vous jure, j'l'ai vu ! Enfin, presque vu. »", "« Moi aussi j'peux porter une épée, hein. »")),
    (r"serveu\w+|servante|serviteur|domestique|valet|bonne\b",
     "vite, simplement et poliment, de choses concrètes : les clients, les tables, les chambres, ce qu'on lui a demandé de faire",
     ("« Tout de suite. La table du fond, ça vous va ? »", "« Je vous dis ça vite, la patronne regarde. »")),
    (r"aubergiste|tavernier|taverniere|tenanci\w+|cuisini\w+", "franchement et familièrement, sans détour, comme à des habitués du comptoir",
     ("« Ah ben t'as soif, toi. Assieds-toi, va. »", "« Moi je sers, je pose pas de questions. Mais bon, j'ai des yeux. »")),
    (r"marins?|pecheu\w+|matelot|pirate|batelier|poissonni\w+", "fort et rudement, avale les « ne », jure un peu, raconte ce qu'il a vu dans l'ordre",
     ("« J'ai rien vu, moi. Y avait d'la mer, point. »", "« Bon sang, écoute donc ! D'abord on accoste, après y a eu l'bruit. »")),
    (r"mendiante?|vagabond\w*|clochard\w*", "tout bas, phrases hachées, mots pauvres, il pense d'abord à manger et à dormir",
     ("« J'ai faim, moi… On m'a rien dit. »", "« Une pièce ? Pour la soupe. Merci. Merci bien. »")),
    (r"docker|paysan\w*|fermi\w+|berger\w*|ouvri\w+|mineur|bucheron\w*|forgeron\w*|artisan\w*|charretier|villageoi\w+",
     "peu et lentement, mots simples, oublie les « ne », ne parle que de ce qu'il connaît",
     ("« Ouais. J'charge des caisses. C'est tout. »", "« J'sais pas. Demandez au chef. »")),
    (r"capitaine|sergent|gardes?|soldats?|milice|mercenaire|guerri\w+|chef", "sec et court, comme on donne un ordre, vouvoie, veut des faits",
     ("« Vos noms. Tout de suite. »", "« Des faits. Pas des histoires. »")),
    (r"marchande?|negociante?|courtier|boutiqui\w+|commercante?|vendeu\w+", "aimablement, ramène tout au prix, donne des chiffres",
     ("« Pour vous, trois pièces. Et c'est un prix d'ami. »", "« Ça dépend. Vous achetez, ou vous regardez ? »")),
    (r"pretre|pretresse|moine|soeur|clerc|abbe|abbesse", "calmement et simplement, avec douceur, sans jamais prêcher",
     ("« Asseyez-vous un moment. Vous avez mangé ? »", "« Je ne juge pas. Je vous demande juste la vérité. »")),
    (r"soignante?|guerisseu\w+|infirmi\w+|sage-femme", "doucement et concrètement, comme à un malade : ce qui fait mal, ce qu'il faut faire",
     ("« Montrez-moi ça. Ça brûle quand j'appuie ? »", "« De l'eau, du repos, et on ne force pas. »")),
    (r"nobles?|seigneur|dame|baron\w*|comte\w*|roi|reine|prince\w*|bourgmestre|maire", "avec politesse et hauteur, vouvoie, phrases bien construites",
     ("« Je vous prie de baisser la voix. »", "« Il me serait agréable que cette affaire soit réglée avant demain. »")),
    (r"erudite?|savante?|mages?|magicien\w*|apothicaire|chirurgien\w*|medecin|bibliothecaire|archiviste|alchimiste|notaire",
     "avec précision, emploie le mot exact puis l'explique simplement",
     ("« C'est une ligature, c'est-à-dire un fil qui serre la veine. »", "« À peu près quarante ans, je dirais. Pas davantage. »")),
)
_ELSE = "comme n'importe qui dans la rue, avec des mots simples"
_ELSE_LINES = ("« Ben, je sais pas trop. »", "« Si vous le dites. Moi, j'ai du travail. »")


def _flat(text: str) -> str:
    return unicodedata.normalize("NFKD", (text or "").replace("œ", "oe")).encode("ascii", "ignore").decode("ascii").casefold()


def _match(npc: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    role = _flat(npc.get("role") or "")
    # Le premier métier cité est le sien ; la suite dit souvent d'où il vient ou qui il sert.
    for text in (role.split(",")[0], role):
        hits = [(m.start(), how, lines) for words, how, lines in _MANNERS if (m := re.search(rf"\b(?:{words})\b", text))]
        if hits:
            return hits[0][1:] if text == role else min(hits, key=lambda h: h[0])[1:]
    return _ELSE, _ELSE_LINES


def of(npc: dict[str, Any]) -> str:
    """« vite et familièrement, … » : la ligne « Parle » de ce personnage."""
    own = re.search(r"\bparle\s*:\s*([^.»]+)", npc.get("personality") or "", re.I)
    return own[1].strip() if own else _match(npc)[0]


def lines(npc: dict[str, Any]) -> tuple[str, ...]:
    """Deux répliques de quelqu'un du même métier : le modèle imite mieux un exemple qu'une description."""
    return _match(npc)[1]
