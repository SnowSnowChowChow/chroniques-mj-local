"""Questions hors jeu : le joueur parle au MJ, pas à un personnage.

Rien de ce qui passe ici n'entre dans l'histoire : pas de message enregistré, pas de temps qui passe,
aucun PNJ qui répond. Les chiffres de la fiche sont lus dans la base, jamais devinés par le modèle.
"""
from __future__ import annotations

import re
from typing import Any

# « Est-ce que tu peux me dire… », « Dis-moi… » : politesses avant la vraie demande.
_POLITE = (
    r"^\W*(?:(?:ok|okay|bon|alors|euh|dis|attends?|et|s['’]il te pla[iî]t)\b[\s,.!]*)*"
    r"(?:est[- ]ce que\s+)?(?:(?:tu|vous)\s+(?:peux|peut|pourrais|pouvez|pourriez)\s+|(?:peux|pourrais)[- ]tu\s+|"
    r"(?:pouvez|pourriez)[- ]vous\s+)?(?:(?:me|nous)\s+)?(?:(?:dire|rappeler|redonner)\s+|(?:dis|rappelle)[- ]moi\s+)?"
)
_RE_EXPLICIT = re.compile(
    r"^\W*(?:(?:une?\s+)?(?:petite\s+)?question\s+(?:hors[- ](?:jeu|rp)|en\s+off|(?:au|pour\s+le)\s+(?:mj|ma[iî]tre\s+du\s+jeu))|"
    r"hors[- ](?:jeu|rp)|en\s+off|(?:(?:hey|dis|ok)\s+)?(?:mj|m\.j\.|ma[iî]tre\s+du\s+jeu))(?!\w)[\s,:;.!?-]*",
    re.IGNORECASE)
_RE_TELL_STORY = re.compile(
    _POLITE + r"(?:r[ée]p[èée]t\w*|racont\w*|r[ée]sum\w*|rappel\w*|r[ée]?expliqu\w*|refai\w*|redi\w*|fai\w*)\b.{0,40}"
    r"(?:\bl['’]histoire|\ble\s+sc[ée]nario|\bl['’]intrigue|\bla\s+situation|\bce\s+qui\s+s['’]est\s+pass[ée]|"
    r"\bdepuis\s+le\s+d[ée]but|\bun\s+r[ée]sum[ée])\b(?!\s+(?:de|du|des)\b|\s+d['’])",
    re.IGNORECASE)
_RE_LOST = re.compile(
    r"(?:o[ùu] (?:sommes[- ]nous|en sommes[- ]nous|est[- ]on|en est[- ]on|suis[- ]je)\b|on (?:en )?est o[ùu]\b|"
    r"que (?:nous |me )?reste[- ]t[- ]il [àa] faire|que (?:devons[- ]nous|doit[- ]on) faire|"
    r"quel(?:le)? est (?:notre|mon|ma) (?:objectif|but|mission|qu[êe]te))", re.IGNORECASE)
_RE_MY_SHEET = re.compile(
    _POLITE + r"(?:combien\s+(?:d['’]argent|d['’]or|de\s+(?:pi[èe]ces|pv|points?\s+de\s+vie|potions?|sous|sorts?|magie|emplacements?))\b.{0,20}"
    r"\b(?:me\s+reste|nous\s+reste|ai[- ]je|j['’]ai|on\s+a|a[- ]t[- ]on|poss[èe]de)|combien\s+(?:il\s+)?(?:me|nous)\s+reste|"
    r"(?:quels?|quelles?)\s+(?:objets?|armes?|affaires|sorts?)\s+(?:ai[- ]je|j['’]ai|(?:est[- ]ce\s+que\s+)?je\s+(?:connais|peux\s+lancer)|puis[- ]je\s+lancer)|"
    r"(?:qu['’]est[- ]ce\s+que|ce\s+que)\s+j['’]ai\s+(?:dans\s+mon\s+(?:sac|inventaire)|sur\s+moi)|"
    r"(?:quels?\s+sont\s+)?(?:mes|nos)\s+(?:sorts?|pv|points?\s+de\s+vie)\b\W*$)",
    re.IGNORECASE)
_RE_HINT = re.compile(
    r"\b(?:un\s+(?:petit\s+)?indice|une\s+piste|coup\s+de\s+pouce|bloqu[ée]e?s?|que\s+faire|quoi\s+faire|"
    r"comment\s+(?:avancer|on\s+avance))\b", re.IGNORECASE)
_RE_STORY = re.compile(
    r"\b(?:r[ée]sum\w*|l['’]histoire|le\s+sc[ée]nario|ce\s+qui\s+s['’]est\s+pass[ée]|depuis\s+le\s+d[ée]but|"
    r"rien\s+compris|comprends?\s+(?:rien|pas))\b", re.IGNORECASE)


def split_prefix(text: str) -> tuple[bool, str]:
    """« MJ, combien j'ai d'or ? » → (True, « combien j'ai d'or ? »)."""
    m = _RE_EXPLICIT.match(text or "")
    return (True, text[m.end():].strip() or text.strip()) if m else (False, (text or "").strip())


def classify(text: str, action_type: str = "narrative") -> str:
    """'' si la phrase appartient à l'histoire, sinon 'recap', 'where', 'hint' ou 'question'."""
    if action_type not in ("narrative", "ooc") or not (text or "").strip():
        return ""
    explicit, said = split_prefix(text)
    low = said.lower()
    if action_type == "ooc" or explicit or re.search(r"\bje parle au mj\b|\bhors[- ](?:jeu|rp)\b", low):
        if _RE_HINT.search(low):
            return "hint"
        if _RE_LOST.search(low):
            return "where"
        return "recap" if _RE_STORY.search(low) else "question"
    # Sans bouton ni « MJ, … » : seulement les phrases qui n'ont aucun sens dans la bouche du héros.
    if re.search(r"\b(?:donne[- ]moi un indice|indice mj|indice pour avancer)\b", low):
        return "hint"
    if _RE_TELL_STORY.match(low) or re.search(r"\bje (?:ne )?comprends? (?:pas|rien)(?: trop)? (?:[àa] )?l['’]histoire", low):
        return "recap"
    if len(low) < 110 and _RE_LOST.match(low):
        return "where"
    return "question" if len(low) < 160 and _RE_MY_SHEET.match(low) else ""


_TOPICS = {
    "gold": r"\b(?:argent|or|pi[èe]ces?|sous|bourse|monnaie|thunes?|fric)\b",
    "hp": r"\b(?:pv|points?\s+de\s+vie|vie|sant[ée]|bless[ée]\w*)\b",
    "bag": r"\b(?:inventaire|objets?|[ée]quipements?|sac|affaires|armes?|potions?|sur\s+moi)\b",
    "level": r"\b(?:niveau|xp|exp[ée]rience)\b",
    "magic": r"\b(?:sorts?|magie|emplacements?)\b",
    "time": r"\b(?:quelle\s+heure|quel\s+jour|l['’]heure)\b",
}
# Ces questions demandent une explication ou un avis : la fiche seule n'y répond pas.
_RE_NEEDS_THOUGHT = re.compile(
    r"\b(?:pourquoi|comment|prix|co[ûu]t\w*|achet\w*|assez|puis[- ]je|peut[- ]on|(?:je|on)\s+peu[xt]|si|r[èe]gles?|expliqu\w*|"
    r"sert|servent|qui|o[ùu]|trouv\w*|signifi\w*|veut\s+dire|diff[ée]rence|meilleure?s?|bailli|promis\w*|gagn\w*|perdu\w*|"
    r"[àa]\s+quoi|d[ée]g[âa]ts?|jet|d[ée]s)\b", re.IGNORECASE)


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def sheet_answer(snapshot: dict[str, Any], player: dict[str, Any] | None, question: str) -> str:
    """Réponse exacte et immédiate aux questions de fiche. '' s'il faut l'aide du modèle."""
    # « Quels sorts je peux lancer ? » se lit sur la fiche.
    question = re.sub(r"\b(?:je\s+peux|puis[- ]je)\s+lancer\b", "", question, flags=re.I)
    if not player or _RE_NEEDS_THOUGHT.search(question):
        return ""
    topics = [t for t, rx in _TOPICS.items() if re.search(rx, question, re.IGNORECASE)]
    if not topics:
        return ""
    if re.search(r"\betc\b|\bet\s+c[ae]t[ée]ra\b", question, re.IGNORECASE):
        topics = [*dict.fromkeys([*topics, "gold", "hp", "level", "bag"])]
    party = snapshot.get("players") or [player]
    named = [p for p in party if re.search(rf"\b{re.escape(p['name'].split()[0])}\b", question, re.IGNORECASE)]
    if re.search(r"\b(?:nous|nos|notre|on|groupe|[ée]quipe|chacun|tout\s+le\s+monde)\b", question, re.IGNORECASE):
        named = list(party)
    lines = []
    for p in named or [next((x for x in party if x["id"] == player["id"]), player)]:
        parts = []
        if "gold" in topics:
            parts.append(_count(int(p.get("gold") or 0), "pièce") + " d'or")
        if "hp" in topics:
            parts.append(f"{p['hp']} points de vie sur {p['hp_max']}")
        if "level" in topics:
            parts.append(f"niveau {p.get('level', 1)}, {p.get('xp', 0)} points d'expérience")
        if "bag" in topics:
            items = [i["name"] + (f" ×{i['quantity']}" if int(i.get("quantity") or 1) > 1 else "")
                     for i in p.get("inventory") or []]
            parts.append("dans le sac : " + (", ".join(items) or "rien"))
        if "magic" in topics:
            magic = p.get("magic") or {}
            left = [f"{s['left']} sur {s['max']} de niveau {s['level']}" for s in magic.get("slots") or []]
            free = [x["name"] for x in magic.get("powers") or [] if x["level"] == 0]
            paid = [x["name"] for x in magic.get("powers") or [] if x["level"]]
            parts += [f"emplacements de sorts, {', '.join(left)}"] if left else []
            parts += [f"sorts : {', '.join(paid)}"] if paid else []
            parts += [f"à volonté : {', '.join(free)}"] if free else []
            parts = parts or ["aucune magie"]
        if parts:
            lines.append(f"{p['name']} : {', '.join(parts)}.")
    if "time" in topics:
        camp = snapshot["campaign"]
        lines.append(f"Dans l'histoire, c'est le jour {camp['day']}, {camp.get('time_formatted') or camp['time_of_day']}.")
    return " ".join(lines)


SYSTEM = (
    "Tu es le Maître du Jeu et tu réponds HORS JEU à un joueur, en français, comme autour d'une table. "
    "Réponds d'abord exactement à sa question, en 1 à 4 phrases simples, en le tutoyant. "
    "Ce n'est pas une scène : aucun personnage ne parle, rien ne se passe, l'histoire n'avance pas. "
    "Utilise uniquement les informations ci-dessous, sans inventer de chiffre, d'objet ni de règle. "
    "Si les héros ne connaissent pas encore la réponse, dis-le sans donner d'autre détail. "
    "Aucune balise, aucun emoji, aucun mot anglais."
)
RULES = (
    "Action risquée : dé à 20 faces + bonus, à comparer à une difficulté ; 20 = réussite critique, 1 = échec critique. "
    "Attaque : dé à 20 faces + bonus contre la classe d'armure (CA). Les combats se jouent chacun son tour. "
    "Repos court : les dés de vie rendent une partie des points de vie. Nuit complète : tous les points de vie et tous les sorts. Un tour de magie est à volonté, un autre sort coûte un emplacement de son niveau. Le temps qui passe et les échecs font avancer les menaces. "
    "À 0 point de vie, un héros est inconscient jusqu'à ce qu'on le soigne. "
    "Boutons de la table : Annuler le tour, Repos, Résumé MJ, Indice MJ."
)


def question_prompt(public: dict[str, Any], player: dict[str, Any] | None, question: str,
                    promises: list[str], previous: list[tuple[str, str]]) -> str:
    """Contexte du modèle. `public` doit être l'état déjà filtré pour les joueurs : aucun secret n'entre ici."""
    camp, here = public["campaign"], public.get("current_location") or {}
    places = {l["id"]: l["name"] for l in public.get("locations") or []}

    def hero(p: dict[str, Any]) -> str:
        bag = ", ".join(f"{i['name']} ×{i.get('quantity', 1)}" for i in p.get("inventory") or []) or "rien"
        stats = ", ".join(f"{k} {v}" for k, v in (p.get("stats") or {}).items())
        return (f"- {p['name']}, {p.get('race', '')} {p.get('archetype', '')}, niveau {p.get('level', 1)} : {p['hp']}/{p['hp_max']} PV, "
                f"CA {p.get('ac', '?')}, {p.get('gold', 0)} pièces d'or, {p.get('xp', 0)} XP ; {stats} ; "
                f"états : {', '.join(p.get('conditions') or []) or 'aucun'} ; objets : {bag}")

    people = [f"{n['name']} ({n.get('role', '')}, {places.get(n.get('location_id'), 'lieu inconnu')})"
              + (f", secret appris : {n['secrets']}" if n.get("secret_revealed") and n.get("secrets") else "")
              for n in public.get("npcs") or [] if n.get("met_by_party") or n.get("location_id") == here.get("id")]
    clues = [c.get("text", "") for c in (public.get("director") or {}).get("clues_found") or []]
    quests = [f"{q['title']} ({q.get('status')}) : {q.get('description', '')}" for q in public.get("quests") or []]
    talk = [f"{m.get('speaker_name')}: {m.get('text', '')[:260]}" for m in (public.get("messages") or [])[-10:]]
    before = [f"Question : {q}\nRéponse : {a}" for q, a in previous]
    nl = "\n"
    return f"""RÈGLES : {RULES}
PARTIE : {camp['title']}. {camp.get('pitch', '')}
MOMENT : jour {camp['day']}, {camp.get('time_formatted') or camp['time_of_day']}. LIEU : {here.get('name', 'inconnu')}. SORTIES : {', '.join(places[c] for c in here.get('connections') or [] if c in places) or 'aucune'}.
HÉROS :
{nl.join(hero(p) for p in public.get('players') or [])}
QUÊTES : {' | '.join(quests) or 'aucune'}
INDICES TROUVÉS : {' | '.join(clues) or 'aucun'}
PERSONNAGES CONNUS : {' | '.join(people) or 'aucun'}
PROMESSES DU JOUEUR : {' | '.join(promises) or 'aucune'}
CHRONIQUE : {camp.get('campaign_recap') or '(début de partie)'}
DERNIÈRES RÉPLIQUES :
{nl.join(talk) or '(aucune)'}
QUESTIONS HORS JEU PRÉCÉDENTES :
{nl.join(before) or '(aucune)'}

QUESTION HORS JEU DE {(player or {}).get('name', 'ce joueur')} : {question}"""
