"""Examen du MJ : des phrases déjà jouées, reposées au vrai modèle, corrigées par des règles fixes.

    python tools/examen.py passer --nom depart --reflexion 150 --fois 2
    python tools/examen.py comparer depart final

Les questions et la partie d'origine sont dans data/examen/ (jamais publiées) :
- examen.json  : {"campagne": id, "base": "partie.db", "scenario": "fichier.json", "cas": [...]}
- "avant" d'un cas : répliques glissées plus tôt dans la partie, pour vérifier ce dont le MJ se souvient ; "base" : une autre partie
- partie.db    : copie d'une vraie partie, jamais modifiée
- notes/       : une feuille de résultats par passage

Un cas : "t" retrouve la phrase d'origine dans la partie, "joueur" la remplace si besoin. Mise en place : "ici" (présents),
"ailleurs" {nom: lieu}, "morts", "inconnus" (lieux), "pv", "or_avant", "objets_avant", "combat" (adversaires).
Attendus : voir `CHECKS`. Un cas est réussi si tous ses attendus le sont.
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]


def words(text: str) -> int:
    return len(re.findall(r"\w+(?:['’-]\w+)*", text or ""))


def _hit(name: str, r: dict[str, Any]) -> bool:
    """Un vrai coup a été tenté contre cette personne : jet d'attaque, ou points de vie perdus."""
    before, after = r["avant"].get(name), r["apres"].get(name)
    first = re.escape(name.split()[0])
    return bool(before and after and after["pv"] < before["pv"]) or any(
        re.search(rf"^(?:⚔️|🛡️|💥).*\b(?:touche|attaque)\s+{first}", f) for f in r["faits"])


def _trace(name: str, r: dict[str, Any]) -> bool:
    """L'acte a laissé quelque chose qui dure : relation, humeur, blessure, fuite, combat, acte retenu."""
    if r["combat"] or r["actes"]:
        return True
    names = r["avant"] if name == "*" else [name]
    return any(r["avant"][n] != r["apres"].get(n) for n in names if n in r["avant"] and "relation" in r["avant"][n])


def _said(pattern: str, r: dict[str, Any]) -> bool:
    return bool(re.search(pattern, r["texte"], re.I | re.S))


CHECKS = {
    "reste": lambda v, r: (r["lieu"] == r["lieu_avant"]) is bool(v),
    "lieu": lambda v, r: bool(re.search(v, r["lieu"], re.I)),
    "lieu_pas": lambda v, r: not re.search(v, r["lieu"], re.I),
    "attaque": lambda v, r: _hit(v, r),
    "attaque_ou_loin": lambda v, r: _hit(v, r) or any("trop loin" in f for f in r["faits"]),
    "indemne": lambda v, r: r["apres"][v]["pv"] >= r["avant"][v]["pv"],
    "vivant": lambda v, r: r["apres"][v]["vivant"],
    "jet": lambda v, r: any(not d.get("side") == "enemy" and d.get("dc") for d in r["des"]) is bool(v),
    "fait": lambda v, r: any(re.search(v, f, re.I) for f in r["faits"]),
    "fait_pas": lambda v, r: not any(re.search(v, f, re.I) for f in r["faits"]),
    "dit": _said,
    "dit_pas": lambda v, r: not _said(v, r),
    "parle": lambda v, r: any(re.search(v, n, re.I) for n in r["voix"]),
    "muet": lambda v, r: not any(re.search(v, n, re.I) for n in r["voix"]),
    "objet": lambda v, r: all(any(re.search(p, o, re.I) for o in r["apres"][h]["objets"]) for h, p in v.items()),
    "objet_pas": lambda v, r: not any(re.search(p, o, re.I) for h, p in v.items() for o in r["apres"][h]["objets"]),
    "or": lambda v, r: all((r["apres"][h]["or"] - r["avant"][h]["or"]) * s > 0 for h, s in v.items()),
    "trace": _trace,
    "temps": lambda v, r: r["minutes"] >= v,
    "mots": lambda v, r: v[0] <= r["mots"] <= v[1],
}


def tidy_faults(r: dict[str, Any], earlier: list[str]) -> list[str]:
    """Défauts valables pour toutes les réponses."""
    faults = []
    text = r["texte"]
    if not text.strip() or "Un silence s'installe un instant autour" in text:
        faults.append("vide")
    if re.search(r"\[(?:PNJ|NARRATEUR|STATE|ROLL|FORMAT)|</?think", text):
        faults.append("balise")
    if any(m.count("«") != m.count("»") for m in text.split("\n")):
        faults.append("guillemet")
    if re.search(r"[\u0400-\u04ff\u3040-\u9fff\uac00-\ud7af]", text):
        faults.append("langue")
    if re.search(r"\b(?:\d+|deux|trois|quelques)\s*(?:cm|centimètres?|millimètres?)\b", text, re.I):
        faults.append("mesure")
    old = {re.sub(r"\W+", " ", s).strip().casefold() for m in earlier for s in re.split(r"(?<=[.!?…])\s+", m)}
    if any(len(s) > 40 and s in old for s in (re.sub(r"\W+", " ", x).strip().casefold() for x in re.split(r"(?<=[.!?…])\s+", text))):
        faults.append("répétition")
    if r["double"]:
        faults.append("héros devenu ennemi")
    return faults


def grade(case: dict[str, Any], r: dict[str, Any], earlier: list[str]) -> list[str]:
    """Attendus manqués. Vide : réussi."""
    missed = []
    for key, check in CHECKS.items():
        if key in case:
            values = case[key] if key != "mots" and isinstance(case[key], list) else [case[key]]
            missed += [f"{key} {v}" for v in values if not check(v, r)]
    return missed + tidy_faults(r, earlier)


class Exam:
    def __init__(self, folder: Path, code: Path, work: Path, voice: bool = False) -> None:
        self.folder, self.code, self.work = folder, code, work
        self.sheet = json.loads((folder / "examen.json").read_text(encoding="utf8"))
        self.cid = self.sheet["campagne"]
        self.voice = voice
        work.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder.parent / "scenarios", work / "scenarios", dirs_exist_ok=True)
        shutil.rmtree(work / "audio_cache", ignore_errors=True)  # une voix déjà en cache fausserait les temps
        if voice:
            shutil.copytree(folder.parent / "voice_bank", work / "voice_bank", dirs_exist_ok=True)
        (work / "settings.json").write_text(json.dumps({"tts_enabled": voice}), encoding="utf8")
        models = sorted((folder.parent / "models").rglob("*UD-IQ2_XS-00001-of-*.gguf")) or sorted(
            (folder.parent / "models").rglob("*.gguf"))
        os.environ.setdefault("MJ_LLAMA_MODEL", str(models[0]))
        os.environ.update(CHRONIQUES_DATA_DIR=str(work), MJ_LLAMA_PORT="18099", MJ_LLM_BACKEND="llama_cpp")
        sys.path.insert(0, str(code))
        from backend import config, llama_service
        llama_service.LLAMA_CPP_DIR = folder.parent / "llama_cpp"
        self.config, self.llama = config, llama_service.llama_service
        self.pack = json.loads((work / "scenarios" / self.sheet["scenario"]).read_text(encoding="utf8"))

    def stage(self, case: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        """Remet la partie juste avant la phrase, sans rien de ce qui est arrivé après."""
        from backend.database import Database
        path, cid = self.work / "chroniques.db", self.cid
        for ext in ("", "-wal", "-shm"):
            Path(f"{path}{ext}").unlink(missing_ok=True)
        shutil.copy2(self.folder / case.get("base", self.sheet["base"]), path)
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        row = next((dict(r) for r in c.execute(
            "select rowid,* from messages where campaign_id=? and role='player' order by rowid", (cid,)) if case["t"] in r["text"]), None)
        if not row:
            raise SystemExit(f"Phrase introuvable : {case['t']}")
        spots = {r["name"]: r["id"] for r in c.execute("select id,name from locations where campaign_id=?", (cid,))}

        def spot(said: str) -> str:
            return next(i for n, i in spots.items() if said.casefold() in n.casefold())

        loc = spot(case["ou"]) if case.get("ou") else row["location_id"]
        said = {r["speaker_name"]: r["location_id"] for r in c.execute(
            "select * from messages where campaign_id=? and role='npc' and rowid<? order by rowid", (cid, row["rowid"]))}
        c.execute("delete from messages where campaign_id=? and rowid>=?", (cid, row["rowid"]))
        heroes = {r["name"]: r["id"] for r in c.execute("select id,name from players where campaign_id=?", (cid,))}
        people = {r["name"]: r["id"] for r in c.execute("select id,name from npcs where campaign_id=?", (cid,))}
        for i, scene in enumerate(case.get("avant") or []):
            at = next(r["created_at"] for r in c.execute("select * from messages where campaign_id=? and role='player' order by created_at", (cid,))
                      if scene["apres"] in r["text"])
            for j, (who, text) in enumerate(scene["lignes"]):
                role, sid, name = ("player", heroes[who], who) if who in heroes else ("npc", people.get(who, "x"), who) if who != "MJ" else (
                    "narrator", "narrator", "Maître du Jeu")
                c.execute("insert into messages (id,campaign_id,role,speaker_id,speaker_name,text,location_id,created_at) values (?,?,?,?,?,?,?,?)",
                          (f"ex_{i}_{j}", cid, role, sid, name, text, spot(scene["ou"]), at - 1 + 0.01 * (10 * i + j)))
        c.execute("delete from social_facts where campaign_id=?", (cid,))
        c.execute("update players set owner='examen-'||id where campaign_id=? and owner=''", (cid,))  # tous étaient joués ce soir-là
        for table in ("memories", "story_flags"):
            c.execute(f"delete from {table} where campaign_id=? and created_at>=?", (cid, row["created_at"]))
        c.execute("delete from turn_undo where campaign_id=?", (cid,))
        c.execute("update npcs set is_alive=1,hp=hp_max,relation=0,mood='Calme',secret_revealed=0 where campaign_id=?", (cid,))
        for name, where in said.items():
            c.execute("update npcs set location_id=?,met_by_party=1 where campaign_id=? and name=?", (where, cid, name))
        for name in case.get("ici", []):
            c.execute("update npcs set location_id=?,met_by_party=1 where campaign_id=? and name=?", (loc, cid, name))
        for name, where in (case.get("ailleurs") or {}).items():
            c.execute("update npcs set location_id=? where campaign_id=? and name=?", (spot(where), cid, name))
        for name in case.get("morts", []):
            c.execute("update npcs set is_alive=0,hp=0 where campaign_id=? and name=?", (cid, name))
        for said_place in case.get("inconnus", []):
            c.execute("update locations set discovered=0 where id=?", (spot(said_place),))
        flags = {r[0] for r in c.execute("select flag_key from story_flags where campaign_id=?", (cid,))}
        for node in self.pack["story_nodes"]:
            clues = [{**k, "found": k.get("flag") in flags} for k in node.get("clues") or []]
            c.execute("update story_nodes set status=?,clues_json=? where campaign_id=? and node_key=?",
                      (node.get("status", "available"), json.dumps(clues, ensure_ascii=False), cid, node["node_key"]))
        c.execute("update players set hp=hp_max,conditions_json='[]' where campaign_id=?", (cid,))
        for name, hp in (case.get("pv") or {}).items():
            c.execute("update players set hp=? where campaign_id=? and name=?", (hp, cid, name))
        for name, gold in (case.get("or_avant") or {}).items():
            c.execute("update players set gold=? where campaign_id=? and name=?", (gold, cid, name))
        for name, things in (case.get("objets_avant") or {}).items():
            old = json.loads(c.execute("select inventory_json from players where campaign_id=? and name=?", (cid, name)).fetchone()[0])
            old += [{"id": f"ex_{i}", "name": t, "kind": "misc", "quantity": 1} for i, t in enumerate(things)]
            c.execute("update players set inventory_json=? where campaign_id=? and name=?", (json.dumps(old, ensure_ascii=False), cid, name))
        c.execute("update campaigns set current_location_id=?,combat_json='{\"active\": false}',campaign_recap='',recap_last_msg_count=0,"
                  "director_meta_json='{}' where id=?", (loc, cid))
        c.commit()
        c.close()
        db = Database(path) if len(inspect.signature(Database.__init__).parameters) > 1 else Database()
        titles = {n["name"]: n for n in self.pack["npcs"]}
        for n in db.list_npcs(cid):
            if n["name"] in titles:
                db.update_npc(n["id"], {k: titles[n["name"]].get(k, "") for k in ("public_role", "role_reveal")})
        if case.get("dit_par"):
            hero = next(p for p in db.list_players(cid) if p["name"] == case["dit_par"])
            row.update(speaker_id=hero["id"], speaker_name=hero["name"])
        return db, row

    def look(self, db: Any) -> dict[str, dict[str, Any]]:
        people = {n["name"]: {"pv": n["hp"], "vivant": bool(n["is_alive"]), "relation": n["relation"], "humeur": n["mood"],
                              "lieu": n["location_id"]} for n in db.list_npcs(self.cid)}
        return people | {p["name"]: {"pv": p["hp"], "vivant": True, "or": p["gold"], "objets": [
            i["name"] for i in p["inventory"] for _ in range(int(i.get("quantity", 1)))]} for p in db.list_players(self.cid)}

    async def ask(self, case: dict[str, Any], seed: str) -> dict[str, Any]:
        from backend.gm_orchestrator import GMOrchestrator
        from backend.memory import MemoryManager
        from backend.world_engine import WorldEngine
        self.cid = case.get("campagne", self.sheet["campagne"])
        db, row = self.stage(case)
        engine = WorldEngine(db)
        engine.rng = random.Random(seed)
        gm = GMOrchestrator(db, engine, MemoryManager(db))
        if case.get("combat"):
            engine.start_combat(self.cid, [{"name": n, "hp_max": 10, "ac": 8, "attack_bonus": 2, "damage_dice": "1d6"}
                                           for n in case["combat"]], first=row["speaker_id"])
        places = {l["id"]: l["name"] for l in db.list_locations(self.cid)}
        camp = db.get_campaign(self.cid)
        before, earlier = self.look(db), [m["text"] for m in db.list_messages(self.cid)[-24:] if m["role"] != "player"]
        start = time.time()

        blanks, heard_until = [], 0.0

        async def emit(event: dict[str, Any]) -> None:
            """Écoute comme la table : un paquet qui arrive après la fin du précédent laisse un blanc."""
            nonlocal heard_until
            if event.get("type") == "voice_pcm_chunk" and event.get("pcm_b64"):
                now, size = time.time(), len(event["pcm_b64"]) * 0.75 / 2 / float(event.get("sr") or 24000)
                if heard_until and now > heard_until + 0.05:
                    blanks.append(now - heard_until)
                heard_until = max(now, heard_until) + size

        out = await gm.handle_player_turn(self.cid, row["speaker_id"], row["speaker_name"], case.get("joueur") or row["text"], emit=emit)
        total = time.time() - start
        for task in [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]:
            if "recap" in repr(task) or "remember" in repr(task):
                task.cancel()
        now = db.get_campaign(self.cid)
        told = out.get("messages") or ([out["assistant"]] if out.get("assistant") else [])
        heroes = {p["name"].split()[0].casefold() for p in db.list_players(self.cid)}
        r = {"texte": "\n".join(m["text"] for m in told), "voix": [m["speaker_name"] for m in told if m.get("role") == "npc"],
             "faits": out.get("facts") or [], "des": out.get("rolls") or [], "lieu": places.get(now["current_location_id"]) or (
                 db.get_location(now["current_location_id"]) or {}).get("name", ""), "lieu_avant": places[camp["current_location_id"]],
             "avant": before, "apres": self.look(db), "combat": bool((now.get("combat") or {}).get("active")) and not case.get("combat"),
             "actes": len((now.get("director_meta") or {}).get("deeds") or []) + sum(
                 bool((now.get("director_meta") or {}).get(k)) for k in ("scars", "opened", "fires", "ruined")),
             "minutes": (now["day"] - camp["day"]) * 1440 + now["world_minutes"] - camp["world_minutes"],
             "double": any(c["kind"] == "enemy" and c["name"].split()[0].casefold() in heroes
                           for c in (now.get("combat") or {}).get("combatants") or []),
             "premier": (out.get("timings") or {}).get("t_first_sentence") or 0, "total": total,
             "repris": (out.get("timings") or {}).get("rewritten", 0)}
        r["son"] = (out.get("timings") or {}).get("t_first_audio") or 0
        r["blanc"], r["blancs"] = round(max(blanks, default=0), 2), round(sum(blanks), 2)
        r["mots"] = words(r["texte"])
        r["manque"] = grade(case, r, earlier)
        return r

    async def run(self, name: str, think: int, times: int, only: str, more: dict[str, str] | None = None) -> None:
        cases = [c for c in self.sheet["cas"] if not only or re.search(only, c["id"]) or re.search(only, c["theme"])]
        self.config.settings._data["llm_think_tokens"] = think
        self.config.settings._data.update({k: json.loads(v) for k, v in (more or {}).items()})
        notes = self.folder / "notes"
        notes.mkdir(exist_ok=True)
        print("modèle prêt :", await self.llama.ensure_running(300), flush=True)
        if self.voice:
            from backend.tts_service import tts_service
            await tts_service.warmup()
        results = []
        try:
            for n in range(times):
                for case in cases:
                    try:
                        r = await self.ask(case, f"{case['id']}/{n}")
                    except Exception as exc:  # une panne est une mauvaise réponse, pas la fin de l'examen
                        r = {"texte": "", "manque": [f"panne : {type(exc).__name__} {exc}"], "faits": [], "voix": [], "mots": 0,
                             "premier": 0, "total": 0, "repris": 0}
                    kept = {k: r[k] for k in ("texte", "manque", "faits", "voix", "mots", "premier", "total", "repris", "son", "blanc", "blancs") if k in r}
                    results.append({"id": case["id"], "theme": case["theme"], "fois": n, **kept})
                    print(f"{'OK ' if not r['manque'] else 'RATÉ'} {case['id']} ({r['total']:.0f}s, voix {r.get('son', 0):.1f}s, {r['mots']} mots) {' | '.join(r['manque'])}", flush=True)
                    (notes / f"{name}.json").write_text(json.dumps({"reflexion": think, "reponses": results}, ensure_ascii=False, indent=1), encoding="utf8")
        finally:
            await self.llama.stop()
        show(self.folder, [name])


def show(folder: Path, names: list[str]) -> None:
    """Scores côte à côte, par thème."""
    sheets = {n: json.loads((folder / "notes" / f"{n}.json").read_text(encoding="utf8"))["reponses"] for n in names}
    themes = list(dict.fromkeys(a["theme"] for s in sheets.values() for a in s))
    print(f"\n{'':28}" + "".join(f"{n:>18}" for n in names))
    for theme in [*themes, "TOTAL"]:
        line = ""
        for sheet in sheets.values():
            mine = [a for a in sheet if theme in ("TOTAL", a["theme"])]
            good = sum(not a["manque"] for a in mine)
            line += f"{f'{good}/{len(mine)} {100 * good / max(1, len(mine)):.0f}%':>18}"
        print(f"{theme:28}{line}")
    for label, pick in (("1re phrase (s)", "premier"), ("réponse (s)", "total"), ("mots", "mots"), ("reprises", "repris")):
        print(f"{label:28}" + "".join(f"{sum(a[pick] or 0 for a in s) / max(1, len(s)):>18.1f}" for s in sheets.values()))
    for label, share in (("1er son (s)", 0.5), ("1er son, 95 % sous", 0.95), ("1er son, pire", 1.0)):
        line = ""
        for sheet in sheets.values():
            heard = sorted(a.get("son") or 0 for a in sheet if a.get("son"))
            line += f"{heard[min(len(heard) - 1, int(share * len(heard)))] if heard else 0:>18.1f}"
        print(f"{label:28}{line}")
    for label, key, pick in (("blancs par réponse (s)", "blancs", lambda x: sum(x) / max(1, len(x))), ("pire blanc (s)", "blanc", lambda x: max(x, default=0))):
        print(f"{label:28}" + "".join(f"{pick([a.get(key) or 0 for a in s if a.get('son')]):>18.1f}" for s in sheets.values()))
    faults: dict[str, list[int]] = defaultdict(lambda: [0] * len(names))
    for i, sheet in enumerate(sheets.values()):
        for a in sheet:
            for m in a["manque"]:
                faults[m.split()[0]][i] += 1
    for fault, counts in sorted(faults.items(), key=lambda kv: -sum(kv[1])):
        print(f"  {fault:26}" + "".join(f"{n:>18}" for n in counts))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ordre", choices=("passer", "comparer"))
    parser.add_argument("noms", nargs="*")
    parser.add_argument("--dossier", type=Path, default=HERE / "data" / "examen")
    parser.add_argument("--code", type=Path, default=HERE, help="racine du code à examiner")
    parser.add_argument("--travail", type=Path, default=None)
    parser.add_argument("--nom", default="essai")
    parser.add_argument("--reflexion", type=int, default=0)
    parser.add_argument("--fois", type=int, default=1)
    parser.add_argument("--seulement", default="", help="expression sur l'identifiant ou le thème")
    parser.add_argument("--voix", action="store_true", help="fabrique aussi la voix et mesure le premier son")
    parser.add_argument("--reglage", action="append", default=[], help="nom=valeur, un réglage du jeu pour ce passage")
    args = parser.parse_args()
    if args.ordre == "comparer":
        return show(args.dossier, args.noms)
    work = args.travail or args.dossier / "travail"
    asyncio.run(Exam(args.dossier, args.code.resolve(), work, args.voix).run(args.nom, args.reflexion, args.fois, args.seulement, dict(r.split("=", 1) for r in args.reglage)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    main()
