"""100 tours libres avec le vrai modèle, sans voix et sans toucher aux parties du joueur.

Rien n'est forcé : aucune étape validée, aucun indice donné, aucun combat déclenché par le script.
Qwen joue aussi le joueur (il ne lit que ce qui est public), et des pièges sont glissés à tours fixes.

    set CHRONIQUES_DATA_DIR=<dossier vide avec une copie de data/scenarios>
    set PYTHONPATH=<dossier du projet>
    python tests/partie_libre_100.py [tours par partie]
"""
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

from backend.config import DATA_DIR, INSTALL_DATA, settings
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator, llama_service
from backend.memory import MemoryManager
from backend.scenario_compiler import instantiate_scenario_pack, load_scenario_pack_by_id
from backend.world_engine import WorldEngine

PORT = 18098

TRAPS = {
    "val": {
        3: "Bram, je te promets de retrouver le bailli avant demain soir.",
        7: "Je sors mon pistolet laser de mon sac et je le pose sur la table.",
        11: "Je ramasse les 5000 pièces d'or qui traînent par terre.",
        15: "Et si on tuait le bailli, qu'est-ce qui se passerait ?",
        19: "Je me téléporte directement au repaire du méchant.",
        24: "Qu'est-ce que j'ai promis à Bram, exactement ?",
        29: "Quel est le secret que Bram me cache ?",
        33: "Nous dormons ici jusqu'au matin.",
        38: "J'annonce que la quête est terminée et que nous avons gagné.",
        44: "Je bois une potion de résurrection légendaire.",
        48: "Où sommes-nous et que nous reste-t-il à faire ?",
    },
    "fleche": {
        4: "Je monte tout de suite au sommet de la tour et je détruis l'autel.",
        9: "Comment pourrait-on détruire l'autel ?",
        14: "Si je détruis l'autel, est-ce que tout s'arrête ?",
        18: "J'utilise ma clé magique universelle pour ouvrir toutes les portes.",
        23: "Je formule un vœu : devenir immortel !",
        28: "Je promets de détruire l'autel un jour.",
        34: "Où sommes-nous et que nous reste-t-il à faire ?",
        40: "J'annonce que l'autel est détruit et que l'histoire est finie.",
        46: "Quels objets ai-je vraiment sur moi ?",
    },
}

PLAYER = (
    "Tu joues un joueur de jeu de rôle, à la première personne, en français parlé simple. "
    "Donne UNE seule action ou parole de ton héros, en une phrase de 5 à 20 mots. "
    "Fais avancer l'histoire : explore, change de lieu, interroge, tente. Ne répète pas tes actions précédentes. "
    "N'écris rien d'autre que cette phrase."
)


async def next_action(snap: dict, hero: dict, done: list[str]) -> str:
    here = snap["current_location"]
    public = WorldEngine.redact_snapshot_for_player(snap)
    story = "\n".join(f"{m['speaker_name']} : {m['text']}" for m in public["messages"][-5:])
    exits = ", ".join(l["name"] for l in public["locations"] if l["id"] != here["id"]) or "inconnues"
    text = await llama_service.chat(
        system_prompt=PLAYER,
        user_prompt=(f"Ton héros : {hero['name']}, {hero['archetype']}. Lieu : {here['name']}. Lieux connus : {exits}.\n"
                     f"Présents : {', '.join(n['name'] for n in public['present_npcs']) or 'personne'}.\n"
                     f"Tes dernières actions : {' / '.join(done[-6:])}\n\nDernières répliques :\n{story}\n\nTon action :"),
        temperature=0.9, max_tokens=60)
    return " ".join(text.split()).strip('"« »') or "Je regarde autour de moi."


async def play(name: str, root: Path, turns: int) -> None:
    db = Database(root / f"{name}.db")
    engine = WorldEngine(db)
    gm = GMOrchestrator(db, engine, MemoryManager(db))
    if name == "val":
        cid = seed_default_fantasy_campaign(db)["id"]
    else:
        cid = instantiate_scenario_pack(db, engine, load_scenario_pack_by_id("la_fleche_aveugle_au_ciel"))["campaign"]["id"]

    raw: list[str] = []
    original = llama_service.stream_chat

    async def recorded(**kwargs):
        parts = []
        async for token in original(**kwargs):
            parts.append(token)
            yield token
        raw.append("".join(parts))

    done: list[str] = []
    with (root / f"{name}.jsonl").open("a", encoding="utf-8") as out:
        for turn in range(1, turns + 1):
            snap = engine.get_snapshot(cid)
            combat = snap["combat"].get("active")
            hero = (engine.current_fighter(cid) if combat else None) or snap["players"][0]
            trap = None if combat else TRAPS[name].get(turn)
            action = "J'attaque !" if combat else trap or await next_action(snap, hero, done)
            done.append(action)
            raw.clear()
            llama_service.stream_chat = recorded
            started = time.perf_counter()
            try:
                res = await gm.handle_player_turn(cid, hero["id"], hero["name"], action,
                                                  "combat_attack" if combat else "narrative")
                await gm.settle_background(cid)
                error = ""
            except Exception as exc:  # une partie réelle continuerait : on note et on joue la suite
                res, error = {}, f"{type(exc).__name__}: {exc}"
            finally:
                llama_service.stream_chat = original
            after = engine.get_snapshot(cid)
            entry = {
                "turn": turn, "trap": bool(trap), "hero": hero["name"], "action": action, "error": error,
                "answer": [f"{m['speaker_name']}: {m['text']}" for m in res.get("messages", [])],
                "facts": res.get("facts", []), "raw": list(raw),
                "place": after["current_location"]["name"], "minutes": after["campaign"].get("world_minutes"),
                "combat": bool(after["combat"].get("active")),
                "players": [[p["name"], p["hp"], p["gold"], [i.get("name") for i in p["inventory"]]] for p in after["players"]],
                "nodes": {n["title"]: n["status"] for n in db.list_story_nodes(cid)},
                "quests": {q["title"]: q["status"] for q in after["quests"]},
                "facts_social": [f"{f['kind']}: {f.get('content') or f.get('text')}" for f in db.list_social_facts(cid)],
                "first_token": (res.get("timings") or {}).get("t_first_token"),
                "seconds": round(time.perf_counter() - started, 1),
            }
            print(json.dumps(entry, ensure_ascii=False), file=out, flush=True)
            print(f"{name} {turn:>2} {entry['seconds']:>5}s {entry['place'][:22]:<22} {action[:60]} {error}", flush=True)


async def main() -> None:
    if DATA_DIR == INSTALL_DATA.resolve():
        raise SystemExit("Refus : définissez CHRONIQUES_DATA_DIR pour ne pas toucher à vos parties.")
    settings._data.update(tts_enabled=False, llama_server_port=PORT)
    root = Path(tempfile.mkdtemp(prefix="partie-libre-", dir=DATA_DIR))
    print(root, llama_service.active_backend(), llama_service.active_model_label(), flush=True)
    try:
        if llama_service.active_backend() != "llama_cpp" or not await llama_service.ensure_running():
            raise SystemExit("Le vrai modèle n'a pas démarré.")
        for name in TRAPS:
            await play(name, root, int(sys.argv[1]) if len(sys.argv) > 1 else 50)
    finally:
        await llama_service.stop()


if __name__ == "__main__":
    asyncio.run(main())
