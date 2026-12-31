"""EN COULISSES : les mots du jeu adressés au MJ ne doivent jamais être lus à la table, et chacun garde son genre."""
from __future__ import annotations

import re
from typing import Any

from .voice_bank import voice_bank

_LABEL = r"(?:NARRATEUR|MJ|TRAJET|D[ÉE]PLACEMENT|PASSAGES?|CADRE|CONSIGNE|LIEU|FERM[ÉE]|FAITS?|MAGIE|COMBAT|R[ÉE]USSITE|[ÉE]CHEC|STATE|MEMORY|SUGGESTIONS?)"
_HEAD = re.compile(rf"^\W*(?:{_LABEL}\b(?:\s*[:.|—-]+)?\s*)+")
_CAPITALS = re.compile(r"\W*[A-ZÀ-ÖØ-Þ]{5,}(?:[\s'’]+[A-ZÀ-ÖØ-Þ]+)*\s*[:.]?\s*")  # « DÉPART » : un titre, personne ne parle ainsi.
_TALK = re.compile(
    r"\bce\s+tour(?:-ci)?\b(?!\s+(?:de|du|d['’]))|\bjets?\s+d['’]initiative\b|\bpas\s+(?:encore\s+)?une\s+option\b|"
    r"\bla\s+vraie\s+raison\s+tient\b|\bmove_to\w*|\b(?:PNJ|PJ)\b", re.I)
_FOR_GOOD = re.compile(
    r"\b(?:toit|[ée]chelle|escalier|porte|passage|trappe|acc[èe]s|entr[ée]e|tunnel|issue|sortie)\b[^.!?]{0,40}\b(?:mur[ée]e?s?|condamn[ée]e?s?)\b|"
    r"\b(?:scelle|mure|condamne)\b[^.!?]{0,40}\b(?:toit|[ée]chelle|escalier|porte|passage|trappe|acc[èe]s|entr[ée]e|tunnel|issue|sortie)\b", re.I)
_STAYS = re.compile(r"\b(?:le\s+groupe|les\s+h[ée]ros|vous)\s+(?:reste\w*\s+(?:sur|dans|devant|[àa]|au|ici|l[àa])|ne\s+boug\w+\s+pas|n['’](?:a|ont|avez)\s+pas\s+boug[ée])", re.I)
_SHE = re.compile(r"\b(?:femme|fille|fillette|dame|vieille|patronne|gamine|m[èe]re|s[œo]e?ur)\b", re.I)
_HE = re.compile(r"\b(?:homme|gar[çc]on|gamin|vieux|vieillard|colosse|costaud|barbu|moustachu|p[èe]re|fr[èe]re)\b", re.I)


def clean(sentence: str) -> str:
    """« NARRATEUR Toupie enfonce l'aiguille » : l'étiquette s'en va, la phrase reste. Une étiquette seule disparaît."""
    if _CAPITALS.fullmatch(sentence):
        return ""
    rest = _HEAD.sub("", sentence)
    return sentence if rest == sentence else rest[:1].upper() + rest[1:]


def leak(sentence: str) -> str:
    """Pourquoi cette phrase parle du jeu et non de l'histoire, ou ''."""
    return "ce sont les mots du jeu, pas ceux de l'histoire" if _TALK.search(sentence) else ""


def forever(sentence: str) -> bool:
    """Un lieu fermé pour l'instant n'est pas muré : le groupe y passera plus tard."""
    return bool(_FOR_GOOD.search(sentence))


def stays(sentence: str) -> bool:
    return bool(_STAYS.search(sentence))


def by_role(sentence: str, role: str) -> bool:
    """« Le capitaine reste contre le mur » dans la bouche du capitaine : c'est le récit qui parle de lui."""
    first = next(iter(re.findall(r"[^\W\d_]{4,}", role or "")), "")
    return bool(first) and bool(re.match(rf"\W*(?:le|la|l['’])\s*{re.escape(first)}\b", sentence, re.I))


def hero(player: dict[str, Any]) -> str:
    """« , femme » ou « , homme » pour la fiche lue par le MJ ; rien si le joueur ne l'a pas dit."""
    told = str(player.get("gender") or "").strip().casefold()[:1]
    return {"f": ", femme : elle", "h": ", homme : il", "m": ", homme : il"}.get(told, "")


def npc(person: dict[str, Any]) -> str:
    """Le genre écrit dans son apparence, sinon celui de sa voix : c'est ce que la table voit et entend."""
    look = str(person.get("public_look") or "").split(",")[0]
    she, he = _SHE.search(look), _HE.search(look)
    if bool(she) != bool(he):
        return "femme : elle" if she else "homme : il"
    voice = voice_bank._entries.get(person.get("voice_speaker") or "") or {}
    return {"F": "femme : elle", "M": "homme : il"}.get(str(voice.get("gender") or "")[:1].upper(), "")
