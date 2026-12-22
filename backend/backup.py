"""Sauvegardes locales de Chroniques. Exécuter avec python -m backend.backup."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR

FOLDERS = {"scenarios", "voices", "voice_bank", "audio_cache"}
EXPORT_FOLDERS = {"scenarios", "voices", "voice_bank"}
FILES = {"chroniques.db", "settings.json"}


def validate(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Échec du contrôle SQLite")
        db.execute("SELECT id FROM campaigns LIMIT 1")


def snapshot(source, target):
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    validate(target)


def daily(root=DATA_DIR):
    folder = root / "backups"
    target = folder / datetime.now().strftime("parties-%Y-%m-%d.db")
    if target.exists() or not (root / "chroniques.db").is_file():
        return
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "snapshot.db"
        snapshot(root / "chroniques.db", staged)
        staged.rename(target)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export(root=DATA_DIR, include_audio_cache: bool = False):
    folder = root / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / datetime.now().strftime("chroniques-%Y%m%d-%H%M%S-%f.zip")
    selected_folders = FOLDERS if include_audio_cache else EXPORT_FOLDERS
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "chroniques.db"
        snapshot(root / staged.name, staged)
        files = {staged.name: staged}
        if (root / "settings.json").is_file():
            files["settings.json"] = root / "settings.json"
        for name in sorted(selected_folders):
            sub = root / name
            if not sub.exists():
                continue
            for path in sub.rglob("*"):
                if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()):
                    files[path.relative_to(root).as_posix()] = path
        archive = Path(tmp) / target.name
        manifest = {}
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for name, path in files.items():
                manifest[name] = digest(path)
                z.write(path, name)
            z.writestr("manifest.json", json.dumps(manifest))
        with zipfile.ZipFile(archive) as z:
            for name, expected in manifest.items():
                with z.open(name) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                        raise ValueError(f"Fichier modifié pendant la sauvegarde : {name}")
        archive.rename(target)
    return target


def audio_cache_size_mb(root=DATA_DIR) -> float:
    cache_dir = Path(root) / "audio_cache"
    if not cache_dir.is_dir():
        return 0.0
    total = sum(p.stat().st_size for p in cache_dir.rglob("*") if p.is_file())
    return round(total / (1024 * 1024), 2)


def prune_audio_cache(root=DATA_DIR, max_mb: int = 250) -> dict:
    """Supprime les plus anciens WAV temporaires d'audio_cache si le dossier dépasse max_mb."""
    cache_dir = Path(root) / "audio_cache"
    if not cache_dir.is_dir():
        return {"deleted": 0, "freed_mb": 0.0, "remaining_mb": 0.0}
    files = [p for p in cache_dir.iterdir() if p.is_file() and p.suffix.lower() in (".wav", ".mp3", ".ogg")]
    entries = []
    total_bytes = 0
    for p in files:
        try:
            st = p.stat()
            entries.append((st.st_mtime, st.st_size, p))
            total_bytes += st.st_size
        except OSError:
            continue
    max_bytes = max(0, int(max_mb * 1024 * 1024))
    if total_bytes <= max_bytes:
        return {"deleted": 0, "freed_mb": 0.0, "remaining_mb": round(total_bytes / (1024 * 1024), 2)}
    target_bytes = int(max_bytes * 0.85)
    entries.sort(key=lambda item: item[0])  # plus anciens en premier
    deleted = 0
    freed = 0
    for _mtime, size, path in entries:
        if total_bytes <= target_bytes:
            break
        try:
            path.unlink()
            total_bytes -= size
            freed += size
            deleted += 1
        except OSError:
            continue
    return {
        "deleted": deleted,
        "freed_mb": round(freed / (1024 * 1024), 2),
        "remaining_mb": round(total_bytes / (1024 * 1024), 2),
    }


def list_backups(root=DATA_DIR) -> list[dict]:
    """Liste les sauvegardes locales (.zip et .db) dans data/backups/, triées de la plus récente à la plus ancienne."""
    folder = Path(root) / "backups"
    if not folder.is_dir():
        return []
    out = []
    for p in folder.iterdir():
        if not p.is_file() or p.suffix.lower() not in (".zip", ".db"):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({
            "filename": p.name,
            "kind": "zip" if p.suffix.lower() == ".zip" else "db",
            "size_mb": round(st.st_size / (1024 * 1024), 2),
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "_mtime": st.st_mtime,
        })
    out.sort(key=lambda item: item["_mtime"], reverse=True)
    for item in out:
        item.pop("_mtime", None)
    return out


def restore(archive, destination):
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError("Choisir un nouveau dossier pour la restauration")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp, zipfile.ZipFile(archive) as z:
        root = Path(tmp) / "data"
        root.mkdir()
        entries = json.loads(z.read("manifest.json"))
        if "chroniques.db" not in entries:
            raise ValueError("Base absente")
        for name, expected in entries.items():
            parts = name.split("/")
            if (name not in FILES and parts[0] not in FOLDERS) or any(
                not part or part in (".", "..") or ":" in part or "\\" in part or part.rstrip(" .") != part
                or Path(part).is_reserved() for part in parts
            ):
                raise ValueError(f"Chemin refusé : {name}")
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            if digest(path) != expected:
                raise ValueError(f"Fichier altéré : {name}")
        validate(root / "chroniques.db")
        with closing(sqlite3.connect(root / "chroniques.db")) as db, db:
            for table, field, folder in (("voice_catalog", "wav_path", "voice_bank"),
                                         ("voice_catalog", "npz_path", "voice_bank"),
                                         ("npcs", "voice_ref_audio", "voices")):
                for key, old in db.execute(f"SELECT id,{field} FROM {table} WHERE {field} != ''").fetchall():
                    new = destination / folder / Path(old).name
                    db.execute(f"UPDATE {table} SET {field}=? WHERE id=?", (str(new), key))
        validate(root / "chroniques.db")
        root.rename(destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("export")
    load = commands.add_parser("restore")
    load.add_argument("archive", type=Path)
    load.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(export() if args.action == "export" else restore(args.archive, args.destination))
