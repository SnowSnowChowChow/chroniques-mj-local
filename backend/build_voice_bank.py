"""Générateur & Compilateur de la Banque de Voix Françaises Verrouillées (`data/voice_bank/`).

Phase 1 : Utilise `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` sur RTX 5070 pour créer 18 voix françaises
          très distinctes (5–8 s, 24 kHz mono, normalisées) + contrôle qualité automatique via
          `faster-whisper` (vérifie la clarté française et capture le `ref_text` exact).
Phase 2 : Charge `Qwen/Qwen3-TTS-12Hz-0.6B-Base`, pré-extrait les empreintes acoustiques ICL
          (`ref_code` + `ref_spk_embedding`) pour les 18 voix et les sauvegarde en `.npz`.
Phase 3 : Vérifie le streaming verrouillé (`generate_voice_clone_streaming` avec `voice_clone_prompt`).
"""
from __future__ import annotations

import argparse
import gc
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database import Database
from backend.voice_bank import ALL_VOICE_PRESETS, VOICE_BANK_DIR, VOICE_BANK_INDEX, VoiceBankManager


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-zà-ÿ0-9]+", (text or "").lower())


def _word_overlap_ratio(expected: str, got: str) -> float:
    ew = _normalize_words(expected)
    gw = set(_normalize_words(got))
    if not ew:
        return 1.0
    hits = sum(1 for w in ew if w in gw)
    return hits / len(ew)


def _estimate_median_f0(audio: np.ndarray, sr: int) -> float:
    """Estime la hauteur vocale médiane (F0 en Hz) par autocorrélation pour vérifier le genre/registre."""
    frame = int(sr * 0.04)
    hop = int(sr * 0.02)
    min_lag = max(1, int(sr / 340))
    max_lag = max(min_lag + 1, int(sr / 65))
    f0s: list[float] = []
    for i in range(0, len(audio) - frame, hop):
        seg = audio[i : i + frame]
        if float(np.sqrt(np.mean(seg * seg))) < 0.03:
            continue
        seg = seg - float(np.mean(seg))
        ac = np.correlate(seg, seg, mode="full")[frame - 1 :]
        if ac[0] <= 1e-8:
            continue
        ac = ac / ac[0]
        win = ac[min_lag:max_lag]
        if win.size == 0:
            continue
        pk = int(np.argmax(win))
        if win[pk] > 0.45:
            f0s.append(sr / (min_lag + pk))
    return float(np.median(f0s)) if f0s else 0.0


def _trim_and_normalize(audio: np.ndarray, sr: int) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    # Retirer les silences trop longs aux extrémités en gardant 80 ms de marge naturelle
    abs_a = np.abs(arr)
    peak = float(np.max(abs_a))
    if peak < 1e-4:
        return arr
    thresh = peak * 0.02
    nz = np.where(abs_a > thresh)[0]
    if nz.size > 0:
        pad = int(sr * 0.08)
        start = max(0, int(nz[0]) - pad)
        end = min(arr.size, int(nz[-1]) + pad)
        arr = arr[start:end]
    # Normaliser proprement à -1.5 dBFS (~0.84)
    peak = float(np.max(np.abs(arr)))
    if peak > 1e-4:
        arr = arr * (0.84 / peak)
    return arr.astype(np.float32)


def generate_french_references(
    force: bool = False,
    only_ids: set[str] | None = None,
    max_attempts: int = 3,
    limit: int = 0,
    start: int = 0,
) -> dict[str, dict[str, Any]]:
    """Phase 1 : Génère les voix françaises (jusqu'à 200) via Qwen3-TTS-1.7B-VoiceDesign + QA Whisper FR & F0."""
    from faster_qwen3_tts import FasterQwen3TTS
    from faster_whisper import WhisperModel

    existing: dict[str, dict[str, Any]] = {}
    if VOICE_BANK_INDEX.exists():
        try:
            existing = json.loads(VOICE_BANK_INDEX.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    pool = ALL_VOICE_PRESETS[start:] if start > 0 else list(ALL_VOICE_PRESETS)
    todo = []
    for preset in pool:
        vid = preset["id"]
        if only_ids and vid not in only_ids:
            continue
        wav_p = VOICE_BANK_DIR / f"{vid}.wav"
        if not force and wav_p.exists() and wav_p.stat().st_size > 20000 and vid in existing:
            continue
        todo.append(preset)
        if limit > 0 and len(todo) >= limit:
            break

    if not todo:
        print("Toutes les voix de référence .wav demandées sont déjà présentes.", flush=True)
        return existing

    print(f"\n=== PHASE 1 : Génération de {len(todo)} voix FR via Qwen3-TTS-1.7B-VoiceDesign (sur {len(ALL_VOICE_PRESETS)} catalogue) ===", flush=True)
    t0 = time.perf_counter()
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
    vd_model = FasterQwen3TTS.from_pretrained(
        "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
        device="cuda",
        dtype=dtype,
        attn_implementation="sdpa",
    )
    print(f"VoiceDesign 1.7B chargé en {time.perf_counter()-t0:.1f}s (VRAM={torch.cuda.memory_allocated()/1024**2:.0f} Mo)", flush=True)

    whisper = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=8)
    print("Whisper QA (CPU) prêt.", flush=True)

    db = Database()
    t_batch = time.perf_counter()
    for idx, preset in enumerate(todo, 1):
        vid = preset["id"]
        wav_p = VOICE_BANK_DIR / f"{vid}.wav"
        target_text = preset["ref_text"]
        instruct = preset["instruct"]

        f0_range = preset.get("f0_range")
        if not f0_range:
            f0_range = [76, 160] if preset.get("gender") == "M" else [165, 310]
        f0_min, f0_max = float(f0_range[0]), float(f0_range[1])

        best_audio = None
        best_sr = 24000
        best_score = -99.0
        best_transcript = target_text
        best_f0 = 0.0
        best_overlap = 0.0

        for attempt in range(1, max(1, max_attempts) + 1):
            torch.manual_seed(3000 + (abs(hash(vid)) % 100000) + attempt * 37)
            wavs, sr = vd_model.generate_voice_design(
                text=target_text,
                instruct=instruct,
                language="French",
                max_new_tokens=220,
                temperature=0.66 if attempt == 1 else 0.76,
                top_k=35,
                top_p=0.90,
                repetition_penalty=1.06,
            )
            arr = _trim_and_normalize(wavs[0], int(sr))
            dur = arr.size / int(sr)
            f0_hz = _estimate_median_f0(arr, int(sr))

            tmp_wav = VOICE_BANK_DIR / f"_tmp_{vid}.wav"
            sf.write(str(tmp_wav), arr, int(sr))
            segs, _info = whisper.transcribe(str(tmp_wav), language="fr", beam_size=2, vad_filter=False)
            got_txt = " ".join(s.text.strip() for s in segs if s.text.strip()).strip()
            tmp_wav.unlink(missing_ok=True)

            overlap = _word_overlap_ratio(target_text, got_txt)
            dur_ok = 2.8 <= dur <= 13.0
            f0_ok = f0_min <= f0_hz <= f0_max
            f0_penalty = 0.0 if f0_ok else -2.0 - min(abs(f0_hz - f0_min), abs(f0_hz - f0_max)) / 100.0
            score = overlap + (0.2 if dur_ok else -0.4) + f0_penalty
            elapsed_avg = (time.perf_counter() - t_batch) / idx
            eta_min = (elapsed_avg * (len(todo) - idx)) / 60.0
            print(
                f"  [{idx:03d}/{len(todo):03d}] {vid:32s} (e{attempt}) {dur:.1f}s | F0={f0_hz:5.1f}Hz "
                f"{'OK' if f0_ok else 'KO'} | FR={overlap*100:3.0f}% | ETA {eta_min:.1f}m",
                flush=True,
            )
            if score > best_score:
                best_score = score
                best_audio = arr
                best_sr = int(sr)
                best_f0 = round(f0_hz, 1)
                best_overlap = round(overlap * 100.0, 1)
                best_transcript = got_txt if overlap >= 0.75 and len(got_txt) >= 18 else target_text
            if f0_ok and overlap >= 0.80 and dur_ok:
                break

        assert best_audio is not None
        sf.write(str(wav_p), best_audio, best_sr)
        existing[vid] = {
            "id": vid,
            "label": preset["label"],
            "gender": preset["gender"],
            "age_group": preset.get("age_group", "adulte"),
            "age_years": preset.get("age_years", 35),
            "universes": preset.get("universes", ["universel"]),
            "species": preset.get("species", "humain"),
            "accent": preset.get("accent", "francais_neutre"),
            "timbre": preset.get("timbre", ""),
            "physical_archetype": preset.get("physical_archetype", ""),
            "archetype": preset["archetype"],
            "tags": preset["tags"],
            "default_fx": preset["default_fx"],
            "f0_measured": best_f0,
            "whisper_score": best_overlap,
            "ref_text": best_transcript,
        }
        VOICE_BANK_INDEX.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        db.upsert_voice_profiles([{**preset, **existing[vid], "wav_path": str(wav_p), "npz_path": "", "locked": False}])

    del vd_model
    del whisper
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print(f"Phase 1 terminée ({len(todo)} voix en {(time.perf_counter()-t_batch)/60:.1f} min), VRAM libérée.", flush=True)
    return existing


def extract_all_npz_embeddings(force: bool = False) -> None:
    """Phase 2 : Pré-extrait les empreintes `.npz` (`ref_code` + `ref_spk_embedding`) avec Qwen3-TTS-0.6B-Base."""
    from faster_qwen3_tts import FasterQwen3TTS

    bank = VoiceBankManager()
    voices = bank.list_voices()
    todo = [v for v in voices if v.get("wav_path") and (force or not v.get("locked"))]
    if not todo:
        print("Toutes les empreintes .npz sont déjà extraites !", flush=True)
        return

    print(f"\n=== PHASE 2 : Pré-extraction de {len(todo)} empreintes .npz via Qwen3-TTS-0.6B-Base ===", flush=True)
    t0 = time.perf_counter()
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
    base_model = FasterQwen3TTS.from_pretrained(
        "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        device="cuda",
        dtype=dtype,
        attn_implementation="sdpa",
    )
    print(f"0.6B-Base chargé en {time.perf_counter()-t0:.1f}s (VRAM={torch.cuda.memory_allocated()/1024**2:.0f} Mo)", flush=True)

    for idx, entry in enumerate(todo, 1):
        vid = entry["id"]
        wav_p = Path(entry["wav_path"])
        ref_text = entry.get("ref_text") or "Bonjour, ceci est ma voix de référence en français."
        t_ex = time.perf_counter()
        ref_audio_input = base_model._load_ref_audio_with_silence(wav_p, silence_secs=0.5)
        prompt_items = base_model.model.create_voice_clone_prompt(
            ref_audio=ref_audio_input,
            ref_text=ref_text,
        )
        vcp = base_model.model._prompt_items_to_voice_clone_prompt(prompt_items)
        out_npz = bank.save_extracted_prompt(
            voice_id=vid,
            ref_code=vcp["ref_code"][0],
            ref_spk_embedding=vcp["ref_spk_embedding"][0],
            ref_text=ref_text,
        )
        kb = out_npz.stat().st_size / 1024.0
        print(f"  [{idx:02d}/{len(todo):02d}] {vid} -> {out_npz.name} ({kb:.1f} Ko) en {time.perf_counter()-t_ex:.2f}s", flush=True)

    bank.save_index()
    db = Database()
    bank.reload()
    synced = bank.sync_to_database(db)
    print(f"Synchronisé {synced} voix dans SQLite (voice_catalog).", flush=True)

    # Phase 3 : Test rapide de streaming verrouillé sur le narrateur
    print("\n=== PHASE 3 : Test streaming verrouillé (narrateur_cinema + aubergiste_bourru) ===", flush=True)
    bank.reload()
    # Warmup CUDA Graphs
    vcp_w, rtxt_w = bank.load_voice_clone_prompt("narrateur_cinema", device="cuda", dtype=dtype)
    for _ in base_model.generate_voice_clone_streaming(
        text="Prêt.",
        language="French",
        ref_text=rtxt_w,
        voice_clone_prompt=vcp_w,
        non_streaming_mode=True,
        max_new_tokens=24,
        chunk_size=10,
    ):
        pass

    for vid, test_line in [
        ("narrateur_cinema", "La porte de chêne grince dans la nuit tandis que les torches vacillent au fond du couloir."),
        ("aubergiste_bourru", "Écoute-moi bien, étranger. Personne ne descend dans cette cave sans ma permission."),
        ("dame_noble", "Votre audace m'amuse, guerrier, mais vous ignorez encore à qui vous avez affaire."),
    ]:
        vcp, rtxt = bank.load_voice_clone_prompt(vid, device="cuda", dtype=dtype)
        t_s = time.perf_counter()
        first_dt = None
        total_samp = 0
        sr_out = 24000
        for c_idx, (chunk_np, sr_out, _meta) in enumerate(
            base_model.generate_voice_clone_streaming(
                text=test_line,
                language="French",
                ref_text=rtxt,
                voice_clone_prompt=vcp,
                non_streaming_mode=True,
                max_new_tokens=160,
                temperature=0.45,
                top_k=20,
                top_p=0.82,
                repetition_penalty=1.08,
                chunk_size=10,
            )
        ):
            if first_dt is None:
                first_dt = time.perf_counter() - t_s
            total_samp += len(chunk_np)
        print(
            f"  ✅ {vid:22s} | 1er paquet={first_dt:.3f}s | audio={total_samp/sr_out:.2f}s en {time.perf_counter()-t_s:.2f}s",
            flush=True,
        )

    del base_model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print(f"\n🎉 BANQUE DE {len(bank.list_voices())} VOIX FR VERROUILLÉES PRÊTE DANS {VOICE_BANK_DIR} !", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Régénérer même les voix déjà présentes")
    parser.add_argument("--only", nargs="*", default=None, help="Limiter à certains IDs")
    parser.add_argument("--start", type=int, default=0, help="Index de départ dans le catalogue des 200 voix")
    parser.add_argument("--limit", type=int, default=0, help="Nombre max de nouvelles voix à générer")
    parser.add_argument("--max-attempts", type=int, default=3, help="Nombre max d'essais QA par voix")
    parser.add_argument("--extract-only", action="store_true", help="Extraire uniquement les .npz des .wav existants")
    args = parser.parse_args()

    if not args.extract_only:
        generate_french_references(
            force=args.force,
            only_ids=set(args.only) if args.only else None,
            max_attempts=args.max_attempts,
            limit=args.limit,
            start=args.start,
        )
    extract_all_npz_embeddings(force=args.force)


if __name__ == "__main__":
    main()
