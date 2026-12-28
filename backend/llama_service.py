"""Gestionnaire LLM unifié : llama-server (MoE hybride RTX 5070 + RAM) + repli Ollama.

Lance et supervise `data/llama_cpp/llama-server.exe` avec :
- Partage automatique VRAM / RAM (`--fit on --fit-target 3000`) réservant ~3 Go VRAM pour FasterQwen3TTS.
- Prefix KV-caching (`-np 1 -c 8192 -fa on --cache-type-k q8_0 --cache-type-v q8_0`).
- Réflexion accordée demande par demande (`think`, en jetons), jamais transmise au récit ni à la voix.
- Streaming SSE token-par-token (`/v1/chat/completions`) compatible OpenAI.
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from .config import DATA_DIR, LLAMA_CPP_DIR, discover_gguf_models, settings

logger = logging.getLogger("chroniques.llm")


class LlamaServerManager:
    """Supervise le processus local `llama-server.exe` et expose une API streaming unifiée."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._log_file: Any = None
        self._loaded_model_path: str = ""
        self._loaded_port: int = 8089
        self._state: str = "idle"  # idle | loading | ready | error | unavailable
        self._last_error: str = ""
        self._lock = asyncio.Lock()
        self._infer_lock = asyncio.Lock()
        atexit.register(self.stop_sync)

    @property
    def exe_path(self) -> Path:
        return LLAMA_CPP_DIR / "llama-server.exe"

    def available_gguf_models(self) -> list[dict[str, Any]]:
        return discover_gguf_models()

    def active_backend(self) -> str:
        wanted = str(settings.get("llm_backend", "llama_cpp")).lower()
        if wanted == "llama_cpp" and self.exe_path.exists():
            mpath = self._resolve_model_path()
            if mpath and Path(mpath).exists():
                return "llama_cpp"
        return "ollama"

    def _resolve_model_path(self) -> str:
        configured = str(settings.get("llama_model_path", "") or "").strip()
        if configured and Path(configured).exists():
            return configured
        models = self.available_gguf_models()
        return models[0]["path"] if models else ""

    def active_model_label(self) -> str:
        if self.active_backend() == "llama_cpp":
            p = self._resolve_model_path()
            if p:
                name = Path(p).stem
                for suf in ("-00001-of-00002", "-00001-of-00003"):
                    name = name.replace(suf, "")
                return name
            return "GGUF non configuré"
        return str(settings.get("llm_model", "qwen3.5:9b"))

    def status(self) -> dict[str, Any]:
        backend = self.active_backend()
        has_exe = self.exe_path.exists()
        models = self.available_gguf_models()
        if self._proc is not None and self._proc.poll() is not None:
            if self._state == "ready":
                self._state = "idle"
        return {
            "backend": backend,
            "configured_backend": settings.get("llm_backend", "llama_cpp"),
            "state": self._state if has_exe else "unavailable",
            "online": self._state == "ready" and self._proc is not None and self._proc.poll() is None,
            "has_llama_cpp": has_exe,
            "active_model": self.active_model_label(),
            "llama_model_path": self._resolve_model_path(),
            "port": int(settings.get("llama_server_port", 8089)),
            "fit_target_mb": int(settings.get("llama_fit_target_mb", 3000)),
            "gguf_models": models,
            "error": self._last_error,
        }

    def stop_sync(self) -> None:
        proc = self._proc
        self._proc = None
        self._loaded_model_path = ""
        if proc is not None:
            try:
                if proc.poll() is None:
                    logger.info("Arrêt de llama-server (PID %d)...", proc.pid)
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            except Exception:
                pass
        if self._log_file is not None:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None
        if self._state != "unavailable":
            self._state = "idle"

    async def stop(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self.stop_sync)

    async def _is_health_ok(self, port: int) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"http://127.0.0.1:{port}/health")
                return r.status_code == 200
        except Exception:
            return False

    async def ensure_running(self, timeout_s: int = 180) -> bool:
        """Démarre ou redémarre llama-server si nécessaire et attend qu'il réponde sur /health."""
        if self.active_backend() != "llama_cpp":
            return False

        wanted_model = self._resolve_model_path()
        port = int(settings.get("llama_server_port", 8089))
        if not wanted_model or not Path(wanted_model).exists():
            self._state = "error"
            self._last_error = "Aucun modèle GGUF trouvé dans data/models/"
            return False

        # Les portraits des héros passent d'abord : la carte ne contient pas le peintre et le MJ à la fois.
        from .hero_art import studio

        await studio.before_llm()
        async with self._lock:
            # Déjà lancé avec le bon modèle ?
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._loaded_model_path == wanted_model
                and self._loaded_port == port
                and await self._is_health_ok(port)
            ):
                self._state = "ready"
                return True

            # Si un ancien serveur tourne (autre modèle ou crashé), l'arrêter proprement
            if self._proc is not None:
                await asyncio.to_thread(self.stop_sync)

            # Si un llama-server externe écoute déjà sur ce port, vérifier
            if await self._is_health_ok(port):
                self._loaded_model_path = wanted_model
                self._loaded_port = port
                self._state = "ready"
                self._last_error = ""
                return True

            self._state = "loading"
            self._last_error = ""
            num_ctx = int(settings.get("llm_num_ctx", 8192))
            fit_target = int(settings.get("llama_fit_target_mb", 4900))
            threads = int(settings.get("llama_threads", 8))

            cmd = [
                str(self.exe_path),
                "-m", wanted_model,
                "--host", "127.0.0.1",
                "--port", str(port),
                "-c", str(num_ctx),
                "-np", "1",
                "-fa", "on",
                "--cache-type-k", "q8_0",
                "--cache-type-v", "q8_0",
                # Coupée par défaut à chaque demande ; `think` l'accorde aux scènes qui le méritent.
                "--reasoning", "auto",
                "--no-reasoning-preserve",
                "-t", str(threads),
                # Les experts restés en RAM se lisent par gros paquets : contexte lu deux fois plus vite, sans VRAM en plus.
                "-b", "2048",
                "-ub", str(int(settings.get("llama_ubatch", 2048))),
                "--fit", "on",
                "--fit-target", str(fit_target),
            ]
            logger.info("Démarrage llama-server MoE : %s", " ".join(cmd))
            log_path = DATA_DIR / "llama_server.log"
            self._log_file = log_path.open("w", encoding="utf-8", errors="replace")
            # Le modèle se place toujours avant la voix. Dans l'autre ordre, la VRAM déborde : 8 tokens/s au lieu de 55.
            from .tts_service import tts_service

            placed = threading.Event()
            await asyncio.to_thread(tts_service.make_room, placed)
            try:
                return await self._launch(cmd, wanted_model, port, timeout_s)
            finally:
                placed.set()

    async def _launch(self, cmd: list[str], wanted_model: str, port: int, timeout_s: int) -> bool:
        """Lance le processus et attend qu'il réponde (appelé sous `_lock`)."""
        t0 = time.perf_counter()
        self._proc = subprocess.Popen(
            cmd,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._loaded_model_path = wanted_model
        self._loaded_port = port

        while time.perf_counter() - t0 < timeout_s:
            if self._proc.poll() is not None:
                code = self._proc.returncode
                self._state = "error"
                self._last_error = f"llama-server s'est arrêté prématurément (code {code}). Voir data/llama_server.log"
                logger.error(self._last_error)
                return False
            if await self._is_health_ok(port):
                self._state = "ready"
                self._last_error = ""
                logger.info(
                    "llama-server prêt (%s) en %.2fs sur http://127.0.0.1:%d",
                    Path(wanted_model).name,
                    time.perf_counter() - t0,
                    port,
                )
                return True
            await asyncio.sleep(0.5)

        self._state = "error"
        self._last_error = f"Délai dépassé ({timeout_s}s) au chargement de llama-server."
        logger.error(self._last_error)
        return False

    async def warmup(self) -> dict[str, Any]:
        """Précharge llama-server + une mini requête pour chauffer les pages RAM/n-gram."""
        if self.active_backend() != "llama_cpp":
            return self.status()
        ok = await self.ensure_running()
        if ok:
            try:
                out = []
                async for tok in self.stream_chat(
                    system_prompt="Tu es prêt.",
                    user_prompt="Réponds : OK",
                    temperature=0.1,
                    max_tokens=8,
                ):
                    out.append(tok)
            except Exception as exc:
                logger.warning("Warmup ping llama-server ignoré: %s", exc)
        return self.status()

    def is_loaded(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def is_loading(self) -> bool:
        return self._state == "loading"

    def is_busy(self) -> bool:
        return self._infer_lock.locked()

    async def stream_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.78,
        max_tokens: int = 520,
        stop: list[str] | None = None,
        json_mode: bool = False,
        think: int = 0,
        schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        """Streame les tokens générés de façon sérialisée (protège le slot unique -np 1 et le KV-cache)."""
        async with self._infer_lock:
            async for tok in self._stream_chat_unlocked(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                stop=stop,
                json_mode=json_mode,
                think=think,
                schema=schema,
            ):
                yield tok

    async def _stream_chat_unlocked(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.78,
        max_tokens: int = 520,
        stop: list[str] | None = None,
        json_mode: bool = False,
        think: int = 0,
        schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        """Streame les tokens générés depuis llama-server (ou Ollama en repli transparent)."""
        backend = self.active_backend()
        if backend == "llama_cpp":
            ok = await self.ensure_running()
            if ok:
                port = int(settings.get("llama_server_port", 8089))
                url = f"http://127.0.0.1:{port}/v1/chat/completions"
                payload: dict[str, Any] = {
                    "model": "local",
                    "stream": True,
                    "temperature": temperature,
                    "top_p": 0.9,
                    # Mesuré sur les mêmes scènes : une pénalité de répétition pousse ce modèle très compressé vers des mots
                    # anglais ou inventés. Les redites d'un tour à l'autre sont traitées par gm_orchestrator.
                    "min_p": 0.08,
                    "repeat_penalty": 1.0,
                    "presence_penalty": 0.0,
                    "max_tokens": max_tokens + think,
                    "chat_template_kwargs": {"enable_thinking": bool(think)},
                    "thinking_budget_tokens": think,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                if json_mode:
                    payload["response_format"] = {"type": "json_object"}
                if schema:
                    # La grammaire ferme la liste des réponses : le modèle ne peut pas nommer quelqu'un qui n'est pas là.
                    payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "fiche", "strict": True, "schema": schema}}
                if stop:
                    payload["stop"] = stop

                async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0)) as client:
                    async with client.stream("POST", url, json=payload) as resp:
                        resp.raise_for_status()
                        async for raw_line in resp.aiter_lines():
                            if not raw_line or not raw_line.startswith("data:"):
                                continue
                            data_str = raw_line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                obj = json.loads(data_str)
                            except Exception:
                                continue
                            choices = obj.get("choices") or []
                            if choices:
                                delta = choices[0].get("delta") or {}
                                tok = delta.get("content") or ""
                                if tok:
                                    yield tok
                return
            logger.warning("llama-server indisponible (%s), repli sur Ollama.", self._last_error)

        # Repli / Mode Ollama streaming
        url = f"{settings.get('ollama_url').rstrip('/')}/api/chat"
        model = str(settings.get("llm_model", "qwen3.5:9b"))
        num_ctx = int(settings.get("llm_num_ctx", 8192))
        low_model = model.lower()
        is_reasoning = any(k in low_model for k in ("gemma4", "qwen3", "qwen4", "deepseek-r1", "qwq"))

        payload = {
            "model": model,
            "stream": True,
            "options": {
                "temperature": temperature,
                "repeat_penalty": 1.12,
                "num_ctx": num_ctx,
                "num_predict": max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if stop:
            payload["options"]["stop"] = stop
        if json_mode:
            payload["format"] = "json"
        if schema:
            payload["format"] = schema
        if is_reasoning:
            payload["think"] = False

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0)) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    tok = (obj.get("message") or {}).get("content") or ""
                    if tok:
                        yield tok
                    if obj.get("done"):
                        break

    async def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        max_tokens: int = 900,
        json_mode: bool = False,
        think: int = 0,
        schema: dict[str, Any] | None = None,
    ) -> str:
        """Version complète non-streamée (utilisée pour le générateur d'univers ou JSON)."""
        parts: list[str] = []
        async for tok in self.stream_chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=json_mode,
            think=think,
            schema=schema,
        ):
            parts.append(tok)
        return "".join(parts).strip()


llama_service = LlamaServerManager()
