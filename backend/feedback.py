"""Remarques vocales de test. Aucune écriture dans la partie ni diffusion à la table."""
from __future__ import annotations

import json
import re
import secrets
import subprocess
import time
import wave
from datetime import datetime
from pathlib import Path

from .database import Database

MAX_SECONDS = 120
MAX_BYTES = 10 * 1024 * 1024


class Feedback:
    def __init__(self):
        self.sessions = {}
        self.pending = {}
        self.off = set()

    def enabled(self, cid):
        """Le bouton Remarque est là d'office, même après un redémarrage ; on peut l'enlever pour une partie."""
        if cid not in self.off:
            self.toggle(cid, True)
        return cid in self.sessions

    def toggle(self, cid, enabled):
        (self.off.discard if enabled else self.off.add)(cid)
        if enabled:
            self.sessions.setdefault(cid, secrets.token_hex(8))
        else:
            self.sessions.pop(cid, None)

    def begin(self, db: Database, cid: str, player: dict) -> dict:
        # Figer la scène avant le premier échantillon, même pendant la réponse du MJ.
        started = datetime.now().astimezone()
        with db.transaction() as conn:
            scene = conn.execute(
                """SELECT c.title, c.combat_json, l.name FROM campaigns c
                   LEFT JOIN locations l ON l.id = c.current_location_id WHERE c.id = ?""", (cid,)).fetchone()
            action = conn.execute(
                """SELECT id, speaker_name, text, count(*) OVER () AS turn FROM messages
                   WHERE campaign_id = ? AND role = 'player' ORDER BY rowid DESC LIMIT 1""", (cid,)).fetchone()
            last = conn.execute("SELECT id FROM messages WHERE campaign_id = ? ORDER BY rowid DESC LIMIT 1",
                                (cid,)).fetchone()
        fight = json.loads(scene["combat_json"] or "{}") or {}
        turn = action["turn"] if action else 0
        token = secrets.token_hex(16)
        note = {
            "id": token, "session": self.sessions[cid], "campaign_id": cid, "campaign": scene["title"],
            "player_id": player["id"], "player": player["name"], "started_at": started.isoformat(timespec="milliseconds"),
            "turn": turn, "action_id": action["id"] if action else "", "actor": action["speaker_name"] if action else "",
            "action": action["text"] if action else "", "last_message_id": last["id"] if last else "",
            "location": scene["name"], "round": fight.get("round") if fight.get("active") else None,
        }
        now = time.monotonic()
        self.pending = {key: pair for key, pair in self.pending.items() if pair[0] > now}
        self.pending[token] = (now + MAX_SECONDS + 180, note)
        return {"id": token, "turn": turn, "started_at": note["started_at"], "limit": MAX_SECONDS}

    def claim(self, cid, player_id, token):
        expires, note = self.pending.get(token, (0, {}))
        if expires <= time.monotonic() or note["campaign_id"] != cid or note["player_id"] != player_id:
            return None
        return self.pending.pop(token)


def save(root: Path, note: dict, audio: bytes):
    """Un WAV mono lisible sur le PC, avec sa fiche JSON de même nom."""
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-vn",
         "-t", str(MAX_SECONDS + 1), "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"],
        input=audio, capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if pcm.returncode or len(pcm.stdout) < 3200:
        raise ValueError("Enregistrement vide ou illisible. Réessayez en parlant plus longtemps.")
    folder = root / note["session"]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(note["started_at"]).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}-tour-{note['turn']:04d}-{note['id']}.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        stream.writeframes(pcm.stdout)
    meta = {**note, "audio": path.name, "duration": round(len(pcm.stdout) / 32000, 2)}
    path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def notes(root: Path, cid: str):
    for path in root.glob("*/*.json"):
        try:
            note = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if note.get("campaign_id") == cid and re.fullmatch(r"[a-f0-9]{32}", note.get("id", "")):
            yield note, path.with_suffix(".wav")
