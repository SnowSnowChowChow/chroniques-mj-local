"""Directeur d'Histoire déterministe (Story Director — Anti-Slop).

Pilote en Python pur (0 Go VRAM, < 1 ms) la structure dramatique d'un scénario :
1. Graphe de Nœuds (`story_nodes`) : lieux clés, scènes pivots, indices découvrables,
   conditions de déblocage via *flags* d'état et rencontres prêtes.
2. Horloges de Menace (`threat_clocks`, façon *Blades in the Dark*) : compteurs qui
   avancent sur les échecs, le temps qui passe ou la stagnation pour imposer des
   rebondissements concrets au MJ IA.
3. Garde de Secrets PNJ : suit `ce_qu_il_veut` (`motivations`), `ce_qu_il_sait` (`knows`),
   `ce_qu_il_cache` (`secrets`) + `condition_craquage` (`crack_condition`) et l'état
   `secret_revealed`.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any

from .database import Database


def slugify_key(raw: str, prefix: str = "") -> str:
    txt = unicodedata.normalize("NFKD", str(raw or "")).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", txt.lower()).strip("_")[:48]
    if not slug:
        slug = "item"
    return f"{prefix}_{slug}" if prefix and not slug.startswith(prefix) else slug


# --- Lecture prudente des phrases : une question ou une hypothèse n'est jamais une action.
_RE_DOUBT = re.compile(
    r"\b(?:ne|pas|jamais|si|s['’]ils?|comment|pourquoi|peut-être|peut-on|avant\s+d[e'’]|au\s+lieu\s+d[e'’]|"
    r"plutôt\s+que|(?:pourr|devr|faudr|voudr|aimer)(?:ais|ait|ions|iez|aient)|dis|demande|propose|suggère|explique|"
    r"raconte|parle|pense|songe|réfléchis|hésite|refuse|renonce|crains|empêche|évite|menace|promets?|promettons|jure)\b"
    r"|\bn['’]|\bsans\s+(?:(?:l[ea]s?\s+|l['’])\w+r|(?:détrui|bris|cass|frapp)\w*)",
    re.IGNORECASE,
)
_RE_NARRATED_FAILURE = re.compile(
    r"\b(?:ne|pas|sans|presque|faillit|menace|intacte?s?|résiste\w*|si|pourrait|semble)\b|\bn['’](?!est\s+plus)",
    re.IGNORECASE,
)
_RE_RESTRAINT = re.compile(
    r"\b(?:sans\s+(?:l[ea]\s+)?toucher|j['’]observe|j['’]examine|sans\s+prendre\s+de\s+d[ée]cision|"
    r"rappeler\s+les\s+risques)\b", re.IGNORECASE,
)
_FINAL_OBJECT = r"\b(?:autel|st[èe]le|tablette|rituel|idole|portail)\b"
_RE_DESTROY = re.compile(
    r"\b(?:d[ée]trui|bris|fracass|renvers|an[ée]anti|abat|pulv[ée]ris|d[ée]moli|cass|frapp|interromp|r[ée]dui[st])\w*",
    re.IGNORECASE,
)
_RE_DESTROYED = re.compile(
    r"\b(?:vol\w*\s+en\s+(?:mille\s+)?(?:éclats|morceaux)|tomb\w*\s+en\s+(?:poussière|morceaux|ruines?)|"
    r"se\s+(?:brise|fracasse|disloque|désagrège|fend\s+en\s+deux)\w*|s['’](?:effondre|écroule|émiette|éteint)\w*|"
    r"explos\w+|éclat(?:e|ent)|n['’]est\s+plus\s+que|"
    r"(?<!la\s)(?<!une\s)(?:détrui|bris|fracass|anéanti|pulvéris|interromp|rédui)(?:e|ée?s?|u|ue|ent|te?s?|sent|sez)?\b)",
    re.IGNORECASE,
)
_RE_WISH = re.compile(
    r"\b(?:(?:je|nous|on)\s+(?:fai[st]|faisons|formul\w+|r[ée]clam\w+|demand\w+|prononc\w+)\s+(?:un|le|mon|notre|ce)\s+v[œo]e?u"
    r"|j['’]active\s+l['’]autel)\b", re.IGNORECASE,
)
_RE_WISHED = re.compile(
    r"\b(?:exauc\w*|s['’]accompli\w*|se\s+r[ée]alis\w*|prend\s+(?:forme|corps)|accord\w*|"
    r"(?:foudre|éclair)\s+(?:frappe|s['’]abat|répond))", re.IGNORECASE,
)


def statements(text: str) -> list[str]:
    """Phrases affirmatives : les questions sont retirées."""
    return [s.strip() for s in re.findall(r"[^.!?…\n]+[.!?…]*", text or "") if s.strip() and "?" not in s]


def affirmed_clauses(text: str, doubt: re.Pattern[str] = _RE_DOUBT) -> list[str]:
    """Morceaux de phrase réellement affirmés, sans négation, condition ni simple intention."""
    clauses = [c.strip() for s in statements(text) for c in re.split(r"[,;:]|\b(?:et|mais|puis|donc)\b", s)]
    return [c for c in clauses if c and not doubt.search(c)]


def home(camp: dict[str, Any]) -> str:
    """Lieu du scénario où l'on se trouve : une pièce ouverte en cours de partie dépend de celui d'où l'on vient."""
    here = camp.get("current_location_id", "")
    return (((camp.get("director_meta") or {}).get("rooms") or {}).get(here) or {}).get("parent") or here


def _narrated(text: str, done: re.Pattern[str], subject: str = "") -> bool:
    """La narration montre-t-elle le résultat, et pas seulement la tentative ?"""
    return any(
        (not subject or re.search(subject, s, re.I))
        and any(done.search(c) for c in affirmed_clauses(s, _RE_NARRATED_FAILURE))
        for s in statements(text)
    )


def destruction_done(player_text: str, narration: str) -> bool:
    return (not _RE_RESTRAINT.search(player_text or "")
            and any(_RE_DESTROY.search(c) for c in affirmed_clauses(player_text))
            and _narrated(narration, _RE_DESTROYED, _FINAL_OBJECT))


def wish_done(player_text: str, narration: str) -> bool:
    # « je demande un vœu » : le verbe vaut ici action, on ne retire que questions et conditions.
    wished = any(_RE_WISH.search(s) and not re.search(r"\b(?:ne|pas|si|avant|promets|jure)\b|\bn['’]", s, re.I)
                 for s in statements(player_text))
    return wished and not _RE_RESTRAINT.search(player_text) and _narrated(narration, _RE_WISHED)


def format_clock_bar(filled: int, maximum: int) -> str:
    f = max(0, min(maximum, int(filled)))
    m = max(1, int(maximum))
    return f"[{'■' * f}{'□' * (m - f)} {f}/{m}]"


_RE_MOTION = re.compile(
    r"\b(?:je|on|nous)\s+(?:me\s+|m['’]|se\s+|s['’]|nous\s+|y\s+)*(?:vais|va|allons|rend\w*|par[st]\w*|march\w+|entr\w+|mont\w+|"
    r"descen\w+|enfonc\w+|engag\w+|cour[st]?\b|courons|rejoin\w+|retourn\w+|revien\w+|continu\w+|avanc\w+|grimp\w+|"
    r"travers\w+|franchi\w+|pouss\w+|pass\w+|quitt\w+|pénètr\w+|dirig\w+|fui\w*|sui[st]\b|suivons)|\bdirection\b|\ballons\b",
    re.IGNORECASE)
_RE_ARRIVAL = re.compile(
    r"\b(?:franchi\w*|entr(?:e|ent|ez|ons)|pénètr\w+|arriv\w+|débouch\w+|attei\w+|rejoin\w+|émerg\w+|gagn(?:e|ent|ez)|"
    r"pass(?:e|ent|ez)\s+(?:le\s+seuil|la\s+porte)|s['’](?:enfonc|engag)\w+)", re.IGNORECASE)
_NUMBER_WORDS = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept "
                 "dix-huit dix-neuf vingt vingt-et-un vingt-deux vingt-trois vingt-quatre").split()


def _names_room(sentence: str, place: str) -> bool:
    """La phrase cite-t-elle cette salle par son numéro (« Salle 7 », « salle sept ») ?"""
    own = re.match(r"\s*salles?\s+(\d+)(?:\s*(?:à|-|–)\s*(\d+))?", place, re.IGNORECASE)
    if not own:
        return place.lower() in sentence.lower()
    first, last = int(own.group(1)), int(own.group(2) or own.group(1))
    for said in re.findall(r"\bsalles?\s+(?:num[ée]ro\s+)?([\w-]+)", sentence, re.IGNORECASE):
        word = said.lower()
        number = int(word) if word.isdigit() else _NUMBER_WORDS.index(word) if word in _NUMBER_WORDS else -1
        if first <= number <= last:
            return True
    return False


_RE_LOST = re.compile(
    r"\b(?:sai[st]|savons)\s+(?:plus|pas)\s+(?:trop\s+)?(?:quoi\s+faire|o[ùu]\s+aller)|\bpar\s+o[ùu]\s+(?:on\s+)?commenc\w*|\bqu['’]est[- ]ce\s+qu['’]on\s+fait\b|"
    r"\bque\s+(?:peut-on|doit-on|faire)\b|\bo[ùu]\s+(?:on\s+va|aller|doit-on\s+aller)\b|\bon\s+est\s+(?:perdus?|bloqu[ée]s?)\b", re.IGNORECASE)


def _tells(npc: dict[str, Any], clue: dict[str, Any]) -> bool:
    """L'indice vient de la bouche de cette personne : « Untel avoue que… »."""
    return len(npc["name"].split()[0]) >= 3 and bool(re.search(
        rf"\b{re.escape(npc['name'])}\b\s+(?:r[ée]v|racont|expliqu|avou|dit|confi|montr|laiss|parl)", str(clue.get("text")), re.I))


class StoryDirector:
    """Moteur déterministe de graphe narratif, d'indices, de flags et d'horloges de menace."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------- Synchronisation du graphe & déblocage automatique ----------
    def sync_graph(self, campaign_id: str) -> list[str]:
        """Met à jour automatiquement nœuds et horloges selon la position et les flags actuels."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return []
        cur_loc_id = home(camp)
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        nodes = self.db.list_story_nodes(campaign_id)
        clocks = self.db.list_threat_clocks(campaign_id)
        facts: list[str] = []

        # 1. Neutraliser les horloges dont le stop_flag est satisfait
        for clk in clocks:
            stop_f = (clk.get("stop_flag") or "").strip()
            if clk["status"] == "active" and stop_f and stop_f in flags:
                self.db.update_threat_clock(clk["id"], {"status": "stopped"})
                facts.append(f"✅ Menace neutralisée : {clk['title']}.")

        # 2. Débloquer les nœuds dont les required_flags sont tous satisfaits
        for node in nodes:
            req = [r.strip() for r in (node.get("required_flags") or []) if str(r).strip()]
            reqs_met = all(r in flags for r in req)
            st = node["status"]

            if st in ("available", "active") and req and not reqs_met:
                self.db.update_story_node(node["id"], {"status": "locked"})
                node["status"] = "locked"
                continue

            if st == "locked" and req and reqs_met:
                new_st = "active" if (cur_loc_id and node["location_id"] == cur_loc_id) else "available"
                self.db.update_story_node(node["id"], {"status": new_st})
                node["status"] = new_st
                facts.append(f"🧭 Nouvelle piste débloquée : {node['title']}.")
                # Rendre le lieu associé découvrable si besoin
                if node["location_id"]:
                    loc = self.db.get_location(node["location_id"])
                    if loc and not loc["discovered"]:
                        self.db.upsert_location(campaign_id, {**loc, "discovered": True})

            elif st == "available" and cur_loc_id and node["location_id"] == cur_loc_id:
                self.db.update_story_node(node["id"], {"status": "active"})
                node["status"] = "active"

            elif st == "active" and cur_loc_id and node["location_id"] and node["location_id"] != cur_loc_id:
                # Le groupe a quitté ce lieu sans résoudre la scène : repasse en available
                self.db.update_story_node(node["id"], {"status": "available"})
                node["status"] = "available"

            elif st == "locked" and not req and cur_loc_id and node["location_id"] == cur_loc_id:
                # Lieu visité directement sans prérequis caché
                self.db.update_story_node(node["id"], {"status": "active"})
                node["status"] = "active"

        return facts

    def pass_scene(self, campaign_id: str, left_id: str, reached_id: str) -> list[str]:
        """Une scène d'ouverture est jouée dès que le groupe part vers celle qu'elle annonce."""
        rooms = ((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}).get("rooms") or {}
        left_id = (rooms.get(left_id) or {}).get("parent") or left_id
        nodes = self.db.list_story_nodes(campaign_id)
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        gate = {f for n in nodes if n["node_type"] == "climax" for f in n.get("required_flags") or []} - flags
        there = {n["node_key"] for n in nodes if n["location_id"] == reached_id}
        facts: list[str] = []
        for n in nodes:
            if (n["location_id"] == left_id and n["node_type"] == "scene" and n["status"] in ("active", "available")
                    and not (n.get("encounter") or {}).get("enemies") and there & set(n.get("connected_nodes") or [])
                    and not gate & set(n.get("unlock_flags") or [])):
                facts.extend(self.resolve_node(campaign_id, n["id"])[1])
        return facts

    def close_settled_finale(self, campaign_id: str) -> tuple[list[str], list[str]]:
        """L'adversaire du dénouement est mort ailleurs : l'histoire se conclut au lieu d'attendre un mort.

        Tant que le dénouement est verrouillé, le groupe n'a pas compris l'affaire : tuer quelqu'un au premier soir ne la règle pas.
        """
        camp = self.db.get_campaign(campaign_id) or {}
        npcs = {n["name"].casefold(): n for n in self.db.list_npcs(campaign_id)}
        facts: list[str] = []
        events: list[str] = []
        for node in self.db.list_story_nodes(campaign_id):
            foes = (node.get("encounter") or {}).get("enemies") or []
            names = [str(e.get("name") if isinstance(e, dict) else e).casefold() for e in foes]
            culprits = [npcs[n] for n in names if n in npcs]
            if (node["node_type"] != "climax" or node["status"] in ("resolved", "locked") or not culprits
                    or node["location_id"] == home(camp) or any(n["is_alive"] for n in culprits)):
                continue
            facts.extend(self.resolve_node(campaign_id, node["id"])[1])
            facts.extend(self._complete_main_quest(campaign_id))
            events.append(
                f"[ÉPILOGUE] {', '.join(n['name'] for n in culprits)} est mort : la confrontation finale n'aura pas lieu, l'affaire est "
                "réglée. Raconte la conclusion en quelques phrases : ce que deviennent les gens touchés, ce que les actes du groupe "
                "ont changé, puis demande aux joueurs ce qu'ils font de ce qui reste.")
        return facts, events

    def is_sealed(self, campaign_id: str, location: dict[str, Any]) -> bool:
        """Le lieu du dénouement reste introuvable tant que les découvertes qui y mènent manquent.

        Jamais fermé si la clé se trouve à l'intérieur : le scénario serait bloqué.
        """
        nodes = self.db.list_story_nodes(campaign_id)
        here = [n for n in nodes if n["location_id"] == location["id"]]
        # Un scénario découpé en actes (« gated ») ferme aussi les lieux dont aucune scène n'est encore ouverte.
        gated = ((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}).get("gated")
        if location["discovered"] or not here or not gated and not any(n["node_type"] == "climax" for n in here):
            return False
        if any(n["status"] != "locked" for n in here):
            return False
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        missing = {f for n in here for f in n.get("required_flags") or []} - flags
        elsewhere = {f for n in nodes if n["location_id"] != location["id"]
                     for f in [*(n.get("unlock_flags") or []),
                               *(c.get("flag") for c in n.get("clues") or [] if isinstance(c, dict))]}
        if gated:  # Ce qui se gagne sur place ne compte pas : la première scène du lieu, elle, s'ouvre du dehors.
            missing -= {f for n in here for f in [*(n.get("unlock_flags") or []), *(c.get("flag") for c in n.get("clues") or [] if isinstance(c, dict))]}
        return bool(missing) and missing <= elsewhere

    # ---------- Une piste reste toujours trouvable ----------
    def orphan(self, campaign_id: str, node: dict[str, Any], clue: dict[str, Any]) -> str:
        """Pourquoi cet indice ne peut plus venir de sa source prévue : 'mort de X', 'lieu ravagé', ou ''."""
        camp = self.db.get_campaign(campaign_id) or {}
        if node["location_id"] in ((camp.get("director_meta") or {}).get("ruined") or {}):
            return "lieu ravagé"
        if str(clue.get("skill") or "").casefold() not in ("persuasion", "intimidation", "tromperie", "représentation", "intuition"):
            return ""
        npcs = self.db.list_npcs(campaign_id)
        source = next((n for n in npcs if _tells(n, clue)), None)
        if source:
            return "" if source["is_alive"] else f"mort de {source['name']}"
        here = [n for n in npcs if n["location_id"] == node["location_id"]]
        return "plus personne ici pour le dire" if here and not any(n["is_alive"] for n in here) else ""

    def open_clues(self, campaign_id: str) -> list[tuple[dict[str, Any], dict[str, Any], str]]:
        """Indices encore à trouver, avec la raison s'ils ont dû changer de place. Le plus proche d'abord."""
        here = home(self.db.get_campaign(campaign_id) or {})
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        found = [(n, c, self.orphan(campaign_id, n, c)) for n in self.db.list_story_nodes(campaign_id)
                 if n["status"] in ("active", "available") and n["node_type"] != "climax"
                 for c in n.get("clues") or [] if isinstance(c, dict) and not c.get("found") and c.get("flag") not in flags]
        return sorted(found, key=lambda f: (f[0]["location_id"] != here, not f[2]))

    def heard(self, campaign_id: str, npc: dict[str, Any], line: str, confessed: bool) -> list[str]:
        """Ce qu'il vient de dire de sa bouche vaut l'indice qui porte son nom : on ne demande pas un jet en plus."""
        from . import topics
        facts: list[str] = []
        camp = self.db.get_campaign(campaign_id) or {}
        talk = ((camp.get("director_meta") or {}).get("talk") or {}).get(npc["id"]) or {}
        said = topics._ideas(line) | set(talk.get("heard") or []) | (topics._ideas(npc.get("secrets") or "") if confessed else set())
        for node, clue, _ in self.open_clues(campaign_id):
            if node["location_id"] != home(camp) or not _tells(npc, clue):
                continue
            matter = topics._ideas(re.sub(rf"^\W*{re.escape(npc['name'])}\s+\w+", " ", str(clue.get("text")), flags=re.I)) - topics._ideas(npc["name"])
            if matter and len(matter & said) >= max(2, 0.6 * len(matter)):
                facts += self.discover_clue(campaign_id, str(clue["id"]))[1]
        return facts

    def holding(self, campaign_id: str) -> list[str]:
        """Un indice peut tenir à un objet (`item`) : volé, donné ou ramassé, il compte dès qu'un héros l'a dans son sac."""
        bags = {str(i.get("name") or "").casefold() for p in self.db.list_players(campaign_id) for i in p.get("inventory") or []}
        return [f for _, clue, _ in self.open_clues(campaign_id) if str(clue.get("item") or "").casefold() in bags - {""}
                for f in self.discover_clue(campaign_id, str(clue["id"]))[1]]

    def inherit(self, campaign_id: str, npc: dict[str, Any]) -> list[str]:
        """Fouiller un mort livre ce qu'il aurait pu raconter : une note, une lettre, un registre sur lui."""
        for _, clue, why in self.open_clues(campaign_id):
            if why == f"mort de {npc['name']}":
                return self.discover_clue(campaign_id, str(clue["id"]))[1]
        return []

    def lead(self, campaign_id: str, text: str) -> str:
        """Prochain pas possible, rappelé au MJ sans jamais l'imposer aux joueurs."""
        clues = self.open_clues(campaign_id)
        meta = (self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}
        here = home(self.db.get_campaign(campaign_id) or {})
        places = {l["id"]: l["name"] for l in self.db.list_locations(campaign_id)}
        lines = []
        final = next((n for n in self.db.list_story_nodes(campaign_id) if n["node_type"] == "climax" and n["status"] == "active"
                      and n["location_id"] == here), None)
        if final:
            lines.append(f"DÉNOUEMENT EN COURS : dès que les héros ont réglé l'affaire, de n'importe quelle façon, écris "
                         f"\"nodes_resolved\": [\"{final['node_key']}\"] dans [STATE]")
        moved = next(((n, c, why) for n, c, why in clues if why), None)
        if moved:
            lines.append(f"INDICE DÉPLACÉ ({moved[2]}) : « {moved[1].get('text')} » ne peut plus venir comme prévu. Il existe toujours ailleurs : "
                         "une note sur le corps, un registre, ou quelqu'un d'autre qui savait. Livre-le si les joueurs cherchent ou questionnent")
        lost = bool(_RE_LOST.search(text or ""))
        if lost or int(meta.get("turns_without_progress", 0)) >= 4:
            near = next((c for n, c, why in clues if n["location_id"] == here and not why), None)
            where = list(dict.fromkeys(places[n["location_id"]] for n, _, why in clues if n["location_id"] in places and n["location_id"] != here
                                       and (self.db.get_location(n["location_id"]) or {}).get("discovered")))[:3]
            if lost and where:
                lines.append(f"LES JOUEURS DEMANDENT OÙ ALLER : cite deux ou trois pistes par leur nom ({' ; '.join(where)}), en une phrase chacune, "
                             "et laisse-les choisir")
            elif near:
                lines.append(f"PISTE À PORTÉE : glisse un signe naturel, visible sans jet, qui mène vers « {near.get('text')} », sans le dire en entier")
        if not lines:
            return ""
        return "\n🧭 " + ". ".join(lines) + ". Si les joueurs font autre chose, suis-les : l'histoire s'adapte à eux."

    # ---------- Flags, Indices, Nœuds & Secrets ----------
    def set_flag(
        self,
        campaign_id: str,
        flag_key: str,
        label: str = "",
        source: str = "director",
    ) -> tuple[bool, list[str]]:
        clean = slugify_key(flag_key)
        if not clean:
            return False, []
        is_new = self.db.set_story_flag(campaign_id, clean, label=label or clean.replace("_", " "), source=source)
        facts: list[str] = []
        if is_new:
            facts.append(f"🏷️ Fait établi : {label or clean.replace('_', ' ')}.")
            facts.extend(self.sync_graph(campaign_id))
        return is_new, facts

    def discover_clue(self, campaign_id: str, clue_hint: str) -> tuple[dict[str, Any] | None, list[str]]:
        hint = (clue_hint or "").strip().lower()
        tagged = re.match(r"\[([\w-]+)\]", hint)  # « [clue_x] texte reformulé »
        hint = tagged.group(1) if tagged else hint
        if not hint:
            return None, []
        nodes = self.db.list_story_nodes(campaign_id)
        for node in nodes:
            if node["status"] == "locked":
                continue
            clues = copy.deepcopy(node.get("clues") or [])
            for idx, clue in enumerate(clues):
                if not isinstance(clue, dict) or clue.get("found"):
                    continue
                cid = str(clue.get("id") or "").lower()
                cflag = str(clue.get("flag") or "").lower()
                ctext = str(clue.get("text") or "").lower()
                if hint == cid or (cflag and hint == cflag) or (len(hint) >= 4 and hint in ctext):
                    clues[idx]["found"] = True
                    self.db.update_story_node(node["id"], {"clues": clues})
                    facts = [f"🔎 Indice découvert ({node['title']}) : {clue.get('text', cid)}"]
                    completes_finale = (node.get("node_type") == "climax"
                                        and clue.get("flag") in node.get("unlock_flags", []))
                    if clue.get("flag") and not completes_finale:
                        _, f_facts = self.set_flag(
                            campaign_id,
                            clue["flag"],
                            label=clue.get("label") or clue.get("text", "")[:90],
                            source=f"clue:{clue.get('id', idx)}",
                        )
                        facts.extend(f_facts)
                    return clues[idx], facts
        return None, []

    def resolve_node(self, campaign_id: str, node_hint: str) -> tuple[dict[str, Any] | None, list[str]]:
        hint = (node_hint or "").strip().lower()
        if not hint:
            return None, []
        nodes = self.db.list_story_nodes(campaign_id)
        target = next(
            (
                n
                for n in nodes
                if n["id"].lower() == hint
                or n["node_key"].lower() == hint
                or (len(hint) >= 4 and hint in n["title"].lower())
            ),
            None,
        )
        if target and target["status"] == "locked":
            return None, []
        if not target or target["status"] == "resolved":
            return target, []

        self.db.update_story_node(target["id"], {"status": "resolved"})
        facts = [f"✨ Étape clé résolue : {target['title']}."]

        for uf in target.get("unlock_flags") or []:
            if str(uf).strip():
                _, f_facts = self.set_flag(campaign_id, str(uf), source=f"node:{target['node_key']}")
                facts.extend(f_facts)

        # Débloquer les nœuds connectés sans prérequis manquants
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        by_key = {n["node_key"]: n for n in self.db.list_story_nodes(campaign_id)}
        for conn_k in target.get("connected_nodes") or []:
            nxt = by_key.get(conn_k)
            if nxt and nxt["status"] == "locked":
                req = [r.strip() for r in (nxt.get("required_flags") or []) if str(r).strip()]
                if all(r in flags for r in req):
                    self.db.update_story_node(nxt["id"], {"status": "available"})
                    facts.append(f"🧭 Nouvelle scène accessible : {nxt['title']}.")
                    if nxt["location_id"]:
                        loc = self.db.get_location(nxt["location_id"])
                        if loc and not loc["discovered"]:
                            self.db.upsert_location(campaign_id, {**loc, "discovered": True})

        facts.extend(self.sync_graph(campaign_id))
        return self.db.get_story_node(target["id"]), facts

    def crack_npc_secret(self, campaign_id: str, npc_hint: str) -> tuple[dict[str, Any] | None, list[str]]:
        hint = (npc_hint or "").strip().lower()
        if not hint:
            return None, []
        npcs = self.db.list_npcs(campaign_id)
        target = next(
            (
                n
                for n in npcs
                if n["id"].lower() == hint
                or n["name"].lower() == hint
                or (len(hint) >= 3 and hint in n["name"].lower())
            ),
            None,
        )
        if not target or not target["is_alive"] or target.get("secret_revealed"):
            return target, []

        updated = self.db.update_npc(target["id"], {"secret_revealed": True, "met_by_party": True})
        # La fiche complète reste au MJ. Les joueurs entendent ce que le PNJ leur a confié.
        facts = [f"🗝️ Secret percé — {target['name']}."]
        flag_key = slugify_key(f"secret_{target['name']}")
        _, f_facts = self.set_flag(
            campaign_id,
            flag_key,
            label=f"Secret de {target['name']} percé",
            source=f"npc:{target['id']}",
        )
        facts.extend(f_facts)
        return updated, facts

    # ---------- Horloges de Menace (Blades in the Dark) ----------
    def advance_exposure(self, campaign_id: str, minutes: int) -> list[str]:
        """Les horloges d'exposition suivent les minutes dans la zone, pas le nombre de tours."""
        camp = self.db.get_campaign(campaign_id)
        meta = copy.deepcopy(camp.get("director_meta") or {})
        rule = meta.get("exposure_clock")
        if not rule:
            return []
        facts: list[str] = []
        if home(camp) not in rule["locations"]:
            # Dissipation de la cécité au bleu après 2 jours (2880 min) hors de la tour
            if self.db.has_story_flag(campaign_id, "party_sky_blind"):
                out_min = int(rule.get("outside_minutes", 0)) + max(0, int(minutes))
                rule["outside_minutes"] = out_min
                if out_min >= 2880:
                    self.db.remove_story_flag(campaign_id, "party_sky_blind")
                    rule["outside_minutes"] = 0
                    rule["elapsed"] = 0
                    facts.append("🌤️ Après deux jours hors de la Flèche, la cécité au bleu se dissipe entièrement.")
                meta["exposure_clock"] = rule
                self.db.update_campaign(campaign_id, {"director_meta": meta})
            return facts
        rule["outside_minutes"] = 0
        clock = self.db.get_threat_clock_by_key(campaign_id, rule["key"])
        if not clock or clock["status"] != "active":
            meta["exposure_clock"] = rule
            self.db.update_campaign(campaign_id, {"director_meta": meta})
            return []
        total = min(rule["minutes"], rule.get("elapsed", 0) + minutes)
        rule["elapsed"] = total
        due = total * clock["segments_max"] // rule["minutes"] - clock["segments_filled"]
        while due > 0:
            _, notes, events = self.tick_clock(campaign_id, clock["id"], min(4, due),
                                               reason=f"{total} min d’exposition", exposure=True)
            facts.extend(notes)
            meta["pending_events"] = (meta.get("pending_events", []) + events)[-4:]
            due -= 4
        meta["exposure_clock"] = rule
        self.db.update_campaign(campaign_id, {"director_meta": meta})
        return facts

    def tick_clock(
        self,
        campaign_id: str,
        clock_hint: str,
        delta: int = 1,
        reason: str = "",
        *, exposure: bool = False,
    ) -> tuple[dict[str, Any] | None, list[str], list[str]]:
        """Avance (ou recule) une horloge de menace et retourne `(clock, facts, director_events)`."""
        hint = (clock_hint or "").strip().lower()
        clocks = self.db.list_threat_clocks(campaign_id)
        target = next(
            (
                c
                for c in clocks
                if c["id"].lower() == hint
                or c["clock_key"].lower() == hint
                or (hint and hint in c["title"].lower())
            ),
            None,
        )
        if not target or target["status"] != "active":
            return target, [], []
        if "exposure" in target["advance_on"] and not exposure:
            return target, [], []

        d = max(-4, min(4, int(delta or 0)))
        if d == 0:
            return target, [], []

        old_val = int(target["segments_filled"])
        seg_max = int(target["segments_max"])
        new_val = max(0, min(seg_max, old_val + d))
        if new_val == old_val:
            return target, [], []

        patch: dict[str, Any] = {"segments_filled": new_val}
        facts: list[str] = []
        director_events: list[str] = []

        bar = format_clock_bar(new_val, seg_max)
        reason_suffix = f" ({reason})" if reason else ""
        if not target["hidden"]:
            facts.append(f"⏳ Horloge « {target['title']} » {bar}{reason_suffix}")
        elif d > 0:
            facts.append(f"🕯️ Une menace progresse en coulisses{reason_suffix}...")

        # Vérifier les paliers intermédiaires franchis
        if new_val > old_val:
            for ms in target.get("milestones") or []:
                if not isinstance(ms, dict):
                    continue
                at = int(ms.get("at", 0))
                ev = str(ms.get("event") or "").strip()
                if ev and old_val < at <= new_val and at < seg_max:
                    director_events.append(f"[HORLOGE {target['title']} {bar}] {ev}")
                    facts.append(f"⚠️ Signe avant-coureur ({target['title']}) : {ev}")

        # Déclenchement final quand l'horloge est pleine
        if new_val >= seg_max:
            patch["status"] = "triggered"
            patch["hidden"] = False  # Une menace déclenchée devient visible !
            trig_ev = (target.get("trigger_event") or f"{target['title']} atteint son paroxysme !").strip()
            director_events.append(f"[HORLOGE COMPLÈTE : {target['title']} !] {trig_ev}")
            facts.append(f"🚨 HORLOGE DÉCLENCHÉE — {target['title']} {bar} : {trig_ev}")

        updated = self.db.update_threat_clock(target["id"], patch)

        if new_val >= seg_max and (target.get("trigger_flag") or "").strip():
            _, f_facts = self.set_flag(
                campaign_id,
                target["trigger_flag"],
                label=f"{target['title']} déclenchée",
                source=f"clock:{target['clock_key']}",
            )
            facts.extend(f_facts)

        return updated, facts, director_events

    # ---------- Hooks automatiques par tour (anti-stagnation) ----------
    def _pick_active_clock_for_trigger(self, campaign_id: str, trigger: str) -> dict[str, Any] | None:
        clocks = [c for c in self.db.list_threat_clocks(campaign_id)
                  if c["status"] == "active" and "exposure" not in c["advance_on"]
                  and (trigger in ("time_advance", "combat_round") or not self.asleep(campaign_id, c))]
        for c in clocks:
            if trigger in (c.get("advance_on") or []):
                return c
        if trigger == "stagnation" and clocks:
            return clocks[0]
        return None

    def asleep(self, campaign_id: str, clock: dict[str, Any]) -> bool:
        """La menace vit dans un endroit dangereux et le groupe est ailleurs, au calme : bavarder en ville ne la réveille pas."""
        places = {l["id"]: int(l.get("danger_level") or 1) for l in self.db.list_locations(campaign_id)}
        if places.get(home(self.db.get_campaign(campaign_id) or {}), 1) > 1:
            return False
        own = {clock.get("trigger_flag")} - {"", None}
        homes = {n["location_id"] for n in self.db.list_story_nodes(campaign_id) if own & {
            *(n.get("required_flags") or []), *(n.get("unlock_flags") or []),
            *(c.get("flag") for c in n.get("clues") or [] if isinstance(c, dict))}} & set(places)
        return bool(homes) and all(places[h] >= 2 for h in homes)

    def process_turn_mechanics(
        self,
        campaign_id: str,
        rolls: list[dict[str, Any]],
        *,
        moved_location: bool = False,
        advanced_time: bool = False,
        time_clock_ticks: int = 0,
        combat_round_advanced: bool = False,
    ) -> tuple[list[str], list[str]]:
        """Applique les ticks d'horloge automatiques suite aux jets / déplacements / heures de jeu écoulées."""
        facts: list[str] = []
        director_events: list[str] = []

        # 1. Échec sur jet de dé (capé à +2 par tour pour garder un rythme juste)
        fail_delta = 0
        for r in rolls or []:
            if r.get("side") != "enemy" and r.get("success") is False:
                fail_delta += 2 if r.get("is_critical_failure") else 1
        if fail_delta > 0:
            fail_delta = min(2, fail_delta)
            clk = self._pick_active_clock_for_trigger(campaign_id, "failed_roll")
            if clk:
                _, c_facts, c_ev = self.tick_clock(
                    campaign_id,
                    clk["id"],
                    delta=fail_delta,
                    reason="échec critique" if fail_delta >= 2 else "échec d'action",
                )
                facts.extend(c_facts)
                director_events.extend(c_ev)

        # 2. Temps fictionnel écoulé (1 segment par heure cumulée en jeu, capé à +3 d'un coup pour garder les paliers)
        eff_time_ticks = max(int(time_clock_ticks or 0), 1 if advanced_time else 0)
        if eff_time_ticks > 0:
            clk = self._pick_active_clock_for_trigger(campaign_id, "time_advance")
            if clk:
                delta_t = min(3, eff_time_ticks)
                _, c_facts, c_ev = self.tick_clock(
                    campaign_id,
                    clk["id"],
                    delta=delta_t,
                    reason=f"+{eff_time_ticks} h en jeu" if eff_time_ticks > 1 else "le temps passe",
                )
                facts.extend(c_facts)
                director_events.extend(c_ev)
        elif moved_location:
            clk = self._pick_active_clock_for_trigger(campaign_id, "travel")
            if clk:
                _, c_facts, c_ev = self.tick_clock(campaign_id, clk["id"], delta=1, reason="déplacement")
                facts.extend(c_facts)
                director_events.extend(c_ev)

        # 3. Round de combat
        if combat_round_advanced:
            clk = self._pick_active_clock_for_trigger(campaign_id, "combat_round")
            if clk:
                _, c_facts, c_ev = self.tick_clock(campaign_id, clk["id"], delta=1, reason="vacarme du combat")
                facts.extend(c_facts)
                director_events.extend(c_ev)

        facts.extend(self.sync_graph(campaign_id))
        return facts, director_events

    def apply_director_intents(
        self,
        campaign_id: str,
        plan: dict[str, Any],
    ) -> tuple[list[str], list[str], bool]:
        """Applique les directives `[STATE]` liées au Directeur d'Histoire.

        Retourne `(facts, director_events, made_story_progress)`.
        """
        facts: list[str] = []
        director_events: list[str] = []
        progress = False

        # 1. Indices découverts
        for clue_ref in plan.get("clues_found") or []:
            ref_str = clue_ref.get("id", "") if isinstance(clue_ref, dict) else str(clue_ref or "")
            clue_obj, c_facts = self.discover_clue(campaign_id, ref_str)
            if clue_obj:
                progress = True
                facts.extend(c_facts)

        # 2. Secrets PNJ percés
        for npc_ref in plan.get("secrets_cracked") or []:
            ref_str = npc_ref.get("name", "") if isinstance(npc_ref, dict) else str(npc_ref or "")
            npc_obj, s_facts = self.crack_npc_secret(campaign_id, ref_str)
            if npc_obj and s_facts:
                progress = True
                facts.extend(s_facts)

        # 3. Flags d'état posés
        nodes = self.db.list_story_nodes(campaign_id)
        reserved = {flag for node in nodes for flag in node.get("unlock_flags", [])}
        expected = {flag for node in nodes for flag in [
            *(node.get("required_flags") or []),
            *(c.get("flag") for c in node.get("clues") or [] if isinstance(c, dict))]}
        for fl in plan.get("flags_set") or []:
            if isinstance(fl, dict):
                fkey = str(fl.get("key") or fl.get("flag") or "")
                flabel = str(fl.get("label") or "")
            else:
                fkey = str(fl or "")
                flabel = ""
            if fkey.strip() and slugify_key(fkey) not in reserved:
                is_new, f_facts = self.set_flag(campaign_id, fkey, label=flabel, source="gm_state")
                # Un fait inventé par le modèle est gardé sans être annoncé aux joueurs comme une découverte.
                if is_new:
                    progress = True
                    if slugify_key(fkey) in expected:
                        facts.extend(f_facts)

        # 4. Nœuds résolus
        for nref in plan.get("nodes_resolved") or []:
            ref_str = nref.get("key", "") if isinstance(nref, dict) else str(nref or "")
            node_obj, n_facts = self.resolve_node(campaign_id, ref_str)
            if node_obj and n_facts:
                progress = True
                facts.extend(n_facts)
                if node_obj.get("node_type") == "climax":
                    facts.extend(self._complete_main_quest(campaign_id))

        # 5. Ticks explicites d'horloges : un cran, et seulement si aucune menace n'a bougé depuis trois tours.
        #    Sinon le modèle déclenche la catastrophe en quelques répliques.
        meta = (self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}
        calm = (int(meta.get("quiet_turns", 0)) >= 3
                and self._clock_total(campaign_id) == int(meta.get("clock_total", self._clock_total(campaign_id))))
        for ct in plan.get("clocks_tick") or []:
            if not isinstance(ct, dict):
                continue
            cref = str(ct.get("clock") or ct.get("key") or ct.get("id") or "")
            try:
                delta = int(ct.get("delta", 1))
            except (TypeError, ValueError):
                delta = 1
            reason = str(ct.get("reason") or "")
            if cref and delta > 0:
                if not calm:
                    break
                aimed = next((c for c in self.db.list_threat_clocks(campaign_id) if cref.casefold() in (c["id"].casefold(), c["clock_key"].casefold())
                              or cref.casefold() in c["title"].casefold()), None)
                if aimed and self.asleep(campaign_id, aimed):
                    continue
                calm = False
                _, c_facts, c_ev = self.tick_clock(campaign_id, cref, delta=1, reason=reason)
                facts.extend(c_facts)
                director_events.extend(c_ev)

        facts.extend(self.sync_graph(campaign_id))
        return facts, director_events, progress

    def drop_unproven_claims(
        self,
        campaign_id: str,
        plan: dict[str, Any],
        player_text: str,
        *,
        had_failed_roll: bool = False,
    ) -> None:
        """Retire du `[STATE]` les fins de scénario que le tour ne justifie pas.

        Le modèle annonce volontiers la victoire sur une simple question. Le dénouement exige une vraie action,
        sur place, sans jet raté ; la quête principale ne se termine qu'avec lui.
        """
        nodes = self.db.list_story_nodes(campaign_id)
        finals = [n for n in nodes if n["node_type"] == "climax"]
        decisive = (not had_failed_roll and bool(affirmed_clauses(player_text))
                    and not _RE_RESTRAINT.search(player_text or ""))
        kept = []
        for ref in plan.get("nodes_resolved") or []:
            low = str((ref.get("key") if isinstance(ref, dict) else ref) or "").strip().lower()
            final = next((n for n in finals if low and (low in (n["id"].lower(), n["node_key"].lower())
                                                        or (len(low) >= 4 and low in n["title"].lower()))), None)
            if not final or (final["status"] == "active" and decisive):
                kept.append(ref)
        if "nodes_resolved" in plan:
            plan["nodes_resolved"] = kept

        main = self._main_quest(campaign_id)
        unfinished = any(n["status"] != "resolved" for n in finals)
        for update in plan.get("quest_updates") or []:
            if not isinstance(update, dict) or "status" not in update:
                continue
            title = str(update.get("title") or "").lower()
            if (update["status"] not in ("active", "completed", "failed")
                    or (unfinished and main and title == main["title"].lower())):
                update.pop("status")

    def _finish_explored_scenes(self, campaign_id: str) -> list[str]:
        """Une scène dont tous les indices sont trouvés ouvre le chemin du dénouement qu'elle garde.

        Sans cela, un groupe qui négocie au lieu de combattre reste bloqué devant une porte close.
        """
        facts: list[str] = []
        nodes = self.db.list_story_nodes(campaign_id)
        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        missing = {f for n in nodes if n["node_type"] == "climax" and n["status"] == "locked"
                   for f in n.get("required_flags") or []} - flags
        for n in nodes:
            clues = [c for c in n.get("clues") or [] if isinstance(c, dict)]
            if (n["node_type"] != "climax" and n["status"] in ("active", "available") and clues
                    and all(c.get("found") for c in clues) and missing & set(n.get("unlock_flags") or [])):
                facts.extend(self.resolve_node(campaign_id, n["id"])[1])
        return facts

    def _clock_total(self, campaign_id: str) -> int:
        return sum(int(c["segments_filled"]) for c in self.db.list_threat_clocks(campaign_id))

    def finalize_turn(
        self,
        campaign_id: str,
        *,
        made_progress: bool,
        in_combat: bool,
        new_events: list[str] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Détecte la stagnation en fin de tour et mémorise les événements en attente pour le tour suivant."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return [], []
        meta = copy.deepcopy(camp.get("director_meta") or {})
        meta["total_turns"] = int(meta.get("total_turns", 0)) + 1

        facts: list[str] = []
        queued = list(new_events or [])

        # Une menace qui vient d'avancer fait déjà bouger l'histoire : on ne la pousse pas une seconde fois.
        known = int(meta.get("clock_total", self._clock_total(campaign_id)))
        moved = self._clock_total(campaign_id) != known
        if made_progress or in_combat or moved:
            meta["turns_without_progress"] = 0
        else:
            stagnant = int(meta.get("turns_without_progress", 0)) + 1
            if stagnant >= 3:
                meta["turns_without_progress"] = 0
                clk = self._pick_active_clock_for_trigger(campaign_id, "stagnation")
                if clk:
                    _, c_facts, c_ev = self.tick_clock(
                        campaign_id, clk["id"], delta=1, reason="le temps file"
                    )
                    facts.extend(c_facts)
                    queued.extend(c_ev)
            else:
                meta["turns_without_progress"] = stagnant

        if not in_combat:
            facts.extend(self._finish_explored_scenes(campaign_id))
            end_facts, end_events = self.close_settled_finale(campaign_id)
            facts.extend(end_facts)
            queued.extend(end_events)
        total = self._clock_total(campaign_id)
        meta["quiet_turns"] = 0 if total != known else int(meta.get("quiet_turns", 0)) + 1
        meta["clock_total"] = total

        pending = list(meta.get("pending_events") or [])
        for ev in queued:
            if ev and ev not in pending:
                pending.append(ev)
        meta["pending_events"] = pending[-4:]
        self.db.update_campaign(campaign_id, {"director_meta": meta})
        return facts, queued

    def consume_pending_events(self, campaign_id: str) -> list[str]:
        """Récupère et vide les événements d'horloge en attente pour les injecter dans le prompt du tour."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return []
        meta = copy.deepcopy(camp.get("director_meta") or {})
        pending = list(meta.get("pending_events") or [])
        if pending:
            meta["pending_events"] = []
            self.db.update_campaign(campaign_id, {"director_meta": meta})
        return pending

    # ---------- Vue structurée pour l'API / UI ----------
    def get_director_state(self, campaign_id: str) -> dict[str, Any]:
        nodes = self.db.list_story_nodes(campaign_id)
        clocks = self.db.list_threat_clocks(campaign_id)
        flags = self.db.list_story_flags(campaign_id)
        camp = self.db.get_campaign(campaign_id) or {}
        meta = camp.get("director_meta") or {}

        clues_found: list[dict[str, Any]] = []
        clues_total = 0
        for n in nodes:
            for c in n.get("clues") or []:
                if not isinstance(c, dict):
                    continue
                clues_total += 1
                if c.get("found"):
                    clues_found.append({**c, "node_key": n["node_key"], "node_title": n["title"]})

        resolved_count = sum(1 for n in nodes if n["status"] == "resolved")
        progress_pct = round((resolved_count / len(nodes)) * 100) if nodes else 0

        return {
            "enabled": bool(nodes or clocks),
            "source_scenario": camp.get("source_scenario", ""),
            "nodes": nodes,
            "active_nodes": [n for n in nodes if n["status"] == "active"],
            "available_nodes": [n for n in nodes if n["status"] == "available"],
            "clocks": clocks,
            "flags": flags,
            "clues_found": clues_found,
            "clues_total": clues_total,
            "progress_pct": progress_pct,
            "meta": meta,
        }

    # ---------- Bloc compact pour le prompt du MJ IA ----------
    def format_prompt_block(
        self,
        snapshot: dict[str, Any],
        immediate_events: list[str] | None = None,
        earned: bool = True,
    ) -> str:
        """Construit un briefing Directeur d'Histoire ultra-compact pour Qwen 4 (zéro slop).

        `earned` : un jet vient de réussir. Sans cela, un indice gardé par un jet reste sans texte, sinon le MJ le raconte d'avance."""
        director = snapshot.get("director") or {}
        nodes = director.get("nodes") or []
        clocks = director.get("clocks") or []
        flags = director.get("flags") or []
        cur_loc = snapshot.get("current_location") or {}
        cur_loc_id = home(snapshot["campaign"]) or cur_loc.get("id", "")

        if not nodes and not clocks and not immediate_events:
            return ""

        lines: list[str] = ["DIRECTEUR D'HISTOIRE (CONFIDENTIEL MJ — GUIDE ANTI-SLOP) :"]

        # 1. Nœud actif de la scène courante (ou le 1er disponible)
        active = [n for n in nodes if n["status"] == "active"]
        if not active and cur_loc_id:
            active = [n for n in nodes if n["location_id"] == cur_loc_id and n["status"] == "available"]
        if not active:
            active = [n for n in nodes if n["status"] == "available"][:1]

        for n in active[:2]:
            lines.append(f"- NŒUD ACTIF [{n['node_key']}] {n['title']} : {n['summary']}")
            if n.get("gm_notes"):
                lines.append(f"  Note MJ : {n['gm_notes']}")
            unfound = [c for c in (n.get("clues") or []) if isinstance(c, dict) and not c.get("found")]
            if unfound:
                clue_strs = []
                for c in unfound[:4]:
                    dc_info = f" ({c.get('skill', 'Investigation')} DD {c['dc']})" if c.get("dc") else ""
                    clue_strs.append(f"[{c.get('id', '?')}] " + (str(c.get("text", "")) if earned or not c.get("dc")
                                                                     else "à trouver par les héros, n'en montre rien") + dc_info)
                lines.append("  Indices à découvrir ici : " + " ; ".join(clue_strs))
            enc = n.get("encounter") or {}
            if (isinstance(enc, dict) and enc.get("enemies") and n.get("location_id") == cur_loc_id
                    and n["node_key"] not in (snapshot["campaign"].get("director_meta") or {}).get("encounters_won", [])
                    and not (snapshot.get("combat") or {}).get("active")):
                npcs_by_name = {
                    str(npc.get("name") or "").strip().lower(): npc
                    for npc in (snapshot.get("npcs") or [])
                    if isinstance(npc, dict)
                }
                en_specs = []
                for e in enc["enemies"]:
                    if isinstance(e, str):
                        matched = npcs_by_name.get(e.strip().lower()) or {}
                        en_specs.append(
                            f"{matched.get('name', e.strip() or 'Ennemi')}:{matched.get('hp_max', 14)}:{matched.get('ac', 12)}:{matched.get('attack_bonus', 3)}:{matched.get('damage_dice', '1d6+1')}"
                        )
                    elif isinstance(e, dict):
                        en_specs.append(
                            f"{e.get('name', 'Ennemi')}:{e.get('hp_max', 14)}:{e.get('ac', 12)}:{e.get('attack_bonus', 3)}:{e.get('damage_dice', '1d6+1')}"
                        )
                if en_specs:
                    lines.append(
                        f"  Rencontre prête si combat : [COMBAT_START: reason={enc.get('reason', n['title'])} | enemies={','.join(en_specs)}]"
                    )

        # 2. Pistes disponibles ailleurs
        other_avail = [n for n in nodes if n["status"] == "available" and n not in active][:4]
        if other_avail:
            lines.append(
                "- Pistes ouvertes : " + " | ".join(f"[{n['node_key']}] {n['title']}" for n in other_avail)
            )

        # 3. Horloges de Menace actives
        active_clocks = [c for c in clocks if c["status"] == "active"]
        if active_clocks:
            clk_strs = []
            for c in active_clocks[:4]:
                bar = format_clock_bar(c["segments_filled"], c["segments_max"])
                next_hint = c.get("trigger_event", "")
                for ms in c.get("milestones") or []:
                    if isinstance(ms, dict) and int(ms.get("at", 0)) > int(c["segments_filled"]):
                        next_hint = ms.get("event", next_hint)
                        break
                clk_strs.append(f"[{c['clock_key']}] {c['title']} {bar} → {next_hint[:90]}")
            lines.append("- HORLOGES DE MENACE : " + " ; ".join(clk_strs))

        # 4. Flags déjà acquis
        if flags:
            lines.append("- Faits acquis (flags) : " + ", ".join(f["flag_key"] for f in flags[-10:]))

        # 5. Événements obligatoires déclenchés par les horloges sur CE tour !
        events = list(immediate_events or [])
        if events:
            lines.append(
                "- ⚠️ ÉVÉNEMENT OBLIGATOIRE À NARRER MAINTENANT : " + " | ".join(events)
            )

        return "\n".join(lines)

    def build_hint_leads(self, snapshot: dict[str, Any]) -> list[str]:
        """Extrait des pistes concrètes sans spoiler le secret final pour le bouton Indice MJ."""
        director = snapshot.get("director") or {}
        nodes = director.get("nodes") or []
        cur_loc = snapshot.get("current_location") or {}
        cur_loc_id = cur_loc.get("id", "")
        loc_map = {l["id"]: l["name"] for l in (snapshot.get("locations") or [])}
        leads: list[str] = []

        # 1. Indices non découverts dans le lieu actuel / nœud actif
        for n in nodes:
            if n.get("status") not in ("active", "available"):
                continue
            loc_name = loc_map.get(n.get("location_id", ""), "")
            here = n.get("location_id") == cur_loc_id
            for c in n.get("clues") or []:
                if isinstance(c, dict) and not c.get("found"):
                    skill = c.get("skill") or "Investigation"
                    where = "ici même" if here else (f"à {loc_name}" if loc_name else f"scène « {n['title']} »")
                    leads.append(f"Piste ({where}, {skill}) : {n.get('summary') or n['title']}")
                    break

        # 2. PNJ présents ayant encore une condition de craquage non remplie
        for npc in snapshot.get("present_npcs") or []:
            if not npc.get("secret_revealed") and npc.get("crack_condition"):
                leads.append(
                    f"Approche avec {npc['name']} ({npc.get('title', npc['role'])}) : {npc['crack_condition']} (ce qu'il cherche : {npc.get('motivations', '')})"
                )

        # 3. PNJ importants dans d'autres lieux découverts non encore rencontrés
        for npc in snapshot.get("npcs") or []:
            if npc.get("is_alive") and not npc.get("met_by_party") and npc.get("location_id") != cur_loc_id:
                lname = loc_map.get(npc.get("location_id", ""), "")
                loc_obj = next((l for l in (snapshot.get("locations") or []) if l["id"] == npc.get("location_id")), None)
                if loc_obj and loc_obj.get("discovered") and lname:
                    leads.append(f"Aller rencontrer {npc['name']} ({npc.get('title', npc['role'])}) à : {lname}")

        # 4. Objectifs de quêtes actives
        for q in snapshot.get("quests") or []:
            if q.get("status") == "active":
                for obj in (q.get("objectives") or [])[:2]:
                    leads.append(f"Objectif de quête : {obj}")

        return leads[:5]

    # ---------- Mécaniques de parcours numéroté & vœu (La Flèche Aveugle au Ciel) ----------
    def track_numbered_room_move(self, campaign_id: str, location_id: str) -> list[str]:
        """Suit l'ordre numérique des salles de la Flèche pour faire croître ou éteindre l'étincelle."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return []
        meta = copy.deepcopy(camp.get("director_meta") or {})
        if meta.get("pack_id") != "la_fleche_aveugle_au_ciel":
            return []
        loc = self.db.get_location(location_id)
        if not loc:
            return []
        m = re.search(r"Salles?\s+(\d+)", loc.get("name", ""), re.IGNORECASE)
        spire = dict(meta.get("spire_state") or {"spark_active": False, "last_room_num": 0, "spark_power": 0, "wishes_limit": 2, "wishes_made": 0})
        facts: list[str] = []
        if not m:
            if spire.get("spark_active"):
                spire["spark_active"] = False
                spire["spark_power"] = 0
                spire["last_room_num"] = 0
                facts.append("✨ En quittant la tour, l'étincelle bleutée s'évanouit.")
        else:
            room_num = int(m.group(1))
            last_num = int(spire.get("last_room_num", 0))
            if room_num == 1:
                spire["spark_active"] = True
                spire["last_room_num"] = 1
                spire["spark_power"] = 1
                facts.append("✨ Une minuscule étincelle bleutée naît dans la Salle 1 et commence à orbiter autour de vous.")
            elif spire.get("spark_active"):
                if room_num > last_num:
                    spire["last_room_num"] = room_num
                    spire["spark_power"] = int(spire.get("spark_power", 1)) + 1
                    facts.append(f"✨ Parcours ascendant respecté (Salle {room_num}) : l'étincelle grandit (puissance {spire['spark_power']}).")
                elif room_num < last_num:
                    spire["spark_active"] = False
                    spire["spark_power"] = 0
                    spire["last_room_num"] = room_num
                    facts.append(f"💨 Séquence rompue (retour de Salle {last_num} vers Salle {room_num}) : l'étincelle s'éteint !")
        meta["spire_state"] = spire
        self.db.update_campaign(campaign_id, {"director_meta": meta})
        return facts

    # ---------- Synchronisation automatique Narration ↔ État SQLite (P1 #1 & BUG-5) ----------
    def reconcile_narration_with_state(
        self,
        campaign_id: str,
        player_text: str,
        narrated_text: str,
        *,
        had_failed_roll: bool = False,
        did_move: bool = False,
    ) -> tuple[list[str], bool]:
        """Compare la narration du tour à l'état SQLite pour valider automatiquement :
        - les déplacements narrés oubliés dans move_to_location,
        - les indices intermédiaires clairement révélés dans la narration,
        - les secrets PNJ explicitement avoués dans la narration,
        - les résolutions finales (climax) sans clic manuel et de façon 100 % idempotente."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return [], False
        cur_loc_id = camp.get("current_location_id", "")
        if not cur_loc_id:
            return [], False

        p_low = (player_text or "").lower()
        n_low = (narrated_text or "").lower()
        facts: list[str] = []
        made_progress = False

        stop_toks = {
            "dans", "avec", "pour", "sans", "plus", "mais", "comme", "cette", "votre", "vous",
            "nous", "elle", "sont", "fait", "faire", "dire", "rien", "tout", "tous", "entre",
            "sous", "vers", "avant", "après", "avoir", "être", "quand", "alors", "autre",
        }

        def _sig_tokens(s: str) -> set[str]:
            return {
                w for w in re.findall(r"[a-zàâçéèêëîïôûùüÿñæœ0-9]{5,}", (s or "").lower())
                if w not in stop_toks
            }

        # Noms et thèmes connus de tous : les retrouver dans le récit ne prouve aucune révélation.
        known = _sig_tokens(" ".join([
            camp.get("title") or "", camp.get("world_lore") or "",
            *(f"{q['title']} {q.get('description') or ''}" for q in self.db.list_quests(campaign_id)),
            *(f"{n['name']} {n.get('role') or ''}" for n in self.db.list_npcs(campaign_id)),
            *(l["name"] for l in self.db.list_locations(campaign_id)),
        ]))

        # Celui qui fouille et trouve n'a pas à entendre l'indice mot pour mot.
        searching = any(re.search(r"\b(?:fouill|cherch|explor|ouvr|examin|inspect|soul[èe]v|lis\b|lire)\w*", c, re.I)
                        for c in affirmed_clauses(player_text))

        def _reveals(secret: str, told: set[str], ratio: float) -> bool:
            toks = _sig_tokens(secret)
            own = toks - known
            return (len(toks) >= 3 and len(toks & told) >= max(3, int(len(toks) * ratio))
                    and (not own or len(own & told) * 2 >= len(own)))

        # 1. Déplacement narré oublié par [STATE] (hors combat actif)
        in_combat = bool((camp.get("combat") or {}).get("active"))
        moving = any(_RE_MOTION.search(c) for c in affirmed_clauses(player_text))
        arrivals = [s for s in re.split(r"(?<=[.!?…])\s+|\n", narrated_text or "")
                    if _RE_ARRIVAL.search(s) and not re.search(r"\b(?:ne|n['’]|sans|si|pourr\w+|faudr\w+)\b", s.lower())]
        if not did_move and not in_combat and moving and not re.search(r"\b(?:ne\s+pouvez\s+pas|bloqu[ée]|ferm[ée]|impossible\s+d['’]entrer)\b", n_low):
            cur_loc_obj = self.db.get_location(cur_loc_id)
            conn_ids = set((cur_loc_obj or {}).get("connections") or [])
            for cand_loc in self.db.list_locations(campaign_id):
                if cand_loc["id"] == cur_loc_id or (conn_ids and cand_loc["id"] not in conn_ids):
                    continue
                if self.is_sealed(campaign_id, cand_loc):
                    continue
                lname_low = cand_loc["name"].lower()
                ltoks = _sig_tokens(lname_low)
                asked_and_told = (lname_low in p_low or (ltoks and ltoks <= _sig_tokens(p_low))) and (
                    lname_low in n_low or (ltoks and len(ltoks & _sig_tokens(n_low)) >= max(1, len(ltoks) - 1))
                )
                # Un jet raté n'annule pas un passage que le récit montre franchi.
                asked = any(_RE_MOTION.search(c) and _names_room(c, cand_loc["name"]) for c in affirmed_clauses(player_text))
                if ((asked_and_told and (arrivals or not had_failed_roll)) or (asked and arrivals)
                        or any(_names_room(s, cand_loc["name"]) for s in arrivals)):
                    left_id = cur_loc_id
                    self.db.update_campaign(campaign_id, {"current_location_id": cand_loc["id"]})
                    self.db.upsert_location(campaign_id, {**cand_loc, "discovered": True})
                    cur_loc_id = cand_loc["id"]
                    facts.append(f"🗺️ Le groupe se rend à : {cand_loc['name']}.")
                    facts.extend(self.pass_scene(campaign_id, left_id, cand_loc["id"]))
                    facts.extend(self.track_numbered_room_move(campaign_id, cand_loc["id"]))
                    facts.extend(self.sync_graph(campaign_id))
                    made_progress = True
                    break

        if had_failed_roll:
            return facts, made_progress
        n_toks = _sig_tokens(n_low)

        # 2. Secrets PNJ présents clairement révélés dans la narration / le dialogue
        for npc in self.db.list_npcs(campaign_id):
            if not npc.get("is_alive") or npc.get("location_id") != cur_loc_id or npc.get("secret_revealed"):
                continue
            if _reveals(npc.get("secrets") or "", n_toks, 0.65):
                _, s_facts = self.crack_npc_secret(campaign_id, npc["id"])
                if s_facts:
                    facts.extend(s_facts)
                    made_progress = True

        flags = {f["flag_key"] for f in self.db.list_story_flags(campaign_id)}
        nodes = self.db.list_story_nodes(campaign_id)
        fresh = self.db.get_campaign(campaign_id) or camp
        meta, cur_loc_id = copy.deepcopy(fresh.get("director_meta") or {}), home(fresh)

        spire_tale = meta.get("pack_id") == "la_fleche_aveugle_au_ciel"

        for node in nodes:
            # L'autel de la Flèche exauce plusieurs vœux : il reste utilisable après le premier.
            reusable = (spire_tale and node["node_type"] == "climax" and node["status"] == "resolved"
                        and "ending_altar_destroyed" not in flags)
            if (node["status"] != "active" and not reusable) or node["location_id"] != cur_loc_id:
                continue
            req = [r.strip() for r in (node.get("required_flags") or []) if str(r).strip()]
            if not all(r in flags for r in req):
                continue

            # 3. Indices intermédiaires (hors climax) clairement énoncés dans la narration
            if node.get("node_type") != "climax":
                for clue in node.get("clues") or []:
                    if not isinstance(clue, dict) or clue.get("found"):
                        continue
                    if _reveals(clue.get("text") or "", n_toks, 0.4 if searching else 0.62):
                        _, c_facts = self.discover_clue(campaign_id, clue["id"])
                        if c_facts:
                            facts.extend(c_facts)
                            made_progress = True

            # 4. Résolution finale : le joueur l'a vraiment fait ET la narration en montre le résultat
            if node.get("node_type") == "climax":
                destroy_action = destruction_done(player_text, narrated_text)
                wish_action = wish_done(player_text, narrated_text)
                if (destroy_action or wish_action) and not spire_tale:
                    _, n_facts = self.resolve_node(campaign_id, node["id"])
                    facts.extend(n_facts)
                    facts.extend(self._complete_main_quest(campaign_id))
                    made_progress = True
                elif destroy_action:
                    _, n_facts = self.resolve_node(campaign_id, node["id"])
                    facts.extend(n_facts)
                    _, e_facts = self.set_flag(
                        campaign_id,
                        "ending_altar_destroyed",
                        label="Fin — Autel détruit, esprit du lac sauvé",
                        source="reconciler",
                    )
                    facts.extend(e_facts)
                    facts.extend(self._complete_main_quest(campaign_id))
                    made_progress = True
                elif wish_action:
                    spire = dict(meta.get("spire_state") or {"wishes_limit": 2, "wishes_made": 0})
                    spire["wishes_made"] = int(spire.get("wishes_made", 0)) + 1
                    limit = max(1, int(spire.get("wishes_limit", 2)))
                    meta["spire_state"] = spire
                    self.db.update_campaign(campaign_id, {"director_meta": meta})
                    _, w_facts = self.set_flag(
                        campaign_id,
                        "ending_wish_granted",
                        label=f"Fin — Vœu accompli ({spire['wishes_made']}/{limit})",
                        source="reconciler",
                    )
                    facts.extend(w_facts)
                    if spire["wishes_made"] >= limit:
                        _, l_facts = self.set_flag(
                            campaign_id,
                            "lake_spirit_dead",
                            label="L'esprit du lac et les ondines périssent",
                            source="reconciler",
                        )
                        facts.extend(l_facts)
                        facts.append(f"⚡ Seuil des vœux atteint ({spire['wishes_made']}/{limit}) : l'esprit du grand lac meurt et les eaux virent au gris stérile.")
                    _, n_facts = self.resolve_node(campaign_id, node["id"])
                    facts.extend(n_facts)
                    facts.extend(self._complete_main_quest(campaign_id))
                    made_progress = True

        return facts, made_progress

    def _main_quest(self, campaign_id: str) -> dict[str, Any] | None:
        """La quête du scénario : la première écrite, jamais une quête improvisée en cours de partie."""
        return next((q for q in self.db.list_quests(campaign_id) if q.get("giver_npc_id") != "mj_improvise"), None)

    def _complete_main_quest(self, campaign_id: str) -> list[str]:
        """Termine la quête principale (idempotent). Les quêtes secondaires en cours le restent."""
        quest = self._main_quest(campaign_id)
        if not quest or quest.get("status") != "active":
            return []
        self.db.upsert_quest(campaign_id, {**quest, "status": "completed"})
        return [f"🏆 Quête accomplie : {quest['title']}."]
