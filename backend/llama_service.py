"""Le MJ : Qwen 4 dans llama-server (MoE hybride RTX 5070 + RAM), et lui seul.

Aucun autre modèle ne prend sa place. S'il ne démarre pas, `ModelDown` dit pourquoi (`llm_health`) et la table est prévenue.

Lance et supervise `data/llama_cpp/llama-server.exe` avec :
- Partage automatique VRAM / RAM (`--fit on --fit-target 4900`) qui garde la place de la voix.
- Prefix KV-caching (`-np 1 -c 16384 -fa on --cache-type-k q8_0 --cache-type-v q8_0`).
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
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx

from . import llm_health
from .config import DATA_DIR, GM_MODEL, LLAMA_CPP_DIR, LLM_OFF, discover_gguf_models, settings

logger = logging.getLogger("chroniques.llm")


DOWN = "Le MJ (Qwen 4) ne démarre pas. "


class ModelDown(RuntimeError):
    """Le MJ ne répond pas. Le texte dit pourquoi et s'affiche tel quel."""


class LlamaServerManager:
    """Supervise le processus local `llama-server.exe` et expose une API streaming unifiée."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._log_file: Any = None
        self._loaded_model_path: str = ""
        self._loaded_port: int = 8089
        self._state: str = "idle"  # idle | loading | ready | error
        self._last_error: str = ""
        self._lock = asyncio.Lock()
        self._infer_lock = asyncio.Lock()
        self._notice: str = ""  # le MJ marche, mais au ralenti
        self._told: str = ""
        self._watch: asyncio.Task[None] | None = None
        self.on_alert: Callable[[str, bool], Awaitable[None]] | None = None  # (texte, bloquant) ; texte vide : tout va bien
        atexit.register(self.stop_sync)

    @property
    def exe_path(self) -> Path:
        return LLAMA_CPP_DIR / "llama-server.exe"

    def available_gguf_models(self) -> list[dict[str, Any]]:
        return discover_gguf_models()

    def active_backend(self) -> str:
        """« llama_cpp », ou « off » quand un test se passe du modèle."""
        return "off" if LLM_OFF else "llama_cpp"

    def _resolve_model_path(self) -> str:
        configured = str(settings.get("llama_model_path", "") or "").strip()
        if configured and GM_MODEL in Path(configured).name.lower() and Path(configured).exists():
            return configured
        models = self.available_gguf_models()
        return models[0]["path"] if models else ""

    def _missing(self) -> str:
        """Fichier absent sans lequel rien ne peut démarrer. Vide si tout est là."""
        if not self.exe_path.exists():
            return "Le moteur llama-server.exe a disparu du dossier du jeu (data/llama_cpp)."
        path = self._resolve_model_path()
        if not path:
            return "Le fichier du modèle est introuvable dans le dossier data/models."
        return llm_health.missing_note(Path(path))

    def active_model_label(self) -> str:
        p = self._resolve_model_path()
        if not p:
            return "Qwen 4 introuvable"
        name = Path(p).stem
        for suf in ("-00001-of-00002", "-00001-of-00003"):
            name = name.replace(suf, "")
        return name

    def status(self) -> dict[str, Any]:
        backend = self.active_backend()
        has_exe = self.exe_path.exists()
        models = self.available_gguf_models()
        if self._proc is not None and self._proc.poll() is not None:
            if self._state == "ready":
                self._state = "idle"
        gone = self._missing() if backend == "llama_cpp" else ""
        return {
            "backend": backend,
            "state": "error" if gone else self._state,
            "online": self._state == "ready" and self._proc is not None and self._proc.poll() is None,
            "has_llama_cpp": has_exe,
            "active_model": self.active_model_label(),
            "llama_model_path": self._resolve_model_path(),
            "port": int(settings.get("llama_server_port", 8089)),
            "fit_target_mb": int(settings.get("llama_fit_target_mb", 4900)),
            "gguf_models": models,
            "error": DOWN + gone if gone else self._last_error,
            "notice": self._notice,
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

    async def _serves(self, port: int, model: str) -> bool:
        """Vrai si le serveur déjà présent sur ce port fait tourner exactement ce modèle (reste d'une session coupée)."""
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                props = (await client.get(f"http://127.0.0.1:{port}/props")).json()
            return Path(str(props.get("model_path") or "?")).name == Path(model).name
        except Exception:
            return False

    async def _alert(self, text: str, blocking: bool) -> None:
        if text == self._told and not blocking:
            return
        self._told = text
        if self.on_alert:
            try:
                await self.on_alert(text, blocking)
            except Exception:
                logger.exception("Table non prévenue")

    def _fail(self, why: str) -> bool:
        self._state = "error"
        self._last_error = DOWN + why
        logger.error(self._last_error)
        return False

    def _log_tail(self) -> str:
        try:
            if self._log_file is not None:
                self._log_file.flush()
            return (DATA_DIR / "llama_server.log").read_text(encoding="utf-8", errors="replace")[-6000:]
        except OSError:
            return ""

    async def ensure_running(self, timeout_s: int = 180) -> bool:
        """Démarre Qwen 4 si nécessaire et attend qu'il réponde. En cas d'échec, cherche la cause et prévient la table."""
        if self.active_backend() != "llama_cpp":
            return False
        ok = await self._start(timeout_s)
        await self._alert(self._notice if ok else self._last_error, not ok)
        return ok

    async def require(self) -> None:
        """À appeler avant de jouer un tour : lève `ModelDown` si le MJ ne peut pas répondre."""
        if self.active_backend() == "llama_cpp" and not await self.ensure_running():
            raise ModelDown(self._last_error)

    async def _start(self, timeout_s: int) -> bool:
        wanted_model = self._resolve_model_path()
        if gone := self._missing():
            return self._fail(gone)

        # Les portraits des héros passent d'abord : la carte ne contient pas le peintre et le MJ à la fois.
        from .hero_art import studio

        await studio.before_llm()
        async with self._lock:
            # Déjà lancé avec le bon modèle ?
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._loaded_model_path == wanted_model
                and await self._is_health_ok(self._loaded_port)
            ):
                self._state, self._last_error = "ready", ""
                return True

            # Si un ancien serveur tourne (autre modèle ou crashé), l'arrêter proprement
            if self._proc is not None:
                await asyncio.to_thread(self.stop_sync)

            port = first = int(settings.get("llama_server_port", 8089))
            while await asyncio.to_thread(llm_health.port_taken, port):
                if await self._serves(port, wanted_model):
                    self._loaded_model_path, self._loaded_port = wanted_model, port
                    self._state, self._last_error = "ready", ""
                    return True
                port += 1  # un autre programme est là : le MJ s'installe sur le port d'à côté
                if port > first + 20:
                    return self._fail(f"Tous les ports de {first} à {first + 20} sont pris. Redémarrez le PC.")
            if port != first:
                logger.warning("Port %d déjà pris par un autre programme : le MJ passe sur le %d.", first, port)

            self._state = "loading"
            self._last_error = ""
            num_ctx = int(settings.get("llm_num_ctx", 16384))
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
                card = await asyncio.to_thread(llm_health.vram_mb)
                ok = await self._launch(cmd, wanted_model, port, timeout_s)
            finally:
                placed.set()
            self._notice = ""
            if ok and card and card[0] < llm_health.ROOMY_VRAM_MB:
                self._watch = asyncio.create_task(self._warn_slow(card[0]))
            return ok

    async def _warn_slow(self, free_mb: int) -> None:
        self._notice = await asyncio.to_thread(llm_health.slow_warning, free_mb)
        logger.warning(self._notice)
        await self._alert(self._notice, False)

    async def _launch(self, cmd: list[str], wanted_model: str, port: int, timeout_s: int) -> bool:
        """Lance le processus et attend qu'il réponde (appelé sous `_lock`)."""
        t0 = time.perf_counter()
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=self._log_file,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            return self._fail(f"Windows refuse de lancer son moteur ({exc.strerror or exc}). L'antivirus l'a peut-être bloqué.")
        self._loaded_model_path = wanted_model
        self._loaded_port = port

        while time.perf_counter() - t0 < timeout_s:
            if self._proc.poll() is not None:
                return self._fail(await asyncio.to_thread(
                    llm_health.why_stopped, self._log_tail(), Path(wanted_model), self._proc.returncode))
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

        why = await asyncio.to_thread(llm_health.why_stopped, self._log_tail(), Path(wanted_model), None, timeout_s)
        await asyncio.to_thread(self.stop_sync)  # à moitié chargé, il garderait la carte pour rien
        return self._fail(why)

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
        """Streame les tokens générés depuis llama-server. Lève `ModelDown` si Qwen 4 ne peut pas répondre."""
        if self.active_backend() != "llama_cpp":
            raise ModelDown("Le MJ est éteint pour ce test.")
        await self.require()
        url = f"http://127.0.0.1:{self._loaded_port}/v1/chat/completions"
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
