"""Tests end-to-end des chantiers P1 & P2 :
- P1 #1 : Synchronisation Narration <-> SQLite (résolution sans clic manuel + idempotence après redémarrage)
- P1 #2 & P2 #4 : Mémoire sociale PNJ (témoins, promesses, rumeurs avec source, rupture & autonomie)
- P1 #3 : La Flèche Aveugle au Ciel (salles numérotées, étincelle, dissipation 2j, double fin vœu 1d3 vs destruction)
- Validateur post-compilation + reprise bloc par bloc sur checkpoint.
"""
from __future__ import annotations

import starters
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import backup, npc_dialogue, social_memory
from backend.config import settings
from backend.database import Database
from backend.default_campaign import seed_default_fantasy_campaign
from backend.gm_orchestrator import GMOrchestrator, llama_service
from backend.memory import MemoryManager
from backend.scenario_compiler import (
    _condense_source,
    load_scenario_pack_by_id,
    validate_scenario_pack,
)
from backend.universe_generator import generate_custom_campaign
from backend.world_engine import WorldEngine


class P1P2FeatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(settings._data, tts_enabled=False))

    async def test_p1_1_narration_sqlite_sync_and_restart_idempotence(self) -> None:
        """Détruire l'autel sans [STATE] ni clic manuel résout le nœud & la quête exactement une fois, même après reprise."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "spire_sync.db"
            db = Database(db_path)
            engine = WorldEngine(db, rng=random.Random(11))
            pack = load_scenario_pack_by_id("la_fleche_aveugle_au_ciel")
            assert pack is not None
            snap = starters.start(db, engine, pack)
            cid = snap["campaign"]["id"]
            player = snap["players"][0]

            # Débloquer la salle 24 et y déplacer le groupe
            nodes = {n["node_key"]: n for n in db.list_story_nodes(cid)}
            engine.director.set_flag(cid, "altar_route_found")
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": nodes["node_sommet_autel"]["location_id"]})

            gm = GMOrchestrator(db, engine, MemoryManager(db))

            # 1) Examiner sans toucher NE DOIT PAS résoudre l'autel
            async def look_stream(**kwargs):
                yield "[NARRATEUR] La foudre crépite autour de l'autel gravé de runes.\n"

            with patch.object(llama_service, "stream_chat", look_stream):
                await gm.handle_player_turn(cid, player["id"], player["name"], "J'examine l'autel sans le toucher.")
            self.assertFalse(db.has_story_flag(cid, "spire_climax_resolved"))

            # 2) Détruire l'autel SANS balise [STATE] : le synchroniseur doit résoudre automatiquement
            async def destroy_stream(**kwargs):
                yield "[NARRATEUR] La hache s'abat de plein fouet : l'autel vole en éclats et le lac retrouve sa clarté.\n"

            with patch.object(llama_service, "stream_chat", destroy_stream):
                res = await gm.handle_player_turn(cid, player["id"], player["name"], "Je renonce au vœu et je détruis l'autel.")

            self.assertTrue(db.has_story_flag(cid, "spire_climax_resolved"))
            self.assertTrue(db.has_story_flag(cid, "ending_altar_destroyed"))
            self.assertTrue(any("Étape clé résolue" in f for f in res["facts"]))
            self.assertTrue(any("Quête accomplie" in f for f in res["facts"]))

            # 3) Simuler un redémarrage complet (nouvelle instance Database/WorldEngine/GMOrchestrator)
            db2 = Database(db_path)
            eng2 = WorldEngine(db2, rng=random.Random(11))
            gm2 = GMOrchestrator(db2, eng2, MemoryManager(db2))
            final_node = db2.get_story_node_by_key(cid, "node_sommet_autel")
            assert final_node is not None and final_node["status"] == "resolved"
            self.assertTrue(all(q["status"] == "completed" for q in db2.list_quests(cid)))

            # Rejouer une phrase sur les ruines de l'autel : aucune double résolution !
            with patch.object(llama_service, "stream_chat", destroy_stream):
                res2 = await gm2.handle_player_turn(cid, player["id"], player["name"], "Je brise encore les débris de l'autel.")
            self.assertFalse(any("Étape clé résolue" in f for f in res2["facts"]))
            self.assertFalse(any("Quête accomplie" in f for f in res2["facts"]))

    async def test_p1_2_and_p2_4_witnesses_promises_rumors_and_autonomy(self) -> None:
        """Un témoin retient la promesse ; un absent l'ignore jusqu'à transmission avec source ; la rupture déclenche la réaction PNJ."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "social.db")
            cid = seed_default_fantasy_campaign(db, heroes=True)["id"]
            engine = WorldEngine(db, rng=random.Random(5))
            player = db.list_players(cid)[0]

            bram = db.get_npc("npc_bram")
            kaelen = db.get_npc("npc_kaelen")
            assert bram is not None and kaelen is not None
            self.assertNotEqual(bram["location_id"], kaelen["location_id"])

            # 1) Promesse faite devant Bram (présent), Kaelen est absent
            snap = engine.get_snapshot(cid)
            social_memory.record_turn_social_events(
                db, snap, player["name"],
                "Je te promets de rapporter la broche en or avant la nuit.",
                interlocutor=bram,
            )
            bram_know = social_memory.format_npc_social_knowledge(db, cid, bram)
            kaelen_know = social_memory.format_npc_social_knowledge(db, cid, kaelen)
            self.assertEqual(len(bram_know["direct"]), 1)
            self.assertEqual(kaelen_know["direct"], [])
            self.assertEqual(kaelen_know["rumors"], [])

            # 2) Déplacement chez Kaelen + transmission de la rumeur -> Kaelen cite la source exacte
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": kaelen["location_id"]})
            snap_forge = engine.get_snapshot(cid)
            social_memory.record_turn_social_events(
                db, snap_forge, player["name"],
                "J'ai promis à Bram de lui rapporter la broche en or avant la nuit.",
                interlocutor=kaelen,
            )
            _, kaelen_prompt = npc_dialogue.dialogue_context(db, kaelen, player["name"], "Qu'en penses-tu ?")
            kaelen_payload = json.loads(kaelen_prompt)
            self.assertIn("rumeurs_reçues", kaelen_payload)
            self.assertIn(f"Selon {player['name']}", kaelen_payload["rumeurs_reçues"][0])

            # 3) Retour chez Bram + rupture de promesse -> relation baisse + alerte autonomie PNJ
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": bram["location_id"]})
            rel_before = int(db.get_npc("npc_bram")["relation"])
            snap_back = engine.get_snapshot(cid)
            social_memory.record_turn_social_events(
                db, snap_back, player["name"],
                "Je romps ma promesse et je garde la broche en or pour moi.",
                interlocutor=bram,
            )
            bram_after = db.get_npc("npc_bram")
            assert bram_after is not None
            self.assertLess(int(bram_after["relation"]), rel_before)
            _, bram_prompt = npc_dialogue.dialogue_context(db, bram_after, player["name"], "Et alors ?")
            self.assertIn("promesses_rompues", json.loads(bram_prompt))

    async def test_p1_3_spire_numbered_rooms_dissipation_and_dual_endings(self) -> None:
        """Parcours numéroté (étincelle), dissipation 2j hors tour et comparaison Fin Vœu 1d3 vs Fin Destruction."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "spire_dual.db")
            engine = WorldEngine(db, rng=random.Random(3))
            pack = load_scenario_pack_by_id("la_fleche_aveugle_au_ciel")
            assert pack is not None
            snap = starters.start(db, engine, pack)
            cid = snap["campaign"]["id"]
            player = snap["players"][0]
            locs = {l["name"]: l["id"] for l in snap["locations"]}

            # 1) Parcours ascendant : Salle 1 -> Salle 7 -> Salle 13 -> étincelle grandit
            _, f1 = engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Salle 1 — Le Hall Inhospitalier"]})
            _, f2 = engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Salle 7 — La Chambre de la Fontaine"]})
            self.assertTrue(any("étincelle" in x.lower() for x in f1))
            self.assertTrue(any("puissance 2" in x.lower() for x in f2))

            # Retour hors ordre vers Salle 1 -> réinitialise / descente Salle 13 -> Salle 7 éteint l'étincelle
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Salle 13 — Le Hall Morne"]})
            _, f_break = engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Salle 7 — La Chambre de la Fontaine"]})
            self.assertTrue(any("s'éteint" in x.lower() for x in f_break))

            # 2) Cécité au bleu après 60 min dans la tour, puis dissipation après 2 jours (2880 min) au campement
            engine.advance_world_minutes(cid, 60)
            self.assertTrue(db.has_story_flag(cid, "party_sky_blind"))
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Campement Ricalu & Base de la Flèche"]})
            for _ in range(4):
                engine.advance_world_minutes(cid, 720)
            self.assertFalse(db.has_story_flag(cid, "party_sky_blind"))

            # 3) Fin B : Vœu sur l'autel (seuil 1d3 atteint -> mort du lac)
            meta = db.get_campaign(cid)["director_meta"]
            meta["spire_state"]["wishes_limit"] = 1
            db.update_campaign(cid, {"director_meta": meta})
            engine.director.set_flag(cid, "altar_route_found")
            engine.apply_gm_intents(cid, player["id"], {"move_to_location": locs["Salle 24 — L'Autel du Sommet"]})
            w_facts, prog = engine.director.reconcile_narration_with_state(
                cid,
                "Je formule mon vœu sur l'autel !",
                "La foudre frappe l'autel et exauce votre souhait.",
            )
            self.assertTrue(prog)
            self.assertTrue(db.has_story_flag(cid, "ending_wish_granted"))
            self.assertTrue(db.has_story_flag(cid, "lake_spirit_dead"))
            self.assertTrue(any("mort" in x.lower() or "meurt" in x.lower() for x in w_facts))

    async def test_compiler_validator_and_checkpoint_resume(self) -> None:
        """Validation anti-slop des packs existants + reprise de condensation sur dernier bloc validé."""
        for pid in ("farces_et_malefices", "la_fleche_aveugle_au_ciel", "lady_blackbird"):
            pack = load_scenario_pack_by_id(pid)
            assert pack is not None
            report = validate_scenario_pack(pack)
            self.assertTrue(report["ok"], f"{pid} validation errors: {report['errors']}")

        # Pack volontairement cassé détecté par le validateur
        bad_report = validate_scenario_pack(
            {
                "locations": [{"key": "loc_1", "name": "Auberge"}],
                "npcs": [{"name": "Fantôme", "location_key": "loc_inexistant"}],
                "story_nodes": [{"node_key": "n1", "location_key": "loc_1", "required_flags": ["flag_introuvable"], "status": "active"}],
            }
        )
        self.assertFalse(bad_report["ok"])
        self.assertGreaterEqual(len(bad_report["errors"]), 2)

        # Reprise sur checkpoint : bloc 1 validé, erreur sur bloc 2, reprise sans refaire bloc 1 !
        with tempfile.TemporaryDirectory() as tmp:
            cp = Path(tmp) / "condense_cp.json"
            text = ("Bloc un. " * 700) + "\n\n" + ("Bloc deux. " * 700)
            calls = []

            async def flaky_chat(**kwargs):
                calls.append(len(calls) + 1)
                if len(calls) == 2:
                    raise RuntimeError("Coupure simulée")
                return "Résumé concis du bloc."

            with patch.object(llama_service, "chat", flaky_chat):
                with self.assertRaisesRegex(RuntimeError, "bloc 2/"):
                    await _condense_source(text, checkpoint_path=cp)
            self.assertTrue(cp.is_file())
            self.assertEqual(len(calls), 2)

            # Reprise : le bloc 1 est relu depuis le checkpoint, seul le bloc 2 appelle llama_service.chat !
            resume_calls = []

            async def ok_chat(**kwargs):
                resume_calls.append(kwargs["user_prompt"])
                return "Résumé final du bloc deux."

            with patch.object(llama_service, "chat", ok_chat):
                condensed = await _condense_source(text, checkpoint_path=cp)
            self.assertEqual(len(resume_calls), 1)
            self.assertIn("Résumé concis du bloc.", condensed)
            self.assertIn("Résumé final du bloc deux.", condensed)
            self.assertFalse(cp.is_file())

    async def test_audit_bug3_bug5_bug6_bug7_bug8(self) -> None:
        """Couvre les 5 correctifs backend de l'audit : audio_urls, réconciliateur élargi, Univers IA V3, redaction spoilers, backups & clonage."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "chroniques.db")
            engine = WorldEngine(db, rng=random.Random(7))

            # BUG-6 : Univers IA génère une campagne V3 complète (story_nodes, threat_clocks, knows/crack_condition, voix narrateur)
            snap = await generate_custom_campaign(
                db=db,
                engine=engine,
                title="Les Brumes d'Arden",
                genre="Dark Fantasy",
                tone="Sombre et tendu",
                pitch="Un inquisiteur a disparu dans la cité minière.",
                generate_with_ai=False,
            )
            cid = snap["campaign"]["id"]
            starters.add_two(db, cid)
            snap = engine.get_snapshot(cid)
            self.assertGreaterEqual(len(snap["director"]["nodes"]), 2)
            self.assertGreaterEqual(len(snap["director"]["clocks"]), 1)
            self.assertTrue(any(n.get("knows") or n.get("crack_condition") for n in snap["npcs"]))
            self.assertTrue(snap["campaign"].get("narrator_voice", {}).get("speaker"))

            # BUG-3 : Persistance SQLite de tous les segments WAV d'une longue réplique
            msg = db.add_message(cid, {"role": "narrator", "speaker_name": "MJ", "text": "Phrase 1. Phrase 2. Phrase 3."})
            db.update_message_audio(msg["id"], "/audio/seg1.wav")
            db.update_message_audio(msg["id"], "/audio/seg2.wav")
            db.update_message_audio(msg["id"], "/audio/seg3.wav")
            reloaded = [m for m in db.list_messages(cid) if m["id"] == msg["id"]][0]
            self.assertEqual(reloaded["audio_url"], "/audio/seg1.wav")
            self.assertEqual(reloaded["audio_urls"], ["/audio/seg1.wav", "/audio/seg2.wav", "/audio/seg3.wav"])

            # BUG-5 : Réconciliateur élargi (déplacement narré oublié + promesse implicite)
            locs = snap["locations"]
            target_loc = next(l for l in locs if l["id"] != snap["campaign"]["current_location_id"])
            facts, progressed = engine.director.reconcile_narration_with_state(
                cid,
                f"Je me rends vers {target_loc['name']}",
                f"Vous quittez la salle et arrivez enfin dans {target_loc['name']} sous la pluie.",
                did_move=False,
            )
            self.assertTrue(progressed)
            self.assertEqual(db.get_campaign(cid)["current_location_id"], target_loc["id"])
            self.assertTrue(any("se rend à" in f.lower() for f in facts))

            # Promesse implicite ("Marché conclu, compte sur moi")
            npc_here = snap["npcs"][0]
            db.update_npc(npc_here["id"], {"location_id": target_loc["id"]})
            snap_now = engine.get_snapshot(cid)
            recorded = social_memory.record_turn_social_events(
                db, snap_now, snap["players"][0]["name"],
                "Marché conclu, compte sur moi pour retrouver le registre de la mine.",
                interlocutor=db.get_npc(npc_here["id"]),
            )
            self.assertEqual(len(recorded), 1)
            facts_db = db.list_social_facts(cid)
            self.assertEqual(len(facts_db), 1)
            self.assertEqual(facts_db[0]["kind"], "promise")

            # BUG-7 : Filtrage strict des spoilers MJ pour ?role=player
            full_snap = engine.get_snapshot(cid)
            redacted = WorldEngine.redact_snapshot_for_player(full_snap)
            self.assertEqual(redacted["campaign"]["gm_secret_plot"], "")
            for n in redacted["npcs"]:
                if not n.get("secret_revealed"):
                    self.assertEqual(n["secrets"], "")
                    self.assertEqual(n["crack_condition"], "")
                    self.assertEqual(n["knows"], "")
            self.assertTrue(all(not c.get("hidden") for c in redacted["director"]["clocks"]))
            self.assertTrue(all(nd.get("gm_notes", "") == "" for nd in redacted["director"]["nodes"]))

            # BUG-8 : Duplication de campagne + Export ZIP sans audio_cache + Purge audio_cache
            clone_id = db.duplicate_campaign(cid, new_title="Point de reprise Tour 1")
            self.assertNotEqual(clone_id, cid)
            clone_snap = engine.get_snapshot(clone_id)
            self.assertEqual(clone_snap["campaign"]["title"], "Point de reprise Tour 1")
            self.assertEqual(len(clone_snap["locations"]), len(full_snap["locations"]))
            self.assertEqual(len(clone_snap["npcs"]), len(full_snap["npcs"]))
            self.assertEqual(len(clone_snap["director"]["nodes"]), len(full_snap["director"]["nodes"]))
            self.assertEqual(len(db.list_social_facts(clone_id)), len(db.list_social_facts(cid)))
            # Indépendance de la copie : modifier le clone ne touche pas l'original
            db.update_campaign(clone_id, {"day": 9})
            self.assertNotEqual(db.get_campaign(cid)["day"], 9)

            # audio_cache exclu du ZIP par défaut + rotation fonctionnelle
            cache_dir = root / "audio_cache"
            cache_dir.mkdir(exist_ok=True)
            (cache_dir / "temp_voice.wav").write_bytes(b"RIFF" + b"\x00" * 60000)
            media = root / "tele" / "decors" / "salle.webp"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"decor")
            archive = backup.export(root)
            import zipfile
            with zipfile.ZipFile(archive) as z:
                names = z.namelist()
            self.assertIn("chroniques.db", names)
            self.assertFalse(any(n.startswith("audio_cache/") for n in names))
            restored = backup.restore(archive, root / "restauration")
            self.assertEqual((restored / media.relative_to(root)).read_bytes(), b"decor")
            self.assertEqual(len(backup.list_backups(root)), 1)
            pruned = backup.prune_audio_cache(root, max_mb=0)
            self.assertEqual(pruned["deleted"], 1)


if __name__ == "__main__":
    unittest.main()
