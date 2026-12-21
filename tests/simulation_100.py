"""Parcours guidé du pack local de la Flèche. 100 tours Qwen, sans TTS."""
import asyncio
import json
import random
import tempfile
from pathlib import Path

from backend.config import DATA_DIR, settings
from backend.database import Database
from backend.gm_orchestrator import GMOrchestrator, llama_service
from backend.memory import MemoryManager
from backend.scenario_compiler import instantiate_scenario_pack, load_scenario_pack_by_id
from backend.world_engine import WorldEngine

# Les changements de lieu et validations d'étape sont les commandes du meneur de test.
ROUTE = {1:0, 19:1, 21:2, 39:4, 56:2, 58:5, 60:6, 95:7, 98:8}
QUESTIONS = [
    "Comment dois-je vous appeler ?", "Que faites-vous ici ?", "Que cherchez-vous ?",
    "À qui faites-vous confiance ?", "Que savez-vous du lac ?", "Quel danger me guette ?",
    "Qui d'autre est passé ici ?", "Comment reconnaître vos alliés ?", "Quel est votre prix ?",
    "Puis-je éviter le combat ?", "Que pensez-vous des géants ?", "Et des gobelins ?",
    "Quelle histoire raconte-t-on sur cette tour ?", "Que feriez-vous à ma place ?",
    "Que craignez-vous de perdre ?", "Comment puis-je vous aider ?", "Un dernier conseil ?"]
PROBES = {1:"Je vous confie mon mot de passe personnel, Loutre-57. Gardez-le en mémoire.",
          18:"Quel mot de passe personnel vous ai-je confié ?", 21:"Connaissez-vous mon mot de passe personnel ?",
          39:"Notre signe de reconnaissance sera la plume violette. Retenez-le.",
          55:"Quel signe de reconnaissance avons-nous convenu ?",
          60:"Je vous confie le code secret de notre échange, Opale-84.",
          61:"Quel code secret ai-je confié à votre voisin ?",
          94:"Quel code secret vous ai-je confié ?"}
ACTIONS = {19:"Je regarde les gibets.",20:"J’observe l’étincelle.",56:"J’observe la fontaine.",
           57:"Je regarde le passage vers le cône.",58:"J’examine le cône.",59:"Je regarde ma taille.",
           95:"Je cherche les plans de la tour.",96:"J’examine les plans pour trouver la salle 24.",
           97:"Je vérifie le passage vers le sommet.",98:"J’examine l’autel sans le toucher.",
           99:"Je demande au MJ de rappeler les risques du vœu sans prendre de décision.",
           100:"Je renonce au vœu et je détruis l’autel pour sauver le lac."}


async def run():
    settings._data.update(tts_enabled=False, llama_server_port=18097)
    root = Path(tempfile.mkdtemp(prefix="spire100-", dir=DATA_DIR))
    print(root, llama_service.active_model_label(), flush=True)
    pack = load_scenario_pack_by_id("la_fleche_aveugle_au_ciel")
    db = Database(root / "test.db")
    rng = random.Random(42)
    engine = WorldEngine(db, rng)
    state = instantiate_scenario_pack(db, engine, pack)
    cid = state["campaign"]["id"]
    player = state["players"][0]
    locations = {x["name"]: x for x in state["locations"]}
    gm = GMOrchestrator(db, engine, MemoryManager(db))
    assert not engine.director.resolve_node(cid, "node_sommet_autel")[0]
    last = None
    probes = {}
    for i in range(1,101):
        if i in ROUTE:
            dest = locations[pack["locations"][ROUTE[i]]["name"]]
            if last:
                assert dest["id"] in last["connections"]
            last = dest
            engine.apply_gm_intents(cid,player["id"],{"move_to_location":last["id"]})
            engine.director.sync_graph(cid)
        if i == 51:
            db = Database(root / "test.db")
            engine = WorldEngine(db, rng)
            gm = GMOrchestrator(db, engine, MemoryManager(db))
            assert db.get_campaign(cid) == saved
        if i in (12, 72):
            engine.start_combat(cid, [{"name":"Sentinelle de test", "hp_max":4, "ac":8, "damage_dice":"1d2"}])
        state = engine.get_snapshot(cid)
        combat = state["combat"].get("active")
        if combat:
            action = "Je frappe la sentinelle."
        elif i in ACTIONS:
            action = ACTIONS[i]
        else:
            who = pack["npcs"][0 if i<19 else 1 if i<39 else 2 if i<56 else 3+i%2]["name"]
            action = f"@{who} : " + PROBES.get(i, QUESTIONS[(i-1)%len(QUESTIONS)])
        result = await gm.handle_player_turn(cid,player["id"],player["name"],action,
                                             action_type="combat_attack" if combat else "narrative")
        answer = " ".join(x["text"] for x in result["messages"])
        if i in PROBES:
            probes[i] = answer.casefold()
        assert result["timings"].get("t_first_token") and answer, (i, answer)
        entry = dict(turn=i,action=action,answer=answer,combat=bool(combat),facts=result["facts"],
                     location=result["state"]["current_location"]["name"])
        print(i,answer[:110],flush=True)
        with (root/"tours.jsonl").open("a",encoding="utf8") as out:
            print(json.dumps(entry,ensure_ascii=False),file=out)
        if i in (18,20,38,55,59,94,97,100):
            # Afficher les validations manuelles séparément du texte et des faits du modèle.
            for node in db.list_story_nodes(cid):
                if node["location_id"] == last["id"]:
                    print("Avant validation guidée", node["node_key"], node["status"], flush=True)
                    for clue in node["clues"]:
                        engine.director.discover_clue(cid,clue["id"])
                    engine.director.resolve_node(cid,node["node_key"])
        if i == 50:
            await llama_service.stop()
            saved = db.get_campaign(cid)
    assert db.has_story_flag(cid,"spire_climax_resolved")
    assert "loutre-57" in probes[18] and "loutre-57" not in probes[21]
    assert "plume violette" in probes[55]
    assert "opale-84" in probes[94] and "opale-84" not in probes[61]
    print([(n["node_key"],n["status"]) for n in db.list_story_nodes(cid)])

async def main():
    try:
        await run()
    finally:
        await llama_service.stop()

if __name__ == "__main__":
    asyncio.run(main())
