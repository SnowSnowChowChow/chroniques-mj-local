"""Tests complets du Directeur d'Histoire (Story Director) et du Compilateur de Scénarios (PDF/MD/JSON)."""
from __future__ import annotations

import starters
import asyncio
import random
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import SCENARIOS_DIR
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator
from backend.main import app
from backend.memory import MemoryManager
from backend.scenario_compiler import (
    detect_language,
    extract_source_text,
    import_scenario_file,
    list_scenario_library,
    load_scenario_pack_by_id,
)
from backend.world_engine import WorldEngine


def test_story_director_nodes_clocks_and_secrets() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "director.db")
        engine = WorldEngine(db, rng=random.Random(99))
        camp = seed_default_fantasy_campaign(db, heroes=True)
        cid = camp["id"]

        snap = engine.get_snapshot(cid)
        director = snap["director"]
        assert director["enabled"] is True
        assert len(director["nodes"]) == 5
        assert len(director["clocks"]) == 2

        # Vérifier les fiches PNJ enrichies (motivations / knows / secrets / crack_condition)
        bram = db.get_npc("npc_bram")
        assert bram is not None
        assert bram["knows"]
        assert bram["crack_condition"]
        assert bram["secret_revealed"] is False

        # 1. Nœud climax verrouillé tant que spire_located n'est pas posé
        climax = db.get_story_node_by_key(cid, "node_tour_brasero")
        assert climax is not None and climax["status"] == "locked"

        # 2. Découvrir un indice -> pose le flag automatiquement
        clue, facts = engine.director.discover_clue(cid, "clue_cle_bram")
        assert clue is not None and clue["found"] is True
        assert db.has_story_flag(cid, "has_crypt_key") is True
        assert any("Indice découvert" in f for f in facts)

        # 3. Percer un secret PNJ -> secret_revealed=True + flag posé
        updated_bram, s_facts = engine.director.crack_npc_secret(cid, "Bram")
        assert updated_bram is not None and updated_bram["secret_revealed"] is True
        assert any("Secret percé" in f for f in s_facts)

        # 4. Résoudre node_bois_embuscade -> pose spire_located -> débloque node_tour_brasero !
        resolved, r_facts = engine.director.resolve_node(cid, "node_bois_embuscade")
        assert resolved is not None and resolved["status"] == "resolved"
        assert db.has_story_flag(cid, "spire_located") is True
        climax_after = db.get_story_node_by_key(cid, "node_tour_brasero")
        assert climax_after is not None and climax_after["status"] == "available"
        assert any("piste débloquée" in f or "scène accessible" in f for f in r_facts)

        # 5. Horloge de menace : échec critique (+2) -> atteint palier 2 !
        m_facts, m_events = engine.director.process_turn_mechanics(
            cid,
            rolls=[{"success": False, "is_critical_failure": True}],
        )
        clk_brasero = db.get_threat_clock_by_key(cid, "clk_rituel_brasero")
        assert clk_brasero is not None and clk_brasero["segments_filled"] == 2
        assert len(m_events) == 1  # Palier à 2/6 déclenché !

        # 6. Détecteur anti-stagnation (3 tours sans progrès -> +1 segment automatique)
        for _ in range(3):
            s_facts_turn, _ = engine.director.finalize_turn(cid, made_progress=False, in_combat=False)
        clk_after_stag = db.get_threat_clock_by_key(cid, "clk_rituel_brasero")
        assert clk_after_stag is not None and clk_after_stag["segments_filled"] == 3

        # 7. Remplir l'horloge secrète clk_taupe_conseil -> déclenchement + passage visible + trigger_flag
        _, _, evs = engine.director.tick_clock(cid, "clk_taupe_conseil", delta=4, reason="test")
        clk_taupe = db.get_threat_clock_by_key(cid, "clk_taupe_conseil")
        assert clk_taupe is not None
        assert clk_taupe["status"] == "triggered"
        assert clk_taupe["hidden"] is False
        assert db.has_story_flag(cid, "assassins_dispatched") is True
        assert any("HORLOGE COMPLÈTE" in e for e in evs)

        # 8. Neutraliser clk_rituel_brasero via stop_flag
        engine.director.set_flag(cid, "ritual_stopped")
        clk_stopped = db.get_threat_clock_by_key(cid, "clk_rituel_brasero")
        assert clk_stopped is not None and clk_stopped["status"] == "stopped"

        # 9. Vérifier le prompt du GMOrchestrator (présence DIRECTEUR D'HISTOIRE, Sait, [CACHE], [CRAQUAGE])
        gm = GMOrchestrator(db, engine, MemoryManager(db))
        fresh_snap = engine.get_snapshot(cid)
        prompt = gm._build_dynamic_user_prompt(
            snapshot=fresh_snap,
            recalled_memories=[],
            actual_pid=fresh_snap["players"][0]["id"],
            actual_pname=fresh_snap["players"][0]["name"],
            player_text="J'interroge Dame Lyra.",
            facts=[],
            allow_roll=True,
            director_events=["[HORLOGE] Un cri retentit dehors !"],
        )
        assert "DIRECTEUR D'HISTOIRE" in prompt
        # Sans raison de parler, le secret reste hors du prompt : seul ce qui le ferait céder y est.
        assert "[CACHE]: il cache quelque chose" in prompt and "[CRAQUAGE]:" not in prompt
        assert "ÉVÉNEMENT OBLIGATOIRE" in prompt


def test_scenario_compiler_pdf_markdown_and_library() -> None:
    # 1. Vérifier les packs de la bibliothèque locale
    lib = list_scenario_library(SCENARIOS_DIR)
    pack_ids = {s["pack_id"] for s in lib}
    assert "la_fleche_aveugle_au_ciel" in pack_ids
    assert "lady_blackbird" in pack_ids

    # 2. Extraction PDF réelle (si les sources CC ont été téléchargées)
    spire_pdf = SCENARIOS_DIR / "sources" / "24_Sky-Blind_Spire.pdf"
    if spire_pdf.exists():
        txt, meta = extract_source_text(spire_pdf.name, spire_pdf.read_bytes())
        assert meta["format"] == "pdf"
        assert meta["pages"] == 1
        assert meta["language"] == "en"
        assert "Titardinal" in txt

    lb_pdf = SCENARIOS_DIR / "sources" / "lady_blackbird.pdf"
    if lb_pdf.exists():
        txt_lb, meta_lb = extract_source_text(lb_pdf.name, lb_pdf.read_bytes())
        assert meta_lb["pages"] >= 10
        assert "Hand of Sorrow" in txt_lb

    assert detect_language("The dungeon door opens into a dark chamber with goblins.") == "en"
    assert detect_language("La porte du donjon s'ouvre dans une salle sombre avec des gobelins.") == "fr"

    # 3. Instanciation complète dans une DB temporaire + import Markdown sans LLM
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "compiler.db")
        engine = WorldEngine(db, rng=random.Random(7))

        pack = load_scenario_pack_by_id("la_fleche_aveugle_au_ciel")
        assert pack is not None
        snap = starters.start(db, engine, pack)
        assert snap["campaign"]["title"] == "La Flèche Aveugle au Ciel"
        assert len(snap["locations"]) == 9
        assert len(snap["npcs"]) >= 5  # Le scénario peut gagner un personnage
        assert len(snap["director"]["nodes"]) == 8
        assert len(snap["director"]["clocks"]) == 3

        md_bytes = (
            "# Le Crypte du Corbeau\n\n"
            "## L'Entrée Brumeuse\nUne grille de fer rouillée barre l'accès au caveau sous les ifs.\n\n"
            "## La Salle du Sceau\nUn autel fendu renferme le journal du dernier gardien et une ombre veille.\n"
        ).encode("utf-8")
        res = asyncio.run(
            import_scenario_file(
                db,
                engine,
                filename="crypte_corbeau.md",
                raw_bytes=md_bytes,
                use_ai=False,
                save_pack=False,
            )
        )
        assert res["snapshot"]["campaign"]["title"] == "Le Crypte du Corbeau"
        assert len(res["snapshot"]["locations"]) == 2
        assert len(res["snapshot"]["director"]["clocks"]) >= 1


def test_director_and_scenario_api() -> None:
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234)) as client:
        # 1. Bibliothèque accessible
        lib_r = client.get("/api/scenarios/library")
        assert lib_r.status_code == 200
        scenarios = lib_r.json()["scenarios"]
        assert any(s["pack_id"] == "la_fleche_aveugle_au_ciel" for s in scenarios)
        assert any(s["pack_id"] == "lady_blackbird" for s in scenarios)

        # 2. Charger un scénario depuis la bibliothèque, tester ses endpoints Directeur puis nettoyer
        load_r = client.post("/api/scenarios/library/la_fleche_aveugle_au_ciel/load")
        assert load_r.status_code == 200
        snap = load_r.json()
        cid = snap["campaign"]["id"]
        try:
            dir_r = client.get(f"/api/campaigns/{cid}/director")
            assert dir_r.status_code == 200
            ddata = dir_r.json()
            assert ddata["enabled"] is True
            assert len(ddata["clocks"]) == 3

            clk_id = ddata["clocks"][0]["id"]
            tick_r = client.post(
                f"/api/campaigns/{cid}/director/clocks/{clk_id}/tick",
                json={"delta": 1, "reason": "test API"},
            )
            assert tick_r.status_code == 200
            assert tick_r.json()["clock"]["segments_filled"] == 1

            flag_r = client.post(
                f"/api/campaigns/{cid}/director/flags",
                json={"flag_key": "altar_route_found", "label": "Plans de la 24e salle"},
            )
            assert flag_r.status_code == 200
            assert flag_r.json()["created"] is True
        finally:
            client.delete(f"/api/campaigns/{cid}")

        # 3. Tester l'endpoint /api/scenarios/import avec un fichier Markdown (mode rapide use_ai=false)
        md_content = b"# Tour de Test\n\n## Parvis\nUn parvis battu par la pluie et garde par deux mercenaires.\n\n## Donjon\nLe seigneur noir y prepare son sort.\n"
        imp_r = client.post(
            "/api/scenarios/import",
            files={"file": ("tour_de_test.md", md_content, "text/markdown")},
            data={"use_ai": "false"},
        )
        assert imp_r.status_code == 200
        imp_data = imp_r.json()
        imp_cid = imp_data["state"]["campaign"]["id"]
        imp_pack_path = Path(imp_data["pack_path"])
        try:
            assert imp_data["state"]["campaign"]["title"] == "Tour de Test"
        finally:
            client.delete(f"/api/campaigns/{imp_cid}")
            if imp_pack_path.exists():
                imp_pack_path.unlink()

        # 4. Tester le catalogue des 50 scénarios sources + l'API des 200 voix référencées en SQLite
        src_r = client.get("/api/scenarios/sources")
        assert src_r.status_code == 200
        src_data = src_r.json()
        assert src_data["total"] == 50
        assert len(src_data["categories"]) == 5

        vc_r = client.get("/api/voices/catalog")
        assert vc_r.status_code == 200
        vc_data = vc_r.json()
        assert vc_data["total"] >= 200
        assert "japonais" in vc_data["facets"]["accents"]
        assert "americain" in vc_data["facets"]["accents"]
        assert "africain_ouest" in vc_data["facets"]["accents"]


def test_fiction_clock_3tier_memory_and_200_voice_matching() -> None:
    from backend.voice_bank import voice_bank

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "clock_mem.db")
        engine = WorldEngine(db, rng=random.Random(11))
        camp = seed_default_fantasy_campaign(db, heroes=True)
        cid = camp["id"]

        # 1. Horloge fictionnelle : en combat actif -> plafonné à 1 min même si elapsed=45
        applied, ticks, _ = engine.advance_world_minutes(cid, 45, in_combat=True)
        assert applied == 1
        assert ticks == 0

        # 2. Voyage de 5 heures (300 min) hors combat -> +5h, changement de tranche/jour et 5 ticks d'horloge !
        applied_t, ticks_t, facts_t = engine.advance_world_minutes(cid, 300, in_combat=False)
        assert applied_t == 300
        assert ticks_t == 5
        assert any("5 h" in f for f in facts_t)
        fresh = db.get_campaign(cid)
        assert fresh is not None and fresh["day"] == 1 and fresh["time_of_day"] == "Nuit"

        # 3. Mémoire instantanée de scène : 20 messages dans la même scène restent TOUS dans le prompt !
        cur_loc = fresh["current_location_id"]
        for i in range(18):
            db.add_message(
                cid,
                {
                    "role": "player" if i % 2 == 0 else "npc",
                    "speaker_id": "pj_1" if i % 2 == 0 else "npc_bram",
                    "speaker_name": "Thorin" if i % 2 == 0 else "Bram",
                    "text": f"Réplique dialogue longue #{i} sur le secret de la cave.",
                    "location_id": cur_loc,
                },
            )
        db.update_campaign(cid, {"campaign_recap": "Les héros sont arrivés à Val-d'Ombre sous la brume."})
        gm = GMOrchestrator(db, engine, MemoryManager(db))
        snap = engine.get_snapshot(cid)
        prompt = gm._build_dynamic_user_prompt(
            snapshot=snap,
            recalled_memories=[],
            actual_pid=snap["players"][0]["id"],
            actual_pname=snap["players"][0]["name"],
            player_text="Et tu as parlé à qui d'autre ?",
            facts=[],
            allow_roll=True,
        )
        assert "CHRONIQUE GLOBALE" in prompt
        assert "MÉMOIRE INSTANTANÉE DE LA SCÈNE" in prompt
        assert "Réplique dialogue longue #0" in prompt
        assert "Réplique dialogue longue #17" in prompt

        # 4. Matching vocal à la volée sur les 200 archétypes physiques (catalogue complet)
        synced = voice_bank.sync_to_database(db)
        assert synced >= 200
        assert len(db.query_voice_catalog(species="nain")) >= 8
        assert len(db.query_voice_catalog(species="elfe")) >= 6
        assert len(db.query_voice_catalog(accent="japonais")) >= 6
        assert len(db.query_voice_catalog(accent="americain")) >= 10
        assert len(db.query_voice_catalog(accent="africain_ouest")) >= 6
        if not voice_bank.has_ready_bank():  # copie d'essai sans les fichiers de voix : le catalogue suffit ici
            voice_bank._entries.update({e["id"]: {**e, "locked": True} for e in voice_bank.list_catalog()})
        for hint in ("nain brasseur jovial", "orque chef brutal", "guerrière nordique"):
            first = voice_bank.pick_voice_for_hint(hint)
            assert voice_bank.pick_voice_for_hint(hint, exclude_ids={first}) != first
        for hint, gender in (("journaliste homme", "M"), ("femme garde", "F")):
            picked = voice_bank.pick_voice_for_hint(hint)
            assert voice_bank.get(picked)["gender"] == gender


if __name__ == "__main__":
    test_story_director_nodes_clocks_and_secrets()
    test_scenario_compiler_pdf_markdown_and_library()
    test_director_and_scenario_api()
    test_fiction_clock_3tier_memory_and_200_voice_matching()
    print("ALL STORY DIRECTOR, MEMORY, CLOCK & 200-VOICE TESTS PASSED!")
