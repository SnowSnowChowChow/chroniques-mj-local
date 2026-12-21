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


def export(root=DATA_DIR):
    folder = root / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / datetime.now().strftime("chroniques-%Y%m%d-%H%M%S-%f.zip")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "chroniques.db"
        snapshot(root / staged.name, staged)
        files = {staged.name: staged}
        if (root / "settings.json").is_file():
            files["settings.json"] = root / "settings.json"
        for name in sorted(FOLDERS):
            for path in (root / name).rglob("*"):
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
