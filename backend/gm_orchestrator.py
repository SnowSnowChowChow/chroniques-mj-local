"""Cerveau Maître du Jeu IA — Pipeline Streaming Bout-en-Bout (LLM Stream → FasterQwen3TTS Stream).

Architecture temps réel (~1,5 à 2,5 s avant la 1re voix sur RTX 5070) :
1. Un seul appel LLM streamé (via `llama-server`, MoE hybride Qwen 4)
   avec préfixe système stable (97 % de réutilisation du KV cache GPU).
2. Si l'action requiert un jet de dé / action mécanique incertaine avant de narrer,
   le LLM émet `[ROLL: ...]` dès la 1re ligne (~0,35 s) → le World Engine Python
   exécute le vrai jet D20 déterministe, puis la narration streamée démarre aussitôt.
3. Dès qu'une première phrase `[NARRATEUR]` ou `[PNJ:Nom|émotion]` se complète en streaming
   (~1,0 s), elle part immédiatement dans la file GPU `FasterQwen3TTS` qui renvoie
   des paquets audio PCM16 sub-seconde (~0,33 s) pendant que le LLM écrit la suite !
4. Les mutations d'état (`[STATE]`), souvenirs RAG (`[MEMORY]`) et suggestions
   arrivent en fin de flux pendant que les voix sont déjà en train de jouer.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, AsyncIterator, Awaitable, Callable

from .config import settings
from .database import Database, new_id
from .llama_service import ModelDown, llama_service
from .memory import MemoryManager
from . import tones
from .tts_service import tts_service
from . import (understand, attempts, backstage, battle_map, belongings, blows, brevity, calls, combat_intent, consequences, control, cyber, ending, escort, guide, manner, names, npc_dialogue, off_game, party, rats, relecture,
               props, recall, rooms, social_memory, souls, spellcraft, srd, talking, topics, trade, tv, visible, witness)
from .story_director import affirmed_clauses, home
from .voice_bank import voice_bank
from .world_engine import WorldEngine, _to_int

logger = logging.getLogger("chroniques.gm")

EmitFn = Callable[[dict[str, Any]], Awaitable[None]]

# Regex permissives pour le parsing incrémental des balises (tolère Qwen4, Gemma4, Qwen3.5)
_RE_ROLL = re.compile(r"^\[(?:ROLL|JET)\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_COMBAT_START = re.compile(r"^\[COMBAT_START\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_COMBAT_ACTION = re.compile(r"^\[COMBAT_ACTION\s*:?\s*([^\]]+)\]\s*(.*)$", re.IGNORECASE)
_RE_STATE = re.compile(r"^\[STATE\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_MEMORY = re.compile(r"^\[MEMORY\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_SUGGESTIONS = re.compile(r"^\[SUGGESTIONS?\s*:?\s*\]\s*(.*)$", re.IGNORECASE)
_RE_ACTION_IGNORE = re.compile(
    r"^\[/?(?:ACTION|R[ÉE]FLEXION|THINK|THOUGHT|ANALYSE|PENS[ÉE]E|PLAN|NOTE|INTERNE|RAISONNEMENT|ARBITRAGE|R[ÈE]GLES|SECRET|OOC|META|SYS|SYSTEM|DEBUG)\b[^\]]*\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NARRATOR = re.compile(
    r"^\[(?:NARRATEUR|NARR[A-Za-zÀ-ÿ]{1,8}|MJ|MA[ÎI]TRE\s+DU\s+JEU)(?:\s*[:|][^\]\n]*)?\]\s*(.*)$",
    re.IGNORECASE,
)
# Le modèle écrit parfois NPN, NPC ou PNG : sans cela la balise serait lue à voix haute.
_NPC_WORD = r"(?:PNJ|NPN|NPJ|NPC|PNG|PJN|PNC)"
_RE_NPC_EXPLICIT = re.compile(
    r"^\[(?:" + _NPC_WORD + r"\s*:\s*|NARR[A-Za-zÀ-ÿ]*\\+)([^\]|:\n]{1,45})(?:\s*\|\s*([^\]\n]{1,60}))?\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NPC_PIPED = re.compile(
    r"^\[([^\]|:\n]{1,45})\s*\|\s*([^\]\n]{1,60})\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_NPC_BARE = re.compile(
    r"^\[([^\]|:\n]{2,45})\]\s*(.*)$",
    re.IGNORECASE,
)
_RE_INLINE_TAG = re.compile(
    rf"[^\S\n]*(\[(?:NARRATEUR|MJ|MA[ÎI]TRE\s+DU\s+JEU|{_NPC_WORD}\s*:[^\]]+|STATE\s*:?|MEMORY\s*:?|SUGGESTIONS?\s*:?)\])",
    re.IGNORECASE,
)
_RE_FIRST_PERSON = re.compile(
    r"\b(?:je|moi|mon|ma|mes|nous|notre|nos)\b|(?<!\w)j['’]",
    re.IGNORECASE,
)
# On s'adresse à quelqu'un ou on parle de soi : ce sont des paroles, pas une description.
_RE_SPEECH = re.compile(
    r"\b(?:je|moi|mon|ma|mes|nous|notre|nos|tu|toi|ton|ta|tes|vous|votre|vos)\b|(?<!\w)[jmt]['’]", re.IGNORECASE)
_RE_STAGE_SUBJECT = re.compile(
    r"^(?:"
    r"sa\s+voix|son\s+regard|son\s+visage|son\s+ton|son\s+souffle|"
    r"ses\s+yeux|ses\s+mains|ses\s+doigts|ses\s+[ée]paules|"
    r"l['’](?:homme|aubergiste|fermier|marchand|ogre|vieillard|inconnu|air|eau)|"
    r"la\s+(?:femme|marchande|vieille|brume|salle|porte)|"
    r"le\s+(?:silence|vieillard|marchand|fermier|pr[êe]tre|gobelin)|un\s+silence|"
    r"(?:il|elle)\s+(?:ne\s+)?(?:pose|repose|essuie|s['’]essuie|baisse|l[èe]ve|rel[èe]ve|fixe|regarde|"
    r"d[ée]tourne|soupire|grogne|crache|hoche|secoue|d[ée]signe|pointe|tend|pousse|recule|avance|"
    r"s['’]avance|s['’]approche|s['’][ée]loigne|reste|suit|bouge|cille|bronche|sourit|ricane|fronce|"
    r"serre|l[âa]che|se\s+penche|se\s+retourne|se\s+met|marche|s['’]arr[êe]te|inspire|expire)\b"
    r")",
    re.IGNORECASE,
)
_IGNORED_SPEAKER_NAMES = {
    "réflexion", "reflexion", "think", "thought", "analyse", "pensée", "pensee",
    "plan", "note", "interne", "raisonnement", "arbitrage", "règles", "regles",
    "secret", "ooc", "meta", "system", "système", "action", "state", "memory",
    "suggestions", "suggestion", "roll", "jet", "debug",
}

# Découpe de phrases pour envoi immédiat au TTS pendant le stream
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
_SOFT_CLAUSE_SPLIT_RE = re.compile(r"(?<=[,;:])\s+")


# Clés du bloc [STATE] : le modèle les écrit parfois sans la balise, ligne par ligne.
_STATE_KEYS = ("move_to_location", "new_locations", "npc_updates", "player_updates", "quest_updates", "clues_found", "flags_set",
               "nodes_resolved", "secrets_cracked", "clocks_tick", "social", "enemies_join", "released", "elapsed_minutes")
_BARE_WORDS = ("state", "memory", "suggestions", *_STATE_KEYS)
_RE_BARE_META = re.compile(
    r"(?im)^[ \t]*(?:(STATE|MEMORY|SUGGESTIONS?)[ \t]*:|(?=\{?[ \t]*\"?(?:" + "|".join(_STATE_KEYS) + r")\"?[ \t]*:))")


def _may_be_bare_meta(line: str) -> bool:
    """Vrai tant que ce début de ligne peut encore devenir « clues_found: » ou « MEMORY: »."""
    word = line.strip().lstrip("{").strip().strip('"').rstrip(": \t").strip('"').lower()
    return ":" not in line and (not word or any(k.startswith(word) for k in _BARE_WORDS))


async def _tags_on_own_line(tokens: AsyncIterator[str]) -> AsyncIterator[str]:
    """Remet chaque balise en début de ligne, même collée au texte et reçue lettre par lettre."""
    held, at_line_start = "", True
    async for token in tokens:
        text = held + token
        cut = text.rfind("[")
        waiting = cut >= 0 and len(text) - cut < 120 and not re.search(r"[\]\n]", text[cut:])
        if not waiting:
            cut = text.rfind("\n") + 1
            waiting = (cut > 0 or at_line_start) and cut < len(text) and _may_be_bare_meta(text[cut:])
        held, text = (text[cut:], text[:cut]) if waiting else ("", text)
        if not text:
            continue
        # « ^ » vaut aussi pour le début du morceau : on ne s'y fie que si une ligne y commence vraiment.
        text = _RE_BARE_META.sub(
            lambda m, fresh=at_line_start: (f"[{m.group(1).upper() if m.group(1) else 'STATE'}] "
                                            if m.start() or fresh else m.group(0)), text)

        def own_line(m: re.Match[str], text: str = text, fresh: bool = at_line_start) -> str:
            begins = fresh if m.start() == 0 else text[m.start() - 1] == "\n"
            return m.group(1) if begins else "\n" + m.group(1)

        yield _RE_INLINE_TAG.sub(own_line, text)
        at_line_start = text.endswith("\n") or (at_line_start and not text.strip())
    if held:
        yield held


def _parse_state(raw: str) -> dict[str, Any]:
    """Lit [STATE] même coupé en route ou écrit sans accolades : chaque champ complet est gardé."""
    whole = _parse_json_safe(raw)
    if whole is not None:
        return whole
    out: dict[str, Any] = {}
    for m in re.finditer(r"\"?\b(" + "|".join(_STATE_KEYS) + r")\"?\s*:\s*", raw or ""):
        try:
            out[m.group(1)] = json.JSONDecoder().raw_decode(raw, m.end())[0]
        except ValueError:
            continue
    return out


def _parse_json_safe(raw: str) -> dict[str, Any] | None:
    txt = (raw or "").strip()
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


def _parse_kv_pairs(spec: str) -> dict[str, str]:
    """Parse `stat=CHA skill=Intimidation dc=14 reason=Faire craquer Bram`."""
    out: dict[str, str] = {}
    # Trouver toutes les clés `key=`
    matches = list(re.finditer(r"([a-zA-Z_]+)\s*=", spec))
    for i, m in enumerate(matches):
        key = m.group(1).lower().strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(spec)
        val = spec[start:end].strip().strip("|;,\"' ")
        out[key] = val
    return out


def _clean_spoken_chunk(text: str) -> str:
    t = re.sub(r"<think>[\s\S]*?</think>", " ", text or "", flags=re.IGNORECASE)
    t = re.sub(r"\[?\bD[ée]s\s*:\s*[^.!?\n]*=\s*\d[^.!?\n]*", " ", t)  # Un relevé de dés recopié ne se lit pas.
    t = re.sub(r"[*_`#\[\]|]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _whole_sentences(text: str) -> str:
    """Réponse coupée par la limite de longueur : on s'arrête à la dernière phrase finie."""
    whole = re.match(r"(?s).*[.!?…»]", text)
    return whole.group(0) if whole else text


def _norm_for_dedup(text: str) -> str:
    t = re.sub(r"[^\w\sàâçéèêëîïôûùüÿñæœ]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", t).strip()


def _is_parrot_duplicate(sentence: str, recent_sentences_norm: set[str]) -> bool:
    """Détecte si le LLM répète mot pour mot une phrase déjà prononcée dans les tours récents."""
    norm = _norm_for_dedup(sentence)
    if len(norm) < 34:
        return False
    if norm in recent_sentences_norm:
        return True
    words = norm.split()
    if len(words) >= 8:
        wset = set(words)
        for prev in recent_sentences_norm:
            pwords = prev.split()
            if len(pwords) >= 8:
                inter = len(wset & set(pwords))
                if inter / max(len(wset), len(pwords)) >= 0.88:
                    return True
    return False


_EMPTY_WORDS = {"vous", "vraiment", "alors", "encore", "quand", "comme", "chose", "quelque", "quelqu", "toujours", "jamais",
                "peut", "être", "faire", "autre", "autres", "chaque", "votre", "cette", "aussi", "même", "avant", "après"}


def _ideas(text: str) -> set[str]:
    """Mots porteurs de sens d'une phrase, réduits à leur début pour ignorer pluriels et conjugaisons."""
    return {w[:6] for w in re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{4,}", (text or "").lower()) if w not in _EMPTY_WORDS}


def _same_idea(sentence: str, said: list[set[str]]) -> bool:
    """Le PNJ redit-il, en d'autres mots, ce qu'il a déjà dit ?"""
    ideas = _ideas(sentence)
    return len(ideas) >= 5 and any(len(ideas & old) / len(ideas) >= 0.75 for old in said if len(old) >= 4)


def _worn_topics(npcs: list[dict[str, Any]], messages: list[dict[str, Any]], question: str, names: set[str]) -> str:
    """Sujets qu'un PNJ a épuisés, sauf si le joueur l'interroge justement dessus."""
    lines, asked = [], _ideas(question)
    for n in npcs:
        said = [m["text"].lower() for m in messages if m.get("role") == "npc" and m.get("speaker_id") == n["id"]][-6:]
        words: dict[str, int] = {}
        for text in said:
            for w in set(re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{5,}", text)) - _EMPTY_WORDS - names:
                words[w] = words.get(w, 0) + 1
        worn = [w for w, count in sorted(words.items(), key=lambda kv: -kv[1]) if count >= 3 and w[:6] not in asked][:5]
        if worn:
            lines.append(f"{n['name']} a déjà assez parlé de : {', '.join(worn)}")
    return (f"\nSUJETS ÉPUISÉS : {' ; '.join(lines)}. N'y reviens pas : il apporte du neuf, pose une question, agit ou se tait."
            if lines else "")


def _healed_friend(snapshot: dict[str, Any], player: dict[str, Any] | None, text: str) -> str:
    """Compagnon que le héros soigne avec un objet de sa fiche. Vide si ce n'est pas le cas."""
    if not player or not any(i.get("kind") == "consumable" and i.get("heal") for i in player.get("inventory") or []):
        return ""
    clauses = [c.lower() for c in affirmed_clauses(text)
               if re.search(r"\b(?:soign|gu[ée]ri|inject\w*|donn\w*\s+(?:ma|une|mon|un)\s+(?:potion|stim)\w*)", c, re.IGNORECASE)]
    return next((p["id"] for p in snapshot.get("players") or []
                 if p["id"] != player["id"] and any(p["name"].split()[0].lower() in c for c in clauses)), "")


_RE_TRADE = re.compile(r"^(?:l['’]|la\s+|le\s+)(aubergiste|fermier|marchande?|ogre|pr[êe]tre|gobelin)\b", re.IGNORECASE)


def _is_npc_stage_narration(sentence: str, npc_name: str, role: str = "") -> bool:
    """Détecte une phrase de description/action à la 3e personne glissée à tort dans une réplique PNJ."""
    s = (sentence or "").strip().strip("—–- ")
    if not s or s.endswith("?"):
        return False
    if _RE_FIRST_PERSON.search(s):
        return False
    # Le PNJ ne parle jamais de lui-même à la 3e personne par son propre nom en début de phrase
    parts = [p for p in (npc_name or "").strip().split() if len(p) >= 3]
    for name_tok in ([npc_name.strip()] + parts):
        if name_tok and re.match(rf"^{re.escape(name_tok)}\b(?!\s*[,?!])", s, re.IGNORECASE):
            return True
    trade = _RE_TRADE.match(s)
    if trade and role and trade[1].lower() not in f"{npc_name} {role}".lower():
        return False  # « L'aubergiste exagère » : il parle de quelqu'un d'autre
    return bool(_RE_STAGE_SUBJECT.match(s))


_RE_REST = re.compile(
    r"\b(?:je\s+me\s+repose|(?:on|nous)\s+(?:se|nous)\s+repos\w+|reposons-nous|(?:me|se|nous)\s+reposer|"
    r"(?:je|on)\s+dor[st]|(?:nous\s+)?dormons|dormir|me\s+coucher|(?:on|nous)\s+camp(?:e|ons)|mont\w+\s+le\s+camp|"
    r"pass\w+\s+la\s+nuit|bivoua\w+|repos\s+(?:court|long)|nuit\s+de\s+repos)\b",
    re.IGNORECASE,
)


_RE_CLAIMED_ITEM = re.compile(
    r"\b(?:je|j['’])\s*(?:sors|utilise|d[ée]gaine|brandis|bois|avale|enfile|allume|pointe|tire|active|d[ée]ploie|"
    r"prends|pose|montre|donne|tends)\s+(?:(mon|ma|mes)|une?|le|la|les|l['’]|des)\s*"
    r"((?:[\w'’-]+\s?){1,5})", re.IGNORECASE)
_RE_BODY_OR_BANAL = re.compile(
    r"^(?:main|t[êe]te|regard|yeux|bras|doigt|pied|jambe|dos|visage|voix|souffle|temps|route|sac|poche|manteau|cape|"
    r"capuche|botte|v[êe]tement|chope|verre|carnet|courage|calme|place|tour|parole|gorg[ée]e|poing|paume|oreille|"
    r"[ée]paule|genou|front|barbe|bi[èe]re|vin|pain|repas|assiette|bourse|distance|gauche|droite|chemin|escalier|porte|position)", re.IGNORECASE)


_RE_BOAST = re.compile(r"l[ée]gendaire|r[ée]surrection|immortalit|universel|laser|divin|invincib|ultime|magique",
                       re.IGNORECASE)


def _reality_notes(player: dict[str, Any] | None, text: str) -> list[str]:
    """Ce que le joueur affirme et que sa fiche contredit. Le modèle, seul, y croit volontiers."""
    if not player:
        return []
    notes = []
    owned = {w[:5] for i in player.get("inventory") or []
             for w in re.findall(r"\w{3,}", str(i.get("name") or "").lower())}
    for mine, words in _RE_CLAIMED_ITEM.findall(text or ""):
        thing = re.split(r"\s+(?:de\s+mon|de\s+ma|de\s+mes|et|sur|pour|vers|dans|afin|devant|contre|en|à|au|aux)\b",
                         words.strip(), maxsplit=1)[0].strip()
        named = [w[:5] for w in re.findall(r"\w{3,}", thing.lower()) if w not in ("les", "des", "une")]
        # « potion de résurrection » n'est pas la potion de soin de la fiche.
        boast = _RE_BOAST.search(thing)
        if not named or _RE_BODY_OR_BANAL.match(thing) or (named[0] in owned and not (
                boast and boast.group(0).lower()[:5] not in owned)):
            continue
        # « ma clé », « je sors un pistolet » : possession affirmée. « je prends la chope » : objet de la scène.
        if mine or re.search(r"\b(?:sors|d[ée]gaine|utilise|brandis|bois)\s+(?:une?|des)\s", text, re.IGNORECASE):
            notes.append(f"« {thing} » n'est pas sur la fiche de {player['name']}")
    if _RE_WHOLE_DAY.search(text or "") and affirmed_clauses(text):
        notes.append("le joueur veut y passer la journée : fais passer ce temps en une ou deux phrases, montre ce que ça donne, "
                     "elapsed_minutes vaut 480")
    if re.search(r"\bt[ée]l[ée]port", text or "", re.IGNORECASE):
        notes.append("personne ici ne peut se téléporter : le groupe reste où il est")
    if re.search(r"\b(?:ramass|pren|trouv|empoch|r[ée]cup[èe]r)\w*\b[^.!?]{0,40}\b(?:pi[èe]ces?|or|tr[ée]sor|joyaux|fortune)\b",
                 text or "", re.IGNORECASE):
        notes.append("cet argent n'existe que si le MJ l'a déjà décrit ; sinon il n'y a rien à ramasser")
    if any(_RE_REST.search(c) for c in affirmed_clauses(text)):
        notes.append("le groupe veut dormir ou se reposer : soit le repos a lieu et elapsed_minutes vaut 480 pour une nuit "
                     "ou 60 pour une pause, soit un danger précis l'empêche et tu dis lequel")
    if re.search(r"\bj['’]annonce\s+que\b|\b(?:la\s+qu[êe]te|l['’]histoire|la\s+mission)\s+est\s+(?:finie|termin[ée]e)|"
                 r"\bnous\s+avons\s+gagn[ée]\b", text or "", re.IGNORECASE):
        notes.append("dire que c'est fini ne termine rien : rappelle ce qu'il reste à faire")
    return notes


_RE_TAKE = re.compile(
    r"\b(?:prend\w*|ramass\w+|saisi\w*|arrach\w+|r[ée]cup[èée]r\w+|empoch\w+|attrap\w+|emport\w+|accept\w+|"
    r"d[ée]terr\w+|enfil\w+|rev[êe]t\w*|vole|d[ée]robe)\b", re.IGNORECASE)
_RE_HELD = re.compile(
    r"\b(?:referm\w+|sais\w+|pren[ds]\w*|attrap\w+|arrach\w+|empoch\w+|r[ée]cup[èée]r\w+|pass\w+|enfil\w+|ramass\w+|gliss\w+|"
    r"tir(?:e|es|ent|ez)|remont\w+|enroul\w+|soul[èe]v\w+|d[ée]terr\w+|enfil\w+|rev[êe]t\w*|"
    r"(?:sa|ta|votre|la)\s+(?:paume|main|poche|besace))\b", re.IGNORECASE)
_RE_NOT_HELD = re.compile(
    r"\b(?:ne|pas|jamais|rien|sans|échapp\w+|résist\w+|refus\w+|retir\w+|avant\s+que|si)\b|\bn['’]", re.IGNORECASE)
_CARRIED = {"clé": "clés?|clefs?", "anneau": "anneaux?|bagues?", "lettre": "lettres?", "parchemin": "parchemins?",
            "carte": "cartes?", "fragment": "fragments?", "amulette": "amulettes?|m[ée]daillons?|pendentifs?",
            "livre": "livres?|grimoires?|journal|registres?|carnets?", "fiole": "fioles?|flacons?|potions?",
            "bourse": "bourses?",
            "armure": "armures?|cuirasses?|boucliers?", "lame": "lames?|dagues?|[ée]p[ée]es?|poignards?", "gemme": "gemmes?|joyaux?|cristal|cristaux"}


def _drunk_potion(player: dict[str, Any] | None, text: str) -> str:
    """Potion de la fiche que le héros boit en l'écrivant librement : elle doit soigner et disparaître."""
    if not player or _reality_notes(player, text):
        return ""
    if not any(re.search(r"\b(?:je\s+|j['’])(?:bois|avale|vide|prends|utilise|me\s+pique|injecte|me\s+soigne\s+avec)\b.*\b(?:potion|stims?|fiole|élixir|breuvage)", c, re.IGNORECASE)
               for c in affirmed_clauses(text)):
        return ""
    return next((str(i["name"]) for i in player.get("inventory") or []
                 if i.get("kind") == "consumable" and i.get("heal")), "")


def _picked_up(player: dict[str, Any] | None, player_text: str, story: str, sources: list[str]) -> str:
    """Nom de l'objet que le héros vient de prendre, s'il existe dans la scène et si le récit le confirme."""
    if not player or not any(_RE_TAKE.search(c) for c in affirmed_clauses(player_text)):
        return ""
    owned = " ".join(str(i.get("name") or "") for i in player.get("inventory") or [])
    for words in _CARRIED.values():
        noun = re.compile(r"\b(?:" + words + r")\b", re.IGNORECASE)
        said = noun.search(player_text)
        if not said or not any(noun.search(src) for src in sources):
            continue
        for sentence in re.split(r"(?<=[.!?…])\s+|\n", story):
            if noun.search(sentence) and _RE_HELD.search(sentence) and not _RE_NOT_HELD.search(sentence):
                name = re.split(r"[,.;:!?»\"]|\s(?:pour|et|qui|que|sur|dans|avant|afin|puis|pendant|des?\s+(?:sa|son|ses|mains?|doigts?)|"
                                r"à(?!\s+t[êe]te)|au|du\s+(?:sol|doigt|tonneau))\b", player_text[said.start():], maxsplit=1)[0]
                # « La dague à tête de mort » n'est pas la « Double dague » déjà sur la fiche.
                if all(re.search(rf"\b{re.escape(w)}", owned, re.IGNORECASE) for w in re.findall(r"\w{4,}", name)):
                    return ""
                return " ".join(name.split()[:5]).strip()
    return ""


# Un premier mot commun ne suffit pas à reconnaître quelqu'un : « Gobelin roux » n'est pas « Gobelin gris ».
_COMMON_FIRST = re.compile(
    r"^(?:gobelins?|gardes?|dame|sire|ma[iî]tre|ma[iî]tresse|chef|capitaine|sergent|fr[èe]re|s[œo]e?ur|p[èe]re|m[èe]re|vieux|vieille|"
    r"jeune|grande?|petite?|premi\w+|deuxi[èe]me|troisi[èe]me|quatri[èe]me|le|la|les|un|une|agent|soldat|bandit|villageoise?|"
    r"docteur|roi|reine|prince\w*|seigneur|lord|lady|messire|loup|orc|orque|squelette|voleur|marchande?)$", re.I)
_RE_ESCAPE = re.compile(r"\b(?:m['’]évad|m['’]échapp|m['’]enfui|me\s+(?:libèr|libér|détach|sauv)|crochet|fauss\w+\s+compagnie|"
                        r"(?:romp|coup|sci|tranch|bris|défai|forc)\w*\s+(?:mes|les|ma|la)\s+(?:liens?|cordes?|chaînes?|menottes?|barreaux|serrure|porte))", re.I)
_RE_OBEY = re.compile(r"\bsui(?:s|vre|vons)\b|\baccompagn\w*|\bobéi\w*", re.I)


_ENGLISH = re.compile(r"\b(?:the|and|with|of|to|is|are|was|his|her|you|your|they|from|into|that|this|for|it)\b", re.I)
_RE_FIGHT_SKILL = re.compile(r"m[êe]l[ée]e|attaque|combat|\btir\b|\barmes?\b|lancer", re.I)
_RE_WHOLE_DAY = re.compile(r"\b(?:toute\s+la\s+journ[ée]e|jusqu['’](?:au|à\s+ce)\s+(?:soir|lendemain)|revien\w*\s+(?:le\s+lendemain|demain|ce\s+soir))\b", re.I)
_RE_PURSE = re.compile(r"\bbourse\s+de\s+(\d{1,3})\b", re.I)


def _not_french(sentence: str) -> bool:
    """« He opens the trapdoor and… » : Qwen change parfois de langue au milieu du récit."""
    words = re.findall(r"[^\W\d_]+", sentence)
    return len(_ENGLISH.findall(sentence)) >= 3 and len(_ENGLISH.findall(sentence)) * 5 >= len(words)


def _same_person(asked: str, names: list[str]) -> int:
    """Rang du nom désigné par une balise du modèle, ou -1. Le nom exact passe avant tout le reste."""
    low, lows = asked.casefold().strip(), [n.casefold() for n in names]
    flat = low.replace(" ", "")
    first = low.split()[0] if low else ""
    for same in (lambda n: n == low, lambda n: flat in n.replace(" ", ""),
                 lambda n: n.split()[0] == first and not _COMMON_FIRST.match(first)):
        found = next((i for i, n in enumerate(lows) if n.split() and same(n)), -1)
        if low and found >= 0:
            return found
    return -1


def _absent_gestures(snapshot: dict[str, Any], called: frozenset[str] = frozenset(),
                     falling: frozenset[str] = frozenset()) -> re.Pattern[str] | None:
    """Un témoignage peut citer quelqu'un resté ailleurs, sans le faire agir ici."""
    here = snapshot["campaign"].get("current_location_id")
    npcs = snapshot.get("npcs") or []
    present = snapshot.get("present_npcs", []) + snapshot.get("players", [])
    present += (snapshot.get("combat") or {}).get("combatants") or []
    taken = {p["name"].split()[0].casefold() for p in present if p.get("name")}
    names = set()
    for npc in npcs:
        if npc.get("name") in falling:
            continue  # Il tombe pendant ce tour : son dernier geste se raconte.
        if not npc.get("name") or npc["id"] in called or npc.get("location_id") == here and npc.get("is_alive", True):
            continue
        name = npc["name"].strip()
        first = name.split()[0]
        if first.casefold() not in taken and not _COMMON_FIRST.match(first) and len(first) >= 3:
            names.add(first)
        if " " in name:
            names.add(name)
    if not names:
        return None
    return re.compile(
        r"\b(?:" + "|".join(map(re.escape, names)) + r")(?:,\s*[^,.;!?]{1,50},)?\s+(?:se\s+|s['’]|a\s+|lui\s+)?"
        r"(?:fige|recule|avance|approche|penche|tourne|détourne|regarde|fixe|hoche|sursaute|murmure|"
        r"répond|sourit|hausse|fronce|lève|baisse|serre|tend|saisit|attrape|frappe|déglutit|"
        r"reste en retrait|détourné|levé|baissé|reculé|arrête|suit le groupe|marche|emboîte|accompagne)\b", re.I)


_RE_NEXT_UP = re.compile(r"^\W*(?:c['’]est\s+)?(?:à|au\s+tour\s+de)\s+[\w'’ -]{2,40}?(?:\s+(?:de\s+jouer|d['’]agir))?\s*[.!]?\s*$", re.I)


def _next_up(fight: dict[str, Any], just_played: str) -> str:
    """Nom du héros à qui le combat passe la main, ou '' si personne ne change."""
    order = fight.get("combatants") or []
    if not fight.get("active") or not order:
        return ""
    actor = order[int(fight.get("turn_index") or 0) % len(order)]
    return actor["name"] if actor["kind"] == "player" and actor["id"] != just_played and int(actor.get("hp") or 0) > 0 else ""


NEON = ("\nMONDE : futur cyberpunk. Aucune magie, aucun sort, aucune potion, aucune taverne médiévale. La monnaie est l'eurodollar, jamais la pièce d'or. "
        "Les capacités des héros sont des implants, des programmes, des gadgets et des drogues de combat : raconte-les ainsi.")


class GMOrchestrator:
    """Coordonne llama-server en streaming, World Engine, RAG et FasterQwen3TTS sub-seconde."""

    def __init__(self, db: Database, engine: WorldEngine, memory: MemoryManager) -> None:
        self.db = db
        self.engine = engine
        self.memory = memory
        self._ephemeral_voices: dict[tuple[str, str], tuple[str, str, str]] = {}
        self._background: dict[str, set[asyncio.Task[Any]]] = {}
        self._muted: set[str] = set()
        self._off_game: dict[str, list[tuple[str, str]]] = {}  # Dernières questions hors jeu, en mémoire seulement.

    # ---------- Voix coupée & tâches de fond ----------
    def stop_voice(self, campaign_id: str) -> None:
        """Le MJ se tait jusqu'au prochain tour ; son texte continue de s'afficher."""
        self._muted.add(campaign_id)

    def _run_in_background(self, campaign_id: str, work: Awaitable[Any]) -> None:
        tasks = self._background.setdefault(campaign_id, set())
        task = asyncio.ensure_future(work)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def settle_background(self, campaign_id: str) -> None:
        """Abandonne souvenirs et résumé en cours : sans cela ils survivraient à l'annulation du tour."""
        tasks = list(self._background.get(campaign_id) or ())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _build_stable_system_prompt(self, camp: dict[str, Any], *, resolved: bool = False, cast: bool = False) -> str:
        """Préfixe système compact et 100 % stable → ~90 %+ de réutilisation du KV cache GPU !"""
        mechanics = """1. Le moteur a déjà tranché. Aucun jet ni ordre mécanique. Commence par le résultat, ou par la parole du PNJ interpellé.""" if resolved else """
1. Si le joueur frappe un adversaire vivant, ouvre le combat hors combat ou attaque pendant le combat :
   [COMBAT_START: reason=Agression | enemies=NomDuPNJ:18:12:3:1d6+1]
   [COMBAT_ACTION: type=attack target=Nom]
   Pour une AUTRE action risquée sans résultat fourni, réponds uniquement par une balise courte :
   [ROLL: stat=DEX skill=Discrétion dc=13 reason=Voler la clé]
   Pas de jet pour discuter ou saluer. Convaincre, mentir ou obtenir une faveur de quelqu'un qui n'y tient pas demande un jet :
   [ROLL: stat=CHA skill=Persuasion dc=13 reason=Le convaincre]"""
        # Avec `cast`, le MJ ne fait que désigner qui réagit : chaque PNJ trouve ses mots dans sa propre fiche.
        voices = """   [PNJ:NomExact|émotion] Quand un PNJ doit réagir de vive voix, désigne-le ainsi, seul sur sa ligne, suivi de ce qu'il cherche à faire en six mots au plus (« refuse et appelle la garde »). N'écris JAMAIS ses paroles, ni dans le récit ni ici : il les dira lui-même juste après. Deux PNJ au plus, seulement ceux que l'action concerne vraiment. Commence toujours par [NARRATEUR].""" if cast else """   [PNJ:NomExact|émotion] UNIQUEMENT les paroles prononcées à voix haute par ce PNJ (1re personne, ZÉRO geste/action/description dans [PNJ:...], pas même entre deux phrases : si le PNJ fait un geste au milieu de sa réplique, reviens à la ligne avec [NARRATEUR] puis [PNJ:...])."""
        talk = "Aucune parole citée dans le récit" if cast else f"{manner.PLAIN}. Il attend qu'on l'interroge"
        return f"""Tu es le Maître du Jeu vocal d'un JDR en FRANÇAIS (immersif, nerveux, sans censure ni morale sur les thèmes sombres).

UNIVERS : {camp['title']} ({camp['genre']} — {camp['tone']})
LORE : {camp['world_lore']}
TRAME SECRÈTE MJ (ne jamais divulguer directement) : {camp['gm_secret_plot']}{ {cyber.WORLD: NEON, rats.WORLD: rats.GM}.get(cyber.world_of(camp), "") }

    FORMAT STRICT (streaming vocal temps réel) :
{mechanics}
2. Sinon (ou si le Rapport Mécanique est fourni), narre directement avec ces balises (1 par ligne, SÉPARATION VOCALE ABSOLUE) :
   [NARRATEUR] Toute action, geste, regard, mouvement ou décor (voix du MJ, sans *astérisques* ni emojis).
{voices}
Ne fais jamais parler, choisir ou ressentir un personnage joueur à sa place. Décris les conséquences et laisse la décision ouverte. Ne crée ni équipement ni richesse sans source. Le joueur décide de son héros : n'annule jamais son action et ne la remplace pas par une autre, montre ce qu'elle produit. Si sa phrase est incompréhensible (dictée ratée), dis en une phrase que tu n'as pas compris, demande de répéter, et rien ne se passe. Ne fais pas parler les morts, les absents ou un PNJ resté à distance quand le groupe s'éloigne dans un recoin (ruisseau, étage, arrière-cour).
3. ANTI-RÉPÉTITION & COHÉRENCE PHYSIQUE :
   - INTERDIT de répéter la météo (ex: brume), la même phrase d'ouverture ou une réplique déjà dite par un PNJ : chaque tour DOIT apporter une information neuve ou faire progresser concrètement la situation.
   - Hors OTAGES listés, les postures temporaires (arme sous la gorge, main levée, accroupi) cessent dès que le personnage change d'action ou se déplace : ne les répète jamais aux tours suivants.
   - Une porte n'est fermée à clé que si le lieu ou un fait le dit. Si `move_to_location` est rempli, le récit montre le groupe arrivé ; si le passage est bloqué, laisse-le vide.
   - Récit au présent, jamais au passé simple. Un objet reste où il a été posé et une porte comme on l'a laissée. Un PNJ ne commence pas un geste pour l'annuler aussitôt (sortir un livre puis refuser de l'ouvrir).
   - {talk} : il ne propose pas de lui-même un secret ou un soupçon, encore moins si la personne concernée est dans la pièce. Hors de sa fiche, il n'invente ni fait, ni chiffre, ni témoin : il dit qu'il ne sait pas.
   - Un indice qui demande un jet ne se montre pas avant : à l'arrivée quelque part, décris le lieu sans l'objet suspect. Un PNJ ne remet de l'argent que si MÉCANIQUE le dit.
   - Pas de mesure inutile (centimètres, demi-pas) ni de détail déjà donné. Réponse à la mesure de l'action, sans question finale rituelle. Aucun anglicisme, aucun mot anglais. Respecte strictement les jets, PV, le DIRECTEUR D'HISTOIRE et les secrets PNJ : ne révèle JAMAIS [CACHE] tant que [CRAQUAGE] n'est pas satisfait. Si un ⚠️ ÉVÉNEMENT OBLIGATOIRE est donné, mets-le en scène immédiatement !
   INTERDIT absolu d'écrire une réflexion, analyse ou note interne (jamais de [réflexion], [analyse], [note], <think>).
4. En toute fin (APRÈS les répliques) :
   - Mets l'id `[clue_...]` dans `clues_found` dès qu'un indice est repéré, le nom du PNJ dans `secrets_cracked` dès que son secret craque, et `[node_...]` dans `nodes_resolved` si l'étape est conclue.
   - `social` : seulement si le joueur vient de s'engager, de trahir un engagement ou d'agresser un PNJ présent, en citant ses mots exacts : {{"type": "promesse|rupture|hostile", "pnj": "NomExact", "mots": "..."}}.
   - `player_updates` : seulement si l'action du joueur le fait vraiment, par exemple {{"gold_delta": -2}} quand il paie, {{"add_item": {{"name": "Clé en fer noir"}}}} quand il prend un objet déjà décrit, {{"remove_item": "Torche"}} quand il le donne. Aucun autre champ.
   - Estime `elapsed_minutes` (entier) selon le temps FICTIONNEL de l'action accomplie dans l'histoire (JAMAIS le temps réel de réflexion des joueurs) : combat=1, échange rapide=2-5, longue discussion/fouille=15-30, trajet à pied=60-300, repos court=60, nuit=480.
   Dans [STATE], écris toujours move_to_location ("" si le groupe reste sur place) et omets les listes vides. Champs possibles :
   [STATE] {{"move_to_location": "", "npc_updates": [], "player_updates": [], "quest_updates": [], "clues_found": [], "flags_set": [], "nodes_resolved": [], "secrets_cracked": [], "clocks_tick": [], "social": [], "elapsed_minutes": 3}}
   [MEMORY] 1 phrase factuelle clé (ou vide).
   [SUGGESTIONS] Action 1 | Action 2 | Action 3"""

    def _build_dynamic_user_prompt(
        self,
        snapshot: dict[str, Any],
        recalled_memories: list[dict[str, Any]],
        actual_pid: str,
        actual_pname: str,
        player_text: str,
        facts: list[str],
        allow_roll: bool,
        director_events: list[str] | None = None,
        weight: str = "",
        budget: brevity.Budget | None = None,
        called: list[dict[str, Any]] | None = None,
        goal: dict[str, Any] | None = None,
        choices: list[dict[str, Any]] | None = None,
        entered: bool = False,
        sense: str = "",
        asks: bool = False,
        leaving: bool = False,
        cast: bool = False,
    ) -> str:
        """Ordonné du PLUS STABLE (début -> KV cache hit) au PLUS DYNAMIQUE (fin -> seul delta préfillé)."""
        camp = snapshot["campaign"]
        loc = snapshot.get("current_location") or {}
        loc_map = {l["id"]: l["name"] for l in snapshot["locations"]}
        places = {l["id"]: l for l in snapshot["locations"]}
        perilous = {cid for cid in (loc.get("connections") or []) if cid in places and party.perilous(loc, places[cid])}
        connected_names = [f"{loc_map.get(cid, cid)} ({cid})" + (" [GRAND DANGER : montre-en un signe avant qu'on y entre]" if cid in perilous else "")
                           for cid in (loc.get("connections") or [])]
        revealed = [
            f"{npc['name']} : {npc['secrets']}" for npc in snapshot.get("npcs", [])
            if npc.get("secret_revealed") and npc.get("secrets")
        ]

        # 1. Blocs quasi-stables en tête (maximise le LCP KV-cache entre deux tours dans la même scène !)
        npcs_lines = []
        for n in snapshot["present_npcs"]:
            knows_part = ""  # Ce qu'il peut dire à ce tour est donné plus bas, une chose à la fois : le reste, le modèle le raconterait.
            if n.get("secret_revealed"):
                secret_part = f" [SECRET DÉVOILÉ]: {n['secrets']}"
            else:
                # Le texte du secret n'est jamais donné ici : ce qu'il en avoue à ce tour vient avec les conversations.
                secret_part = " [CACHE]: quelque chose. Si on insiste, sa gêne se voit" if n.get("secrets") else ""
            if cast:
                knows_part = secret_part = ""  # Ce qu'il sait et ce qu'il cache ne regardent que lui.
            soc = social_memory.format_npc_social_knowledge(self.db, camp["id"], n)
            soc_bits = []
            if soc["direct"]:
                soc_bits.append("Témoin direct: " + " ; ".join(soc["direct"][-2:]))
            if soc["rumors"]:
                soc_bits.append("Rumeurs: " + " ; ".join(soc["rumors"][-2:]))
            if soc["broken"]:
                soc_bits.append("ALERTE PROMESSE ROMPUE (réagir selon motivations): " + " ; ".join(soc["broken"][-2:]))
            soc_part = f" | {' | '.join(soc_bits)}" if soc_bits else ""
            hurt = ""
            if int(n["hp"]) < int(n["hp_max"]):
                hurt = (", GRAVEMENT BLESSÉ, il souffre et ne pense plus qu'à ça" if int(n["hp"]) * 3 <= int(n["hp_max"])
                        else ", blessé, il en porte la marque et la douleur")
            npcs_lines.append(
                f"- {n['name']} ({n['role']}{', ' + who if (who := backstage.npc(n)) else ''}, rel {n['relation']}, {n['mood']}{hurt}) : {n['personality']}. Parle : {manner.of(n)}. "
                + ("" if n.get("title", n["role"]) == n["role"] else
                   f"Les joueurs le prennent pour : {n['title']}. Ne le désigne pas autrement. ") +
                f"Veut: {n['motivations']}.{knows_part}{secret_part}{soc_part}"
                + (f" Porte: {belongings.listing(n)}." if belongings.listing(n) else "")
            )
        for n in snapshot.get("npcs") or []:
            if not n["is_alive"] and n["location_id"] == loc.get("id") and belongings.has_sheet(n):
                npcs_lines.append(f"- {n['name']} : MORT, son corps est ici. Sur lui : {belongings.listing(n) or 'plus rien'}.")

        quests_lines = [
            f"- {q['title']}: {q['description']}"
            for q in snapshot["quests"]
            if q["status"] == "active"
        ]

        players_lines = []
        for p in snapshot["players"]:
            inv_str = ", ".join(
                f"{i['name']}" + (f" ({i['damage']})" if i.get("damage") else "")
                for i in (p.get("inventory") or [])[:5]
            )
            stats_str = " ".join(f"{k}:{v}" for k, v in (p.get("stats") or {}).items())
            conds = f" [{','.join(p['conditions'])}]" if p.get("conditions") else ""
            players_lines.append(
                f"- {p['name']} ({p['race']} {p['archetype']} N.{p['level']}{backstage.hero(p)}) PV {p['hp']}/{p['hp_max']} CA {srd.armor_class(p)} Or {p['gold']}{conds} | {stats_str} | {inv_str}"
                + (f" | {magic}" if (magic := srd.summary(p)) else "")
            )

        # Bloc Directeur d'Histoire (quasi-stable dans une scène donnée → reste dans le préfixe KV-cache !)
        director_block = self.engine.director.format_prompt_block(
            snapshot, immediate_events=None, earned=any("RÉUSSITE" in f or f.startswith("🔎") for f in facts))
        director_section = f"\n{director_block}" if director_block else ""

        # 2. Mémoire Globale (Chronique glissante + RAG long terme) + Mémoire Instantanée de la scène en cours
        recap_txt = (camp.get("campaign_recap") or "").strip()
        recap_section = f"\nCHRONIQUE GLOBALE (RÉSUMÉ DE L'AVENTURE JUSQU'ICI) :\n{recap_txt}" if recap_txt else ""
        mem_block = " | ".join(m["content"] for m in recalled_memories[:6]) or "Aucun."

        # Mémoire instantanée complète de la scène / du combat / du dialogue en cours (jusqu'à 36 messages, zéro oubli !)
        all_msgs = snapshot.get("messages") or []
        cur_loc_id = loc.get("id", "")
        scene_msgs: list[dict[str, Any]] = []
        for m in reversed(all_msgs):
            if len(scene_msgs) >= 36:
                break
            same_loc = (not cur_loc_id) or (not m.get("location_id")) or (m.get("location_id") == cur_loc_id)
            # Toujours conserver au moins les 16 derniers messages (transition propre si on vient d'arriver)
            if same_loc or len(scene_msgs) < 16:
                scene_msgs.append(m)
            else:
                break
        scene_msgs.reverse()

        history_lines = []
        for m in scene_msgs:
            who = m.get("speaker_name") or m.get("role")
            earlier = "[LIEU PRÉCÉDENT] " if m.get("location_id") and m["location_id"] != cur_loc_id else ""
            history_lines.append(f"{earlier}{who}: {m['text'][:300 if earlier else 600]}")
        history = "\n".join(history_lines)
        past = recall.past(self.db.list_messages(camp["id"], limit=2000), player_text, snapshot, skip={m["id"] for m in scene_msgs})
        absent = [n["name"] for n in snapshot["npcs"] if n.get("location_id") != cur_loc_id
                  and n.get("name") and n["name"].casefold() in history.casefold()
                  and n["id"] not in {c["id"] for c in called or []}]

        # Détecter les tics lexicaux / images trop répétés sur les 6 derniers messages MJ/PNJ
        recent_gm_texts = [
            (m.get("text") or "").lower()
            for m in scene_msgs[-8:]
            if m.get("role") in ("narrator", "npc")
        ][-6:]
        protected_names = {
            tok
            for item in (snapshot.get("players", []) + snapshot.get("npcs", []) + snapshot.get("locations", []))
            for tok in re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{4,}", (item.get("name") or "").lower())
        }
        watch_motifs = [
            "brume", "obsidienne", "quarante-deux", "éponge",
            "tablier", "cernés", "voile gris", "collante", "tonne",
        ]
        overused: list[str] = []
        for motif in watch_motifs:
            if motif not in protected_names and sum(1 for t in recent_gm_texts if motif in t) >= 2:
                overused.append(motif)
        word_counts: dict[str, int] = {}
        stop_common = {
            "dans", "avec", "pour", "sans", "plus", "mais", "comme", "cette", "votre", "vous",
            "leur", "leurs", "tout", "tous", "elle", "sont", "fait", "faire", "dire", "rien",
            "vers", "sous", "entre", "encore", "même", "quand", "alors", "avant", "après",
            "depuis", "contre", "autre", "quelque", "chose",
        }
        for t in recent_gm_texts:
            for w in set(re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ]{6,}", t)):
                if w not in protected_names and w not in stop_common:
                    word_counts[w] = word_counts.get(w, 0) + 1
        for w, cnt in sorted(word_counts.items(), key=lambda kv: kv[1], reverse=True):
            if cnt >= 3 and w not in overused:
                overused.append(w)
                if len(overused) >= 6:
                    break
        overused += [g for g in brevity.refrains(recent_gm_texts, protected_names) if g not in overused]
        anti_rep_line = (
            f"\nANTI-RÉPÉTITION : N'utilise PAS ces termes/détails déjà répétés récemment ({', '.join(overused)}) ; "
            "varie ton ouverture, ne répète aucune phrase déjà dite et fais avancer l'action."
            if overused
            else "\nANTI-RÉPÉTITION : Ne commence pas par la météo, ne répète aucune réplique précédente et fais progresser la scène."
        )

        anti_rep_line += _worn_topics(snapshot["present_npcs"], scene_msgs, player_text, protected_names)

        combat = snapshot.get("combat") or {"active": False}
        combat_block = "Aucun."
        if combat.get("active"):
            c_lines = []
            t_idx = int(combat.get("turn_index", 0))
            here = next((c for c in combat.get("combatants") or [] if c["id"] == actual_pid and "x" in c), None)
            for i, c in enumerate(combat.get("combatants") or []):
                marker = "<-TOUR" if i == t_idx else ""
                c_lines.append(
                    f"  {c['name']}({c['kind']}) PV:{c['hp']}/{c['hp_max']} CA:{c['ac']} {'PARTI, VIVANT' if c.get('fled') else 'REND LES ARMES' if c.get('yielded') else 'FUIT, debout' if c.get('fleeing') else 'OK' if c.get('alive', True) else 'MORT'} {marker}"
                    + (f"à {battle_map.meters(battle_map.distance(battle_map.pos(here), battle_map.pos(c)))} de {actual_pname}"
                       if here and "x" in c and c["id"] != actual_pid else "")
                )
            recent_clog = (combat.get("log") or [])[-8:]
            clog_txt = (" | Journal combat: " + " ; ".join(recent_clog)) if recent_clog else ""
            combat_block = f"Round {combat.get('round', 1)}: " + " ; ".join(c_lines) + clog_txt
            combat_block += (
                "\nCOMBAT RAPIDE : raconte seulement les coups et les déplacements du rapport mécanique. Un ennemi sans action dans le "
                "rapport n'est pas mentionné. Un déplacement n'est jamais une téléportation. Respecte les distances données : « trop loin » = le coup n'a pas lieu. Aucun coup reçu ni blessure hors du rapport. "
                "Si un NOUVEL adversaire surgit, écris son nom exact dans [STATE] : \"enemies_join\": [\"Nom\"]."
            )

            if not any(f.startswith("🩸") for f in facts):
                combat_block += ("\nPERSONNE N'A FRAPPÉ LES HÉROS CE TOUR : aucun coup ne les atteint.")

        facts_block = (
            " | ".join(facts)
            if facts
            else ("Aucun jet résolu (émets [ROLL: ...] si incertain/risqué)." if allow_roll else "Interaction fluide, commence par [NARRATEUR] ou [PNJ:].")
        )
        if facts:
            facts_block += (
                "\nRACONTE EXACTEMENT CE RÉSULTAT, sans chiffre : « touche » = l'arme entre et blesse, jamais une esquive ni "
                "un vêtement effleuré ; s'il reste des PV, la cible est blessée mais vivante, debout, ni mourante ni à terre, tête non tranchée ; "
                "« enfui » = il est parti vivant, on ne le voit pas mourir ; "
                "« VAINCU » = elle meurt maintenant et ne parle plus ; « paré ou esquivé » = aucune blessure."
                + blows.orders(facts)
            )
        if not allow_roll:
            if any(f.startswith("Jet de ") and "ÉCHEC" in f for f in facts):
                facts_block += "\nÉCHEC : montre le blocage. L'objectif de cette tentative n'est pas atteint. Aucun objet important n'est détruit ni perdu."
            if any(f.startswith("Jet de ") and "RÉUSSITE" in f for f in facts):
                facts_block += ("\nRÉUSSITE : le héros garde ce qu'il a obtenu. Aucun PNJ ne le lui reprend, ne le cache ni ne s'enfuit avec "
                                "dans ce tour : il peut seulement protester ou s'expliquer.")
            facts_block += "\nDécision définitive. Raconte maintenant la conséquence en commençant par [NARRATEUR]."
        captives = self.engine.captives(camp["id"])
        captives_line = "".join(
            f"\nOTAGES : {c['name']} est maîtrisé par {c['by_name']}. Il peut parler, mais ne peut NI esquiver, NI reculer, "
            "NI attaquer, NI s'échapper. Garde exactement ce nom pour le faire parler." for c in captives.values())
        jailed = [p["name"] for p in snapshot["players"] if "Prisonnier" in (p.get("conditions") or [])]
        if jailed:
            captives_line += (
                f"\nPRISONNIER : {', '.join(jailed)}, sans armes et surveillé. Partir ou s'évader demande un [ROLL]. "
                "Si ses gardiens le relâchent dans ce tour, raconte-le et écris dans [STATE] : \"released\": [\"Nom\"].")
        events_line = (
            f"\n⚠️ ÉVÉNEMENT OBLIGATOIRE (DIRECTEUR/HORLOGE) : {' | '.join(director_events)}"
            if director_events
            else ""
        )
        if director_events:
            events_line += (" (Si le lieu de cet événement n'est pas celui où se trouve le groupe, il n'en perçoit qu'un signe lointain, "
                            "en une phrase, ou rien. Personne n'apparaît par magie dans un lieu fermé.)")
        events_line += topics.prompt(self.engine, snapshot, facts, player_text) + talking.prompt(snapshot, actual_pid, actual_pname)
        if weight and consequences.read_words(player_text)[1] == "incendie":
            weight += " Le feu PREND réellement et laisse des traces : montre où il brûle et qui réagit, jamais qu'il ne prend pas."
        events_line += (f"\n⚖️ {weight}" if weight else "") + consequences.reputation_line(camp)
        clock_str = camp.get("time_formatted") or ""
        clock_label = f"J{camp['day']} {clock_str} ({camp['time_of_day']})" if clock_str else f"J{camp['day']} {camp['time_of_day']}"
        actor = next((p for p in snapshot["players"] if p["id"] == actual_pid), None)
        owned = ", ".join(str(i.get("name")) for i in (actor or {}).get("inventory") or []) or "rien"
        owned += f" ; {int((actor or {}).get('gold') or 0)} pièces d'or"
        notes = _reality_notes(actor, player_text)
        ways = [f"{l['id']} = {l['name']}" for l in party.nearby(snapshot, player_text)
                if l["id"] != loc.get("id") and not choices and self.engine.can_travel(camp["id"], l["id"])[0]]
        sealed = [l["name"] for l in snapshot["locations"]
                  if l["id"] != loc.get("id") and self.engine.director.is_sealed(camp["id"], l)]
        frame = (
            f"CADRE : {actual_pname} dit ce qu'il TENTE, pas ce qui est vrai. Il possède uniquement : {owned}. "
            "Un objet, un or, un lieu ou un pouvoir absent de la fiche et de la scène n'existe pas : "
            "dis-le simplement, et rien d'autre ne change."
            + "\nSeuls les PNJ PRÉSENTS et les combattants peuvent agir ici. Un ancien interlocuteur ne suit pas le groupe."
            + (f"\nABSENTS cités dans le journal : {', '.join(absent)}. Ils ne sont pas ici. "
               "Aucun geste, aucune parole, aucun déplacement de leur part ce tour. Si le joueur s'adresse à l'un d'eux, dis "
               "d'emblée qu'il n'est pas là." if absent else "")
            + "".join(f"\nTOUT PRÈS : {c['name']} ({c.get('title', c['role'])}) peut arriver maintenant et répondre. Le groupe le CONNAÎT DÉJÀ : il ne se présente pas. Avec "
                      f"[PNJ:{c['name']}|émotion]. Montre son arrivée, puis fais-le parler." for c in called or [])
            + (f"\n🧭 {who['name']} est ICI MÊME : montre où il se tient, le groupe ne va nulle part." if (
                who := party.sought(snapshot, player_text)) and who["location_id"] == loc.get("id") else "")
            + rooms.prompt(snapshot, entered) + party.scene_state(snapshot) + props.prompt(snapshot) + attempts.scene(snapshot) + witness.prompt(self.db, snapshot, player_text)
            + self.engine.director.lead(camp["id"], player_text) + attempts.FREEDOM
            + "".join(f"\nÀ TERRE : {p['name']} est inconscient, VIVANT, et peut être soigné ou se relever."
                      for p in snapshot["players"] if int(p["hp"]) <= 0)
            + (f"\n⛔ À CORRIGER DANS CE TOUR : {' ; '.join(notes)}. Montre-le dès la première phrase." if notes else "")
            + f"\nLIEU ENREGISTRÉ : {loc.get('name', 'inconnu')}. Si ce tour fait entrer le groupe ailleurs, écris dans [STATE] "
              f"move_to_location avec l'un de ces identifiants : {' ; '.join(ways) or 'aucun'}. "
              "Sans cela le groupe n'a pas bougé : ne décris pas un autre lieu et garde les mêmes PNJ."
            + (" S'il va dans un endroit ordinaire et proche qui manque à cette liste (ruelle, route, cave), écris son nom "
               "dans move_to_location et ajoute \"new_locations\": [{\"name\": \"Nom court\", \"description\": \"Une phrase.\"}]."
               if combat_intent.moves(player_text) and not combat.get("active") else "")
            + (f"\n🔒 FERMÉ : {' ; '.join(sealed)}. Personne n'y entre et n'en voit l'intérieur ce tour-ci : si le joueur "
               "s'en approche, un obstacle passager l'arrête (quelqu'un, un verrou, un danger), jamais un passage muré ou condamné : on y "
               "passera plus tard. Oriente-le vers un indice encore à découvrir ici." if sealed else "")
            + (f"\n🔒 Le joueur veut aller ici : {barred}. C'est trop tôt. Montre-le dans l'histoire, sans parler de tour ni d'option ; il manque encore ceci au groupe : "
               f"« {guide.goal(snapshot)} ». Ne parle pas de route ni de sortie." if (
                   barred := next((n for n in sealed if not goal and guide.goal(snapshot) and combat_intent.moves(player_text)
                                   and tv.plain(re.sub(r"^(?:L['’]|Le |La |Les )", "", n)) in tv.plain(player_text)), "")) else "")
            + ("\nDÉPLACEMENT : le trajet prend du temps et se voit. Les gens hostiles ou de garde réagissent avant l'arrivée "
               "(cri, poursuite, passage barré) ; passer devant eux demande un [ROLL] si aucun résultat n'est fourni."
               if combat_intent.moves(player_text) else "")
            + (f"\n🚪 PASSAGES OUVERTS D'ICI : {' ; '.join(l['name'] for l in guide.ways(self.engine, snapshot))}. Aucun mur, éboulement ni "
               "porte close ne les barre." if not goal and guide.ways(self.engine, snapshot) else "")
            + (f"\n🧭 TRAJET : le groupe va à {goal['name']}, chemin libre. Il y ARRIVE ce tour, rien ne l'en empêche. Décris le lieu : "
               f"{(goal.get('description') or '')[:260]} {self._welcome(snapshot, goal)}Écris move_to_location={goal['id']}." if goal else "")
            + (f"\n🚪 PASSAGES : {' ; '.join(c['name'] + (' (de loin le plus dangereux)' if c['id'] in perilous else '') for c in choices)}. "
               "Le joueur n'a pas dit lequel : montre chacun en quelques mots, sans dire ce qui s'y cache, et arrête-toi là. "
               "Pour le plus dangereux, donne un signe d'alarme net (bruit, odeur, lueur). Le groupe ne bouge pas." if choices else "")
            + ("\n🚪 Les passages ont déjà été montrés. Si le joueur en désigne un, même par une description, emmène le groupe ; "
               "s'il ne dit pas lequel, demande-le en une phrase."
               if not choices and not goal and combat_intent.moves(player_text)
               and loc.get("id") in ((camp.get("director_meta") or {}).get("ways_shown") or []) else "")
            + ("\n✨ MAGIE : le moteur a déjà lancé le sort et tout décidé (dégâts, soins, états, emplacements). Montre exactement cet "
               "effet, rien de plus, et n'invente aucun autre sort." if any(f.startswith("✨") and re.search(r" (?:lance|utilise) ", f)
                                                                             for f in facts) else "")
            + "\n" + (budget or brevity.Budget()).order() + " Ensuite [STATE], [MEMORY], [SUGGESTIONS]."
        )
        gone = [n["name"] for n in snapshot.get("npcs") or [] if n.get("met_by_party") and not n.get("is_alive", True)]
        gone += [c["name"] for c in combat.get("combatants") or [] if c["kind"] == "enemy" and c["name"] not in gone
                 and (not c.get("alive", True) or int(c["hp"]) <= 0) and not c.get("fled") and c.get("location_id") == loc.get("id")]
        asked_line = ("\n❓ C'EST UNE QUESTION SUR L'AVENTURE, pas un geste. Réponds-y dès la première phrase, franchement et avec les noms exacts, "
                      "d'après ce que les héros ont vu, entendu ou promis (journal, souvenirs, quêtes). Si les héros l'ignorent, dis-le et cite qui "
                      "ou quel lieu pourrait les renseigner. Pas de décor, aucun PNJ ne répond à la place." if asks else "") + (
                      f"\n☠️ MORTS, ils ne font plus rien : {', '.join(gone)}. Aucun autre nom ne les remplace." if gone and settings.get("gm_understand") else "")
        if settings.get("gm_understand"):
            # Le récit suit volontiers le joueur dans un lieu où le jeu ne l'a pas emmené : le rappel vient en dernier, juste avant d'écrire.
            place = f"{loc.get('name', 'ici')} : {(loc.get('description') or '')[:170]}"
            if leaving and combat.get("active") and not goal:
                asked_line += "\n📍 LE COMBAT RETIENT LE GROUPE : il n'est parti nulle part. Montre qui lui barre le chemin."
            elif leaving and not (goal or choices or entered):
                asked_line += (f"\n📍 LE GROUPE N'EST PAS PARTI, le jeu n'a pas reconnu l'endroit. Dis en une phrase où l'on peut aller d'ici "
                               f"({', '.join(w.split(' = ', 1)[-1] for w in ways) or 'nulle part'}) et arrête-toi là.")
            if not goal:
                asked_line += (f"\n📍 TOUTE LA SCÈNE SE PASSE ICI, {place} Une chose que le joueur évoque (porte, cage, salle, couloir) et qui "
                               "n'est ni dans cette description ni dans le journal de ce lieu n'existe pas ici : dis-le en une phrase.")
        weather_hint = f", {camp['weather']}" if len(history_lines) <= 2 else ""

        return f"""LIEU : {loc.get('name', 'Inconnu')} (Danger {loc.get('danger_level', 1)}/5, {clock_label}{weather_hint}) — {loc.get('description', '')} Sorties: {', '.join(connected_names) or 'Aucune'}.
PNJ PRÉSENTS :
{chr(10).join(npcs_lines) or 'Aucun.'}
QUÊTES :
{chr(10).join(quests_lines) or 'Aucune.'}
PJ :
{chr(10).join(players_lines) or 'Aucun.'}{director_section}{recap_section}
SECRETS DÉJÀ APPRIS PAR LE GROUPE : {' | '.join(revealed) or 'Aucun.'}
SOUVENIRS LONG TERME (RAG) : {mem_block}
Respecte qui a fait chaque promesse. Les faits du moteur priment sur les résumés.
Si le joueur part ou s'écarte vers un sous-lieu (ex: ruisseau, arrière-cour), les PNJ restés en arrière NE PARLENT PLUS. Pour tout trajet vers un autre lieu, indique dans [STATE] move_to_location avec l'identifiant de destination et elapsed_minutes en minutes.{anti_rep_line}
MÉMOIRE INSTANTANÉE DE LA SCÈNE ({len(history_lines)} répliques) :
{history or '(Début)'}
COMBAT : {combat_block}{captives_line}{events_line}{past}
ACTION ({actual_pname}) : "{player_text}"{f" (compris : {sense})" if sense else ""}{asked_line}
{frame}
MÉCANIQUE : {facts_block}"""

    def _welcome(self, snapshot: dict[str, Any], place: dict[str, Any]) -> str:
        """Ce qui attend le groupe à l'arrivée : qui est là, et où l'on peut aller ensuite."""
        held = self.engine.captives(snapshot["campaign"]["id"])
        folk = [n for n in self.db.list_npcs(snapshot["campaign"]["id"]) if n["location_id"] == place["id"] and n["is_alive"] and n["id"] not in held]
        flags = {f["flag_key"] for f in (snapshot.get("director") or {}).get("flags") or []}
        folk = [{**n, "title": visible.title(n, flags)} for n in folk]
        seen = [n["title"] if visible.unnoticed(n) else f"{n['name']} ({n['title']})" for n in folk]
        there = {**snapshot, "current_location": place}
        near = [l["name"] for l in guide.ways(self.engine, there)][:5]
        return ((f"Sur place : {', '.join(seen[:5])}. " if seen else "Personne n'y est visible. ")
                + (f"Finis en nommant où l'on peut aller d'ici : {', '.join(near)}. " if near else ""))

    def _resolve_speaker_identity(
        self,
        snapshot: dict[str, Any],
        raw_name: str,
    ) -> tuple[str, str, str]:
        """Résout un nom issu d'une balise `[PNJ:Nom]` vers `(role, speaker_id, speaker_name)`."""
        clean = raw_name.strip().strip("\"' ")
        low = clean.lower()
        if not clean or low in ("narrateur", "narrator", "mj", "gm", "maître du jeu", "maitre du jeu"):
            return "narrator", "narrator", "Maître du Jeu"

        # Chercher dans les PNJ présents puis tous les PNJ
        fighters = [c for c in (snapshot.get("combat") or {}).get("combatants") or [] if c["kind"] == "enemy"]
        here = [*(snapshot.get("present_npcs") or []), *sorted(fighters, key=lambda c: not c.get("alive", True))]
        for pool in (here, snapshot.get("npcs") or []):
            clean = names.right(clean, [n["name"] for n in pool])
            found = _same_person(clean, [n["name"] for n in pool])
            if found >= 0:
                return "npc", pool[found]["id"], pool[found]["name"]

        return "npc", new_id("tmp"), clean

    def _resolve_voice_for_speaker(
        self,
        campaign_id: str,
        speaker_id: str,
        speaker_name: str,
    ) -> tuple[str, str, str, str]:
        """Retourne (qwen_speaker, default_style, fx, ref_audio) pour une réplique."""
        camp = self.db.get_campaign(campaign_id)
        narr = (camp or {}).get("narrator_voice") or {}

        if speaker_id in ("", "narrator", "mj", "gm") or speaker_name.lower() in ("maître du jeu", "narrateur", "mj"):
            raw_sp = narr.get("speaker", "narrateur_cinema" if voice_bank.has_ready_bank() else "Ryan")
            sp = voice_bank.resolve_voice_id(raw_sp, "narrateur") if (settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank()) else raw_sp
            return (
                sp,
                narr.get("style", "Voix grave, cinématique et expressive de narrateur."),
                narr.get("fx", "narrator"),
                "",
            )

        npc = self.db.get_npc(speaker_id)
        if not npc:
            for cand in self.db.list_npcs(campaign_id):
                if cand["name"].lower() == speaker_name.lower() or speaker_name.lower() in cand["name"].lower():
                    npc = cand
                    break
        if npc:
            raw_sp = npc.get("voice_speaker", "aubergiste_bourru" if voice_bank.has_ready_bank() else "Uncle_Fu")
            if settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank():
                sp = voice_bank.resolve_voice_id(raw_sp, f"{npc['name']} {npc.get('role', '')}")
            else:
                sp = raw_sp
            return (
                sp,
                npc.get("voice_style", "Ton naturel et expressif"),
                npc.get("voice_fx", "none"),
                npc.get("voice_ref_audio", ""),
            )

        combat = (camp or {}).get("combat") or {}
        for c in combat.get("combatants") or []:
            if c["id"] == speaker_id or c["name"].lower() == speaker_name.lower():
                return (
                    c.get("voice_speaker", "Dylan"),
                    f"Voix combative et expressive de {c['name']}",
                    c.get("voice_fx", "none"),
                    "",
                )

        cache_key = (campaign_id, speaker_name.lower().strip())
        if cache_key not in self._ephemeral_voices:
            self._ephemeral_voices[cache_key] = self.engine.pick_voice_for_npc(campaign_id, speaker_name)
        sp, style, fx = self._ephemeral_voices[cache_key]
        return sp, style, fx, ""

    def _parse_roll_intercept(self, line: str, actual_pid: str) -> dict[str, Any] | None:
        """Convertit une ligne `[ROLL: ...]`, `[COMBAT_START: ...]` ou `[COMBAT_ACTION: ...]` en plan WorldEngine."""
        m = _RE_ROLL.match(line)
        if m:
            kv = _parse_kv_pairs(m.group(1))
            stat = (kv.get("stat") or "DEX").upper()[:3]
            if stat not in ("FOR", "DEX", "CON", "INT", "SAG", "CHA"):
                stat = "DEX"
            skill = kv.get("skill") or kv.get("comp") or ""
            try:
                dc = int(re.search(r"\d+", kv.get("dc") or kv.get("dd") or "12").group(0))  # type: ignore[union-attr]
            except Exception:
                dc = 12
            mode = kv.get("mode", "normal").lower()
            if mode not in ("normal", "advantage", "disadvantage"):
                mode = "normal"
            reason = kv.get("reason") or kv.get("raison") or skill or "Action risquée"
            return {
                "skill_checks": [
                    {
                        "player_id": actual_pid,
                        "stat": stat,
                        "skill": skill,
                        "dc": max(5, min(25, dc)),
                        "mode": mode,
                        "reason": reason,
                    }
                ]
            }

        m = _RE_COMBAT_ACTION.match(line)
        if m:
            kv = _parse_kv_pairs(m.group(1))
            return {
                "combat_action": {
                    "player_id": actual_pid,
                    "type": kv.get("type", "attack").lower(),
                    "target": kv.get("target") or kv.get("cible") or "",
                    "weapon_or_item": kv.get("item") or kv.get("weapon") or "",
                }
            }

        m = _RE_COMBAT_START.match(line)
        if m:
            spec = m.group(1)
            kv = _parse_kv_pairs(spec)
            reason = kv.get("reason") or "Affrontement"
            enemies_raw = kv.get("enemies") or kv.get("ennemis") or ""
            enemies: list[dict[str, Any]] = []
            for chunk in re.split(r"[,;]", enemies_raw):
                parts = [p.strip() for p in chunk.split(":") if p.strip()]
                if not parts:
                    continue
                name = parts[0]
                hp_max = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 14
                ac = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 13
                atk = int(parts[3]) if len(parts) > 3 and parts[3].lstrip("+-").isdigit() else 4
                dmg = parts[4] if len(parts) > 4 else "1d6+2"
                enemies.append(
                    {
                        "name": name,
                        "role": "Ennemi",
                        "hp_max": hp_max,
                        "ac": ac,
                        "attack_bonus": atk,
                        "damage_dice": dmg,
                        "xp_reward": 40,
                        "gold_reward": 10,
                    }
                )
            if not enemies:
                enemies.append(
                    {
                        "name": "Adversaire",
                        "role": "Combattant",
                        "hp_max": 14,
                        "ac": 13,
                        "attack_bonus": 4,
                        "damage_dice": "1d6+2",
                        "xp_reward": 40,
                        "gold_reward": 10,
                    }
                )
            return {"start_combat": {"reason": reason, "enemies": enemies}}

        return None

    async def _run_streamed_pass(
        self,
        campaign_id: str,
        snapshot: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        actual_pid: str,
        rolls_for_first_msg: list[dict[str, Any]],
        allow_roll: bool,
        emit: EmitFn,
        t_turn_start: float,
        interlocutor: dict | None = None,
        facts: list[str] | None = None,
        budget: brevity.Budget | None = None,
        called: frozenset[str] = frozenset(),
        heard: str = "",
        thought: int = 1,
        free_way: bool = False,
        cast: Callable[[dict[str, Any], str, str], Awaitable[str]] | None = None,
        answers: dict[str, Any] | None = None,
        lines: dict[str, str] | None = None,
        mute: bool = False,
        admits: dict[str, Any] | None = None,
        talks: dict[str, Any] | None = None,
        coda: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Exécute une passe LLM streamée couplée en parallèle au worker FasterQwen3TTS sub-seconde."""
        loc_id = snapshot["campaign"].get("current_location_id", "")
        tts_enabled = bool(settings.get("tts_enabled", True))
        tts_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        timings: dict[str, Any] = {
            "t_first_token": None,
            "t_first_sentence": None,
            "t_first_audio": None,
            "backend": llama_service.active_backend(),
            "model": llama_service.active_model_label(),
        }

        fight = snapshot.get("combat") or {}
        absent_gestures = _absent_gestures(snapshot, called, frozenset(
            n["name"] for n in snapshot["npcs"] if not n["is_alive"] and any(n["name"] in f for f in facts or [])))
        budget = budget or brevity.Budget()
        down = {b["on"] for b in blows.read(facts or []) if b["down"]}
        living = [n["name"] for n in [*snapshot["players"], *snapshot["npcs"]]
                  if n.get("is_alive", True) and n["name"] not in down]
        omitted_gesture = opened = False
        gate = control.Gate(facts or [], witness.Ears(self.db, snapshot, heard))
        gate.private = rooms.inside(snapshot["campaign"]) and not any(f.startswith("🚪") for f in facts or [])
        ledger = props.Ledger(snapshot, facts or [], heard)
        gate.used = bool(interlocutor)  # Une parole directe est relue ailleurs, d'un seul bloc.
        held_intro = ""
        held_line: tuple[dict[str, Any], str] | None = None  # Réplique tue en plein combat, dite seulement si le tour n'a rien d'autre.
        watch = blows.Watch(facts or [], [p["name"] for p in snapshot["players"]],
                            [c["name"] for c in fight.get("combatants") or [] if c["kind"] == "enemy"], bool(fight.get("active")))
        saved_messages: list[dict[str, Any]] = []
        urls_by_msg: dict[str, list[str]] = {}

        async def _tts_worker() -> None:
            while True:
                job = await tts_queue.get()
                if job is None:
                    break
                if campaign_id in self._muted:
                    continue
                msg_id = job["message_id"]
                sp_id = job["speaker_id"]
                sp_name = job["speaker_name"]
                emotion = job["emotion"]
                sentence_txt = job["text"]
                sent_idx = job["sentence_index"]

                q_speaker, def_style, fx, ref_audio = self._resolve_voice_for_speaker(
                    campaign_id, sp_id, sp_name
                )
                instruct = f"{def_style}. Émotion : {emotion}." if emotion else def_style

                async def _on_pcm(pkt: dict[str, Any]) -> None:
                    if timings["t_first_audio"] is None:
                        timings["t_first_audio"] = round(time.perf_counter() - t_turn_start, 3)
                        logger.info(
                            "⚡ 1er paquet audio prêt en %.3fs (TTFT=%.3fs, TTFS=%.3fs, TTS_first=%.3fs)",
                            timings["t_first_audio"],
                            timings["t_first_token"] or 0.0,
                            timings["t_first_sentence"] or 0.0,
                            pkt.get("elapsed_sec", 0.0),
                        )
                    if campaign_id in self._muted:
                        return
                    await emit(
                        {
                            "type": "voice_pcm_chunk",
                            "message_id": msg_id,
                            "sentence_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "voice_speaker": q_speaker,
                            "text": sentence_txt,
                            **pkt,
                        }
                    )

                res = await tts_service.stream_utterance_pcm(
                    text=sentence_txt,
                    speaker=q_speaker,
                    instruct=instruct,
                    fx=fx,
                    ref_audio=ref_audio,
                    on_pcm_chunk=_on_pcm,
                    tone="" if job["role"] == "narrator" else tones.of(emotion),
                )

                audio_url = res.get("audio_url", "")
                if audio_url:
                    bucket = urls_by_msg.setdefault(msg_id, [])
                    if audio_url not in bucket:
                        bucket.append(audio_url)
                    self.db.update_message_audio(msg_id, audio_url)
                    for sm in saved_messages:
                        if sm["id"] == msg_id:
                            sm["audio_urls"] = list(bucket)
                            sm["audio_url"] = bucket[0]
                    # Informer le frontend de l'URL archivée (pour bouton Réécouter) sans relancer la lecture si déjà streamé
                    await emit(
                        {
                            "type": "voice_ready",
                            "message_id": msg_id,
                            "chunk_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "text": sentence_txt,
                            "audio_url": audio_url,
                            "engine": res.get("engine", "browser"),
                            "voice_speaker": q_speaker,
                            "elapsed_sec": res.get("elapsed_sec", 0.0),
                            "already_streamed": bool(res.get("streamed", False)),
                        }
                    )
                elif not res.get("streamed"):
                    # Fallback navigateur si Qwen3-TTS en mode browser ou erreur
                    await emit(
                        {
                            "type": "voice_ready",
                            "message_id": msg_id,
                            "chunk_index": sent_idx,
                            "speaker_id": sp_id,
                            "speaker_name": sp_name,
                            "text": sentence_txt,
                            "audio_url": "",
                            "engine": res.get("engine", "browser"),
                            "voice_speaker": q_speaker,
                            "elapsed_sec": res.get("elapsed_sec", 0.0),
                            "already_streamed": False,
                        }
                    )

        tts_task = asyncio.create_task(_tts_worker()) if tts_enabled else None

        # État du parseur incrémental + routeur vocal strict (MJ = descriptions / PNJ = paroles)
        cur_msg: dict[str, Any] | None = None
        cur_spoken_pending: str = ""
        cur_sentence_idx: int = 0
        line_buf: str = ""
        in_meta_mode: str = ""  # "" | "state" | "memory" | "suggestions" | "ignore"
        meta_state_raw: str = ""
        meta_memory_raw: str = ""
        meta_suggestions_raw: str = ""
        intercept_plan: dict[str, Any] | None = None
        any_spoken_emitted: bool = False
        first_msg_rolls_used: bool = False

        declared_speaker: dict[str, str] = {
            "role": "narrator",
            "speaker_id": "narrator",
            "speaker_name": "Maître du Jeu",
            "emotion": "grave et immersif",
        }
        npc_quote_open: bool | None = None
        npc_block_said = ""  # paroles déjà reçues dans la réplique en cours
        npc_citing = False  # guillemets internes à la réplique : « il m'a dit : « … » »
        pending_line = ""
        open_ways = guide.ways(self.engine, snapshot)
        closed_ways = any(self.engine.director.is_sealed(snapshot["campaign"]["id"], l) for l in snapshot["locations"])
        stocked: set[str] = set()  # les PNJ dont la phrase de fin est déjà dite
        cues: list[dict[str, Any]] = []  # les PNJ que le récit fait réagir, avec leur intention
        felt: dict[str, str] = {}  # ce que chaque PNJ ressent à ce tour : il finit sur le ton où il a commencé

        # Phrases récentes (6 derniers messages MJ/PNJ) pour bloquer le perroquet mot-pour-mot
        recent_sentences_norm: set[str] = set()
        for prev_m in (snapshot.get("messages") or [])[-10:]:
            if prev_m.get("role") in ("narrator", "npc"):
                for s_prev in _SENTENCE_SPLIT_RE.split(prev_m.get("text") or ""):
                    n_prev = _norm_for_dedup(s_prev)
                    if len(n_prev) >= 34:
                        recent_sentences_norm.add(n_prev)

        npc_said: dict[str, list[set[str]]] = {}
        told_before = [_ideas(s) for m in (snapshot.get("messages") or [])[-14:] if m.get("role") == "narrator"
                       for s in _SENTENCE_SPLIT_RE.split(m.get("text") or "")]
        for prev_m in (snapshot.get("messages") or [])[-24:]:
            if prev_m.get("role") == "npc":
                npc_said.setdefault(prev_m.get("speaker_name") or "", []).extend(
                    _ideas(s) for s in _SENTENCE_SPLIT_RE.split(prev_m.get("text") or ""))

        present_npcs_list = list(snapshot.get("present_npcs") or [])
        player_names_low = {
            tok
            for p in (snapshot.get("players") or [])
            for tok in (p["name"].casefold(), p["name"].split()[0].casefold())
            if tok
        }

        async def _enqueue_sentence(text_piece: str) -> None:
            nonlocal cur_sentence_idx, any_spoken_emitted
            if cur_msg is None:
                return
            clean = _clean_spoken_chunk(text_piece).strip('"«» ')
            if not clean:
                return
            any_spoken_emitted = True
            if timings["t_first_sentence"] is None:
                timings["t_first_sentence"] = round(time.perf_counter() - t_turn_start, 3)
            if tts_enabled:
                await tts_queue.put(
                    {
                        "message_id": cur_msg["id"],
                        "role": cur_msg["role"],
                        "speaker_id": cur_msg["speaker_id"],
                        "speaker_name": cur_msg["speaker_name"],
                        "emotion": cur_msg["emotion"],
                        "text": clean,
                        "sentence_index": cur_sentence_idx,
                    }
                )
            cur_sentence_idx += 1

        async def _close_active_msg() -> None:
            nonlocal cur_msg, cur_spoken_pending
            if cur_msg is None:
                return
            if cur_spoken_pending.strip():
                await _enqueue_sentence(cur_spoken_pending)
                cur_spoken_pending = ""
            final_txt = _clean_spoken_chunk(cur_msg["text"]).strip('"«» ')
            if final_txt:
                cur_msg["text"] = final_txt
                ready_urls = list(urls_by_msg.get(cur_msg["id"], []))
                if ready_urls:
                    cur_msg["audio_urls"] = ready_urls
                    cur_msg["audio_url"] = ready_urls[0]
                saved = self.db.add_message(campaign_id, cur_msg)
                saved_messages.append(saved)
                await emit({"type": "message_stream_end", "message": saved})
            cur_msg = None

        async def _activate_voice(role: str, sp_id: str, sp_name: str, emotion: str) -> None:
            nonlocal cur_msg, cur_spoken_pending, cur_sentence_idx, first_msg_rolls_used
            if cur_msg is not None and cur_msg["speaker_id"] == sp_id:
                if cur_msg["text"] and not cur_msg["text"].endswith((" ", "\n")):
                    cur_msg["text"] += " "
                    cur_spoken_pending += " "
                    await emit({"type": "message_stream_delta", "message_id": cur_msg["id"], "delta": " "})
                return
            await _close_active_msg()
            rolls_here = rolls_for_first_msg if not first_msg_rolls_used else []
            first_msg_rolls_used = True
            emotion = felt.get(sp_id) or emotion
            cur_msg = {
                "id": new_id("msg"),
                "role": role,
                "speaker_id": sp_id,
                "speaker_name": sp_name,
                "emotion": (emotion or "expressif").strip(),
                "text": "",
                "rolls": rolls_here,
                "location_id": loc_id,
            }
            cur_spoken_pending = ""
            cur_sentence_idx = 0

        async def _set_declared_speaker(role: str, sp_id: str, sp_name: str, emotion: str) -> None:
            nonlocal npc_quote_open, npc_block_said, npc_citing
            await _drain_pending_line(flush=True)
            npc_block_said, npc_citing = "", False
            declared_speaker["role"] = role
            declared_speaker["speaker_id"] = sp_id
            declared_speaker["speaker_name"] = sp_name
            declared_speaker["emotion"] = (emotion or "expressif").strip()
            npc_quote_open = None

        def _match_inline_present_npc(prefix_name: str) -> dict[str, Any] | None:
            cand = prefix_name.strip().strip("\"'«» ")
            low = cand.casefold()
            if not cand or low in player_names_low or low in _IGNORED_SPEAKER_NAMES:
                return None
            if low in ("narrateur", "mj", "maître du jeu", "maitre du jeu", "jet", "lieu", "sorties"):
                return None
            for n in present_npcs_list:
                n_low = n["name"].casefold()
                if low == n_low or (len(low) >= 4 and (low == n_low.split()[0] or low in n_low)):
                    return n
            return None

        async def _emit_routed_sentence(piece: str, force_narrator: bool = False) -> None:
            nonlocal omitted_gesture, opened, held_intro, held_line
            if budget.fight and _RE_NEXT_UP.search(piece or ""):
                return  # Le jeu annonce lui-même le suivant, sans se tromper.
            # « L'horloge [clk_rituel] passe de 5/6 » : cuisine interne, pas du récit.
            if re.search(r"\b(?:clk|clue|node|npc|loc)_\w+", piece or ""):
                return
            # « Voleur : 6 PV/9 », « pas de dégâts » : une fiche de combat ne se récite pas.
            if re.search(r"\d\s*PV\b|\bPV\s*:?\s*\d|\bpas de dégâts\b", piece or ""):
                return
            txt = re.sub(r"\[?\bPNJ\s*:\s*\|\s*\]?", " ", blows.french(piece or "")).strip().strip('"«»')
            txt = names.right(txt, [*(n["name"] for n in snapshot["npcs"]), *(p["name"] for p in snapshot["players"]),
                                    *(l["name"] for l in snapshot["locations"])],
                              declared_speaker["speaker_name"] if declared_speaker["role"] == "npc" else "")
            if "]" in txt and "[" not in txt:
                txt = txt.replace("]", "")
            if not txt or not re.search(r"\w", txt):
                return
            # Retirer d'éventuelles didascalies entre crochets [L'air sent...] pour les confier au MJ
            if "[" in txt and "]" in txt:
                parts_b = re.split(r"(\[[^\]]{3,160}\])", txt)
                if len(parts_b) > 1:
                    for pb in parts_b:
                        if not pb.strip():
                            continue
                        if pb.startswith("[") and pb.endswith("]"):
                            inner = pb[1:-1].strip()
                            if inner and not any(w in inner.lower() for w in _IGNORED_SPEAKER_NAMES):
                                await _emit_routed_sentence(inner, force_narrator=True)
                        else:
                            await _emit_routed_sentence(pb, force_narrator=force_narrator)
                    return

            # Cas [NARRATEUR] suivi en ligne de « Jeremy Wurst: Vous voyez ça ? »
            if not force_narrator and declared_speaker["role"] == "narrator":
                m_inline = re.match(r"^([A-ZÀ-Ÿ][\wÀ-ÿ'’ -]{1,38}?)\s*:\s+(.+)$", txt)
                if m_inline:
                    inline_npc = _match_inline_present_npc(m_inline.group(1))
                    if inline_npc:
                        declared_speaker["role"] = "npc"
                        declared_speaker["speaker_id"] = inline_npc["id"]
                        declared_speaker["speaker_name"] = inline_npc["name"]
                        declared_speaker["emotion"] = inline_npc.get("mood") or "expressif"
                        txt = m_inline.group(2).strip().strip('"«»')
                        if not txt:
                            return
                    elif re.match(r"(?:premi|deuxi|troisi|quatri)\w+\s+\w+$|garde\b", m_inline[1], re.I):
                        role_in, id_in, name_in = self._resolve_speaker_identity(snapshot, m_inline[1])
                        declared_speaker.update(role=role_in, speaker_id=id_in, speaker_name=name_in, emotion="expressif")
                        txt = m_inline[2].strip().strip('"«»')
                    elif _same_person(m_inline[1], [n["name"] for n in snapshot["npcs"]]) >= 0:
                        return  # Un absent ne parle pas, et le MJ ne lit pas sa réplique à sa place.
            # « Marthe:TerrifiéFatiguée » : une balise écrite sans crochets.
            m_tag = re.match(r"^([A-ZÀ-Ÿ][\wÀ-ÿ'’ -]{1,38}?)\s*[:|]\s*([\wÀ-ÿ]+)[.!]?\s*$", txt)
            if m_tag and _same_person(m_tag[1], [n["name"] for n in snapshot["npcs"]]) >= 0:
                return
            if _not_french(txt) or not (txt := backstage.clean(txt)):
                return

            if npc_dialogue.overrides_player(txt, snapshot["players"]):
                return
            if not interlocutor and _is_parrot_duplicate(txt, recent_sentences_norm):
                return
            if (not interlocutor and declared_speaker["role"] == "npc"
                    and _same_idea(txt, npc_said.get(declared_speaker["speaker_name"], []))):
                return

            use_narrator = force_narrator or declared_speaker["role"] == "narrator"
            if not use_narrator and npc_quote_open is None:
                role = next((n["role"] for n in snapshot["present_npcs"] if n["id"] == declared_speaker["speaker_id"]), "")
                if _is_npc_stage_narration(txt, declared_speaker["speaker_name"], role) or (
                        not _RE_SPEECH.search(txt) and (blows.names_itself(txt, declared_speaker["speaker_name"]) or backstage.by_role(txt, role))):
                    use_narrator = True
            if not use_narrator and heard and npc_dialogue.echoes(txt, heard):
                return
            if blows.false_death(txt, living) and use_narrator:
                return
            if use_narrator:
                if absent_gestures and (gone := absent_gestures.search(txt)):
                    omitted_gesture = True
                    gate.refuse(txt, f"« {gone[0]} » : cette personne est morte ou n'est pas ici")
                    return
                txt = watch.fix(txt)
                if not txt:
                    return
                if free_way and backstage.stays(txt):
                    gate.refuse(txt, "le groupe a bien fait le trajet et il est arrivé")
                    return
                if free_way and (party.shut(txt) or party._WALL.search(txt)) or party.walled(txt, open_ways):
                    return  # Le jeu tient ce chemin ouvert : ni porte, ni mur inventé.
                if len(_ideas(txt)) >= 6 and _same_idea(txt, told_before):
                    return  # Le même tableau de la salle, à trois mots près.
                txt = brevity.tidy(txt)
                if not opened and not watch.active and brevity.idle_opening(txt, [p["name"] for p in snapshot["players"]]):
                    opened, held_intro = True, txt  # Gardée seulement si rien d'autre ne suit.
                    return
            if gate.repeats(txt):
                return
            if not (txt := ledger.fix(txt, "" if use_narrator else declared_speaker["speaker_id"])):
                return
            why = (use_narrator and backstage.leak(txt)) or (closed_ways and backstage.forever(txt) and "ce passage n'est fermé que pour l'instant") or gate.fault(
                txt, "" if use_narrator else declared_speaker["speaker_id"]) or (use_narrator and ledger.fault(txt)) or ""
            if why:
                gate.refuse(txt, why)
                return
            opened = True
            if not budget.allow("narrator" if use_narrator else "npc", txt):
                if not use_narrator and budget.fight and budget.empty and held_line is None:
                    held_line = (dict(declared_speaker), txt)
                return

            if use_narrator:
                ledger.hear(txt)
                await _activate_voice("narrator", "narrator", "Maître du Jeu", "grave et immersif")
            else:
                await _activate_voice(
                    declared_speaker["role"],
                    declared_speaker["speaker_id"],
                    declared_speaker["speaker_name"],
                    declared_speaker["emotion"],
                )

            norm_cur = _norm_for_dedup(txt)
            if len(norm_cur) >= 34:
                recent_sentences_norm.add(norm_cur)
            await _publish_delta(txt + " ")

        async def _unhold() -> None:
            """Le récit se résumait à sa phrase d'ouverture : elle est la réponse."""
            nonlocal held_intro
            if held_intro and budget.empty:
                line, held_intro = held_intro, ""
                await _emit_routed_sentence(line, force_narrator=True)
            if held_line and budget.empty and not blows.read(facts or []):
                who, line = held_line
                await _activate_voice(who["role"], who["speaker_id"], who["speaker_name"], who["emotion"])
                await _publish_delta(line + " ")

        def already_talking() -> bool:
            return bool(cur_msg and cur_msg["text"].strip() and cur_msg["speaker_id"] == declared_speaker["speaker_id"])

        async def _drain_pending_line(flush: bool = False) -> None:
            nonlocal pending_line, npc_quote_open, npc_block_said, npc_citing
            while pending_line:
                if gate.wrong:
                    pending_line = ""  # La suite d'une phrase fausse ne vaut rien : le MJ reprend.
                    return
                # Si la ligne est attribuée à un PNJ, découper en priorité sur les guillemets « » "
                if declared_speaker["role"] == "npc" and not npc_citing:
                    q_match = re.search(r"[«»\"]", pending_line)
                    # Le PNJ parlait déjà sans guillemets : ceux-ci citent quelqu'un, il garde la parole.
                    said = npc_block_said + pending_line[:q_match.start()] if q_match else ""
                    if (q_match and npc_quote_open is None and _RE_SPEECH.search(said)
                            and not _is_npc_stage_narration(said, declared_speaker["speaker_name"])):
                        npc_citing, q_match = True, None
                else:
                    q_match = None
                end_match = re.search(r"[.!?…]\]?(?:\s|$)", pending_line)

                if q_match and (not end_match or q_match.start() < end_match.end()):
                    idx = q_match.start()
                    ch = q_match.group(0)
                    before = pending_line[:idx]
                    pending_line = pending_line[idx + 1:]

                    if ch == "«":
                        was_speech = bool(npc_quote_open) if npc_quote_open is not None else False
                        if before.strip():
                            await _emit_routed_sentence(before, force_narrator=not was_speech)
                        npc_quote_open = True
                    elif ch == "»":
                        was_speech = True if npc_quote_open is None else bool(npc_quote_open)
                        if before.strip():
                            await _emit_routed_sentence(before, force_narrator=not was_speech)
                        npc_quote_open = False
                    else:  # '"'
                        if npc_quote_open is None:
                            if not before.strip():
                                npc_quote_open = True
                            elif _is_npc_stage_narration(before, declared_speaker["speaker_name"]) or not _RE_FIRST_PERSON.search(before):
                                await _emit_routed_sentence(before, force_narrator=True)
                                npc_quote_open = True
                            else:
                                await _emit_routed_sentence(before, force_narrator=False)
                                npc_quote_open = False
                        else:
                            await _emit_routed_sentence(before, force_narrator=not npc_quote_open)
                            npc_quote_open = not npc_quote_open
                    continue

                if not end_match and not flush:
                    return
                cut = end_match.end() if end_match else len(pending_line)
                sentence, pending_line = pending_line[:cut], pending_line[cut:]
                if not end_match and already_talking() and len(re.findall(r"\w+", sentence)) <= 3:
                    return  # « … ses manches sont usées. livre » : un mot échappé, pas une phrase.
                if declared_speaker["role"] == "npc" and npc_quote_open is None:
                    npc_block_said += sentence
                force_narr = (
                    declared_speaker["role"] == "npc" and npc_quote_open is False
                )
                await _emit_routed_sentence(sentence, force_narrator=force_narr)

        async def _append_spoken_delta(delta: str, flush: bool = False) -> None:
            nonlocal pending_line
            pending_line += delta
            await _drain_pending_line(flush=flush)

        async def _publish_delta(delta: str) -> None:
            nonlocal cur_spoken_pending
            if not delta:
                return
            if cur_msg is None:
                await _activate_voice("narrator", "narrator", "Maître du Jeu", "grave et immersif")
            assert cur_msg is not None
            if not cur_msg["text"]:
                if not delta.strip():
                    return
                await emit({"type": "message_stream_start", "message": dict(cur_msg)})
            cur_msg["text"] += delta
            cur_spoken_pending += delta
            await emit({"type": "message_stream_delta", "message_id": cur_msg["id"], "delta": delta})

            # Stratégie anti-changement de voix :
            # 1) Pour la 1re phrase du tour, on envoie dès sa fin pour garder ~1,8s avant la 1re voix.
            # 2) Ensuite (l'audio joue déjà !), on garde toute la réplique du personnage en UN SEUL flux
            #    continu FasterQwen3TTS (découpe uniquement si >= 360 car.) pour ne jamais réinitialiser le timbre.
            if timings["t_first_sentence"] is None:
                parts = _SENTENCE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                if len(parts) == 2 and len(parts[0].strip()) >= 28:
                    await _enqueue_sentence(parts[0])
                    cur_spoken_pending = parts[1]
                elif len(cur_spoken_pending) >= 120:
                    c_parts = _SOFT_CLAUSE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                    if len(c_parts) == 2 and len(c_parts[0].strip()) >= 42:
                        await _enqueue_sentence(c_parts[0])
                        cur_spoken_pending = c_parts[1]
            elif len(cur_spoken_pending) >= 360:
                parts = _SENTENCE_SPLIT_RE.split(cur_spoken_pending, maxsplit=1)
                if len(parts) == 2 and len(parts[0].strip()) >= 80:
                    await _enqueue_sentence(parts[0])
                    cur_spoken_pending = parts[1]

        async def _finish_current_speaker() -> None:
            await _drain_pending_line(flush=True)
            await _close_active_msg()

        async def _cue(role: str, sp_id: str, sp_name: str, emotion: str, hint: str) -> None:
            """Le récit désigne qui réagit. Ses paroles viendront de sa fiche, une fois le récit fini."""
            nonlocal in_meta_mode
            await _finish_current_speaker()
            await _set_declared_speaker("narrator", "narrator", "Maître du Jeu", "grave et immersif")
            cues.append({"role": role, "id": sp_id, "name": sp_name, "emotion": emotion, "hint": hint})
            in_meta_mode = "cue"

        async def _speak_cues() -> None:
            """Au plus deux PNJ, celui à qui le joueur parle d'abord. Chacun ne connaît que sa fiche et ce qu'il vient de voir."""
            if answers and answers["id"] not in {c["id"] for c in cues}:
                cues.insert(0, {"role": "npc", "id": answers["id"], "name": answers["name"], "emotion": answers.get("mood") or "expressif", "hint": ""})
            for cue in list({c["id"]: c for c in cues}.values())[:2]:
                told = " ".join(m["text"] for m in saved_messages)
                for _ in range(2):
                    gate.wrong, gate.used, before = None, False, len(saved_messages)
                    line = await cast(cue, cue["hint"].strip(" .\n"), told)
                    if not line:
                        break
                    felt[cue["id"]] = cue.get("felt", "")
                    await _set_declared_speaker(cue["role"], cue["id"], cue["name"], cue["emotion"])
                    await _append_spoken_delta(line, flush=True)
                    await _finish_current_speaker()
                    if len(saved_messages) > before or not gate.wrong:
                        break
                    told += f" (Ne dis pas « {gate.wrong[0][:160]} » : c'est faux, {gate.wrong[1]}.)"

        async def _process_line_header(line: str, is_complete_line: bool) -> bool:
            """Traite une ligne qui commence par `[` dès que `]` est reçu (ou fin de ligne).
            Retourne True si on doit interrompre le stream (cas `[ROLL: ...]`)."""
            nonlocal in_meta_mode, meta_state_raw, meta_memory_raw, meta_suggestions_raw, intercept_plan
            stripped = line.strip()
            if not stripped:
                return False
            # L'espace finale sépare ce morceau du suivant : la perdre colle deux mots (« se lèveet »).
            gap = " " if is_complete_line or line[-1:].isspace() else ""

            # 1. Interception mécanique (uniquement avant toute parole si allow_roll=True)
            if allow_roll and not any_spoken_emitted and cur_msg is None and not pending_line.strip():
                plan = self._parse_roll_intercept(stripped, actual_pid)
                if plan:
                    intercept_plan = plan
                    return True

            # 2. Balises de fin de tour (non parlées)
            m = _RE_STATE.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "state"
                meta_state_raw += m.group(1) + ("\n" if is_complete_line else "")
                return False

            m = _RE_MEMORY.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "memory"
                meta_memory_raw += m.group(1) + gap
                return False

            m = _RE_SUGGESTIONS.match(stripped)
            if m:
                await _finish_current_speaker()
                in_meta_mode = "suggestions"
                meta_suggestions_raw += m.group(1) + gap
                return False

            if _RE_ACTION_IGNORE.match(stripped) or _RE_ROLL.match(stripped) or _RE_COMBAT_START.match(stripped) or _RE_COMBAT_ACTION.match(stripped):
                await _finish_current_speaker()
                in_meta_mode = "" if is_complete_line else "ignore"
                return False

            # 3. Balise [NARRATEUR]
            m = _RE_NARRATOR.match(stripped)
            if m:
                in_meta_mode = ""
                await _set_declared_speaker("narrator", "narrator", "Maître du Jeu", "grave et immersif")
                rest = m.group(1)
                if rest:
                    await _append_spoken_delta(rest + gap)
                return False

            # 4. Balise [PNJ:Nom|émotion] ou [Nom|émotion] (jamais un mot méta comme [réflexion])
            m = _RE_NPC_EXPLICIT.match(stripped) or _RE_NPC_PIPED.match(stripped)
            if m:
                raw_name = m.group(1).strip()
                if raw_name.lower() in _IGNORED_SPEAKER_NAMES:
                    await _finish_current_speaker()
                    in_meta_mode = "" if is_complete_line else "ignore"
                    return False
                in_meta_mode = ""
                emo = m.group(2) or "expressif"
                rest = m.group(3)
                rest = rest + gap if rest else ""
                role, sp_id, sp_name = self._resolve_speaker_identity(snapshot, raw_name)
                if sp_id.startswith("tmp_"):  # Un inconnu au téléphone n'a pas de visage.
                    recent = self.db.list_messages(campaign_id, limit=8)
                    sp_id = calls.voice_of(
                        sp_id, sp_name, " ".join([*(m["text"] for m in saved_messages), cur_msg["text"] if cur_msg else "", pending_line]),
                        next((m["text"] for m in reversed(recent) if m["role"] == "player"), ""), recent)
                gone = any(c["id"] == sp_id and (not c.get("alive", True) or int(c["hp"]) <= 0)
                           for c in (snapshot.get("combat") or {}).get("combatants") or [])
                if role == "npc" and (gone or any(n["id"] == sp_id and (not n["is_alive"] or
                        n["location_id"] != loc_id and sp_id not in called) for n in snapshot["npcs"])):
                    await _finish_current_speaker()
                    in_meta_mode = "" if is_complete_line else "ignore"
                    return False
                if any(raw_name.casefold() in (p["name"].casefold(), p["name"].split()[0].casefold())
                       for p in snapshot["players"]):
                    await _finish_current_speaker()
                    in_meta_mode = "" if is_complete_line else "ignore"
                    return False
                if sp_id in (lines or {}):
                    # Il a déjà tout dit : ce que le modèle lui invente est remplacé par sa phrase, une seule fois.
                    await _finish_current_speaker()
                    if sp_id not in stocked:
                        await _stock(sp_id, sp_name, emo)
                        await _close_active_msg()
                    in_meta_mode = "" if is_complete_line else "ignore"
                    return False
                if cast:
                    await _cue(role, sp_id, sp_name, emo, rest)
                    return False
                await _set_declared_speaker(role, sp_id, sp_name, emo)
                if rest:
                    await _append_spoken_delta(rest)
                return False

            # 4b. Balise simple [NomDuPNJ] sans pipe si elle correspond à un PNJ présent
            m_bare = _RE_NPC_BARE.match(stripped)
            if m_bare:
                cand_name = m_bare.group(1).strip()
                matched_npc = _match_inline_present_npc(cand_name)
                if matched_npc:
                    in_meta_mode = ""
                    rest = m_bare.group(2)
                    if cast:
                        await _cue("npc", matched_npc["id"], matched_npc["name"], matched_npc.get("mood") or "expressif", rest or "")
                        return False
                    await _set_declared_speaker("npc", matched_npc["id"], matched_npc["name"], matched_npc.get("mood") or "expressif")
                    if rest:
                        await _append_spoken_delta(rest + gap)
                    return False

            # Balise inconnue du type [blabla] en début de ligne : ignorer silencieusement si c'est une note interne
            if stripped.startswith("[") and "]" in stripped:
                tag_inner = stripped[1:stripped.index("]")].strip().lower()
                if any(w in tag_inner for w in _IGNORED_SPEAKER_NAMES):
                    await _finish_current_speaker()
                    in_meta_mode = "" if is_complete_line else "ignore"
                    return False

            # Pas une balise reconnue : traiter comme texte normal
            if in_meta_mode == "cue":
                cues[-1]["hint"] += line
            elif in_meta_mode == "state":
                meta_state_raw += line
            elif in_meta_mode == "memory":
                meta_memory_raw += line
            elif in_meta_mode == "suggestions":
                meta_suggestions_raw += line
            elif in_meta_mode != "ignore":
                await _append_spoken_delta(line)
            return False

        # ===================== BOUCLE DE STREAMING LLM ==============

        line_started_with_bracket = False
        header_resolved = False

        # `thought` : la seconde passe raconte un résultat déjà tranché, elle réfléchit trois fois moins.
        think = max(0, int(settings.get("llm_think_tokens", 0) or 0)) // thought

        async def _stock(npc_id: str, name: str, mood: str) -> None:
            """La phrase de fin d'un PNJ qui a tout dit : toujours la même, dite par le jeu, sans passer par les filtres du récit."""
            await _drain_pending_line(flush=True)
            await _activate_voice("npc", npc_id, name, mood or "expressif")
            await _publish_delta((lines or {})[npc_id] + " ")
            stocked.add(npc_id)

        reread = relecture.Reread(system_prompt + user_prompt)

        async def tokens():
            if interlocutor and mute and interlocutor["id"] in (lines or {}):
                await _stock(interlocutor["id"], interlocutor["name"], interlocutor["mood"])
                timings["t_first_token"] = round(time.perf_counter() - t_turn_start, 3)
                return
            if interlocutor:
                asked = json.loads(user_prompt)
                before = ((asked.get("échanges") or [{}])[-1].get("réponse") or "")
                for thinking in (think, 0):
                    answer = await llama_service.chat(system_prompt=system_prompt, user_prompt=user_prompt,
                                                      max_tokens=100 + 3 * budget.npc_words, temperature=0.55, think=thinking)
                    if mark := await reread.refused(answer):
                        second = await llama_service.chat(system_prompt=system_prompt, user_prompt=user_prompt,
                                                          max_tokens=100 + 3 * budget.npc_words, temperature=relecture.COOLER, think=thinking)
                        first = answer
                        if second.strip() and await relecture.score(second, reread.known) < mark:
                            answer = second
                        relecture.note(first, mark, second, answer)
                    felt[interlocutor["id"]] = tones.split(answer.strip())[0]
                    line = npc_dialogue.straight(npc_dialogue.spoken_line(blows.latin_only(answer), asked["paroles"],
                                                                          keep=budget.npc_sentences, words=0 if budget.fight else budget.npc_words), before)
                    if not npc_dialogue.broken(line) and (not admits or topics.delivered(admits, line, some=True)):
                        break  # Un aveu à demi-mot, ou une réponse à côté, est redemandé une fois.
                line = npc_dialogue.allowed(line, snapshot["players"], asked["paroles"])
                if npc_dialogue.broken(line):
                    line = "Je préfère ne pas me prononcer."
                await _set_declared_speaker("npc", interlocutor["id"], interlocutor["name"], interlocutor["mood"])
                await _append_spoken_delta(" ".join(line.split()), flush=True)
                if interlocutor["id"] in (lines or {}) and (not admits or topics.delivered(admits, line)):
                    await _stock(interlocutor["id"], interlocutor["name"], interlocutor["mood"])
                timings["t_first_token"] = round(time.perf_counter() - t_turn_start, 3)
                return
            nonlocal meta_state_raw, meta_memory_raw, meta_suggestions_raw, held_intro
            prompt, thinking = cyber.fit(user_prompt, cyber.world_of(snapshot["campaign"])), think
            while True:
                def ask(cooler: float | None, prompt=prompt, thinking=thinking) -> AsyncIterator[str]:
                    return llama_service.stream_chat(
                        system_prompt=system_prompt,
                        user_prompt=prompt,
                        temperature=cooler or float(settings.get("llm_temperature", 0.78)),
                        # Assez long pour que [STATE], [MEMORY] et [SUGGESTIONS] ne soient pas coupés.
                        max_tokens=700 if budget.words <= 60 and not budget.free else 900,
                        think=thinking,
                    )

                source = reread.stream(ask)
                async for token in brevity.formatted(source, budget):
                    yield blows.latin_only(token)
                    if gate.wrong:
                        break
                if not gate.wrong:
                    return
                await source.aclose()
                told = " ".join([*(m["text"] for m in saved_messages), cur_msg["text"] if cur_msg else ""]).strip()
                logger.info("Phrase refusée avant affichage : %s", gate.wrong)
                prompt, thinking = user_prompt + gate.again(told), think // 3
                meta_state_raw = meta_memory_raw = meta_suggestions_raw = held_intro = ""
                timings["rewritten"] = 1
                yield "\n[NARRATEUR] "

        try:
            async for combined in _tags_on_own_line(tokens()):
                if timings["t_first_token"] is None:
                    timings["t_first_token"] = round(time.perf_counter() - t_turn_start, 3)

                # Traiter les retours à la ligne proprement token par token
                segments = combined.split("\n")
                for seg_i, seg in enumerate(segments):
                    is_newline = seg_i < len(segments) - 1

                    if not header_resolved:
                        line_buf += seg
                        s_lstrip = line_buf.lstrip()
                        if not s_lstrip:
                            if is_newline:
                                line_buf = ""
                                if in_meta_mode == "ignore":
                                    in_meta_mode = ""
                            continue

                        if s_lstrip.startswith("["):
                            line_started_with_bracket = True
                            upper_prefix = s_lstrip[:18].upper()
                            is_roll_tag = any(k in upper_prefix for k in ("[ROLL", "[JET", "[COMBAT_"))
                            # Dès que `]` arrive, résoudre IMMÉDIATEMENT la balise (y compris [ROLL: ...] sans attendre \n !)
                            if "]" in s_lstrip:
                                should_stop = await _process_line_header(line_buf, is_newline)
                                line_buf = ""
                                header_resolved = not is_newline
                                if is_newline and in_meta_mode in ("ignore", "cue"):
                                    in_meta_mode = ""
                                if should_stop:
                                    break
                            elif is_newline or len(line_buf) > (420 if is_roll_tag else 120):
                                should_stop = await _process_line_header(line_buf, is_newline)
                                line_buf = ""
                                header_resolved = not is_newline
                                if is_newline and in_meta_mode in ("ignore", "cue"):
                                    in_meta_mode = ""
                                if should_stop:
                                    break
                        else:
                            # La ligne ne commence pas par `[` → flux direct !
                            header_resolved = not is_newline
                            chunk_out = line_buf + (" " if is_newline else "")
                            line_buf = ""
                            if in_meta_mode == "cue":
                                cues[-1]["hint"] += chunk_out
                                in_meta_mode = "" if is_newline else "cue"
                            elif in_meta_mode == "state":
                                meta_state_raw += chunk_out + ("\n" if is_newline else "")
                            elif in_meta_mode == "memory":
                                meta_memory_raw += chunk_out
                            elif in_meta_mode == "suggestions":
                                meta_suggestions_raw += chunk_out
                            elif in_meta_mode != "ignore":
                                await _append_spoken_delta(chunk_out)
                            elif is_newline:
                                in_meta_mode = ""
                    else:
                        # Suite d'une ligne déjà résolue
                        chunk_out = seg + (" " if is_newline else "")
                        if in_meta_mode == "cue":
                            cues[-1]["hint"] += chunk_out
                        elif in_meta_mode == "state":
                            meta_state_raw += seg + ("\n" if is_newline else "")
                        elif in_meta_mode == "memory":
                            meta_memory_raw += chunk_out
                        elif in_meta_mode == "suggestions":
                            meta_suggestions_raw += chunk_out
                        elif in_meta_mode != "ignore" and chunk_out:
                            await _append_spoken_delta(chunk_out)

                        if is_newline:
                            header_resolved = False
                            line_started_with_bracket = False
                            line_buf = ""
                            if in_meta_mode in ("ignore", "cue"):
                                in_meta_mode = ""

                if intercept_plan is not None:
                    break

            # Vider un éventuel reliquat en fin de flux
            if intercept_plan is None and line_buf.strip():
                await _process_line_header(line_buf, True)
            if intercept_plan is None:
                await _finish_current_speaker()
                await _unhold()
                await _finish_current_speaker()
                story = " ".join(m["text"] for m in saved_messages if m["role"] == "narrator")
                if story and (missed := blows.untold(facts or [], story)):
                    await _activate_voice("narrator", "narrator", "Maître du Jeu", "grave et immersif")
                    await _publish_delta(missed + " ")
                    await _finish_current_speaker()
                if cast and not interlocutor:
                    await _speak_cues()
                if talks and not coda and not interlocutor:
                    voiced: dict[str, str] = {}
                    for m in saved_messages:
                        if m["role"] == "npc":
                            voiced[m["speaker_id"]] = f"{voiced.get(m['speaker_id'], '')} {m['text']}"
                    if off := topics.leaving(talks, voiced, heard):
                        await _activate_voice("npc", off["npc"]["id"], off["npc"]["name"], "pressé")
                        await _publish_delta(off["line"] + " ")
                        await _finish_current_speaker()
                if coda and saved_messages:
                    await _activate_voice("npc", coda["id"], coda["name"], "pressant")
                    await _publish_delta(coda["says"] + " ")
                    await _finish_current_speaker()
                if saved_messages and (following := _next_up(fight, actual_pid)):
                    await _activate_voice("narrator", "narrator", "Maître du Jeu", "vif")
                    await _publish_delta(f"À {following} de jouer. ")
                    await _finish_current_speaker()
                elif saved_messages and (asked := ending.call(self.engine, campaign_id)):
                    await _activate_voice("narrator", "narrator", "Maître du Jeu", "grave")
                    await _publish_delta(asked + " ")
                    await _finish_current_speaker()
        except Exception as exc:
            logger.exception("Erreur pendant le stream LLM: %s", exc)
            if not saved_messages and intercept_plan is None:
                err_msg = self.db.add_message(
                    campaign_id,
                    {
                        "role": "narrator",
                        "speaker_id": "narrator",
                        "speaker_name": "Maître du Jeu",
                        "emotion": "calme",
                        "text": "Le MJ s'est arrêté avant de raconter ce tour. Annulez ce tour, puis rejouez-le."
                                + (f" {exc}" if isinstance(exc, ModelDown) else ""),
                        "rolls": rolls_for_first_msg,
                        "location_id": loc_id,
                    },
                )
                saved_messages.append(err_msg)
                await emit({"type": "message", "message": err_msg})
        finally:
            if tts_task is not None:
                await tts_queue.put(None)
                await tts_task

        state_patch = _parse_state(meta_state_raw)
        suggestions = [
            s.strip(" -•\"'")
            for s in re.split(r"\||;", meta_suggestions_raw)
            if s.strip(" -•\"'")
        ][:4]

        return {
            "intercept_plan": intercept_plan,
            "messages": saved_messages,
            "state_patch": state_patch,
            "memory_note": "" if omitted_gesture else meta_memory_raw.strip(),
            "suggested_actions": suggestions,
            "timings": timings,
        }

    @staticmethod
    def _encounter_targets(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Les créatures d'une rencontre n'ont pas forcément de fiche PNJ."""
        camp = snapshot["campaign"]
        won = (camp.get("director_meta") or {}).get("encounters_won", [])
        known = {n["name"].casefold(): n for n in snapshot["npcs"]}
        targets = {}
        for node in snapshot["director"]["nodes"]:
            if (node["location_id"] != home(camp) or node["status"] not in ("active", "available")
                    or node["node_key"] in won):
                continue
            encounter = node.get("encounter") or {}
            if not isinstance(encounter, dict):
                continue
            group = []
            for entry in encounter.get("enemies") or []:
                spec = {"name": entry} if isinstance(entry, str) else entry
                if not isinstance(spec, dict) or not spec.get("name"):
                    continue
                npc = known.get(spec["name"].casefold())
                if npc and npc not in snapshot["present_npcs"]:
                    continue
                group.append({**spec, "npc_id": npc["id"]} if npc else spec)
            for index, enemy in enumerate(group):
                key = enemy.get("npc_id") or f"enc:{node['node_key']}:{index}"
                targets[key] = {**enemy, "id": key, "group": group, "encounter_key": node["node_key"]}
        return targets

    def _read_gesture(self, campaign_id: str, snapshot: dict[str, Any], text: str,
                      button_target: str = "") -> tuple[str, dict[str, Any] | None]:
        """Qui le joueur frappe, maîtrise, exécute ou relâche-t-il ? ('', None) laisse le MJ juger."""
        held = self.engine.captives(campaign_id)
        npcs = {n["id"]: n for n in snapshot["present_npcs"]}
        combat = snapshot.get("combat") or {}
        foes = [{**c, "role": npcs.get(c["id"], c).get("role", "")} for c in combat.get("combatants") or []
                if c["kind"] == "enemy" and c.get("alive", True) and int(c["hp"]) > 0]
        if combat.get("active"):
            candidates = foes
        else:
            ready = self._encounter_targets(snapshot)
            candidates = [{**n, **ready.get(n["id"], {})} for n in npcs.values()]
            candidates += [c for key, c in ready.items() if key not in npcs]
            candidates += [c for c in foes if c["id"] in held and c["id"] not in npcs]
        if button_target:
            return "attack", next((c for c in candidates if c["id"] == button_target), None)
        speaker = next((m["speaker_id"] for m in reversed(snapshot.get("messages") or [])
                        if m.get("role") == "npc" and m.get("location_id") in ("", None, snapshot["campaign"]["current_location_id"])), "")
        # Un nom explicite, même absent, passe avant le dernier interlocuteur de la scène.
        ids = {c["id"] for c in candidates}
        absent = [n for n in snapshot["npcs"] if n["id"] not in ids and n["is_alive"] and
                  any(re.search(rf"\b{re.escape(part)}\b", text, re.I) for part in n["name"].split()
                      if len(part) >= 3 and not _COMMON_FIRST.match(part))]
        gesture, target = combat_intent.read(text, candidates + absent, speaker, set(held), fighting=bool(combat.get("active")))
        if not combat.get("active"):
            tied = [c for c in candidates if c["id"] in held]
            if not gesture and len(tied) == 1 and combat_intent.strikes_on(text):
                gesture, target = "attack", tied[0]  # « J'attaque encore » : le seul qui soit encore à leur merci.
            if gesture in ("attack", "execute") and target and target["id"] in held:
                return gesture, {**target, "held": True}
        if target and gesture == "attack" and target["id"] in npcs:
            return gesture, target  # Présent mais hors de la mêlée : il y entre malgré lui.
        if not target and not gesture and not combat.get("active") and (several := combat_intent.unclear(text, candidates)):
            who = [n["name"] if n.get("met_by_party") else n.get("title") or n.get("role") or n["name"] for n in several[:4]]
            raise npc_dialogue.DialogueError(f"Qui visez-vous : {', '.join(who[:-1])} ou {who[-1]} ?")
        if target and target["id"] not in ids and not combat.get("active"):
            # Un métier désigne d'abord quelqu'un d'ici : « l'aubergiste » n'est pas l'aubergiste d'un autre bourg.
            named = any(re.search(rf"\b{re.escape(part)}\b", text) for part in target["name"].split() if part[:1].isupper() and len(part) >= 3)
            near = [] if named else combat_intent._best(text, candidates, "role") or combat_intent.someone(text, candidates)
            return (gesture, near[0]) if near else ("absent", target)
        if target and target["id"] not in ids:
            raise npc_dialogue.DialogueError("Cette cible est absente ou hors de la mêlée. Aucun coup n'a été porté.")
        if target and target.get("encounter_key") and gesture != "attack" and target["id"] not in npcs:
            return "", None
        return gesture, target

    @staticmethod
    def _discovering(snapshot: dict[str, Any], text: str, goal: dict[str, Any] | None, choices: list[dict[str, Any]]) -> bool:
        """Le groupe est sur le point d'entrer dans un lieu qu'il n'a jamais vu : le récit doit pouvoir le peindre."""
        if goal or choices or not (combat_intent.moves(text) or re.search(r"\b(?:avanc|continu|poursuiv|suiv|explor)\w*", text or "", re.I)):
            return False
        ways = (snapshot.get("current_location") or {}).get("connections") or []
        return any(l["id"] in ways and not l["discovered"] for l in snapshot["locations"])

    def _threat(self, campaign_id: str, player: dict[str, Any], npc: dict[str, Any]) -> tuple[dict[str, Any], str]:
        stats = player.get("stats") or {}
        stat = "FOR" if int(stats.get("FOR", 10)) > int(stats.get("CHA", 10)) else "CHA"
        return self.engine.execute_skill_check(campaign_id, player["id"], stat, "Intimidation", consequences.threat_dc(npc))

    def _violent_roll(self, snapshot: dict[str, Any], plan: dict[str, Any], text: str) -> dict[str, Any] | None:
        """Le modèle demande un simple jet pour un coup : sans cette lecture, il touche sans jamais blesser."""
        check = next((c for c in plan.get("skill_checks") or [] if isinstance(c, dict)), None)
        if not check or consequences.read_words(text)[1] in ("menace", "vol"):
            return None
        reason = str(check.get("reason") or "")
        hit = rf"\b(?:{combat_intent._KILL}|{combat_intent._HIT})"
        said = " ".join(combat_intent.affirmed_clauses(combat_intent._THREAT_TAIL.sub("", text)))
        if not (re.search(hit, reason, re.I) or re.search(hit, said, re.I) or _RE_FIGHT_SKILL.search(str(check.get("skill") or ""))):
            return None
        combat = snapshot.get("combat") or {}
        npcs = {n["id"]: n for n in snapshot["present_npcs"]}
        if combat.get("active"):
            pool = [c for c in combat.get("combatants") or [] if c["kind"] == "enemy" and c.get("alive", True) and int(c["hp"]) > 0]
        else:
            ready = self._encounter_targets(snapshot)
            pool = [{**n, **ready.get(n["id"], {})} for n in npcs.values()] + [c for k, c in ready.items() if k not in npcs]
        for words in (reason, said):
            for field in ("name", "role"):
                found = combat_intent._best(words, pool, field)
                if len(found) == 1:
                    return found[0]
        return None

    def _improvised_place(self, campaign_id: str, patch: dict[str, Any]) -> list[dict[str, Any]]:
        """Lieu ordinaire que le MJ ouvre pour suivre le joueur : un seul, et jamais l'entrée d'un lieu fermé."""
        wanted = " ".join(str(patch.get("move_to_location") or "").split())[:60]
        made = next((p for p in patch.get("new_locations") or [] if isinstance(p, dict)
                     and tv.plain(p.get("name")) == tv.plain(wanted)), None)
        if not made or len(wanted) < 4:
            return []
        places = self.db.list_locations(campaign_id)
        known = {w for l in places if l["discovered"] for w in tv.plain(l["name"]).split()}
        closed = {w for l in places if self.engine.director.is_sealed(campaign_id, l)
                  for w in tv.plain(l["name"]).split() if len(w) >= 5} - known
        if closed & set(tv.plain(wanted).split()):
            return []
        here = (self.db.get_campaign(campaign_id) or {}).get("current_location_id", "")
        patch["move_to_location"] = wanted
        return [{"name": wanted, "description": str(made.get("description") or "")[:300], "connections": [here]}]

    @staticmethod
    def _spends_turn(snapshot: dict[str, Any], player: dict[str, Any], text: str, gesture: str, friend_hit: Any) -> bool:
        """Ce geste demande-t-il que ce soit son tour ? Parler, se rendre ou demander une trêve se fait à tout moment."""
        combat = snapshot.get("combat") or {}
        if combat_intent.yields(text) or combat_intent.truce(text) or combat_intent.fallen(text, combat.get("combatants") or []):
            return False
        if gesture in ("attack", "seize", "execute") or friend_hit:
            return True
        going = "flee" if rooms.leaving(snapshot, text) else combat_intent.moves(text)
        if gesture or going == "flee" and combat.get("opened_by"):
            return False  # Cesser une bagarre qu'on a soi-même ouverte ne demande pas d'attendre.
        return bool(going or combat_intent.stance(text) or _drunk_potion(player, text) or _healed_friend(snapshot, player, text))

    async def _too_early(self, campaign_id: str, hero: str, waiting: str, text: str, skipped: tuple[list[dict[str, Any]], list[str]],
                         emit: EmitFn) -> dict[str, Any]:
        """Pas son tour : la règle est dite, rien n'est raconté et rien ne change."""
        said = (f"Ce n'est pas encore à {hero} de jouer, c'est le tour de {waiting}. Rien ne s'est passé : "
                "gardez cette action pour votre tour. En attendant, vous pouvez parler.")
        answer = await self._say_off_game(campaign_id, said, {"question": text, "asked_by": hero}, emit)
        return {"player_message": None, "rolls": skipped[0], "facts": skipped[1] + [f"⏳ C'est à {waiting} d'agir."], "messages": [],
                "assistant": answer, "suggested_actions": [], "state": self.engine.get_snapshot(campaign_id), "timings": {}}

    def _goal(self, campaign_id: str, player_id: str, text: str) -> str:
        fighters = ((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("combatants") or []
        roles = {n["id"]: n.get("role", "") for n in self.db.list_npcs(campaign_id)}
        return combat_intent.destination(text, [{**c, "role": roles.get(c["id"], "")} for c in fighters], player_id)

    @staticmethod
    def _improvised(player: dict[str, Any], text: str) -> dict[str, Any] | None:
        """Coup de poing ou objet lancé. Une arme de la fiche reste prioritaire."""
        if combat_intent.weapon_named(text, player.get("inventory") or []):
            return None
        return combat_intent.improvised(text)

    def _resolve_gesture(self, campaign_id: str, player: dict[str, Any], gesture: str,
                         target: dict[str, Any] | None, text: str, weapon: str = "",
                         spell: str = "") -> tuple[list[dict[str, Any]], list[str]]:
        if gesture == "attack" and not ((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"):
            if target.get("held") and not spell:
                return self.engine.strike_captive(campaign_id, player, target, weapon or combat_intent.weapon_named(
                    text, player.get("inventory") or []), self._improvised(player, text))
            # Frapper quelqu'un ouvre le combat, et le premier coup compte.
            foe = {k: target.get(k) for k in ("name", "role", "ac", "attack_bonus", "damage_dice")}
            combat, rolls, notes = self.engine.start_combat(
                campaign_id, target.get("group") or [{**foe, "npc_id": target["id"]}],
                reason=f"{player['name']} attaque {target['name']}", first=player["id"],
                encounter_key=target.get("encounter_key", ""))
            if not combat.get("active"):
                return rolls, notes
            if target.get("encounter_key"):
                target = next((c for c in combat["combatants"] if c["kind"] == "enemy" and c["name"] == target["name"]), None)
                if not target:
                    return rolls, notes
            o_rolls, o_notes = self._resolve_gesture(campaign_id, player, "attack", target, text, weapon, spell)
            return rolls + o_rolls, notes + o_notes
        if gesture == "yield" and not ((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"):
            return [], self.engine.imprison(
                campaign_id, [p["id"] for p in self.db.list_players(campaign_id)
                              if p["id"] == player["id"] or combat_intent.yields(text) == "all"], "la garde")
        if gesture == "yield" and combat_intent.yields(text) == "all":
            # « On se rend » vaut pour tous : inutile d'attendre son tour.
            first = self.engine.current_fighter(campaign_id) or {}
            player = next((p for p in self.db.list_players(campaign_id) if p["id"] == first.get("id")), player)
        if gesture == "escape":
            return self.engine.break_free(campaign_id, player)
        if gesture == "release":
            return [], self.engine.free_captives(campaign_id, target_id=target["id"])
        if ((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"):
            joined: list[str] = []
            if gesture == "attack" and target and target["id"] not in {
                    c["id"] for c in self.db.get_campaign(campaign_id)["combat"]["combatants"]}:
                foe = {k: target.get(k) for k in ("name", "role", "ac", "attack_bonus", "damage_dice")}
                _, joined = self.engine.enlist(campaign_id, [{**foe, "npc_id": target["id"], "innocent": consequences.is_innocent(target)}],
                                               f"{player['name']} attaque {target['name']}", player["id"])
            self.engine.let_act(campaign_id, player["id"])
            if spell:
                a_rolls, a_notes = spellcraft.cast(self.engine, campaign_id, player, spell, target["id"], spellcraft.slot_said(text))
                return a_rolls, joined + a_notes
            a_rolls, a_notes = self.engine.execute_player_combat_action(
                campaign_id, player["id"], action=gesture, target_hint=(target or {}).get("id"),
                goal=(self._goal(campaign_id, player["id"], text) if gesture == "act"
                      else combat_intent.yields(text) if gesture == "yield" else ""),
                meters=combat_intent.meters_said(text) if gesture == "act" else None,
                improvised=self._improvised(player, text) if gesture == "attack" else None,
                weapon_or_item=weapon or combat_intent.weapon_named(text, player.get("inventory") or []))
            return a_rolls, joined + a_notes
        if gesture == "execute":
            return [], self.engine.execute_captive(campaign_id, player, target)
        return self.engine.seize(campaign_id, player, target)

    def _spell_target(self, campaign_id: str, snapshot: dict[str, Any], hero: dict[str, Any], spell: str, text: str,
                      gesture: str, target: dict[str, Any] | None, friend: dict[str, Any] | None) -> dict[str, Any] | None:
        """Qui le sort vise. Hors combat, une créature nommée du lieu ; None si le joueur vise une chose ou personne."""
        if srd.POWERS[spell]["who"] == "foe":
            if friend:
                return friend
            if target and gesture == "attack":
                return target
            if not (snapshot.get("combat") or {}).get("active"):
                pool = [*snapshot["present_npcs"], *self._encounter_targets(snapshot).values()]
                for field in ("name", "role"):
                    if found := combat_intent._best(text, pool, field):
                        return found[0]
        wanted = spellcraft.aim(self.engine, snapshot, hero, spell, text)
        everyone = [*((snapshot.get("combat") or {}).get("combatants") or []), *snapshot["players"], *snapshot["present_npcs"]]
        return next((c for c in everyone if c["id"] == wanted), None)

    def _cast(self, campaign_id: str, hero: dict[str, Any], spell: str, target: dict[str, Any] | None, text: str,
              thing: bool) -> tuple[list[dict[str, Any]], list[str]]:
        """Lance le sort. Une agression ouvre le combat, un charme ou un ordre non."""
        power, combat = srd.POWERS[spell], (self.db.get_campaign(campaign_id) or {}).get("combat") or {}
        hostile = power["who"] == "foe" and target and "archetype" not in target
        if why := spellcraft.blocked(self.engine, campaign_id, hero, spell, target if hostile else None):
            return [], [why]
        fighting = {c["id"] for c in combat.get("combatants") or []} if combat.get("active") else set()
        if hostile and target["id"] not in fighting and not (power.get("social") and not combat.get("active")):
            return self._resolve_gesture(campaign_id, hero, "attack", target, text, spell=spell)
        return spellcraft.cast(self.engine, campaign_id, hero, spell, (target or {}).get("id", ""), spellcraft.slot_said(text), thing)

    async def handle_player_turn(
        self,
        campaign_id: str,
        player_id: str | None,
        player_name: str,
        player_text: str,
        action_type: str = "narrative",
        target_id: str | None = None,
        item_name: str | None = None,
        emit: EmitFn | None = None,
    ) -> dict[str, Any]:
        """Traite un tour complet en streaming bout-en-bout (LLM stream → FasterQwen3TTS PCM stream)."""
        t_turn_start = time.perf_counter()

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        self.engine.director.sync_graph(campaign_id)
        snapshot = self.engine.get_snapshot(campaign_id)
        camp = snapshot["campaign"]
        loc_id = camp.get("current_location_id", "")
        if action_type == "narrative":
            player_text = party.heard(player_text, [p["name"] for p in [*snapshot["players"], *snapshot["present_npcs"]]])

        player = self.db.get_player(player_id) if player_id else None
        if player and player["campaign_id"] != campaign_id:
            raise npc_dialogue.DialogueError("Ce personnage ne fait pas partie de cette campagne.")
        if not player and snapshot["players"]:
            low = (player_name or "").lower().strip()
            player = next((p for p in snapshot["players"] if p["name"].lower() == low), snapshot["players"][0])
        actual_pid = player["id"] if player else ""
        actual_pname = player["name"] if player else (player_name or "Joueur")
        if ending.closed(camp) and off_game.classify(player_text, action_type) == "":
            raise npc_dialogue.DialogueError("L'aventure est terminée. Touchez « Continuer librement » pour rejouer dans ce monde.")
        # Rien n'est joué tant que Qwen 4 n'est pas là : ni dé, ni tour perdu, ni réponse d'un autre modèle.
        if off_game.classify(player_text, action_type) == "" or (
                action_type == "narrative" and npc_dialogue.addressed(snapshot, player_text)[0]):
            if llama_service.active_backend() == "llama_cpp" and not llama_service.is_loaded():
                await _emit({"type": "gm_status", "status": "loading", "detail": "Le MJ se réveille…"})
            try:
                await llama_service.require()
            except ModelDown as exc:
                raise npc_dialogue.DialogueError(f"{exc} Rien n'a été joué : refaites votre action ensuite.") from exc
        # Le combat n'attend jamais un héros dont le joueur est parti.
        skipped: tuple[list[dict[str, Any]], list[str]] = ([], [])
        turn_of = self.engine.current_fighter(campaign_id)
        if turn_of and turn_of["id"] != actual_pid and self.engine.is_away(campaign_id, turn_of) and off_game.classify(player_text, action_type) == "":
            self.db.push_undo(campaign_id, f"{actual_pname} : {player_text}")
            skipped = self.engine.skip_away(campaign_id, actual_pid)
            snapshot = self.engine.get_snapshot(campaign_id)
            player = self.db.get_player(actual_pid) or player
            await _emit({"type": "mechanics", "rolls": skipped[0], "facts": skipped[1]})
            await _emit({"type": "state_update", "state": snapshot})
        fighter = self.engine.current_fighter(campaign_id) if action_type.startswith("combat_") or action_type == "cast" else None
        if fighter and fighter["id"] != actual_pid:
            raise npc_dialogue.DialogueError(f"C'est à {fighter['name']} d'agir dans ce combat.")
        self._muted.discard(campaign_id)

        interlocutor, speech = (npc_dialogue.addressed(snapshot, player_text)
                                 if action_type == "narrative" else (None, player_text))
        # Question hors jeu (bouton, « MJ, … » ou demande évidente) : le MJ répond, l'histoire ne bouge pas.
        off_kind = "" if interlocutor else off_game.classify(player_text, action_type)
        if off_kind:
            answer = await self.answer_off_game(campaign_id, off_kind, actual_pid, actual_pname, player_text, emit=_emit)
            return {
                "player_message": None,
                "rolls": [],
                "facts": [],
                "messages": [],
                "assistant": answer,
                "suggested_actions": answer.get("suggested_actions", []),
                "state": self.engine.get_snapshot(campaign_id),
                "timings": {},
            }

        # COMPRENDRE : le modèle traduit la phrase en fiche. Les règles lisent ensuite `player_text`, sans ambiguïté ;
        # `spoken` reste ce que le joueur a dit : c'est ce qui s'affiche, se raconte et s'entend.
        spoken, meaning, routed = player_text, understand.Meaning(), False
        if action_type == "narrative" and player and player_text.strip() and settings.get("gm_understand"):
            await _emit({"type": "gm_status", "status": "thinking", "detail": "Le MJ vous écoute…"})
            meaning = await understand.understand(snapshot, player, player_text)
            player_text = meaning.text or player_text
            if srd.POWERS.get(spellcraft.wanted(spoken, player)[0], {}).get("kind") == "heal":
                player_text = spoken  # « J'injecte un trauma à Nova » : le soin est dit en clair, la traduction ne peut que se tromper de cible.
            if interlocutor and meaning.text and any(a.kind not in understand.SPEECH for a in meaning.acts) and not spoken.lstrip().startswith("@"):
                interlocutor = None  # « Karl, je t'attaque » : il parle, mais surtout il agit.
            elif not interlocutor and meaning.to and int(player["hp"]) > 0:
                interlocutor, speech, routed = meaning.to, spoken, True
        words = (meaning.text if meaning.acts else speech) if interlocutor else speech
        answers = meaning.listener if settings.get("gm_cast") else None

        started_in_combat = bool((snapshot.get("combat") or {}).get("active"))
        gesture, target = "", None
        friend_hit = missing = None
        if action_type == "narrative" and player and not interlocutor and int(player["hp"]) > 0:
            friend_hit = party.struck_hero(player_text, player, snapshot["players"], [
                *snapshot["present_npcs"], *(c for c in snapshot["combat"].get("combatants") or [] if c["kind"] == "enemy")])
        elif action_type == "combat_attack" and player and int(player["hp"]) > 0:
            friend_hit = next((p for p in snapshot["players"] if p["id"] == target_id and p["id"] != player["id"]), None)
        if action_type in ("narrative", "combat_attack") and player and not interlocutor and not friend_hit:
            if action_type == "combat_attack" and int(player["hp"]) <= 0:
                raise npc_dialogue.DialogueError("Ce héros doit reprendre connaissance avant d'attaquer.")
            if action_type == "narrative" and not started_in_combat and len(snapshot["players"]) > 1 and any(
                    combat_intent.moves(c) and re.search(r"\b(?:tout(?:e)?\s+)?seul(?:e)?\b", c, re.I)
                    for c in combat_intent.affirmed_clauses(player_text)):
                raise npc_dialogue.DialogueError("Le groupe partage un seul lieu. Partez ensemble ou restez dans la scène.")
            if int(player["hp"]) > 0:
                gesture, target = self._read_gesture(campaign_id, snapshot, player_text,
                                                     (target_id or "") if action_type == "combat_attack" else "")
                if gesture == "absent":
                    missing, gesture, target = target, "", None
                elif not gesture and action_type == "narrative" and (away := npc_dialogue.absent(snapshot, spoken)) and away[
                        "id"] not in {c["id"] for c in party.called(self.engine, snapshot, spoken)}:
                    missing = away
            if action_type == "combat_attack":
                if target:
                    target_id = target["id"]
                    gesture = "" if started_in_combat else "attack"
                elif target_id or not started_in_combat or not re.fullmatch(
                        r"\s*(?:j['’]attaque|je (?:frappe|tire)|attaquer)[.!\s]*", player_text, re.I):
                    raise npc_dialogue.DialogueError("Cible introuvable. Choisissez un adversaire présent.")

        # Magie et capacités : lues sur la fiche, jamais inventées. Un refus ne coûte ni emplacement ni tour.
        spell, no_spell, thing, then = "", "", False, None
        feat = attempts.by_hand(self.engine, campaign_id, spoken) if (
            action_type == "narrative" and player and int(player["hp"]) > 0 and not (started_in_combat or interlocutor or friend_hit or missing)) else None
        if player and int(player["hp"]) > 0 and not interlocutor:
            if action_type == "cast":
                spell = item_name or ""
                everyone = [*(snapshot["combat"].get("combatants") or []), *snapshot["players"], *snapshot["present_npcs"]]
                target = next((c for c in everyone if target_id and c["id"] == target_id), None)
                if why := spellcraft.blocked(self.engine, campaign_id, player, spell, target):
                    raise npc_dialogue.DialogueError(why.lstrip("✋ "))
                if srd.POWERS[spell]["who"] == "foe" and not target and not started_in_combat:
                    raise npc_dialogue.DialogueError("Choisissez d'abord qui ce sort vise.")
            elif action_type == "narrative":
                spell, no_spell = spellcraft.wanted(player_text, player)
                if spell:
                    aimed = self._spell_target(campaign_id, snapshot, player, spell, player_text, gesture, target, friend_hit)
                    power = srd.POWERS[spell]
                    # « J'entre en rage et je frappe l'orque » : une action rapide, puis le coup.
                    if power.get("bonus") and gesture == "attack" and target and power["kind"] != "spirit" and any(
                            not spellcraft.wanted(c, player)[0] and re.search(combat_intent._HIT, c, re.I)
                            for c in re.split(r"[.,;]|\bet\b|\bpuis\b", player_text)):
                        then = target
                    target = aimed
                    thing = power["who"] == "foe" and not aimed and bool(re.search(r"\b(?:sur|contre|vers|dans|pour)\b", player_text, re.I))
            if feat and (no_spell or spell and (srd.POWERS[spell]["who"] == "scene" or srd.POWERS[spell]["who"] == "foe" and not target)):
                spell = no_spell = ""  # Pirater la serrure prévue par l'auteur : c'est elle qui compte, pas le petit pouvoir.
            if spell or no_spell:
                gesture, friend_hit = "cast" if spell else "", None
        elif action_type == "cast":
            raise npc_dialogue.DialogueError("Ce héros est inconscient : il ne peut rien lancer.")

        if (started_in_combat and action_type == "narrative" and player and int(player["hp"]) > 0 and not (interlocutor or spell or no_spell)
                and (waiting := self.engine.waits_for(campaign_id, actual_pid))
                and self._spends_turn(snapshot, player, player_text, gesture, friend_hit)):
            return await self._too_early(campaign_id, actual_pname, waiting, spoken, skipped, _emit)
        if not skipped[1]:
            self.db.push_undo(campaign_id, f"{actual_pname} : {spoken}")
        cast_done: tuple[list[dict[str, Any]], list[str]] | None = None
        if action_type == "narrative" and (spell or no_spell):
            corpse = combat_intent.fallen(player_text, snapshot["combat"].get("combatants") or []) if (
                started_in_combat and spell and srd.POWERS[spell]["who"] == "foe") else None
            if not corpse:
                cast_done = ([], [no_spell]) if no_spell else self._cast(campaign_id, player, spell, target, player_text, thing)
                if not cast_done[0] and any(f.startswith(("✋", "⏳")) for f in cast_done[1]):
                    # Refusé : la règle est dite telle quelle. Le modèle raconterait un sort qui n'est pas parti.
                    if not skipped[1]:
                        self.db.pop_undo(campaign_id)
                    said = " ".join(f.lstrip("✋⏳ ") for f in cast_done[1])
                    answer = await self._say_off_game(campaign_id, said, {"question": spoken, "asked_by": actual_pname}, _emit)
                    return {"player_message": None, "rolls": skipped[0], "facts": skipped[1] + cast_done[1], "messages": [],
                            "assistant": answer, "suggested_actions": [], "state": self.engine.get_snapshot(campaign_id), "timings": {}}
        quotes = []
        if action_type == "narrative" and re.match(
            r"^\s*(?:quel(?:le)?s?\b|qu['’]ai-je\b|qu['’]est[- ]ce que\b|rappelle[- ]moi\b|à qui\b|que (?:t['’])?ai-je\b)",
            spoken, re.I,
        ) and re.search(r"\b(?:ai-je|j['’]ai\s+(?:dit|jur[ée])|promis(?:e|es|s)?|promesses?|juré|engagements?)\b", spoken, re.I):
            quotes = self.memory.commitments(campaign_id, actual_pid, spoken)
        turn_director_events = [] if quotes or interlocutor else self.engine.director.consume_pending_events(campaign_id)

        # 1. Enregistrer et diffuser immédiatement le message du joueur
        player_msg = self.db.add_message(
            campaign_id,
            {
                "role": "player",
                "speaker_id": actual_pid,
                "speaker_name": actual_pname,
                "text": spoken,
                "location_id": loc_id,
            },
        )
        await _emit({"type": "message", "message": player_msg})
        await _emit(
            {
                "type": "gm_status",
                "status": "thinking",
                "detail": "🧠 Le MJ réfléchit…" if settings.get("llm_think_tokens") else "Le MJ répond…",
            }
        )

        # 2. Mémoire RAG (fast-path CPU/lexical, 0 Go VRAM)
        entity_ids = [loc_id] + [n["id"] for n in snapshot["present_npcs"]]
        recalled = [] if interlocutor else await self.memory.recall(
            campaign_id=campaign_id,
            query=f"{actual_pname}: {spoken}",
            entity_ids=entity_ids,
            top_k=6,
        )

        rolls: list[dict[str, Any]] = []
        facts: list[str] = []
        allow_roll = True

        if action_type == "narrative" and player and int(player["hp"]) > 0 and not interlocutor and not quotes:
            gone = combat_intent.fallen(player_text, snapshot["combat"].get("combatants") or []) if started_in_combat and (
                not spell or srd.POWERS[spell]["who"] == "foe") else None
            beaten = [] if started_in_combat or gesture or spell else [
                c for c in snapshot["combat"].get("combatants") or [] if c["kind"] == "enemy" and c.get("location_id") == loc_id]
            corpse = combat_intent.fallen(player_text, beaten)
            if beaten and (corpse or combat_intent.strikes_on(player_text)):
                # Le combat est fini : sans ce verdict, le récit frapperait un mort ou en relèverait un.
                allow_roll = False
                facts.append(f"✋ {corpse['name']} {'est déjà parti' if corpse.get('fled') else 'est déjà mort'} : aucun coup n'est porté." if corpse
                             else "✋ Plus aucun adversaire debout ici : aucun coup n'est porté.")
            elif gone:
                # Frapper un mort : le geste ne coûte pas le tour, et personne ne doit inventer la suite.
                gesture, target, allow_roll = "", None, False
                up = ", ".join(c["name"] for c in snapshot["combat"]["combatants"]
                               if c["kind"] == "enemy" and c.get("alive", True) and int(c["hp"]) > 0)
                facts.append(f"✋ {gone['name']} {'est déjà parti' if gone.get('fled') else 'est déjà mort'} : aucun coup n'est porté, "
                             f"aucun ennemi n'agit, c'est toujours à {player['name']}. Encore là : {up}.")
            elif not gesture and combat_intent.yields(player_text) and (started_in_combat or any(
                    d.get("arrest") for d in (camp.get("director_meta") or {}).get("deeds") or [])):
                gesture = "yield"
            elif (not gesture and not started_in_combat and "Prisonnier" in (player.get("conditions") or [])
                    and any(_RE_ESCAPE.search(c) or combat_intent.moves(c) for c in affirmed_clauses(player_text))
                    and not _RE_OBEY.search(player_text)):
                gesture = "escape"  # « je pars à la forge » : un prisonnier ne sort pas sans jet
            if started_in_combat and not gesture and not gone and not facts and (
                    combat_intent.truce(player_text) or combat_intent.moves(player_text) == "flee"
                    or party.destination(self.engine, snapshot, player_text) or rooms.leaving(snapshot, player_text)):
                # Demander pardon ou s'en aller devant quelqu'un qui n'a rien demandé : la bagarre s'arrête là.
                facts.extend(self.engine.stop_assault(campaign_id))
                if not facts and combat_intent.truce(player_text):
                    p_rolls, p_facts = self.engine.plead(campaign_id, player)
                    rolls.extend(p_rolls)
                    facts.extend(p_facts)
                if facts:
                    allow_roll = False
                    started_in_combat = bool(((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"))
                    snapshot = self.engine.get_snapshot(campaign_id)
            if started_in_combat and not gesture and not gone and not facts:
                gesture = "flee" if rooms.leaving(snapshot, player_text) else {
                    "flee": "flee", "cross": "act", "move": "act"}.get(combat_intent.moves(player_text), "")
                if gesture in ("", "act") and (_drunk_potion(player, player_text) or _healed_friend(snapshot, player, player_text)):
                    gesture = "item"
                elif not gesture:
                    gesture = combat_intent.stance(player_text)
        looting: list[tuple[dict[str, Any], list[str] | None]] = []
        if action_type == "narrative" and player and int(player["hp"]) > 0 and not (
                gesture or interlocutor or quotes or started_in_combat):
            held = self.engine.captives(campaign_id)
            looting = belongings.wanted(player_text, [
                n for n in snapshot["npcs"] if n["location_id"] == loc_id and belongings.has_sheet(n)
                and (not n["is_alive"] or n["id"] in held)])
        scene_before, weight, weighed, victim = snapshot, "", False, None
        shared: list[str] = []
        if action_type == "narrative" and player and int(player["hp"]) > 0 and not (
                gesture or friend_hit or looting or interlocutor or quotes or started_in_combat):
            shared = (party.exchange(self.db, player, snapshot["players"], player_text)
                      or party.destroy(self.db, snapshot["players"], player, player_text))
        called = goal = None
        choices: list[dict[str, Any]] = []
        entered: list[str] = []
        if action_type == "narrative" and player and not (gesture or friend_hit or looting or quotes or started_in_combat):
            # « Allons voir ta chambre » : la pièce s'ouvre avant le récit, pour que seuls ceux qui y sont voient la suite.
            aside = rooms.wanted(snapshot, player_text, interlocutor or attempts.facing(snapshot, actual_pid))
            if aside:
                entered, interlocutor = rooms.enter(self.engine, campaign_id, aside), None
                scene_before = snapshot = self.engine.get_snapshot(campaign_id)
                loc_id = snapshot["campaign"]["current_location_id"]
                await _emit({"type": "mechanics", "rolls": [], "facts": entered})
                await _emit({"type": "state_update", "state": snapshot})
        if action_type == "narrative" and not (gesture or friend_hit or interlocutor or quotes or started_in_combat):
            called = party.called(self.engine, snapshot, spoken)
            goal = None if entered else party.destination(self.engine, snapshot, player_text) or rooms.leaving(snapshot, player_text)
            choices = [] if goal or entered else party.crossroads(self.engine, snapshot, player_text)
            if feat:
                goal, choices = None, []
            facts.extend(party.light(snapshot["players"], spoken))
            if choices:
                party.show_ways(self.db, campaign_id, loc_id, choices)
        # « Emmène-nous là-bas », « on te suit » : celui qui sait mène vraiment le groupe, les autres disent non sans bouger.
        escorted = None
        if action_type == "narrative" and player and int(player["hp"]) > 0 and not (
                gesture or friend_hit or looting or shared or entered or quotes or started_in_combat):
            escorted = escort.wanted(self.engine, snapshot, spoken, interlocutor or attempts.facing(snapshot, actual_pid))
        if escorted and not escorted.refusal:
            facts.extend(escort.start(self.engine, campaign_id, escorted))
            goal, choices, called, interlocutor = escorted.place, [], None, None
            turn_director_events.append(escort.order(escorted))
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": [], "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})
        elif escorted:
            goal = None  # Il refuse : le groupe n'arrive pas là-bas pour autant.
            if not interlocutor:
                turn_director_events.append(escort.order(escorted))
        # Le jeu rend son verdict avant le récit : impossible, réussi, ou joué aux dés.
        attempt = attempts.Attempt("impossible", why_not=f"{missing['name']} n'est pas ici") if missing else None
        if feat and not (gesture or friend_hit or looting or shared or interlocutor or quotes or facts):
            attempt = feat
        if not attempt and action_type == "narrative" and player and int(player["hp"]) > 0 and not (
                gesture or friend_hit or looting or shared or interlocutor or quotes or facts
                or combat_intent.threatens(player_text) or _drunk_potion(player, player_text)):
            lacking = attempts.unowned(self.db, campaign_id, snapshot, spoken)
            attempt = None if started_in_combat else trade.read(snapshot, spoken, answers or meaning.listener)
            attempt = attempt or (attempts.Attempt("impossible", why_not=f"personne dans le groupe n'a de {lacking}") if lacking else attempts.read(
                player_text, snapshot, moving=bool(goal or choices or combat_intent.moves(player_text))))
            if started_in_combat and attempt and attempt.kind not in attempts.MID_FIGHT:
                attempt = None
        # Marchander ou convaincre se joue aux dés, même en parlant directement à quelqu'un.
        outcome, traded = "", bool(attempt and attempt.kind == "achat")
        sold, closing = ending.bargain(self.engine, campaign_id, snapshot, spoken) if (
            action_type == "narrative" and player and int(player["hp"]) > 0 and not (started_in_combat or gesture or quotes)) else ([], "")
        if sold:
            facts.extend(sold)
            outcome, attempt = closing, None
            # C'est l'acheteur qui répond, même si le héros parlait à un autre juste avant.
            interlocutor = next(n for n in snapshot["present_npcs"] if sold[0].startswith(f"🤝 Marché conclu avec {n['name']} :"))
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": sold})
            await _emit({"type": "state_update", "state": snapshot})
        elif interlocutor and not started_in_combat and (healed := party.cared_for(self.engine, campaign_id, interlocutor, spoken)):
            facts.extend(healed)
            outcome = f"{interlocutor['name']} vient de soigner tout le groupe : il le dit en une phrase et ne refuse rien."
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})
        elif interlocutor and player and int(player["hp"]) > 0 and not started_in_combat and consequences.read_words(words)[1] not in ("insulte", "menace"):
            tried = trade.read(snapshot, speech, interlocutor) or (None if trade.asks(speech) else attempts.read(words, snapshot, to=interlocutor))
            if tried and tried.kind in ("achat", "marchandage", "persuasion", *(("mensonge", "charme") if meaning.acts else ())) and (
                    (tried.target or {}).get("id") == interlocutor["id"] or meaning.acts and tried.extra.get("watch")):
                rolls, facts, outcome = (trade.settle(self.engine, campaign_id, player, tried) if tried.kind == "achat"
                                         else attempts.resolve(self.engine, campaign_id, player, tried, speech, snapshot))
                traded = tried.kind == "achat"
                outcome += "".join(f" Il apprend ceci au héros : {f}" for f in facts if f.startswith("🔎"))
                facts.extend(self.engine.director.process_turn_mechanics(campaign_id, rolls=rolls)[0])
                interlocutor = self.db.get_npc(interlocutor["id"])
                snapshot = self.engine.get_snapshot(campaign_id)
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
                await _emit({"type": "state_update", "state": snapshot})
        if not escorted and interlocutor and not outcome and not (quotes or started_in_combat):
            escorted = escort.asked_way(self.engine, snapshot, spoken, interlocutor)
        if escorted and (escorted.refusal or escorted.offer) and interlocutor and not outcome:
            outcome = escort.order(escorted)
        # 3. Si action de combat explicite via bouton UI → exécution déterministe immédiate (0 ms LLM)
        if not friend_hit and action_type in ("combat_attack", "combat_item", "combat_defend", "combat_flee") and (snapshot.get("combat") or {}).get("active"):
            old_round = int((snapshot.get("combat") or {}).get("round", 1))
            act_map = {
                "combat_attack": "attack",
                "combat_item": "item",
                "combat_defend": "defend",
                "combat_flee": "flee",
            }
            c_rolls, c_notes = self.engine.execute_player_combat_action(
                campaign_id=campaign_id,
                player_id=actual_pid,
                action=act_map[action_type],
                target_hint=target_id,
                weapon_or_item=item_name or "",
            )
            rolls.extend(c_rolls)
            facts.extend(c_notes)
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            new_round = int((snapshot.get("combat") or {}).get("round", old_round))
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id,
                rolls=c_rolls,
                combat_round_advanced=(new_round > old_round),
            )
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            snapshot = self.engine.get_snapshot(campaign_id)
            if rolls or facts:
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif friend_hit:
            # Un héros en frappe un autre : vrais dés et vraie fiche, jamais un ennemi à son nom.
            rolls, facts = self.engine.strike_hero(
                campaign_id, player, friend_hit, item_name or combat_intent.weapon_named(player_text, player.get("inventory") or []),
                self._improvised(player, player_text))
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif shared:
            facts, allow_roll = shared, False
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": [], "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif attempt:
            rolls, facts, weight = trade.settle(self.engine, campaign_id, player, attempt) if traded else attempts.resolve(
                self.engine, campaign_id, player, attempt, player_text if player_text == spoken else f"{player_text} {spoken}", snapshot)
            allow_roll, weighed = False, True
            d_facts, d_events = self.engine.director.process_turn_mechanics(campaign_id, rolls=rolls)
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            weighty = {"vol": (2, "vol"), "saccage": (2, "saccage"), "agression grave": (4, "agression grave")}.get(attempt.kind)
            if weighty:
                victim = attempt.target
                c_rolls, c_facts, told = consequences.apply(self.engine, campaign_id, scene_before, player, player_text,
                                                            target=victim, rolls=rolls, act=weighty)
                rolls, facts, weight = rolls + c_rolls, facts + c_facts, f"{weight} {told}".strip()
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif gesture == "cast":
            # Le moteur applique la règle du sort, le MJ raconte ce qui en sort.
            power = srd.POWERS[spell]
            old_round = int((snapshot.get("combat") or {}).get("round", 0))
            rolls, facts = cast_done or self._cast(campaign_id, player, spell, target, player_text, thing)
            done = not any(f.startswith(("✋", "⏳")) for f in facts)
            fight = (self.db.get_campaign(campaign_id) or {}).get("combat") or {}
            if done and then and (not started_in_combat or fight.get("active")):
                t_rolls, t_facts = self._resolve_gesture(campaign_id, self.db.get_player(actual_pid), "attack", then, player_text)
                rolls, facts = rolls + t_rolls, facts + t_facts
            fight = (self.db.get_campaign(campaign_id) or {}).get("combat") or {}
            # Une lumière ou une illusion ouvre des possibilités : là, le MJ peut encore demander un jet.
            allow_roll = done and not started_in_combat and (thing or power["who"] == "scene")
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id, rolls=rolls, combat_round_advanced=started_in_combat and int(fight.get("round", old_round)) > old_round)
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            hit = then or (target if power["who"] == "foe" and not power.get("social") else None)
            weighed = not thing
            if done and hit and "archetype" not in hit:
                c_rolls, c_facts, weight = consequences.apply(
                    self.engine, campaign_id, scene_before, player, player_text, gesture="attack", target=hit, rolls=rolls)
                rolls, facts = rolls + c_rolls, facts + c_facts
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif gesture == "item":
            # Boire ou soigner en plein combat prend le tour, comme le bouton.
            friend = _healed_friend(snapshot, player, player_text)
            self.engine.let_act(campaign_id, actual_pid)
            rolls, facts = self.engine.execute_player_combat_action(campaign_id, actual_pid, "item", target_hint=friend or None)
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif gesture:
            # Le geste et sa cible sont clairs : le moteur tranche, le MJ raconte.
            old_round = int((snapshot.get("combat") or {}).get("round", 0))
            rolls, facts = self._resolve_gesture(campaign_id, player, gesture, target, player_text, item_name or "")
            allow_roll = False
            if gesture == "escape" and rolls and rolls[0].get("success"):
                # Il vient de filer : la mise au cachot prévue n'a plus lieu.
                turn_director_events = [e for e in turn_director_events if "[REDDITION]" not in str(e)]
            if gesture == "flee" and not ((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"):
                goal = rooms.leaving(snapshot, player_text)  # Il a quitté la bagarre, donc aussi la pièce.
            new_round = int(((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("round", old_round))
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id, rolls=rolls, combat_round_advanced=(started_in_combat and new_round > old_round))
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            if gesture == "attack" and target.get("held") and any("VAINCU" in f for f in facts):
                gesture = "execute"  # Tuer quelqu'un qui s'est rendu n'est pas un coup de plus dans la mêlée.
            if gesture in ("attack", "seize", "execute"):
                # Un otage manqué ou un coup paré reste un acte vu par tous.
                c_rolls, c_facts, weight = consequences.apply(
                    self.engine, campaign_id, scene_before, player, player_text, gesture=gesture, target=target, rolls=rolls)
                rolls, facts, weighed = rolls + c_rolls, facts + c_facts, True
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif looting:
            # Ce qu'un mort ou un captif portait est écrit d'avance : ni jet, ni trésor inventé.
            facts = belongings.rob(self.db, player, looting)
            for body, _ in looting:
                facts += self.engine.director.inherit(campaign_id, body) if not body["is_alive"] else []
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        elif action_type == "combat_item" or (
                action_type == "narrative" and not started_in_combat and not interlocutor
                and (item_name := _drunk_potion(player, player_text))):
            # Se soigner ne demande pas d'être en plein combat.
            rolls, facts = self.engine.use_consumable(campaign_id, actual_pid, item_name or "", target_id)
            allow_roll = False
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

        if skipped[1]:
            rolls, facts = skipped[0] + rolls, skipped[1] + facts
        facts = entered + facts
        # Peser les actes sans combat : « je prends un café » ne vaut pas « je mets le feu à la grange ».
        speaking_only = bool(interlocutor or quotes)
        if player and not weighed and not speaking_only and not friend_hit and action_type == "narrative" and (
                not started_in_combat or not gesture and consequences.read_words(player_text)[1] == "incendie"):
            present = snapshot["present_npcs"]
            victim = consequences.aimed(present, player_text)
            level, kind = consequences.weigh(player_text, victim)
            if kind == "menace" and victim and victim["id"] not in self.engine.captives(campaign_id):
                # Une menace se joue aux dés tout de suite, et la réponse dépend du caractère de la cible.
                t_roll, t_fact = self._threat(campaign_id, player, victim)
                c_rolls, c_facts, weight = consequences.apply(
                    self.engine, campaign_id, scene_before, player, player_text, target=victim, rolls=[t_roll])
                rolls, facts = rolls + [t_roll] + c_rolls, facts + [t_fact] + c_facts
                weighed, allow_roll = True, False
                snapshot = self.engine.get_snapshot(campaign_id)
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
                await _emit({"type": "state_update", "state": snapshot})
            elif consequences.uncertain(kind):
                weight = consequences.hint(player_text, victim)  # un jet peut encore tout changer
            else:
                c_rolls, c_facts, weight = consequences.apply(self.engine, campaign_id, scene_before, player, player_text)
                weighed = level > 0
                if c_facts:
                    rolls, facts = rolls + c_rolls, facts + c_facts
                    allow_roll = allow_roll and not weighed
                    snapshot = self.engine.get_snapshot(campaign_id)
                    await _emit({"type": "mechanics", "rolls": c_rolls, "facts": c_facts})
                    await _emit({"type": "state_update", "state": snapshot})
        elif player and interlocutor and consequences.read_words(words)[1] in ("insulte", "menace"):
            # Parler à quelqu'un n'autorise pas tout : l'insulte et la menace comptent aussi en dialogue direct.
            t_rolls = []
            if consequences.read_words(words)[1] == "menace":
                t_roll, t_fact = self._threat(campaign_id, player, interlocutor)
                t_rolls, facts = [t_roll], facts + [t_fact]
            c_rolls, c_facts, _ = consequences.apply(
                self.engine, campaign_id, scene_before, player, words, target=interlocutor, rolls=t_rolls)
            c_rolls = t_rolls + c_rolls
            rolls, facts, weighed = rolls + c_rolls, facts + c_facts, True
            interlocutor = self.db.get_npc(interlocutor["id"])
            snapshot = self.engine.get_snapshot(campaign_id)
            await _emit({"type": "mechanics", "rolls": c_rolls, "facts": c_facts})
        elif player and gesture == "" and started_in_combat and action_type == "combat_attack":
            hit = next((n for n in scene_before["present_npcs"] if n["id"] == target_id), None)
            c_rolls, c_facts, weight = consequences.apply(
                self.engine, campaign_id, scene_before, player, player_text, gesture="attack", target=hit, rolls=rolls)
            weighed = bool(weight)
            if c_facts:
                rolls, facts = rolls + c_rolls, facts + c_facts
                snapshot = self.engine.get_snapshot(campaign_id)
                await _emit({"type": "mechanics", "rolls": c_rolls, "facts": c_facts})

        if player and any(f.startswith("🔥 Le feu prend vraiment") for f in facts):
            attempts.ignite(self.db, campaign_id, actual_pname)
            snapshot = self.engine.get_snapshot(campaign_id)

        # Qui a encore quelque chose à apprendre au joueur, et qui doit conclure ?
        talks = {} if quotes else {n["id"]: topics.plan(self.engine, snapshot, n, facts, spoken) for n in snapshot["present_npcs"]}

        over = [] if quotes or started_in_combat else ending.finish(self.engine, campaign_id, spoken)
        facts.extend(over)
        final = not quotes and ending.due(self.engine, campaign_id, bool(interlocutor) and not over)
        if final:
            interlocutor, allow_roll = None, False
            turn_director_events = [ending.prompt(self.engine, campaign_id)]

        def sized() -> brevity.Budget:
            """Longueur permise, recalculée quand le moteur a parlé."""
            if final:
                return brevity.Budget(10, 210, why="l'épilogue de toute la partie")
            return brevity.plan(spoken, facts, fighting=bool((snapshot.get("combat") or {}).get("active")) or started_in_combat,
                                events=bool(turn_director_events), arriving=bool(goal or entered), choices=len(choices),
                                trivial=not interlocutor and consequences.read_words(spoken)[1] == "banal",
                                discovering=self._discovering(snapshot, player_text, goal, choices),
                                talking=bool(interlocutor or meaning.to),
                                level=consequences.weigh(player_text, victim, gesture)[0] if weight or gesture in (
                                    "attack", "seize", "execute") else 0)

        budget = sized()
        sure = talks.get(interlocutor["id"], {}) if interlocutor else {}
        reported = recall.reported(self.db.list_messages(campaign_id, limit=2000), spoken) if interlocutor and meaning.acts else ""
        if interlocutor and not reported and souls.informs(spoken):
            reported = spoken  # Il ne demande rien, il apprend quelque chose au PNJ : qu'on lui réponde là-dessus.
        if meaning.to and budget.npc_sentences == 3 and not reported:
            budget.npc_sentences, budget.npc_words = 2, 40  # Une question simple : deux phrases suffisent.
        if sure.get("end") in ("close", "closed"):
            budget.npc_sentences, budget.npc_words = 1, 40  # Il répond en une phrase ; celle de son congé est ajoutée par le jeu.
        elif sure.get("avow") or len(sure.get("give") or ()) > 1:
            budget.npc_sentences, budget.npc_words = 4, 60
        elif interlocutor:
            budget.npc_sentences, budget.npc_words = min(3, budget.npc_sentences), min(50, budget.npc_words)
        if budget.fight and not sure.get("secret"):
            budget.npc_sentences, budget.npc_words = min(2, budget.npc_sentences), min(24, budget.npc_words)  # On ne discute pas longtemps l'arme à la main.
        if goal and not started_in_combat:
            guide.gather(self.engine, campaign_id, goal["id"])  # Ceux dont la scène a besoin y sont avant le récit de l'arrivée.
        awaiting = [n["id"] for n in self.db.list_npcs(campaign_id) if goal and n["location_id"] == goal["id"] and n["is_alive"]]
        near = frozenset([c["id"] for c in called or []] + awaiting)
        # Le groupe tourne en rond : celui à qui l'on parle, ou quelqu'un d'ici, change de ton et dit où aller.
        tip = None if quotes or final or goal or choices or entered or started_in_combat or any(f.startswith(("🔎", "🗝️", "⚖️")) for f in facts) else (
            guide.nudge(self.engine, snapshot, (interlocutor or {}).get("id", ""), spoken))
        lines = {k: p["line"] for k, p in talks.items() if p["end"] and (p["mute"] or interlocutor and k == interlocutor["id"])}
        coda = None
        if tip and tip["npc"]:
            if tip["npc"]["id"] in lines and interlocutor:
                lines[tip["npc"]["id"]] = tip["text"]
            else:
                coda = {**tip["npc"], "says": tip["text"]}
        cast = None if quotes or final or not settings.get("gm_cast") else self._company(
            campaign_id, actual_pname, player, spoken, meaning, answers, budget, facts, talks)
        # 4. Passe principale streamée (1 passe si pas de jet ; 2e passe ultra-rapide sur KV-cache si [ROLL:])
        if interlocutor:
            allow_roll = False
            system_prompt, user_prompt = npc_dialogue.dialogue_context(
                self.db, interlocutor, actual_pname, speech,
                race=(player or {}).get("race", ""),
                place=(snapshot.get("current_location") or {}).get("name", ""),
                told=talks[interlocutor["id"]]["told"] if interlocutor["id"] in talks else (),
                left=talks[interlocutor["id"]]["give"] if interlocutor["id"] in talks else (),
                mood=talks[interlocutor["id"]]["mood"] if interlocutor["id"] in talks else "",
                ending=topics.order(talks[interlocutor["id"]], direct=True) if interlocutor["id"] in talks else "",
                past=recall.with_npc([m for m in self.db.list_messages(campaign_id, limit=2000) if m["id"] != player_msg["id"]],
                                     interlocutor, speech),
                outcome=outcome, deals=attempts.deals(snapshot["campaign"]),
                room="Vous êtes seuls avec les héros, personne d'autre n'entend." if rooms.inside(snapshot["campaign"]) else "",
                secret=talks.get(interlocutor["id"], {}).get("avow", ""), bared=talks.get(interlocutor["id"], {}).get("bared", ()),
                reported=reported,
                **self._stage(snapshot, interlocutor, spoken, facts, meaning.sense),
            )
        elif quotes:
            allow_roll = False
            system_prompt = (
                "Tu consultes le journal de campagne. Réponds en français au joueur en une phrase "
                "commençant par [NARRATEUR]. Cite fidèlement ses paroles, le destinataire et tous les "
                "détails matériels. Aucune invention, aucune scène, aucune autre balise."
            )
            user_prompt = (
                f"Déclarations de {actual_pname} dans l'ordre : {json.dumps(quotes, ensure_ascii=False)}"
                f"\nQuestion sur ces déclarations : {player_text}"
            )

        else:
            system_prompt = self._build_stable_system_prompt(snapshot["campaign"], resolved=not allow_roll, cast=bool(cast))
            user_prompt = self._build_dynamic_user_prompt(
                snapshot=snapshot,
                recalled_memories=recalled,
                actual_pid=actual_pid,
                actual_pname=actual_pname,
                player_text=spoken,
                sense=meaning.sense,
                asks=meaning.asks,
                leaving=any(a.kind == "aller" for a in meaning.acts),
                cast=bool(cast),
                facts=facts,
                allow_roll=allow_roll,
                director_events=turn_director_events,
                weight=weight,
                budget=budget,
                called=called,
                goal=goal,
                choices=choices,
                entered=bool(entered),
            )

        pass_res = await self._run_streamed_pass(
            interlocutor=interlocutor,
            campaign_id=campaign_id,
            snapshot=snapshot,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            actual_pid=actual_pid,
            rolls_for_first_msg=rolls,
            allow_roll=allow_roll,
            emit=_emit,
            t_turn_start=t_turn_start,
            facts=facts,
            budget=budget,
            called=near,
            heard=spoken, free_way=bool(goal), cast=cast, answers=answers,
            lines=lines, coda=coda, talks=talks,
            mute=bool(sure.get("mute")) and not reported,
            admits=sure if sure.get("end") == "last" else None,
        )

        # Si le LLM a demandé un [ROLL:] / [COMBAT_START:] en ligne 1 (~0,35 s) :
        if pass_res.get("intercept_plan"):
            old_round = int((snapshot.get("combat") or {}).get("round", 0))
            plan = pass_res["intercept_plan"]
            acting = started_in_combat and bool(plan.get("skill_checks"))
            if goal:
                plan.pop("start_combat", None)  # Un simple trajet connu n'est pas une embuscade.
            if meaning.acts and not weight and all(a.kind in ("parler", "convaincre", "charmer", "mentir", "marchander", "acheter") for a in meaning.acts):
                plan.pop("start_combat", None)  # Une promesse ou une question ne déclenche pas une bagarre.
            struck = self._violent_roll(snapshot, plan, player_text) if player and action_type == "narrative" else None
            if started_in_combat and action_type == "narrative" and (struck or plan.get("skill_checks") or plan.get("combat_action")) and (
                    waiting := self.engine.waits_for(campaign_id, actual_pid)):
                # Le MJ a compris un geste de combat : même règle, l'histoire revient juste avant la phrase.
                if not skipped[1]:
                    self.db.pop_undo(campaign_id)
                    await _emit({"type": "state_update", "state": self.engine.get_snapshot(campaign_id)})
                return await self._too_early(campaign_id, actual_pname, waiting, spoken, skipped, _emit)
            if struck:
                # Un coup décrit librement vaut le bouton « Attaquer » : jet d'attaque, dégâts, conséquences.
                acting, gesture, target = False, "attack", struck
                p_rolls, p_facts = self._resolve_gesture(campaign_id, player, "attack", struck, player_text)
                c_rolls, c_facts, weight = consequences.apply(
                    self.engine, campaign_id, scene_before, player, player_text, gesture="attack", target=struck, rolls=p_rolls)
                p_rolls, p_facts, weighed = p_rolls + c_rolls, p_facts + c_facts, True
            else:
                p_rolls, p_facts = self.engine.apply_gm_intents(campaign_id, actual_pid, plan)
            if acting:
                self.engine.let_act(campaign_id, actual_pid)
                # Une tentative en plein combat prend le tour : les ennemis ne restent pas à regarder.
                o_rolls, o_facts = self.engine.execute_player_combat_action(campaign_id, actual_pid, "act")
                p_rolls, p_facts = p_rolls + o_rolls, p_facts + o_facts
            if (player and "Prisonnier" in (player.get("conditions") or []) and any(r.get("success") for r in p_rolls)
                    and (_RE_ESCAPE.search(player_text) or combat_intent.moves(player_text))):
                p_facts = p_facts + self.engine.release(campaign_id, actual_pid)
            if player and not weighed and not started_in_combat and weight:
                level, _ = consequences.weigh(player_text, victim)
                if level > 0:
                    c_rolls, c_facts, weight = consequences.apply(
                        self.engine, campaign_id, scene_before, player, player_text, rolls=p_rolls)
                    p_rolls, p_facts, weighed = p_rolls + c_rolls, p_facts + c_facts, True
            rolls.extend(p_rolls)
            facts.extend(p_facts)
            mid_snap = self.engine.get_snapshot(campaign_id)
            new_round = int((mid_snap.get("combat") or {}).get("round", old_round))
            d_facts, d_events = self.engine.director.process_turn_mechanics(
                campaign_id,
                rolls=p_rolls,
                combat_round_advanced=(new_round > old_round and old_round > 0),
            )
            facts.extend(d_facts)
            turn_director_events.extend(d_events)
            snapshot = self.engine.get_snapshot(campaign_id)
            if rolls or facts:
                await _emit({"type": "mechanics", "rolls": rolls, "facts": facts})
            await _emit({"type": "state_update", "state": snapshot})

            budget = sized()
            user_prompt_p2 = self._build_dynamic_user_prompt(
                snapshot=snapshot,
                recalled_memories=recalled,
                actual_pid=actual_pid,
                actual_pname=actual_pname,
                player_text=spoken,
                sense=meaning.sense,
                cast=bool(cast),
                facts=facts,
                allow_roll=False,
                director_events=turn_director_events,
                weight=weight,
                budget=budget,
                called=called,
                goal=goal,
                choices=choices,
                entered=bool(entered),
            )
            pass_res = await self._run_streamed_pass(
                campaign_id=campaign_id,
                snapshot=snapshot,
                system_prompt=self._build_stable_system_prompt(snapshot["campaign"], resolved=True, cast=bool(cast)),
                user_prompt=user_prompt_p2,
                actual_pid=actual_pid,
                rolls_for_first_msg=rolls,
                allow_roll=False,
                emit=_emit,
                t_turn_start=t_turn_start,
                facts=facts,
                budget=budget,
                called=near,
                heard=spoken, free_way=bool(goal), cast=cast, answers=answers, lines=lines, coda=coda, talks=talks,
                thought=3,
            )

        if not pass_res["messages"] and rolls and not interlocutor and not quotes:
            # Une seconde balise seule n'est pas un récit. Une seule relance, sans arbitrage ni mutation.
            retry = await self._run_streamed_pass(
                campaign_id=campaign_id, snapshot=snapshot, actual_pid=actual_pid,
                system_prompt="Raconte en français en deux phrases le résultat fourni. Commence par [NARRATEUR]. "
                              "Aucun chiffre, aucune autre balise, aucun jet, aucune autre action.",
                user_prompt=f"{actual_pname} tente ceci : {spoken}\nRésultat définitif : "
                            + (blows.describe(facts) or " ".join(f for f in facts if f.startswith("Jet de "))
                               or next(iter(facts), "Aucun effet confirmé.")),
                rolls_for_first_msg=rolls, allow_roll=False, emit=_emit, t_turn_start=t_turn_start, facts=facts,
                budget=sized(), thought=3)
            pass_res["messages"] = retry["messages"]
            pass_res["timings"] = {**(retry.get("timings") or {}), "narration_retry": True}
        elif not pass_res["messages"] and not rolls and not interlocutor and not quotes and not pass_res.get("intercept_plan"):
            # Tout a été écarté ou rien n'est venu : on redemande une fois plutôt que d'afficher un silence.
            pass_res = await self._run_streamed_pass(
                campaign_id=campaign_id, snapshot=snapshot, actual_pid=actual_pid,
                system_prompt=self._build_stable_system_prompt(snapshot["campaign"], resolved=True, cast=bool(cast)),
                user_prompt=user_prompt, rolls_for_first_msg=rolls, allow_roll=False, emit=_emit,
                t_turn_start=t_turn_start, facts=facts, budget=sized(), called=near, heard=spoken, free_way=bool(goal), cast=cast, answers=answers, lines=lines, coda=coda, talks=talks, thought=3)
        saved_messages = pass_res["messages"]
        read_as, player_text = player_text, spoken  # Le tour est joué : la suite relit ce que le joueur a vraiment dit.
        if interlocutor and saved_messages and saved_messages[0]["speaker_id"] == interlocutor["id"]:
            npc_dialogue.record(self.db, interlocutor, actual_pname, speech, saved_messages[0]["text"])
            talking.hold(self.db, campaign_id, actual_pid, interlocutor["id"])
            pass_res["state_patch"] = {"elapsed_minutes": 1}
        if cast:
            pass_res["state_patch"] = {**(pass_res.get("state_patch") or {}), "secrets_cracked": []}  # Le moteur juge lui-même les aveux.
        if not saved_messages:
            fb_text = blows.describe(facts)
            check = next((r for r in rolls if "skill" in r), None)
            if not fb_text and check:
                fb_text = (f"{actual_pname} parvient à ses fins." if check.get("success")
                           else f"Malgré ses efforts, {actual_pname} échoue dans sa tentative.")
            if not fb_text:
                fb_text = "Un silence s'installe un instant autour de vous. Que faites-vous ?"
            fallback = self.db.add_message(
                campaign_id,
                {
                    "role": "narrator",
                    "speaker_id": "narrator",
                    "speaker_name": "Maître du Jeu",
                    "emotion": "calme",
                    "text": fb_text,
                    "rolls": rolls,
                    "location_id": loc_id,
                },
            )
            saved_messages.append(fallback)
            await _emit({"type": "message", "message": fallback})
            if emit is not None and bool(settings.get("tts_enabled", True)):
                await self._speak_narrator_card(campaign_id, fallback["id"], fb_text, _emit)

        # 5. Appliquer les mises à jour d'état de fin de tour ([STATE]) + Directeur d'Histoire + Horloge fictionnelle
        state_patch = {} if quotes else pass_res.get("state_patch") or {}
        end_facts: list[str] = []
        end_rolls: list[dict[str, Any]] = []
        end_director_events: list[str] = []
        moved_loc = False
        time_hour_ticks = 0
        made_story_progress = False
        was_in_combat = started_in_combat or bool((snapshot.get("combat") or {}).get("active"))
        had_failed = any(r.get("side") != "enemy" and r.get("success") is False for r in rolls)
        narrated_turn_text = " ".join(m.get("text", "") for m in saved_messages)
        if started_in_combat and action_type.startswith("combat_"):
            state_patch["elapsed_minutes"] = 1

        if state_patch or not quotes:
            # Ne pas re-déclencher de skill_checks en fin de tour
            state_patch.pop("skill_checks", None)
            state_patch.pop("combat_action", None)
            state_patch.pop("start_combat", None)
            joining = state_patch.pop("enemies_join", None) or []
            freed = state_patch.pop("released", None) or []
            if freed and re.search(r"\b(?:libèr|libér|relâch|détach)\w*|\blibres?\b", narrated_turn_text, re.I):
                for p in self.db.list_players(campaign_id):
                    if any(p["name"].casefold() == str(n).strip().casefold() for n in (freed if isinstance(freed, list) else [freed])):
                        end_facts.extend(self.engine.release(campaign_id, p["id"]))
            if weighed and gesture and not (((self.db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active")):
                a_rolls, a_facts = self.engine.avengers(campaign_id, joining, narrated_turn_text, actual_pid)
                end_rolls.extend(a_rolls)
                end_facts.extend(a_facts)
            else:
                end_facts.extend(self.engine.join_combat(campaign_id, joining, narrated_turn_text))
            if player and not meaning.acts and not weighed and not speaking_only and not started_in_combat and consequences.uncertain(
                    consequences.weigh(player_text, None)[1]):
                # Le MJ n'a pas demandé de jet : l'acte a eu lieu au vu de tous.
                c_rolls, c_facts, _ = consequences.apply(self.engine, campaign_id, scene_before, player, player_text)
                end_rolls.extend(c_rolls)
                end_facts.extend(c_facts)
                weighed = True
            if state_patch.get("secrets_cracked"):
                closed = [n["name"].lower() for n in scene_before["present_npcs"] if not (talks.get(n["id"]) or {}).get("whole")]
                state_patch["secrets_cracked"] = [
                    ref for ref in state_patch["secrets_cracked"]
                    if not any(low and (low in name or name in low) for name in closed
                               for low in [str((ref.get("name") if isinstance(ref, dict) else ref) or "").strip().lower()])]
            self.engine.director.drop_unproven_claims(
                campaign_id, state_patch, player_text, had_failed_roll=had_failed)
            # Une destination proposée par le modèle doit être joignable, et on ne voyage pas en plein combat.
            wanted = goal
            if escorted and not wanted:
                state_patch.pop("move_to_location", None)
            goal = self.engine.find_location(campaign_id, str(state_patch.get("move_to_location") or ""))
            if goal and not wanted and rooms.inside(snapshot["campaign"]) and (entered or not combat_intent.moves(player_text)):
                goal = None  # Le groupe vient de s'isoler : le récit ne le ramène pas dans la salle.
                state_patch.pop("move_to_location", None)
            if goal and goal["id"] in {c["id"] for c in choices}:
                goal = None  # Le MJ a choisi un passage à la place du joueur.
                state_patch.pop("move_to_location", None)
            if goal and not wanted and goal["id"] != loc_id and not party._LEAVING.search(spoken) and (
                    party._names_place(spoken, snapshot["locations"]) or {}).get("id") == loc_id:
                goal = None  # « On va au bar » quand on y est déjà : le récit n'emmène pas le groupe ailleurs.
                state_patch.pop("move_to_location", None)
            if goal and not wanted and goal["id"] != loc_id and goal["id"] not in {l["id"] for l in party.nearby(snapshot, spoken)}:
                goal = None  # « Sortir par le couloir » n'emmène pas à l'autre bout de la ville.
                state_patch.pop("move_to_location", None)
            if wanted and not had_failed:
                goal = wanted  # Le trajet demandé a bien lieu : le récit ne peut ni l'oublier ni l'annuler.
                state_patch["move_to_location"] = wanted["id"]
            elif goal and party.shut(narrated_turn_text):
                # Les joueurs ont entendu que la porte restait fermée : le jeu ne les fait pas entrer pour autant.
                goal = None
                state_patch.pop("move_to_location", None)
            fighting = bool(((self.db.get_campaign(campaign_id) or camp).get("combat") or {}).get("active"))
            held = self.db.get_player(actual_pid) if actual_pid else None
            prisoner = bool(held and "Prisonnier" in (held.get("conditions") or []))
            state_patch["new_locations"] = ([] if goal or entered or fighting or prisoner or not combat_intent.moves(player_text)
                                            else self._improvised_place(campaign_id, state_patch))
            if goal and goal["id"] != loc_id:
                reachable, why = self.engine.can_travel(campaign_id, goal["id"])
                if prisoner and combat_intent.moves(player_text):
                    reachable, why = False, f"{held['name']} est prisonnier : il faut d'abord s'évader ou être libéré."
                if fighting or not reachable:
                    state_patch.pop("move_to_location")
                    end_facts.append("🧭 " + ("On ne voyage pas en plein combat." if fighting else why))
                    if not fighting:
                        end_director_events.append(
                            f"Le groupe n'est PAS entré dans {goal['name']} : il est toujours à "
                            f"{(snapshot.get('current_location') or {}).get('name', 'son point de départ')}. Dis-le clairement.")
            money_shown = re.search(
                r"\b(?:pièces?|bourses?|couronnes?|or|écus?|deniers?|récompenses?|butin|pay\w*|achet\w*|achèt\w*|vend\w*)\b",
                f"{player_text} {narrated_turn_text}", re.I)
            # Une proposition du modèle seule ne prouve pas l'existence d'un objet.
            sources = [(snapshot.get("current_location") or {}).get("description", "")]
            sources.extend(m["text"] for m in scene_before.get("messages", [])[-12:]
                           if m.get("location_id") == loc_id and m.get("role") == "narrator"
                           and not _RE_NOT_HELD.search(m["text"]))
            sources.extend(c["text"] for node in snapshot["director"]["nodes"]
                           if node["location_id"] == loc_id
                           for c in node.get("clues", []) if c.get("found") and c.get("text"))
            owned = {str(item.get("name", "")).casefold() for item in (player or {}).get("inventory", [])}
            updates = [u for u in state_patch.get("player_updates") or []
                       if isinstance(u, dict) and (u.get("player_id") or actual_pid) == actual_pid]
            state_patch["player_updates"] = updates
            # Qwen sépare souvent le prix et les objets d'un achat en plusieurs opérations.
            buying = any(re.search(r"\b(?:ach[eè]t\w+|achat)\b", c, re.I) for c in affirmed_clauses(player_text))
            price = sum(max(0, -_to_int(u.get("gold_delta"))) for u in updates)
            refused = buying and player and price > player["gold"]
            if refused:
                end_facts.append(f"🪙 Achat refusé. {player['name']} possède {player['gold']} pièces sur les {price} demandées. "
                                 "L'argent et les objets ne changent pas de mains.")
                pass_res["memory_note"] = ""
            takes = next((a.what.strip() for a in meaning.acts if a.kind == "prendre"), "")
            bargained = bool(attempt and attempt.kind == "marchandage")  # Le jeu a déjà versé ce qui devait l'être.
            for update in updates:
                if bargained:
                    update.pop("gold_delta", None)
                if looting or refused or shared or traded:
                    update.pop("gold_delta", None)
                    update.pop("add_item", None)
                    if shared:
                        update.pop("remove_item", None)
                if not money_shown:
                    update.pop("gold_delta", None)  # De l'or que personne n'a vu passer.
                item = update.get("add_item")
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip().casefold()
                    if (had_failed or len(name) < 3 or name in owned or not any(name in src.casefold() for src in sources)
                            or re.search(r"\b(ne|pas|jamais|sans)\b", player_text, re.I)
                            or not (takes or re.search(r"\b(prends|ramasse|récupère|achète|saisis|emporte|accepte)\b", player_text, re.I))):
                        update.pop("add_item")
                    else:
                        owned.add(name)
                        update["add_item"] = {"name": item["name"], "quantity": 1}
                if (not re.search(r"\b(donne|jette|utilise|consomme|vends|abandonne|pose)\b", player_text, re.I)
                        or re.search(r"\b(ne|pas|jamais|sans)\b", player_text, re.I)):
                    update.pop("remove_item", None)
            # Le modèle raconte souvent « il prend la clé » sans l'écrire dans [STATE] : le moteur l'inscrit.
            purse = _RE_PURSE.search(player_text)
            if purse and not had_failed and not (looting or refused or shared or traded) and any(
                    _RE_TAKE.search(c) for c in affirmed_clauses(player_text)):
                # Une bourse devient de l'or, pas un objet de plus dans le sac. Elle doit avoir été décrite.
                seen = any("bourse" in src.casefold() for src in sources)
                updates[:] = [{**{k: v for k, v in u.items() if k not in ("gold_delta", "add_item")}} for u in updates]
                if seen and not _RE_NOT_HELD.search(" ".join(
                        s for s in _SENTENCE_SPLIT_RE.split(narrated_turn_text) if "bourse" in s.casefold())):
                    updates.append({"player_id": actual_pid, "gold_delta": int(purse[1])})
                state_patch["player_updates"] = updates
            taken = "" if had_failed or looting or refused or shared or traded or purse or any(u.get("add_item") for u in updates) else _picked_up(
                player, player_text if not takes or _RE_TAKE.search(player_text) else f"Je prends {takes}", narrated_turn_text, sources)
            if taken:
                state_patch["player_updates"] = [
                    *updates, {"player_id": actual_pid, "add_item": {"name": taken[0].upper() + taken[1:], "quantity": 1}}]
            old_loc_id = (self.db.get_campaign(campaign_id) or camp).get("current_location_id", "")

            # Extraire elapsed_minutes / advance_time pour gérer horloge + ticks temporels proprement
            raw_elapsed = state_patch.pop("elapsed_minutes", None)
            raw_adv_flag = bool(state_patch.pop("advance_time", False))
            if _RE_WHOLE_DAY.search(player_text) and affirmed_clauses(player_text) and not was_in_combat:
                raw_elapsed = max(480, _to_int(raw_elapsed))
                if re.search(r"\b(?:lendemain|demain)\b", player_text, re.I):
                    raw_elapsed = 1440 + 480 - int(self.db.get_campaign(campaign_id)["world_minutes"]) % 1440

            extra_rolls, extra_facts = self.engine.apply_gm_intents(campaign_id, actual_pid, state_patch)
            end_rolls.extend(extra_rolls)
            end_facts.extend(extra_facts)

            fresh_after_intents = self.db.get_campaign(campaign_id) or camp
            new_loc_id = fresh_after_intents.get("current_location_id", "")
            moved_loc = bool(new_loc_id and new_loc_id != old_loc_id)
            in_combat_mid = bool((fresh_after_intents.get("combat") or {}).get("active"))

            # Calculer le temps fictionnel écoulé (plafonné à 1 min/tour en combat actif)
            mins_to_apply = 0
            if raw_elapsed is not None:
                mins_to_apply = max(0, _to_int(raw_elapsed))
            elif raw_adv_flag:
                mins_to_apply = 1 if in_combat_mid else 180
            elif moved_loc and not in_combat_mid:
                mins_to_apply = 30
            elif in_combat_mid:
                mins_to_apply = 1

            if mins_to_apply > 0:
                _, time_hour_ticks, t_facts = self.engine.advance_world_minutes(
                    campaign_id, mins_to_apply, in_combat=in_combat_mid or was_in_combat,
                    longest=1920 if _RE_WHOLE_DAY.search(player_text) else 720,
                )
                end_facts.extend(t_facts)
                if (mins_to_apply >= 60 and not (in_combat_mid or was_in_combat)
                        and any(_RE_REST.search(c) for c in affirmed_clauses(player_text))):
                    end_facts.extend(self.engine.rest_party(campaign_id, "long" if mins_to_apply >= 360 else "short"))

            if escorted and not (escorted.refusal or escorted.offer):
                state_patch["clues_found"] = []  # On arrive à peine : le guide a donné ce qu'il savait, rien d'autre n'est trouvé.
            if state_patch.get("clues_found"):
                aloud = narrated_turn_text + " " + " ".join(m["text"] for m in self.db.list_messages(campaign_id, limit=8))
                texts = {str(c.get("id")): c.get("text", "") for n in self.db.list_story_nodes(campaign_id)
                         for c in n.get("clues") or [] if isinstance(c, dict)}
                state_patch["clues_found"] = [c for c in state_patch["clues_found"] if topics.heard(
                    texts.get(str(c.get("id") if isinstance(c, dict) else c).strip("[] "), ""), aloud)]
                state_patch["clues_found"] = attempts.unearned(self.engine, campaign_id, state_patch["clues_found"], [*rolls, *end_rolls])
            dir_facts, dir_events, dir_prog = self.engine.director.apply_director_intents(campaign_id, state_patch)
            end_facts.extend(dir_facts)
            end_director_events.extend(dir_events)
            made_story_progress = dir_prog or moved_loc

            if moved_loc or time_hour_ticks > 0:
                t_facts, t_events = self.engine.director.process_turn_mechanics(
                    campaign_id,
                    rolls=[],
                    moved_location=moved_loc,
                    time_clock_ticks=time_hour_ticks,
                )
                end_facts.extend(t_facts)
                end_director_events.extend(t_events)

        for m in saved_messages:
            npc_said = self.db.get_npc(m.get("speaker_id") or "") if m.get("role") == "npc" else None
            if npc_said and not npc_said["met_by_party"]:
                self.db.update_npc(npc_said["id"], {"met_by_party": True})
        end_facts.extend(party.settle(self.engine, campaign_id, called or [], saved_messages, moved=moved_loc))
        if player and not quotes:
            party.doors(self.engine, campaign_id, player_text, narrated_turn_text, failed=had_failed)
        party.remember_fallen(self.engine, campaign_id)
        end_facts.extend(party.come_round(self.engine, campaign_id))

        fresh_camp = self.db.get_campaign(campaign_id) or camp
        in_combat_now = bool((fresh_camp.get("combat") or {}).get("active"))
        combat_just_ended = was_in_combat and not in_combat_now

        # 5b. Synchronisation Narration ↔ SQLite (P1 #1) + Mémoire Sociale PNJ (P1 #2 / P2 #4)
        if not quotes:
            if not interlocutor or routed:
                rec_facts, rec_prog = self.engine.director.reconcile_narration_with_state(
                    campaign_id,
                    player_text,
                    narrated_turn_text,
                    had_failed_roll=had_failed,
                    did_move=moved_loc or bool(entered) or routed,
                )
                end_facts.extend(rec_facts)
                made_story_progress = made_story_progress or rec_prog
            soc_facts = social_memory.record_turn_social_events(
                self.db,
                snapshot,
                actual_pname,
                player_text,
                narrated_turn_text,
                action_type=action_type,
                interlocutor=interlocutor,
                proposals=state_patch.get("social"),
                weighed=weighed,
            )
            end_facts.extend(soc_facts)

        if player and not quotes:
            end_facts.extend(props.record(
                self.engine, campaign_id, scene_before, player_text, saved_messages, facts, actor=actual_pid,
                paid=bool(looting or shared or traded) or any(_to_int(u.get("gold_delta")) for u in state_patch.get("player_updates") or [] if isinstance(u, dict))))
        rooms.tidy(self.engine, campaign_id)
        escort.settle(self.engine, campaign_id, escorted)
        stag_facts, _ = ([], []) if quotes else self.engine.director.finalize_turn(
            campaign_id,
            made_progress=(made_story_progress or bool(turn_director_events) or combat_just_ended),
            in_combat=in_combat_now,
            new_events=end_director_events,
        )
        end_facts.extend(stag_facts)
        if not quotes and not in_combat_now:
            end_facts.extend(ending.settle(self.engine, campaign_id))
            ending.judge(self.engine, campaign_id, player_text)
        end_facts.extend(consequences.spread(self.engine, campaign_id))
        end_facts.extend(attempts.burn(self.engine, campaign_id, player_text))
        witness.record(self.engine, campaign_id, scene_before, actual_pname, facts + end_facts)

        if not quotes:
            talks = {k: p for k, p in talks.items() if not (p["end"] in ("close", "closed") and any("RÉUSSITE" in f for f in facts))}
            said = {n["id"]: " ".join(m["text"] for m in saved_messages if m.get("speaker_id") == n["id"]) for n in scene_before["present_npcs"]}
            for k, p in talks.items():
                if p["end"] == "last" and p["line"] not in said.get(k, ""):
                    p["end"] = ""  # Sa phrase de congé n'a pas été dite : on peut encore lui parler.
                if p["secret"] and topics.confesses(p["npc"], said.get(k, ""), p["avow"]):
                    end_facts.extend(self.engine.director.crack_npc_secret(campaign_id, k)[1] if p["whole"] else [
                        f"🗝️ {p['npc']['name']} lâche une partie de ce qu'il cache."])
            parted = topics.record(self.engine, scene_before, saved_messages, facts + end_facts, rolls + end_rolls,
                                   {k: p["end"] for k, p in talks.items()}, {k: p for k, p in talks.items() if p["secret"] and said.get(k)},
                                   {k: p["give"] for k, p in talks.items() if p["end"] in ("", "last")})
            end_facts.extend(self.engine.director.holding(campaign_id))
            for n in scene_before["present_npcs"]:
                if said.get(n["id"]):
                    end_facts.extend(self.engine.director.heard(campaign_id, n, said[n["id"]], any(
                        f.startswith("🗝️ Secret percé") and n["name"] in f for f in end_facts)))
            topics.settle(self.engine, scene_before, [k for k, line in said.items() if line])
            pass_res["suggested_actions"] = topics.suggestions(
                pass_res.get("suggested_actions") or [], [talks[k]["npc"] for k in parted], [talks[k]["step"] for k in parted])
            if ending.last_choice(self.engine, campaign_id):
                pass_res["suggested_actions"] = [ending.LAST_WORD, *pass_res["suggested_actions"]][:4]

        if end_rolls or end_facts:
            rolls.extend(end_rolls)
            facts.extend(end_facts)
            await _emit({"type": "mechanics", "rolls": end_rolls, "facts": end_facts})

        # 6. Enregistrer la note en mémoire RAG + mettre à jour la Chronique Globale glissante en tâche de fond
        memory_note = "" if quotes else pass_res.get("memory_note") or ""
        if memory_note:
            fresh_loc_id = fresh_camp.get("current_location_id", loc_id)
            self._run_in_background(
                campaign_id,
                self.memory.remember(
                    campaign_id=campaign_id,
                    content=memory_note,
                    entity_id=fresh_loc_id,
                    kind="event",
                    importance=4 if (rolls or facts) else 3,
                )
            )

        msg_count = self.db.count_messages(campaign_id)
        last_recap_at = int(fresh_camp.get("recap_last_msg_count", 0))
        # Ne rafraîchir la chronique que tous les >= 14 messages (évite de casser le préfixe KV-cache à chaque pas)
        if not quotes and not interlocutor and (msg_count - last_recap_at >= 18 or (combat_just_ended and msg_count - last_recap_at >= 12)):
            self._run_in_background(campaign_id, self._refresh_campaign_recap(campaign_id, msg_count))

        if final and narrated_turn_text.strip():
            ending.close(self.engine, campaign_id, narrated_turn_text)
            pass_res["suggested_actions"] = []
        if not quotes and not final:
            guide.turn_over(self.engine, campaign_id)
            if tip:
                guide.note_help(self.engine, campaign_id)
        final_snapshot = self.engine.get_snapshot(campaign_id)
        timings = pass_res.get("timings") or {}
        timings["t_total"] = round(time.perf_counter() - t_turn_start, 3)

        await _emit(
            {
                "type": "turn_complete",
                "suggested_actions": pass_res.get("suggested_actions") or [],
                "state": final_snapshot,
                "timings": timings,
            }
        )
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})
        if tip and not tip["npc"]:
            await self._say_off_game(campaign_id, tip["text"], {"question": "", "asked_by": ""}, _emit)
        elif choices and party.wants_out(player_text):
            await self._say_off_game(campaign_id, guide.directions(choices), {"question": "", "asked_by": ""}, _emit)

        return {
            "player_message": player_msg,
            "rolls": rolls,
            "facts": facts,
            "messages": saved_messages,
            "suggested_actions": pass_res.get("suggested_actions") or [],
            "state": final_snapshot,
            "timings": timings,
        }

    @staticmethod
    def _stage(snapshot: dict[str, Any], npc: dict[str, Any], text: str, facts: list[str], sense: str) -> dict[str, Any]:
        """Ce qu'un PNJ a sous les yeux : les dernières paroles dites ici. Rien de la trame ni des fiches des autres."""
        if not settings.get("gm_cast"):
            return {}
        here = snapshot["campaign"].get("current_location_id", "")
        # Ce que ses proches viennent de dire devant lui ; ses propres échanges lui sont déjà donnés.
        near = [m for m in (snapshot.get("messages") or [])[-8:] if m.get("location_id") in ("", None, here)]
        around = [f"{n['name']} ({n.get('title') or n.get('role', '')})" for n in snapshot.get("present_npcs") or [] if n["id"] != npc["id"]]
        return {"scene": ([f"(Autour de toi : {', '.join(around)}.)"] if around else []) + [f"{m.get('speaker_name') or 'Récit'} : {m['text'][:240]}" for m in near[-5:]] + ([f"(il veut dire : {sense})"] if sense else []),
                "examples": True}

    def _company(self, campaign_id: str, hero: str, player: dict[str, Any] | None, text: str, meaning: understand.Meaning,
                 answers: dict[str, Any] | None, budget: brevity.Budget, facts: list[str], talks: dict[str, Any]
                 ) -> Callable[[dict[str, Any], str, str], Awaitable[str]]:
        """RACONTER : la voix des PNJ. Chaque réplique est demandée à part, avec la seule fiche de celui qui parle."""
        async def speak(cue: dict[str, Any], hint: str, told: str) -> str:
            snapshot = self.engine.get_snapshot(campaign_id)
            npc = self.db.get_npc(cue["id"]) or npc_dialogue.stranger(cue["name"], campaign_id)
            asked = bool(answers and answers["id"] == npc["id"])
            if any(a.kind == "jauger" and a.who and a.who["id"] == npc["id"] for a in meaning.acts):
                return ""  # On l'observe sans rien lui dire : elle n'a rien à répondre.
            plan = talks.get(npc["id"]) or {}
            happened = " ".join(x for x in (told[-700:], blows.describe(facts)) if x) or meaning.sense
            system, user = npc_dialogue.dialogue_context(
                self.db, npc, hero, text, race=(player or {}).get("race", ""), place=(snapshot.get("current_location") or {}).get("name", ""),
                told=plan.get("told") or (), left=(plan.get("give") or ()) if asked else (), mood=plan.get("mood", "") if asked else "", ending=topics.order(plan) if asked and plan else "",
                deals=attempts.deals(snapshot["campaign"]), happened=happened,
                hint=re.sub(r"[«»\"\[\]]", "", hint)[:90], secret=plan.get("avow", "") if asked else "", bared=plan.get("bared", ()),
                room="Vous êtes seuls avec les héros, personne d'autre n'entend." if rooms.inside(snapshot["campaign"]) else "",
                **self._stage(snapshot, npc, text, facts, meaning.sense))
            think = max(0, int(settings.get("llm_think_tokens", 0) or 0)) // 3
            answer = await llama_service.chat(system_prompt=system, user_prompt=user, max_tokens=100 + 3 * budget.npc_words,
                                              temperature=0.55, think=think)
            cue["felt"] = tones.split(answer.strip())[0]
            line = npc_dialogue.spoken_line(blows.latin_only(answer), text, keep=budget.npc_sentences if asked else 2,
                                            words=budget.npc_words if asked and not budget.fight else 0)
            if npc_dialogue.broken(line):
                line = ""
            if not line or npc_dialogue.overrides_player(line, snapshot["players"]):
                return "Je préfère ne pas me prononcer." if asked else ""
            return " ".join(line.split())
        return speak

    async def _refresh_campaign_recap(self, campaign_id: str, msg_count: int) -> None:
        """Met à jour en tâche de fond la Chronique Globale glissante (`campaign_recap`, ~180 mots max)."""
        try:
            await asyncio.sleep(0.35)
            # Si le joueur a déjà relancé une action, ne pas voler le slot unique -np 1
            if llama_service.is_busy():
                return
            camp = self.db.get_campaign(campaign_id)
            if not camp:
                return
            old_recap = (camp.get("campaign_recap") or "").strip()
            recent_msgs = self.db.list_messages(campaign_id, limit=24)
            if not recent_msgs:
                return
            excerpt = "\n".join(
                f"{m.get('speaker_name') or m.get('role')}: {m['text'][:220]}"
                for m in recent_msgs[-18:]
            )
            flags = [f["label"] or f["flag_key"] for f in self.db.list_story_flags(campaign_id)]
            agreed = " ; ".join(attempts.deals(camp)) or "aucun, ne parle donc d'aucun accord d'argent"
            prompt = f"""Mets à jour la CHRONIQUE GLOBALE de la campagne « {camp['title']} » en FRANÇAIS (factuel, 120 à 180 mots max, au passé composé).
Conserve UNIQUEMENT les faits d'intrigue durables (alliances, trahisons, morts, promesses, indices découverts, déplacements majeurs).
Une demande, une offre refusée ou restée sans réponse n'est PAS un accord : n'écris jamais que le groupe a accepté si un héros ne l'a pas dit.
Ne corrige ni n'arrondis aucun nombre. Prix réellement convenus : {agreed}.
Bourses réelles : {', '.join(f"{p['name']} {p['gold']} pièces" for p in self.db.list_players(campaign_id))}.
INTERDIT d'y figer des postures physiques temporaires (arme pointée, main sur un objet, météo) qui n'ont duré qu'un instant.

ANCIEN RÉSUMÉ :
{old_recap or '(Début de la campagne)'}

FAITS ÉTABLIS (FLAGS) : {', '.join(flags[-12:]) or 'Aucun'}

ÉVÉNEMENTS RÉCENTS :
{excerpt}"""
            new_recap = await llama_service.chat(
                system_prompt="Tu es un chroniqueur JDR factuel. Retourne uniquement le résumé mis à jour en français (pas de titre ni commentaire).",
                user_prompt=prompt,
                temperature=0.25,
                max_tokens=320,
            )
            clean = (new_recap or "").strip()[:1400]
            if clean:
                self.db.update_campaign(
                    campaign_id,
                    {"campaign_recap": clean, "recap_last_msg_count": msg_count},
                )
        except Exception as exc:
            logger.debug("Mise à jour chronique glissante ignorée: %s", exc)

    async def _speak_narrator_card(
        self,
        campaign_id: str,
        card_id: str,
        text: str,
        emit: EmitFn,
    ) -> str:
        """Lit à voix haute un texte avec la voix du Maître du Jeu (streaming PCM16 + URL archivée)."""
        if not bool(settings.get("tts_enabled", True)) or not text.strip() or campaign_id in self._muted:
            return ""
        q_speaker, def_style, fx, ref_audio = self._resolve_voice_for_speaker(
            campaign_id, "narrator", "Maître du Jeu"
        )

        async def _on_pcm(pkt: dict[str, Any]) -> None:
            if campaign_id in self._muted:
                return
            await emit(
                {
                    "type": "voice_pcm_chunk",
                    "message_id": card_id,
                    "sentence_index": 0,
                    "speaker_id": "narrator",
                    "speaker_name": "Maître du Jeu",
                    "voice_speaker": q_speaker,
                    "text": text,
                    **pkt,
                }
            )

        res = await tts_service.stream_utterance_pcm(
            text=text,
            speaker=q_speaker,
            instruct=def_style,
            fx=fx,
            ref_audio=ref_audio,
            on_pcm_chunk=_on_pcm,
        )
        audio_url = res.get("audio_url", "")
        await emit(
            {
                "type": "voice_ready",
                "message_id": card_id,
                "chunk_index": 0,
                "speaker_id": "narrator",
                "speaker_name": "Maître du Jeu",
                "text": text,
                "audio_url": audio_url,
                "engine": res.get("engine", "browser"),
                "voice_speaker": q_speaker,
                "elapsed_sec": res.get("elapsed_sec", 0.0),
                "already_streamed": bool(res.get("streamed", False)),
            }
        )
        return audio_url

    async def answer_off_game(
        self,
        campaign_id: str,
        kind: str,
        player_id: str,
        player_name: str,
        question: str,
        emit: EmitFn | None = None,
    ) -> dict[str, Any]:
        """Répond hors jeu. Rien n'est écrit dans l'histoire et aucun temps ne passe."""
        asked = {"question": question, "asked_by": player_name}
        if kind == "hint":
            return await self.generate_subtle_hint(campaign_id, emit=emit, asked=asked)
        if kind in ("recap", "where"):
            return await self.generate_story_recap(
                campaign_id, mode="where" if kind == "where" else "manual", emit=emit, asked=asked)

        self._muted.discard(campaign_id)

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        snapshot = self.engine.get_snapshot(campaign_id)
        player = self.db.get_player(player_id) if player_id else None
        _, bare = off_game.split_prefix(question)
        text = off_game.sheet_answer(snapshot, player, bare)
        if not text:
            await _emit({"type": "gm_status", "status": "thinking", "detail": "Le MJ répond hors jeu..."})
            public = self.engine.redact_snapshot_for_player(snapshot)
            history = self._off_game.setdefault(campaign_id, [])
            try:
                raw = await llama_service.chat(
                    system_prompt=off_game.SYSTEM,
                    user_prompt=off_game.question_prompt(
                        public, player, bare, self.memory.commitments(campaign_id, player_id, bare), history[-3:]),
                    temperature=0.2,
                    max_tokens=260,
                )
                text = _whole_sentences(_clean_spoken_chunk(re.sub(r"^\[[^\]]+\]\s*", "", (raw or "").strip())))
            except Exception as exc:
                logger.warning("Réponse hors jeu indisponible (%s).", exc)
            if text:
                history.append((bare, text))
                del history[:-3]
            else:
                text = "Je n'arrive pas à répondre pour le moment. " + off_game.sheet_answer(
                    snapshot, player, "argent, points de vie, inventaire")

        return await self._say_off_game(campaign_id, text, asked, _emit)

    async def tell_ways(self, campaign_id: str, emit: EmitFn) -> dict[str, Any]:
        """« Où peut-on aller ? » : le MJ nomme les passages ouverts, tout de suite et sans jouer de tour."""
        self._muted.discard(campaign_id)
        snapshot = self.engine.get_snapshot(campaign_id)
        exits = guide.ways(self.engine, snapshot)
        party.show_ways(self.db, campaign_id, snapshot["campaign"]["current_location_id"], exits)
        await emit({"type": "state_update", "state": self.engine.get_snapshot(campaign_id)})
        return await self._say_off_game(campaign_id, guide.directions(exits), {"question": "", "asked_by": ""}, emit)

    async def _say_off_game(self, campaign_id: str, text: str, asked: dict[str, str], _emit: EmitFn) -> dict[str, Any]:
        """Une carte du MJ, dite à voix haute, qui n'entre pas dans l'histoire."""
        card = {
            "id": new_id("off"),
            "kind": "question",
            "mode": "manual",
            "title": "Réponse du MJ (hors jeu)",
            "text": text.strip(),
            "audio_url": "",
            "speaker_name": "Maître du Jeu",
            **asked,
        }
        await _emit({"type": "gm_assistant", **card})
        card["audio_url"] = await self._speak_narrator_card(campaign_id, card["id"], card["text"], _emit)
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})
        return card

    async def generate_story_recap(
        self,
        campaign_id: str,
        mode: str = "manual",
        emit: EmitFn | None = None,
        asked: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Génère (et lit avec la voix du MJ) une rétrospective claire au début, à la reprise ou sur clic Résumé MJ."""
        self._muted.discard(campaign_id)

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        self.engine.director.sync_graph(campaign_id)
        snapshot = self.engine.get_snapshot(campaign_id)
        camp = snapshot["campaign"]
        loc = snapshot.get("current_location") or {}
        all_msgs = self.db.list_messages(campaign_id, limit=80)
        msg_count = self.db.count_messages(campaign_id)
        player_msgs = [m for m in all_msgs if m.get("role") == "player"]
        is_fresh_start = len(player_msgs) == 0

        meta = dict(camp.get("director_meta") or {})
        cached = meta.get("cached_recap") or {}
        if (
            mode == "auto"
            and cached.get("msg_count") == msg_count
            and cached.get("location_id") == loc.get("id", "")
            and cached.get("text")
        ):
            card_payload = {
                "id": cached.get("id") or new_id("recap"),
                "kind": "recap",
                "mode": "auto",
                "title": "Briefing d'ouverture du Maître du Jeu" if is_fresh_start else "Rétrospective de reprise du Maître du Jeu",
                "text": cached["text"],
                "audio_url": cached.get("audio_url", ""),
                "speaker_name": "Maître du Jeu",
            }
            await _emit({"type": "gm_assistant", **card_payload})
            if bool(settings.get("tts_enabled", True)):
                if card_payload["audio_url"]:
                    await _emit(
                        {
                            "type": "voice_ready",
                            "message_id": card_payload["id"],
                            "chunk_index": 0,
                            "speaker_id": "narrator",
                            "speaker_name": "Maître du Jeu",
                            "text": card_payload["text"],
                            "audio_url": card_payload["audio_url"],
                            "engine": "cached",
                            "already_streamed": False,
                        }
                    )
                else:
                    url = await self._speak_narrator_card(campaign_id, card_payload["id"], card_payload["text"], _emit)
                    if url:
                        self._save_recap(campaign_id, {**cached, "audio_url": url})
            return card_payload

        await _emit(
            {
                "type": "gm_status",
                "status": "thinking",
                "detail": "Le MJ prépare le point sur l'aventure...",
            }
        )

        players_desc = ", ".join(
            f"{p['name']} ({p['race']} {p['archetype']}, {p['hp']}/{p['hp_max']} PV)"
            for p in (snapshot.get("players") or [])
        ) or "Aucun personnage créé"
        met_npcs = [
            f"{n['name']} ({n.get('title', n['role'])})"
            + (f" — secret découvert : {n['secrets']}" if n.get("secret_revealed") and n.get("secrets") else "")
            for n in (snapshot.get("npcs") or [])
            if n.get("met_by_party") or n.get("location_id") == loc.get("id")
        ]
        present_names = ", ".join(f"{n['name']} ({n.get('title', n['role'])})" for n in (snapshot.get("present_npcs") or [])) or "Personne"
        quests_desc = " ; ".join(
            f"{q['title']} ({q['description']})"
            for q in (snapshot.get("quests") or [])
            if q.get("status") == "active"
        ) or camp.get("pitch", "")
        clues_desc = " ; ".join(
            c.get("text", "") for c in (snapshot.get("director", {}).get("clues_found") or [])
        ) or "Aucun indice formel validé pour l'instant."
        recent_excerpt = "\n".join(
            f"- {m.get('speaker_name') or m.get('role')}: {m.get('text', '')[:220]}"
            for m in all_msgs[-10:]
        ) or "(Aucun échange)"

        if is_fresh_start:
            sys_p = (
                "Tu es le Maître du Jeu vocal en FRANÇAIS. Fais un court briefing de début de partie (3 à 5 phrases fluides "
                "à l'oral, sans balise, sans astérisque ni emoji) pour lancer clairement l'aventure : "
                "1) présente les personnages joueurs en jeu, 2) explique limpide le contexte du scénario et l'enjeu de départ "
                "(sans spoiler de secret caché), 3) rappelle où ils se trouvent et qui vient de leur adresser la parole."
            )
            title_label = "Briefing d'ouverture du Maître du Jeu"
        elif mode == "where":
            sys_p = (
                "Tu es le Maître du Jeu vocal en FRANÇAIS. Le joueur a perdu le fil. Réponds en 3 phrases courtes, sans balise, "
                "sans emoji ni secret non découvert : 1) où se trouve le groupe et avec qui, 2) l'objectif en cours, "
                "3) ce qu'il reste à faire d'après les indices trouvés, en laissant le choix au joueur."
            )
            title_label = "Où en êtes-vous ?"
        else:
            sys_p = (
                "Tu es le Maître du Jeu vocal en FRANÇAIS. Fais une rétrospective limpide et vivante à l'oral "
                "(5 à 7 phrases fluides, sans balise, sans astérisque ni spoiler non découvert) : "
                "1) explique clairement le scénario connu et l'objectif en cours, "
                "2) rappelle les personnages joueurs en jeu et les PNJ croisés, "
                "3) résume concrètement ce qui a été dit, découvert et fait jusqu'ici, puis la situation exacte où reprend la scène."
            )
            title_label = (
                "Rétrospective de reprise du Maître du Jeu"
                if mode == "auto"
                else "Résumé du scénario & de votre progression (MJ)"
            )

        user_p = f"""SCÉNARIO : {camp['title']} ({camp['genre']})
PITCH CONNU DES JOUEURS : {camp.get('pitch', '')}
CONTEXTE DU MONDE : {camp.get('world_lore', '')}
QUÊTE / OBJECTIF ACTUEL : {quests_desc}
PERSONNAGES JOUEURS EN JEU : {players_desc}
LIEU ACTUEL : {loc.get('name', 'Inconnu')} — {loc.get('description', '')}
PNJ PRÉSENTS ICI : {present_names}
PNJ DÉJÀ CROISÉS : {', '.join(met_npcs) or 'Aucun'}
INDICES DÉCOUVERTS : {clues_desc}
CHRONIQUE JUSQU'ICI : {camp.get('campaign_recap') or '(Début de partie)'}
DERNIERS ÉCHANGES :
{recent_excerpt}"""

        text_out = ""
        # En mode auto à froid (avant que llama-server soit chargé en VRAM), utiliser le briefing instantané 0 ms
        # pour ne jamais geler l'ouverture de l'onglet pendant 20 secondes.
        llm_hot = llama_service.active_backend() != "llama_cpp" or bool(llama_service.status().get("online"))
        if mode != "auto" or llm_hot:
            try:
                raw = await llama_service.chat(
                    system_prompt=sys_p,
                    user_prompt=user_p,
                    temperature=0.35,
                    max_tokens=480,
                )
                text_out = _clean_spoken_chunk(re.sub(r"^\[[^\]]+\]\s*", "", (raw or "").strip()))
                text_out = _whole_sentences(text_out)
            except Exception as exc:
                logger.warning("Résumé MJ LLM indisponible (%s), repli déterministe.", exc)

        if not text_out:
            if is_fresh_start:
                text_out = (
                    f"Bienvenue dans « {camp['title']} ». Vous incarnez {players_desc}, actuellement à {loc.get('name', 'votre point de départ')}. "
                    f"{camp.get('pitch', '')} En face de vous se trouve {present_names}."
                )
            else:
                last_line = all_msgs[-1]["text"][:180] if all_msgs else ""
                text_out = (
                    f"Point sur « {camp['title']} » : vous jouez {players_desc}, actuellement à {loc.get('name', 'ce lieu')}. "
                    f"Enjeu connu : {quests_desc}. {camp.get('campaign_recap') or ''} "
                    f"Dernier échange : {last_line}"
                ).strip()

        card_id = new_id("recap")
        card_payload = {
            "id": card_id,
            "kind": "recap",
            "mode": mode,
            "title": title_label,
            "text": text_out,
            "audio_url": "",
            "speaker_name": "Maître du Jeu",
            **(asked or {}),
        }
        await _emit({"type": "gm_assistant", **card_payload})
        audio_url = await self._speak_narrator_card(campaign_id, card_id, text_out, _emit)
        card_payload["audio_url"] = audio_url

        self._save_recap(campaign_id, {
            "id": card_id,
            "msg_count": msg_count,
            "location_id": loc.get("id", ""),
            "text": text_out,
            "audio_url": audio_url,
        })
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})
        return card_payload

    def _save_recap(self, campaign_id: str, recap: dict[str, Any]) -> None:
        """Relit l'état avant d'écrire : la voix a pu durer assez longtemps pour qu'il change."""
        meta = dict((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {})
        meta["cached_recap"] = recap
        self.db.update_campaign(campaign_id, {"director_meta": meta})

    async def generate_subtle_hint(
        self,
        campaign_id: str,
        emit: EmitFn | None = None,
        asked: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Génère (et lit avec la voix du MJ) un indice subtil + 3 suggestions concrètes pour faire avancer l'histoire."""
        self._muted.discard(campaign_id)

        async def _emit(evt: dict[str, Any]) -> None:
            if emit:
                await emit(evt)

        self.engine.director.sync_graph(campaign_id)
        snapshot = self.engine.get_snapshot(campaign_id)
        camp = snapshot["campaign"]
        loc = snapshot.get("current_location") or {}
        loc_map = {l["id"]: l["name"] for l in (snapshot.get("locations") or [])}
        exits = [loc_map.get(cid, cid) for cid in (loc.get("connections") or []) if cid in loc_map]
        leads = self.engine.director.build_hint_leads(snapshot)
        recent_msgs = (snapshot.get("messages") or [])[-8:]
        recent_excerpt = "\n".join(
            f"- {m.get('speaker_name') or m.get('role')}: {m.get('text', '')[:180]}"
            for m in recent_msgs
        ) or "(Début)"

        await _emit(
            {
                "type": "gm_status",
                "status": "thinking",
                "detail": "Le MJ cherche une piste subtile...",
            }
        )

        sys_p = (
            "Tu es le Maître du Jeu vocal bienveillant en FRANÇAIS. Les joueurs tournent un peu en rond et demandent un indice. "
            "Donne-leur en 2 ou 3 phrases fluides à l'oral (sans balise [NARRATEUR] ni astérisque) un coup de pouce SUBTIL mais CONCRET "
            "qui attire leur attention sur la meilleure piste non encore exploitée (lieu à visiter, question/approche envers un PNJ, détail à fouiller), "
            "SANS JAMAIS révéler brutalement le coupable final caché. "
            "Puis sur une dernière ligne séparée écris : [SUGGESTIONS] Action concrète 1 | Action concrète 2 | Action concrète 3"
        )
        user_p = f"""SCÉNARIO : {camp['title']} — Lieu actuel : {loc.get('name', 'Inconnu')} (Sorties vers : {', '.join(exits) or 'Aucune'})
PITCH CONNU : {camp.get('pitch', '')}
PISTES CONCRÈTES DISPONIBLES POUR AVANCER :
{chr(10).join('- ' + l for l in leads) or '- Explorer les lieux voisins ou interroger calmement les témoins sur leurs voisins.'}
DERNIERS ÉCHANGES :
{recent_excerpt}"""

        hint_txt = ""
        suggestions: list[str] = []
        try:
            raw = await llama_service.chat(
                system_prompt=sys_p,
                user_prompt=user_p,
                temperature=0.45,
                max_tokens=220,
            )
            if raw:
                if "[SUGGESTIONS" in raw.upper():
                    parts = re.split(r"\[SUGGESTIONS?\s*:?\s*\]", raw, maxsplit=1, flags=re.IGNORECASE)
                    hint_txt = parts[0].strip()
                    suggestions = [
                        s.strip(" -•\"'\n")
                        for s in re.split(r"\||;", parts[1])
                        if s.strip(" -•\"'\n")
                    ][:3]
                else:
                    hint_txt = raw.strip()
                hint_txt = _clean_spoken_chunk(re.sub(r"^\[[^\]]+\]\s*", "", hint_txt))
        except Exception as exc:
            logger.warning("Indice MJ LLM indisponible (%s), repli déterministe.", exc)

        if not hint_txt:
            lead_0 = leads[0] if leads else f"interroger les habitants ou explorer {', '.join(exits[:2]) or 'les alentours'}"
            hint_txt = f"Votre instinct d'aventurier vous souffle qu'un fil reste à tirer : pensez à explorer du côté de cette piste — {lead_0}."
        if not suggestions and exits:
            suggestions = [f"Aller explorer {ex}" for ex in exits[:2]]

        card_id = new_id("hint")
        card_payload = {
            "id": card_id,
            "kind": "hint",
            "mode": "manual",
            "title": "Indice subtil du Maître du Jeu",
            "text": hint_txt,
            "audio_url": "",
            "speaker_name": "Maître du Jeu",
            "suggested_actions": suggestions,
            **(asked or {}),
        }
        await _emit({"type": "gm_assistant", **card_payload})
        audio_url = await self._speak_narrator_card(campaign_id, card_id, hint_txt, _emit)
        card_payload["audio_url"] = audio_url
        if suggestions:
            await _emit(
                {
                    "type": "turn_complete",
                    "suggested_actions": suggestions,
                    "state": self.engine.get_snapshot(campaign_id),
                    "timings": {},
                }
            )
        await _emit({"type": "gm_status", "status": "idle", "detail": "À vous de jouer !"})
        return card_payload
