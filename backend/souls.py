"""L'âme des personnages : ce qu'ils veulent, ce qu'ils cachent et ce qui les fait parler.

Le scénario donne à chacun une envie (`motivations`), un savoir (`knows`), un secret (`secrets`) et ce qui le fait céder
(`crack_condition`). Le jeu décide quand une information sort ; le modèle ne fait que la dire. Deux règles protègent l'histoire :
un personnage réservé ne laisse jamais deux questions de suite sans rien, et un refus coûte, mais ne ferme jamais une piste.
"""
from __future__ import annotations

import re
from typing import Any

ENOUGH = 3  # au troisième essai raté, il parle quand même, et le fait payer
_NEEDS = re.compile(r"\b(?:retrouv|sauv|secour|délivr|lib[ée]r|gu[ée]ri|prot[ée]g|veng|aid|ramen|obtenir\s+de\s+l['’]aide|recrut|engag|convainc)\w*", re.I)
_HIRES = re.compile(r"\b(?:engag|recrut|aide|secour)\w*|\bque\s+quelqu['’]un\b|\bqu['’]on\b", re.I)  # Son envie même est qu'on l'aide.
_ASKING = re.compile(r"\?|\b(?:demand|dis|dites|racont|expliqu|parl|sa(?:is|vez)|conna[iî]|qui|quoi|o[ùu]|pourquoi|comment|quand|combien|aid|cherch|renseign|insist|question)\w*", re.I)
_REQUEST = re.compile(r"\b(?:dis|dites|racont|expliqu|parle[sz]?|parl(?:e|ez)[- ]moi|demand|savoir|sa(?:is|vez)|o[ùu]\b(?!\s+(?:bien|alors))|pourquoi|comment|combien|"
                      r"cherch|renseign|interrog|question|conna[iî]|aide[sz]?[- ])\w*", re.I)
_DISMISS = re.compile(r"\b(?:s['’]en\s+(?:fout|fiche|moque)|non\s+merci|merci,?\s+non|laisse[sz]?\s+tomber|au\s+revoir|bonne\s+(?:nuit|journ[ée]e|soir[ée]e)|"
                      r"[çc]a\s+(?:ira|suffit)|peu\s+importe|tais-toi|taisez-vous)\b|^\W*non\b.{0,30}\bmerci\b", re.I)
_PROBE = re.compile(r"\b(?:cach\w*|secret\w*|ment\w*|v[ée]rit[ée]|avou\w*|insist\w*|vraiment|tout\s+dit|bizarre|louche|honn[êe]te\w*|sinc[èe]re\w*)\b", re.I)
_PROOF = re.compile(r"\b(?:preuve|montrer|t[ée]moign|opposer|pr[ée]senter|r[ée]v[ée]l|rep[ée]r|captur|sabot|bluff|recoup|compar|confront|indice|registre|remarquer|mention|dire\s+«)\w*", re.I)
_RULES = re.compile(r"\((?:[^()]*\bDD\b[^()]*)\)|\b(?:r[ée]ussir\s+)?(?:un\s+(?:test|jet)\s+(?:de\s+|d['’]))?(?:Persuasion|Intuition|Intimidation|Tromperie|Religion|Perception|Arcanes|"
                    r"Investigation|Repr[ée]sentation|Comm[ée]rage)(?:\s*/\s*\w+)*\s*(?:DD\s*\d+)?|\bDD\s*\d+|relation\s*(?:>=?|≥)\s*\d+", re.I)


def seeks_help(npc: dict[str, Any]) -> bool:
    """Il a besoin des héros et le dit de lui-même. Les autres attendent qu'on leur donne une raison de parler."""
    wish, bond = npc.get("motivations") or "", int(npc.get("relation", 0))
    needs = _HIRES.search(wish) or _NEEDS.search(wish) and not _PROOF.search((npc.get("crack_condition") or "")[:40])
    return bond >= 20 or bond >= 0 and bool(needs)


def asking(text: str) -> bool:
    return bool(_ASKING.search(text or ""))


def informs(text: str) -> bool:
    """« C'est Melric qui a tué la licorne » : il apprend quelque chose au personnage, il ne lui demande rien."""
    text = text or ""
    return "?" not in text and not _REQUEST.search(text) and len(set(re.findall(r"[^\W\d_]{4,}", text.casefold()))) >= 4


def probing(text: str) -> bool:
    return bool(_PROBE.search(text or ""))


def lever(npc: dict[str, Any]) -> str:
    """Ce qui le ferait céder, tel qu'il peut le laisser entendre. Une preuve n'est jamais nommée : ce serait vendre la mèche."""
    parts = [p.strip(" .,;:") for p in re.split(r",|;|\bou\b", _RULES.sub(" ", npc.get("crack_condition") or ""))]
    kind = [" ".join(p.split()) for p in parts if len(re.findall(r"\w{3,}", p)) >= 2]
    human = [p for p in kind if not _PROOF.search(p)]
    if human:
        return human[0][0].lower() + human[0][1:]
    return "qu'on lui mette une vraie preuve sous le nez" if kind else "qu'on gagne sa confiance, ou qu'on sache le convaincre"


def subject(info: str) -> str:
    """De quoi parle cette information, sans la livrer."""
    names = re.findall(r"(?<=\s)[A-ZÀ-Ý][\w'’-]{2,}(?:\s+[A-ZÀ-Ý][\w'’-]{2,})?", info)
    return names[0] if names else max(re.findall(r"[^\W\d_]{4,}", info) or ["cette affaire"], key=len)


def share(npc: dict[str, Any], state: dict[str, Any], left: list[str], about: list[str], text: str, won: bool) -> tuple[list[str], str]:
    """(ce qu'il livre à cette réplique, le sujet qu'il ne fait qu'effleurer)."""
    if not left:
        return [], ""
    if won:
        return (about + [k for k in left if k not in about])[:2], ""  # Bien convaincu, il est plus généreux.
    if _DISMISS.search(text or "") or informs(text):
        return [], ""  # On le congédie, ou on lui apprend quelque chose : il répond à cela, il ne récite pas sa fiche.
    if about:
        return about[:1], ""
    if seeks_help(npc) or state["idle"] >= 1 or asking(text):
        return left[:1], ""  # Ce qui n'est pas un secret se dit sans se faire prier, une chose à la fois : seul le secret se mérite.
    return [], subject(left[0])


def manner(npc: dict[str, Any], state: dict[str, Any], teased: str, hides: bool, text: str, refused: bool,
           begun: bool = False) -> str:
    """Comment il se tient dans cet échange, dit au modèle."""
    said = []
    if seeks_help(npc) and state["turns"] == 0 and npc.get("motivations"):
        said.append(f"Tu as besoin de ces gens, et tu le dis toi-même en clair. Ce que tu veux : {npc['motivations']}")
    if teased:
        said.append(f"Tu sais quelque chose sur ce sujet : {teased}. Dis-le franchement, mais ne le raconte pas encore : il faut qu'on te pose la question ou qu'on te donne une bonne raison.")
    if hides and refused:
        said.append("Tu caches autre chose et tu refuses de le dire. Laisse comprendre, en une phrase courte, ce qui te "
                    f"ferait parler, toi, pour toi ou les tiens : {lever(npc)}.")
    elif hides and begun:
        said.append("Tu n'as avoué qu'une partie. Tu gardes le reste, et cela se sent, mais tu ne dis pas de quoi il s'agit.")
    elif hides and (probing(text) or state["turns"] == 3):
        said.append("Tu caches quelque chose. Tu es gêné et tu changes de sujet, sans dire quoi ni ce qui te ferait parler.")
    return " ".join(said)
