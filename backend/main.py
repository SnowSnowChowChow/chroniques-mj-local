"""Serveur FastAPI + WebSockets temps réel multi-appareils pour Chroniques (MJ IA Local)."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import secrets
import subprocess
import tempfile
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import atlas, cyber, rats, ending, feedback, guide, hero_sheet, llm_health, names, ready_heroes, rooms, srd, talking, tv, visible
from . import relecture
from .hero_art import studio
from .access import COOKIE_NAME, DEVICE_COOKIE, AccessMiddleware, table_key, valid_key
from .config import (
    AUDIO_CACHE_DIR,
    FRONTEND_DIR,
    VOICE_FX_PRESETS,
    VOICE_SPEAKERS,
    VOICES_DIR,
    get_lan_ip,
    settings,
)
from .backup import (
    audio_cache_size_mb,
    daily,
    export as export_backup,
    list_backups,
    prune_audio_cache,
)
from .database import Database, new_id
from .default_campaign import PLAYER_TEMPLATES, seed_default_fantasy_campaign
from .dice import roll_expression
from .gm_orchestrator import GMOrchestrator
from .llama_service import llama_service
from .memory import MemoryManager
from .npc_dialogue import DialogueError
from .models import (
    FighterMove,
    ItemRequest,
    SheetRequest,
    CreateCampaignRequest,
    CreatePlayerRequest,
    ReadyHeroRequest,
    ManualRollRequest,
    MoveLocationRequest,
    PlayerActionRequest,
    TalkRequest,
    RestRequest,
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
from . import tones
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
prune_audio_cache()
db = Database()
engine = WorldEngine(db)
memory = MemoryManager(db)
gm = GMOrchestrator(db, engine, memory)


AWAY_AFTER = 45  # secondes sans nouvelles d'un téléphone avant de jouer sans lui


class ConnectionHub:
    """Gère les connexions WebSocket par campagne (PC Table + Téléphones Wi-Fi)."""

    def __init__(self) -> None:
        self._rooms: dict[str, dict[WebSocket, dict[str, Any]]] = defaultdict(dict)
        self._turn_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._devices: dict[WebSocket, str] = {}  # téléphone derrière chaque connexion
        self._last_seen: dict[str, float] = {}
        self._born = time.monotonic()
        self.table_campaign = ""  # partie ouverte sur le PC : les téléphones la suivent

    async def table_opens(self, campaign_id: str) -> None:
        if self.table_campaign == campaign_id:
            return
        self.table_campaign = campaign_id
        for room in [r for r in self._rooms if r != campaign_id]:
            await self.broadcast(room, {"type": "table_moved", "campaign_id": campaign_id})

    def get_turn_lock(self, campaign_id: str) -> asyncio.Lock:
        return self._turn_locks[campaign_id]

    async def connect(self, campaign_id: str, ws: WebSocket, meta: dict[str, Any], device: str = "") -> None:
        await ws.accept()
        self._devices[ws] = device if meta.get("role") != "host" else ""
        self._rooms[campaign_id][ws] = meta
        if meta.get("role") == "host":
            tv.screens.follow(campaign_id)
        self._check_absents(campaign_id)
        await self.broadcast_presence(campaign_id)

    async def disconnect(self, campaign_id: str, ws: WebSocket) -> None:
        if campaign_id in self._rooms and ws in self._rooms[campaign_id]:
            self._rooms[campaign_id].pop(ws)
            self._gone(campaign_id, ws)
            await self.broadcast_presence(campaign_id)

    async def update_meta(self, campaign_id: str, ws: WebSocket, patch: dict[str, Any]) -> None:
        if campaign_id in self._rooms and ws in self._rooms[campaign_id]:
            self._rooms[campaign_id][ws].update(patch)
            await self.broadcast_presence(campaign_id)

    def _gone(self, campaign_id: str, ws: WebSocket) -> None:
        hero = db.player_of(campaign_id, self._devices.pop(ws, ""))
        if hero:
            self.seen(hero["id"])
            self._check_absents(campaign_id)

    def _check_absents(self, campaign_id: str) -> None:
        """Passé le délai, les écrans doivent savoir qu'ils peuvent jouer sans les absents."""
        if not ((db.get_campaign(campaign_id) or {}).get("combat") or {}).get("active"):
            return
        task = asyncio.create_task(self._tell_away(campaign_id))
        _background.add(task)
        task.add_done_callback(_background.discard)

    async def _tell_away(self, campaign_id: str) -> None:
        await asyncio.sleep(AWAY_AFTER + 1)
        camp = db.get_campaign(campaign_id)
        if camp and (camp.get("combat") or {}).get("active"):
            await self.broadcast(campaign_id, {"type": "state_update", "state": engine.get_snapshot(campaign_id)})

    def seen(self, player_id: str) -> None:
        self._last_seen[player_id] = time.monotonic()

    def is_away(self, campaign_id: str, hero: dict[str, Any]) -> bool:
        """Joué sur un téléphone qui n'est plus là. Un écran verrouillé un instant ne compte pas."""
        if hero.get("played_by") != "phone":
            return False
        for ws in self._rooms.get(campaign_id, {}):
            if (db.player_of(campaign_id, self._devices.get(ws, "")) or {}).get("id") == hero["id"]:
                return False
        return time.monotonic() - self._last_seen.get(hero["id"], self._born) > AWAY_AFTER

    def presence_list(self, campaign_id: str) -> list[dict[str, Any]]:
        return list(self._rooms.get(campaign_id, {}).values())

    async def broadcast_presence(self, campaign_id: str) -> None:
        await self.broadcast(campaign_id, {"type": "presence", "clients": self.presence_list(campaign_id)})

    async def broadcast(self, campaign_id: str, payload: dict[str, Any]) -> None:
        if payload.get("type") == "mechanics":
            payload = {**payload, "facts": [cyber.fit(f, cyber.world_of(db.get_campaign(campaign_id))) for f in visible.facts(payload.get("facts"))]}
            if not payload["facts"] and not payload.get("rolls"):
                return  # Rien d'autre qu'une étape de scénario : ne rien annoncer du tout.
        routed = tv.screens.publish(campaign_id, payload)
        if routed and payload.get("type") == "voice_pcm_chunk" and settings.get("audio_broadcast_mode") != "all_clients":
            # Les autres micros doivent encore connaître la durée pour éviter de réagir au MJ.
            payload = {"type": "voice_tv", "seconds": len(payload["pcm_b64"]) * 0.375 / (payload.get("sr") or 24000)}
        elif payload.get("type") == "voice_ready" and payload.get("already_streamed") and tv.screens.audio_ready and campaign_id == tv.screens.campaign_id:
            payload = {**payload, "tv_audio": True}
        room = self._rooms.get(campaign_id)
        if not room:
            return
        redacted_payload: dict[str, Any] | None = None
        has_state = isinstance(payload.get("state"), dict)
        dead: list[WebSocket] = []
        for ws, meta in list(room.items()):
            try:
                is_player_client = meta.get("role") != "host"
                if has_state and is_player_client:
                    if redacted_payload is None:
                        redacted_payload = {
                            **payload,
                            "state": WorldEngine.redact_snapshot_for_player(payload["state"]),
                        }
                    await ws.send_json(redacted_payload)
                else:
                    await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            room.pop(ws, None)
            self._gone(campaign_id, ws)


_background: set[asyncio.Task[None]] = set()
hub = ConnectionHub()
engine.is_away = hub.is_away
feedback_recorder = feedback.Feedback()


async def _model_alert(text: str, blocking: bool) -> None:
    """Le MJ ne démarre pas, ou va ralentir : tous les écrans de jeu l'affichent. Texte vide : c'est réglé."""
    for room in list(hub._rooms):
        await hub.broadcast(room, {"type": "model_alert", "text": text, "blocking": blocking})
        if text and blocking:
            await hub.broadcast(room, {"type": "gm_status", "status": "idle", "detail": "Le MJ ne répond pas"})


llama_service.on_alert = _model_alert


class EventStream:
    """Liaison de secours en HTTP. Safari sur iPhone refuse les WebSocket derrière un certificat local."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2000)
        self.closed = False

    async def accept(self) -> None:
        return None

    async def send_json(self, payload: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(payload)
        except asyncio.QueueFull:
            self.closed = True  # Appareil trop en retard : il se reconnectera avec un état frais.
            raise


@asynccontextmanager
async def lifespan(_app: FastAPI):
    seed_default_fantasy_campaign(db)
    voice_bank.reload()
    synced = voice_bank.sync_to_database(db)
    logger.info("Base SQLite initialisée, campagne par défaut prête et %d voix référencées en BDD.", synced)
    try:
        yield
    finally:
        await studio.close()
        await llama_service.stop()


app = FastAPI(title="Chroniques — MJ IA Local", version="1.0.0", lifespan=lifespan)

@app.exception_handler(DialogueError)
async def dialogue_error(_request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(hero_sheet.SheetError)
async def sheet_error(_request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


app.add_middleware(AccessMiddleware)

app.include_router(tv.router)
tv.screens.snapshot = lambda cid: engine.get_snapshot(cid)
tv.screens.latest = lambda: next((c["id"] for c in db.list_campaigns()), "")
tv.screens.genre = lambda cid: " ".join(str((db.get_campaign(cid) or {}).get(k) or "") for k in ("genre", "title"))

def _shown_npc(npc_id: str) -> dict[str, Any] | None:
    """Fiche d'un PNJ pour la télé, avec le titre que la table a le droit de lire."""
    npc = db.get_npc(npc_id)
    if not npc:
        return None
    return {**npc, "title": visible.title(npc, {f["flag_key"] for f in db.list_story_flags(npc["campaign_id"])})}


tv.screens.find_npc = _shown_npc


async def _portrait_ready(campaign_id: str) -> None:
    await hub.broadcast(campaign_id, {"type": "state_update", "state": engine.get_snapshot(campaign_id)})


def _has_started(campaign_id: str) -> bool:
    return any(m.get("role") == "player" for m in db.list_messages(campaign_id))


studio.players = db.list_players
studio.genre = tv.screens.genre
studio.current = lambda: tv.screens.campaign_id or tv.screens.latest()
studio.started = _has_started
studio.changed = _portrait_ready


@app.get("/api/studio")
async def studio_progress(request: Request) -> dict[str, Any]:
    """Écran « Création de l'univers en cours », lu par le PC, les téléphones et la télé."""
    if not (tv._allowed(request) or getattr(request.state, "has_key", False)):
        raise HTTPException(status_code=401, detail="Appareil non autorisé.")
    out = studio.progress()
    if _is_gm(request):
        cid = studio.current()
        out["missing"] = [p["name"] for p in studio.missing(cid)] if cid and not out["active"] and studio.available() else []
    return out


@app.post("/api/studio/paint")
async def studio_paint() -> dict[str, Any]:
    """Réservé au MJ : peint maintenant les portraits qui manquent, même en cours de partie."""
    return {"painting": studio.paint_now(studio.current())}


def _is_gm(request: Request) -> bool:
    return bool(getattr(request.state, "is_gm", False))


def _device(request: Request) -> str:
    return request.cookies.get(DEVICE_COOKIE, "")


def _need_hero(request: Request, campaign_id: str, player_id: str) -> dict[str, Any]:
    """Le héros demandé, si cet appareil a le droit de le piloter. Le PC de la table les pilote tous."""
    player = _need_player(campaign_id, player_id)
    if not _is_gm(request) and (db.player_of(campaign_id, _device(request)) or {}).get("id") != player_id:
        raise HTTPException(status_code=403, detail=f"{player['name']} n'est pas joué par ce téléphone.")
    return player


def _speaker(request: Request, campaign_id: str, player_id: str | None, name: str) -> tuple[str | None, str]:
    """Qui agit. Un téléphone parle toujours au nom de son propre héros."""
    if _is_gm(request):
        hero = db.get_player(player_id) if player_id else None
        if hero and hero["campaign_id"] == campaign_id and hero["id"] not in {p["id"] for p in db.list_players(campaign_id)}:
            db.play_from_table(hero["id"])  # le PC reprend un héros laissé de côté : il revient dans l'histoire
        return player_id, name
    mine = db.player_of(campaign_id, _device(request))
    if not mine:
        raise HTTPException(status_code=403, detail="Choisissez d'abord votre héros.")
    if player_id and player_id != mine["id"]:
        raise HTTPException(status_code=403, detail=f"Ce téléphone joue {mine['name']}.")
    hub.seen(mine["id"])
    return mine["id"], mine["name"]


def _visible(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Retire les secrets du scénario de toute réponse destinée à un appareil joueur."""
    if isinstance(payload.get("facts"), list):
        payload = {**payload, "facts": visible.facts(payload["facts"])}
    if _is_gm(request) or not isinstance(payload.get("state"), dict):
        return payload
    return {**payload, "state": WorldEngine.redact_snapshot_for_player(payload["state"])}


def _audio_to_wav(raw: bytes, filename: str, out_wav: Path) -> None:
    """Convertit un son envoyé en WAV mono 24 kHz. Le nom reçu ne sert qu'à deviner l'extension."""
    suffix = Path(filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
        suffix = ".bin"
    with tempfile.TemporaryDirectory() as tmp:
        in_path = Path(tmp) / f"source{suffix}"
        tmp_wav = Path(tmp) / "converti.wav"
        in_path.write_bytes(raw)
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(in_path), "-ac", "1", "-ar", "24000", str(tmp_wav)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0 or not tmp_wav.is_file():
            raise HTTPException(status_code=400, detail=f"Conversion audio impossible: {res.stderr}")
        out_wav.write_bytes(tmp_wav.read_bytes())


def _need_campaign(campaign_id: str) -> dict[str, Any]:
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    return camp


def _need_player(campaign_id: str, player_id: str) -> dict[str, Any]:
    player = db.get_player(player_id)
    if not player or player["campaign_id"] != campaign_id:
        raise HTTPException(status_code=404, detail="Joueur introuvable")
    return player

# Fichiers audio générés (WAV) et frontend statique
app.mount("/audio", StaticFiles(directory=str(AUDIO_CACHE_DIR)), name="audio")
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index(request: Request, key: str = "") -> FileResponse:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Interface frontend introuvable.")
    response = FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})
    if valid_key(key):
        response.set_cookie(
            COOKIE_NAME, key, max_age=180 * 86400, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
        )
    if not _is_gm(request) and not _device(request):
        response.set_cookie(
            DEVICE_COOKIE, secrets.token_urlsafe(18), max_age=180 * 86400, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
        )
    return response


def _join_url(campaign_id: str = "") -> str:
    url = f"https://{get_lan_ip()}:{settings.get('https_port', 8443)}/?mode=player&key={table_key()}"
    return f"{url}&campaign={campaign_id}" if campaign_id else url


# ===================== SYSTÈME, GPU & QR CODE =====================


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
async def get_system_info(request: Request) -> dict[str, Any]:
    lan_ip = get_lan_ip()
    https_port = settings.get("https_port", 8443)
    http_port = settings.get("http_port", 8000)
    voice_bank.reload()
    bank_list = voice_bank.list_voices()
    use_bank_list = settings.get("tts_engine") == "qwen3_bank" and voice_bank.has_ready_bank()
    info = {
        "lan_ip": lan_ip,
        "https_url": f"https://{lan_ip}:{https_port}",
        "is_gm": _is_gm(request),
        "table_campaign": hub.table_campaign,
        "player_join_url": _join_url(),
        "lan_enabled": bool(settings.get("lan_enabled", True)),
        "local_http_url": f"http://localhost:{http_port}",
        "gpu": _gpu_info(),
        "ram": llm_health.ram_info(),
        "llm": llama_service.status(),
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
        "rules": srd.catalog(),
        "rules_cyber": srd.catalog(cyber.WORLD),
        "rules_rats": srd.catalog(rats.WORLD),
    }
    if not _is_gm(request):
        # Un téléphone n'a besoin ni des chemins de fichiers du PC, ni des réglages complets.
        info["settings"] = {k: info["settings"].get(k) for k in
                            ("audio_broadcast_mode", "tts_engine", "tts_enabled", "stt_model")}
        info["llm"] = {k: info["llm"].get(k) for k in ("backend", "state", "active_model", "error", "notice")}
        info["voice_bank"] = []
        if use_bank_list:
            info["voice_speakers"] = []
        info["voice_samples"] = []
    return info


@app.get("/api/system/qrcode")
async def get_join_qrcode(campaign_id: str = "") -> Response:
    url = _join_url(campaign_id)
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
    old_gguf = settings.get("llama_model_path")
    old_fit = settings.get("llama_fit_target_mb")
    updated = settings.update(patch)
    if "tts_engine" in patch and patch["tts_engine"] != old_tts and patch["tts_engine"] == "browser":
        tts_service.unload()
    if (
        updated.get("llama_model_path") != old_gguf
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
        await relecture.warmup()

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
    await asyncio.to_thread(_audio_to_wav, raw, audio.filename or "", out_wav)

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
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", voice_id.strip().lower()).strip("_")
    if not safe_id:
        raise HTTPException(status_code=400, detail="Identifiant de voix invalide")
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Fichier audio vide")

    out_wav = VOICE_BANK_DIR / f"{safe_id}.wav"
    await asyncio.to_thread(_audio_to_wav, raw, audio.filename or "", out_wav)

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
async def list_campaigns(request: Request) -> dict[str, Any]:
    camps = db.list_campaigns()
    if not camps:
        seed_default_fantasy_campaign(db)
        camps = db.list_campaigns()
    if not _is_gm(request):
        camps = [{k: c[k] for k in ("id", "title", "genre", "tone", "pitch")} for c in camps]
    return {"campaigns": camps}


@app.get("/api/campaigns/{campaign_id}")
async def get_campaign_snapshot(request: Request, campaign_id: str, role: str = "host") -> dict[str, Any]:
    try:
        snap = engine.get_snapshot(campaign_id)
        if role in ("player", "mobile") or not _is_gm(request):
            return WorldEngine.redact_snapshot_for_player(snap)
        return snap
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


@app.post("/api/campaigns/{campaign_id}/restart")
async def restart_campaign(campaign_id: str) -> dict[str, Any]:
    """Relance la même histoire depuis le début. La partie en cours est toujours conservée."""
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    async with hub.get_turn_lock(campaign_id):
        if campaign_id == "camp_val_dombre":
            # Cette campagne a des identifiants fixes : l'ancienne partie devient une copie, puis on repart à neuf.
            db.duplicate_campaign(campaign_id, new_title=f"{camp['title']} (ancienne partie)")
            db.delete_campaign(campaign_id)
            seed_default_fantasy_campaign(db, force=True)
            await hub.broadcast(campaign_id, {"type": "table_moved", "campaign_id": campaign_id, "restarted": True})
            tv.screens.campaign_id = ""  # même identifiant : sans cela, la télé garderait l'ancienne scène
            tv.screens.follow(campaign_id)
            return engine.get_snapshot(campaign_id)
        pack = load_scenario_pack_by_id((camp.get("director_meta") or {}).get("pack_id") or camp["title"])
        if not pack:
            raise HTTPException(
                status_code=409,
                detail="Cette partie n'est liée à aucun scénario enregistré. Lancez-en un depuis 📚 Scénarios ou ✨ Univers IA.")
        return instantiate_scenario_pack(db, engine, pack)


@app.post("/api/campaigns/{campaign_id}/duplicate")
async def duplicate_campaign_endpoint(campaign_id: str, title: str = "") -> dict[str, Any]:
    """Crée un point de sauvegarde (clone indépendant) d'une campagne existante."""
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    try:
        new_cid = db.duplicate_campaign(campaign_id, new_title=title)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {
        "campaign_id": new_cid,
        "state": engine.get_snapshot(new_cid),
        "campaigns": db.list_campaigns(),
    }


# ===================== SAUVEGARDES & MAINTENANCE =====================


@app.get("/api/backups")
async def get_backups() -> dict[str, Any]:
    """Liste les sauvegardes locales (ZIP / SQLite) et la taille actuelle du cache audio."""
    return {
        "backups": list_backups(),
        "audio_cache_mb": audio_cache_size_mb(),
    }


@app.post("/api/backups/export")
async def create_backup_export(include_audio_cache: bool = False) -> dict[str, Any]:
    """Exporte une archive ZIP vérifiée par SHA-256 (sans audio_cache par défaut)."""
    target = await asyncio.to_thread(export_backup, include_audio_cache=include_audio_cache)
    size_mb = round(target.stat().st_size / (1024 * 1024), 2)
    return {
        "filename": target.name,
        "size_mb": size_mb,
        "backups": list_backups(),
        "audio_cache_mb": audio_cache_size_mb(),
    }


@app.post("/api/backups/prune-audio")
async def prune_audio_endpoint(max_mb: int = 120) -> dict[str, Any]:
    """Nettoie les anciens WAV temporaires du dossier data/audio_cache."""
    res = await asyncio.to_thread(prune_audio_cache, max_mb=max(0, max_mb))
    return {**res, "audio_cache_mb": audio_cache_size_mb()}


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
        "validation": res["validation"],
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
        "validation": res["validation"],
        "state": res["snapshot"],
    }


@app.get("/api/campaigns/{campaign_id}/director")
async def get_campaign_director(campaign_id: str) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    return engine.director.get_director_state(campaign_id)


@app.post("/api/campaigns/{campaign_id}/gm-recap")
async def campaign_gm_recap(campaign_id: str, mode: str = "manual") -> dict[str, Any]:
    """Génère et lit avec la voix du MJ une rétrospective claire (début/reprise ou bouton Résumé MJ)."""
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    lock = hub.get_turn_lock(campaign_id)
    async with lock:
        return await gm.generate_story_recap(
            campaign_id=campaign_id,
            mode="auto" if mode == "auto" else "manual",
            emit=lambda evt: hub.broadcast(campaign_id, evt),
        )


@app.post("/api/campaigns/{campaign_id}/ways")
async def campaign_ways(campaign_id: str) -> dict[str, Any]:
    """Le MJ dit où l'on peut aller d'ici. Rien ne se passe dans l'histoire."""
    camp = _need_campaign(campaign_id)
    lock = hub.get_turn_lock(campaign_id)
    if lock.locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    if ending.closed(camp) or (camp.get("combat") or {}).get("active"):
        raise HTTPException(status_code=409, detail="Impossible de partir maintenant.")
    async with lock:
        return await gm.tell_ways(campaign_id, lambda evt: hub.broadcast(campaign_id, evt))


@app.post("/api/campaigns/{campaign_id}/gm-hint")
async def campaign_gm_hint(campaign_id: str) -> dict[str, Any]:
    """Génère et lit avec la voix du MJ un indice subtil pour débloquer les joueurs sans spoiler."""
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    lock = hub.get_turn_lock(campaign_id)
    async with lock:
        return await gm.generate_subtle_hint(
            campaign_id=campaign_id,
            emit=lambda evt: hub.broadcast(campaign_id, evt),
        )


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
    db.push_undo(campaign_id, f"Étape validée : {node['title']}")
    _, facts = engine.director.resolve_node(campaign_id, node_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"facts": facts, "state": snap}


@app.post("/api/campaigns/{campaign_id}/director/clocks/{clock_id}/tick")
async def tick_campaign_clock(campaign_id: str, clock_id: str, req: TickClockRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    async with hub.get_turn_lock(campaign_id):
        if not any(c["id"] == clock_id for c in db.list_threat_clocks(campaign_id)):
            raise HTTPException(status_code=404, detail="Horloge introuvable ou inactive")
        db.push_undo(campaign_id, "Horloge ajustée")
        # Un ajustement explicite du meneur reste possible, même sur une horloge temporisée.
        clk, facts, events = engine.director.tick_clock(
            campaign_id, clock_id, delta=req.delta, reason=req.reason, exposure=True
        )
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
    async with hub.get_turn_lock(campaign_id):
        db.push_undo(campaign_id, "Fait ajouté par le MJ")
        is_new, facts = engine.director.set_flag(campaign_id, req.flag_key, label=req.label, source="manual")
    snap = engine.get_snapshot(campaign_id)
    if facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"created": is_new, "facts": facts, "state": snap}


# ===================== PERSONNAGES JOUEURS =====================


def _check_name(campaign_id: str, name: str, player_id: str = "") -> None:
    if any(p["name"].casefold() == name.strip().casefold() and p["id"] != player_id
           for p in db.list_players(campaign_id, everyone=True)):
        raise HTTPException(status_code=409, detail=f"Un héros s'appelle déjà {name.strip()}. Choisissez un autre nom.")


async def _share_state(campaign_id: str) -> dict[str, Any]:
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return snap


async def _party_changed(campaign_id: str, arrived: dict[str, Any] | None = None) -> None:
    """Le groupe a changé : combat, écrans et MJ suivent. `arrived` : nouveau venu dans une histoire déjà lancée."""
    async def catch_up() -> None:
        async with hub.get_turn_lock(campaign_id):
            rolls, facts = engine.sync_party(campaign_id)
            camp = db.get_campaign(campaign_id)
            if camp and arrived and engine.get_snapshot(campaign_id)["started"]:
                meta = camp.get("director_meta") or {}
                meta["pending_events"] = (list(meta.get("pending_events") or []) + [
                    f"[ARRIVÉE] {arrived['name']} ({arrived['race']} {arrived['archetype']}) rejoint le groupe. Fais-le entrer en scène "
                    "en une phrase, comme quelqu'un que le groupe attendait."])[-4:]
                db.update_campaign(campaign_id, {"director_meta": meta})
        if rolls or facts:
            await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": rolls, "facts": facts})
            await _share_state(campaign_id)

    if hub.get_turn_lock(campaign_id).locked():
        # Le MJ parle : le joueur a déjà son héros, l'ordre des tours se met à jour juste après.
        task = asyncio.create_task(catch_up())
        _background.add(task)
        task.add_done_callback(_background.discard)
    else:
        await catch_up()


async def _join(request: Request, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Enregistre un héros et le donne à celui qui l'a demandé."""
    old = None if _is_gm(request) else db.player_of(campaign_id, _device(request))
    level = int(((db.get_campaign(campaign_id) or {}).get("director_meta") or {}).get("start_level") or 1)
    if level > 1 and (data.get("build") or {}).get("v"):
        data = srd.raise_to(data, level)
    player = db.create_player(campaign_id, data)
    if _is_gm(request):
        db.play_from_table(player["id"])
    else:
        db.claim_player(campaign_id, player["id"], _device(request))
        hub.seen(player["id"])
        if old and (old.get("build") or {}).get("ready") and not any(
                m.get("speaker_id") == old["id"] for m in db.list_messages(campaign_id, limit=1000)):
            db.delete_player(old["id"])  # un préfait échangé sans avoir servi redevient libre
    player = db.get_player(player["id"])
    studio.request(campaign_id, player)
    await _party_changed(campaign_id, player)
    snap = await _share_state(campaign_id)
    return _visible(request, {"player": player, "state": snap})


@app.get("/api/campaigns/{campaign_id}/heroes")
async def ready_offers(campaign_id: str) -> dict[str, Any]:
    """Héros préfaits encore libres pour cette partie."""
    _need_campaign(campaign_id)
    return {"heroes": [ready_heroes.card(h) for h in ready_heroes.offers(db, campaign_id)]}


@app.post("/api/campaigns/{campaign_id}/players/ready")
async def take_ready_hero(request: Request, campaign_id: str, req: ReadyHeroRequest) -> dict[str, Any]:
    """« J'ai la flemme » : un héros complet, tout de suite. Il se renomme ensuite sur sa fiche."""
    _need_campaign(campaign_id)
    if not _is_gm(request) and not _device(request):
        raise HTTPException(status_code=403, detail="Rechargez la page de la table, puis recommencez.")
    hero = ready_heroes.pick(db, campaign_id, req.name.strip())
    if not hero:
        raise HTTPException(status_code=409, detail="Ce héros vient d'être pris. Choisissez-en un autre ou créez le vôtre.")
    data = ready_heroes.sheet(hero)
    data["build"] = {**(data.get("build") or {}), "ready": True}
    return await _join(request, campaign_id, data)


@app.post("/api/campaigns/{campaign_id}/players/prepare")
async def prepare_portrait(campaign_id: str) -> dict[str, Any]:
    """Un joueur commence sa fiche : le peintre s'installe pendant ce temps."""
    _need_campaign(campaign_id)
    studio.prepare(campaign_id)
    return {"ok": True}


@app.post("/api/campaigns/{campaign_id}/start")
async def start_story(request: Request, campaign_id: str) -> dict[str, Any]:
    """Tout le monde a son héros : l'histoire peut commencer."""
    camp = _need_campaign(campaign_id)
    if not _is_gm(request) and not db.player_of(campaign_id, _device(request)):
        raise HTTPException(status_code=403, detail="Choisissez d'abord votre héros.")
    if not [p for p in db.list_players(campaign_id) if p["claimed"]]:
        raise HTTPException(status_code=409, detail="Il faut au moins un héros pour commencer.")
    meta = camp.get("director_meta") or {}
    first = not meta.get("started")
    db.update_campaign(campaign_id, {"director_meta": {**meta, "started": True}})
    if first:
        studio.begin(campaign_id)
        await hub.broadcast(campaign_id, {"type": "table_ready", "campaign_id": campaign_id})
    await _share_state(campaign_id)
    return {"started": True}


@app.get("/api/campaigns/{campaign_id}/me")
async def my_hero(request: Request, campaign_id: str) -> dict[str, Any]:
    """Le héros joué par ce téléphone, même après un rechargement de la page."""
    _need_campaign(campaign_id)
    mine = db.player_of(campaign_id, _device(request))
    return {"player_id": mine["id"] if mine else ""}


@app.post("/api/campaigns/{campaign_id}/players/{player_id}/claim")
async def claim_player(request: Request, campaign_id: str, player_id: str) -> dict[str, Any]:
    player = _need_player(campaign_id, player_id)
    if _is_gm(request):
        taken = db.play_from_table(player_id)
    elif not _device(request):
        raise HTTPException(status_code=409, detail="Rechargez la page de la table, puis recommencez.")
    else:
        taken = db.claim_player(campaign_id, player_id, _device(request))
        hub.seen(player_id)
    if not taken:
        raise HTTPException(status_code=409, detail=f"{player['name']} est déjà joué par quelqu'un.")
    await _party_changed(campaign_id)
    await _share_state(campaign_id)
    return {"player_id": player_id}


@app.post("/api/campaigns/{campaign_id}/players/{player_id}/release")
async def release_player(campaign_id: str, player_id: str) -> dict[str, Any]:
    """Réservé au MJ : rend un héros disponible, par exemple si un joueur a changé de téléphone."""
    _need_player(campaign_id, player_id)
    db.release_player(player_id)
    await _party_changed(campaign_id)
    await _share_state(campaign_id)
    return {"released": player_id}


@app.patch("/api/campaigns/{campaign_id}/players/{player_id}/sheet")
async def edit_sheet(request: Request, campaign_id: str, player_id: str, req: SheetRequest) -> dict[str, Any]:
    _need_hero(request, campaign_id, player_id)
    patch = {k: v.strip() for k, v in req.model_dump().items() if v is not None}
    if any(not patch.get(k, "ok") for k in ("name", "archetype", "race")):
        raise HTTPException(status_code=409, detail="Le nom, la classe et l'origine ne peuvent pas être vides.")
    # À plusieurs, un tour est souvent en cours : la modification passe juste après, au lieu d'être refusée.
    async with hub.get_turn_lock(campaign_id):
        _need_hero(request, campaign_id, player_id)
        if patch.get("name"):
            _check_name(campaign_id, patch["name"], player_id)
        before = _need_player(campaign_id, player_id)
        player = db.update_player(player_id, patch)
        if any(before.get(k) != player.get(k) for k in ("race", "archetype", "look", "gender")):
            studio.request(campaign_id, player, redo=True)
        combat = (_need_campaign(campaign_id).get("combat") or {})
        fighter = next((c for c in combat.get("combatants") or [] if c["id"] == player_id), None)
        if fighter and patch.get("name"):
            fighter["name"] = patch["name"]
            db.update_campaign(campaign_id, {"combat": combat})
    await _share_state(campaign_id)
    return {"player": player}


@app.post("/api/campaigns/{campaign_id}/players/{player_id}/items")
async def manage_item(request: Request, campaign_id: str, player_id: str, req: ItemRequest) -> dict[str, Any]:
    """Prendre une arme en main, jeter un objet ou le donner à un compagnon."""
    _need_hero(request, campaign_id, player_id)
    async with hub.get_turn_lock(campaign_id):
        hero = _need_hero(request, campaign_id, player_id)
        bag = hero.get("inventory") or []
        if req.action == "equip":
            db.update_player(player_id, {"inventory": hero_sheet.equip(bag, req.item)})
            fact = ""
        else:
            left, item = hero_sheet.take_one(bag, req.item)
            if req.action == "give":
                friend = _need_player(campaign_id, req.target_id)
                if friend["id"] == player_id:
                    raise HTTPException(status_code=409, detail="Choisissez un autre héros.")
                db.push_undo(campaign_id, f"{hero['name']} donne {item['name']}")
                db.update_player(friend["id"], {"inventory": hero_sheet.put(friend.get("inventory") or [], item)})
                fact = f"🎒 {hero['name']} donne {item['name']} à {friend['name']}."
            else:
                db.push_undo(campaign_id, f"{hero['name']} jette {item['name']}")
                fact = f"🎒 {hero['name']} jette {item['name']}."
            db.update_player(player_id, {"inventory": left})
    await _share_state(campaign_id)
    if fact:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": [fact]})
    return {"ok": True}


@app.post("/api/campaigns/{campaign_id}/players")
async def create_player(request: Request, campaign_id: str, req: CreatePlayerRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    data: dict[str, Any] = {}
    if req.template_id:
        tpl = next((t for t in PLAYER_TEMPLATES if t["id"] == req.template_id), None)
        if tpl:
            data = {k: v for k, v in tpl.items() if k not in ("id", "label")}

    if req.class_id:
        _check_name(campaign_id, req.name)
        if not _is_gm(request) and not _device(request):
            raise HTTPException(status_code=403, detail="Rechargez la page de la table, puis recommencez.")
        try:
            if srd.CLASSES.get(req.class_id, {}).get("world", "") != cyber.world_of(db.get_campaign(campaign_id)):
                raise srd.RuleError("Ce rôle n'existe pas dans ce monde. Rouvrez la création de héros.")
            sheet = srd.make_hero({**req.model_dump(), "skills": req.proficient_skills})
        except srd.RuleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return await _join(request, campaign_id, {**sheet, "name": req.name.strip(), "backstory": req.backstory.strip()[:2000],
                                                  "avatar_color": req.avatar_color, "look": req.look.strip(), "gender": req.gender})

    data["name"] = req.name
    data["look"], data["gender"] = req.look.strip(), req.gender
    if req.archetype:
        data["archetype"] = req.archetype
    if req.race:
        data["race"] = req.race
    if req.backstory:
        data["backstory"] = req.backstory
    if req.avatar_color:
        data["avatar_color"] = req.avatar_color
    elif "avatar_color" not in data:
        existing_n = len(db.list_players(campaign_id, everyone=True))
        data["avatar_color"] = AVATAR_PALETTE[existing_n % len(AVATAR_PALETTE)]
    _check_name(campaign_id, req.name)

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
    if not _is_gm(request):
        if not _device(request):
            raise HTTPException(status_code=403, detail="Rechargez la page de la table, puis recommencez.")
        data = hero_sheet.fair_hero(data, next((t for t in PLAYER_TEMPLATES if t["id"] == req.template_id), None))
    if req.weapon_name.strip():
        others = [i for i in data.get("inventory") or [] if i.get("kind") != "weapon"]
        if not others:
            others = [{"id": new_id("item"), "name": "Potion de soin mineure", "kind": "consumable", "quantity": 2,
                       "heal": "2d4+2", "description": "Restaure des PV."}]
        data["inventory"] = [hero_sheet.custom_weapon(req.weapon_name.strip(), req.weapon_stat), *others]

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

    return await _join(request, campaign_id, data)


@app.patch("/api/campaigns/{campaign_id}/players/{player_id}")
async def update_player(campaign_id: str, player_id: str, req: UpdatePlayerRequest) -> dict[str, Any]:
    _need_player(campaign_id, player_id)
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    player = db.update_player(player_id, patch)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"player": player, "state": snap}


@app.delete("/api/campaigns/{campaign_id}/players/{player_id}")
async def delete_player(campaign_id: str, player_id: str) -> dict[str, Any]:
    _need_player(campaign_id, player_id)
    async with hub.get_turn_lock(campaign_id):
        db.delete_player(player_id)
    await _party_changed(campaign_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"deleted": player_id, "state": snap}


# ===================== ACTIONS, VOIX, DÉS, COMBAT, LIEUX =====================


@app.get("/api/campaigns/{campaign_id}/feedback/status")
async def feedback_status(campaign_id: str):
    _need_campaign(campaign_id)
    return {"enabled": feedback_recorder.enabled(campaign_id)}


@app.post("/api/campaigns/{campaign_id}/feedback/status")
async def set_feedback_status(campaign_id: str, enabled: bool):
    _need_campaign(campaign_id)
    feedback_recorder.toggle(campaign_id, enabled)
    await hub.broadcast(campaign_id, {"type": "feedback_status", "campaign_id": campaign_id, "enabled": enabled})
    return {"enabled": enabled}


@app.post("/api/campaigns/{campaign_id}/feedback/begin")
async def begin_feedback(request: Request, campaign_id: str, player_id: str = Form(...)):
    hero = _need_hero(request, campaign_id, player_id)
    if not feedback_recorder.enabled(campaign_id):
        raise HTTPException(409, "La session de test n'est pas active.")
    return feedback_recorder.begin(db, campaign_id, hero)


@app.post("/api/campaigns/{campaign_id}/feedback/audio")
async def save_feedback(request: Request, campaign_id: str, player_id: str = Form(...),
                        token: str = Form(...), audio: UploadFile = File(...)):
    _need_hero(request, campaign_id, player_id)
    data = await audio.read(feedback.MAX_BYTES + 1)
    if len(data) > feedback.MAX_BYTES:
        raise HTTPException(413, "Enregistrement trop volumineux.")
    ticket = feedback_recorder.claim(campaign_id, player_id, token)
    if not ticket:
        raise HTTPException(409, "Remarque déjà envoyée, expirée ou attribuée à un autre héros.")
    _, note = ticket
    try:
        await asyncio.to_thread(feedback.save, db.path.parent / "remarques", note, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        feedback_recorder.pending[token] = ticket
        raise HTTPException(503, "Enregistrement impossible sur le PC. Vérifiez FFmpeg et le disque.") from exc
    return {"turn": note["turn"], "started_at": note["started_at"]}


@app.get("/api/campaigns/{campaign_id}/feedback")
def list_feedback(campaign_id: str):
    _need_campaign(campaign_id)
    items = [note for note, _ in feedback.notes(db.path.parent / "remarques", campaign_id)]
    return {"notes": sorted(items, key=lambda n: n["started_at"], reverse=True)}


@app.get("/api/campaigns/{campaign_id}/feedback/audio/{note_id}")
def hear_feedback(campaign_id: str, note_id: str):
    _need_campaign(campaign_id)
    for note, path in feedback.notes(db.path.parent / "remarques", campaign_id):
        if note["id"] == note_id and path.is_file():
            return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})
    raise HTTPException(404, "Remarque introuvable.")


async def _announce_queue(campaign_id: str, player_name: str) -> None:
    """Deux joueurs parlent presque ensemble : le second est gardé et passe juste après."""
    if hub.get_turn_lock(campaign_id).locked():
        await hub.broadcast(campaign_id, {"type": "gm_status", "status": "queued",
                                          "detail": f"⏳ {player_name} a été entendu et passe juste après."})


@app.post("/api/campaigns/{campaign_id}/action")
async def player_text_action(request: Request, campaign_id: str, req: PlayerActionRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    player_id, player_name = _speaker(request, campaign_id, req.player_id, req.player_name)

    lock = hub.get_turn_lock(campaign_id)
    await _announce_queue(campaign_id, player_name)
    async with lock:
        result = await gm.handle_player_turn(
            campaign_id=campaign_id,
            player_id=player_id,
            player_name=player_name,
            player_text=req.text,
            action_type=req.action_type,
            target_id=req.target_id,
            item_name=req.item_name,
            emit=lambda evt: hub.broadcast(campaign_id, evt),
        )
    return _visible(request, result)


@app.post("/api/campaigns/{campaign_id}/voice-action")
async def player_voice_action(
    request: Request,
    campaign_id: str,
    audio: UploadFile = File(...),
    player_id: str = Form(""),
    player_name: str = Form("Joueur"),
    action_type: Literal["narrative", "ooc"] = Form("narrative"),
    draft: bool = Form(False),
) -> dict[str, Any]:
    """Reçoit un enregistrement micro (téléphone ou PC), transcrit en FR (faster-whisper), puis lance le tour MJ.

    `ooc` : question hors jeu, le MJ répond sans faire avancer l'histoire.
    `draft` : rend seulement le texte, que le joueur relit avant de l'envoyer. La table n'en voit rien.
    """
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    hero_id, player_name = _speaker(request, campaign_id, player_id or None, player_name)

    audio_bytes = await audio.read()
    if len(audio_bytes) < 500:
        raise HTTPException(status_code=400, detail="Audio trop court ou vide.")

    if not draft:
        await hub.broadcast(
            campaign_id,
            {"type": "gm_status", "status": "transcribing", "detail": f"Écoute de {player_name} en cours..."},
        )

    # Construire le vocabulaire de noms propres de la campagne pour booster la précision Whisper
    vocab_str = names.vocabulary(camp, db.list_players(campaign_id), db.list_npcs(campaign_id), db.list_locations(campaign_id))

    try:
        stt_res = await stt_service.transcribe(
            audio_bytes=audio_bytes,
            filename=audio.filename or "voice.webm",
            context_vocab=vocab_str,
        )
    except Exception as exc:
        if not draft:
            await hub.broadcast(campaign_id, {"type": "gm_status", "status": "idle", "detail": "Erreur transcription."})
        raise HTTPException(status_code=500, detail=f"Erreur transcription vocale : {exc}")

    transcript = (stt_res.get("text") or "").strip()
    if draft:
        return {"transcript": transcript, "empty": not transcript}
    if not transcript:
        await hub.broadcast(
            campaign_id,
            {"type": "gm_status", "status": "idle", "detail": "Aucune parole détectée, réessayez."},
        )
        return {"transcript": "", "stt": stt_res, "empty": True}

    lock = hub.get_turn_lock(campaign_id)
    await _announce_queue(campaign_id, player_name)
    async with lock:
        try:
            turn_res = await gm.handle_player_turn(
                campaign_id=campaign_id,
                player_id=hero_id,
                player_name=player_name,
                player_text=transcript,
                action_type=action_type,
                emit=lambda evt: hub.broadcast(campaign_id, evt),
            )
        except DialogueError:
            # Refusé (pas son tour...) : la table ne doit pas rester sur « Écoute en cours ».
            await hub.broadcast(campaign_id, {"type": "gm_status", "status": "idle", "detail": "Prêt"})
            raise
    return _visible(request, {"transcript": transcript, "stt": stt_res, **turn_res})


@app.post("/api/campaigns/{campaign_id}/talk")
async def talk_to(request: Request, campaign_id: str, req: TalkRequest) -> dict[str, Any]:
    """Choisit à qui parle ce héros. Rien n'est joué : la prochaine parole ira à cette personne."""
    _need_campaign(campaign_id)
    hero_id, _ = _speaker(request, campaign_id, req.player_id, "")
    if not hero_id or not any(p["id"] == hero_id for p in db.list_players(campaign_id)):
        raise HTTPException(status_code=404, detail="Choisissez d'abord votre héros.")
    async with hub.get_turn_lock(campaign_id):
        if req.npc_id and req.npc_id not in {p["id"] for p in engine.get_snapshot(campaign_id)["talk_to"]["people"]}:
            raise HTTPException(status_code=404, detail="Cette personne n'est plus là.")
        talking.hold(db, campaign_id, hero_id, req.npc_id, chosen=bool(req.npc_id))
    await _share_state(campaign_id)
    return {"npc_id": req.npc_id}


@app.post("/api/campaigns/{campaign_id}/roll")
async def manual_roll(request: Request, campaign_id: str, req: ManualRollRequest) -> dict[str, Any]:
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    req.player_id, req.player_name = _speaker(request, campaign_id, req.player_id, req.player_name)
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
async def move_location(request: Request, campaign_id: str, req: MoveLocationRequest) -> dict[str, Any]:
    camp = _need_campaign(campaign_id)
    if hub.get_turn_lock(campaign_id).locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    if ending.closed(camp):
        raise HTTPException(status_code=409, detail="L'aventure est terminée.")
    loc = db.get_location(req.location_id)
    if not loc or loc["campaign_id"] != campaign_id:
        raise HTTPException(status_code=404, detail="Lieu introuvable")
    if (camp.get("combat") or {}).get("active"):
        raise HTTPException(status_code=409, detail="Terminez le combat ou fuyez avant de voyager.")
    if camp["current_location_id"] == loc["id"]:
        raise HTTPException(status_code=409, detail="Vous êtes déjà sur place.")
    reachable, why = engine.can_travel(campaign_id, loc["id"])
    if not reachable:
        raise HTTPException(status_code=409, detail=why)
    db.push_undo(campaign_id, f"Déplacement vers {loc['name']}")
    engine.bring_captives(campaign_id, loc["id"])
    guide.gather(engine, campaign_id, loc["id"])
    db.update_campaign(campaign_id, {"current_location_id": loc["id"]})
    db.upsert_location(campaign_id, {**loc, "discovered": True})
    atlas.note(db, campaign_id, loc["id"])
    rooms.tidy(engine, campaign_id)
    spire_facts = engine.director.track_numbered_room_move(campaign_id, loc["id"])
    _, ticks, time_facts = engine.advance_world_minutes(campaign_id, req.elapsed_minutes)
    d_facts, d_events = engine.director.process_turn_mechanics(
        campaign_id, rolls=[], moved_location=True, time_clock_ticks=ticks
    )
    d_facts = spire_facts + time_facts + d_facts
    if d_events:
        engine.director.finalize_turn(campaign_id, made_progress=True, in_combat=False, new_events=d_events)
    snap = engine.get_snapshot(campaign_id)
    if d_facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": d_facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return _visible(request, {"state": snap, "facts": d_facts})


@app.post("/api/campaigns/{campaign_id}/atlas/show")
async def show_atlas(campaign_id: str) -> dict[str, Any]:
    """Un joueur demande la carte sur la télé, pour en parler avec les autres."""
    _need_campaign(campaign_id)
    screens = tv.screens
    on_screen = bool(screens.queues) and campaign_id == (screens.campaign_id or screens.latest())
    if on_screen:
        screens.send({"type": "atlas"})
    return {"shown": on_screen}


@app.post("/api/campaigns/{campaign_id}/rest")
async def rest_party(request: Request, campaign_id: str, req: RestRequest) -> dict[str, Any]:
    """Repos court (1 h) ou nuit complète (8 h) : soigne le groupe, mais laisse avancer les menaces."""
    camp = _need_campaign(campaign_id)
    if hub.get_turn_lock(campaign_id).locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    if (camp.get("combat") or {}).get("active"):
        raise HTTPException(status_code=409, detail="Impossible de se reposer en plein combat.")
    if ending.closed(camp):
        raise HTTPException(status_code=409, detail="L'aventure est terminée.")
    db.push_undo(campaign_id, "Repos")
    minutes = 480 if req.kind == "long" else 60
    _, ticks, facts = engine.advance_world_minutes(campaign_id, minutes)
    facts = engine.rest_party(campaign_id, req.kind) + facts
    d_facts, d_events = engine.director.process_turn_mechanics(campaign_id, rolls=[], time_clock_ticks=ticks)
    facts += d_facts
    if d_events:
        engine.director.finalize_turn(campaign_id, made_progress=True, in_combat=False, new_events=d_events)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    return _visible(request, {"state": snap, "facts": facts})


@app.post("/api/campaigns/{campaign_id}/ending/continue")
async def continue_after_ending(request: Request, campaign_id: str) -> dict[str, Any]:
    """L'aventure est finie, mais la table veut encore jouer dans ce monde."""
    camp = _need_campaign(campaign_id)
    if not _is_gm(request) and not db.player_of(campaign_id, _device(request)):
        raise HTTPException(status_code=403, detail="Choisissez d'abord votre héros.")
    if not ending.closed(camp):
        raise HTTPException(status_code=409, detail="La partie n'est pas terminée.")
    async with hub.get_turn_lock(campaign_id):
        facts = ending.resume(engine, campaign_id)
    if facts:
        await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": [], "facts": facts})
    return _visible(request, {"state": await _share_state(campaign_id), "facts": facts})


@app.post("/api/campaigns/{campaign_id}/undo")
async def undo_last_turn(campaign_id: str) -> dict[str, Any]:
    """Remet la partie exactement dans l'état d'avant le dernier tour."""
    _need_campaign(campaign_id)
    if hub.get_turn_lock(campaign_id).locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    async with hub.get_turn_lock(campaign_id):
        await gm.settle_background(campaign_id)
        label = db.pop_undo(campaign_id)
        if label is None:
            raise HTTPException(status_code=409, detail="Aucun tour à annuler.")
    await _stop_voice(campaign_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "turn_undone", "label": label, "state": snap})
    return {"undone": label, "state": snap}


async def _stop_voice(campaign_id: str) -> None:
    gm.stop_voice(campaign_id)
    await hub.broadcast(campaign_id, {"type": "voice_stop"})


@app.post("/api/campaigns/{campaign_id}/voice/stop")
async def stop_gm_voice(campaign_id: str) -> dict[str, Any]:
    """Fait taire le MJ sur tous les appareils et abandonne les phrases pas encore synthétisées."""
    _need_campaign(campaign_id)
    await _stop_voice(campaign_id)
    return {"stopped": True}


@app.post("/api/campaigns/{campaign_id}/speak/{message_id}")
async def speak_message(campaign_id: str, message_id: str) -> dict[str, Any]:
    """Synthétise en streaming audio sub-seconde la voix d'une réplique existante."""
    msg = db.get_message(message_id)
    if not msg or msg["campaign_id"] != campaign_id:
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
                "text": msg["text"],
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
        tone=tones.of(msg.get("emotion") or "") if msg["role"] == "npc" else "",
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
    known = db.get_npc(npc_id)
    if not known or known["campaign_id"] != campaign_id:
        raise HTTPException(status_code=404, detail="PNJ introuvable")
    npc = db.update_npc(
        npc_id,
        {
            "voice_speaker": req.voice_speaker,
            "voice_style": req.voice_style,
            "voice_fx": req.voice_fx,
        },
    )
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
                "chosen": True,
            }
        },
    )
    if not camp:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"campaign": camp, "state": snap}


@app.post("/api/campaigns/{campaign_id}/combat/move")
async def move_fighter(request: Request, campaign_id: str, req: FighterMove) -> dict[str, Any]:
    """Clic sur une case de la carte : le héros bouge, sans finir son tour ni solliciter le modèle."""
    _need_campaign(campaign_id)
    _need_hero(request, campaign_id, req.player_id)
    if hub.get_turn_lock(campaign_id).locked():
        raise HTTPException(status_code=409, detail="Attendez la fin du tour.")
    async with hub.get_turn_lock(campaign_id):
        db.push_undo(campaign_id, "Déplacement en combat")
        try:
            rolls, facts = engine.move_fighter(campaign_id, req.player_id, req.x, req.y)
        except ValueError as exc:
            db.pop_undo(campaign_id)
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "mechanics", "rolls": rolls, "facts": facts})
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"ok": True}


@app.post("/api/campaigns/{campaign_id}/combat/end")
async def force_end_combat(campaign_id: str) -> dict[str, Any]:
    _need_campaign(campaign_id)
    async with hub.get_turn_lock(campaign_id):
        db.push_undo(campaign_id, "Combat arrêté par le MJ")
        db.update_campaign(campaign_id, {"combat": {"active": False}})
        engine.revive_downed(campaign_id)
    snap = engine.get_snapshot(campaign_id)
    await hub.broadcast(campaign_id, {"type": "state_update", "state": snap})
    return {"state": snap}


# ===================== WEBSOCKET TEMPS RÉEL =====================


@app.get("/api/campaigns/{campaign_id}/events")
async def event_stream(request: Request, campaign_id: str) -> StreamingResponse:
    """Mêmes événements que le WebSocket, en lecture seule, pour les téléphones qui le refusent."""
    _need_campaign(campaign_id)
    mine = db.player_of(campaign_id, _device(request))
    stream = EventStream()
    meta = {"client_id": new_id("cli"), "role": "mobile", "player_id": mine["id"] if mine else "",
            "player_name": mine["name"] if mine else "Téléphone"}

    async def feed():
        try:
            await hub.connect(campaign_id, stream, meta, _device(request))  # type: ignore[arg-type]
            state = WorldEngine.redact_snapshot_for_player(engine.get_snapshot(campaign_id))
            yield f"data: {json.dumps({'type': 'state_update', 'state': state}, ensure_ascii=False)}\n\n"
            while not stream.closed:
                try:
                    payload = await asyncio.wait_for(stream.queue.get(), 15)
                except asyncio.TimeoutError:
                    yield ": toujours là\n\n"
                    continue
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        finally:
            # Le téléphone est parti : cette tâche-ci est déjà annulée, la présence se met à jour à part.
            asyncio.get_running_loop().create_task(hub.disconnect(campaign_id, stream))  # type: ignore[arg-type]

    return StreamingResponse(feed(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.websocket("/ws/{campaign_id}")
async def websocket_endpoint(websocket: WebSocket, campaign_id: str):
    # Le rôle est décidé par le serveur : un téléphone ne peut pas se déclarer MJ.
    asked = websocket.query_params.get("role", "host")
    is_gm = bool(getattr(websocket.state, "is_gm", False)) and asked not in ("mobile", "player")
    role = "host" if is_gm else "mobile"
    player_id = websocket.query_params.get("player_id", "")
    player_name = websocket.query_params.get("player_name", "Table")
    meta = {
        "client_id": new_id("cli"),
        "role": role,
        "player_id": player_id,
        "player_name": player_name,
    }
    await hub.connect(campaign_id, websocket, meta, websocket.cookies.get(DEVICE_COOKIE, ""))
    if is_gm:
        await hub.table_opens(campaign_id)
    try:
        if db.get_campaign(campaign_id):
            init_snap = engine.get_snapshot(campaign_id)
            if not is_gm:
                init_snap = WorldEngine.redact_snapshot_for_player(init_snap)
            await websocket.send_json({"type": "state_update", "state": init_snap})
        while True:
            msg = await websocket.receive_json()
            mtype = msg.get("type")
            if mtype == "identify":
                await hub.update_meta(
                    campaign_id,
                    websocket,
                    {
                        "player_id": msg.get("player_id", ""),
                        "player_name": msg.get("player_name", "Joueur"),
                    },
                )
            elif mtype == "speaking":
                # En mains-libres, un simple bruit ne doit pas couper le MJ entre deux phrases.
                if msg.get("active") and msg.get("cut_voice", True):
                    await _stop_voice(campaign_id)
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
