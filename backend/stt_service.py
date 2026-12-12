"""Service de reconnaissance vocale (STT) local via faster-whisper sur CPU (0 Go VRAM)."""
from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .config import settings

logger = logging.getLogger("chroniques.stt")


class STTService:
    """Transcrit la voix des joueurs (depuis micro PC ou téléphone) en français."""

    def __init__(self) -> None:
        self._model: Any = None
        self._loaded_model_name: str = ""
        self._loaded_device: str = ""
        self._state: str = "idle"  # idle | loading | ready | error
        self._last_error: str = ""
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")

    def status(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "model": self._loaded_model_name or settings.get("stt_model", "small"),
            "device": self._loaded_device or settings.get("stt_device", "cpu"),
            "error": self._last_error,
        }

    def _ensure_model(self) -> Any:
        wanted_model = settings.get("stt_model", "small")
        wanted_device = settings.get("stt_device", "cpu")
        compute = "int8" if wanted_device == "cpu" else "float16"

        with self._lock:
            if (
                self._model is not None
                and self._loaded_model_name == wanted_model
                and self._loaded_device == wanted_device
            ):
                return self._model

            self._state = "loading"
            self._last_error = ""
            try:
                from faster_whisper import WhisperModel

                logger.info("Chargement faster-whisper (%s sur %s/%s)...", wanted_model, wanted_device, compute)
                t0 = time.perf_counter()
                self._model = WhisperModel(
                    wanted_model,
                    device=wanted_device,
                    compute_type=compute,
                    cpu_threads=8,
                )
                self._loaded_model_name = wanted_model
                self._loaded_device = wanted_device
                self._state = "ready"
                logger.info("faster-whisper prêt en %.2fs", time.perf_counter() - t0)
                return self._model
            except Exception as exc:
                self._state = "error"
                self._last_error = str(exc)
                logger.exception("Erreur chargement faster-whisper: %s", exc)
                raise

    def _convert_to_wav_16k(self, src_path: Path, dst_path: Path) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(dst_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg conversion échouée: {res.stderr.strip()}")

    def _transcribe_sync(self, audio_bytes: bytes, suffix: str, context_vocab: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        model = self._ensure_model()

        with tempfile.TemporaryDirectory(prefix="chroniques_stt_") as tmp:
            tmp_dir = Path(tmp)
            raw_path = tmp_dir / f"input{suffix or '.webm'}"
            wav_path = tmp_dir / "audio_16k.wav"
            raw_path.write_bytes(audio_bytes)
            self._convert_to_wav_16k(raw_path, wav_path)

            prompt = (
                f"Partie de jeu de rôle en français. Noms propres possibles : {context_vocab}."
                if context_vocab
                else "Partie de jeu de rôle en français."
            )
            segments, info = model.transcribe(
                str(wav_path),
                language=settings.get("stt_language", "fr"),
                beam_size=3,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 350},
                initial_prompt=prompt,
            )
            parts = [seg.text.strip() for seg in segments if seg.text and seg.text.strip()]
            text = " ".join(parts).strip()

        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "text": text,
            "language": getattr(info, "language", "fr"),
            "duration": round(float(getattr(info, "duration", 0.0)), 2),
            "elapsed_sec": elapsed,
        }

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.webm", context_vocab: str = "") -> dict[str, Any]:
        suffix = Path(filename or "voice.webm").suffix or ".webm"
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._transcribe_sync, audio_bytes, suffix, context_vocab)

    async def warmup(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._ensure_model)
        return self.status()


stt_service = STTService()
