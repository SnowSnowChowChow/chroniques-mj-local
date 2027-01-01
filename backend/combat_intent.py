"""Lecture d'un geste violent dans la phrase du joueur : frapper, maîtriser, exécuter ou relâcher.

Le moteur décide du résultat. Sans cette lecture, « je le décapite » devenait un simple jet sans dégâts,
et une prise d'otage réussie n'était retenue nulle part.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from .story_director import _RE_MOTION
from .story_director import affirmed_clauses as _affirmed

_KILL = (r"d[ée]capit\w*|[ée]gorg\w*|ach[eè]v\w*|ex[ée]cut\w*|tu(?:e|er|ons)\b|"
         r"(?:tranch|coup)\w*\s+(?:la|sa)\s+(?:gorge|t[êe]te)|(?:bris|romp|tord)\w*\s+(?:la|sa)\s+nuque")
_HIT = (r"(?:donn|(?:re)?met[st]?|(?:re)?mets|envoi|coll|ass[èe]n|port|flanqu)\w*\s+(?:\w+\s+){0,3}?coups?\b(?!\s+d(?:e\s+(?:main|pouce|fil|chance|balai)|['’]\s*(?:œil|oeil)))|"
        r"(?:lanc|balanc|jet)\w*\b(?!.{0,20}\b(?:un|une|mon|des|les|le|quelques)\s+(?:\w+\s+)?(?:regard|œil|oeil|sourire|mot|dés?)s?\b)(?!.{0,20}\bcoups?\s+d['’]\s*(?:œil|oeil)).{0,40}?\b(?:sur|dans|contre|au\s+visage|[àa]\s+la\s+(?:t[êe]te|figure))|"
        r"[ée]trangl\w*|taillad\w*|foudroi\w*|fracass\w*|charcut\w*|attaqu\w*|frapp\w*|poignard\w*|transperc\w*|embroch\w*|cogn\w*|bless\w*|assomm\w*|"
        r"tir\w*\b.{0,40}?\b(?:sur|dans|dessus)|plant\w*\b.{0,40}?\bdans|jett\w*\s+sur|me\s+bats?\b.{0,40}?\bcontre|"
         r"tabass\w*|tap(?:e|er|es|ons)\b(?!.{0,18}\b(?:[ée]paule|porte|table|mains?|pieds?|discut\w*|dos|vitre|bois)\b)|"
        r"(?:donn|(?:re)?met[st]?|(?:re)?mets|(?:re)?coll|envoi|balanc|flanqu|fou[st]?|décoch|rend[s]?)\w*\s+(?:lui\s+)?(?:une?|mon|ma|des)\s+(?:\w+\s+)?(?:droite|beigne|patate|torgnole|mandale|poing|genou|coude)\b|"
        r"enfonc\w*\b.{0,40}?\bdans|d[ée]coup\w*|[ée]ventr\w*|empal\w*|lac[èe]r\w*|viss\w*\s+(?:sa|la|son|le)\s+(?:t[êe]te|cr[âa]ne|gueule)")
_GRAB = (r"attrap\w*|empoign\w*|agripp\w*|saisi\w*|captur\w*|immobilis\w*|ma[iî]tris\w*|(?<!\bla\s)(?<!\bsa\s)(?<!\bma\s)(?<!\bta\s)(?<!\bune\s)ceintur\w*|"
         r"plaqu\w*|ligot\w*|coinc\w*\b(?=.{1,40}\bcontre\b)")
_HOSTAGE = r"\b(?:en\s+otage|prisonni[eè]re?|captifs?|captive)\b"
_FREE = r"rel[âa]ch\w*|lib[eè]r\w*|l[âa]ch\w*"
_PRONOUN = r"\b(?:l[ea]s?\s+|l['’]|lui\s+|te\s+|t['’])(?:\w+\s+)?"
# « Je visse sa tête », « dans l'œil » : le corps de celui dont on vient de parler.
_BODY = r".{0,40}?\b(?:sa|son|ses|l['’]|la|le|les)\s*(?:t[êe]te|cr[âa]ne|gueule|gorge|œil|oeil|yeux|ventre|dos|c[œo]e?ur|jambes?|bras|torse|poitrine|cou|visage|couilles)\b"
# « Dis-moi tout ou je l'égorge » : une menace, pas un coup.
_THREAT_TAIL = re.compile(r"[,\s]*\b(?:ou(?:\s+(?:bien|alors|sinon))?|sinon)\s*,?\s+(?:je|on|nous)\b[^.!?;]*", re.I)
_THREATENS = re.compile(r"\b(?:menac|intimid)\w*", re.I)
_ACTS = re.compile(r"\b(?:je|on|nous)\b|\bj['’]|^(?:de|d['’]|le|la|l['’]|lui)\b", re.I)
# « un autre gobelin », « un des deux » : ce n'est pas celui qui vient de parler.
_ANOTHER = re.compile(r"\bl['’]autre\b|\bun\w*\s+(?:des|autre)\b|\bles\b", re.I)


# « Je l'égorge ses inepties ne m'intéressent pas » : la dictée oublie la virgule, et la négation du second
# morceau annulait le geste du premier.
_RUN_ON = re.compile(
    r"(\b(?:je\s+|j['’])[^,;:.!?]+?)\s+((?:ses|son|sa|leurs?|cette|cet|ces?|ça|cela|il|elle|ils|elles|tu|vous|je)\s"
    r"(?:(?!\bque?\b)[^,;:.!?])*?(?:\bne\b|\bn['’]))", re.I)


_BLADE = r"(?:lame|couteau|dague|poignard|[ée]p[ée]e|hache|arme|fl[èe]che|arbal[èe]te|arc|pistolet|baguette|marteau)"
_MENACES = re.compile(
    rf"\bmenac\w+|\bintimid\w+|\b(?:sinon|ou(?:\s+(?:bien|alors))?)\s*,?\s+je\s+.{{0,12}}?(?:{_KILL}|{_HIT})|"
    rf"\bsi\s+(?:tu|vous)\s+ne?\b.{{0,60}}\bje\s+(?:te|vous|t['’])\s*.{{0,4}}?(?:{_KILL}|{_HIT})|"
    rf"\b{_BLADE}\s+(?:sous|contre|sur)\s+(?:la|sa|le|son)\s+(?:gorge|cou|ventre|t[êe]te|tempe)|"
    rf"\b(?:pointe|braque)\w*\s+(?:mon|ma|mes|une?)\s+(?:\w+\s+)?{_BLADE}\s+(?:sur|vers)", re.I)


def threatens(text: str) -> bool:
    """« Parle ou je t'égorge », « ma lame sous sa gorge » : une menace, dite avec ou sans le mot."""
    return bool(_MENACES.search(text or "")) and not re.search(r"\bsans\s+(?:le\s+|la\s+|les\s+)?menacer\b", text or "", re.I)


def affirmed_clauses(text: str) -> list[str]:
    return _affirmed(_RUN_ON.sub(r"\1, \2", text or ""))


_NUMBERS = {"un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10}
_METERS = re.compile(r"\b(\d+(?:[.,]\d+)?|" + "|".join(_NUMBERS) + r")\s*(?:m|m[èe]tres?)\b", re.I)


def meters_said(text: str) -> float | None:
    """« J'avance de 5 mètres » : la distance voulue par le joueur."""
    found = next((m for c in affirmed_clauses(text) if (m := _METERS.search(c))), None)
    if not found:
        return None
    word = found[1].lower()
    return float(_NUMBERS.get(word) or word.replace(",", "."))


_SPELL = re.compile(r"\b(?:sorts?|sortil[èe]ges?|boule\s+de\s+feu|[ée]clair\s+(?:de|magique)|projectile\s+magique|rayon\s+(?:de|magique)|"
                    r"incantation|magie)\b", re.I)
_CAST = re.compile(r"\b(?:lanc|incant|jet|invoqu|projett|utilis|envoi)\w*", re.I)
_DEFEND = re.compile(r"\b(?:me\s+(?:d[ée]fends|prot[èe]ge|cache|mets\s+(?:à|en)\s+(?:couvert|garde|l['’]abri)|baisse)|"
                     r"j['’]attends|passe\s+mon\s+tour|l[èe]ve\s+mon\s+bouclier|pare)\b|\bpour\s+me\s+prot[ée]ger\b", re.I)
_SCARE = re.compile(r"\bintimid\w*|\b(?:leur|lui|les?)\s+(?:faire|fais)\s+peur\b|\bterroris\w*|\beffra(?:ie|yer)\b", re.I)
_BARE_HIT = re.compile(r"\b(?:tir|attaqu|frapp|cogn|recommenc)\w*(?:\s+(?:de\s+nouveau|[àa]\s+nouveau|encore|une\s+fois|dessus|"
                       r"une\s+(?:autre\s+)?fl[èe]che))*\s*[.!]*$", re.I)
_NEAREST = re.compile(r"\b(?:attaqu|frapp|tir|charg|plant|fonc|cogn|tape|bute|tue)\w*\b.{0,20}\b(?:(?:le|la|l['’]|au|sur\s+le)\s*(?:\w+\s+)?(?:plus\s+proche|premier\s+venu|"
                      r"plus\s+pr[èe]s)|tout\s+ce\s+qui\s+bouge|dans\s+le\s+tas)", re.I)
_GROUP_HIT = re.compile(r"\b(?:je|on|nous)\s+les\s+(?:attaqu|frapp|cogn|charg)\w*\b", re.I)


def spell(text: str) -> bool:
    return any(_SPELL.search(c) and _CAST.search(c) and _ACTS.search(c) for c in affirmed_clauses(text))


def stance(text: str) -> str:
    """En combat : 'defend' (se protéger, attendre), 'scare' (faire peur) ou ''."""
    clauses = [c for c in affirmed_clauses(text)]
    if any(_SCARE.search(c) for c in clauses) and _ACTS.search(text):
        return "scare"
    return "defend" if any(_DEFEND.search(c) for c in clauses) else ""


def improvised(text: str) -> dict[str, Any] | None:
    """Coup sans arme de la fiche : poing, pied, objet lancé."""
    said = " ".join(affirmed_clauses(text))
    if re.search(r"\bcoups?\s+de\s+(?:poing|pied|t[êe]te|coude|genou)|\bmains?\s+nues\b|"
                 r"\b(?:tabass\w*|tap(?:e|er|ons)|droite|beigne|patate|torgnole|mandale|mon\s+(?:poing|genou|coude))\b(?!.*\bavec\b)", said, re.I):
        return {"name": "Coup à mains nues", "damage": "1d4", "stat": "FOR"}
    if re.search(r"\b(?:lanc|balanc|jet)\w*\s+(?:ma|mon|une?|la|le)\s+(?!fl[èe]che)", said, re.I):
        return {"name": "Objet lancé (jet)", "damage": "1d4", "stat": "DEX", "thrown": True}
    return None


_YIELD = re.compile(
    r"\b(?:me\s+rends|(?:nous|on)\s+(?:nous|se)\s+rend(?:ons)?|capitul\w+)\b(?!\s+(?:à|au|aux|chez|vers|dans|sur|compte)\b"
    r"(?!\s+(?:gardes?|soldats?|toi|vous|eux)\b))|"
    r"\b(?:jett?|dépos|pos|lâch)\w*\s+(?:les|mes|nos|mon|ma)\s+(?:armes?|épées?|haches?|arcs?|dagues?)\b(?!\s+(?:sur|dans|contre|vers|au)\b)",
    re.I)


_TRUCE = re.compile(
    r"\b(?:range|rengaine|rentre|baisse|abaisse)\w*\s+(?:mon|ma|mes|nos|notre|les)\s+(?:armes?|épées?|arcs?|arbalètes?|dagues?|haches?|"
    r"masses?|lames?)\b|\b(?:arr[êe]t|cess)\w*\s+(?:le\s+combat|de\s+(?:me|nous|se)\s+battre|de\s+(?:le|la|les)\s+frapper|"
    r"de\s+l['’]attaquer)|\bfai[st]\w*\s+la\s+paix\b|"
    r"\b(?:range|baisse|abaisse)\w*\s+(?:mon|ma|mes)\s+(?:baguettes?|bâtons?|poings?|couteaux?|marteaux?)\b|\bon\s+(?:arrête|se\s+calme)\b|"
    r"\b(?:je\s+)?(?:m['’]excuse|(?:suis\s+)?désolée?s?)\b|\b(?:demande|demander)\s+pardon\b|\bpardonne[sz]?[- ]moi\b", re.I)


def truce(text: str) -> bool:
    """Il cesse de frapper. « Je range mon épée et je sors mon arc » n'en est pas une."""
    return any(_TRUCE.search(c) for c in affirmed_clauses(text)) and not re.search(
        r"\b(?:sors|prends|dégaine|saisis|empoigne|encoche)\b", text or "", re.I)


def yields(text: str) -> str:
    """'one' : ce héros se rend. 'all' : tout le groupe. '' : personne."""
    said = [c for c in affirmed_clauses(text) if _ACTS.search(c) and _YIELD.search(c)]
    if not said:
        return ""
    return "all" if any(re.search(r"\b(?:nous|on)\b", c, re.I) for c in said) else "one"


_CROSS = re.compile(
    r"\btravers\w*|\bcontourn\w*|\bfaufil\w*|\bd[ée]pass\w*|\b(?:cour\w*|fonc\w*|pass\w*)\b.{0,30}?\b(?:entre|derri[èe]re|"
    r"au\s+milieu|jusqu\w*|[àa]\s+travers|devant)\b", re.I)
_STEP = re.compile(r"\bj['’](?:avanc|entr)\w*|\bm['’](?:approch|avanc|éloign|élanc)\w*|\bje\s+(?:recul|charg|bondi|saut)\w*", re.I)
_FLEE = re.compile(r"\b(?:se|me)\s+(?:casse|barre|tire)\b(?!\s+(?:la|le|les|un|une|dessus|sur)\b)|\b[sm]['’]en\s+va(?:is)?\b|\b(?:enfui\w*|fui[st]?|fuyons|fuir)\b|\bbat\w*\s+en\s+retraite\b", re.I)


def moves(text: str) -> str:
    """'flee' : quitte le combat. 'cross' : traverse la mêlée. 'move' : simple déplacement. '' : reste sur place."""
    # « je me rends » sans destination est une reddition, pas un trajet.
    clauses = [c for c in affirmed_clauses(text) if _ACTS.search(c)
               and not re.search(r"\bme\s+rends\b(?!\s+(?:à|au|aux|chez|vers|dans|sur)\b)", c, re.I)]
    for kind, pattern in (("flee", _FLEE), ("cross", _CROSS), ("move", _RE_MOTION), ("move", _STEP)):
        if any(pattern.search(c) for c in clauses):
            return kind
    return ""


_AWAY = re.compile(r"\b(?:recul|éloign|repli|dégag|écart)\w*", re.I)
_SIDES = (("right", r"droite"), ("left", r"gauche"), ("up", r"haut|nord|fond"), ("down", r"bas|sud"))


def destination(text: str, combatants: list[dict[str, Any]], me: str) -> str:
    """Où veut-il aller sur la grille ? Identifiant d'un combattant, « away », « far », un côté, ou ''."""
    kind = moves(text)
    if kind not in ("cross", "move"):
        return ""
    said = " ".join(c for c in affirmed_clauses(text) if _ACTS.search(c))
    if _AWAY.search(said):
        return "away"
    others = [c for c in combatants if c["id"] != me and c.get("alive", True) and int(c.get("hp", 0)) > 0]
    named = next((c for field in ("name", "role") for c in _best(said, others, field)), None)
    if named:
        return str(named["id"])
    side = next((name for name, words in _SIDES if re.search(rf"\b(?:{words})\b", said, re.I)), "")
    if side:
        return side
    return "far" if kind == "cross" else "closer" if re.search(r"\b(?:avanc|approch|charg|élanc|fonc)\w*", said, re.I) else ""


_SMALL = set("les des une aux par sur est qui que pas mon ton son mes tes ses nos vos lui dans avec pour cet ces elle mais "
             "plus fait tout tous leur vers sous sans".split())


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", (text or "").casefold()).encode("ascii", "ignore").decode("ascii")
    return [w for w in re.findall(r"[a-z]+", plain) if len(w) >= 3 and w not in _SMALL]


def _names(clause: str, words: list[str]) -> bool:
    """Tolère « goblin » pour « gobelin » : la dictée vocale écrit souvent l'un pour l'autre."""
    return any(SequenceMatcher(None, said, word).ratio() >= 0.85 for said in _words(clause) for word in words)


def _score(clause: str, name: str) -> int:
    """Nombre de mots du nom entendus : « gobelin gris » désigne le gris, pas le premier gobelin venu."""
    return sum(_names(clause, [w]) for w in _words(name))


# Les joueurs disent « la tavernière », la fiche dit « aubergiste ».
_TRADES = (
    "aubergiste tavernier taverniere patron patronne tenancier tenanciere hotesse gerant gerante barman barmaid",
    "servante serveuse serveur bonne", "garde soldat milicien vigile sentinelle", "pretre pretresse religieuse cure moine",
    "marchand marchande vendeur vendeuse commercant commercante boutiquier", "mendiant mendiante clochard clocharde vagabond",
    "marin matelot pecheur navigateur", "barde musicien musicienne menestrel chanteur chanteuse", "forgeron armurier",
    "apothicaire herboriste pharmacien pharmacienne", "medecin docteur guerisseur guerisseuse soigneur soignante infirmiere chirurgien",
    "paysan paysanne fermier fermiere", "sorcier sorciere mage magicien magicienne necromancien", "fossoyeur croque",
    "voleur brigand bandit", "chevrier berger bergere", "enfant gamin gamine gosse petit", "docker debardeur",
)
_WOMAN = re.compile(r"\b(?:femme|vieille|fille|m[èe]re|s[œo]e?ur|dame|servante|reine|gamine|\w{3,}(?:esse|euse|trice|i[èe]re)|soignante|mendiante|marchande|cliente|captive)\b", re.I)
_MAN = re.compile(r"\b(?:homme|vieux|p[èe]re|fr[èe]re|gar[çc]on|roi|gamin|mendiant|marin|capitaine|sergent|docker|charretier|captif|barde|\w{3,}(?:eron|eur|ier|ien))\b", re.I)
_SOMEONE = re.compile(r"\b(?:le|la|l['’]|ce|cet|cette|un|une)\s*(?:\w+\s+)?(?:(?P<f>femme|fille|vieille|meuf|gamine|dame)|(?P<m>mec|type|gars|homme|vieux|gamin|bonhomme|garçon))\b", re.I)


def trade_words(role: str) -> list[str]:
    own = _words(role)
    return own + [w for line in _TRADES if set(line.split()) & set(own) for w in line.split() if w not in own]


def by_trade(clause: str, npc: dict[str, Any]) -> int:
    """La phrase désigne-t-elle ce métier ? Un synonyme doit être dit exactement : « la taverne » n'est pas « la tavernière »."""
    role, said = npc.get("role") or "", set(_words(clause))
    near = _score(clause, role)
    return near or int(bool(said & set(trade_words(role))))


def someone(clause: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """« Le mec devant moi », « cette vieille femme » : une personne présente, si le genre suffit à choisir."""
    m = _SOMEONE.search(clause)
    if not m:
        return []
    mine, other = (_WOMAN, _MAN) if m["f"] else (_MAN, _WOMAN)
    about = {c["id"]: str(c.get("role") or "") for c in candidates}
    sure = [c for c in candidates if mine.search(about[c["id"]]) and not (other.search(about[c["id"]]) and not re.match(mine, about[c["id"]]))]
    return sure or [c for c in candidates if not other.search(about[c["id"]])]


def unclear(text: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """« Je frappe le mec » devant trois hommes : ceux entre qui le joueur doit choisir."""
    for clause in affirmed_clauses(text):
        if _ACTS.search(clause) and re.search(rf"\b(?:{_KILL}|{_HIT}|{_GRAB})", clause, re.I) and not _best(clause, candidates):
            found = someone(clause, candidates)
            if len(found) > 1:
                return found
    return []


def _best(clause: str, candidates: list[dict[str, Any]], field: str = "name") -> list[dict[str, Any]]:
    scores = [by_trade(clause, c) if field == "role" else _score(clause, c.get(field, "")) for c in candidates]
    top = max(scores, default=0)
    return [c for c, n in zip(candidates, scores) if top and n == top]


def strikes_on(text: str) -> bool:
    """« J'attaque », « j'attaque le plus proche », « je frappe encore » : un coup sans dire à qui."""
    return any(_ACTS.search(c) and (_NEAREST.search(c) or _BARE_HIT.search(c)) for c in affirmed_clauses(text))


def fallen(text: str, combatants: list[dict[str, Any]]) -> dict[str, Any] | None:
    """L'adversaire visé, s'il est déjà mort ou parti et qu'aucun vivant ne répond mieux à ce nom."""
    foes = [c for c in combatants if c["kind"] == "enemy"]
    up = [c for c in foes if c.get("alive", True) and int(c["hp"]) > 0]
    gone = [c for c in foes if c not in up]
    for clause in affirmed_clauses(text):
        if _ACTS.search(clause) and re.search(rf"\b(?:{_KILL}|{_HIT}|{_GRAB})", clause, re.I):
            found = _best(clause, gone)
            if found and _score(clause, found[0]["name"]) > max((_score(clause, c["name"]) for c in up), default=0):
                return found[0]
    return None


# « J'attrape un fromage et je l'enfonce dans la bouche de bronze » : « l' » est le fromage, pas celui qui vient de parler.
_TAKES = re.compile(r"\b(?:attrap|pren|ramass|saisi|soul[eè]v|empoign|arrach|d[ée]croch|récup[eè]r|agripp)\w*\s+(?:(?:un|une|le|la|les|mon|ma|mes|du|des|ce|cet|cette|ces)\s|l['’])", re.I)
_PUTS = re.compile(r"\b(?:l[ea]s?\s+|l['’])(?:enfonc|lanc|balanc|jet|plant|mets?|coinc|plaqu|cogn|tir)\w*\b", re.I)
_ON_SOMEONE = re.compile(r"\b(?:lui|elle|eux|elles|toi|vous|sa|son|ses)\b", re.I)


def _about_a_thing(clause: str, context: str, candidates: list[dict[str, Any]]) -> bool:
    put = _PUTS.search(clause)
    before = f"{context} {clause[:put.start()]}" if put else ""
    return bool(_TAKES.search(before) and not _ON_SOMEONE.search(clause[put.start():])
                and not any(_best(before, candidates, field) for field in ("name", "role")) and not someone(before, candidates))


def _target(clause: str, verb: str, candidates: list[dict[str, Any]], speaker_id: str,
            held: set[str], context: str = "") -> dict[str, Any] | None:
    another = bool(_ANOTHER.search(clause))
    found = _best(clause, candidates)
    if not found and _about_a_thing(clause, context, candidates):
        return None
    pronoun = re.search(_PRONOUN + rf"(?:{verb})", clause, re.I) or re.search(rf"\b(?:{verb})" + _BODY, clause, re.I)
    pronoun = pronoun or re.search(r"\b(?:sa|son)\s+(?:t[êe]te|cr[âa]ne|gueule|gorge|nuque)", clause, re.I)
    if not found and pronoun and context:
        found = _best(context, candidates)
    if not found:
        found = _best(clause, candidates, "role")
    if not found and re.search(rf"\b(?:{verb})", clause, re.I):
        found = someone(clause, candidates)
        if len(found) > 1:  # Plusieurs conviennent : celui qui vient de parler, sinon le jeu demandera qui.
            return next((c for c in found if c["id"] == speaker_id), None)
    if not found and not another and pronoun:
        found = candidates
    if not found:
        return None
    return (next((c for c in found if c["id"] in held), None)
            or next((c for c in found if c["id"] == speaker_id), None)
            or (found[0] if len(found) == 1 or found is not candidates else None))


def _bladed(clause: str) -> bool:
    return bool(re.search(rf"\b{_BLADE}\s+(?:sous|contre|sur)\b", clause, re.I))


def read(text: str, candidates: list[dict[str, Any]], speaker_id: str = "",
         held: set[str] | None = None, *, fighting: bool = False) -> tuple[str, dict[str, Any] | None]:
    """Renvoie (geste, cible) : 'seize', 'execute', 'attack', 'release', ou ('', None) si rien n'est sûr."""
    held = held or set()
    text = _THREAT_TAIL.sub("", text or "")
    spoken = affirmed_clauses(text)
    # « Attaque Marthe », « Planter ma dague… » : un ordre donné à son propre héros, en tête de phrase seulement.
    clauses = [c for i, c in enumerate(spoken) if (_ACTS.search(c) or (i == 0 and re.match(rf"(?:{_KILL}|{_HIT})", c, re.I)))
               and not _THREATENS.search(c) and not (_bladed(c) and threatens(c)) and not re.search(r"\bnous\s+(?:attaqu|frapp|tir|charg)\w*ent\b", c, re.I)]
    hostage = any(re.search(_HOSTAGE, c, re.I) for c in clauses)
    if hostage:
        for clause in clauses:
            target = _target(clause, _GRAB + r"|pren\w*|fai[st]\w*|gard\w*", candidates, speaker_id, set())
            if target and re.search(rf"\b(?:{_GRAB}|pren\w*|fai[st]\w*)", clause, re.I):
                return "seize", target
    for action, verb in (("attack", _KILL), ("attack", _HIT), ("seize", _GRAB), ("release", _FREE)):
        for i, clause in enumerate(clauses):
            if not re.search(rf"\b(?:{verb})", clause, re.I):
                continue
            pool = [c for c in candidates if c["id"] in held] if action == "release" else candidates
            context = clauses[i - 1] if i else text[:text.find(clause)]
            target = _target(clause, verb, pool, speaker_id, held if action != "seize" else set(), context)
            if target:
                if verb == _KILL and target["id"] in held:
                    return "execute", target
                return action, target
    if any(_GROUP_HIT.search(c) or _NEAREST.search(c) for c in clauses):
        # Une seule attaque par tour, dirigée vers un adversaire encore debout.
        group = [c for c in candidates if c["id"] not in held and (
            c.get("kind") == "enemy" if fighting else c.get("encounter_key"))]
        if group and len({c.get("encounter_key") for c in group}) == 1:
            return "attack", group[0]
    if fighting:
        # En plein combat, « je tire de nouveau » ou « je décapite un des gobelins » visent quelqu'un de libre.
        free = [c for c in candidates if c["id"] not in held]
        for clause in clauses:
            another = _ANOTHER.search(clause) and re.search(rf"\b(?:{_KILL}|{_HIT})", clause, re.I) and re.search(
                r"\b(?:un des deux|un autre|l['’]autre|les)\s*[.!]*$", clause, re.I)
            if free and (another or _BARE_HIT.search(clause)):
                others = [c for c in free if c["id"] != speaker_id] if another else []
                return "attack", (others or free)[0]
    return "", None


def weapon_named(text: str, inventory: list[dict[str, Any]]) -> str:
    """L'arme citée par le joueur, sinon rien (le moteur prend alors l'arme équipée)."""
    said = set(re.findall(r"\w{3,}", (text or "").casefold()))
    if said & {"flèche", "flèches", "fleche"} or any(w in said for w in ("tire", "tirer")):
        said.add("arc")
    for item in inventory:
        words = re.findall(r"\w{3,}", str(item.get("name", "")).casefold())
        if item.get("kind") == "weapon" and any(w in said or w.rstrip("s") in said for w in words if w != "des"):
            return str(item["name"])
    return ""
