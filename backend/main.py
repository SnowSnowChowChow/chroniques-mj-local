"""Serveur FastAPI + WebSockets temps réel multi-appareils pour Chroniques (MJ IA Local)."""
from __future__ import annotations

import asyncio
import io
import logging
import subprocess
import tempfile
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import qrcode
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .config import (
    AUDIO_CACHE_DIR,
    BASE_DIR,
    FRONTEND_DIR,
    VOICE_FX_PRESETS,
    VOICE_SPEAKERS,
    VOICES_DIR,
    get_lan_ip,
    settings,
)
from .backup import daily
from .database import Database, new_id
from .default_campaign import PLAYER_TEMPLATES, seed_default_fantasy_campaign
from .dice import roll_expression
from .gm_orchestrator import GMOrchestrator
from .llama_service import llama_service
from .memory import MemoryManager
from .npc_dialogue import DialogueError
from .models import (
    CreateCampaignRequest,
    CreatePlayerRequest,
    ManualRollRequest,
    MoveLocationRequest,
    PlayerActionRequest,
    SetStoryFlagRequest,
    SettingsPatchRequest,
    TickClockRequest,
    UpdateNpcVoiceRequest,
    UpdatePlayerRequest,
    VoicePreviewRequest,
)
from .scenario_compiler import (
    catalog_pdf_path,
    get_source_catalog_item,
    import_scenario_file,
    instantiate_scenario_pack,
    list_scenario_library,
    list_source_catalog,
    load_scenario_pack_by_id,
)
from .stt_service import stt_service
from .tts_service import tts_service
from .universe_generator import generate_custom_campaign
from .voice_bank import VOICE_BANK_DIR, voice_bank
from .world_engine import AVATAR_PALETTE, WorldEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("chroniques.server")

daily()
db = Database()
engine = WorldEngine(db)
memory = MemoryManager(db)
gm = GMOrchestrator(db, engine, memory)


class ConnectionHub:
    """Gère les connexions WebSocket par campagne (PC Table + Téléphones Wi-Fi)."""

    def __init__(self) -> None:
        self._rooms: dict[str, dict[WebSocket, dict[str, Any]]] = defaultdict(dict)
        self._turn_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def get_turn_lock(self, campaign_id: str) -> asyncio.Lock:
        return self._turn_locks[campaign_id]

    async def connect(self, campaign_id: str, ws: WebSocket, meta: dict[str, Any]) -> None:
        await ws.accept()
        self._rooms[campaign_id][ws] = meta
        await self.broadcast_presence(campaign_id)

    async def disconnect(self, campaign_id: str, ws: WebSocket) -> None:
        if campaign_id in self._rooms and ws in self._rooms[campaign_id]:
            del self._rooms[campaign_id][ws]
            await self.broadcast_presence(campaign_id)

    async def update_meta(self, campaign_id: str, ws: WebSocket, patch: dict[str, Any]) -> None:
        if campaign_id in self._rooms and ws in self._rooms[campaign_id]:
            self._rooms[campaign_id][ws].update(patch)
            await self.broadcast_presence(campaign_id)

    def presence_list(self, campaign_id: str) -> list[dict[str, Any]]:
        return list(self._rooms.get(campaign_id, {}).values())

    async def broadcast_presence(self, campaign_id: str) -> None:
        await self.broadcast(campaign_id, {"type": "presence", "clients": self.presence_list(campaign_id)})

    async def broadcast(self, campaign_id: str, payload: dict[str, Any]) -> None:
        room = self._rooms.get(campaign_id)
        if not room:
            return
        dead: list[WebSocket] = []
        for ws in list(room.keys()):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            room.pop(ws, None)


hub = ConnectionHub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    seed_default_fantasy_campaign(db)
    voice_bank.reload()
    synced = voice_bank.sync_to_database(db)
    logger.info("Base SQLite initialisée, campagne par défaut prête et %d voix référencées en BDD.", synced)
    try:
        yield
    finally:
        await llama_service.stop()


app = FastAPI(title="Chroniques — MJ IA Local", version="1.0.0", lifespan=lifespan)

@app.exception_handler(DialogueError)
async def dialogue_error(_request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Fichiers audio générés (WAV) et frontend statique
app.mount("/audio", StaticFiles(directory=str(AUDIO_CACHE_DIR)), name="audio")
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index() -> FileResponse:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Interface frontend introuvable.")
    return FileResponse(str(index_file))


# ===================== SYSTÈME, GPU, OLLAMA & QR CODE =====================


async def _check_ollama() -> dict[str, Any]:
    url = f"{settings.get('ollama_url').rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=3.5) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                return {"online": True, "models": models}
    except Exception as exc:
        return {"online": False, "models": [], "error": str(exc)}
    return {"online": False, "models": []}


def _gpu_info() -> dict[str, Any]:
    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            free_b, total_b = torch.cuda.mem_get_info(0)
            return {
                "available": True,
                "name": props.name,
                "total_vram_gb": round(total_b / (1024**3), 2),
                "free_vram_gb": round(free_b / (1024**3), 2),
                "used_vram_gb": round((total_b - free_b) / (1024**3), 2),
            }
    except Exception:
        pass
    return {"available": False, "name": "CPU", "total_vram_gb": 0, "free_vram_gb": 0, "used_vram_gb": 0}


@app.get("/api/system/info")
async def get_system_info() -> dict[str, Any]:
    lan_ip = get_lan_ip()
    https_port = settings.get("https_port", 8443)
    http_port = settings.get("http_port", 8000)
    ollama_info = await _check_ollama()
    voice_bank.reload()
    bank_list = voice_bank.list_voices()
    use_bank_list = settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank()
    return {
        "lan_ip": lan_ip,
        "https_url": f"https://{lan_ip}:{https_port}",
        "player_join_url": f"https://{lan_ip}:{https_port}/?mode=player",
        "local_http_url": f"http://localhost:{http_port}",
        "gpu": _gpu_info(),
        "llm": llama_service.status(),
        "ollama": ollama_info,
        "memory_mode": memory.last_recall_mode,
        "stt": stt_service.status(),
        "tts": tts_service.status(),
        "settings": settings.all(),
        "voice_speakers": bank_list if use_bank_list else VOICE_SPEAKERS,
        "voice_speakers_custom": VOICE_SPEAKERS,
        "voice_bank": bank_list,
        "voice_fx_presets": VOICE_FX_PRESETS,
        "voice_samples": tts_service.list_voice_samples(),
        "player_templates": PLAYER_TEMPLATES,
    }


@app.get("/api/system/qrcode")
async def get_join_qrcode(campaign_id: str = "") -> Response:
    lan_ip = get_lan_ip()
    https_port = settings.get("https_port", 8443)
    url = f"https://{lan_ip}:{https_port}/?mode=player"
    if campaign_id:
        url += f"&campaign={campaign_id}"
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#f5e6c8", back_color="#12141c")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.patch("/api/system/settings")
async def patch_settings(req: SettingsPatchRequest) -> dict[str, Any]:
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    old_tts = settings.get("tts_engine")
    old_backend = settings.get("llm_backend")
    old_gguf = settings.get("llama_model_path")
    old_fit = settings.get("llama_fit_target_mb")
    updated = settings.update(patch)
    if "tts_engine" in patch and patch["tts_engine"] != old_tts and patch["tts_engine"] == "browser":
        tts_service.unload()
    if (
        updated.get("llm_backend") != old_backend
        or updated.get("llama_model_path") != old_gguf
        or updated.get("llama_fit_target_mb") != old_fit
    ):
        await llama_service.stop()
    return {
        "settings": updated,
        "llm": llama_service.status(),
        "tts": tts_service.status(),
        "stt": stt_service.status(),
    }


@app.post("/api/system/warmup")
async def warmup_models() -> dict[str, Any]:
    """Préchauffe dans l'ordre optimal : llama-server (réserve 3 Go) → Qwen3-TTS CUDA Graphs → Whisper CPU."""
    async def _run():
        try:
            if llama_service.active_backend() == "llama_cpp":
                await llama_service.warmup()
        except Exception as e:
            logger.warning("Warmup LLM échoué: %s", e)
        try:
            if settings.get("tts_enabled", True) and settings.get("tts_engine") != "browser":
                await tts_service.warmup()
        except Exception as e:
            logger.warning("Warmup TTS échoué: %s", e)
        try:
            await stt_service.warmup()
        except Exception as e:
            logger.warning("Warmup STT échoué: %s", e)

    asyncio.create_task(_run())
    return {
        "started": True,
        "llm": llama_service.status(),
        "stt": stt_service.status(),
        "tts": tts_service.status(),
    }


@app.post("/api/voices/preview")
async def preview_voice(req: VoicePreviewRequest) -> dict[str, Any]:
    res = await tts_service.synthesize(
        text=req.text,
        speaker=req.speaker,
        instruct=req.style,
        fx=req.fx,
    )
    return res


@app.post("/api/voices/upload/{npc_id}")
async def upload_npc_voice_sample(npc_id: str, audio: UploadFile = File(...)) -> dict[str, Any]:
    """Enregistre un échantillon audio de référence (3-10s) converti en WAV 24kHz pour clonage vocal."""
    npc = db.get_npc(npc_id)
    if not npc:
        raise HTTPException(status_code=404, detail="PNJ introuvable")
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier audio vide")

    out_wav = VOICES_DIR / f"{npc_id}.wav"
    with tempfile.TemporaryDirectory() as tmp:
        in_path = Path(tmp) / (audio.filename or "sample.webm")
        in_path.write_bytes(raw)
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(in_path), "-ac", "1", "-ar", "24000", str(out_wav)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise HTTPException(status_code=400, detail=f"Conversion audio impossible: {res.stderr}")

    updated = db.update_npc(npc_id, {"voice_ref_audio": str(out_wav)})
    return {"npc": updated, "sample_path": str(out_wav)}


@app.post("/api/voices/bank/upload")
async def upload_bank_voice(
    audio: UploadFile = File(...),
    voice_id: str = Form(...),
    label: str = Form(""),
    gender: str = Form("M"),
    ref_text: str = Form(""),
) -> dict[str, Any]:
    """Importe un sample (.wav/.mp3, ex. VoiceStudio) dans la Banque de Voix FR et verrouille son .npz."""
    import re as _re

    safe_id = _re.sub(r"[^a-zA-Z0-9_-]+", "_", voice_id.strip().lower()).strip("_")
    if not safe_id:
        raise HTTPException(status_code=400, detail="Identifiant de voix invalide")
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier audio vide")

    out_wav = VOICE_BANK_DIR / f"{safe_id}.wav"
    with tempfile.TemporaryDirectory() as tmp:
        in_path = Path(tmp) / (audio.filename or "voice.wav")
        in_path.write_bytes(raw)
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(in_path), "-ac", "1", "-ar", "24000", str(out_wav)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise HTTPException(status_code=400, detail=f"Conversion audio impossible: {res.stderr}")

    final_ref_text = ref_text.strip()
    if not final_ref_text:
        try:
            stt_res = await stt_service.transcribe(out_wav.read_bytes(), filename=out_wav.name)
            final_ref_text = (stt_res.get("text") or "").strip()
        except Exception:
            final_ref_text = "Bonjour, ceci est ma voix de référence en français."

    voice_bank.reload()
    if safe_id in voice_bank._entries:
        voice_bank._entries[safe_id]["label"] = label.strip() or f"Voix perso — {safe_id}"
        voice_bank._entries[safe_id]["gender"] = gender.upper()[:1] if gender else "M"
        voice_bank._entries[safe_id]["ref_text"] = final_ref_text

    npz_path = await tts_service.extract_bank_voice(safe_id, out_wav, final_ref_text)
    voice_bank.reload()
    voice_bank.sync_to_database(db)
    return {"voice_id": safe_id, "npz_path": str(npz_path), "ref_text": final_ref_text, "voice_bank": voice_bank.list_voices()}


@app.get("/api/voices/catalog")
async def get_voice_catalog(
    universe: str = "",
    species: str = "",
    accent: str = "",
    gender: str = "",
    age_group: str = "",
    locked_only: bool = False,
    q: str = "",
) -> dict[str, Any]:
    """Interroge la base SQLite des 200+ voix référencées (archétypes physiques, accents, univers)."""
    voice_bank.reload()
    voice_bank.sync_to_database(db)
    items = db.query_voice_catalog(
        universe=universe,
        species=species,
        accent=accent,
        gender=gender,
        age_group=age_group,
        locked_only=locked_only,
        query=q,
    )
    all_items = db.query_voice_catalog()
    locked_count = sum(1 for v in all_items if v.get("locked"))
    accents = sorted({v["accent"] for v in all_items if v.get("accent")})
    species_list = sorted({v["species"] for v in all_items if v.get("species")})
    universes = sorted({u for v in all_items for u in (v.get("universes") or [])})
    return {
        "total": len(all_items),
        "locked_count": locked_count,
        "count": len(items),
        "facets": {
            "universes": universes,
            "accents": accents,
            "species": species_list,
            "genders": ["M", "F"],
        },
        "voices": items,
    }


# ===================== CAMPAGNES & CRÉATEUR D'UNIVERS =====================


@app.get("/api/campaigns")
async def list_campaigns() -> dict[str, Any]:
    camps = db.list_campaigns()
    if not camps:
        seed_default_fantasy_campaign(db)
        camps = db.list_campaigns()
    return {"campaigns": camps}


@app.get("/api/campaigns/{campaign_id}")
async def get_campaign_snapshot(campaign_id: str) -> dict[str, Any]:
    try:
        return engine.get_snapshot(campaign_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/campaigns")
async def create_campaign(req: CreateCampaignRequest) -> dict[str, Any]:
    snap = await generate_custom_campaign(
        db=db,
        engine=engine,
        title=req.title,
        genre=req.genre,
        tone=req.tone,
        pitch=req.pitch,
        generate_with_ai=req.generate_with_ai,
    )
    return snap


@app.delete("/api/campaigns/{campaign_id}")
async def delete_campaign(campaign_id: str) -> dict[str, Any]:
    db.delete_campaign(campaign_id)
    if not db.list_campaigns():
        seed_default_fantasy_campaign(db)
    return {"deleted": campaign_id}


# ===================== SCÉNARIOS HUMAINS & DIRECTEUR D'HISTOIRE =====================


@app.get("/api/scenarios/library")
async def get_scenario_library() -> dict[str, Any]:
    """Liste les packs de scénarios humains compilés prêts à lancer en 1 clic."""
    return {"scenarios": list_scenario_library()}


@app.get("/api/scenarios/sources")
async def get_scenario_sources(category: str = "") -> dict[str, Any]:
    """Liste les 50 scénarios PDF humains téléchargés localement (Cyberpunk, Fantasy, Warhammer, Cthulhu, Médiéval)."""
    return list_source_catalog(category=category)


@app.post("/api/scenarios/sources/{source_id}/compile")
async def compile_catalog_source_scenario(source_id: str, use_ai: bool = True) -> dict[str, Any]:
    """Compile en 1 clic l'un des 50 scénarios PDF du catalogue local (Qwen 4 → Pack FR → SQLite)."""
    item = get_source_catalog_item(source_id)
    if not item:
        raise HTTPException(status_code=404, detail=f"Scénario source introuvable : {source_id}")
    pdf_path = catalog_pdf_path(item)
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Fichier PDF manquant sur disque.")
    try:
        res = await import_scenario_file(
            db,
            engine,
            filename=pdf_path.name,
            raw_bytes=pdf_path.read_bytes(),
            title_override=item.get("title", ""),
            genre_override=item.get("category_label", ""),
            author_override=item.get("source_site", "Auteur humain"),
            license_override=item.get("license", ""),
            source_url=item.get("source_url", ""),
            use_ai=use_ai,
            save_pack=True,
        )
    except Exception as exc:
        logger.exception("Erreur compilation scénario source %s: %s", source_id, exc)
        raise HTTPException(status_code=500, detail=f"Erreur compilation : {exc}")
    return {
        "pack_id": res["pack"]["pack_id"],
        "pack_path": res["pack_path"],
        "meta": res["meta"],
        "state": res["snapshot"],
    }


@app.post("/api/scenarios/library/{pack_id}/load")
async def load_library_scenario(pack_id: str) -> dict[str, Any]:
    """Instancie une nouvelle campagne jouable depuis un pack de la bibliothèque locale."""
    pack = load_scenario_pack_by_id(pack_id)
    if not pack:
        raise HTTPException(status_code=404, detail=f"Pack scénario introuvable : {pack_id}")
    snap = instantiate_scenario_pack(db, engine, pack)
    return snap


@app.post("/api/scenarios/import")
async def import_human_scenario(
    file: UploadFile = File(...),
    title: str = Form(""),
    genre: str = Form(""),
    tone: str = Form(""),
    author: str = Form(""),
    use_ai: bool = Form(True),
) -> dict[str, Any]:
    """Importe et compile un vrai scénario humain (.pdf, .md, .txt ou .json) en campagne jouable."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier scénario vide.")
    try:
        res = await import_scenario_file(
            db,
            engine,
            filename=file.filename or "scenario.md",
            raw_bytes=raw,
            title_override=title,
            genre_override=genre,
            tone_override=tone,
            author_override=author,
            use_ai=use_ai,
            save_pack=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Erreur importation scénario: %s", exc)
        raise HTTPException(status_code=500, detail=f"Erreur compilation scénario : {exc}")
    return {
        "pack_id": res["pack"]["pack_id"],
        "pack_path": res["pack_path"],
        "meta": res["meta"],
        "state": res["snapshot"],
    }


@app.get("/api/campaigns/{campaign_id}/director")
async def get_campaign_director(campaign_id: str) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    return engine.director.get_director_state(campaign_id)


@app.post("/api/campaigns/{campaign_id}/director/nodes/{node_id}/confirm")
async def confirm_scene(campaign_id: str, node_id: str) -> dict[str, Any]:
    node = db.get_story_node(node_id)
    if not node or node["campaign_id"] != campaign_id:
        raise HTTPException(404, "Étape inconnue.")
    camp = db.get_campaign(campaign_id)
    if hub.get_turn_lock(campaign_id).locked() or (camp.get("combat") or {}).get("active"):
        raise HTTPException(409, "Attendez la fin du tour ou du combat.")
    if (node["status"] != "active" or node["location_id"] != camp["current_location_id"]
            or not all(db.has_story_flag(campaign_id, key) for key in node["required_flags"])):
        raise HTTPException(409, "Cette étape ne peut pas être validée ici.")
    _, facts = engine.director.resolve_node(campaign_id, node_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"facts": facts, "state": snap}


@app.post("/api/campaigns/{campaign_id}/director/clocks/{clock_id}/tick")
async def tick_campaign_clock(campaign_id: str, clock_id: str, req: TickClockRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    # Un ajustement explicite du meneur reste possible, même sur une horloge temporisée.
    clk, facts, events = engine.director.tick_clock(
        campaign_id, clock_id, delta=req.delta, reason=req.reason, exposure=True
    )
    if not clk:
        raise HTTPException(status_code=404, detail="Horloge introuvable ou inactive")
    if events:
        engine.director.finalize_turn(campaign_id, made_progress=True, in_combat=False, new_events=events)
    snap = engine.get_snapshot(campaign_id)
    if facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"clock": clk, "facts": facts, "events": events, "state": snap}


@app.post("/api/campaigns/{campaign_id}/director/flags")
async def set_campaign_flag(campaign_id: str, req: SetStoryFlagRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    is_new, facts = engine.director.set_flag(campaign_id, req.flag_key, label=req.label, source="manual")
    snap = engine.get_snapshot(campaign_id)
    if facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"created": is_new, "facts": facts, "state": snap}


# ===================== PERSONNAGES JOUEURS =====================


@app.post("/api/campaigns/{campaign_id}/players")
async def create_player(campaign_id: str, req: CreatePlayerRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    data: dict[str, Any] = {}
    if req.template_id:
        tpl = next((t for t in PLAYER_TEMPLATES if t["id"] == req.template_id), None)
        if tpl:
            data = {k: v for k, v in tpl.items() if k not in ("id", "label")}

    data["name"] = req.name
    if req.archetype:
        data["archetype"] = req.archetype
    if req.race:
        data["race"] = req.race
    if req.backstory:
        data["backstory"] = req.backstory
    if req.avatar_color:
        data["avatar_color"] = req.avatar_color
    elif "avatar_color" not in data:
        existing_n = len(db.list_players(campaign_id))
        data["avatar_color"] = AVATAR_PALETTE[existing_n % len(AVATAR_PALETTE)]

    if req.stats:
        data["stats"] = req.stats
    if req.proficient_skills is not None:
        data["proficient_skills"] = req.proficient_skills
    if req.hp_max is not None:
        data["hp_max"] = req.hp_max
        data["hp"] = req.hp_max
    if req.ac is not None:
        data["ac"] = req.ac
    if req.gold is not None:
        data["gold"] = req.gold
    if req.inventory is not None:
        data["inventory"] = req.inventory

    if not data.get("inventory"):
        data["inventory"] = [
            {
                "id": new_id("item"),
                "name": "Arme personnelle",
                "kind": "weapon",
                "quantity": 1,
                "damage": "1d8",
                "stat": "FOR",
                "equipped": True,
                "description": "Arme principale de l'aventurier.",
            },
            {
                "id": new_id("item"),
                "name": "Potion de soin mineure",
                "kind": "consumable",
                "quantity": 2,
                "heal": "2d4+2",
                "description": "Restaure des PV.",
            },
        ]

    player = db.create_player(campaign_id, data)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"player": player, "state": snap}


@app.patch("/api/campaigns/{campaign_id}/players/{player_id}")
async def update_player(campaign_id: str, player_id: str, req: UpdatePlayerRequest) -> dict[str, Any]:
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    player = db.update_player(player_id, patch)
    if not player:
        raise HTTPException(status_code=404, detail="Joueur introuvable")
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"player": player, "state": snap}


@app.delete("/api/campaigns/{campaign_id}/players/{player_id}")
async def delete_player(campaign_id: str, player_id: str) -> dict[str, Any]:
    db.delete_player(player_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"deleted": player_id, "state": snap}


# ===================== ACTIONS, VOIX, DÉS, COMBAT, LIEUX =====================


@app.post("/api/campaigns/{campaign_id}/action")
async def player_text_action(campaign_id: str, req: PlayerActionRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    lock = hub.get_turn_lock(campaign_id)
    async with lock:
        result = await gm.handle_player_turn(
            campaign_id=campaign_id,
            player_id=req.player_id,
            player_name=req.player_name,
            player_text=req.text,
            action_type=req.action_type,
            target_id=req.target_id,
            item_name=req.item_name,
            emit=lambda evt: hub.broadcast(campaign_id, evt),
        )
    return result


@app.post("/api/campaigns/{campaign_id}/voice-action")
async def player_voice_action(
    campaign_id: str,
    audio: UploadFile = File(...),
    player_id: str = Form(""),
    player_name: str = Form("Joueur"),
) -> dict[str, Any]:
    """Reçoit un enregistrement micro (téléphone ou PC), transcrit en FR (faster-whisper), puis lance le tour MJ."""
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    audio_bytes = await audio.read()
    if len(audio_bytes) < 500:
        raise HTTPException(status_code=400, detail="Audio trop court ou vide.")

    await hub.broadcast(
        campaign_id,
        {"type": "gm_status", "status": "transcribing", "detail": f"Écoute de {player_name} en cours..."},
    )

    # Construire le vocabulaire de noms propres de la campagne pour booster la précision Whisper
    vocab_names = [camp["title"]]
    vocab_names.extend(p["name"] for p in db.list_players(campaign_id))
    vocab_names.extend(n["name"] for n in db.list_npcs(campaign_id))
    vocab_names.extend(l["name"] for l in db.list_locations(campaign_id))
    vocab_str = ", ".join(dict.fromkeys(vocab_names))[:400]

    try:
        stt_res = await stt_service.transcribe(
            audio_bytes=audio_bytes,
            filename=audio.filename or "voice.webm",
            context_vocab=vocab_str,
        )
    except Exception as exc:
        await hub.broadcast(campaign_id, {"type": "gm_status", "status": "idle", "detail": "Erreur transcription."})
        raise HTTPException(status_code=500, detail=f"Erreur transcription vocale : {exc}")

    transcript = (stt_res.get("text") or "").strip()
    if not transcript:
        await hub.broadcast(
            campaign_id,
            {"type": "gm_status", "status": "idle", "detail": "Aucune parole détectée, réessayez."},
        )
        return {"transcript": "", "stt": stt_res, "empty": True}

    lock = hub.get_turn_lock(campaign_id)
    async with lock:
        turn_res = await gm.handle_player_turn(
            campaign_id=campaign_id,
            player_id=player_id or None,
            player_name=player_name,
            player_text=transcript,
            emit=lambda evt: hub.broadcast(campaign_id, evt),
        )
    return {"transcript": transcript, "stt": stt_res, **turn_res}


@app.post("/api/campaigns/{campaign_id}/roll")
async def manual_roll(campaign_id: str, req: ManualRollRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    res = roll_expression(req.expression, mode=req.mode, label=f"{req.player_name} — {req.label}", dc=req.dc)
    roll_dict = res.to_dict()
    roll_dict["player_id"] = req.player_id or ""
    roll_dict["player_name"] = req.player_name
    fact = f"🎲 {req.player_name} lance {res.expression} ({req.label}) → {res.total}"
    if res.is_critical_success:
        fact += " (CRITIQUE 20 !)"
    elif res.is_critical_failure:
        fact += " (ÉCHEC CRITIQUE 1 !)"
    await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [roll_dict], "facts": [fact]})
    return {"roll": roll_dict, "fact": fact}


@app.post("/api/campaigns/{campaign_id}/move")
async def move_location(campaign_id: str, req: MoveLocationRequest) -> dict[str, Any]:
    if hub.get_turn_lock(campaign_id).locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    loc = db.get_location(req.location_id)
    if not loc or loc["campaign_id"] != campaign_id:
        raise HTTPException(status_code=404, detail="Lieu introuvable")
    camp = db.get_campaign(campaign_id)
    if (camp.get("combat") or {}).get("active"):
        raise HTTPException(status_code=409, detail="Terminez le combat ou fuyez avant de voyager.")
    if camp["current_location_id"] == loc["id"]:
        raise HTTPException(status_code=409, detail="Vous êtes déjà sur place.")
    db.update_campaign(campaign_id, {"current_location_id": loc["id"]})
    db.upsert_location(campaign_id, {**loc, "discovered": True})
    _, ticks, time_facts = engine.advance_world_minutes(campaign_id, req.elapsed_minutes)
    d_facts, d_events = engine.director.process_turn_mechanics(
        campaign_id, rolls=[], moved_location=True, time_clock_ticks=ticks
    )
    d_facts = time_facts + d_facts
    if d_events:
        engine.director.finalize_turn(campaign_id, made_progress=True, in_combat=False, new_events=d_events)
    snap = engine.get_snapshot(campaign_id)
    if d_facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": d_facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"state": snap, "facts": d_facts}


@app.post("/api/campaigns/{campaign_id}/speak/{message_id}")
async def speak_message(campaign_id: str, message_id: str) -> dict[str, Any]:
    """Synthétise en streaming audio sub-seconde la voix d'une réplique existante."""
    msgs = db.list_messages(campaign_id, limit=200)
    msg = next((m for m in msgs if m["id"] == message_id), None)
    if not msg:
        raise HTTPException(status_code=404, detail="Message introuvable")

    q_speaker, def_style, fx, ref_audio = gm._resolve_voice_for_speaker(
        campaign_id, msg["speaker_id"], msg["speaker_name"]
    )
    instruct = f"{def_style}. Émotion : {msg['emotion']}." if msg.get("emotion") else def_style

    async def _on_pcm(pkt: dict[str, Any]) -> None:
        await hub.broadcast(
            campaign_id,
            {
                "type": "voice_pcm_chunk",
                "message_id": msg["id"],
                "sentence_index": 0,
                "speaker_id": msg["speaker_id"],
                "speaker_name": msg["speaker_name"],
                "voice_speaker": q_speaker,
                **pkt,
            },
        )

    res = await tts_service.stream_utterance_pcm(
        text=msg["text"],
        speaker=q_speaker,
        instruct=instruct,
        fx=fx,
        ref_audio=ref_audio,
        on_pcm_chunk=_on_pcm,
    )
    audio_url = res.get("audio_url", "")
    if audio_url:
        db.update_message_audio(msg["id"], audio_url)
    payload = {
        "type": "voice_ready",
        "message_id": msg["id"],
        "chunk_index": 0,
        "speaker_id": msg["speaker_id"],
        "speaker_name": msg["speaker_name"],
        "text": msg["text"],
        "audio_url": audio_url,
        "engine": res.get("engine", "browser"),
        "voice_speaker": q_speaker,
        "elapsed_sec": res.get("elapsed_sec", 0.0),
        "already_streamed": bool(res.get("streamed", False)),
    }
    await hub.broadcast(campaign_id, payload)
    return payload


@app.patch("/api/campaigns/{campaign_id}/npcs/{npc_id}/voice")
async def update_npc_voice(campaign_id: str, npc_id: str, req: UpdateNpcVoiceRequest) -> dict[str, Any]:
    npc = db.update_npc(
        npc_id,
        {
            "voice_speaker": req.voice_speaker,
            "voice_style": req.voice_style,
            "voice_fx": req.voice_fx,
        },
    )
    if not npc:
        raise HTTPException(status_code=404, detail="PNJ introuvable")
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"npc": npc, "state": snap}


@app.patch("/api/campaigns/{campaign_id}/narrator-voice")
async def update_narrator_voice(campaign_id: str, req: UpdateNpcVoiceRequest) -> dict[str, Any]:
    camp = db.update_campaign(
        campaign_id,
        {
            "narrator_voice": {
                "speaker": req.voice_speaker,
                "style": req.voice_style,
                "fx": req.voice_fx,
            }
        },
    )
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"campaign": camp, "state": snap}


@app.post("/api/campaigns/{campaign_id}/combat/end")
async def force_end_combat(campaign_id: str) -> dict[str, Any]:
    db.update_campaign(campaign_id, {"combat": {"active": False}})
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"state": snap}


# ===================== WEBSOCKET TEMPS RÉEL =====================


@app.websocket("/ws/{campaign_id}")
async def websocket_endpoint(websocket: WebSocket, campaign_id: str):
    role = websocket.query_params.get("role", "host")
    player_id = websocket.query_params.get("player_id", "")
    player_name = websocket.query_params.get("player_name", "Table")
    meta = {
        "client_id": new_id("cli"),
        "role": role,
        "player_id": player_id,
        "player_name": player_name,
    }
    await hub.connect(campaign_id, websocket, meta)
    try:
        if db.get_campaign(campaign_id):
            await websocket.send_json({"type": "state_update", "state": engine.get_snapshot(campaign_id)})
        while True:
            msg = await websocket.receive_json()
            mtype = msg.get("type")
            if mtype == "identify":
                await hub.update_meta(
                    campaign_id,
                    websocket,
                    {
                        "role": msg.get("role", role),
                        "player_id": msg.get("player_id", ""),
                        "player_name": msg.get("player_name", "Joueur"),
                    },
                )
            elif mtype == "speaking":
                await hub.broadcast(
                    campaign_id,
                    {
                        "type": "player_speaking",
                        "player_name": msg.get("player_name", "Joueur"),
                        "active": bool(msg.get("active", False)),
                    },
                )
            elif mtype == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        await hub.disconnect(campaign_id, websocket)
    except Exception:
        await hub.disconnect(campaign_id, websocket)
