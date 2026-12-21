"""Service de synthèse vocale cinéma multi-personnages sur GPU (FasterQwen3TTS CUDA Graphs).

Accéléré par CUDA Graphs (`faster-qwen3-tts`) + `bfloat16` + SDPA sur RTX 5070 :
- Qwen3-TTS-12Hz-0.6B-CustomVoice (9 voix distinctes + direction émotionnelle en français)
- Qwen3-TTS-12Hz-0.6B-Base (clonage vocal zero-shot avec sample .wav par PNJ)
- Streaming phrase-par-phrase : la 1re phrase est envoyée aux enceintes dès qu'elle est prête
  pendant que le GPU génère déjà la phrase suivante.
- Effets audio FFmpeg optionnels (narrateur cinéma, nain grave, monstre, gobelin, spectre, radio).
"""
from __future__ import annotations

import asyncio
import base64
import gc
import hashlib
import logging
import re
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np
import soundfile as sf

from .config import AUDIO_CACHE_DIR, VOICE_FX_PRESETS, VOICE_SPEAKERS, VOICES_DIR, settings
from .voice_bank import voice_bank

logger = logging.getLogger("chroniques.tts")

VALID_SPEAKERS = {v["id"] for v in VOICE_SPEAKERS}


def _clean_text_for_tts(text: str) -> str:
    cleaned = re.sub(r"[*_`#<>]", "", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_sentences_for_streaming(text: str, max_chars: int = 145) -> list[str]:
    """Découpe en phrases individuelles courtes pour réduire au minimum la latence avant la 1re voix."""
    clean = _clean_text_for_tts(text)
    if not clean:
        return []
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", clean) if s.strip()]
    if not raw_sentences:
        return [clean]

    # Fusionner uniquement les tout petits fragments (< 28 caractères, ex: "Hé !" + phrase suivante)
    chunks: list[str] = []
    for s in raw_sentences:
        if chunks and len(chunks[-1]) < 28 and len(chunks[-1]) + len(s) + 1 <= max_chars:
            chunks[-1] = f"{chunks[-1]} {s}"
        elif len(s) <= max_chars:
            chunks.append(s)
        else:
            # Couper proprement sur une virgule ou un espace si phrase très longue
            sub_parts = re.split(r"(?<=[,;:])\s+", s)
            buf = ""
            for p in sub_parts:
                if len(buf) + len(p) + 1 <= max_chars:
                    buf = f"{buf} {p}".strip()
                else:
                    if buf:
                        chunks.append(buf)
                    buf = p
            if buf:
                chunks.append(buf)
    return chunks or [clean]


def _voice_revision(bank_vid: str) -> str:
    if not bank_vid:
        return ""
    path = (voice_bank.get(bank_vid) or {}).get("npz_path")
    return str(Path(path).stat().st_mtime_ns) if path and Path(path).is_file() else ""


class TTSService:
    """Moteur Qwen3-TTS GPU accéléré par CUDA Graphs avec streaming phrase-par-phrase."""

    def __init__(self) -> None:
        self._model: Any = None
        self._backend_name: str = ""  # "faster_cuda_graphs" | "qwen_tts_standard"
        self._loaded_mode: str = ""
        self._graph_warmed: bool = False
        self._state: str = "idle"  # idle | loading | ready | error | browser_only
        self._last_error: str = ""
        self._vram_mb: int = 0
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")

    def status(self) -> dict[str, Any]:
        engine = settings.get("tts_engine", "qwen3_bank" if voice_bank.has_ready_bank() else "qwen3_custom")
        return {
            "enabled": bool(settings.get("tts_enabled", True)),
            "engine": engine,
            "backend": self._backend_name,
            "state": "browser_only" if engine == "browser" else self._state,
            "loaded_mode": self._loaded_mode,
            "vram_allocated_mb": self._vram_mb,
            "bank_voices_count": len([v for v in voice_bank.list_voices() if v.get("locked")]),
            "error": self._last_error,
        }

    def unload(self) -> None:
        with self._lock:
            if self._model is not None:
                del self._model
                self._model = None
                self._loaded_mode = ""
                self._backend_name = ""
                self._graph_warmed = False
                gc.collect()
                try:
                    import torch

                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
                self._vram_mb = 0
                self._state = "idle"

    def _ensure_model(self, mode: str) -> Any:
        # "qwen3_bank" et "qwen3_clone" utilisent tous deux le même modèle Qwen3-TTS-12Hz-0.6B-Base
        normalized_mode = "qwen3_clone" if mode in ("qwen3_bank", "qwen3_clone") else "qwen3_custom"
        with self._lock:
            if self._model is not None and self._loaded_mode == normalized_mode:
                return self._model

            if self._model is not None:
                del self._model
                self._model = None
                self._graph_warmed = False
                gc.collect()

            self._state = "loading"
            self._last_error = ""
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

                device = settings.get("tts_device", "cuda:0")
                use_cuda = device.startswith("cuda") and torch.cuda.is_available()
                if not use_cuda:
                    device = "cpu"
                dtype = torch.bfloat16 if (use_cuda and torch.cuda.is_bf16_supported()) else torch.float32

                model_id = (
                    settings.get("tts_model_clone", "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
                    if normalized_mode == "qwen3_clone"
                    else settings.get("tts_model_custom", "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
                )

                logger.info("Chargement %s sur %s (%s)...", model_id, device, dtype)
                t0 = time.perf_counter()

                # Priorité au backend accéléré CUDA Graphs (faster-qwen3-tts)
                loaded = False
                if use_cuda:
                    try:
                        from faster_qwen3_tts import FasterQwen3TTS

                        self._model = FasterQwen3TTS.from_pretrained(
                            model_id,
                            device="cuda",
                            dtype=dtype,
                            attn_implementation="sdpa",
                        )
                        self._backend_name = "faster_cuda_graphs"
                        loaded = True
                    except Exception as exc:
                        logger.warning("FasterQwen3TTS indisponible (%s), repli sur Qwen3TTSModel standard.", exc)

                if not loaded:
                    from qwen_tts import Qwen3TTSModel

                    load_kwargs: dict[str, Any] = {"device_map": device, "dtype": dtype}
                    if use_cuda:
                        load_kwargs["attn_implementation"] = "sdpa"
                    try:
                        self._model = Qwen3TTSModel.from_pretrained(model_id, **load_kwargs)
                    except Exception:
                        load_kwargs.pop("attn_implementation", None)
                        self._model = Qwen3TTSModel.from_pretrained(model_id, **load_kwargs)
                    self._backend_name = "qwen_tts_standard"

                self._loaded_mode = normalized_mode
                self._state = "ready"
                if torch.cuda.is_available():
                    self._vram_mb = int(torch.cuda.memory_allocated() / (1024 * 1024))
                logger.info(
                    "Qwen3-TTS (%s) prêt en %.2fs (VRAM PyTorch: %d Mo)",
                    self._backend_name,
                    time.perf_counter() - t0,
                    self._vram_mb,
                )
                return self._model
            except Exception as exc:
                self._state = "error"
                self._last_error = str(exc)
                logger.exception("Erreur chargement Qwen3-TTS: %s", exc)
                raise

    def _apply_ffmpeg_fx(self, in_wav: Path, out_wav: Path, fx_key: str) -> Path:
        preset = VOICE_FX_PRESETS.get(fx_key or "none")
        flt = preset["ffmpeg"] if preset else ""
        if not flt:
            return in_wav
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(in_wav),
            "-af",
            flt,
            str(out_wav),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if res.returncode == 0 and out_wav.exists():
            return out_wav
        logger.warning("Effet audio FFmpeg '%s' ignoré: %s", fx_key, res.stderr.strip())
        return in_wav

    def _synthesize_single_chunk_sync(
        self,
        chunk: str,
        speaker: str = "Ryan",
        instruct: str = "",
        fx: str = "none",
        ref_audio: str = "",
        ref_text: str = "",
    ) -> dict[str, Any]:
        """Synthétise UNE phrase/segment court en un fichier WAV prêt à jouer immédiatement."""
        clean = _clean_text_for_tts(chunk)
        if not clean:
            return {"audio_url": "", "engine": "empty", "elapsed_sec": 0.0}

        if not settings.get("tts_enabled", True):
            return {"audio_url": "", "engine": "disabled", "elapsed_sec": 0.0}

        engine = settings.get("tts_engine", "qwen3_bank" if voice_bank.has_ready_bank() else "qwen3_custom")
        if engine == "browser":
            return {"audio_url": "", "engine": "browser", "elapsed_sec": 0.0}

        has_ref_file = bool(ref_audio and Path(ref_audio).exists())
        bank_vid = ""
        if engine == "qwen3_bank" and voice_bank.has_ready_bank() and not has_ref_file:
            bank_vid = voice_bank.resolve_voice_id(speaker)
            actual_mode = "qwen3_bank"
            sp = bank_vid
        elif engine in ("qwen3_clone", "qwen3_bank") and has_ref_file:
            actual_mode = "qwen3_clone"
            sp = speaker
        else:
            actual_mode = "qwen3_custom"
            sp = speaker if speaker in VALID_SPEAKERS else "Ryan"

        cache_sig = hashlib.sha1(
            f"v4|{actual_mode}|{sp}|{instruct}|{fx}|{ref_audio}{_voice_revision(bank_vid)}|{clean}".encode("utf-8")
        ).hexdigest()[:16]
        final_wav = AUDIO_CACHE_DIR / f"tts_{cache_sig}.wav"
        if final_wav.exists() and final_wav.stat().st_size > 1000:
            return {
                "audio_url": f"/audio/{final_wav.name}",
                "engine": actual_mode,
                "backend": self._backend_name,
                "speaker": sp,
                "fx": fx,
                "cached": True,
                "elapsed_sec": 0.0,
            }

        t0 = time.perf_counter()
        try:
            import torch

            model = self._ensure_model(actual_mode)
            est_max_tokens = max(84, min(360, int(len(clean) * 1.45) + 64))
            dtype = torch.bfloat16 if (torch.cuda.is_available() and torch.cuda.is_bf16_supported()) else torch.float32

            with torch.inference_mode():
                if actual_mode == "qwen3_bank":
                    vcp, bank_ref_text = voice_bank.load_voice_clone_prompt(bank_vid, device="cuda", dtype=dtype)
                    if vcp is not None:
                        wavs, sr = model.generate_voice_clone(
                            text=clean,
                            language="French",
                            ref_text=bank_ref_text,
                            voice_clone_prompt=vcp,
                            non_streaming_mode=True,
                            max_new_tokens=est_max_tokens,
                            temperature=0.45,
                            top_k=20,
                            top_p=0.82,
                            repetition_penalty=1.08,
                        )
                    else:
                        entry = voice_bank.get(bank_vid) or {}
                        wavs, sr = model.generate_voice_clone(
                            text=clean,
                            language="French",
                            ref_audio=str(entry.get("wav_path", "")),
                            ref_text=entry.get("ref_text") or "Bonjour, ceci est ma voix de référence.",
                            non_streaming_mode=True,
                            max_new_tokens=est_max_tokens,
                            temperature=0.45,
                            top_k=20,
                            top_p=0.82,
                            repetition_penalty=1.08,
                        )
                elif actual_mode == "qwen3_clone":
                    wavs, sr = model.generate_voice_clone(
                        text=clean,
                        language="French",
                        ref_audio=str(ref_audio),
                        ref_text=ref_text or "Bonjour, ceci est ma voix de référence.",
                        non_streaming_mode=True,
                        max_new_tokens=est_max_tokens,
                        temperature=0.45,
                        top_k=20,
                        top_p=0.82,
                        repetition_penalty=1.08,
                    )
                else:
                    kwargs: dict[str, Any] = {
                        "text": clean,
                        "language": "French",
                        "speaker": sp,
                        "max_new_tokens": est_max_tokens,
                        "temperature": 0.45,
                        "top_k": 20,
                        "top_p": 0.82,
                        "repetition_penalty": 1.08,
                    }
                    if instruct and instruct.strip():
                        kwargs["instruct"] = instruct.strip()
                    wavs, sr = model.generate_custom_voice(**kwargs)

            sample_rate = int(sr)
            audio = np.asarray(wavs[0], dtype=np.float32)
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            if peak > 0.98:
                audio = audio * (0.95 / peak)

            raw_wav = AUDIO_CACHE_DIR / f"raw_{cache_sig}.wav"
            sf.write(str(raw_wav), audio, sample_rate)

            if fx and fx != "none":
                out = self._apply_ffmpeg_fx(raw_wav, final_wav, fx)
                if out != raw_wav:
                    raw_wav.unlink(missing_ok=True)
                else:
                    raw_wav.rename(final_wav)
            else:
                raw_wav.replace(final_wav)

            if torch.cuda.is_available():
                self._vram_mb = int(torch.cuda.memory_allocated() / (1024 * 1024))

            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "audio_url": f"/audio/{final_wav.name}",
                "engine": actual_mode,
                "backend": self._backend_name,
                "speaker": sp,
                "fx": fx,
                "cached": False,
                "elapsed_sec": elapsed,
            }
        except Exception as exc:
            logger.exception("Synthèse Qwen3-TTS échouée, fallback navigateur: %s", exc)
            self._last_error = str(exc)
            return {
                "audio_url": "",
                "engine": "browser",
                "error": str(exc),
                "elapsed_sec": round(time.perf_counter() - t0, 2),
            }

    async def synthesize(
        self,
        text: str,
        speaker: str = "Ryan",
        instruct: str = "",
        fx: str = "none",
        ref_audio: str = "",
        ref_text: str = "",
    ) -> dict[str, Any]:
        """Synthèse simple (utilisée pour les tests vocaux et phrases courtes)."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor,
            self._synthesize_single_chunk_sync,
            text,
            speaker,
            instruct,
            fx,
            ref_audio,
            ref_text,
        )

    async def synthesize_streaming(
        self,
        text: str,
        speaker: str = "Ryan",
        instruct: str = "",
        fx: str = "none",
        ref_audio: str = "",
        ref_text: str = "",
        on_chunk: Callable[[int, str, dict[str, Any]], Awaitable[None]] | None = None,
    ) -> list[dict[str, Any]]:
        """Synthétise phrase par phrase et appelle `on_chunk` dès que chaque phrase est prête !"""
        sentences = split_sentences_for_streaming(text, max_chars=145)
        if not sentences:
            return []

        results: list[dict[str, Any]] = []
        loop = asyncio.get_running_loop()
        for idx, sentence in enumerate(sentences):
            res = await loop.run_in_executor(
                self._executor,
                self._synthesize_single_chunk_sync,
                sentence,
                speaker,
                instruct,
                fx,
                ref_audio,
                ref_text,
            )
            results.append(res)
            if on_chunk:
                await on_chunk(idx, sentence, res)
            # En cas de bascule navigateur/erreur, inutile de découper davantage
            if res.get("engine") in ("browser", "disabled", "empty"):
                break
        return results

    async def stream_utterance_pcm(
        self,
        text: str,
        speaker: str = "Ryan",
        instruct: str = "",
        fx: str = "none",
        ref_audio: str = "",
        ref_text: str = "",
        on_pcm_chunk: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Streaming audio sub-seconde (~0.33s avant le 1er paquet 0.8s PCM16) via FasterQwen3TTS."""
        clean = _clean_text_for_tts(text)
        if not clean:
            return {"audio_url": "", "engine": "empty", "elapsed_sec": 0.0, "first_chunk_sec": 0.0}

        if not settings.get("tts_enabled", True):
            return {"audio_url": "", "engine": "disabled", "elapsed_sec": 0.0, "first_chunk_sec": 0.0}

        engine = settings.get("tts_engine", "qwen3_bank" if voice_bank.has_ready_bank() else "qwen3_custom")
        if engine == "browser":
            return {"audio_url": "", "engine": "browser", "elapsed_sec": 0.0, "first_chunk_sec": 0.0}

        has_ref_file = bool(ref_audio and Path(ref_audio).exists())
        bank_vid = ""
        if engine == "qwen3_bank" and voice_bank.has_ready_bank() and not has_ref_file:
            bank_vid = voice_bank.resolve_voice_id(speaker)
            actual_mode = "qwen3_bank"
            sp = bank_vid
        elif engine in ("qwen3_clone", "qwen3_bank") and has_ref_file:
            actual_mode = "qwen3_clone"
            sp = speaker
        else:
            actual_mode = "qwen3_custom"
            sp = speaker if speaker in VALID_SPEAKERS else "Ryan"

        chunk_tokens = max(6, min(20, int(settings.get("tts_stream_chunk_tokens", 10))))
        utterance_id = uuid.uuid4().hex[:10]

        cache_sig = hashlib.sha1(
            f"v4s|{actual_mode}|{sp}|{instruct}|{fx}|{ref_audio}{_voice_revision(bank_vid)}|{clean}".encode("utf-8")
        ).hexdigest()[:16]
        final_wav = AUDIO_CACHE_DIR / f"tts_{cache_sig}.wav"

        # Si déjà en cache disque, renvoyer immédiatement le WAV (quasi 0 ms)
        if final_wav.exists() and final_wav.stat().st_size > 1000:
            try:
                data_np, sr = sf.read(str(final_wav), dtype="float32")
                if data_np.ndim > 1:
                    data_np = data_np.mean(axis=1)
                pcm16 = (np.clip(data_np, -0.98, 0.98) * 32767.0).astype("<i2").tobytes()
                if on_pcm_chunk:
                    await on_pcm_chunk(
                        {
                            "utterance_id": utterance_id,
                            "chunk_index": 0,
                            "sr": int(sr),
                            "pcm_b64": base64.b64encode(pcm16).decode("ascii"),
                            "fx": fx,
                            "is_final": True,
                            "elapsed_sec": 0.0,
                        }
                    )
                return {
                    "audio_url": f"/audio/{final_wav.name}",
                    "engine": actual_mode,
                    "backend": self._backend_name,
                    "speaker": sp,
                    "fx": fx,
                    "cached": True,
                    "streamed": True,
                    "elapsed_sec": 0.0,
                    "first_chunk_sec": 0.0,
                }
            except Exception:
                pass

        loop = asyncio.get_running_loop()
        pcm_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        result_box: dict[str, Any] = {}

        def _worker() -> None:
            t0 = time.perf_counter()
            first_chunk_sec = 0.0
            all_chunks: list[np.ndarray] = []
            sample_rate = 24000
            try:
                import torch

                model = self._ensure_model(actual_mode)
                est_max_tokens = max(84, min(420, int(len(clean) * 1.45) + 64))
                dtype = torch.bfloat16 if (torch.cuda.is_available() and torch.cuda.is_bf16_supported()) else torch.float32

                use_true_stream = (
                    self._backend_name == "faster_cuda_graphs"
                    and (
                        (actual_mode in ("qwen3_bank", "qwen3_clone") and hasattr(model, "generate_voice_clone_streaming"))
                        or (actual_mode == "qwen3_custom" and hasattr(model, "generate_custom_voice_streaming"))
                    )
                )

                if use_true_stream:
                    with torch.inference_mode():
                        if actual_mode == "qwen3_bank":
                            vcp, bank_ref_text = voice_bank.load_voice_clone_prompt(bank_vid, device="cuda", dtype=dtype)
                            if vcp is not None:
                                gen = model.generate_voice_clone_streaming(
                                    text=clean,
                                    language="French",
                                    ref_text=bank_ref_text,
                                    voice_clone_prompt=vcp,
                                    non_streaming_mode=True,
                                    max_new_tokens=est_max_tokens,
                                    temperature=0.45,
                                    top_k=20,
                                    top_p=0.82,
                                    repetition_penalty=1.08,
                                    chunk_size=chunk_tokens,
                                )
                            else:
                                entry = voice_bank.get(bank_vid) or {}
                                gen = model.generate_voice_clone_streaming(
                                    text=clean,
                                    language="French",
                                    ref_audio=str(entry.get("wav_path", "")),
                                    ref_text=entry.get("ref_text") or "Bonjour, ceci est ma voix de référence.",
                                    non_streaming_mode=True,
                                    max_new_tokens=est_max_tokens,
                                    temperature=0.45,
                                    top_k=20,
                                    top_p=0.82,
                                    repetition_penalty=1.08,
                                    chunk_size=chunk_tokens,
                                )
                        elif actual_mode == "qwen3_clone":
                            gen = model.generate_voice_clone_streaming(
                                text=clean,
                                language="French",
                                ref_audio=str(ref_audio),
                                ref_text=ref_text or "Bonjour, ceci est ma voix de référence.",
                                non_streaming_mode=True,
                                max_new_tokens=est_max_tokens,
                                temperature=0.45,
                                top_k=20,
                                top_p=0.82,
                                repetition_penalty=1.08,
                                chunk_size=chunk_tokens,
                            )
                        else:
                            kwargs: dict[str, Any] = {
                                "text": clean,
                                "language": "French",
                                "speaker": sp,
                                "max_new_tokens": est_max_tokens,
                                "temperature": 0.45,
                                "top_k": 20,
                                "top_p": 0.82,
                                "repetition_penalty": 1.08,
                                "chunk_size": chunk_tokens,
                            }
                            if instruct and instruct.strip():
                                kwargs["instruct"] = instruct.strip()
                            gen = model.generate_custom_voice_streaming(**kwargs)

                        c_idx = 0
                        for chunk_np, sr, meta in gen:
                            arr = np.asarray(chunk_np, dtype=np.float32).reshape(-1)
                            if arr.size == 0:
                                continue
                            sample_rate = int(sr)
                            arr = np.clip(arr, -0.98, 0.98)
                            # Micro fondu d'entrée 5ms sur le 1er paquet pour éviter tout clic
                            if c_idx == 0 and arr.size > 120:
                                fade = np.linspace(0.0, 1.0, 120, dtype=np.float32)
                                arr = arr.copy()
                                arr[:120] *= fade
                            all_chunks.append(arr)
                            pcm16 = (arr * 32767.0).astype("<i2").tobytes()
                            dt = round(time.perf_counter() - t0, 3)
                            if c_idx == 0:
                                first_chunk_sec = dt
                            is_final = bool((meta or {}).get("is_final", False))
                            loop.call_soon_threadsafe(
                                pcm_queue.put_nowait,
                                {
                                    "utterance_id": utterance_id,
                                    "chunk_index": c_idx,
                                    "sr": sample_rate,
                                    "pcm_b64": base64.b64encode(pcm16).decode("ascii"),
                                    "fx": fx,
                                    "is_final": is_final,
                                    "elapsed_sec": dt,
                                },
                            )
                            c_idx += 1

                    # Sauvegarder le WAV complet en cache pour le bouton Réécouter
                    audio_url = ""
                    if all_chunks:
                        full_audio = np.concatenate(all_chunks)
                        raw_wav = AUDIO_CACHE_DIR / f"raw_{cache_sig}.wav"
                        sf.write(str(raw_wav), full_audio, sample_rate)
                        if fx and fx != "none":
                            out = self._apply_ffmpeg_fx(raw_wav, final_wav, fx)
                            if out != raw_wav:
                                raw_wav.unlink(missing_ok=True)
                            else:
                                raw_wav.rename(final_wav)
                        else:
                            raw_wav.replace(final_wav)
                        audio_url = f"/audio/{final_wav.name}"

                    if torch.cuda.is_available():
                        self._vram_mb = int(torch.cuda.memory_allocated() / (1024 * 1024))
                    result_box.update(
                        {
                            "audio_url": audio_url,
                            "engine": actual_mode,
                            "backend": self._backend_name,
                            "speaker": sp,
                            "fx": fx,
                            "cached": False,
                            "streamed": True,
                            "elapsed_sec": round(time.perf_counter() - t0, 3),
                            "first_chunk_sec": first_chunk_sec,
                        }
                    )
                else:
                    # Repli propre sur synthèse bloc si backend standard sans streaming
                    res = self._synthesize_single_chunk_sync(clean, sp, instruct, fx, ref_audio, ref_text)
                    res["streamed"] = False
                    res["first_chunk_sec"] = res.get("elapsed_sec", 0.0)
                    result_box.update(res)
            except Exception as exc:
                logger.exception("Erreur streaming Qwen3-TTS, fallback navigateur: %s", exc)
                self._last_error = str(exc)
                result_box.update(
                    {
                        "audio_url": "",
                        "engine": "browser",
                        "streamed": False,
                        "error": str(exc),
                        "elapsed_sec": round(time.perf_counter() - t0, 3),
                        "first_chunk_sec": round(time.perf_counter() - t0, 3),
                    }
                )
            finally:
                loop.call_soon_threadsafe(pcm_queue.put_nowait, None)

        fut = loop.run_in_executor(self._executor, _worker)

        while True:
            pkt = await pcm_queue.get()
            if pkt is None:
                break
            if on_pcm_chunk:
                await on_pcm_chunk(pkt)

        await fut
        return result_box

    def _warmup_sync(self) -> None:
        engine = settings.get("tts_engine", "qwen3_bank" if voice_bank.has_ready_bank() else "qwen3_custom")
        if engine == "browser":
            return
        voice_bank.reload()
        actual_mode = "qwen3_bank" if (engine == "qwen3_bank" and voice_bank.has_ready_bank()) else engine
        model = self._ensure_model(actual_mode)
        # Capture les CUDA Graphs dès le préchauffage sur une mini phrase en mode streaming
        if not self._graph_warmed and self._backend_name == "faster_cuda_graphs":
            try:
                import torch

                t0 = time.perf_counter()
                dtype = torch.bfloat16 if (torch.cuda.is_available() and torch.cuda.is_bf16_supported()) else torch.float32
                chunk_tokens = int(settings.get("tts_stream_chunk_tokens", 10))
                if actual_mode == "qwen3_bank" and voice_bank.has_ready_bank() and hasattr(model, "generate_voice_clone_streaming"):
                    vcp, rtxt = voice_bank.load_voice_clone_prompt("narrateur_cinema", device="cuda", dtype=dtype)
                    if vcp is not None:
                        for _ in model.generate_voice_clone_streaming(
                            text="Prêt.",
                            language="French",
                            ref_text=rtxt,
                            voice_clone_prompt=vcp,
                            non_streaming_mode=True,
                            max_new_tokens=24,
                            chunk_size=chunk_tokens,
                        ):
                            pass
                        self._graph_warmed = True
                        logger.info("CUDA Graphs Banque FR (0.6B-Base) préchauffés en %.2fs !", time.perf_counter() - t0)
                elif actual_mode == "qwen3_custom" and hasattr(model, "generate_custom_voice_streaming"):
                    for _ in model.generate_custom_voice_streaming(
                        text="Prêt.",
                        language="French",
                        speaker="Ryan",
                        instruct="Calme.",
                        max_new_tokens=24,
                        chunk_size=chunk_tokens,
                    ):
                        pass
                    self._graph_warmed = True
                    logger.info("CUDA Graphs CustomVoice préchauffés en %.2fs !", time.perf_counter() - t0)
            except Exception as exc:
                logger.warning("Warmup CUDA graph ignoré: %s", exc)

    def extract_bank_voice_sync(self, voice_id: str, wav_path: Path, ref_text: str) -> Path:
        """Extrait et verrouille en `.npz` une nouvelle voix personnalisée (ex. importée depuis VoiceStudio)."""
        model = self._ensure_model("qwen3_bank")
        ref_audio_input = model._load_ref_audio_with_silence(wav_path, silence_secs=0.5)
        prompt_items = model.model.create_voice_clone_prompt(ref_audio=ref_audio_input, ref_text=ref_text)
        vcp = model.model._prompt_items_to_voice_clone_prompt(prompt_items)
        out_npz = voice_bank.save_extracted_prompt(
            voice_id=voice_id,
            ref_code=vcp["ref_code"][0],
            ref_spk_embedding=vcp["ref_spk_embedding"][0],
            ref_text=ref_text,
        )
        voice_bank.save_index()
        return out_npz

    async def extract_bank_voice(self, voice_id: str, wav_path: Path, ref_text: str) -> Path:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self.extract_bank_voice_sync, voice_id, wav_path, ref_text)

    async def warmup(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._warmup_sync)
        return self.status()

    def list_voice_samples(self) -> list[str]:
        return sorted([p.name for p in VOICES_DIR.glob("*.wav")])


tts_service = TTSService()
