"""Moteur de Monde déterministe (World Engine façon Voyage.io).

Toute la mécanique (PV, CA, jets D20, initiative, tours de combat, inventaire,
or, relations PNJ, déplacements, quêtes) est exécutée de manière impartiale ici.
Le LLM propose des intentions structurées, jamais des résultats truqués.
"""
from __future__ import annotations

import copy
import random
import re
from typing import Any, Callable

from . import atlas, battle_map, belongings, consequences, encounters, ending, guide, hero_art, spellcraft, srd, talking, tv, visible
from .config import VOICE_SPEAKERS, settings
from .database import Database, new_id
from .dice import (
    DICE_RE,
    SKILL_TO_STAT,
    STAT_NAMES,
    proficiency_bonus,
    roll_d20_check,
    roll_expression,
    stat_modifier,
)
from .story_director import StoryDirector
from .voice_bank import detect_universe_slug, voice_bank


def minutes_to_time_of_day(minutes_in_day: int) -> str:
    m = int(minutes_in_day) % 1440
    hour = m // 60
    if 5 <= hour < 8:
        return "Aube"
    if 8 <= hour < 12:
        return "Matin"
    if 12 <= hour < 14:
        return "Midi"
    if 14 <= hour < 18:
        return "Après-midi"
    if 18 <= hour < 21:
        return "Crépuscule"
    return "Nuit"


def format_world_clock(minutes_in_day: int) -> str:
    m = int(minutes_in_day) % 1440
    return f"{m // 60:02d}h{m % 60:02d}"


def format_duration_fr(minutes: int) -> str:
    m = max(0, int(minutes))
    if m < 60:
        return f"{m} min"
    h, rem = divmod(m, 60)
    return f"{h}h{rem:02d}" if rem else f"{h} h"


def _to_int(value: Any, default: int = 0) -> int:
    """Le modèle écrit parfois « élevé » ou « 12 PV » là où un nombre est attendu."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    found = re.search(r"-?\d+", str(value or ""))
    return int(found.group(0)) if found else default


# Quêtes inventées en cours de partie : elles ne se terminent pas avec le scénario.
IMPROVISED_QUEST = "mj_improvise"
# Le modèle peut récompenser, pas enrichir : au-delà, c'est au MJ humain de le décider.
MAX_GOLD_GAIN = 100

AVATAR_PALETTE = [
    "#d4a853",
    "#c96b5a",
    "#6da38c",
    "#7b9acc",
    "#a87bc7",
    "#d48a53",
    "#5ba8a0",
    "#c77b9a",
]


def relation_label(score: int) -> str:
    if score <= -60:
        return "Ennemi juré"
    if score <= -25:
        return "Hostile"
    if score <= -8:
        return "Méfiant"
    if score < 12:
        return "Neutre"
    if score < 35:
        return "Favorable"
    if score < 65:
        return "Allié"
    return "Dévoué"


_FEARLESS = re.compile(r"mort-vivant|squelette|zombie|golem|automate|robot|drone|spectr|démon|fanatique|élémentaire", re.I)
_BRAVE = re.compile(r"brute|garde|soldat|guerri|chevalier|orque|colér|cruel|vétéran|géant|commandant", re.I)
_CRAVEN = re.compile(r"gobelin|voleur|lâche|craintif|nerveu|bandit|pillard|kobold|sournois", re.I)
_LEADER = re.compile(r"\b(?:chef|cheffe|capitaine|commandant|seigneur|roi|reine|chaman|meneur|meneuse|patron|baron|sergent|"
                     r"maître|matriarche)\b", re.I)


class WorldEngine:
    """Exécute les règles D20, combats et mutations d'état sur SQLite."""

    def __init__(self, db: Database, rng: random.Random | None = None) -> None:
        self.db = db
        self.rng = rng or random.Random()
        self.director = StoryDirector(db)
        # Le serveur sait quels téléphones sont là. Sans serveur, tout le monde est présent.
        self.is_away: Callable[[str, dict[str, Any]], bool] = lambda campaign_id, hero: False

    # ---------- État complet ----------
    def get_snapshot(self, campaign_id: str) -> dict[str, Any]:
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"Campagne introuvable: {campaign_id}")
        locations = self.db.list_locations(campaign_id)
        everyone = [{**p, "magic": srd.view(p), "ac_now": srd.armor_class(p)}
                    for p in self.db.list_players(campaign_id, everyone=True)]
        playing = {p["id"] for p in self.db.list_players(campaign_id)}
        players = [p for p in everyone if p["id"] in playing]
        npcs = self.db.list_npcs(campaign_id)
        quests = self.db.list_quests(campaign_id)
        messages = self.db.list_messages(campaign_id, limit=120)
        director = self.director.get_director_state(campaign_id)

        camp["world_minutes"] = int(camp.get("world_minutes", 1110))
        camp["time_formatted"] = format_world_clock(camp["world_minutes"])

        flags = {fl["flag_key"] for fl in director["flags"]}
        for n in npcs:
            n["relation_label"] = relation_label(int(n.get("relation", 0)))
            n["title"] = visible.title(n, flags)

        loc_map = {l["id"]: l for l in locations}
        current_loc = loc_map.get(camp["current_location_id"]) or (locations[0] if locations else None)
        present_npcs = [
            n for n in npcs if current_loc and n["location_id"] == current_loc["id"] and n["is_alive"]
        ]

        genre = f"{camp.get('genre', '')} {camp.get('title', '')}"
        faces = {p["id"]: hero_art.dress(p, genre)["image"] for p in everyone}
        combat = camp.get("combat") or {}
        if combat.get("active") and combat.get("combatants"):
            if self._ensure_map(camp, combat):
                self.db.update_campaign(campaign_id, {"combat": combat})
            camp["combat"] = combat = copy.deepcopy(combat)
            fighter = self.current_fighter(campaign_id)
            me = next((c for c in combat["combatants"] if fighter and c["id"] == fighter["id"]), None)
            left = self._steps_left(combat, me) if me else 0
            combat["map"]["steps_left"] = left
            combat["map"]["image"] = tv.battle_ground((current_loc or {}).get("name", ""), combat["map"]["theme"], genre)
            combat["map"]["bystanders"] = self._bystanders(combat, present_npcs)
            for c in combat["combatants"]:
                if c["kind"] == "player":
                    c["absent"] = self.is_away(campaign_id, self.db.get_player(c["id"]) or {})
                c["image"] = faces[c["id"]] if c["id"] in faces else tv.face_url("jetons", c["name"], genre)
            combat["map"]["reach"] = [list(cell) for cell, path in battle_map.explore(combat, me, left).items()
                                      if path] if me else []

        snapshot = {
            "campaign": camp,
            "current_location": current_loc,
            "locations": locations,
            "players": players,
            "idle_players": [p for p in everyone if p["id"] not in playing],
            "started": bool((camp.get("director_meta") or {}).get("started") or any(m["role"] == "player" for m in messages)),
            "npcs": npcs,
            "present_npcs": present_npcs,
            "quests": quests,
            "combat": camp.get("combat") or {"active": False},
            "director": director,
            "messages": messages,
            "undo_label": self.db.undo_label(campaign_id),
            "ending": ending.public(camp),
        }
        snapshot["atlas"] = atlas.public(self, snapshot)
        snapshot["guide"] = guide.public(self, snapshot)
        snapshot["encounters"] = encounters.public(snapshot, self.db)
        snapshot["talk_to"] = talking.public(snapshot)
        return snapshot

    @staticmethod
    def redact_snapshot_for_player(snapshot: dict[str, Any]) -> dict[str, Any]:
        """Purge tous les secrets MJ, horloges cachées et indices non trouvés pour un client joueur (?mode=player)."""
        out = copy.deepcopy(snapshot)
        here = out.get("current_location") or {}
        if isinstance(out.get("campaign"), dict):
            out["campaign"]["gm_secret_plot"] = ""
            out["campaign"]["director_meta"] = {}
        titles = {n["id"]: n.get("title", "") for n in out.get("npcs") or []}
        for owner in (out, out.get("campaign") or {}):
            (owner.get("combat") or {}).pop("encounter_key", None)
            for c in (owner.get("combat") or {}).get("combatants") or []:
                if c["kind"] == "enemy":
                    c["role"] = titles.get(c["id"], visible.title({"role": c.get("role", "")}))
        # Un lieu dont personne n'a parlé n'existe pas encore pour le joueur, et il ne sait rien de celui où il n'est jamais allé.
        seen = {p["id"]: p["state"] for p in (out.get("atlas") or {}).get("places") or []}
        out["locations"] = [
            l if seen.get(l["id"]) != "known" else {**l, "description": "", "atmosphere": "", "connections": []}
            for l in (out.get("locations") or []) if l["id"] in seen or l["id"] == here.get("id")
        ]
        for l in [*out["locations"], *([here] if here else [])]:
            l["connections"] = [i for i in l.get("connections") or [] if i in seen]
        out["npcs"] = [
            n for n in (out.get("npcs") or [])
            if n.get("met_by_party") or (n.get("location_id") == here.get("id") and not visible.unnoticed(n))
        ]
        out["present_npcs"] = [n for n in out.get("present_npcs") or [] if not visible.unnoticed(n)]

        def _clean_npc(n: dict[str, Any]) -> dict[str, Any]:
            n["role"] = n.get("title", n.get("role", ""))
            n["role_reveal"] = n["public_role"] = ""
            n["personality"] = ""
            n["crack_condition"] = ""
            n["knows"] = ""
            n["motivations"] = ""
            n["voice_ref_audio"] = ""
            n["inventory"], n["gold"] = [], 0
            n["secrets"] = ""
            return n

        out["npcs"] = [_clean_npc(n) for n in (out.get("npcs") or [])]
        out["present_npcs"] = [_clean_npc(n) for n in (out.get("present_npcs") or [])]

        director = out.get("director")
        if isinstance(director, dict):
            director["meta"] = {}
            director["clocks"] = [
                {**c, "trigger_event": c["trigger_event"] if c.get("status") == "triggered" else "", "milestones": []}
                for c in (director.get("clocks") or [])
                if not c.get("hidden") or c.get("status") == "triggered"
            ]
            clean_nodes = []
            for n in director.get("nodes") or []:
                if n.get("status") == "locked":
                    continue
                clean_nodes.append(
                    {
                        **n,
                        # Le nom d'une étape à venir raconte déjà ce qui va s'y passer.
                        "title": n["title"] if n.get("status") == "resolved" else "Étape en cours",
                        "summary": "",
                        "gm_notes": "",
                        "encounter": {},
                        "required_flags": [],
                        "unlock_flags": [],
                        "connected_nodes": [],
                        "clues": [c for c in (n.get("clues") or []) if isinstance(c, dict) and c.get("found")],
                    }
                )
            director["nodes"] = clean_nodes
            director["active_nodes"] = [n for n in clean_nodes if n.get("status") == "active"]
            director["available_nodes"] = [n for n in clean_nodes if n.get("status") == "available"]
        return out

    # ---------- Choix de voix unique pour nouveaux PNJ ----------
    def pick_voice_for_npc(self, campaign_id: str, hint: str = "") -> tuple[str, str, str]:
        """Choisit à la volée une voix FR verrouillée adaptée à l'univers, l'espèce, l'accent et l'archétype physique."""
        npcs = self.db.list_npcs(campaign_id)
        camp = self.db.get_campaign(campaign_id) or {}
        universe = detect_universe_slug(f"{camp.get('genre', '')} {camp.get('tone', '')} {camp.get('title', '')}")
        if settings.get("tts_engine", "qwen3_bank") == "qwen3_bank" and voice_bank.has_ready_bank():
            used = {voice_bank.resolve_voice_id(n.get("voice_speaker", "")) for n in npcs if n.get("voice_speaker")}
            chosen = voice_bank.pick_voice_for_hint(hint, exclude_ids=used, universe=universe, locked_only=True)
            entry = voice_bank.get(chosen) or {}
            fx = entry.get("default_fx", "none")
            style = entry.get("physical_archetype") or entry.get("archetype") or f"Voix française verrouillée : {hint or 'personnage'}"
            return chosen, style, fx

        usage: dict[str, int] = {v["id"]: 0 for v in VOICE_SPEAKERS}
        # Réserver légèrement Ryan au narrateur
        usage["Ryan"] = 2
        for n in npcs:
            sp = n.get("voice_speaker", "")
            if sp in usage:
                usage[sp] += 1

        low = (hint or "").lower()
        want_f = any(w in low for w in ("femme", "reine", "dame", "elfe", "fille", "prêtresse", "sorcière", "voleuse", "fée", "marchande", "herboriste"))
        want_m = any(w in low for w in ("homme", "roi", "nain", "forgeron", "garde", "aubergiste", "vieux", "guerrier", "capitaine", "gobelin", "orque", "bandit"))

        candidates = list(VOICE_SPEAKERS)
        if want_f and not want_m:
            candidates = [v for v in VOICE_SPEAKERS if v["gender"] == "F"]
        elif want_m and not want_f:
            candidates = [v for v in VOICE_SPEAKERS if v["gender"] == "M"]

        candidates.sort(key=lambda v: usage.get(v["id"], 0))
        chosen = candidates[0]["id"]

        fx = "none"
        if any(w in low for w in ("gobelin", "lutin", "imp", "kobold")):
            fx = "goblin"
        elif any(w in low for w in ("dragon", "démon", "monstre", "troll", "ogre", "golem")):
            fx = "monster"
        elif any(w in low for w in ("nain", "géant", "colosse", "forgeron")):
            fx = "deep"
        elif any(w in low for w in ("spectre", "fantôme", "esprit", "dieu", "oracle", "ombre")):
            fx = "ethereal"
        elif any(w in low for w in ("androïde", "robot", "ia", "radio", "pilote", "cyborg")):
            fx = "radio"

        style = f"Voix expressive et naturelle en français correspondant au rôle : {hint or 'personnage de jeu de rôle'}."
        return chosen, style, fx

    # ---------- Jets de compétences ----------
    def execute_skill_check(
        self,
        campaign_id: str,
        player_id: str | None,
        stat: str = "DEX",
        skill: str = "",
        dc: int = 12,
        mode: str = "normal",
        reason: str = "",
    ) -> tuple[dict[str, Any], str]:
        player = self.db.get_player(player_id) if player_id else None
        if not player:
            players = self.db.list_players(campaign_id)
            player = players[0] if players else None

        skill_clean = (skill or "").strip()
        stat_key = (stat or "").upper().strip()
        if stat_key not in STAT_NAMES:
            stat_key = SKILL_TO_STAT.get(skill_clean.lower(), "DEX")

        score = 10
        level = 1
        proficient = False
        pname = "Aventurier"
        if player:
            pname = player["name"]
            score = int((player.get("stats") or {}).get(stat_key, 10))
            level = int(player.get("level", 1))
            prof_list = [s.lower() for s in (player.get("proficient_skills") or [])]
            proficient = skill_clean.lower() in prof_list if skill_clean else False

        dc_clamped = max(5, min(25, int(dc or 12)))
        mode_safe = mode if mode in ("normal", "advantage", "disadvantage") else "normal"
        label = f"{pname} — {skill_clean or STAT_NAMES.get(stat_key, stat_key)}"
        if reason:
            label = f"{label} ({reason})"

        told: list[str] = []
        if player:
            res, told = spellcraft.check(self, player, stat_key, skill_clean, proficient, dc_clamped, mode_safe, label)
        else:
            res = roll_d20_check(score, proficient, level, dc_clamped, mode_safe, label, rng=self.rng)  # type: ignore[arg-type]
        roll_dict = res.to_dict()
        roll_dict["player_id"] = player["id"] if player else ""
        roll_dict["player_name"] = pname
        roll_dict["stat"] = stat_key
        roll_dict["skill"] = skill_clean

        verdict = "RÉUSSITE CRITIQUE !" if res.is_critical_success else (
            "ÉCHEC CRITIQUE !" if res.is_critical_failure else (
                "RÉUSSITE" if res.success else "ÉCHEC"
            )
        )
        summary = (
            f"Jet de {skill_clean or stat_key} pour {pname} : "
            f"d20({res.kept[0]}) {'+' if res.modifier >= 0 else ''}{res.modifier} = {res.total} "
            f"contre DD {dc_clamped} → {verdict}."
        )
        return roll_dict, " ".join([summary, *told])

    # ---------- Gestion du combat ----------
    def _is_hero(self, campaign_id: str, name: Any) -> bool:
        """Un héros ne devient jamais un ennemi à son nom, même si le récit le dit."""
        low = " ".join(str(name or "").split()).casefold()
        return any(low in (p["name"].casefold(), p["name"].split()[0].casefold()) for p in self.db.list_players(campaign_id))

    def strike_hero(self, campaign_id: str, player: dict[str, Any], victim: dict[str, Any], weapon_name: str = "",
                    improvised: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        """Un héros en frappe un autre : vrai jet, vrais dégâts, sur la vraie fiche. À 0 PV, il est à terre, pas mort."""
        victim = self.db.get_player(victim["id"]) or victim
        if int(victim["hp"]) <= 0:
            return [], [f"✋ {victim['name']} est déjà à terre, inconscient : aucun coup n'est porté."]
        weapon = improvised or self._find_weapon(player, weapon_name)
        combat = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("combat") or {})
        rolls: list[dict[str, Any]] = []
        notes: list[str] = []
        if combat.get("active"):
            self.let_act(campaign_id, player["id"])
            combat = copy.deepcopy(self.db.get_campaign(campaign_id)["combat"])
            fighter = self.current_fighter(campaign_id)
            if fighter and fighter["id"] != player["id"]:
                return [], [f"⏳ Ce n'est pas encore son tour : c'est à {fighter['name']} d'agir."]
            self._sync_combat_player_hp(campaign_id, combat)
            pair = {c["id"]: c for c in combat["combatants"]}
            me, him = pair.get(player["id"]), pair.get(victim["id"])
            if me and him and me is not him and "x" in me and "x" in him:
                near, rolls, notes = self._close_in(campaign_id, combat, me, him, battle_map.weapon_range(weapon))
                if not near:
                    e_rolls, notes = self._end_turn(campaign_id, combat, notes)
                    return rolls + e_rolls, notes
        stat = int((player.get("stats") or {}).get((weapon.get("stat") or "FOR").upper(), 12))
        bonus = stat_modifier(stat) + proficiency_bonus(int(player.get("level", 1)))
        attack = roll_expression(f"1d20{bonus:+d}", label=f"Attaque ({weapon['name']}) — {player['name']} → {victim['name']}",
                                 dc=(armor := srd.armor_class(victim)), rng=self.rng)
        rolls.append(attack.to_dict())
        if attack.is_critical_failure or not attack.success:
            notes.append(f"🛡️ {player['name']} attaque {victim['name']} avec {weapon['name']} "
                         f"(jet {attack.total} vs CA {armor}) mais le coup est paré ou esquivé.")
        else:
            hurt = roll_expression(weapon.get("damage") or "1d6", label=f"Dégâts ({weapon['name']})", rng=self.rng)
            total = max(1, hurt.total * (2 if attack.is_critical_success else 1) + max(0, stat_modifier(stat)))
            rolls.append({**hurt.to_dict(), "total": total})
            total, left, soaked = spellcraft.soak(self, campaign_id, victim, total)
            conditions = [c for c in victim.get("conditions") or [] if c != "Inconscient"] + (["Inconscient"] if left == 0 else [])
            self.db.update_player(victim["id"], {"hp": left, "conditions": conditions})
            notes.append(f"⚔️ {'COUP CRITIQUE ! ' if attack.is_critical_success else ''}{player['name']} touche {victim['name']} avec "
                         f"{weapon['name']} (jet {attack.total} vs CA {armor}) et inflige {total} dégâts"
                         + (" — TOMBE INCONSCIENT !" if left == 0 else f" ({left}/{victim['hp_max']} PV restants)."))
            c_rolls, c_notes = spellcraft.shaken(self, campaign_id, victim["id"], total, combat)
            rolls += c_rolls
            notes += soaked + c_notes
            if left == 0:
                notes.extend(self.free_captives(campaign_id, holder_id=victim["id"]))
        if combat.get("active"):
            self._sync_combat_player_hp(campaign_id, combat)
            e_rolls, notes = self._end_turn(campaign_id, combat, notes)
            rolls += e_rolls
        return rolls, notes

    def _planned_fight(self, campaign_id: str, loc_id: str, enemies: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        """Le MJ ouvre lui-même la rencontre prévue ici : les adversaires du scénario, avec leurs vraies forces, remplacent les siens."""
        meta = (self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}
        if not meta.get("win_flags"):
            return "", enemies
        said = {w for e in enemies or [] if isinstance(e, dict) for w in re.findall(r"[^\W\d_]{4,}", str(e.get("name") or "").casefold())}
        for node in self.db.list_story_nodes(campaign_id):
            planned = (node.get("encounter") or {}).get("enemies") or []
            if node["location_id"] != loc_id or node["status"] not in ("active", "available") or node["node_key"] in (meta.get("encounters_won") or []):
                continue
            specs = [{"name": e} if isinstance(e, str) else dict(e) for e in planned]
            if said & {w for e in specs for w in re.findall(r"[^\W\d_]{4,}", str(e.get("name") or "").casefold())}:
                return node["node_key"], specs
        return "", enemies

    def start_combat(
        self,
        campaign_id: str,
        enemies: list[dict[str, Any]],
        reason: str = "Combat engagé",
        first: str = "",
        opened_by: str = "",
        encounter_key: str = "",
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
        """`first` : le héros qui ouvre les hostilités. Il agit avant tout le monde, son coup n'est pas perdu.

        `opened_by` : le héros responsable du combat. Vide si le groupe ne fait que se défendre.
        """
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            raise ValueError("Campagne introuvable")
        players = self.db.list_players(campaign_id)
        loc_id = camp.get("current_location_id", "")

        if not encounter_key:
            encounter_key, enemies = self._planned_fight(campaign_id, loc_id, enemies)
        known = self.db.list_npcs(campaign_id)
        valid = []
        captives = self.captives(campaign_id)
        calm = (camp.get("director_meta") or {}).get("stood_down") or []  # Convaincus de s'en aller : il faut les attaquer eux.
        for enemy in enemies or []:
            if not isinstance(enemy, dict) or self._is_hero(campaign_id, enemy.get("name")):
                continue
            name = str(enemy.get("name") or "").strip().casefold()
            if name in ("", "none", "null", "inconnu", "nomdupnj") and not enemy.get("npc_id"):
                continue  # Le modèle n'a nommé personne : pas d'adversaire fantôme.
            if enemy.get("npc_id"):
                npc = next((n for n in known if n["id"] == enemy["npc_id"]), None)
            else:
                npc = next((n for n in known if n["name"].casefold() == name), None)
                if not npc and len(name) >= 4:
                    matches = [n for n in known if n["name"].casefold().startswith(name + " ")]
                    if len(matches) == 1:
                        npc = matches[0]
            if npc:
                if (not npc["is_alive"] or npc["hp"] <= 0 or npc["location_id"] != loc_id
                        or any(e.get("npc_id") == npc["id"] for e in valid)
                        or npc["id"] in captives
                        or npc["id"] in calm and npc["name"] not in reason):
                    continue
                enemy = {**enemy, "name": npc["name"], "npc_id": npc["id"], "voice_speaker": npc["voice_speaker"],
                         "innocent": enemy.get("innocent") or bool(first and consequences.is_innocent(npc)),
                         "hp_max": npc["hp_max"], "hp": npc["hp"]}
                if belongings.has_sheet(npc):  # sa fiche fait foi, et son or se trouve en le fouillant
                    enemy.update(ac=npc["ac"], attack_bonus=npc["attack_bonus"], damage_dice=npc["damage_dice"],
                                 weapon=belongings.weapon(npc), gold_reward=0)
            elif enemy.get("npc_id"):
                continue
            valid.append(enemy)
        if not valid:
            return camp.get("combat") or {"active": False}, [], ["Aucun adversaire disponible ici."]
        enemies = valid
        combatants: list[dict[str, Any]] = []
        rolls: list[dict[str, Any]] = []
        notes: list[str] = [f"⚔️ {reason} ! Jets d'initiative :", *self.release(campaign_id)]

        for p in players:
            if int(p["hp"]) <= 0:
                continue
            dex = int((p.get("stats") or {}).get("DEX", 10))
            init_roll = roll_d20_check(dex, label=f"Initiative — {p['name']}", rng=self.rng)
            rolls.append(init_roll.to_dict())
            combatants.append(
                {
                    "id": p["id"],
                    "kind": "player",
                    "name": p["name"],
                    "initiative": init_roll.total,
                    "hp": int(p["hp"]),
                    "hp_max": int(p["hp_max"]),
                    "ac": srd.armor_class(p),
                    "pace": srd.pace(p),
                    "defending": False,
                    "alive": True,
                }
            )
            notes.append(f"- {p['name']} : initiative {init_roll.total}")

        for idx, e in enumerate(enemies or []):
            ename = e.get("name") or f"Adversaire {idx + 1}"
            hp_max = max(4, min(400, _to_int(e.get("hp_max", e.get("hp")), 14)))
            ac = max(8, min(22, _to_int(e.get("ac"), 12)))
            atk = max(0, min(12, _to_int(e.get("attack_bonus"), 3)))
            # Une expression illisible (« 1d6 poison ») vaudrait 1d20 : on revient à une arme ordinaire.
            dmg = str(e.get("damage_dice") or "")
            dmg = dmg.strip() if DICE_RE.match(dmg) else "1d6+1"
            dex_bonus = _to_int(e.get("dex_bonus"), 1)
            init_roll = roll_expression(f"1d20+{dex_bonus}", label=f"Initiative — {ename}", rng=self.rng)
            rolls.append(init_roll.to_dict())

            # Si l'ennemi correspond à un PNJ existant, on garde son ID et sa voix
            eid = e.get("npc_id") or new_id("enemy")
            voice_speaker = e.get("voice_speaker", "")
            voice_fx = e.get("voice_fx", "none")
            if not voice_speaker:
                voice_speaker, _, voice_fx = self.pick_voice_for_npc(campaign_id, ename + " " + e.get("role", ""))

            combatants.append(
                {
                    "id": eid,
                    "kind": "enemy",
                    "name": ename,
                    "role": e.get("role", "Ennemi"),
                    "initiative": init_roll.total,
                    "hp": min(hp_max, _to_int(e.get("hp"), hp_max)) if e.get("npc_id") else hp_max,
                    "hp_max": hp_max,
                    "ac": ac,
                    "attack_bonus": atk,
                    "damage_dice": dmg,
                    "weapon": e.get("weapon", ""),
                    "xp_reward": max(15, min(400, _to_int(e.get("xp_reward"), 40))),
                    "gold_reward": max(0, min(100, _to_int(e.get("gold_reward"), 10))),
                    "innocent": bool(e.get("innocent")),
                    "loot": e.get("loot", []),
                    **({"ranged": True} if e.get("ranged") else {}),
                    "voice_speaker": voice_speaker,
                    "voice_fx": voice_fx,
                    "defending": False,
                    "alive": True,
                    "location_id": loc_id,
                }
            )
            notes.append(f"- {ename} (PV {hp_max}, CA {ac}) : initiative {init_roll.total}")

        combatants.sort(key=lambda c: (c["id"] == first, c["initiative"]), reverse=True)
        combat_state = {
            "active": True,
            "round": 1,
            "turn_index": 0,
            "reason": reason,
            "opened_by": opened_by or first,
            "encounter_key": encounter_key,
            "combatants": combatants,
            "log": list(notes),
        }
        # Une victime agressée sans prévenir se tient près de son agresseur, pas à l'autre bout de la rue.
        self._ensure_map(camp, combat_state, beside=(first, [e["npc_id"] for e in enemies if first and e.get("npc_id")]))
        self.db.update_campaign(campaign_id, {"combat": combat_state})

        # Si les premiers dans l'ordre d'initiative sont des ennemis, on les résout tout de suite jusqu'au premier PJ
        enemy_rolls, enemy_notes = self._run_leading_enemy_turns(campaign_id)
        rolls.extend(enemy_rolls)
        notes.extend(enemy_notes)
        camp_fresh = self.db.get_campaign(campaign_id)
        return (camp_fresh["combat"] if camp_fresh else combat_state), rolls, notes

    # ---------- Grille de combat ----------
    def _ensure_map(self, camp: dict[str, Any], combat: dict[str, Any], beside: tuple[str, list[str]] = ("", [])) -> bool:
        loc = self.db.get_location(camp.get("current_location_id", "")) or {}
        people = [n["id"] for n in self.db.list_npcs(camp["id"]) if n["is_alive"] and n["location_id"] == loc.get("id")]
        return battle_map.ensure(combat, loc.get("name", ""), loc.get("description", ""), people, beside)

    @staticmethod
    def _bystanders(combat: dict[str, Any], present: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Témoins dessinés sur la carte. Un PNJ encore inconnu du groupe n'y a ni nom ni visage."""
        cells = battle_map.bystanders(combat, [n["id"] for n in present], {n["id"] for n in present if n["mood"] == "Terrifié"})
        combat["map"].pop("people", None)
        return [{"name": n["name"] if n["met_by_party"] else "Inconnu", "x": cells[n["id"]][0], "y": cells[n["id"]][1],
                 "image": tv.media_url("jetons", n["name"]) if n["met_by_party"] else ""} for n in present if n["id"] in cells]

    @staticmethod
    def _steps_done(combat: dict[str, Any], me: dict[str, Any]) -> int:
        moved = combat.get("moved") or {}
        return int(moved.get("steps", 0)) if moved.get("id") == me["id"] else 0

    @classmethod
    def _steps_left(cls, combat: dict[str, Any], me: dict[str, Any]) -> int:
        return battle_map.SPEED + int(me.get("pace", 0)) - cls._steps_done(combat, me)

    def _walk(self, campaign_id: str, combat: dict[str, Any], me: dict[str, Any], path: list[tuple[int, int]],
              why: str = "") -> tuple[list[dict[str, Any]], list[str]]:
        """Déplace un héros case par case. Quitter le contact d'un ennemi libre lui offre un coup."""
        if not path:
            return [], []
        rolls: list[dict[str, Any]] = []
        notes: list[str] = []
        held = self.captives(campaign_id)
        foes = [c for c in battle_map.standing(combat) if c["kind"] == "enemy" and c["id"] not in held and spellcraft.alert(c)]
        if srd.slippery(self.db.get_player(me["id"]) or {}):
            foes = []
        done = len(path)
        for step, foe in battle_map.left_behind(path, battle_map.pos(me), foes):
            notes.append(f"⚠️ {me['name']} quitte le contact de {foe['name']}, qui frappe au passage.")
            a_rolls, a_notes = self._enemy_attack(campaign_id, foe, me, combat)
            rolls.extend(a_rolls)
            notes.extend(a_notes)
            if me["hp"] <= 0:
                done = step
                break
        trail = [battle_map.pos(me), *path[:done]]
        me["x"], me["y"] = trail[-1]
        steps = self._steps_done(combat, me) + done
        combat["moved"] = {"id": me["id"], "steps": steps}
        if done:
            notes.insert(0, f"👣 {me['name']} se déplace de {battle_map.meters(done)}{why}.")
        for c in combat["combatants"]:
            if held.get(c["id"], {}).get("by") == me["id"] and me["hp"] > 0 and len(trail) > 1:
                c["x"], c["y"] = battle_map.free_near(combat, trail[-2], c) or battle_map.pos(c)
        return rolls, notes

    def _close_in(self, campaign_id: str, combat: dict[str, Any], me: dict[str, Any], target: dict[str, Any],
                  reach: int) -> tuple[bool, list[dict[str, Any]], list[str]]:
        """Avance le héros jusqu'à portée. Faux s'il est encore trop loin, ou tombé en chemin."""
        path = battle_map.approach(combat, me, target, reach)
        steps = battle_map.toward(combat, me, path or [], self._steps_left(combat, me))
        rolls, notes = self._walk(campaign_id, combat, me, steps, f" vers {target['name']}")
        if me["hp"] <= 0:
            return False, rolls, notes
        gap = battle_map.distance(battle_map.pos(me), battle_map.pos(target))
        if gap > reach:
            notes.append(f"📏 {target['name']} est encore à {battle_map.meters(gap)} de {me['name']} : trop loin pour l'atteindre ce tour-ci.")
        return gap <= reach, rolls, notes

    def _path_for(self, combat: dict[str, Any], me: dict[str, Any], goal: str,
                  meters: float | None = None) -> list[tuple[int, int]]:
        """Traduit une intention parlée (« je recule », « je traverse ») en trajet sur la grille."""
        budget = self._steps_left(combat, me)
        if meters is not None:
            budget = min(budget, max(1, round(meters / battle_map.CELL_M)))
        paths = battle_map.explore(combat, me, budget)
        foes = [battle_map.pos(c) for c in battle_map.standing(combat) if c["kind"] == "enemy"]
        x, y = battle_map.pos(me)
        ahead = 1 if x < battle_map.WIDTH / 2 else -1
        scores = {
            "far": lambda c: ahead * c[0],
            "away": lambda c: min((battle_map.distance(c, f) for f in foes), default=0),
            "right": lambda c: c[0], "left": lambda c: -c[0], "down": lambda c: c[1], "up": lambda c: -c[1],
        }
        if goal == "closer":
            near = min((c for c in battle_map.standing(combat) if c["kind"] == "enemy"), default=None,
                       key=lambda c: battle_map.distance((x, y), battle_map.pos(c)))
            goal = near["id"] if near else ""
        if goal in scores:
            return paths[max(paths, key=lambda c: (scores[goal](c), -len(paths[c])))]
        target = next((c for c in battle_map.standing(combat) if c["id"] == goal and c["id"] != me["id"]), None)
        path = battle_map.approach(combat, me, target, 1) if target else None
        return battle_map.toward(combat, me, path or [], budget)

    def move_fighter(self, campaign_id: str, player_id: str, x: int, y: int) -> tuple[list[dict[str, Any]], list[str]]:
        """Clic sur la carte : le héros bouge sans finir son tour. ValueError si le déplacement est interdit."""
        s_rolls, s_notes = self.skip_away(campaign_id, player_id)
        fighter = self.current_fighter(campaign_id)
        if not fighter:
            raise ValueError("Aucun héros ne peut se déplacer maintenant.")
        if fighter["id"] != player_id:
            raise ValueError(f"C'est à {fighter['name']} de jouer.")
        camp = self.db.get_campaign(campaign_id) or {}
        combat = copy.deepcopy(camp["combat"])
        self._ensure_map(camp, combat)
        me = next(c for c in combat["combatants"] if c["id"] == player_id)
        me["hp"] = int(fighter["hp"])
        path = battle_map.explore(combat, me, self._steps_left(combat, me)).get((x, y))
        if not path:
            raise ValueError("Cette case est occupée ou trop loin pour ce tour.")
        rolls, notes = self._walk(campaign_id, combat, me, path)
        combat["log"] = (combat.get("log") or [])[-20:] + notes
        if me["hp"] > 0:
            self.db.update_campaign(campaign_id, {"combat": combat})
            return s_rolls + rolls, s_notes + notes
        e_rolls, e_notes = self._end_turn(campaign_id, combat, [])
        return s_rolls + rolls + e_rolls, s_notes + notes + e_notes

    def _find_weapon(self, player: dict[str, Any], preferred_name: str = "") -> dict[str, Any]:
        inv = player.get("inventory") or []
        weapons = [i for i in inv if i.get("kind") == "weapon"]
        if preferred_name:
            low = preferred_name.lower()
            for w in weapons:
                if low in (w.get("name") or "").lower():
                    return w
        for w in weapons:
            if w.get("equipped"):
                return w
        if weapons:
            return weapons[0]
        return {"name": "Attaque à mains nues", "damage": "1d4", "stat": "FOR"}

    def _sync_combat_player_hp(self, campaign_id: str, combat: dict[str, Any]) -> None:
        players = {p["id"]: p for p in self.db.list_players(campaign_id)}
        for c in combat.get("combatants", []):
            if c["kind"] == "player" and c["id"] in players:
                c["hp"] = int(players[c["id"]]["hp"])
                c["hp_max"] = int(players[c["id"]]["hp_max"])
                c["ac"] = srd.armor_class(players[c["id"]])
                c["pace"] = srd.pace(players[c["id"]])
                c["alive"] = c["hp"] > 0
        # Un héros relevé ou arrivé en cours de route rejoint la fin de l'ordre de combat.
        listed = {c["id"] for c in combat.get("combatants", [])}
        for p in players.values():
            if p["id"] not in listed and int(p["hp"]) > 0:
                combat.setdefault("combatants", []).append(
                    {"id": p["id"], "kind": "player", "name": p["name"], "initiative": 0, "hp": int(p["hp"]),
                     "hp_max": int(p["hp_max"]), "ac": srd.armor_class(p), "pace": srd.pace(p), "defending": False, "alive": True}
                )

    def sync_party(self, campaign_id: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Un joueur prend, crée, quitte ou retire un héros en plein combat : l'ordre des tours suit aussitôt."""
        camp = self.db.get_campaign(campaign_id) or {}
        combat = copy.deepcopy(camp.get("combat") or {})
        if not combat.get("active") or not combat.get("combatants"):
            return [], []
        party = {p["id"] for p in self.db.list_players(campaign_id)}
        order = combat["combatants"]
        idx = _to_int(combat.get("turn_index")) % len(order)
        gone = [c for c in order if c["kind"] == "player" and c["id"] not in party]
        acting = order[idx] not in gone
        notes: list[str] = []
        for c in gone:
            notes.extend(self.free_captives(campaign_id, holder_id=c["id"]))
            if self.db.get_player(c["id"]):
                spellcraft.unfocus(self, campaign_id, c["id"], combat)
        combat["turn_index"] = sum(c not in gone for c in order[:idx]) - (0 if acting else 1)
        combat["combatants"] = [c for c in order if c not in gone]
        self._sync_combat_player_hp(campaign_id, combat)
        if not any(c["kind"] == "player" and c["hp"] > 0 for c in combat["combatants"]):
            self.db.update_campaign(campaign_id, {"combat": {"active": False}})
            return [], [*notes, "🕊️ Plus aucun héros n'est là : le combat s'arrête.", *spellcraft.expire(self, campaign_id)]
        self._ensure_map(camp, combat)
        if not acting:
            self._advance_turn_index(combat)
        self.db.update_campaign(campaign_id, {"combat": combat})
        rolls, more = ([], []) if acting else self._run_leading_enemy_turns(campaign_id)
        return rolls, notes + more

    def skip_away(self, campaign_id: str, player_id: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Un joueur présent veut agir et c'est le tour d'un absent : celui-ci se défend, et le combat avance."""
        rolls: list[dict[str, Any]] = []
        notes: list[str] = []
        for _ in range(8):
            self.let_act(campaign_id, player_id)
            fighter = self.current_fighter(campaign_id)
            if not fighter or fighter["id"] == player_id or not self.is_away(campaign_id, fighter):
                break
            notes.append(f"💤 {fighter['name']} n'est pas à la table : il se protège en attendant.")
            r, n = self.execute_player_combat_action(campaign_id, fighter["id"], "defend")
            rolls += r
            notes += n
        return rolls, notes

    def current_fighter(self, campaign_id: str) -> dict[str, Any] | None:
        """Le héros dont c'est le tour, ou None s'il n'y a pas de combat ou s'il ne peut plus agir."""
        combat = (self.db.get_campaign(campaign_id) or {}).get("combat") or {}
        fighters = combat.get("combatants") or []
        if not combat.get("active") or not fighters:
            return None
        actor = fighters[_to_int(combat.get("turn_index")) % len(fighters)]
        if actor["kind"] != "player":
            return None
        player = self.db.get_player(actor["id"])
        return player if player and int(player["hp"]) > 0 else None

    def revive_downed(self, campaign_id: str) -> list[str]:
        """Une fois le danger passé, les héros à terre reprennent connaissance avec 1 PV."""
        notes: list[str] = []
        if ending.dead(self.db.get_campaign(campaign_id) or {}):
            return notes
        for p in self.db.list_players(campaign_id):
            if int(p["hp"]) <= 0:
                conds = [c for c in (p.get("conditions") or []) if c != "Inconscient"]
                self.db.update_player(p["id"], {"hp": 1, "conditions": conds})
                notes.append(f"💫 {p['name']} reprend connaissance (1/{p['hp_max']} PV).")
        return notes

    def rest_party(self, campaign_id: str, kind: str = "short") -> list[str]:
        """Repos court : dés de vie. Nuit complète : tous les PV, les sorts et les capacités."""
        return spellcraft.rest(self, campaign_id, kind) or ["🛏️ Le groupe se repose. Personne n'était blessé."]

    def _healthy(self, campaign_id: str, player: dict[str, Any], item_hint: str = "", target_hint: str | None = None) -> str:
        """Message si la potion serait bue pour rien, sinon ''."""
        low, hint = (target_hint or "").casefold().strip(), (item_hint or "").casefold().strip()
        patient = next((p for p in self.db.list_players(campaign_id) if low and low in (p["id"].casefold(), p["name"].casefold())),
                       None) or self.db.get_player(player["id"]) or player
        item = next((i for i in player.get("inventory") or [] if i.get("kind") == "consumable" and int(i.get("quantity", 1)) > 0
                     and (not hint or hint in str(i.get("name", "")).casefold())), None)
        if not item or not item.get("heal") or int(patient["hp"]) < int(patient["hp_max"]):
            return ""
        return f"✋ {patient['name']} a déjà tous ses PV ({patient['hp']}/{patient['hp_max']}) : {item['name']} reste dans le sac."

    # ---------- Otages ----------
    def captives(self, campaign_id: str) -> dict[str, dict[str, Any]]:
        """Adversaires maîtrisés ici : {id: {name, by, by_name}}. Ils ne peuvent ni agir ni esquiver."""
        camp = self.db.get_campaign(campaign_id) or {}
        out = {}
        for cid, info in ((camp.get("director_meta") or {}).get("captives") or {}).items():
            npc = self.db.get_npc(cid)
            if not npc or (npc["is_alive"] and npc["location_id"] == camp.get("current_location_id")):
                out[cid] = info
        return out

    def _save_captives(self, campaign_id: str, captives: dict[str, dict[str, Any]]) -> None:
        meta = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {})
        meta["captives"] = captives
        self.db.update_campaign(campaign_id, {"director_meta": meta})

    def free_captives(self, campaign_id: str, *, target_id: str = "", holder_id: str = "") -> list[str]:
        captives = self.captives(campaign_id)
        freed = [c for c, info in captives.items() if c == target_id or (holder_id and info["by"] == holder_id)]
        if not freed:
            return []
        self._save_captives(campaign_id, {c: i for c, i in captives.items() if c not in freed})
        return [f"🔓 {captives[c]['name']} n'est plus maîtrisé." for c in freed]

    def bring_captives(self, campaign_id: str, location_id: str) -> None:
        """Le groupe emmène ses otages. À appeler juste avant de changer de lieu."""
        for cid in self.captives(campaign_id):
            if self.db.get_npc(cid):
                self.db.update_npc(cid, {"location_id": location_id})

    def seize(self, campaign_id: str, player: dict[str, Any], target: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        """Maîtriser quelqu'un : plus il lui reste de PV, plus c'est difficile."""
        captives = self.captives(campaign_id)
        if target["id"] in captives:
            return [], [f"🔗 {target['name']} est déjà maîtrisé par {captives[target['id']]['by_name']}."]
        roll, summary = self.execute_skill_check(
            campaign_id, player["id"], stat="FOR", skill="Athlétisme",
            dc=10 + min(10, int(target["hp"]) // 4), reason=f"Maîtriser {target['name']}")
        if not roll["success"]:
            return [roll], [summary, f"💨 {target['name']} se dégage et reste libre."]
        captives[target["id"]] = {"name": target["name"], "by": player["id"], "by_name": player["name"]}
        self._save_captives(campaign_id, captives)
        return [roll], [summary, f"🔗 {player['name']} maîtrise {target['name']} et le tient en otage."]

    def execute_captive(self, campaign_id: str, player: dict[str, Any], target: dict[str, Any]) -> list[str]:
        """Un otage ne peut pas esquiver : sa mise à mort réussit sans jet."""
        self.free_captives(campaign_id, target_id=target["id"])
        npc = self.db.get_npc(target["id"])
        if npc and npc["campaign_id"] == campaign_id:
            self.db.update_npc(npc["id"], {"hp": 0, "is_alive": False})
        self._wound(campaign_id, target["id"], 0)
        return [f"☠️ {player['name']} exécute {target['name']}, maîtrisé et sans défense — VAINCU !"]

    def _wound(self, campaign_id: str, target_id: str, hp: int) -> None:
        """Les PV d'un adversaire après la bataille : lui aussi reste blessé, ou mort."""
        combat = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("combat") or {})
        for c in combat.get("combatants") or []:
            if c["id"] == target_id:
                c["hp"], c["alive"] = hp, hp > 0
                self.db.update_campaign(campaign_id, {"combat": combat})

    def strike_captive(self, campaign_id: str, player: dict[str, Any], target: dict[str, Any], weapon_name: str = "",
                       improvised: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        """Frapper, le combat fini, quelqu'un qui s'est rendu : il n'esquive pas, mais les dégâts sont vrais."""
        weapon = improvised or self._find_weapon(player, weapon_name)
        npc = self.db.get_npc(target["id"])
        hurt = roll_expression(weapon.get("damage") or "1d6", label=f"Dégâts ({weapon['name']})", rng=self.rng)
        stat = int((player.get("stats") or {}).get((weapon.get("stat") or "FOR").upper(), 12))
        total = max(1, hurt.total + max(0, stat_modifier(stat)))
        left, most = max(0, int((npc or target)["hp"]) - total), int((npc or target).get("hp_max") or 1)
        if npc and npc["campaign_id"] == campaign_id:
            self.db.update_npc(npc["id"], {"hp": left, "is_alive": left > 0})
        self._wound(campaign_id, target["id"], left)
        if not left:
            self.free_captives(campaign_id, target_id=target["id"])
        return [{**hurt.to_dict(), "total": total}], [
            f"⚔️ {player['name']} touche {target['name']} avec {weapon['name']} (jet inutile, désarmé il ne peut pas esquiver) et inflige {total} dégâts"
            + (f" ({left}/{most} PV restants)." if left else " — VAINCU !.")]

    def stop_assault(self, campaign_id: str) -> list[str]:
        """Les héros cessent de frapper un innocent : il n'a aucune raison de continuer. Un ennemi ou un garde, si."""
        combat = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("combat") or {})
        foes = [c for c in combat.get("combatants") or [] if c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0]
        if not combat.get("active") or not combat.get("opened_by") or not foes or any(
                not c.get("innocent") or consequences._FIGHTER.search(consequences._about(c)) for c in foes):
            return []
        combat["active"] = False
        self.db.update_campaign(campaign_id, {"combat": combat})
        names = ", ".join(c["name"] for c in foes)
        return [f"🕊️ Les armes se baissent : le combat cesse. {names} n'oublie pas pour autant.", *self.revive_downed(campaign_id)]

    def plead(self, campaign_id: str, player: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        """Calmer des gardes ou des gens armés qui ne sont pas des ennemis : un jet par round, sans perdre son tour."""
        combat = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("combat") or {})
        foes = [c for c in combat.get("combatants") or [] if c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0]
        if not combat.get("active") or not foes or not all(c.get("innocent") for c in foes) or combat.get("pleaded") == combat.get("round", 1):
            return [], []
        roll, summary = self.execute_skill_check(campaign_id, player["id"], stat="CHA", skill="Persuasion", dc=13, reason="Calmer tout le monde")
        combat["pleaded"] = combat.get("round", 1)
        combat["active"] = not roll["success"]
        self.db.update_campaign(campaign_id, {"combat": combat})
        names = ", ".join(c["name"] for c in foes)
        if roll["success"]:
            return [roll], [summary, f"🕊️ Les armes se baissent : le combat cesse. {names} attend des explications.", *self.revive_downed(campaign_id)]
        return [roll], [summary, f"⚔️ {names} n'écoute pas : le combat continue."]

    # ---------- Reddition des héros ----------
    def _give_up(self, campaign_id: str, combat: dict[str, Any], player: dict[str, Any], everyone: bool) -> list[str]:
        foes = [c for c in combat["combatants"] if c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0]
        who = "Le groupe" if everyone else player["name"]
        if foes and all(_FEARLESS.search(f"{c['name']} {c.get('role', '')}") for c in foes):
            return [f"🏳️ {who} se rend, mais {foes[0]['name']} ne fait pas de quartier : le combat continue."]
        for c in combat["combatants"]:
            if c["kind"] == "player" and c["hp"] > 0 and (everyone or c["id"] == player["id"]):
                c["yielded"] = True
        return [f"🏳️ {who} jette ses armes et se rend. Plus personne ne frappe qui s'est rendu."]

    def imprison(self, campaign_id: str, heroes: list[str], captors: str) -> list[str]:
        """Une reddition a un prix : l'état « Prisonnier » dure jusqu'à une évasion, une libération ou un nouveau combat."""
        names = []
        for p in self.db.list_players(campaign_id):
            if p["id"] in heroes:
                conds = [c for c in p.get("conditions") or [] if c not in ("Inconscient", "Prisonnier")]
                self.db.update_player(p["id"], {"hp": max(1, int(p["hp"])), "conditions": [*conds, "Prisonnier"]})
                self.free_captives(campaign_id, holder_id=p["id"])
                names.append(p["name"])
        if not names:
            return []
        meta = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {})
        for deed in meta.get("deeds") or []:
            deed["guards"] = deed["arrest"] = False
        meta["pending_events"] = (list(meta.get("pending_events") or []) + [
            f"[REDDITION] {', '.join(names)} : prisonnier de {captors}. Montre la suite concrète, à la mesure de ce qui est "
            "reproché : liens, fouille, interrogatoire, cachot, juge ou rançon. Laisse une prise au joueur."])[-4:]
        self.db.update_campaign(campaign_id, {"director_meta": meta})
        return [f"⛓️ {', '.join(names)} : prisonnier de {captors}, désarmé et surveillé."]

    def break_free(self, campaign_id: str, player: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        roll, summary = self.execute_skill_check(campaign_id, player["id"], stat="DEX", skill="Discrétion", dc=14, reason="S'évader")
        if roll["success"]:
            return [roll], [summary, *self.release(campaign_id, player["id"]),
                            f"🏃 {player['name']} fausse compagnie à ses gardiens : il est libre, personne ne le rattrape ce tour."]
        return [roll], [summary, f"⛓️ {player['name']} reste prisonnier : ses liens tiennent, ses gardiens le retiennent, il n'a pas bougé."]

    def release(self, campaign_id: str, player_id: str = "") -> list[str]:
        notes = []
        for p in self.db.list_players(campaign_id):
            if "Prisonnier" in (p.get("conditions") or []) and player_id in ("", p["id"]):
                self.db.update_player(p["id"], {"conditions": [c for c in p["conditions"] if c != "Prisonnier"]})
                notes.append(f"🔓 {p['name']} n'est plus prisonnier.")
        if notes:
            meta = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {})
            meta["pending_events"] = [e for e in meta.get("pending_events") or [] if "[REDDITION]" not in str(e)]
            self.db.update_campaign(campaign_id, {"director_meta": meta})
        return notes

    def let_act(self, campaign_id: str, player_id: str) -> None:
        """Entre héros qui se suivent, l'ordre est libre : celui qui parle passe devant."""
        combat = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("combat") or {})
        for c in combat.get("combatants") or []:
            if c["id"] == player_id and c.pop("yielded", False):  # il reprend les armes
                self.db.update_campaign(campaign_id, {"combat": combat})
        fighter = self.current_fighter(campaign_id)
        # Un héros qui a commencé à marcher finit son tour avant de laisser la main.
        if not combat.get("active") or not fighter or (combat.get("moved") or {}).get("id") == fighter["id"]:
            return
        order, idx = combat["combatants"], int(combat["turn_index"])
        for pos in range(idx, len(order)):
            if order[pos]["kind"] != "player":
                return
            if order[pos]["id"] == player_id:
                order.insert(idx, order.pop(pos))
                spellcraft.turn_starts(combat, order[idx])
                self.db.update_campaign(campaign_id, {"combat": combat})
                return

    def waits_for(self, campaign_id: str, player_id: str) -> str:
        """Nom de celui qui doit jouer avant ce héros, ou ''. Même règle que `let_act`, sans rien changer."""
        combat = (self.db.get_campaign(campaign_id) or {}).get("combat") or {}
        fighter = self.current_fighter(campaign_id)
        if not combat.get("active") or not fighter or fighter["id"] == player_id:
            return ""
        if (combat.get("moved") or {}).get("id") != fighter["id"]:
            for c in combat["combatants"][int(combat["turn_index"]):]:
                if c["kind"] != "player":
                    break
                if c["id"] == player_id:
                    return ""
        return fighter["name"]

    def _find_combat_target(self, combat: dict[str, Any], target_hint: str | None) -> dict[str, Any] | None:
        living_enemies = [c for c in combat.get("combatants", []) if c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0]
        if not living_enemies:
            return None
        if target_hint:
            low = target_hint.casefold().strip()
            for key in ("id", "name"):
                exact = [e for e in living_enemies if e[key].casefold() == low]
                if exact:
                    return exact[0] if len(exact) == 1 else None
            matches = [e for e in living_enemies if low and re.search(rf"\b{re.escape(low)}\b", e["name"].casefold())]
            return matches[0] if len(matches) == 1 else None
        return living_enemies[0]

    def execute_player_combat_action(
        self,
        campaign_id: str,
        player_id: str,
        action: str = "attack",
        target_hint: str | None = None,
        weapon_or_item: str = "",
        mode: str = "normal",
        goal: str = "",
        meters: float | None = None,
        improvised: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """`improvised` : coup sans arme de la fiche. `meters` : distance demandée. `goal` : où aller avec l'action « act » (identifiant d'un combattant, « far », « away », « left »…)."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return [], []
        combat = copy.deepcopy(camp.get("combat") or {"active": False})
        if not combat.get("active"):
            return [], ["Aucun combat actif actuellement."]

        self._sync_combat_player_hp(campaign_id, combat)
        fighter = self.current_fighter(campaign_id)
        if fighter and player_id and fighter["id"] != player_id:
            return [], [f"⏳ Ce n'est pas encore son tour : c'est à {fighter['name']} d'agir."]
        player = self.db.get_player(player_id)
        if not player:
            players = self.db.list_players(campaign_id)
            player = players[0] if players else None
        if not player:
            return [], ["Aucun personnage joueur trouvé."]
        if target_hint and action in ("attack", "seize", "execute") and not self._find_combat_target(combat, target_hint):
            return [], ["Cible absente ou ambiguë. Précisez qui vous visez."]

        rolls: list[dict[str, Any]] = []
        notes: list[str] = []

        self._ensure_map(camp, combat)
        me = next((c for c in combat["combatants"] if c["id"] == player["id"]), None) or {
            "id": player["id"], "kind": "player", "name": player["name"], "hp": 0, "x": 0, "y": 0}

        # Retirer le bonus défense du tour précédent de ce joueur
        for c in combat["combatants"]:
            if c["id"] == player["id"]:
                c["defending"] = False

        if int(player["hp"]) <= 0:
            notes.append(f"{player['name']} est inconscient(e) (0 PV) et ne peut pas agir sans soins.")
        elif action == "defend":
            for c in combat["combatants"]:
                if c["id"] == player["id"]:
                    c["defending"] = True
            notes.append(f"🛡️ {player['name']} adopte une posture défensive (+2 CA jusqu'au prochain tour).")
        elif action == "item" and (idle := self._healthy(campaign_id, player, weapon_or_item, target_hint)):
            return [], [idle]  # Rien n'est bu : le tour n'est pas perdu non plus.
        elif action == "item":
            r_list, n_list = self.use_consumable(campaign_id, player["id"], weapon_or_item, target_hint)
            rolls.extend(r_list)
            notes.extend(n_list)
            self._sync_combat_player_hp(campaign_id, combat)
        elif action == "flee":
            roll_dict, summary = self.execute_skill_check(
                campaign_id, player["id"], stat="DEX", skill="Acrobaties", dc=13, reason="Fuite du combat"
            )
            rolls.append(roll_dict)
            notes.append(summary)
            if roll_dict.get("success"):
                combat["active"] = False
                notes.append("🏃 Le groupe réussit à rompre le combat et à battre en retraite !")
                self.db.update_campaign(campaign_id, {"combat": combat})
                notes.extend(self.revive_downed(campaign_id))
                notes.extend(spellcraft.expire(self, campaign_id))
                return rolls, notes
        elif action == "yield":
            notes.extend(self._give_up(campaign_id, combat, player, goal == "all"))
        elif action == "scare":
            roll_dict, summary = self.execute_skill_check(
                campaign_id, player["id"], stat="CHA", skill="Intimidation", dc=13, reason="Effrayer l'ennemi")
            rolls.append(roll_dict)
            notes.append(summary)
            if roll_dict.get("success"):
                combat["shaken"] = "la menace"
                notes.append("😨 Les ennemis hésitent.")
        elif action == "act":
            # Courir, manœuvrer, tenter autre chose : le tour est pris, les ennemis jouent.
            w_rolls, w_notes = self._walk(campaign_id, combat, me, self._path_for(combat, me, goal, meters) if goal else [])
            rolls.extend(w_rolls)
            notes.extend(w_notes)
        elif action in ("seize", "execute"):
            target = self._find_combat_target(combat, target_hint)
            near = False
            if target:
                near, w_rolls, w_notes = self._close_in(campaign_id, combat, me, target, 1)
                rolls.extend(w_rolls)
                notes.extend(w_notes)
            if not target:
                notes.append("Plus aucun adversaire debout.")
            elif not near:
                pass
            elif action == "seize":
                s_rolls, s_notes = self.seize(campaign_id, player, target)
                rolls.extend(s_rolls)
                notes.extend(s_notes)
            elif target["id"] in self.captives(campaign_id):
                notes.extend(self.execute_captive(campaign_id, player, target))
                target["hp"], target["alive"] = 0, False
        else:
            # Attaque déterministe
            target = self._find_combat_target(combat, target_hint)
            weapon = improvised or self._find_weapon(player, weapon_or_item)
            reach = battle_map.weapon_range(weapon)
            near = False
            if target:
                near, w_rolls, w_notes = self._close_in(campaign_id, combat, me, target, reach)
                rolls.extend(w_rolls)
                notes.extend(w_notes)
            if not target:
                notes.append("Plus aucun adversaire debout.")
            elif near:
                w_stat = (weapon.get("stat") or "FOR").upper()
                stat_score = int((player.get("stats") or {}).get(w_stat, 12))
                atk_mod = stat_modifier(stat_score) + proficiency_bonus(int(player.get("level", 1)))
                mode_safe = mode if mode in ("normal", "advantage", "disadvantage") else "normal"
                if mode_safe == "normal" and target["id"] in self.captives(campaign_id):
                    mode_safe = "advantage"
                mode_safe = spellcraft.edge(target, mode_safe)
                target_ac = int(target["ac"])
                if reach > 1 and battle_map.covered(combat, battle_map.pos(me), battle_map.pos(target)):
                    target_ac += 2
                    notes.append(f"🪨 {target['name']} est en partie à couvert (+2 CA).")

                atk_roll, helped = spellcraft.hero_d20(
                    self, player, atk_mod, target_ac, mode_safe,
                    f"Attaque ({weapon['name']}) — {player['name']} → {target['name']}", attack=True)
                rolls.append(atk_roll.to_dict())
                notes.extend(helped)
                critical = atk_roll.is_critical_success or bool(atk_roll.success and spellcraft.helpless(me, target))

                if atk_roll.is_critical_failure:
                    notes.append(
                        f"💥 ÉCHEC CRITIQUE ! {player['name']} attaque {target['name']} avec {weapon['name']} "
                        f"(d20=1) et manque complètement sa cible."
                    )
                elif atk_roll.success:
                    dmg_expr = weapon.get("damage") or "1d6"
                    dmg_bonus = stat_modifier(stat_score)
                    dmg_roll = roll_expression(
                        dmg_expr,
                        label=f"Dégâts ({weapon['name']})",
                        rng=self.rng,
                    )
                    total_dmg = max(1, dmg_roll.total + max(0, dmg_bonus))
                    if critical:
                        crit_extra = roll_expression(dmg_expr, label="Dés critiques !", rng=self.rng)
                        total_dmg += crit_extra.total
                        rolls.append(crit_extra.to_dict())
                    more, more_rolls, more_notes = spellcraft.weapon_extra(
                        self, combat, player, me, target, weapon, mode_safe, critical)
                    total_dmg += more
                    rolls.extend(more_rolls)
                    notes.extend(more_notes)
                    dmg_dict = dmg_roll.to_dict()
                    dmg_dict["total"] = total_dmg
                    rolls.append(dmg_dict)

                    old_hp = int(target["hp"])
                    target["hp"] = max(0, old_hp - total_dmg)
                    if target["hp"] == 0:
                        target["alive"] = False
                        self.free_captives(campaign_id, target_id=target["id"])
                    npc = self.db.get_npc(target["id"])
                    if npc and npc["campaign_id"] == campaign_id:
                        self.db.update_npc(target["id"], {"hp": target["hp"], "is_alive": target["hp"] > 0})

                    crit_tag = "COUP CRITIQUE ! " if critical else ""
                    state_tag = " — VAINCU !" if target["hp"] == 0 else f" ({target['hp']}/{target['hp_max']} PV restants)"
                    notes.append(
                        f"⚔️ {crit_tag}{player['name']} touche {target['name']} avec {weapon['name']} "
                        f"(jet {atk_roll.total} vs CA {target_ac}) et inflige {total_dmg} dégâts{state_tag}."
                    )
                else:
                    notes.append(
                        f"🛡️ {player['name']} attaque {target['name']} avec {weapon['name']} "
                        f"(jet {atk_roll.total} vs CA {target_ac}) mais le coup est paré ou esquivé."
                    )
                spellcraft.after_attack(target, bool(atk_roll.success))

        e_rolls, notes = self._end_turn(campaign_id, combat, notes)
        return rolls + e_rolls, notes

    def _end_turn(self, campaign_id: str, combat: dict[str, Any], notes: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        """Fin du tour d'un héros : victoire ou défaite, sinon les ennemis jouent jusqu'au prochain héros."""
        ended, end_notes = self._check_combat_victory_or_defeat(campaign_id, combat)
        notes.extend(end_notes)
        if ended:
            combat["log"] = (combat.get("log") or [])[-20:] + notes
            self.db.update_campaign(campaign_id, {"combat": combat})
            return [], notes + spellcraft.expire(self, campaign_id)

        # Avancer au tour suivant et exécuter les tours ennemis intermédiaires
        self._advance_turn_index(combat)
        combat["log"] = (combat.get("log") or [])[-20:] + notes
        self.db.update_campaign(campaign_id, {"combat": combat})

        e_rolls, e_notes = self._run_leading_enemy_turns(campaign_id)
        return e_rolls, notes + e_notes

    def _advance_turn_index(self, combat: dict[str, Any]) -> None:
        combatants = combat.get("combatants") or []
        if not combatants:
            return
        combat.pop("moved", None)
        n = len(combatants)
        idx = int(combat.get("turn_index", 0))
        for _ in range(n):
            idx += 1
            if idx >= n:
                idx = 0
                combat["round"] = int(combat.get("round", 1)) + 1
            if combatants[idx].get("alive", True) and combatants[idx].get("hp", 0) > 0 and not combatants[idx].get("yielded"):
                combat["turn_index"] = idx
                combat.pop("spent", None)
                spellcraft.turn_starts(combat, combatants[idx])
                return

    def _enemy_attack(self, campaign_id: str, actor: dict[str, Any], target_c: dict[str, Any],
                      combat: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        rolls: list[dict[str, Any]] = []
        notes: list[str] = []
        target_player = self.db.get_player(target_c["id"])
        if not target_player:
            return [], []

        eff_ac = spellcraft.defense(target_player, target_c)
        atk_bonus = int(actor.get("attack_bonus", 3))
        atk_roll = roll_expression(
            f"1d20+{atk_bonus}",
            mode=spellcraft.foe_mode(actor),  # type: ignore[arg-type]
            label=f"Attaque ennemie — {actor['name']} → {target_player['name']}",
            dc=eff_ac,
            rng=self.rng,
        )
        if atk_roll.success and spellcraft.shield(self, target_player, target_c, atk_roll.total, eff_ac, atk_roll.is_critical_success):
            eff_ac += 5
            atk_roll.dc, atk_roll.success = eff_ac, False
            notes.append(f"🔹 {target_player['name']} lance Bouclier juste à temps : +5 en défense jusqu'à son prochain tour.")
        rolls.append({**atk_roll.to_dict(), "side": "enemy"})

        if atk_roll.success and not atk_roll.is_critical_failure:
            dmg_roll = roll_expression(
                actor.get("damage_dice", "1d6+1"),
                label=f"Dégâts — {actor['name']}",
                rng=self.rng,
            )
            dmg = max(1, dmg_roll.total * (2 if atk_roll.is_critical_success else 1))
            dmg_dict = dmg_roll.to_dict()
            dmg_dict["total"] = dmg
            rolls.append(dmg_dict)

            dmg, new_hp, soaked = spellcraft.soak(self, campaign_id, target_player, dmg)
            conditions = list(target_player.get("conditions") or [])
            if new_hp == 0 and "Inconscient" not in conditions:
                conditions.append("Inconscient")
            self.db.update_player(target_player["id"], {"hp": new_hp, "conditions": conditions})
            target_c["hp"] = new_hp
            target_c["alive"] = new_hp > 0
            freed = self.free_captives(campaign_id, holder_id=target_player["id"]) if new_hp == 0 else []

            status = " — TOMBE INCONSCIENT !" if new_hp == 0 else f" ({new_hp}/{target_player['hp_max']} PV)"
            notes.append(
                f"🩸 {actor['name']} frappe {target_player['name']} "
                f"{'avec : ' + actor['weapon'].lower() + ' ' if actor.get('weapon') else ''}"
                f"(jet {atk_roll.total} vs CA {eff_ac}) et inflige {dmg} dégâts{status}."
            )
            c_rolls, c_notes = spellcraft.shaken(self, campaign_id, target_player["id"], dmg, combat)
            rolls.extend(c_rolls)
            notes.extend([*soaked, *c_notes, *freed])
        else:
            notes.append(
                f"💨 {actor['name']} attaque {target_player['name']} "
                f"(jet {atk_roll.total} vs CA {eff_ac}) mais manque son coup !"
            )
        return rolls, notes

    # ---------- Moral ----------
    @staticmethod
    def _note_losses(combat: dict[str, Any]) -> list[str]:
        """Repère la chute du meneur ou de la moitié du camp : chaque survivant devra tenir bon."""
        foes = [c for c in combat.get("combatants") or [] if c["kind"] == "enemy"]
        fallen = [c for c in foes if not c.get("alive", True) or c["hp"] <= 0]
        shock, notes = combat.pop("shaken", ""), []
        for c in fallen:
            if not c.get("mourned"):
                c["mourned"] = True
                if not c.get("fled") and len(foes) > 1 and _LEADER.search(f"{c['name']} {c.get('role', '')}"):
                    shock = f"la mort de {c['name']}"
                    notes.append(f"💀 Le meneur, {c['name']}, est tombé : les siens vacillent.")
        if not shock and len(foes) > 1 and len(fallen) * 2 >= len(foes) and not combat.get("half_lost"):
            combat["half_lost"] = True
            shock = "les pertes"
        if shock:
            for c in foes:
                c["shock"] = shock
        return notes

    def _morale(self, campaign_id: str, combat: dict[str, Any], actor: dict[str, Any], heroes: list[dict[str, Any]],
                ) -> tuple[list[dict[str, Any]], list[str], bool]:
        """Tient-il bon ? Sinon il fuit ou se rend. Vrai si son tour est pris."""
        if actor.get("fleeing"):
            return [], self._run_off(campaign_id, combat, actor), True
        shock = actor.pop("shock", "")
        if not shock and int(actor["hp"]) * 3 <= int(actor["hp_max"]) and not actor.get("hurt_seen"):
            actor["hurt_seen"] = True
            shock = "ses blessures"
        npc = self.db.get_npc(actor["id"]) or {}
        nature = f"{actor['name']} {actor.get('role', '')} {npc.get('role', '')} {npc.get('personality', '')}"
        if not shock or _FEARLESS.search(nature):
            return [], [], False
        allies = sum(c["kind"] == "enemy" and c["id"] != actor["id"] for c in battle_map.standing(combat))
        bonus = (3 if _BRAVE.search(nature) else 0) - (3 if _CRAVEN.search(nature) else 0) + min(2, allies)
        bonus -= 3 if int(actor["hp"]) * 3 <= int(actor["hp_max"]) else 0
        roll = roll_expression(f"1d20{bonus:+d}", label=f"Moral — {actor['name']} ({shock})", dc=11, rng=self.rng)
        if roll.success:
            if shock.startswith("la mort de"):
                actor["attack_bonus"] = min(12, int(actor.get("attack_bonus", 3)) + 2)
                return [roll.to_dict()], [f"🔥 {actor['name']} veut venger {shock[11:]} et redouble de rage (+2 pour toucher)."], False
            return [roll.to_dict()], [f"😠 {actor['name']} tient bon malgré {shock}."], False
        near = min(heroes, key=lambda h: battle_map.distance(battle_map.pos(actor), battle_map.pos(h)))
        if battle_map.distance(battle_map.pos(actor), battle_map.pos(near)) <= 1:
            held = self.captives(campaign_id)
            held[actor["id"]] = {"name": actor["name"], "by": near["id"], "by_name": near["name"]}
            self._save_captives(campaign_id, held)
            return [roll.to_dict()], [f"🏳️ {actor['name']} craque à cause de : {shock}. Il jette son arme et se rend à {near['name']}."], True
        actor["fleeing"] = True
        return [roll.to_dict()], [f"😱 {actor['name']} craque à cause de : {shock}.", *self._run_off(campaign_id, combat, actor)], True

    def _run_off(self, campaign_id: str, combat: dict[str, Any], actor: dict[str, Any]) -> list[str]:
        """Un fuyard gagne le bord de la carte, puis disparaît au tour suivant : on peut encore l'arrêter."""
        if int(actor["x"]) >= battle_map.WIDTH - 1:
            actor.update(alive=False, fled=True)
            npc = self.db.get_npc(actor["id"])
            if npc and npc["campaign_id"] == campaign_id:
                consequences._run_away(self, campaign_id, npc)
            return [f"🏃 {actor['name']} s'est enfui du combat, vivant."]
        steps = battle_map.escape(combat, actor)
        if steps:
            actor["x"], actor["y"] = steps[-1]
        return [f"🏃 {actor['name']} fuit de {battle_map.meters(len(steps))}." if steps
                else f"🏃 {actor['name']} cherche une issue sans la trouver."]

    def enlist(self, campaign_id: str, foes: list[dict[str, Any]], reason: str,
               opened_by: str = "") -> tuple[list[dict[str, Any]], list[str]]:
        """Fait entrer des témoins ou des gardes dans le combat, ou l'ouvre s'il n'y en a pas."""
        camp = self.db.get_campaign(campaign_id) or {}
        combat = copy.deepcopy(camp.get("combat") or {})
        if not combat.get("active"):
            _, rolls, notes = self.start_combat(campaign_id, foes, reason=reason, opened_by=opened_by)
            return rolls, notes
        present = {c["id"] for c in combat["combatants"]} | {c["name"] for c in combat["combatants"]}
        notes = []
        for foe in foes:
            if (foe.get("npc_id") in present or foe["name"] in present or self._is_hero(campaign_id, foe["name"])
                    or foe.get("npc_id") in ((camp.get("director_meta") or {}).get("stood_down") or []) and foe["name"] not in reason):
                continue
            npc = self.db.get_npc(foe.get("npc_id", "")) or {}
            speaker, fx = npc.get("voice_speaker", ""), npc.get("voice_fx", "none")
            if not speaker:
                speaker, _, fx = self.pick_voice_for_npc(campaign_id, foe["name"])
            hp_max = int(npc.get("hp_max") or foe.get("hp_max", 9))
            combat["combatants"].append({
                "id": foe.get("npc_id") or new_id("enemy"), "kind": "enemy", "name": foe["name"], "role": foe.get("role", "Ennemi"),
                "initiative": 0, "hp": int(npc.get("hp") or hp_max), "hp_max": hp_max, "ac": int(foe.get("ac", 12)),
                "attack_bonus": int(foe.get("attack_bonus", 3)), "damage_dice": foe.get("damage_dice", "1d6+1"),
                "weapon": belongings.weapon(npc),
                "xp_reward": 40, "gold_reward": 0 if belongings.has_sheet(npc) else int(foe.get("gold_reward", 10)),
                "loot": [], "voice_speaker": speaker,
                "innocent": bool(foe.get("innocent")),
                "voice_fx": fx, "defending": False, "alive": True, "location_id": camp.get("current_location_id", "")})
            notes.append(f"⚔️ {foe['name']} entre dans le combat (PV {hp_max}, CA {foe.get('ac', 12)}).")
        if notes:
            self._ensure_map(camp, combat)
            combat["log"] = (combat.get("log") or [])[-20:] + notes
            self.db.update_campaign(campaign_id, {"combat": combat})
        return [], notes

    def avengers(self, campaign_id: str, names: Any, narration: str, opened_by: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Hors combat, des complices que le MJ vient de montrer prennent les armes après un acte grave."""
        known = {n["name"].casefold() for n in self.db.list_npcs(campaign_id)}
        limit = len(self.db.list_players(campaign_id)) + 1
        foes = []
        for raw in names if isinstance(names, list) else []:
            name = " ".join(str(raw.get("name") if isinstance(raw, dict) else raw or "").split())[:60]
            if (len(name) >= 4 and name.casefold() in (narration or "").casefold() and not self._is_hero(campaign_id, name)
                    and not any(name.casefold() in k for k in known) and len(foes) < limit):
                foes.append({"name": name[0].upper() + name[1:], "hp_max": 9, "ac": 12, "attack_bonus": 3, "damage_dice": "1d6+1"})
        return self.enlist(campaign_id, foes, "Les complices ripostent", opened_by) if foes else ([], [])

    def join_combat(self, campaign_id: str, names: list[Any], narration: str) -> list[str]:
        """Un adversaire que le MJ vient de faire surgir dans le récit entre réellement dans le combat."""
        camp = self.db.get_campaign(campaign_id) or {}
        combat = copy.deepcopy(camp.get("combat") or {})
        if not combat.get("active") or not isinstance(names, list):
            return []
        order, notes = combat["combatants"], []
        npcs = self.db.list_npcs(campaign_id)
        limit = sum(c["kind"] == "player" for c in order) + 2
        for raw in names:
            name = " ".join(str(raw.get("name") if isinstance(raw, dict) else raw or "").split())[:60]
            standing = sum(c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0 for c in order)
            if (len(name) < 4 or standing >= limit or self._is_hero(campaign_id, name) or name.casefold() not in (narration or "").casefold()
                    or any(name.casefold() in c["name"].casefold() or c["name"].casefold() in name.casefold() for c in order)
                    or any(name.casefold() in n["name"].casefold() for n in npcs)):
                continue
            speaker, _, fx = self.pick_voice_for_npc(campaign_id, name)
            order.append({
                "id": new_id("enemy"), "kind": "enemy", "name": name[0].upper() + name[1:], "role": "Ennemi",
                "initiative": 0, "hp": 9, "hp_max": 9, "ac": 12, "attack_bonus": 3, "damage_dice": "1d6+1",
                "xp_reward": 40, "gold_reward": 10, "loot": [], "voice_speaker": speaker, "voice_fx": fx,
                "defending": False, "alive": True, "location_id": camp.get("current_location_id", "")})
            notes.append(f"⚔️ {order[-1]['name']} entre dans le combat (PV 9, CA 12).")
        if notes:
            self._ensure_map(camp, combat)
            combat["log"] = (combat.get("log") or [])[-20:] + notes
            self.db.update_campaign(campaign_id, {"combat": combat})
        return notes

    def _run_leading_enemy_turns(self, campaign_id: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Exécute automatiquement les tours des ennemis jusqu'au prochain joueur vivant."""
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return [], []
        combat = copy.deepcopy(camp.get("combat") or {"active": False})
        if not combat.get("active"):
            return [], []

        rolls: list[dict[str, Any]] = []
        notes: list[str] = self._note_losses(combat)
        combatants = combat.get("combatants") or []
        if not combatants:
            return [], []

        self._ensure_map(camp, combat)
        safety = len(combatants) + 2
        while combat.get("active") and safety > 0:
            safety -= 1
            idx = int(combat.get("turn_index", 0)) % len(combatants)
            actor = combatants[idx]
            if not actor.get("alive", True) or actor.get("hp", 0) <= 0:
                self._advance_turn_index(combat)
                continue
            if actor["kind"] == "player":
                break
            if actor["id"] in self.captives(campaign_id):
                notes.append(f"🔗 {actor['name']} est maîtrisé et ne peut pas agir.")
                self._advance_turn_index(combat)
                continue

            # C'est le tour d'un ennemi : choisir un PJ vivant
            living_players = [c for c in combatants if c["kind"] == "player" and c.get("alive", True) and c["hp"] > 0
                              and not c.get("yielded")]
            if not living_players:
                break
            reach = battle_map.foe_range(actor)
            close = any(battle_map.distance(battle_map.pos(actor), battle_map.pos(c)) <= reach for c in living_players)
            s_rolls, s_notes, stuck = spellcraft.foe_turn(self, combat, actor, close)
            rolls.extend(s_rolls)
            notes.extend(s_notes)
            if stuck:
                self._advance_turn_index(combat)
                continue
            m_rolls, m_notes, busy = self._morale(campaign_id, combat, actor, living_players)
            rolls.extend({**r, "side": "enemy"} for r in m_rolls)
            notes.extend(m_notes)
            if busy:
                ended, end_notes = self._check_combat_victory_or_defeat(campaign_id, combat)
                notes.extend(end_notes)
                if ended:
                    break
                self._advance_turn_index(combat)
                continue
            # Il vise le héros le plus vite atteint, avance vers lui, et ne frappe que s'il est à portée.
            routes = {c["id"]: battle_map.approach(combat, actor, c, reach) for c in living_players}
            target_c = min(living_players, key=lambda c: 999 if routes[c["id"]] is None else len(routes[c["id"]]))
            steps = battle_map.toward(combat, actor, routes[target_c["id"]] or [], spellcraft.foe_speed(actor))
            if steps:
                actor["x"], actor["y"] = steps[-1]
            gap = battle_map.distance(battle_map.pos(actor), battle_map.pos(target_c))
            if steps or gap > reach:
                notes.append(f"👣 {actor['name']} " + (f"avance de {battle_map.meters(len(steps))} vers" if steps else "cherche un passage vers")
                             + f" {target_c['name']}" + (f" (encore à {battle_map.meters(gap)})." if gap > reach else "."))
            if gap <= reach:
                a_rolls, a_notes = self._enemy_attack(campaign_id, actor, target_c, combat)
                rolls.extend(a_rolls)
                notes.extend(a_notes)

            ended, end_notes = self._check_combat_victory_or_defeat(campaign_id, combat)
            notes.extend(end_notes)
            if ended:
                break
            self._advance_turn_index(combat)

        combat["log"] = (combat.get("log") or [])[-20:] + notes
        self.db.update_campaign(campaign_id, {"combat": combat})
        return rolls, notes + spellcraft.expire(self, campaign_id)

    def _check_combat_victory_or_defeat(self, campaign_id: str, combat: dict[str, Any]) -> tuple[bool, list[str]]:
        combatants = combat.get("combatants") or []
        captives = self.captives(campaign_id)
        for c in combatants:
            c["held_by"] = captives.get(c["id"], {}).get("by_name", "")
        living_enemies = [c for c in combatants if c["kind"] == "enemy" and c.get("alive", True) and c["hp"] > 0
                          and not c["held_by"]]
        living_players = [c for c in combatants if c["kind"] == "player" and c.get("alive", True) and c["hp"] > 0
                          and not c.get("yielded")]

        if not living_enemies:
            combat["active"] = False
            if combat.get("encounter_key"):
                meta = (self.db.get_campaign(campaign_id) or {}).get("director_meta") or {}
                done = meta.setdefault("encounters_won", [])
                if combat["encounter_key"] not in done:
                    done.append(combat["encounter_key"])
                    self.db.update_campaign(campaign_id, {"director_meta": meta})
                    if flag := (meta.get("win_flags") or {}).get(combat["encounter_key"]):
                        self.director.set_flag(campaign_id, flag, source="combat")  # Le passage est ouvert par les armes.
            worthy = [c for c in combatants if c["kind"] == "enemy" and not c.get("innocent")]
            total_xp = sum(int(c.get("xp_reward", 35)) for c in worthy)
            total_gold = sum(int(c.get("gold_reward", 8)) for c in worthy if not c.get("fled"))
            players = self.db.list_players(campaign_id)
            notes = [f"🏆 VICTOIRE ! Tous les ennemis sont vaincus, en fuite ou maîtrisés (+{total_xp} XP et +{total_gold} pièces d'or partagés)."
                     if worthy else "🩶 Plus personne ne résiste. S'en prendre à qui ne menaçait pas le groupe ne rapporte rien."]
            bodies = [n["name"] for c in combatants if c["kind"] == "enemy" and not c.get("fled")
                      and (n := self.db.get_npc(c["id"])) and not n["is_alive"] and belongings.listing(n)]
            if bodies:
                notes.append(f"🎒 À terre avec ses affaires : {', '.join(bodies)}. Pour les prendre : « je fouille le corps ».")
            if players:
                xp_each = max(10, total_xp // len(players)) if worthy else 0
                gold_each = total_gold // len(players)
                for p in players:
                    new_xp = int(p["xp"]) + xp_each
                    new_lvl = int(p["level"])
                    new_hp_max = int(p["hp_max"])
                    downed = int(p["hp"]) <= 0
                    new_hp = 1 if downed else int(p["hp"])
                    if downed:
                        notes.append(f"💫 {p['name']} reprend connaissance.")
                    # Montée de niveau tous les 150 XP * niveau
                    grown: dict[str, Any] = {}
                    while new_xp >= new_lvl * 150:
                        new_xp -= new_lvl * 150
                        new_lvl += 1
                        gain, learned = srd.level_up({**p, **grown}, new_lvl)
                        new_hp_max += gain.pop("hp_gain")
                        grown.update(gain)
                        new_hp = new_hp_max
                        notes.append(f"✨ {p['name']} passe au Niveau {new_lvl} ! (PV max : {new_hp_max})")
                        notes.extend(learned)
                    self.db.update_player(
                        p["id"],
                        {
                            **grown,
                            "xp": new_xp,
                            "level": new_lvl,
                            "hp_max": new_hp_max,
                            "hp": new_hp,
                            "gold": int(p["gold"]) + gold_each,
                            "conditions": [c for c in (p.get("conditions") or []) if c != "Inconscient"],
                        },
                    )
            return True, notes

        if not living_players and any(c.get("yielded") for c in combatants):
            combat["active"] = False
            captors = ", ".join(c["name"] for c in living_enemies[:3])
            return True, ["🏳️ Le combat cesse.", *self.imprison(
                campaign_id, [c["id"] for c in combatants if c["kind"] == "player"], captors)]

        if not living_players:
            combat["active"] = False
            if ending.fatal(self.db, campaign_id):
                return True, ["☠️ DÉFAITE ! Tous les héros sont morts."]
            notes = ["☠️ DÉFAITE ! Tous les aventuriers s'effondrent. Le combat est perdu, l'histoire continue."]
            notes.extend(self.revive_downed(campaign_id))
            # La défaite doit coûter quelque chose : le MJ est obligé d'en raconter le prix.
            foes = ", ".join(c["name"] for c in living_enemies[:3])
            meta = copy.deepcopy((self.db.get_campaign(campaign_id) or {}).get("director_meta") or {})
            meta["pending_events"] = (list(meta.get("pending_events") or []) + [
                f"[DÉFAITE] Vaincus par {foes}, les héros se réveillent à 1 PV. Montre le prix concret de cette "
                "défaite (capture, ennemi enfui avec son but, allié en danger). N'annule pas la défaite."
            ])[-4:]
            self.db.update_campaign(campaign_id, {"director_meta": meta})
            return True, notes

        return False, []

    # ---------- Objets / Consommables ----------
    def use_consumable(
        self, campaign_id: str, player_id: str, item_hint: str = "", target_hint: str | None = None
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Utilise un consommable sur soi, ou sur un compagnon désigné par `target_hint` (id ou nom)."""
        player = self.db.get_player(player_id)
        if not player:
            return [], []
        if idle := self._healthy(campaign_id, player, item_hint, target_hint):
            return [], [idle]
        patient = player
        if target_hint:
            low_t = target_hint.lower().strip()
            patient = next((p for p in self.db.list_players(campaign_id)
                            if p["id"].lower() == low_t or p["name"].lower() == low_t), player)
        inv = copy.deepcopy(player.get("inventory") or [])
        target_idx = -1
        low = (item_hint or "").lower().strip()
        for i, item in enumerate(inv):
            if item.get("kind") == "consumable" and int(item.get("quantity", 1)) > 0:
                if not low or low in (item.get("name") or "").lower():
                    target_idx = i
                    break
        if target_idx == -1:
            return [], [f"{player['name']} ne possède pas de consommable correspondant ({item_hint or 'potion'})."]

        item = inv[target_idx]
        rolls: list[dict[str, Any]] = []
        notes: list[str] = []

        if item.get("heal"):
            heal_roll = roll_expression(item["heal"], label=f"Soin — {item['name']}", rng=self.rng)
            rolls.append(heal_roll.to_dict())
            old_hp = int(patient["hp"])
            new_hp = min(int(patient["hp_max"]), old_hp + heal_roll.total)
            conds = [c for c in (patient.get("conditions") or []) if c != "Inconscient"]
            self.db.update_player(patient["id"], {"hp": new_hp, "conditions": conds})
            if patient["id"] == player["id"]:
                notes.append(f"🧪 {player['name']} utilise {item['name']} et récupère {new_hp - old_hp} PV ({new_hp}/{player['hp_max']} PV).")
            else:
                notes.append(f"🧪 {player['name']} soigne {patient['name']} avec {item['name']} : +{new_hp - old_hp} PV ({new_hp}/{patient['hp_max']} PV).")
        else:
            notes.append(f"🎒 {player['name']} utilise {item['name']}.")

        item["quantity"] = int(item.get("quantity", 1)) - 1
        if item["quantity"] <= 0:
            inv.pop(target_idx)
        self.db.update_player(player["id"], {"inventory": inv})
        return rolls, notes

    # ---------- Horloge fictionnelle en minutes (selon l'activité en jeu, pas le temps IRL) ----------
    def advance_world_minutes(
        self,
        campaign_id: str,
        elapsed_minutes: int,
        *,
        in_combat: bool = False,
        longest: int = 720,
    ) -> tuple[int, int, list[str]]:
        """Avance l'horloge du monde selon la durée fictionnelle de l'action.

        - En combat actif : plafonné strictement à 1 min/tour (même si les joueurs réfléchissent 10 min IRL).
        - Hors combat : borné [0, 720] min (jusqu'à 12 h d'un coup pour un long voyage ou une nuit).
        - Retourne `(applied_minutes, clock_hour_ticks, facts)` où `clock_hour_ticks` compte les tranches
          de 60 minutes cumulées pour faire avancer les Horloges de Menace temporelles.
        """
        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return 0, 0, []

        raw_m = max(0, int(elapsed_minutes or 0))
        applied = min(1, raw_m) if in_combat else min(longest, raw_m)
        if applied <= 0:
            return 0, 0, []

        old_day = int(camp.get("day", 1))
        old_min = int(camp.get("world_minutes", 1110))
        old_tod = camp.get("time_of_day", minutes_to_time_of_day(old_min))

        total_min = old_min + applied
        day_delta, new_min = divmod(total_min, 1440)
        new_day = old_day + day_delta
        new_tod = minutes_to_time_of_day(new_min)

        acc = int(camp.get("clock_time_accumulator", 0)) + applied
        hour_ticks, rem_acc = divmod(acc, 60)

        self.db.update_campaign(
            campaign_id,
            {
                "day": new_day,
                "world_minutes": new_min,
                "time_of_day": new_tod,
                "clock_time_accumulator": rem_acc,
            },
        )

        facts: list[str] = []
        # N'afficher la bannière temps que si >= 10 min ou changement de tranche/jour
        if applied >= 10 or new_tod != old_tod or new_day != old_day:
            facts.append(
                f"⏳ +{format_duration_fr(applied)} en jeu → Jour {new_day}, {format_world_clock(new_min)} ({new_tod})."
            )
        facts.extend(self.director.advance_exposure(campaign_id, applied))
        facts.extend(spellcraft.expire(self, campaign_id))
        return applied, hour_ticks, facts

    # ---------- Déplacements ----------
    def can_travel(self, campaign_id: str, location_id: str) -> tuple[bool, str]:
        """Un lieu est accessible par une sortie directe, ou par un chemin de lieux déjà découverts."""
        camp = self.db.get_campaign(campaign_id) or {}
        places = {l["id"]: l for l in self.db.list_locations(campaign_id)}
        target = places.get(location_id)
        here = places.get(camp.get("current_location_id", ""))
        if not target:
            return False, "Lieu introuvable."
        if self.director.is_sealed(campaign_id, target):
            return False, "Aucun passage ouvert ne mène là pour l'instant."
        links: dict[str, set[str]] = {lid: set() for lid in places}
        for lid, place in places.items():
            for other in place.get("connections") or []:
                if other in places:
                    links[lid].add(other)
                    links[other].add(lid)
        if not here or not links[here["id"]]:
            return True, ""
        seen, queue = {here["id"]}, [here["id"]]
        while queue:
            for nxt in links[queue.pop(0)] - seen:
                if nxt == location_id:
                    return True, ""
                seen.add(nxt)
                if places[nxt]["discovered"]:
                    queue.append(nxt)
        return False, f"Aucun chemin connu ne part de {here['name']} vers cet endroit."

    def find_location(self, campaign_id: str, hint: str) -> dict[str, Any] | None:
        """Retrouve un lieu par identifiant, nom exact, puis morceau de nom sans ambiguïté."""
        low = (hint or "").strip().lower()
        if not low:
            return None
        locs = self.db.list_locations(campaign_id)
        exact = next((l for l in locs if low in (l["id"].lower(), l["name"].lower())), None)
        if exact:
            return exact
        close = [l for l in locs if len(low) >= 4 and low in l["name"].lower()]
        return close[0] if len(close) == 1 else None

    # ---------- Mutations d'état issues de la Phase 1 du MJ ----------
    def apply_gm_intents(
        self,
        campaign_id: str,
        actor_player_id: str | None,
        plan: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Applique de manière déterministe les intentions du MJ Phase 1."""
        rolls: list[dict[str, Any]] = []
        facts: list[str] = []

        camp = self.db.get_campaign(campaign_id)
        if not camp:
            return rolls, facts

        # 1. Jets de compétence demandés
        for chk in plan.get("skill_checks") or []:
            if not isinstance(chk, dict):
                continue
            pid = chk.get("player_id") or actor_player_id
            r, txt = self.execute_skill_check(
                campaign_id=campaign_id,
                player_id=pid,
                stat=chk.get("stat", "DEX"),
                skill=chk.get("skill", ""),
                dc=_to_int(chk.get("dc"), 12),
                mode=chk.get("mode", "normal"),
                reason="",  # Écrit par le modèle, il dévoilait parfois ce que le jet devait révéler.
            )
            rolls.append(r)
            facts.append(txt)

        # 2. Actions de combat si combat actif
        combat = camp.get("combat") or {"active": False}
        combat_action = plan.get("combat_action")
        if combat.get("active") and isinstance(combat_action, dict) and combat_action.get("type"):
            pid = combat_action.get("player_id") or actor_player_id
            if pid:
                c_rolls, c_notes = self.execute_player_combat_action(
                    campaign_id=campaign_id,
                    player_id=pid,
                    action=combat_action.get("type", "attack"),
                    target_hint=combat_action.get("target"),
                    weapon_or_item=combat_action.get("weapon_or_item", ""),
                    mode=combat_action.get("mode", "normal"),
                )
                rolls.extend(c_rolls)
                facts.extend(c_notes)

        # 3. Déclenchement d'un nouveau combat
        start_c = plan.get("start_combat")
        if not combat.get("active") and isinstance(start_c, dict) and start_c.get("enemies"):
            _, c_rolls, c_notes = self.start_combat(
                campaign_id=campaign_id,
                enemies=start_c.get("enemies", []),
                reason=start_c.get("reason", "Embuscade !"),
                first=start_c.get("first", ""),
                opened_by=start_c.get("opened_by", ""),
            )
            rolls.extend(c_rolls)
            facts.extend(c_notes)

        # 4. Nouveaux lieux découverts, avant le déplacement : le groupe peut s'y rendre dans le même tour
        for nloc in plan.get("new_locations") or []:
            if isinstance(nloc, dict) and nloc.get("name") and not self.find_location(campaign_id, str(nloc["name"])):
                created = self.db.upsert_location(
                    campaign_id,
                    {
                        "name": nloc["name"],
                        "description": nloc.get("description", ""),
                        "atmosphere": nloc.get("atmosphere", ""),
                        "danger_level": max(1, min(5, _to_int(nloc.get("danger_level"), 2))),
                        "connections": nloc.get("connections") or [camp.get("current_location_id", "")],
                        "discovered": True,
                    },
                )
                facts.append(f"🧭 Nouveau lieu découvert : {created['name']}.")

        # 5. Déplacement de lieu
        move_to = plan.get("move_to_location")
        if isinstance(move_to, str) and move_to.strip():
            found = self.find_location(campaign_id, move_to)
            if found and found["id"] != camp.get("current_location_id"):
                self.bring_captives(campaign_id, found["id"])
                guide.gather(self, campaign_id, found["id"])
                self.db.update_campaign(campaign_id, {"current_location_id": found["id"]})
                self.db.upsert_location(campaign_id, {**found, "discovered": True})
                facts.append(f"🗺️ Le groupe se rend à : {found['name']}.")
                facts.extend(self.director.pass_scene(campaign_id, camp.get("current_location_id", ""), found["id"]))
                facts.extend(self.director.track_numbered_room_move(campaign_id, found["id"]))
                facts.extend(self.director.sync_graph(campaign_id))

        # 6. Nouveaux PNJ rencontrés (voix assignée automatiquement !)
        cur_loc_id = (self.db.get_campaign(campaign_id) or camp).get("current_location_id", "")
        existing_npcs = self.db.list_npcs(campaign_id)
        for nnpc in plan.get("new_npcs") or []:
            if not isinstance(nnpc, dict) or not nnpc.get("name"):
                continue
            already = next((x for x in existing_npcs if x["name"].lower() == nnpc["name"].lower()), None)
            if already and not already["is_alive"]:
                continue
            if already:
                self.db.update_npc(already["id"], {"location_id": cur_loc_id, "met_by_party": True})
                continue
            sp, style, fx = self.pick_voice_for_npc(
                campaign_id, f"{nnpc['name']} {nnpc.get('role', '')} {nnpc.get('personality', '')}"
            )
            created_npc = self.db.upsert_npc(
                campaign_id,
                {
                    "name": nnpc["name"],
                    "role": nnpc.get("role", "Inconnu"),
                    "location_id": cur_loc_id,
                    "personality": nnpc.get("personality", ""),
                    "motivations": nnpc.get("motivations", nnpc.get("ce_qu_il_veut", "")),
                    "knows": nnpc.get("knows", nnpc.get("ce_qu_il_sait", "")),
                    "secrets": nnpc.get("secrets", nnpc.get("ce_qu_il_cache", "")),
                    "crack_condition": nnpc.get("crack_condition", nnpc.get("condition_craquage", "")),
                    "relation": max(-100, min(100, _to_int(nnpc.get("relation")))),
                    "mood": nnpc.get("mood", "Neutre"),
                    "met_by_party": True,
                    "voice_speaker": sp,
                    "voice_style": nnpc.get("voice_style") or style,
                    "voice_fx": fx,
                    "avatar_color": self.rng.choice(AVATAR_PALETTE),
                },
            )
            existing_npcs.append(created_npc)
            facts.append(f"👤 Nouveau PNJ en scène : {created_npc['name']} ({created_npc['role']}).")

        # 7. Changements de relation / humeur PNJ
        for rchg in plan.get("npc_updates") or []:
            if not isinstance(rchg, dict):
                continue
            hint = (rchg.get("npc_id") or rchg.get("name") or "").lower().strip()
            target_npc = next(
                (n for n in existing_npcs if n["id"].lower() == hint or (hint and hint in n["name"].lower())),
                None,
            )
            if not target_npc or not target_npc["is_alive"]:
                continue
            patch: dict[str, Any] = {"met_by_party": True}
            if "relation_delta" in rchg:
                delta = max(-30, min(30, _to_int(rchg["relation_delta"])))
                new_rel = max(-100, min(100, int(target_npc["relation"]) + delta))
                patch["relation"] = new_rel
                if delta != 0:
                    facts.append(
                        f"💬 Relation avec {target_npc['name']} : {'+' if delta > 0 else ''}{delta} "
                        f"({new_rel}, {relation_label(new_rel)})."
                    )
            if rchg.get("mood"):
                patch["mood"] = str(rchg["mood"])[:40]
            self.db.update_npc(target_npc["id"], patch)

        # 8. Variations PV / Or / Inventaire. En combat, seuls les dés du moteur touchent aux PV.
        fighting = bool(((self.db.get_campaign(campaign_id) or camp).get("combat") or {}).get("active"))
        for pchg in plan.get("player_updates") or []:
            if not isinstance(pchg, dict):
                continue
            pid = pchg.get("player_id") or actor_player_id
            p = self.db.get_player(pid) if pid else None
            if not p or p["campaign_id"] != campaign_id or pid != actor_player_id:
                continue
            patch = {}
            hp_delta = max(-30, min(30, _to_int(pchg.get("hp_delta"))))
            if hp_delta and not fighting:
                new_hp = max(0, min(int(p["hp_max"]), int(p["hp"]) + hp_delta))
                conds = [c for c in (p.get("conditions") or []) if c != "Inconscient"]
                if new_hp == 0:
                    conds.append("Inconscient")
                if new_hp != int(p["hp"]):
                    patch["hp"], patch["conditions"] = new_hp, conds
                    facts.append(f"❤️ {p['name']} : {new_hp - int(p['hp']):+d} PV ({new_hp}/{p['hp_max']}).")
            gold_delta = _to_int(pchg.get("gold_delta"))
            if gold_delta:
                gold_delta = min(MAX_GOLD_GAIN, gold_delta)
                if int(p["gold"]) + gold_delta < 0:
                    facts.append(f"🪙 {p['name']} n'a pas assez d'or ({p['gold']} pour {-gold_delta}) : la dépense est refusée.")
                else:
                    patch["gold"] = int(p["gold"]) + gold_delta
                    facts.append(f"🪙 {p['name']} : {gold_delta:+d} or (total : {patch['gold']}).")
            inv = copy.deepcopy(p.get("inventory") or [])
            inv_changed = False
            if isinstance(pchg.get("add_item"), dict) and pchg["add_item"].get("name"):
                it = pchg["add_item"]
                inv.append(
                    {
                        "id": new_id("item"),
                        "name": it["name"],
                        "kind": it.get("kind", "misc"),
                        "quantity": max(1, min(99, _to_int(it.get("quantity"), 1))),
                        "damage": it.get("damage", ""),
                        "stat": it.get("stat", "FOR"),
                        "heal": it.get("heal", ""),
                        "description": it.get("description", ""),
                        "equipped": False,
                    }
                )
                inv_changed = True
                facts.append(f"🎒 {p['name']} obtient : {it['name']}.")
            if isinstance(pchg.get("remove_item"), str) and pchg["remove_item"].strip():
                rem = pchg["remove_item"].strip().lower()
                for idx_i, it in enumerate(inv):
                    if rem in (it.get("name") or "").lower():
                        it["quantity"] = int(it.get("quantity", 1)) - 1
                        if it["quantity"] <= 0:
                            inv.pop(idx_i)
                        inv_changed = True
                        facts.append(f"🎒 {p['name']} perd/utilise : {it['name']}.")
                        break
            if inv_changed:
                patch["inventory"] = inv
            if patch:
                self.db.update_player(p["id"], patch)

        # 9. Quêtes
        for qu in plan.get("quest_updates") or []:
            if not isinstance(qu, dict) or not qu.get("title"):
                continue
            existing_q = self.db.list_quests(campaign_id)
            match_q = next((q for q in existing_q if q["title"].lower() == qu["title"].lower()), None)
            if match_q:
                self.db.upsert_quest(
                    campaign_id,
                    {
                        **match_q,
                        "status": qu.get("status", match_q["status"]),
                        "description": qu.get("description") or match_q["description"],
                        "objectives": qu.get("objectives") or match_q["objectives"],
                    },
                )
                facts.append(f"📜 Quête mise à jour : {match_q['title']} ({qu.get('status', match_q['status'])}).")
            else:
                created_q = self.db.upsert_quest(
                    campaign_id,
                    {
                        "title": qu["title"],
                        "description": qu.get("description", ""),
                        "status": qu.get("status", "active"),
                        "objectives": qu.get("objectives", []),
                        "reward": qu.get("reward", ""),
                        "giver_npc_id": IMPROVISED_QUEST,
                    },
                )
                facts.append(f"📜 Nouvelle quête : {created_q['title']}.")

        # 10. Horloge du monde (temps fictionnel interprété en minutes, plafonné à 1 min/tour en combat)
        combat_active = bool((self.db.get_campaign(campaign_id) or camp).get("combat", {}).get("active"))
        elapsed_raw = plan.get("elapsed_minutes")
        if elapsed_raw is not None:
            try:
                mins = int(elapsed_raw)
            except Exception:
                mins = 0
            if mins > 0:
                _, _ticks, t_facts = self.advance_world_minutes(campaign_id, mins, in_combat=combat_active)
                facts.extend(t_facts)
        elif plan.get("advance_time"):
            # Compatibilité ascendante si le LLM émet encore l'ancien booléen `advance_time: true`
            fallback_mins = 1 if combat_active else 180
            _, _ticks, t_facts = self.advance_world_minutes(campaign_id, fallback_mins, in_combat=combat_active)
            facts.extend(t_facts)

        return rolls, facts
