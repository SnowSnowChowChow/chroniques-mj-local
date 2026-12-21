"""Mémoire épisodique vectorielle (RAG local) via Ollama embeddinggemma-2:270m."""
from __future__ import annotations

import logging
import re
from typing import Any

import httpx
import numpy as np

from .config import settings
from .database import Database

logger = logging.getLogger("chroniques.memory")


def _vec_to_blob(vec: list[float]) -> bytes:
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 1e-8:
        arr = arr / norm
    return arr.tobytes()


def _blob_to_vec(blob: bytes | None) -> np.ndarray | None:
    if not blob:
        return None
    try:
        return np.frombuffer(blob, dtype=np.float32)
    except Exception:
        return None


def _lexical_overlap(query: str, text: str) -> float:
    q_words = set(re.findall(r"[a-zà-ÿ0-9]{3,}", query.lower()))
    t_words = set(re.findall(r"[a-zà-ÿ0-9]{3,}", text.lower()))
    if not q_words or not t_words:
        return 0.0
    return len(q_words & t_words) / max(1, len(q_words))


class MemoryManager:
    """Indexe et retrouve les souvenirs des PNJ, lieux et événements clés."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def _embed(self, text: str) -> list[float] | None:
        url = f"{settings.get('ollama_url').rstrip('/')}/api/embed"
        model = settings.get("embed_model", "embeddinggemma-2:270m")
        try:
            async with httpx.AsyncClient(timeout=1.8) as client:
                # num_gpu=0 garde 100% de la VRAM libre pour Qwen4 + FasterQwen3TTS (Ryzen 9800X3D = ~15ms)
                resp = await client.post(
                    url,
                    json={"model": model, "input": text, "options": {"num_gpu": 0}},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    embs = data.get("embeddings")
                    if embs and isinstance(embs, list) and embs[0]:
                        return embs[0]
                    emb = data.get("embedding")
                    if emb:
                        return emb
        except Exception as exc:
            logger.debug("Embedding Ollama indisponible (fallback lexical): %s", exc)
        return None

    async def remember(
        self,
        campaign_id: str,
        content: str,
        entity_id: str = "",
        kind: str = "event",
        importance: int = 3,
    ) -> str:
        clean = (content or "").strip()
        if not clean:
            return ""
        vec = await self._embed(clean)
        blob = _vec_to_blob(vec) if vec else None
        return self.db.add_memory(
            campaign_id=campaign_id,
            content=clean,
            entity_id=entity_id,
            kind=kind,
            importance=importance,
            embedding_blob=blob,
        )

    async def recall(
        self,
        campaign_id: str,
        query: str,
        entity_ids: list[str] | None = None,
        top_k: int = 6,
    ) -> list[dict[str, Any]]:
        rows = self.db.list_memories(campaign_id)
        if not rows:
            return []

        # Fast-path : s'il y a peu de souvenirs, inutile d'attendre un appel d'embedding réseau
        if len(rows) <= top_k:
            return [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "entity_id": r["entity_id"],
                    "content": r["content"],
                    "importance": r["importance"],
                    "score": 1.0,
                }
                for r in rows
            ]

        q_vec_list = await self._embed(query)
        q_vec = None
        if q_vec_list:
            arr = np.asarray(q_vec_list, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 1e-8:
                q_vec = arr / norm

        entity_set = set(entity_ids or [])
        scored: list[tuple[float, dict[str, Any]]] = []

        for row in rows:
            sim = 0.0
            r_vec = _blob_to_vec(row.get("embedding_blob"))
            if q_vec is not None and r_vec is not None and r_vec.shape == q_vec.shape:
                sim = float(np.dot(q_vec, r_vec))
            else:
                sim = _lexical_overlap(query, row["content"])

            # Bonus léger si souvenir lié à un PNJ ou lieu présent + importance
            bonus = 0.12 if (row.get("entity_id") and row["entity_id"] in entity_set) else 0.0
            bonus += 0.03 * int(row.get("importance", 3))
            score = sim + bonus
            scored.append((score, row))

        scored.sort(key=lambda x: x[0], reverse=True)
        results: list[dict[str, Any]] = []
        for score, r in scored[:top_k]:
            results.append(
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "entity_id": r["entity_id"],
                    "content": r["content"],
                    "importance": r["importance"],
                    "score": round(score, 3),
                }
            )
        return results
