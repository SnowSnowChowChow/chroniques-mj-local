"""Les voix sans visage : quelqu'un au téléphone, ou une annonce dans un haut-parleur.

On l'entend, on ne le voit pas : les écrans montrent l'appareil et son nom, jamais un visage inventé.
L'identifiant de celui qui parle porte l'information (`tel_…`, `son_…`) : elle reste avec le message, même après un rechargement.
"""
from __future__ import annotations

import re
from typing import Any

PHONE, SPEAKER = "phone", "speaker"
_PREFIX = {PHONE: "tel_", SPEAKER: "son_"}

_RING = re.compile(
    r"\bau\s+t[ée]l[ée]phone\b|\bpar\s+t[ée]l[ée]phone\b|\bt[ée]l[ée]phones?\b[^.!?]{0,50}\b(?:sonn\w*|vibr\w*|gr[ée]sill\w*)|\b(?:sonn|vibr)\w*[^.!?]{0,40}\bt[ée]l[ée]phone\b|"
    r"\bappel\s+(?:entrant|en\s+cours|masqu[ée]|inconnu|vid[ée]o)\b|\bnum[ée]ro\s+(?:inconnu|masqu[ée]|priv[ée])\b|\bd[ée]croch\w*|\b(?:bout|autre\s+bout)\s+(?:du\s+fil|de\s+la\s+ligne)\b|"
    r"\bcombin[ée]\b|\b(?:holo|visio)phone\b|\bla\s+ligne\s+(?:est\s+ouverte|gr[ée]sill\w*|cr[ée]pit\w*|s['’]ouvre)|\bdans\s+(?:l['’]oreillette|l['’][ée]couteur|le\s+talkie\w*|la\s+radio)\b|"
    r"\b(?:radio|talkie\w*|interphone|oreillette|r[ée]pondeur|messagerie)\b[^.!?]{0,40}\b(?:gr[ée]sill|cr[ée]pit|cr(?:ie|ache)|s['’]allum)\w*|"
    r"\b(?:appel\w*|t[ée]l[ée]phon\w*|rappel\w*)\b[^.!?]{0,40}\b(?:num[ée]ro|t[ée]l[ée]phone)\b", re.I)
_LOUD = re.compile(r"\b(?:haut-parleurs?|m[ée]gaphone|sono(?:risation)?)\b", re.I)
_HANG = re.compile(r"\braccroch\w*|\b(?:coup\w*|ferm\w*)\s+(?:la\s+|l['’]\s*)?(?:liaison|communication|ligne|appel)\b|\b(?:la\s+ligne|l['’]appel|la\s+communication)\s+(?:est\s+coup[ée]e?|coupe|se\s+coupe|se\s+termine)", re.I)
_PHONE_NAME = re.compile(r"\b(?:au\s+t[ée]l[ée]phone|correspondant\w*|interlocut\w+|standard(?:iste)?|r[ée]pondeur|messagerie|num[ée]ro\s+inconnu|appel\s+inconnu)\b", re.I)


def kind(speaker_id: str) -> str:
    """« phone », « speaker », ou rien pour quelqu'un que l'on voit."""
    return next((k for k, p in _PREFIX.items() if str(speaker_id or "").startswith(p)), "")


def hung_up(text: str) -> bool:
    return bool(_HANG.search(text or ""))


def _last(rx: re.Pattern[str], text: str) -> int:
    return max((m.start() for m in rx.finditer(text)), default=-1)


def voice_of(speaker_id: str, name: str, told: str, asked: str = "", past: list[dict[str, Any]] | None = None) -> str:
    """L'identifiant d'un inconnu de la scène, marqué s'il ne fait qu'être entendu.

    `told` : ce que le MJ vient de raconter à ce tour. `asked` : ce que le joueur a dit. `past` : les derniers messages.
    """
    if not speaker_id.startswith("tmp_"):
        return speaker_id
    bare = speaker_id[4:]
    if re.search(r"\bhaut-parleur|\bm[ée]gaphone", name, re.I):
        return _PREFIX[SPEAKER] + bare
    if _PHONE_NAME.search(name):
        return _PREFIX[PHONE] + bare
    # Seules les dernières phrases comptent : un téléphone trouvé dans une poche plus tôt ne fait pas un appel.
    near = " ".join(re.split(r"(?<=[.!?…])\s+", told.strip())[-3:])
    ring, loud, hang = _last(_RING, near), _last(_LOUD, near), _last(_HANG, near)
    if max(ring, loud) > hang:
        before = " ".join(str(m.get("text") or "") for m in (past or [])[-5:])  # Un appel ouvert juste avant sort aussi d'un haut-parleur.
        on_phone = ring >= 0 or re.search(r"t[ée]l[ée]phone|\bappel\b", f"{asked} {near}", re.I) or _last(_RING, before) > _last(_HANG, before)
        return _PREFIX[PHONE if on_phone else SPEAKER] + bare
    if hang >= 0 or hung_up(asked):
        return speaker_id
    for m in reversed(past or []):  # L'appel commencé au tour d'avant continue.
        if hung_up(m.get("text") or ""):
            return speaker_id
        if m.get("speaker_name") == name and m.get("role") == "npc":
            return next((p + bare for p in _PREFIX.values() if str(m.get("speaker_id")).startswith(p)), speaker_id)
    return _PREFIX[PHONE] + bare if _RING.search(asked) else speaker_id