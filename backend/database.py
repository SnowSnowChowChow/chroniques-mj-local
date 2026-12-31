"""Couche de persistance SQLite pour Chroniques (campagnes, PJ, PNJ, lieux, quêtes, journal, mémoire)."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH
from .voice_bank import voice_bank


def new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:10]
    return f"{prefix}_{uid}" if prefix else uid


def _jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _jload(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    genre TEXT NOT NULL,
    tone TEXT NOT NULL,
    pitch TEXT NOT NULL,
    world_lore TEXT NOT NULL DEFAULT '',
    gm_secret_plot TEXT NOT NULL DEFAULT '',
    current_location_id TEXT NOT NULL DEFAULT '',
    day INTEGER NOT NULL DEFAULT 1,
    time_of_day TEXT NOT NULL DEFAULT 'Crépuscule',
    world_minutes INTEGER NOT NULL DEFAULT 1110,
    clock_time_accumulator INTEGER NOT NULL DEFAULT 0,
    weather TEXT NOT NULL DEFAULT 'Brume fraîche',
    campaign_recap TEXT NOT NULL DEFAULT '',
    recap_last_msg_count INTEGER NOT NULL DEFAULT 0,
    combat_json TEXT NOT NULL DEFAULT '{}',
    narrator_voice_json TEXT NOT NULL DEFAULT '{}',
    source_scenario TEXT NOT NULL DEFAULT '',
    director_meta_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS locations (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    atmosphere TEXT NOT NULL DEFAULT '',
    danger_level INTEGER NOT NULL DEFAULT 1,
    connections_json TEXT NOT NULL DEFAULT '[]',
    discovered INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    archetype TEXT NOT NULL DEFAULT 'Aventurier',
    race TEXT NOT NULL DEFAULT 'Humain',
    level INTEGER NOT NULL DEFAULT 1,
    xp INTEGER NOT NULL DEFAULT 0,
    hp INTEGER NOT NULL DEFAULT 20,
    hp_max INTEGER NOT NULL DEFAULT 20,
    ac INTEGER NOT NULL DEFAULT 12,
    gold INTEGER NOT NULL DEFAULT 25,
    stats_json TEXT NOT NULL DEFAULT '{}',
    proficient_skills_json TEXT NOT NULL DEFAULT '[]',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    conditions_json TEXT NOT NULL DEFAULT '[]',
    backstory TEXT NOT NULL DEFAULT '',
    avatar_color TEXT NOT NULL DEFAULT '#d4a853',
    build_json TEXT NOT NULL DEFAULT '{}',
    look TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS npcs (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Habitant',
    location_id TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    motivations TEXT NOT NULL DEFAULT '',
    knows TEXT NOT NULL DEFAULT '',
    secrets TEXT NOT NULL DEFAULT '',
    crack_condition TEXT NOT NULL DEFAULT '',
    secret_revealed INTEGER NOT NULL DEFAULT 0,
    relation INTEGER NOT NULL DEFAULT 0,
    mood TEXT NOT NULL DEFAULT 'Neutre',
    hp INTEGER NOT NULL DEFAULT 15,
    hp_max INTEGER NOT NULL DEFAULT 15,
    ac INTEGER NOT NULL DEFAULT 11,
    attack_bonus INTEGER NOT NULL DEFAULT 3,
    damage_dice TEXT NOT NULL DEFAULT '1d6+1',
    is_alive INTEGER NOT NULL DEFAULT 1,
    met_by_party INTEGER NOT NULL DEFAULT 0,
    voice_speaker TEXT NOT NULL DEFAULT 'Uncle_Fu',
    voice_style TEXT NOT NULL DEFAULT '',
    voice_fx TEXT NOT NULL DEFAULT 'none',
    voice_ref_audio TEXT NOT NULL DEFAULT '',
    avatar_color TEXT NOT NULL DEFAULT '#7b9acc',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    gold INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS npc_dialogues (
    seq INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    npc_id TEXT NOT NULL REFERENCES npcs(id) ON DELETE CASCADE,
    player_name TEXT NOT NULL,
    utterance TEXT NOT NULL,
    reply TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dialogues ON npc_dialogues(campaign_id,npc_id,seq);

CREATE TABLE IF NOT EXISTS quests (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    objectives_json TEXT NOT NULL DEFAULT '[]',
    reward TEXT NOT NULL DEFAULT '',
    giver_npc_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    speaker_id TEXT NOT NULL DEFAULT '',
    speaker_name TEXT NOT NULL DEFAULT '',
    emotion TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    rolls_json TEXT NOT NULL DEFAULT '[]',
    audio_url TEXT NOT NULL DEFAULT '',
    audio_urls_json TEXT NOT NULL DEFAULT '[]',
    location_id TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'event',
    content TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 3,
    embedding_blob BLOB,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS story_nodes (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    node_key TEXT NOT NULL,
    title TEXT NOT NULL,
    location_id TEXT NOT NULL DEFAULT '',
    node_type TEXT NOT NULL DEFAULT 'scene',
    status TEXT NOT NULL DEFAULT 'locked',
    summary TEXT NOT NULL DEFAULT '',
    clues_json TEXT NOT NULL DEFAULT '[]',
    required_flags_json TEXT NOT NULL DEFAULT '[]',
    unlock_flags_json TEXT NOT NULL DEFAULT '[]',
    connected_nodes_json TEXT NOT NULL DEFAULT '[]',
    encounter_json TEXT NOT NULL DEFAULT '{}',
    gm_notes TEXT NOT NULL DEFAULT '',
    order_index INTEGER NOT NULL DEFAULT 0,
    UNIQUE(campaign_id, node_key)
);

CREATE TABLE IF NOT EXISTS threat_clocks (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    clock_key TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    segments_filled INTEGER NOT NULL DEFAULT 0,
    segments_max INTEGER NOT NULL DEFAULT 4,
    status TEXT NOT NULL DEFAULT 'active',
    hidden INTEGER NOT NULL DEFAULT 1,
    advance_on_json TEXT NOT NULL DEFAULT '["failed_roll","time_advance","stagnation"]',
    milestones_json TEXT NOT NULL DEFAULT '[]',
    trigger_event TEXT NOT NULL DEFAULT '',
    trigger_flag TEXT NOT NULL DEFAULT '',
    stop_flag TEXT NOT NULL DEFAULT '',
    UNIQUE(campaign_id, clock_key)
);

CREATE TABLE IF NOT EXISTS story_flags (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    flag_key TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY (campaign_id, flag_key)
);

CREATE TABLE IF NOT EXISTS social_facts (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'promise',
    actor_name TEXT NOT NULL DEFAULT '',
    target_npc_id TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    location_id TEXT NOT NULL DEFAULT '',
    witness_npc_ids_json TEXT NOT NULL DEFAULT '[]',
    heard_by_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS turn_undo (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    data BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_turn_undo_campaign ON turn_undo(campaign_id, seq);

CREATE TABLE IF NOT EXISTS voice_catalog (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    gender TEXT NOT NULL DEFAULT 'M',
    age_group TEXT NOT NULL DEFAULT 'adulte',
    age_years INTEGER NOT NULL DEFAULT 35,
    universes_json TEXT NOT NULL DEFAULT '["universel"]',
    species TEXT NOT NULL DEFAULT 'humain',
    accent TEXT NOT NULL DEFAULT 'francais_neutre',
    timbre TEXT NOT NULL DEFAULT '',
    physical_archetype TEXT NOT NULL DEFAULT '',
    archetype TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    default_fx TEXT NOT NULL DEFAULT 'none',
    f0_min REAL NOT NULL DEFAULT 80.0,
    f0_max REAL NOT NULL DEFAULT 160.0,
    f0_measured REAL NOT NULL DEFAULT 0.0,
    whisper_score REAL NOT NULL DEFAULT 0.0,
    instruct TEXT NOT NULL DEFAULT '',
    ref_text TEXT NOT NULL DEFAULT '',
    wav_path TEXT NOT NULL DEFAULT '',
    npz_path TEXT NOT NULL DEFAULT '',
    locked INTEGER NOT NULL DEFAULT 0,
    custom INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_locations_campaign ON locations(campaign_id);
CREATE INDEX IF NOT EXISTS idx_players_campaign ON players(campaign_id);
CREATE INDEX IF NOT EXISTS idx_npcs_campaign ON npcs(campaign_id);
CREATE INDEX IF NOT EXISTS idx_quests_campaign ON quests(campaign_id);
CREATE INDEX IF NOT EXISTS idx_messages_campaign ON messages(campaign_id, created_at);
CREATE INDEX IF NOT EXISTS idx_memories_campaign ON memories(campaign_id);
CREATE INDEX IF NOT EXISTS idx_story_nodes_campaign ON story_nodes(campaign_id, order_index);
CREATE INDEX IF NOT EXISTS idx_threat_clocks_campaign ON threat_clocks(campaign_id);
CREATE INDEX IF NOT EXISTS idx_story_flags_campaign ON story_flags(campaign_id);
CREATE INDEX IF NOT EXISTS idx_social_facts_campaign ON social_facts(campaign_id, created_at);
CREATE INDEX IF NOT EXISTS idx_voice_catalog_filters ON voice_catalog(gender, species, accent, locked);
"""


# Annulation de tour. Les tables d'état sont photographiées en entier ; les journaux, qui ne font que
# s'allonger, sont simplement raccourcis à la taille qu'ils avaient.
_UNDO_KEPT = 10
_TABLE = "table:"  # propriétaire d'un héros joué depuis le PC
_UNDO_STATE_TABLES = {
    "locations": "id", "players": "id", "npcs": "id", "quests": "id", "story_nodes": "id",
    "threat_clocks": "id", "social_facts": "id", "story_flags": "campaign_id, flag_key",
}
_UNDO_LOG_TABLES = ("messages", "memories", "npc_dialogues")
# Réglages de table, pas événements de jeu : une annulation n'y touche pas.
_UNDO_IGNORED = {
    "campaigns": {"narrator_voice_json", "title", "created_at"},
    "npcs": {"voice_speaker", "voice_style", "voice_fx", "voice_ref_audio", "avatar_color"},
    "players": {"owner"},
}


class Database:
    """Gestionnaire SQLite thread-safe."""

    def __init__(self, path: Path = DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.transaction() as conn:
            conn.executescript(SCHEMA_SQL)
            self._run_migrations(conn)

    def _run_migrations(self, conn: sqlite3.Connection) -> None:
        """Migrations idempotentes pour mettre à jour une base existante sans perte de données."""
        migrations = {
            "campaigns": [
                ("source_scenario", "TEXT NOT NULL DEFAULT ''"),
                ("director_meta_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("world_minutes", "INTEGER NOT NULL DEFAULT 1110"),
                ("clock_time_accumulator", "INTEGER NOT NULL DEFAULT 0"),
                ("campaign_recap", "TEXT NOT NULL DEFAULT ''"),
                ("recap_last_msg_count", "INTEGER NOT NULL DEFAULT 0"),
            ],
            "npcs": [
                ("knows", "TEXT NOT NULL DEFAULT ''"),
                ("crack_condition", "TEXT NOT NULL DEFAULT ''"),
                ("secret_revealed", "INTEGER NOT NULL DEFAULT 0"),
                ("inventory_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("gold", "INTEGER NOT NULL DEFAULT 0"),
                ("public_role", "TEXT NOT NULL DEFAULT ''"),
                ("role_reveal", "TEXT NOT NULL DEFAULT ''"),
                ("public_look", "TEXT NOT NULL DEFAULT ''"),
            ],
            "messages": [
                ("audio_urls_json", "TEXT NOT NULL DEFAULT '[]'"),
            ],
            "players": [
                ("owner", "TEXT NOT NULL DEFAULT ''"),
                ("build_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("look", "TEXT NOT NULL DEFAULT ''"),
                ("gender", "TEXT NOT NULL DEFAULT ''"),
            ],
        }
        for table, cols in migrations.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for col_name, col_def in cols:
                if col_name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    # ---------- Campagnes ----------
    def list_campaigns(self) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT c.*,
                       (SELECT COUNT(*) FROM players p WHERE p.campaign_id = c.id) AS player_count,
                       (SELECT COUNT(*) FROM messages m WHERE m.campaign_id = c.id) AS message_count
                FROM campaigns c
                ORDER BY c.updated_at DESC
                """
            ).fetchall()
            return [self._row_campaign(r) for r in rows]

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            return self._row_campaign(row) if row else None

    def create_campaign(self, data: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        cid = data.get("id") or new_id("camp")
        tod = data.get("time_of_day", "Crépuscule")
        default_min_map = {
            "Aube": 390,
            "Matin": 570,
            "Midi": 750,
            "Après-midi": 930,
            "Crépuscule": 1110,
            "Nuit": 1320,
        }
        w_min = int(data.get("world_minutes", default_min_map.get(tod, 1110)))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO campaigns (
                    id, title, genre, tone, pitch, world_lore, gm_secret_plot,
                    current_location_id, day, time_of_day, world_minutes, clock_time_accumulator,
                    weather, campaign_recap, recap_last_msg_count,
                    combat_json, narrator_voice_json, source_scenario, director_meta_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    data["title"],
                    data.get("genre", "Fantasy"),
                    data.get("tone", "Immersif"),
                    data.get("pitch", ""),
                    data.get("world_lore", ""),
                    data.get("gm_secret_plot", ""),
                    data.get("current_location_id", ""),
                    int(data.get("day", 1)),
                    tod,
                    w_min,
                    int(data.get("clock_time_accumulator", 0)),
                    data.get("weather", "Clair"),
                    data.get("campaign_recap", ""),
                    int(data.get("recap_last_msg_count", 0)),
                    _jdump(data.get("combat", {"active": False})),
                    _jdump(
                        data.get(
                            "narrator_voice",
                            {
                                "speaker": "Ryan",
                                "style": "Voix de narrateur de conte fantastique, grave, posée et expressive.",
                                "fx": "narrator",
                            },
                        )
                    ),
                    data.get("source_scenario", ""),
                    _jdump(data.get("director_meta", {})),
                    now,
                    now,
                ),
            )
        return self.get_campaign(cid)  # type: ignore[return-value]

    def update_campaign(self, campaign_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "title",
            "genre",
            "tone",
            "pitch",
            "world_lore",
            "gm_secret_plot",
            "current_location_id",
            "day",
            "time_of_day",
            "world_minutes",
            "clock_time_accumulator",
            "weather",
            "campaign_recap",
            "recap_last_msg_count",
            "source_scenario",
        }
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in allowed:
                sets.append(f"{k} = ?")
                vals.append(v)
            elif k == "combat":
                sets.append("combat_json = ?")
                vals.append(_jdump(v))
            elif k == "narrator_voice":
                sets.append("narrator_voice_json = ?")
                vals.append(_jdump(v))
            elif k == "director_meta":
                sets.append("director_meta_json = ?")
                vals.append(_jdump(v))
        if not sets:
            return self.get_campaign(campaign_id)
        sets.append("updated_at = ?")
        vals.append(time.time())
        vals.append(campaign_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE campaigns SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_campaign(campaign_id)

    def delete_campaign(self, campaign_id: str) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))

    def _row_campaign(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["combat"] = _jload(d.pop("combat_json", "{}"), {"active": False})
        d["narrator_voice"] = voice_bank.table_narrator(_jload(
            d.pop("narrator_voice_json", "{}"),
            {"speaker": "Ryan", "style": "Ton cinématique et posé", "fx": "narrator"},
        ))
        d["director_meta"] = _jload(d.pop("director_meta_json", "{}"), {})
        return d

    # ---------- Lieux ----------
    def list_locations(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM locations WHERE campaign_id = ? ORDER BY rowid", (campaign_id,)).fetchall()
            return [self._row_location(r) for r in rows]

    def get_location(self, location_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM locations WHERE id = ?", (location_id,)).fetchone()
            return self._row_location(row) if row else None

    def upsert_location(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        lid = data.get("id") or new_id("loc")
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO locations (id, campaign_id, name, description, atmosphere, danger_level, connections_json, discovered)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    description=excluded.description,
                    atmosphere=excluded.atmosphere,
                    danger_level=excluded.danger_level,
                    connections_json=excluded.connections_json,
                    discovered=excluded.discovered
                """,
                (
                    lid,
                    campaign_id,
                    data["name"],
                    data.get("description", ""),
                    data.get("atmosphere", ""),
                    int(data.get("danger_level", 1)),
                    _jdump(data.get("connections", [])),
                    1 if data.get("discovered", True) else 0,
                ),
            )
        return self.get_location(lid)  # type: ignore[return-value]

    def _row_location(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["connections"] = _jload(d.pop("connections_json", "[]"), [])
        d["discovered"] = bool(d["discovered"])
        return d

    # ---------- Joueurs ----------
    def list_players(self, campaign_id: str, everyone: bool = False) -> list[dict[str, Any]]:
        """Les héros du groupe. Dès qu'un joueur a pris le sien, ceux que personne ne joue sont hors de l'histoire.

        `everyone` : aussi ces héros sans joueur, pour les écrans où l'on choisit ou retire un héros.
        """
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM players WHERE campaign_id = ?", (campaign_id,)).fetchall()
            if not everyone:
                rows = [r for r in rows if r["owner"]] or rows
            return [self._row_player(r) for r in rows]

    def get_player(self, player_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM players WHERE id = ?", (player_id,)).fetchone()
            return self._row_player(row) if row else None

    def create_player(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or new_id("pj")
        stats = data.get("stats") or {"FOR": 12, "DEX": 12, "CON": 12, "INT": 12, "SAG": 12, "CHA": 12}
        hp_max = int(data.get("hp_max", 20))
        hp = int(data.get("hp", hp_max))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO players (
                    id, campaign_id, name, archetype, race, level, xp, hp, hp_max, ac, gold,
                    stats_json, proficient_skills_json, inventory_json, conditions_json, backstory, avatar_color, build_json, look, gender
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    campaign_id,
                    data["name"],
                    data.get("archetype", "Aventurier"),
                    data.get("race", "Humain"),
                    int(data.get("level", 1)),
                    int(data.get("xp", 0)),
                    hp,
                    hp_max,
                    int(data.get("ac", 12)),
                    int(data.get("gold", 25)),
                    _jdump(stats),
                    _jdump(data.get("proficient_skills", [])),
                    _jdump(data.get("inventory", [])),
                    _jdump(data.get("conditions", [])),
                    data.get("backstory", ""),
                    data.get("avatar_color", "#d4a853"),
                    _jdump(data.get("build") or {}),
                    data.get("look") or "",
                    data.get("gender") or "",
                ),
            )
        return self.get_player(pid)  # type: ignore[return-value]

    def update_player(self, player_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        simple = {"name", "archetype", "race", "level", "xp", "hp", "hp_max", "ac", "gold", "backstory", "avatar_color", "look", "gender"}
        json_map = {
            "stats": "stats_json",
            "proficient_skills": "proficient_skills_json",
            "inventory": "inventory_json",
            "conditions": "conditions_json",
            "build": "build_json",
        }
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in simple:
                sets.append(f"{k} = ?")
                vals.append(v)
            elif k in json_map:
                sets.append(f"{json_map[k]} = ?")
                vals.append(_jdump(v))
        if not sets:
            return self.get_player(player_id)
        vals.append(player_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE players SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_player(player_id)

    def delete_player(self, player_id: str) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM players WHERE id = ?", (player_id,))

    # Le téléphone qui joue un héros. Son identifiant ne sort jamais d'ici : seul « claimed » est public.
    def claim_player(self, campaign_id: str, player_id: str, device: str) -> bool:
        """Attribue un héros libre à un appareil, qui rend celui qu'il avait. Faux s'il est déjà pris."""
        with self.transaction() as conn:
            taken = conn.execute(
                "UPDATE players SET owner = ? WHERE id = ? AND campaign_id = ? AND owner IN ('', ?)",
                (device, player_id, campaign_id, device),
            ).rowcount
            if taken:
                conn.execute("UPDATE players SET owner = '' WHERE campaign_id = ? AND owner = ? AND id <> ?",
                             (campaign_id, device, player_id))
            return bool(taken)

    def play_from_table(self, player_id: str) -> bool:
        """Le PC de la table joue ce héros. Il peut en jouer plusieurs, au contraire d'un téléphone."""
        with self.transaction() as conn:
            return bool(conn.execute("UPDATE players SET owner = ? WHERE id = ? AND owner = ''",
                                     (_TABLE + player_id, player_id)).rowcount)

    def release_player(self, player_id: str) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE players SET owner = '' WHERE id = ?", (player_id,))

    def player_of(self, campaign_id: str, device: str) -> dict[str, Any] | None:
        if not device or device.startswith(_TABLE):
            return None
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM players WHERE campaign_id = ? AND owner = ?", (campaign_id, device)).fetchone()
            return self._row_player(row) if row else None

    def _row_player(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        owner = d.pop("owner", "")
        d["claimed"] = bool(owner)
        d["played_by"] = "table" if owner.startswith(_TABLE) else "phone" if owner else ""
        d["stats"] = _jload(d.pop("stats_json", "{}"), {})
        d["proficient_skills"] = _jload(d.pop("proficient_skills_json", "[]"), [])
        d["inventory"] = _jload(d.pop("inventory_json", "[]"), [])
        d["conditions"] = _jload(d.pop("conditions_json", "[]"), [])
        d["build"] = _jload(d.pop("build_json", "{}"), {})
        return d

    # ---------- PNJ ----------
    def list_npcs(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM npcs WHERE campaign_id = ?", (campaign_id,)).fetchall()
            return [self._row_npc(r) for r in rows]

    def get_npc(self, npc_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM npcs WHERE id = ?", (npc_id,)).fetchone()
            return self._row_npc(row) if row else None

    def upsert_npc(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        nid = data.get("id") or new_id("npc")
        hp_max = int(data.get("hp_max", 16))
        hp = int(data.get("hp", hp_max))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO npcs (
                    id, campaign_id, name, role, location_id, personality, motivations, knows, secrets,
                    crack_condition, secret_revealed,
                    relation, mood, hp, hp_max, ac, attack_bonus, damage_dice, is_alive, met_by_party,
                    voice_speaker, voice_style, voice_fx, voice_ref_audio, avatar_color, inventory_json, gold,
                    public_role, role_reveal, public_look
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    role=excluded.role,
                    location_id=excluded.location_id,
                    personality=excluded.personality,
                    motivations=excluded.motivations,
                    knows=excluded.knows,
                    secrets=excluded.secrets,
                    crack_condition=excluded.crack_condition,
                    secret_revealed=excluded.secret_revealed,
                    relation=excluded.relation,
                    mood=excluded.mood,
                    hp=excluded.hp,
                    hp_max=excluded.hp_max,
                    ac=excluded.ac,
                    attack_bonus=excluded.attack_bonus,
                    damage_dice=excluded.damage_dice,
                    is_alive=excluded.is_alive,
                    met_by_party=excluded.met_by_party,
                    voice_speaker=excluded.voice_speaker,
                    voice_style=excluded.voice_style,
                    voice_fx=excluded.voice_fx,
                    voice_ref_audio=excluded.voice_ref_audio,
                    avatar_color=excluded.avatar_color,
                    inventory_json=excluded.inventory_json,
                    gold=excluded.gold,
                    public_role=excluded.public_role,
                    role_reveal=excluded.role_reveal,
                    public_look=excluded.public_look
                """,
                (
                    nid,
                    campaign_id,
                    data["name"],
                    data.get("role", "Habitant"),
                    data.get("location_id", ""),
                    data.get("personality", ""),
                    data.get("motivations", data.get("ce_qu_il_veut", "")),
                    data.get("knows", data.get("ce_qu_il_sait", "")),
                    data.get("secrets", data.get("ce_qu_il_cache", "")),
                    data.get("crack_condition", data.get("condition_craquage", "")),
                    1 if data.get("secret_revealed", False) else 0,
                    max(-100, min(100, int(data.get("relation", 0)))),
                    data.get("mood", "Neutre"),
                    hp,
                    hp_max,
                    int(data.get("ac", 11)),
                    int(data.get("attack_bonus", 3)),
                    data.get("damage_dice", "1d6+1"),
                    1 if data.get("is_alive", True) else 0,
                    1 if data.get("met_by_party", False) else 0,
                    data.get("voice_speaker", "Uncle_Fu"),
                    data.get("voice_style", "Ton naturel et expressif"),
                    data.get("voice_fx", "none"),
                    data.get("voice_ref_audio", ""),
                    data.get("avatar_color", "#7b9acc"),
                    _jdump(data.get("inventory") or []),
                    max(0, int(data.get("gold") or 0)),
                    data.get("public_role") or "",
                    data.get("role_reveal") or "",
                    data.get("public_look") or "",
                ),
            )
        return self.get_npc(nid)  # type: ignore[return-value]

    def update_npc(self, npc_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "name",
            "role",
            "location_id",
            "personality",
            "motivations",
            "knows",
            "secrets",
            "crack_condition",
            "secret_revealed",
            "relation",
            "mood",
            "hp",
            "hp_max",
            "ac",
            "attack_bonus",
            "damage_dice",
            "is_alive",
            "met_by_party",
            "voice_speaker",
            "voice_style",
            "voice_fx",
            "voice_ref_audio",
            "avatar_color",
            "inventory",
            "gold",
            "public_role",
            "role_reveal",
            "public_look",
        }
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in allowed:
                if k == "relation":
                    v = max(-100, min(100, int(v)))
                elif k in ("is_alive", "met_by_party", "secret_revealed"):
                    v = 1 if v else 0
                elif k == "inventory":
                    k, v = "inventory_json", _jdump(v)
                sets.append(f"{k} = ?")
                vals.append(v)
        if not sets:
            return self.get_npc(npc_id)
        vals.append(npc_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE npcs SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_npc(npc_id)

    def _row_npc(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_alive"] = bool(d["is_alive"])
        d["met_by_party"] = bool(d["met_by_party"])
        d["secret_revealed"] = bool(d.get("secret_revealed", 0))
        d["inventory"] = _jload(d.pop("inventory_json", "[]"), [])
        return d

    # ---------- Quêtes ----------
    def list_quests(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM quests WHERE campaign_id = ?", (campaign_id,)).fetchall()
            return [self._row_quest(r) for r in rows]

    def upsert_quest(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        qid = data.get("id") or new_id("quest")
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO quests (id, campaign_id, title, description, status, objectives_json, reward, giver_npc_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    description=excluded.description,
                    status=excluded.status,
                    objectives_json=excluded.objectives_json,
                    reward=excluded.reward,
                    giver_npc_id=excluded.giver_npc_id
                """,
                (
                    qid,
                    campaign_id,
                    data["title"],
                    data.get("description", ""),
                    data.get("status", "active"),
                    _jdump(data.get("objectives", [])),
                    data.get("reward", ""),
                    data.get("giver_npc_id", ""),
                ),
            )
            row = conn.execute("SELECT * FROM quests WHERE id = ?", (qid,)).fetchone()
            return self._row_quest(row)

    def _row_quest(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["objectives"] = _jload(d.pop("objectives_json", "[]"), [])
        return d

    # ---------- Messages / Journal ----------
    def add_message(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        mid = data.get("id") or new_id("msg")
        now = time.time()
        raw_urls = [u for u in (data.get("audio_urls") or []) if u]
        first_url = data.get("audio_url") or (raw_urls[0] if raw_urls else "")
        if first_url and first_url not in raw_urls:
            raw_urls.insert(0, first_url)
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO messages (
                    id, campaign_id, role, speaker_id, speaker_name, emotion,
                    text, rolls_json, audio_url, audio_urls_json, location_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    campaign_id,
                    data.get("role", "narrator"),
                    data.get("speaker_id", ""),
                    data.get("speaker_name", ""),
                    data.get("emotion", ""),
                    data.get("text", ""),
                    _jdump(data.get("rolls", [])),
                    first_url,
                    _jdump(raw_urls),
                    data.get("location_id", ""),
                    now,
                ),
            )
            conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
            return self._row_message(row)

    def update_message_audio(self, message_id: str, audio_url: str) -> None:
        if not audio_url:
            return
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT audio_url, audio_urls_json FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            if not row:
                return
            urls = _jload(row["audio_urls_json"], [])
            if not isinstance(urls, list):
                urls = []
            if row["audio_url"] and row["audio_url"] not in urls:
                urls.insert(0, row["audio_url"])
            if audio_url not in urls:
                urls.append(audio_url)
            first = urls[0] if urls else audio_url
            conn.execute(
                "UPDATE messages SET audio_url = ?, audio_urls_json = ? WHERE id = ?",
                (first, _jdump(urls), message_id),
            )

    def list_messages(self, campaign_id: str, limit: int = 120) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM messages WHERE campaign_id = ?
                    ORDER BY created_at DESC LIMIT ?
                ) ORDER BY created_at ASC
                """,
                (campaign_id, limit),
            ).fetchall()
            return [self._row_message(r) for r in rows]

    def told(self, campaign_id: str) -> tuple[set[str], list[tuple[str, str]]]:
        """Les lieux où le journal se déroule, et tout ce que le MJ et les personnages y ont dit, dans l'ordre."""
        with self.transaction() as conn:
            rows = conn.execute("SELECT location_id, role, text FROM messages WHERE campaign_id = ? ORDER BY created_at, rowid", (campaign_id,)).fetchall()
        return {r["location_id"] for r in rows if r["location_id"]}, [(r["location_id"] or "", r["text"]) for r in rows if r["role"] != "player"]

    def voices_heard(self, campaign_id: str) -> list[dict[str, Any]]:
        """Le journal sans les paroles des joueurs, dans l'ordre : qui parle, où, et ce qui est dit."""
        with self.transaction() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT role, speaker_id, text, location_id FROM messages WHERE campaign_id = ? AND role != 'player' "
                "ORDER BY created_at, rowid", (campaign_id,))]

    def count_messages(self, campaign_id: str) -> int:
        with self.transaction() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM messages WHERE campaign_id = ?", (campaign_id,)).fetchone()
            return int(row["c"]) if row else 0

    def _row_message(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["rolls"] = _jload(d.pop("rolls_json", "[]"), [])
        urls = _jload(d.pop("audio_urls_json", "[]"), [])
        if not isinstance(urls, list):
            urls = []
        if d.get("audio_url") and d["audio_url"] not in urls:
            urls.insert(0, d["audio_url"])
        d["audio_urls"] = urls
        return d

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            return self._row_message(row) if row else None

    # ---------- Annulation du dernier tour ----------
    def push_undo(self, campaign_id: str, label: str) -> None:
        """Photographie la partie avant une action, pour pouvoir y revenir."""
        with self.transaction() as conn:
            camp = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if not camp:
                return
            photo = {
                "campaign": dict(camp),
                "tables": {
                    table: [dict(r) for r in conn.execute(
                        f"SELECT * FROM {table} WHERE campaign_id = ?", (campaign_id,))]
                    for table in _UNDO_STATE_TABLES
                },
                "marks": {
                    table: conn.execute(f"SELECT COALESCE(MAX(rowid), 0) FROM {table}").fetchone()[0]
                    for table in _UNDO_LOG_TABLES
                },
            }
            conn.execute(
                "INSERT INTO turn_undo (campaign_id, label, created_at, data) VALUES (?, ?, ?, ?)",
                (campaign_id, label[:120], time.time(), zlib.compress(_jdump(photo).encode("utf-8"))),
            )
            conn.execute(
                "DELETE FROM turn_undo WHERE campaign_id = ? AND seq NOT IN "
                "(SELECT seq FROM turn_undo WHERE campaign_id = ? ORDER BY seq DESC LIMIT ?)",
                (campaign_id, campaign_id, _UNDO_KEPT),
            )

    def undo_label(self, campaign_id: str) -> str:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT label FROM turn_undo WHERE campaign_id = ? ORDER BY seq DESC LIMIT 1", (campaign_id,)
            ).fetchone()
            return row["label"] if row else ""

    def pop_undo(self, campaign_id: str) -> str | None:
        """Revient à la dernière photographie. Retourne son libellé, ou None s'il n'y en a pas."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM turn_undo WHERE campaign_id = ? ORDER BY seq DESC LIMIT 1", (campaign_id,)
            ).fetchone()
            if not row:
                return None
            photo = json.loads(zlib.decompress(row["data"]).decode("utf-8"))

            for table, mark in photo["marks"].items():
                conn.execute(f"DELETE FROM {table} WHERE campaign_id = ? AND rowid > ?", (campaign_id, mark))

            camp = {k: v for k, v in photo["campaign"].items() if k not in _UNDO_IGNORED["campaigns"] | {"id"}}
            conn.execute(
                f"UPDATE campaigns SET {', '.join(f'{k} = ?' for k in camp)} WHERE id = ?",
                (*camp.values(), campaign_id),
            )

            for table, key in _UNDO_STATE_TABLES.items():
                rows = photo["tables"][table]
                ident = "flag_key" if table == "story_flags" else "id"
                now = {r[0] for r in conn.execute(
                    f"SELECT {ident} FROM {table} WHERE campaign_id = ?", (campaign_id,))}
                before = {r[ident] for r in rows}
                if table == "players":
                    # Un personnage créé ou retiré entre-temps l'a été par quelqu'un, pas par le tour.
                    rows = [r for r in rows if r["id"] in now]
                else:
                    for gone in now - before:
                        conn.execute(f"DELETE FROM {table} WHERE campaign_id = ? AND {ident} = ?", (campaign_id, gone))
                for r in rows:
                    kept = [c for c in r if c not in _UNDO_IGNORED.get(table, set())]
                    # Mise à jour sur place : un remplacement effacerait les dialogues liés au PNJ.
                    conn.execute(
                        f"INSERT INTO {table} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))}) "
                        f"ON CONFLICT({key}) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in kept)}",
                        tuple(r.values()),
                    )
            conn.execute("DELETE FROM turn_undo WHERE seq = ?", (row["seq"],))
            return str(row["label"] or "Dernier tour")

    # ---------- Mémoire vectorielle ----------
    def add_memory(
        self,
        campaign_id: str,
        content: str,
        entity_id: str = "",
        kind: str = "event",
        importance: int = 3,
        embedding_blob: bytes | None = None,
    ) -> str:
        mid = new_id("mem")
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO memories (id, campaign_id, entity_id, kind, content, importance, embedding_blob, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (mid, campaign_id, entity_id, kind, content, int(importance), embedding_blob, time.time()),
            )
        return mid

    def list_memories(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM memories WHERE campaign_id = ? ORDER BY created_at DESC LIMIT 300",
                (campaign_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------- Directeur d'Histoire : Nœuds ----------
    def list_story_nodes(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM story_nodes WHERE campaign_id = ? ORDER BY order_index ASC, id ASC",
                (campaign_id,),
            ).fetchall()
            return [self._row_story_node(r) for r in rows]

    def get_story_node(self, node_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM story_nodes WHERE id = ?", (node_id,)).fetchone()
            return self._row_story_node(row) if row else None

    def get_story_node_by_key(self, campaign_id: str, node_key: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM story_nodes WHERE campaign_id = ? AND node_key = ?",
                (campaign_id, node_key),
            ).fetchone()
            return self._row_story_node(row) if row else None

    def upsert_story_node(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        node_key = (data.get("node_key") or data.get("key") or new_id("node")).strip()
        existing = self.get_story_node_by_key(campaign_id, node_key)
        nid = data.get("id") or (existing["id"] if existing else new_id("snode"))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO story_nodes (
                    id, campaign_id, node_key, title, location_id, node_type, status,
                    summary, clues_json, required_flags_json, unlock_flags_json,
                    connected_nodes_json, encounter_json, gm_notes, order_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    node_key=excluded.node_key,
                    title=excluded.title,
                    location_id=excluded.location_id,
                    node_type=excluded.node_type,
                    status=excluded.status,
                    summary=excluded.summary,
                    clues_json=excluded.clues_json,
                    required_flags_json=excluded.required_flags_json,
                    unlock_flags_json=excluded.unlock_flags_json,
                    connected_nodes_json=excluded.connected_nodes_json,
                    encounter_json=excluded.encounter_json,
                    gm_notes=excluded.gm_notes,
                    order_index=excluded.order_index
                """,
                (
                    nid,
                    campaign_id,
                    node_key,
                    data.get("title", node_key),
                    data.get("location_id", ""),
                    data.get("node_type", "scene"),
                    data.get("status", "locked"),
                    data.get("summary", ""),
                    _jdump(data.get("clues", [])),
                    _jdump(data.get("required_flags", [])),
                    _jdump(data.get("unlock_flags", [])),
                    _jdump(data.get("connected_nodes", [])),
                    _jdump(data.get("encounter", {})),
                    data.get("gm_notes", ""),
                    int(data.get("order_index", 0)),
                ),
            )
        return self.get_story_node(nid)  # type: ignore[return-value]

    def update_story_node(self, node_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        simple = {"title", "location_id", "node_type", "status", "summary", "gm_notes", "order_index"}
        json_map = {
            "clues": "clues_json",
            "required_flags": "required_flags_json",
            "unlock_flags": "unlock_flags_json",
            "connected_nodes": "connected_nodes_json",
            "encounter": "encounter_json",
        }
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in simple:
                sets.append(f"{k} = ?")
                vals.append(v)
            elif k in json_map:
                sets.append(f"{json_map[k]} = ?")
                vals.append(_jdump(v))
        if not sets:
            return self.get_story_node(node_id)
        vals.append(node_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE story_nodes SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_story_node(node_id)

    def _row_story_node(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["clues"] = _jload(d.pop("clues_json", "[]"), [])
        d["required_flags"] = _jload(d.pop("required_flags_json", "[]"), [])
        d["unlock_flags"] = _jload(d.pop("unlock_flags_json", "[]"), [])
        d["connected_nodes"] = _jload(d.pop("connected_nodes_json", "[]"), [])
        d["encounter"] = _jload(d.pop("encounter_json", "{}"), {})
        return d

    # ---------- Directeur d'Histoire : Horloges de Menace ----------
    def list_threat_clocks(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM threat_clocks WHERE campaign_id = ? ORDER BY rowid ASC",
                (campaign_id,),
            ).fetchall()
            return [self._row_threat_clock(r) for r in rows]

    def get_threat_clock(self, clock_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM threat_clocks WHERE id = ?", (clock_id,)).fetchone()
            return self._row_threat_clock(row) if row else None

    def get_threat_clock_by_key(self, campaign_id: str, clock_key: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM threat_clocks WHERE campaign_id = ? AND clock_key = ?",
                (campaign_id, clock_key),
            ).fetchone()
            return self._row_threat_clock(row) if row else None

    def upsert_threat_clock(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        clock_key = (data.get("clock_key") or data.get("key") or new_id("clk")).strip()
        existing = self.get_threat_clock_by_key(campaign_id, clock_key)
        cid = data.get("id") or (existing["id"] if existing else new_id("clock"))
        seg_max = max(2, min(12, int(data.get("segments_max", 4))))
        seg_cur = max(0, min(seg_max, int(data.get("segments_filled", 0))))
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO threat_clocks (
                    id, campaign_id, clock_key, title, description, segments_filled, segments_max,
                    status, hidden, advance_on_json, milestones_json,
                    trigger_event, trigger_flag, stop_flag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    clock_key=excluded.clock_key,
                    title=excluded.title,
                    description=excluded.description,
                    segments_filled=excluded.segments_filled,
                    segments_max=excluded.segments_max,
                    status=excluded.status,
                    hidden=excluded.hidden,
                    advance_on_json=excluded.advance_on_json,
                    milestones_json=excluded.milestones_json,
                    trigger_event=excluded.trigger_event,
                    trigger_flag=excluded.trigger_flag,
                    stop_flag=excluded.stop_flag
                """,
                (
                    cid,
                    campaign_id,
                    clock_key,
                    data.get("title", clock_key),
                    data.get("description", ""),
                    seg_cur,
                    seg_max,
                    data.get("status", "active"),
                    1 if data.get("hidden", True) else 0,
                    _jdump(data.get("advance_on", ["failed_roll", "time_advance", "stagnation"])),
                    _jdump(data.get("milestones", [])),
                    data.get("trigger_event", ""),
                    data.get("trigger_flag", ""),
                    data.get("stop_flag", ""),
                ),
            )
        return self.get_threat_clock(cid)  # type: ignore[return-value]

    def update_threat_clock(self, clock_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        simple = {
            "title",
            "description",
            "segments_filled",
            "segments_max",
            "status",
            "hidden",
            "trigger_event",
            "trigger_flag",
            "stop_flag",
        }
        json_map = {"advance_on": "advance_on_json", "milestones": "milestones_json"}
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in simple:
                if k == "hidden":
                    v = 1 if v else 0
                sets.append(f"{k} = ?")
                vals.append(v)
            elif k in json_map:
                sets.append(f"{json_map[k]} = ?")
                vals.append(_jdump(v))
        if not sets:
            return self.get_threat_clock(clock_id)
        vals.append(clock_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE threat_clocks SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_threat_clock(clock_id)

    def _row_threat_clock(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["hidden"] = bool(d.get("hidden", 1))
        d["advance_on"] = _jload(d.pop("advance_on_json", "[]"), [])
        d["milestones"] = _jload(d.pop("milestones_json", "[]"), [])
        return d

    # ---------- Directeur d'Histoire : Flags d'état ----------
    def list_story_flags(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM story_flags WHERE campaign_id = ? ORDER BY created_at ASC",
                (campaign_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def has_story_flag(self, campaign_id: str, flag_key: str) -> bool:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT 1 FROM story_flags WHERE campaign_id = ? AND flag_key = ?",
                (campaign_id, flag_key),
            ).fetchone()
            return row is not None

    def set_story_flag(
        self,
        campaign_id: str,
        flag_key: str,
        label: str = "",
        source: str = "",
    ) -> bool:
        """Enregistre un flag d'état. Retourne True s'il est nouveau."""
        existed = self.has_story_flag(campaign_id, flag_key)
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO story_flags (campaign_id, flag_key, label, source, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(campaign_id, flag_key) DO UPDATE SET
                    label = CASE WHEN excluded.label != '' THEN excluded.label ELSE story_flags.label END
                """,
                (campaign_id, flag_key, label, source, time.time()),
            )
        return not existed

    def remove_story_flag(self, campaign_id: str, flag_key: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM story_flags WHERE campaign_id = ? AND flag_key = ?",
                (campaign_id, flag_key),
            )

    # ---------- Mémoire Sociale PNJ (Témoins, Promesses, Rumeurs avec Source) ----------
    def add_social_fact(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        fid = data.get("id") or new_id("sf")
        now = time.time()
        witnesses = list(dict.fromkeys(str(x) for x in (data.get("witness_npc_ids") or []) if str(x).strip()))
        heard_by = data.get("heard_by") if isinstance(data.get("heard_by"), dict) else {}
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO social_facts (
                    id, campaign_id, kind, actor_name, target_npc_id, summary,
                    status, location_id, witness_npc_ids_json, heard_by_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fid,
                    campaign_id,
                    str(data.get("kind") or "promise"),
                    str(data.get("actor_name") or ""),
                    str(data.get("target_npc_id") or ""),
                    str(data.get("summary") or "").strip()[:320],
                    str(data.get("status") or "active"),
                    str(data.get("location_id") or ""),
                    _jdump(witnesses),
                    _jdump(heard_by),
                    now,
                ),
            )
        return self.get_social_fact(fid)  # type: ignore[return-value]

    def get_social_fact(self, fact_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM social_facts WHERE id = ?", (fact_id,)).fetchone()
            return self._row_social_fact(row) if row else None

    def list_social_facts(self, campaign_id: str, npc_id: str | None = None) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM social_facts WHERE campaign_id = ? ORDER BY created_at ASC",
                (campaign_id,),
            ).fetchall()
            items = [self._row_social_fact(r) for r in rows]
        if npc_id is None:
            return items
        return [
            f
            for f in items
            if f["target_npc_id"] == npc_id
            or npc_id in f["witness_npc_ids"]
            or npc_id in f["heard_by"]
        ]

    def transmit_social_fact(self, fact_id: str, recipient_npc_id: str, source_name: str) -> dict[str, Any] | None:
        fact = self.get_social_fact(fact_id)
        if not fact:
            return None
        if recipient_npc_id == fact["target_npc_id"] or recipient_npc_id in fact["witness_npc_ids"]:
            return fact
        heard = dict(fact["heard_by"])
        if recipient_npc_id not in heard:
            heard[recipient_npc_id] = {"source": source_name.strip() or "un voyageur", "at": time.time()}
            with self.transaction() as conn:
                conn.execute(
                    "UPDATE social_facts SET heard_by_json = ? WHERE id = ?",
                    (_jdump(heard), fact_id),
                )
        return self.get_social_fact(fact_id)

    def update_social_fact_status(self, fact_id: str, status: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            conn.execute("UPDATE social_facts SET status = ? WHERE id = ?", (status, fact_id))
        return self.get_social_fact(fact_id)

    def _row_social_fact(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["witness_npc_ids"] = _jload(d.pop("witness_npc_ids_json", "[]"), [])
        d["heard_by"] = _jload(d.pop("heard_by_json", "{}"), {})
        return d

    # ---------- Base de données des Voix & Archétypes Physiques (200+ voix) ----------
    def upsert_voice_profiles(self, profiles: list[dict[str, Any]]) -> int:
        """Insère ou met à jour en lot les profils vocaux dans `voice_catalog`."""
        now = time.time()
        with self.transaction() as conn:
            for p in profiles:
                f0_rng = p.get("f0_range") or [p.get("f0_min", 80.0), p.get("f0_max", 160.0)]
                conn.execute(
                    """
                    INSERT INTO voice_catalog (
                        id, label, gender, age_group, age_years, universes_json, species, accent,
                        timbre, physical_archetype, archetype, tags_json, default_fx,
                        f0_min, f0_max, f0_measured, whisper_score, instruct, ref_text,
                        wav_path, npz_path, locked, custom, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        label=excluded.label,
                        gender=excluded.gender,
                        age_group=excluded.age_group,
                        age_years=excluded.age_years,
                        universes_json=excluded.universes_json,
                        species=excluded.species,
                        accent=excluded.accent,
                        timbre=excluded.timbre,
                        physical_archetype=excluded.physical_archetype,
                        archetype=excluded.archetype,
                        tags_json=excluded.tags_json,
                        default_fx=excluded.default_fx,
                        f0_min=excluded.f0_min,
                        f0_max=excluded.f0_max,
                        f0_measured=CASE WHEN excluded.f0_measured > 0 THEN excluded.f0_measured ELSE voice_catalog.f0_measured END,
                        whisper_score=CASE WHEN excluded.whisper_score > 0 THEN excluded.whisper_score ELSE voice_catalog.whisper_score END,
                        instruct=CASE WHEN excluded.instruct != '' THEN excluded.instruct ELSE voice_catalog.instruct END,
                        ref_text=CASE WHEN excluded.ref_text != '' THEN excluded.ref_text ELSE voice_catalog.ref_text END,
                        wav_path=excluded.wav_path,
                        npz_path=excluded.npz_path,
                        locked=excluded.locked,
                        custom=excluded.custom,
                        updated_at=excluded.updated_at
                    """,
                    (
                        p["id"],
                        p.get("label", p["id"]),
                        p.get("gender", "M"),
                        p.get("age_group", "adulte"),
                        int(p.get("age_years", 35)),
                        _jdump(p.get("universes") or ["universel"]),
                        p.get("species", "humain"),
                        p.get("accent", "francais_neutre"),
                        p.get("timbre", ""),
                        p.get("physical_archetype", ""),
                        p.get("archetype", ""),
                        _jdump(p.get("tags") or []),
                        p.get("default_fx", "none"),
                        float(f0_rng[0]) if len(f0_rng) >= 2 else 80.0,
                        float(f0_rng[1]) if len(f0_rng) >= 2 else 160.0,
                        float(p.get("f0_measured", 0.0)),
                        float(p.get("whisper_score", 0.0)),
                        p.get("instruct", ""),
                        p.get("ref_text", ""),
                        p.get("wav_path", ""),
                        p.get("npz_path", ""),
                        1 if p.get("locked") else 0,
                        1 if p.get("custom") else 0,
                        now,
                    ),
                )
        return len(profiles)

    def query_voice_catalog(
        self,
        *,
        universe: str = "",
        species: str = "",
        accent: str = "",
        gender: str = "",
        age_group: str = "",
        locked_only: bool = False,
        query: str = "",
    ) -> list[dict[str, Any]]:
        """Filtre la base de données des voix par univers, espèce, accent, genre, âge et recherche libre."""
        clauses: list[str] = []
        vals: list[Any] = []
        if gender:
            clauses.append("gender = ?")
            vals.append(gender.upper()[:1])
        if species:
            clauses.append("species = ?")
            vals.append(species.lower())
        if accent:
            clauses.append("accent = ?")
            vals.append(accent.lower())
        if age_group:
            clauses.append("age_group = ?")
            vals.append(age_group.lower())
        if locked_only:
            clauses.append("locked = 1")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.transaction() as conn:
            rows = conn.execute(f"SELECT * FROM voice_catalog {where} ORDER BY rowid ASC", vals).fetchall()
            items = [self._row_voice_profile(r) for r in rows]

        if universe:
            u = universe.lower().strip()
            items = [v for v in items if u in (v.get("universes") or []) or "universel" in (v.get("universes") or [])]
        if query:
            q = query.lower().strip()
            items = [
                v
                for v in items
                if q in v["id"].lower()
                or q in v["label"].lower()
                or q in v["physical_archetype"].lower()
                or q in v["timbre"].lower()
                or q in v["accent"].lower()
                or q in v["species"].lower()
                or any(q in str(t).lower() for t in (v.get("tags") or []))
            ]
        return items

    def _row_voice_profile(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["universes"] = _jload(d.pop("universes_json", '["universel"]'), ["universel"])
        d["tags"] = _jload(d.pop("tags_json", "[]"), [])
        d["f0_range"] = [d["f0_min"], d["f0_max"]]
        d["locked"] = bool(d.get("locked", 0))
        d["custom"] = bool(d.get("custom", 0))
        return d

    # ---------- Duplication sélective de campagne (Point de sauvegarde) ----------
    def duplicate_campaign(self, campaign_id: str, new_title: str = "") -> str:
        """Clone intégralement une campagne dans SQLite avec de nouveaux IDs (point de sauvegarde indépendant)."""
        now = time.time()
        with self.transaction() as conn:
            orig = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if not orig:
                raise ValueError(f"Campagne introuvable : {campaign_id}")
            orig_d = dict(orig)
            new_cid = new_id("camp")

            # Pré-calcul des tables de correspondance d'IDs
            locs = [dict(r) for r in conn.execute("SELECT * FROM locations WHERE campaign_id = ?", (campaign_id,)).fetchall()]
            loc_map = {r["id"]: new_id("loc") for r in locs}

            players = [dict(r) for r in conn.execute("SELECT * FROM players WHERE campaign_id = ?", (campaign_id,)).fetchall()]
            player_map = {r["id"]: new_id("pj") for r in players}

            npcs = [dict(r) for r in conn.execute("SELECT * FROM npcs WHERE campaign_id = ?", (campaign_id,)).fetchall()]
            npc_map = {r["id"]: new_id("npc") for r in npcs}

            entity_map = {**loc_map, **player_map, **npc_map}

            # Remappage éventuel du combat en cours
            combat = _jload(orig_d.get("combat_json"), {})
            if isinstance(combat, dict) and isinstance(combat.get("combatants"), list):
                for c in combat["combatants"]:
                    if isinstance(c, dict):
                        for ref in ("id", "location_id"):
                            if c.get(ref) in entity_map:
                                c[ref] = entity_map[c[ref]]

            # Les règles du scénario (zone d'exposition, dernier résumé) citent aussi des lieux.
            director_meta = orig_d["director_meta_json"]
            for old_ref, new_ref in entity_map.items():
                director_meta = director_meta.replace(f'"{old_ref}"', f'"{new_ref}"')

            title = (new_title or "").strip() or f"{orig_d['title']} (Copie)"
            conn.execute(
                """
                INSERT INTO campaigns (
                    id, title, genre, tone, pitch, world_lore, gm_secret_plot,
                    current_location_id, day, time_of_day, world_minutes,
                    clock_time_accumulator, weather, campaign_recap,
                    recap_last_msg_count, combat_json, narrator_voice_json,
                    source_scenario, director_meta_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_cid,
                    title,
                    orig_d["genre"],
                    orig_d["tone"],
                    orig_d["pitch"],
                    orig_d["world_lore"],
                    orig_d["gm_secret_plot"],
                    loc_map.get(orig_d["current_location_id"], orig_d["current_location_id"]),
                    orig_d["day"],
                    orig_d["time_of_day"],
                    orig_d["world_minutes"],
                    orig_d["clock_time_accumulator"],
                    orig_d["weather"],
                    orig_d["campaign_recap"],
                    orig_d["recap_last_msg_count"],
                    _jdump(combat),
                    orig_d["narrator_voice_json"],
                    orig_d["source_scenario"],
                    director_meta,
                    now,
                    now,
                ),
            )

            for r in locs:
                conns = _jload(r["connections_json"], [])
                remapped_conns = [loc_map.get(c, c) for c in conns] if isinstance(conns, list) else []
                conn.execute(
                    """
                    INSERT INTO locations (id, campaign_id, name, description, atmosphere, danger_level, connections_json, discovered)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        loc_map[r["id"]],
                        new_cid,
                        r["name"],
                        r["description"],
                        r["atmosphere"],
                        r["danger_level"],
                        _jdump(remapped_conns),
                        r["discovered"],
                    ),
                )

            for r in players:
                conn.execute(
                    """
                    INSERT INTO players (
                        id, campaign_id, name, archetype, race, level, xp, hp, hp_max, ac, gold,
                        stats_json, proficient_skills_json, inventory_json, conditions_json, backstory, avatar_color, build_json,
                        look, gender
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        player_map[r["id"]],
                        new_cid,
                        r["name"],
                        r["archetype"],
                        r["race"],
                        r["level"],
                        r["xp"],
                        r["hp"],
                        r["hp_max"],
                        r["ac"],
                        r["gold"],
                        r["stats_json"],
                        r["proficient_skills_json"],
                        r["inventory_json"],
                        r["conditions_json"],
                        r["backstory"],
                        r["avatar_color"],
                        # Les effets en cours citent d'autres héros par leur identifiant.
                        re.sub(r'(?<=")[^"]+(?=")', lambda m: player_map.get(m[0], m[0]), r["build_json"]),
                        r["look"],
                        r["gender"],
                    ),
                )

            for r in npcs:
                conn.execute(
                    """
                    INSERT INTO npcs (
                        id, campaign_id, name, role, location_id, personality, motivations, knows,
                        secrets, crack_condition, secret_revealed, relation, mood, hp, hp_max, ac,
                        attack_bonus, damage_dice, is_alive, met_by_party, voice_speaker, voice_style,
                        voice_fx, voice_ref_audio, avatar_color, inventory_json, gold,
                        public_role, role_reveal, public_look
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        npc_map[r["id"]],
                        new_cid,
                        r["name"],
                        r["role"],
                        loc_map.get(r["location_id"], r["location_id"]),
                        r["personality"],
                        r["motivations"],
                        r["knows"],
                        r["secrets"],
                        r["crack_condition"],
                        r["secret_revealed"],
                        r["relation"],
                        r["mood"],
                        r["hp"],
                        r["hp_max"],
                        r["ac"],
                        r["attack_bonus"],
                        r["damage_dice"],
                        r["is_alive"],
                        r["met_by_party"],
                        r["voice_speaker"],
                        r["voice_style"],
                        r["voice_fx"],
                        r["voice_ref_audio"],
                        r["avatar_color"],
                        r["inventory_json"],
                        r["gold"],
                        r["public_role"],
                        r["role_reveal"],
                        r["public_look"],
                    ),
                )

            for r in conn.execute("SELECT * FROM npc_dialogues WHERE campaign_id = ? ORDER BY seq ASC", (campaign_id,)).fetchall():
                rd = dict(r)
                mapped_npc = npc_map.get(rd["npc_id"])
                if not mapped_npc:
                    continue
                conn.execute(
                    "INSERT INTO npc_dialogues (campaign_id, npc_id, player_name, utterance, reply) VALUES (?, ?, ?, ?, ?)",
                    (new_cid, mapped_npc, rd["player_name"], rd["utterance"], rd["reply"]),
                )

            for r in conn.execute("SELECT * FROM quests WHERE campaign_id = ?", (campaign_id,)).fetchall():
                rd = dict(r)
                conn.execute(
                    """
                    INSERT INTO quests (id, campaign_id, title, description, status, objectives_json, reward, giver_npc_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("quest"),
                        new_cid,
                        rd["title"],
                        rd["description"],
                        rd["status"],
                        rd["objectives_json"],
                        rd["reward"],
                        npc_map.get(rd["giver_npc_id"], rd["giver_npc_id"]),
                    ),
                )

            for r in conn.execute("SELECT * FROM messages WHERE campaign_id = ? ORDER BY created_at ASC", (campaign_id,)).fetchall():
                rd = dict(r)
                conn.execute(
                    """
                    INSERT INTO messages (
                        id, campaign_id, role, speaker_id, speaker_name, emotion,
                        text, rolls_json, audio_url, audio_urls_json, location_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("msg"),
                        new_cid,
                        rd["role"],
                        entity_map.get(rd["speaker_id"], rd["speaker_id"]),
                        rd["speaker_name"],
                        rd["emotion"],
                        rd["text"],
                        rd["rolls_json"],
                        rd["audio_url"],
                        rd.get("audio_urls_json", "[]"),
                        loc_map.get(rd["location_id"], rd["location_id"]),
                        rd["created_at"],
                    ),
                )

            for r in conn.execute("SELECT * FROM memories WHERE campaign_id = ?", (campaign_id,)).fetchall():
                rd = dict(r)
                conn.execute(
                    """
                    INSERT INTO memories (id, campaign_id, entity_id, kind, content, importance, embedding_blob, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("mem"),
                        new_cid,
                        entity_map.get(rd["entity_id"], rd["entity_id"]),
                        rd["kind"],
                        rd["content"],
                        rd["importance"],
                        rd["embedding_blob"],
                        rd["created_at"],
                    ),
                )

            nodes = [dict(r) for r in conn.execute("SELECT * FROM story_nodes WHERE campaign_id = ?", (campaign_id,)).fetchall()]
            node_map = {r["id"]: new_id("snode") for r in nodes}
            for r in nodes:
                conn_nodes = _jload(r["connected_nodes_json"], [])
                remapped_nodes = [node_map.get(x, x) for x in conn_nodes] if isinstance(conn_nodes, list) else []
                conn.execute(
                    """
                    INSERT INTO story_nodes (
                        id, campaign_id, node_key, title, location_id, node_type, status, summary,
                        clues_json, required_flags_json, unlock_flags_json, connected_nodes_json,
                        encounter_json, gm_notes, order_index
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        node_map[r["id"]],
                        new_cid,
                        r["node_key"],
                        r["title"],
                        loc_map.get(r["location_id"], r["location_id"]),
                        r["node_type"],
                        r["status"],
                        r["summary"],
                        r["clues_json"],
                        r["required_flags_json"],
                        r["unlock_flags_json"],
                        _jdump(remapped_nodes),
                        r["encounter_json"],
                        r["gm_notes"],
                        r["order_index"],
                    ),
                )

            for r in conn.execute("SELECT * FROM threat_clocks WHERE campaign_id = ?", (campaign_id,)).fetchall():
                rd = dict(r)
                conn.execute(
                    """
                    INSERT INTO threat_clocks (
                        id, campaign_id, clock_key, title, description, segments_filled, segments_max,
                        status, hidden, advance_on_json, milestones_json, trigger_event, trigger_flag, stop_flag
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("clk"),
                        new_cid,
                        rd["clock_key"],
                        rd["title"],
                        rd["description"],
                        rd["segments_filled"],
                        rd["segments_max"],
                        rd["status"],
                        rd["hidden"],
                        rd["advance_on_json"],
                        rd["milestones_json"],
                        rd["trigger_event"],
                        rd["trigger_flag"],
                        rd["stop_flag"],
                    ),
                )

            for r in conn.execute("SELECT * FROM story_flags WHERE campaign_id = ?", (campaign_id,)).fetchall():
                rd = dict(r)
                conn.execute(
                    "INSERT INTO story_flags (campaign_id, flag_key, label, source, created_at) VALUES (?, ?, ?, ?, ?)",
                    (new_cid, rd["flag_key"], rd["label"], rd["source"], rd["created_at"]),
                )

            for r in conn.execute("SELECT * FROM social_facts WHERE campaign_id = ?", (campaign_id,)).fetchall():
                rd = dict(r)
                wids = _jload(rd["witness_npc_ids_json"], [])
                remapped_wids = [npc_map.get(x, x) for x in wids] if isinstance(wids, list) else []
                heard = _jload(rd["heard_by_json"], {})
                remapped_heard = (
                    {npc_map.get(k, k): v for k, v in heard.items()}
                    if isinstance(heard, dict)
                    else {}
                )
                conn.execute(
                    """
                    INSERT INTO social_facts (
                        id, campaign_id, kind, actor_name, target_npc_id, summary, status,
                        location_id, witness_npc_ids_json, heard_by_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("sf"),
                        new_cid,
                        rd["kind"],
                        rd["actor_name"],
                        npc_map.get(rd["target_npc_id"], rd["target_npc_id"]),
                        rd["summary"],
                        rd["status"],
                        loc_map.get(rd["location_id"], rd["location_id"]),
                        _jdump(remapped_wids),
                        _jdump(remapped_heard),
                        rd["created_at"],
                    ),
                )

            return new_cid
