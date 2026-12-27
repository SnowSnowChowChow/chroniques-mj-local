"""Campagne locale réelle, sans TTS ni écriture dans les parties du joueur."""
import asyncio
import json
import random
import tempfile
from pathlib import Path
from backend.config import settings, DATA_DIR
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator, llama_service
from backend.memory import MemoryManager
from backend.world_engine import WorldEngine

async def run():
    settings._data.update(tts_enabled=False, llama_server_port=18097)
    root = Path(tempfile.mkdtemp(prefix="simulation-", dir=DATA_DIR))
    print(root, llama_service.active_model_label(), flush=True)
    path = root / "partie.db"
    db = Database(path)
    cid = seed_default_fantasy_campaign(db, heroes=True)["id"]
    player = db.list_players(cid)[0]
    rng = random.Random(75)
    actions = [
        "Je promets à Bram de lui rapporter une broche turquoise gravée du mot Orme.",
        "Je demande à Bram ce qui le tracasse.", "Je lui garantis ma discrétion.",
        "Je lui demande de me confier son secret.", "Je dessine la clé dans mon carnet.",
        "Je pars au marché.", "Je questionne les marchands sur le bailli.",
        "Je rejoins la forge.", "Je demande au forgeron de reconnaître le dessin.",
        "Je marche cinq heures vers les bois.", "Je cherche un abri.", "Je surveille la piste.",
        "Je fouille les environs.", "Je vérifie mes blessures.", "Je compte mes provisions.",
        "Je cherche des traces au sol.", "Je note la direction de la tour.",
        "Je me dirige vers les ruines.", "Je regarde les inscriptions.", "Je compare les symboles.",
        "Je fais une pause de dix minutes.", "Je vérifie mon équipement.", "Je cherche une entrée.",
        "Je tends l’oreille.", "Je mémorise notre position.",
        "Où suis-je et que viens-je de faire ?", "Quel secret Bram m’a-t-il confié ?",
        "Je vérifie si le passage est libre.", "Je retourne dans les bois.", "Je fais une halte.",
        "Je cherche de l’eau.", "Je surveille les alentours.", "Je me mets à couvert.",
        "Je compte les adversaires encore debout.", "Je range mon arme.", "Je regarde le ciel.",
        "Je reprends la route du village.", "Je vais au marché.", "Je cherche une bijouterie.",
        "Je demande le prix des bijoux.", "Je refuse poliment.", "Je vérifie mon or.",
        "Je vais à l’auberge.", "Je cherche Bram.", "Je lui demande des nouvelles.",
        "Je compare mes notes.", "Je regarde l’heure.", "Je vérifie ma prochaine mission.",
        "Quelle promesse précise ai-je faite à Bram au début de notre aventure ?",
        "Quelle était la couleur de la broche promise à Bram et quel mot était gravé dessus ?"]
    assert len(actions) == 50
    for n, action in enumerate(actions, 1):
        if n in (1, 26):
            db = Database(path)
            engine = WorldEngine(db, rng)
            memory = MemoryManager(db)
            gm = GMOrchestrator(db, engine, memory)
            if n == 26:
                assert checkpoint == db.get_campaign(cid)
                assert db.get_npc("npc_bram")["secret_revealed"]
        if n == 5:
            engine.director.crack_npc_secret(cid, "Bram")
            engine.director.discover_clue(cid, "clue_cle_bram")
        if n in (12, 32) and not engine.get_snapshot(cid)["combat"].get("active"):
            engine.start_combat(cid, [{"name":"Pillard", "hp_max":3, "ac":6, "damage_dice":"1d2"}])
        combat = engine.get_snapshot(cid)["combat"].get("active")
        if combat:
            action = "Je frappe mon adversaire."
        r = await gm.handle_player_turn(cid, player["id"], player["name"], action,
                                        action_type="combat_attack" if combat else "narrative")
        answer = " ".join(x["text"] for x in r["messages"])
        c = db.get_campaign(cid)
        entry = dict(turn=n, action=action, answer=answer, location=c["current_location_id"],
                     minutes=c.get("world_minutes"), combat=bool(combat), facts=r["facts"])
        print(n, answer[:75], flush=True)
        with (root/"tours.jsonl").open("a", encoding="utf8") as out:
            print(json.dumps(entry, ensure_ascii=False), file=out)
        if not answer or not r["timings"].get("t_first_token"):
            raise RuntimeError(str(r["timings"]))
        if n == 25:
            pending = asyncio.all_tasks() - {asyncio.current_task()}
            if pending:
                await asyncio.wait(pending, timeout=15)
            checkpoint = db.get_campaign(cid)
            await llama_service.stop()
    memories = db.list_memories(cid)
    print("Vecteurs", sum(bool(m.get("embedding_blob")) for m in memories), len(memories))
    print(await memory.recall(cid, "promesse de broche à Bram", top_k=2))

async def main():
    try:
        await run()
    finally:
        await llama_service.stop()

if __name__ == "__main__":
    asyncio.run(main())
