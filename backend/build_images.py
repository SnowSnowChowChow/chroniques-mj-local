"""Peint les portraits, décors et fonds de carte d'un scénario avec ComfyUI et Z-Image Turbo, déjà installés sur le PC.

    python -m backend.build_images data/scenarios/images/<scénario>.json [--only TEXTE] [--redo]

Le fichier JSON contient un style par sorte d'image et la liste des images :
    {"styles": {"portraits": "...", "decors": "...", "cartes": "..."},
     "images": [{"kind": "decors", "name": "La Place", "prompt": "...", "seed": 7}]}

À lancer hors partie : la génération a besoin de la carte graphique. Rien n'est lancé si elle est déjà occupée.
Seul le ComfyUI démarré ici est arrêté à la fin.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from PIL import Image

from .tv import MEDIA_DIR

COMFY_DIR = Path(os.environ.get("COMFYUI_DIR") or Path.home() / "ComfyUI")
COMFY_PYTHON = os.environ.get("COMFYUI_PYTHON") or str(
    Path.home() / "AppData/Local/Programs/Python/Python311/python.exe")
URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188")
FREE_MB = 9000
# Tailles proches du cadre de l'écran télé ; la carte garde le rapport 12 × 9 de la grille.
SIZES = {"portraits": (896, 1152), "decors": (1536, 864), "cartes": (1280, 960)}


def _call(path: str, body: dict[str, Any] | None = None, timeout: float = 30) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def _alive() -> bool:
    try:
        _call("/system_stats", timeout=2)
        return True
    except (OSError, urllib.error.URLError):
        return False


def free_vram_mb() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout
    return int(out.split()[0])


def _start(log: Any) -> subprocess.Popen:
    port = str(urllib.parse.urlsplit(URL).port or 8188)
    proc = subprocess.Popen(
        [COMFY_PYTHON, str(COMFY_DIR / "main.py"), "--listen", "127.0.0.1", "--port", port, "--disable-auto-launch"],
        cwd=COMFY_DIR, stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(120):
        if _alive():
            return proc
        if proc.poll() is not None:
            break
        time.sleep(1)
    proc.terminate()
    raise RuntimeError("ComfyUI n'a pas démarré.")


def _graph(prompt: str, seed: int, size: tuple[int, int]) -> dict[str, Any]:
    def node(kind: str, **inputs: Any) -> dict[str, Any]:
        return {"class_type": kind, "inputs": inputs}

    return {
        "unet": node("UNETLoader", unet_name="z_image_turbo_int8_convrot.safetensors", weight_dtype="default"),
        "model": node("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
        "clip": node("CLIPLoader", clip_name="qwen_3_4b_fp8_mixed.safetensors", type="lumina2", device="default"),
        "vae": node("VAELoader", vae_name="ae.safetensors"),
        "yes": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "no": node("ConditioningZeroOut", conditioning=["yes", 0]),
        "empty": node("EmptySD3LatentImage", width=size[0], height=size[1], batch_size=1),
        "draw": node("KSampler", model=["model", 0], positive=["yes", 0], negative=["no", 0], latent_image=["empty", 0],
                     seed=seed, steps=8, cfg=1.0, sampler_name="res_multistep", scheduler="simple", denoise=1.0),
        "image": node("VAEDecode", samples=["draw", 0], vae=["vae", 0]),
        # Aperçu : ComfyUI le range dans son dossier temporaire, pas dans les créations de l'utilisateur.
        "out": node("PreviewImage", images=["image", 0]),
    }


def paint(prompt: str, seed: int, size: tuple[int, int], limit: float = 300) -> Image.Image:
    job = json.loads(_call("/prompt", {"prompt": _graph(prompt, seed, size)}))["prompt_id"]
    end = time.time() + limit
    while time.time() < end:
        done = json.loads(_call(f"/history/{job}")).get(job)
        if done:
            shots = done.get("outputs", {}).get("out", {}).get("images")
            if not shots:
                raise RuntimeError(f"Image refusée par ComfyUI : {json.dumps(done.get('status'))[:600]}")
            return Image.open(io.BytesIO(_call("/view?" + urllib.parse.urlencode(shots[0])))).convert("RGB")
        time.sleep(0.4)
    raise TimeoutError("Image trop longue à peindre.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--only", default="", help="ne peindre que les images dont la sorte ou le nom contient ce texte")
    parser.add_argument("--redo", action="store_true", help="repeindre même si le fichier existe")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    jobs = []
    for item in plan["images"]:
        dest = MEDIA_DIR / item["kind"] / f"{item['name']}.jpg"
        if args.only.lower() in f"{item['kind']}/{item['name']}".lower() and (args.redo or not dest.exists()):
            jobs.append((item, dest))
    if not jobs:
        print("Rien à peindre.")
        return 0

    started = None
    with tempfile.TemporaryFile() as log:
        if not _alive():
            free = free_vram_mb()
            if free < FREE_MB:
                print(f"Carte graphique occupée ({free} Mo libres). Fermez la partie en cours puis relancez.")
                return 1
            started = _start(log)
        try:
            for n, (item, dest) in enumerate(jobs, 1):
                begin = time.time()
                prompt = f"{item['prompt']} {plan['styles'][item['kind']]}"
                seed = int(item.get("seed") or zlib.crc32(item["name"].encode()))
                picture = paint(prompt, seed, SIZES[item["kind"]])
                dest.parent.mkdir(parents=True, exist_ok=True)
                picture.save(dest, quality=90)
                print(f"[{n}/{len(jobs)}] {item['kind']}/{dest.name} ({time.time() - begin:.0f} s)", flush=True)
        finally:
            if started:
                started.terminate()
                started.wait(20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
