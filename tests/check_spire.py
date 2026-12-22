"""Contrôle du pack local de Prescott, sur une copie SQLite temporaire."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.database import Database
from backend.scenario_compiler import instantiate_scenario_pack, load_scenario_pack_by_id
from backend.world_engine import WorldEngine


def check():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "spire.db"
        db = Database(path)
        engine = WorldEngine(db)
        pack = load_scenario_pack_by_id("la_fleche_aveugle_au_ciel")
        state = instantiate_scenario_pack(db, engine, pack)
        cid = state["campaign"]["id"]
        player = state["players"][0]["id"]
        nodes = {n["node_key"]:n for n in db.list_story_nodes(cid)}
        final = nodes["node_sommet_autel"]
        url = f"/api/campaigns/{cid}/director/nodes/{final['id']}/confirm"
        def clock():
            return db.get_threat_clock_by_key(cid,"clk_cecite_bleu")
        with patch.object(main,"db",db), patch.object(main,"engine",engine), TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 1234)) as client:
            assert client.post(url).status_code == 409
            engine.advance_world_minutes(cid,120)
            for _ in range(12):
                engine.director.finalize_turn(cid,made_progress=False,in_combat=False)
            assert clock()["segments_filled"] == 0
            engine.apply_gm_intents(cid,player,{"move_to_location":nodes["node_salle_1_entree"]["location_id"]})
            engine.advance_world_minutes(cid,59)
            assert clock()["status"] == "active"
            WorldEngine(Database(path)).advance_world_minutes(cid,1)
            assert clock()["status"] == "triggered"
            engine.apply_gm_intents(cid,player,{"move_to_location":nodes["node_etude_plans"]["location_id"]})
            engine.director.discover_clue(cid,"clue_acces_salle_24")
            engine.director.sync_graph(cid)
            assert client.post(url).status_code == 409
            engine.apply_gm_intents(cid,player,{"move_to_location":final["location_id"]})
            engine.director.discover_clue(cid,"clue_prix_voeu")
            assert not db.has_story_flag(cid,"spire_climax_resolved")
            assert client.post(url).status_code == 200
            assert client.post(url).status_code == 409
            assert Database(path).has_story_flag(cid,"spire_climax_resolved")
            print("Horloge, accès, confirmation et reprise OK")


if __name__ == "__main__":
    check()
