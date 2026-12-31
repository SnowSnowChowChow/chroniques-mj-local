"""Fidélité du récit : un coup qui porte ne se raconte pas comme un coup manqué, et l'inverse.

Le moteur a déjà tranché. Le modèle se trompe parfois : la phrase fausse est remplacée avant d'être lue à voix haute.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

_LANDED = re.compile(r"^⚔️ (?:COUP CRITIQUE ! )?(.+?) touche (.+?) avec (.+?) \(jet .*?inflige \d+ dégâts( — VAINCU !| — TOMBE INCONSCIENT !)?")
_PARRIED = re.compile(r"^(?:🛡️|💥 ÉCHEC CRITIQUE !) (.+?) attaque (.+?) avec (.+?) \((?:jet|d20=1)")
_STRUCK = re.compile(r"^🩸 (.+?) frappe (.+?) \(jet .*?inflige \d+ dégâts( — TOMBE INCONSCIENT !)?")
_DODGED = re.compile(r"^💨 (.+?) attaque (.+?) \(jet .*manque son coup")

_MISS = re.compile(
    r"\b(?:fend\w*|tranch\w*|frapp\w*|fouett\w*|déchir\w*|bala\w*|rencontr\w*|mord\w*|travers\w*|perc\w*)\s+(?:que\s+)?(?:de\s+)?(?:l['’]air|le\s+vide)\b|"
    r"\bdans\s+le\s+vide\b|\bmanqu\w*\s+(?:sa\s+cible|son\s+coup|de\s+peu|complètement|le\s+gobelin)|\brat(?:e|ent)\s+(?:(?:sa|son|de|le|la)\b|(?-i:[A-ZÉ])\w+)|"
    r"\besquiv\w*|\beffleur\w*|\bsans\s+(?:le\s+|la\s+|les\s+|l['’])?(?:toucher|blesser|atteindre|entamer)\b|"
    r"\bévit\w*\s+(?:le\s+coup|la\s+lame|l['’]attaque|de\s+justesse)|\bpass\w*\s+(?:à\s+côté|au-dessus)|\bparv?e?n?\w*\s+à\s+(?:parer|esquiver)|"
    r"\bricoch\w*|\b(?:balles?|rafales?|tirs?|projectiles?)\b[^.;]{0,30}?\bse\s+perd\w*|"
    r"\bsans\s+laisser\s+la\s+moindre\b|\bn['’]entame\s+(?:pas|rien)|\bne\s+(?:touche|rencontre)\w*\s+(?:rien|que)\b", re.I)
_WOUND = re.compile(
    r"\b(?:s['’]enfonc\w*|enfonc\w*\s+(?:la|le|sa|son|ses|l['’])|entaill\w*|transperc\w*|bless(?:e|ent|é|ée|ure|ures)\b|ouvr\w*\s+(?:la|le|son|sa|une)|sang\b|saign\w*|chair\b|"
    r"éventr\w*|s['’]effondr\w*|s['’]écroul\w*|gicl\w*|mord\s+(?:la|dans)|att(?:eint|eignent))", re.I)
_IMPACT = re.compile(
    r"\b(?:percut\w*|frapp(?:e|ent|ant)|heurt\w*|cogn\w*|fracass\w*|entaill\w*|transperc\w*|bless(?:e|ent)|lacèr\w*|mord(?:ent)?|"
    r"cribl(?:e|ent)|perfor(?:e|ent)|fauch(?:e|ent)|s['’]abat\w*\s+(?:sur|contre)|retomb\w*\s+.{0,30}?(?:sur|contre)|touch(?:e|ent)|attei\w+|s['’]enfonc\w*|encaiss\w*|ouvr(?:e|ent)\s+(?:la|le))\b", re.I)
_SHORT = re.compile(r"^📏 (.+?) est encore à .+? de (.+?) : trop loin")
_DEATH = re.compile(r"\b(?:meur(?:t|s|ent)|sans\s+vie|est\s+morte?|cadavre|rend\s+(?:son|le)\s+dernier\s+souffle|expire)\b", re.I)
_NOT_DONE = re.compile(r"\b(?:ne|n['’]\w+|sans|prête?s?\s+à|va|vont|veut|menac\w*|avant\s+de|pour|comme\s+si|manqu\w*|vide|esquiv\w*|évit\w*|faillit|"
                       r"pourrai\w*|cherch\w*\s+à|essa\w*|tent\w*)\b", re.I)
_FOREIGN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0900-\u0dff\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]+")


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", (text or "").casefold()).encode("ascii", "ignore").decode("ascii")


def _spoken(name: str, sentence: str) -> bool:
    """Le nom entier, ou son dernier mot : « le roux » suffit pour « Gobelin roux », « Thorin » pour « Thorin le Brave »."""
    said, words = set(re.findall(r"\w+", _plain(sentence))), re.findall(r"\w+", _plain(name))
    if len(words) == 2 and name.split()[-1][:1].isupper() and words[0] in said:
        return True  # « Tireur Corbeau » : son métier le désigne mieux que le nom de sa bande.
    return bool(words) and (words[-1] in said if len(words) == 2 else words[0] in said)


def latin_only(text: str) -> str:
    """Qwen glisse parfois un mot chinois ou russe : la voix ne saurait pas le lire."""
    return _FOREIGN.sub("", text)


def french(text: str) -> str:
    """Les mots étrangers que Qwen écrit le plus souvent."""
    text = re.sub(r"\btumbler\b", "gobelet", text)
    text = re.sub(r"\bdeliberate\b", "délibéré", text)
    for word, said in (("behind", "derrière"), ("found", "trouve"), ("simply", "simplement"), ("suddenly", "soudain"), ("slowly", "lentement"),
                       ("nails", "clous"), ("between", "entre"), ("without", "sans")):
        text = re.sub(rf"\b{word}\b", said, text)
    return re.sub(r"\b([Gg])oblin(s?)\b", r"\1obelin\2", text)


def names_itself(sentence: str, speaker: str) -> bool:
    """« Le poing du gris s'écrase » dans la bouche de Gobelin gris : c'est le récit, pas sa réplique."""
    words = re.findall(r"\w+", _plain(speaker))
    return len(words) == 2 and bool(re.search(rf"\b(?:le|la|du|au|l)\s+(?:{words[0]}\s+)?{words[1]}\b", _plain(sentence).replace("'", " ")))


def read(facts: list[str]) -> list[dict[str, Any]]:
    """Coups du tour, dans l'ordre du moteur."""
    found = []
    for fact in facts:
        for pattern, hero, hit in ((_LANDED, True, True), (_PARRIED, True, False), (_STRUCK, False, True), (_DODGED, False, False)):
            m = pattern.match(fact)
            if m:
                found.append({"by": m[1], "on": m[2], "hero": hero, "hit": hit, "down": bool(hit and m.groups()[-1]),
                              "out": bool(hit and "INCONSCIENT" in (m.groups()[-1] or ""))})
    return found


def short(facts: list[str]) -> list[tuple[str, str]]:
    """(cible, héros) : le héros s'est approché sans pouvoir frapper."""
    return [(m[1], m[2]) for f in facts if (m := _SHORT.match(f))]


def false_death(sentence: str, living: list[str]) -> bool:
    """« Marthe s'effondre, sans vie » alors que personne ne l'a tuée."""
    m = _DEATH.search(sentence)
    return bool(m) and not _NOT_DONE.search(sentence[:m.start()] + sentence[m.end():]) and "?" not in sentence and any(
        _spoken(n, sentence[:m.start()]) for n in living)


def orders(facts: list[str]) -> str:
    """Rappel sans chiffre, placé en dernier : c'est ce que le modèle suit le mieux."""
    lines = []
    for b in read(facts):
        if not b["hit"]:
            result = "MANQUE : aucune blessure"
        elif b["down"]:
            result = "TOUCHE : " + ("tombe inconscient, mais vivant" if b["out"] else "mort sur le coup")
        else:
            result = "TOUCHE : le coup entre, blesse, et laisse la cible debout"
        lines.append(f"{b['by']} frappe {b['on']} → {result}")
    lines += [f"{hero} avance vers {foe} mais reste trop loin : aucun coup n'est porté" for foe, hero in short(facts)]
    return "\nCOUPS DE CE TOUR, à raconter tous et dans cet ordre : " + " ; ".join(lines) + "." if lines else ""


def _of(name: str) -> str:
    return ("d'" if _plain(name)[:1] in "aeiouy" else "de ") + name


def _truth(blow: dict[str, Any]) -> str:
    if not blow["hit"]:
        return f"Le coup {_of(blow['by'])} manque {blow['on']}."
    if blow["down"]:
        return f"Le coup {_of(blow['by'])} porte, et {blow['on']} s'effondre."
    return f"Le coup {_of(blow['by'])} porte et blesse {blow['on']}."


_CLASH = re.compile(r"\b(?:attaqu|ripost|r[ée]pliqu|contre-attaqu|frapp|brandi|abat|plong|lanc|pointe|estoc|coup|fusill|mitraill|rafale|cribl|fauch|perfor|balles?\b|tir(?:e|ent)\b)\w*", re.I)


def _short_name(name: str) -> str:
    return name.split()[0] if len(name.split()) > 2 else name


_BACK = re.compile(r"\b(?:ripost|r[ée]pliqu|contre-attaqu)\w*", re.I)


def untold(facts: list[str], story: str) -> str:
    """Coups que le récit a oubliés : la table doit savoir si le héros a touché, et qui l'a attaquée."""
    said = re.split(r"(?<=[.!?…])\s+", story or "")
    lines = []
    for b in read(facts):
        if b["hero"]:
            # Un récit qui ne parle d'aucun coup ne dit pas si le héros a touché.
            if not any(_spoken(b["by"], s) or _spoken(b["on"], s) or _CLASH.search(s) or _IMPACT.search(s) or _MISS.search(s) or _WOUND.search(s)
                       for s in said):
                lines.append(_truth(b))
            continue
        # « Robert attaque Gaspar et le blesse » ne raconte pas le coup de Gaspar contre Lise.
        struck = any(h["hero"] and h["on"] == b["by"] and h["by"] != b["on"] for h in read(facts))
        if any(_spoken(b["by"], s) and (not struck or _spoken(b["on"], s) or _BACK.search(s)) and (_CLASH.search(s) or _IMPACT.search(s) or _MISS.search(s)) for s in said):
            continue
        by, on = _short_name(b["by"]), _short_name(b["on"])
        lines.append(f"{by} riposte, mais son coup manque {on}." if not b["hit"] else
                     f"{by} riposte : son coup porte, et {on} s'effondre." if b["down"] else f"{by} riposte et blesse {on}.")
    return " ".join(lines)


def describe(facts: list[str]) -> str:
    """Récit de secours si le MJ n'a produit aucune phrase."""
    return " ".join([*(_truth(b) for b in read(facts)),
                     *(f"{hero} s'approche de {foe}, encore trop loin pour frapper." for foe, hero in short(facts))])


class Watch:
    """Relit chaque phrase du récit d'un tour. Une phrase douteuse mais pas clairement fausse est gardée."""

    def __init__(self, facts: list[str], heroes: list[str], foes: list[str], fighting: bool) -> None:
        self.blows, self.heroes, self.foes = read(facts), heroes, foes
        self.active = fighting or bool(self.blows)
        self.told: set[int] = set()

    def _about(self, sentence: str, hit: bool) -> dict[str, Any] | None:
        """Le coup dont parle la phrase, si aucun coup de l'autre sorte ne peut être en cause."""
        same = [b for b in self.blows if b["hit"] is hit]
        other = [b for b in self.blows if b["hit"] is not hit]
        named = [b for b in same if _spoken(b["by"], sentence) or _spoken(b["on"], sentence)]
        if any(_spoken(b["by"], sentence) or _spoken(b["on"], sentence) for b in other):
            exact = [b for b in named if _spoken(b["by"], sentence) and _spoken(b["on"], sentence)]
            return exact[0] if len(exact) == 1 and not any(
                _spoken(b["by"], sentence) and _spoken(b["on"], sentence) for b in other) else None
        return named[0] if named else same[0] if same and not other else None

    def fix(self, sentence: str) -> str:
        """La phrase, sa version juste, ou '' s'il faut la taire."""
        if not self.active:
            return sentence
        if _MISS.search(sentence) and not _WOUND.search(sentence):
            return self._replace(self._about(sentence, True), sentence)
        if self.blows and not any(b["hit"] for b in self.blows) and _WOUND.search(sentence) and not (
                _MISS.search(sentence) or _NOT_DONE.search(sentence)):
            blow = self._about(sentence, False)
            if blow and _spoken(blow["by"], sentence) and _spoken(blow["on"], sentence):
                return self._replace(blow, sentence)
        if not any(b["hit"] and not b["hero"] for b in self.blows) and self._strikes(sentence, self.foes, self.heroes):
            return ""
        if not any(b["hero"] for b in self.blows) and self._strikes(sentence, self.heroes, self.foes):
            return ""
        return sentence

    def _replace(self, blow: dict[str, Any] | None, sentence: str) -> str:
        if not blow:
            return sentence
        index = self.blows.index(blow)
        if index in self.told:
            return ""
        self.told.add(index)
        return _truth(blow)

    @staticmethod
    def _strikes(sentence: str, attackers: list[str], targets: list[str]) -> bool:
        """« La massue du roux percute l'épaule de Thorin » alors que ce camp n'a frappé personne."""
        m = _IMPACT.search(sentence)
        if not m or _NOT_DONE.search(sentence):
            return False
        before, after = sentence[:m.start()], sentence[m.end():]
        if m[0].casefold().startswith("encaiss"):
            return any(_spoken(t, before) for t in targets)
        return (any(_spoken(a, before) for a in attackers) and any(_spoken(t, after) for t in targets)
                and not any(_spoken(t, before) for t in targets))
