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


def format_clock_bar(filled: int, maximum: int) -> str:
    f = max(0, min(maximum, int(filled)))
    m = max(1, int(maximum))
    return f"[{'■' * f}{'□' * (m - f)} {f}/{m}]"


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
        cur_loc_id = camp.get("current_location_id", "")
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
        facts = [f"🗝️ Secret percé — {target['name']} : {target.get('secrets') or 'vérité révélée'}."]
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
        meta = camp.get("director_meta") or {}
        rule = meta.get("exposure_clock")
        if not rule or camp["current_location_id"] not in rule["locations"]:
            return []
        clock = self.db.get_threat_clock_by_key(campaign_id, rule["key"])
        if not clock or clock["status"] != "active":
            return []
        total = min(rule["minutes"], rule.get("elapsed", 0) + minutes)
        rule["elapsed"] = total
        due = total * clock["segments_max"] // rule["minutes"] - clock["segments_filled"]
        facts = []
        while due > 0:
            _, notes, events = self.tick_clock(campaign_id, clock["id"], min(4, due),
                                               reason=f"{total} min d’exposition", exposure=True)
            facts.extend(notes)
            meta["pending_events"] = (meta.get("pending_events", []) + events)[-4:]
            due -= 4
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
                  if c["status"] == "active" and "exposure" not in c["advance_on"]]
        for c in clocks:
            if trigger in (c.get("advance_on") or []):
                return c
        if trigger == "stagnation" and clocks:
            return clocks[0]
        return None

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
            if r.get("success") is False:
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
        reserved = {flag for node in self.db.list_story_nodes(campaign_id)
                    for flag in node.get("unlock_flags", [])}
        for fl in plan.get("flags_set") or []:
            if isinstance(fl, dict):
                fkey = str(fl.get("key") or fl.get("flag") or "")
                flabel = str(fl.get("label") or "")
            else:
                fkey = str(fl or "")
                flabel = ""
            if fkey.strip() and slugify_key(fkey) not in reserved:
                is_new, f_facts = self.set_flag(campaign_id, fkey, label=flabel, source="gm_state")
                if is_new:
                    progress = True
                    facts.extend(f_facts)

        # 4. Nœuds résolus
        for nref in plan.get("nodes_resolved") or []:
            ref_str = nref.get("key", "") if isinstance(nref, dict) else str(nref or "")
            node_obj, n_facts = self.resolve_node(campaign_id, ref_str)
            if node_obj and n_facts:
                progress = True
                facts.extend(n_facts)

        # 5. Ticks explicites d'horloges
        for ct in plan.get("clocks_tick") or []:
            if not isinstance(ct, dict):
                continue
            cref = str(ct.get("clock") or ct.get("key") or ct.get("id") or "")
            delta = int(ct.get("delta", 1))
            reason = str(ct.get("reason") or "")
            if cref:
                _, c_facts, c_ev = self.tick_clock(campaign_id, cref, delta=delta, reason=reason)
                facts.extend(c_facts)
                director_events.extend(c_ev)

        facts.extend(self.sync_graph(campaign_id))
        return facts, director_events, progress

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

        if made_progress or in_combat:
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
    ) -> str:
        """Construit un briefing Directeur d'Histoire ultra-compact pour Qwen 4 (zéro slop)."""
        director = snapshot.get("director") or {}
        nodes = director.get("nodes") or []
        clocks = director.get("clocks") or []
        flags = director.get("flags") or []
        cur_loc = snapshot.get("current_location") or {}
        cur_loc_id = cur_loc.get("id", "")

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
                    clue_strs.append(f"[{c.get('id', '?')}] {c.get('text', '')}{dc_info}")
                lines.append("  Indices à découvrir ici : " + " ; ".join(clue_strs))
            enc = n.get("encounter") or {}
            if isinstance(enc, dict) and enc.get("enemies"):
                en_specs = []
                for e in enc["enemies"][:3]:
                    en_specs.append(
                        f"{e.get('name', 'Ennemi')}:{e.get('hp_max', 14)}:{e.get('ac', 12)}:{e.get('attack_bonus', 3)}:{e.get('damage_dice', '1d6+1')}"
                    )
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
