"""Couche de persistance SQLite pour Chroniques (campagnes, PJ, PNJ, lieux, quêtes, journal, mémoire)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH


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
    weather TEXT NOT NULL DEFAULT 'Brume fraîche',
    combat_json TEXT NOT NULL DEFAULT '{}',
    narrator_voice_json TEXT NOT NULL DEFAULT '{}',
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
    avatar_color TEXT NOT NULL DEFAULT '#d4a853'
);

CREATE TABLE IF NOT EXISTS npcs (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Habitant',
    location_id TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    motivations TEXT NOT NULL DEFAULT '',
    secrets TEXT NOT NULL DEFAULT '',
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
    avatar_color TEXT NOT NULL DEFAULT '#7b9acc'
);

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

CREATE INDEX IF NOT EXISTS idx_locations_campaign ON locations(campaign_id);
CREATE INDEX IF NOT EXISTS idx_players_campaign ON players(campaign_id);
CREATE INDEX IF NOT EXISTS idx_npcs_campaign ON npcs(campaign_id);
CREATE INDEX IF NOT EXISTS idx_quests_campaign ON quests(campaign_id);
CREATE INDEX IF NOT EXISTS idx_messages_campaign ON messages(campaign_id, created_at);
CREATE INDEX IF NOT EXISTS idx_memories_campaign ON memories(campaign_id);
"""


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
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO campaigns (
                    id, title, genre, tone, pitch, world_lore, gm_secret_plot,
                    current_location_id, day, time_of_day, weather,
                    combat_json, narrator_voice_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    data.get("time_of_day", "Crépuscule"),
                    data.get("weather", "Clair"),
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
            "weather",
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
        d["narrator_voice"] = _jload(
            d.pop("narrator_voice_json", "{}"),
            {"speaker": "Ryan", "style": "Ton cinématique et posé", "fx": "narrator"},
        )
        return d

    # ---------- Lieux ----------
    def list_locations(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM locations WHERE campaign_id = ?", (campaign_id,)).fetchall()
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
    def list_players(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM players WHERE campaign_id = ?", (campaign_id,)).fetchall()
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
                    stats_json, proficient_skills_json, inventory_json, conditions_json, backstory, avatar_color
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                ),
            )
        return self.get_player(pid)  # type: ignore[return-value]

    def update_player(self, player_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        simple = {"name", "archetype", "race", "level", "xp", "hp", "hp_max", "ac", "gold", "backstory", "avatar_color"}
        json_map = {
            "stats": "stats_json",
            "proficient_skills": "proficient_skills_json",
            "inventory": "inventory_json",
            "conditions": "conditions_json",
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

    def _row_player(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["stats"] = _jload(d.pop("stats_json", "{}"), {})
        d["proficient_skills"] = _jload(d.pop("proficient_skills_json", "[]"), [])
        d["inventory"] = _jload(d.pop("inventory_json", "[]"), [])
        d["conditions"] = _jload(d.pop("conditions_json", "[]"), [])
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
                    id, campaign_id, name, role, location_id, personality, motivations, secrets,
                    relation, mood, hp, hp_max, ac, attack_bonus, damage_dice, is_alive, met_by_party,
                    voice_speaker, voice_style, voice_fx, voice_ref_audio, avatar_color
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    role=excluded.role,
                    location_id=excluded.location_id,
                    personality=excluded.personality,
                    motivations=excluded.motivations,
                    secrets=excluded.secrets,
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
                    avatar_color=excluded.avatar_color
                """,
                (
                    nid,
                    campaign_id,
                    data["name"],
                    data.get("role", "Habitant"),
                    data.get("location_id", ""),
                    data.get("personality", ""),
                    data.get("motivations", ""),
                    data.get("secrets", ""),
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
            "secrets",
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
        }
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in patch.items():
            if k in allowed:
                if k == "relation":
                    v = max(-100, min(100, int(v)))
                elif k in ("is_alive", "met_by_party"):
                    v = 1 if v else 0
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
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO messages (
                    id, campaign_id, role, speaker_id, speaker_name, emotion,
                    text, rolls_json, audio_url, location_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    data.get("audio_url", ""),
                    data.get("location_id", ""),
                    now,
                ),
            )
            conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
            return self._row_message(row)

    def update_message_audio(self, message_id: str, audio_url: str) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE messages SET audio_url = ? WHERE id = ?", (audio_url, message_id))

    def list_messages(self, campaign_id: str, limit: int = 80) -> list[dict[str, Any]]:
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

    def _row_message(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["rolls"] = _jload(d.pop("rolls_json", "[]"), [])
        return d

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
