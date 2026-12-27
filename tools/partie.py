"""Partie d'essai avec le vrai modèle, jouée par petits paquets de phrases, reprise là où elle s'est arrêtée.

    python tools/partie.py --dossier data/essais --base data/examen/partie.db --scenario <pack> --phrases phrases.json

phrases.json : {"nom de la partie": {"reflexion": 0, "phrases": [["Héros", "ce qu'il dit"], ...]}, ...}
Chaque partie a son dossier : sa base, et `journal.jsonl` avec une ligne par tour. La vraie partie n'est jamais ouverte en écriture.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path
from typing import Any


def prepare(data: Path, work: Path, code: Path, voice: bool = False) -> None:
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(data / "scenarios", work / "scenarios", dirs_exist_ok=True)
    (work / "settings.json").write_text(json.dumps({"tts_enabled": voice}), encoding="utf8")
    shutil.rmtree(work / "audio_cache", ignore_errors=True)  # une voix déjà en cache fausserait les temps
    if voice:
        shutil.copytree(data / "voice_bank", work / "voice_bank", dirs_exist_ok=True)
    models = sorted((data / "models").rglob("*UD-IQ2_XS-00001-of-*.gguf")) or sorted((data / "models").rglob("*.gguf"))
    os.environ.setdefault("MJ_LLAMA_MODEL", str(models[0]))
    os.environ.update(CHRONIQUES_DATA_DIR=str(work), MJ_LLAMA_PORT="18099", MJ_LLM_BACKEND="llama_cpp")
    sys.path.insert(0, str(code))


def begin(folder: Path, base: Path, pack: str) -> str:
    """Nouvelle partie avec les héros d'une ancienne, remis à neuf."""
    from backend.database import Database, new_id
    from backend.scenario_compiler import instantiate_scenario_pack, load_scenario_pack_by_id
    from backend.world_engine import WorldEngine
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / "anciens.db"
    shutil.copy2(base, copy)
    old = Database(copy)
    heroes = [p for c in old.list_campaigns() for p in old.list_players(c["id"], everyone=True) if p.get("claimed")]
    db = Database(folder / "partie.db")
    cid = instantiate_scenario_pack(db, WorldEngine(db), load_scenario_pack_by_id(pack))["campaign"]["id"]
    for p in heroes:
        db.create_player(cid, {**p, "id": (pid := new_id("pj")), "hp": p["hp_max"], "conditions": []})
        db.claim_player(cid, pid, f"essai-{p['name']}")
    (folder / "campagne.txt").write_text(cid, encoding="utf8")
    return cid


async def _silence(event: dict[str, Any]) -> None:
    """Sans destinataire, le jeu ne fabriquerait pas la voix."""


async def play(folder: Path, cid: str, think: int, lines: list[list[str]], config: Any) -> None:
    from backend.database import Database
    from backend.gm_orchestrator import GMOrchestrator
    from backend.memory import MemoryManager
    from backend.world_engine import WorldEngine
    db = Database(folder / "partie.db")
    engine = WorldEngine(db)
    gm = GMOrchestrator(db, engine, MemoryManager(db))
    config.settings._data["llm_think_tokens"] = think
    log = folder / "journal.jsonl"
    done = len(log.read_text(encoding="utf8").splitlines()) if log.exists() else 0
    for n, (name, text) in enumerate(lines, done + 1):
        engine.rng = random.Random(n)
        hero = next(p for p in db.list_players(cid) if p["name"].casefold().startswith(name.casefold()))
        fighter = engine.current_fighter(cid)
        if fighter and text.startswith("!"):  # « ! » : celui dont c'est le tour
            hero = db.get_player(fighter["id"])
        text = text.lstrip("! ")
        start = time.time()
        try:
            out, error = await gm.handle_player_turn(cid, hero["id"], hero["name"], text, emit=_silence), ""
            await gm.settle_background(cid)
        except Exception as exc:  # la table verrait ce message et rejouerait
            out, error = {}, f"{type(exc).__name__} : {exc}"
        snap = engine.get_snapshot(cid)
        told = out.get("messages") or ([out["assistant"]] if out.get("assistant") else [])
        times = out.get("timings") or {}
        entry = {
            "tour": n, "heros": hero["name"], "dit": text, "refus": error, "lieu": (snap["current_location"] or {}).get("name", ""),
            "reponse": [[m.get("speaker_name") if m.get("role") == "npc" else "", m["text"]] for m in told], "faits": out.get("facts") or [],
            "premier": times.get("t_first_sentence") or 0, "son": times.get("t_first_audio") or 0, "total": round(time.time() - start, 1), "repris": times.get("rewritten", 0),
            "indices": len(snap["director"]["clues_found"]), "etapes": sum(x["status"] == "resolved" for x in snap["director"]["nodes"]),
            "combat": bool(snap["combat"].get("active")), "pv": {p["name"]: p["hp"] for p in snap["players"]}, "fin": bool(snap["ending"]),
        }
        with log.open("a", encoding="utf8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(f"\n[{folder.name} {n}] @{entry['lieu']} {hero['name']} : {text}  ({entry['premier']:.1f}/son {entry['son']:.1f}/{entry['total']:.0f}s"
              f"{', repris' if entry['repris'] else ''}, {entry['indices']} indices, {entry['etapes']} étapes{', COMBAT' if entry['combat'] else ''})")
        for f in entry["faits"]:
            print("   ", f[:170])
        for who, said in entry["reponse"]:
            print(f"  {who or '—'} : {said}")
        if error:
            print("  REFUS :", error)
        sys.stdout.flush()
        if entry["fin"]:
            print("=== FIN ===", json.dumps(snap["ending"], ensure_ascii=False)[:600])
            break


async def run(args: argparse.Namespace) -> None:
    from backend import config, llama_service
    llama_service.LLAMA_CPP_DIR = args.donnees / "llama_cpp"
    games = json.loads(args.phrases.read_text(encoding="utf-8-sig"))
    if not await llama_service.llama_service.ensure_running(300):
        raise SystemExit("Le modèle ne démarre pas.")
    if args.voix:
        from backend.tts_service import tts_service
        await tts_service.warmup()
        await llama_service.llama_service.warmup()  # comme au lancement du jeu
    try:
        for name, game in games.items():
            folder = args.dossier / name
            mark = folder / "campagne.txt"
            cid = mark.read_text(encoding="utf8") if mark.exists() else begin(folder, args.base, args.scenario)
            await play(folder, cid, int(game.get("reflexion", 0)), game["phrases"], config)
    finally:
        if not args.garder:
            await llama_service.llama_service.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve().parents[1]
    parser.add_argument("--dossier", type=Path, required=True)
    parser.add_argument("--donnees", type=Path, default=here / "data", help="dossier data avec le modèle et les scénarios")
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--phrases", type=Path, required=True)
    parser.add_argument("--garder", action="store_true", help="laisse le modèle chargé pour le paquet suivant")
    parser.add_argument("--voix", action="store_true", help="fabrique aussi la voix et mesure le premier son")
    args = parser.parse_args()
    prepare(args.donnees, args.dossier / "travail", here, args.voix)
    asyncio.run(run(args))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    main()
