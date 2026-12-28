"""Peint les portraits, décors et fonds de carte d'un scénario avec ComfyUI et Z-Image Turbo, déjà installés sur le PC.

    python -m backend.build_images data/scenarios/images/<scénario>.json [--only TEXTE] [--redo]

Le fichier JSON contient un style par sorte d'image et la liste des images :
    {"styles": {"portraits": "...", "decors": "...", "cartes": "..."},
     "images": [{"kind": "decors", "name": "La Place", "prompt": "...", "seed": 7}]}

Avec un style « silhouettes », chaque personnage est peint sur un fond uni puis détouré, pour se tenir dans le
décor. Son portrait est tiré de cette image, sauf s'il existe déjà : une seule peinture, un seul visage.
« key » choisit le fond (« green », ou « magenta » pour un habit vert). « cutout »: false peint un simple portrait.
« face »: [x, y, largeur], en fractions du portrait, y découpe le visage du pion de combat.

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

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy import ndimage

from .tv import MEDIA_DIR

COMFY_DIR = Path(os.environ.get("COMFYUI_DIR") or Path.home() / "ComfyUI")
COMFY_PYTHON = os.environ.get("COMFYUI_PYTHON") or str(
    Path.home() / "AppData/Local/Programs/Python/Python311/python.exe")
URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188")
FREE_MB = 9000
# Tailles proches du cadre de l'écran télé ; la carte garde le rapport 12 × 9 de la grille.
SIZES = {"portraits": (896, 1152), "silhouettes": (896, 1152), "decors": (1536, 864), "cartes": (1280, 960)}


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


def _result(graph: dict[str, Any], kind: str, limit: float) -> list[Any]:
    """Confie un travail à ComfyUI et attend ce que rend son nœud « out »."""
    job = json.loads(_call("/prompt", {"prompt": graph}))["prompt_id"]
    end = time.time() + limit
    while time.time() < end:
        done = json.loads(_call(f"/history/{job}")).get(job)
        if done:
            found = done.get("outputs", {}).get("out", {}).get(kind)
            if not found:
                raise RuntimeError(f"Travail refusé par ComfyUI : {json.dumps(done.get('status'))[:600]}")
            return found
        time.sleep(0.4)
    raise TimeoutError("ComfyUI met trop longtemps à répondre.")


def paint(prompt: str, seed: int, size: tuple[int, int], limit: float = 300) -> Image.Image:
    shot = _result(_graph(prompt, seed, size), "images", limit)[0]
    return Image.open(io.BytesIO(_call("/view?" + urllib.parse.urlencode(shot)))).convert("RGB")


def write(prompt: str, words: int = 260, limit: float = 60) -> str:
    """Fait écrire un court texte au modèle qui lit les commandes du peintre (Qwen 3, 4B) : il est déjà chargé pour l'image."""
    clip = _graph("", 0, (64, 64))["clip"]
    return str(_result({
        "clip": clip,
        "text": {"class_type": "TextGenerateV2", "inputs": {
            "clip": ["clip", 0], "prompt": prompt, "max_length": words, "sampling_mode": "off", "thinking": False}},
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["text", 0]}},
    }, "text", limit)[0])


def cut_out(picture: Image.Image, key: str) -> Image.Image:
    """Retire le fond uni vert, bleu ou magenta, avec des bords doux et sans reflet de couleur."""
    rgb = np.asarray(picture, dtype=np.float32)
    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    tint = {"green": green - np.maximum(red, blue), "blue": blue - np.maximum(red, green)}.get(key, np.minimum(red, blue) - green)
    edge = np.zeros(tint.shape, bool)
    edge[:60, :] = edge[:300, :40] = edge[:300, -40:] = True
    back = np.median(rgb[edge], axis=0)
    full = float(np.median(tint[edge]))
    if full < 40:
        raise RuntimeError("Le fond n'est pas uni : changez la graine ou la couleur « key ».")
    alpha = 1 - np.clip((tint / full - 0.12) / 0.6, 0, 1)
    # Taches et gouttes isolées : seul le personnage reste.
    parts, count = ndimage.label(alpha > 0.35)
    if count > 1:
        sizes = ndimage.sum_labels(np.ones_like(alpha), parts, range(1, count + 1))
        body = ndimage.binary_dilation(parts == 1 + int(np.argmax(sizes)), iterations=6)
        alpha = alpha * body
    # Couleur d'origine des bords : on enlève la part du fond, puis le reflet restant.
    solid = np.clip(alpha, 0.15, 1)[..., None]
    clean = np.clip((rgb - (1 - solid) * back) / solid, 0, 255)
    near = ndimage.binary_dilation(alpha < 0.98, iterations=8)
    if key == "green":
        limit = np.maximum(clean[..., 0], clean[..., 2])
        clean[..., 1] = np.where(near, np.minimum(clean[..., 1], limit), clean[..., 1])
    elif key == "blue":
        limit = np.maximum(clean[..., 0], clean[..., 1])
        clean[..., 2] = np.where(near, np.minimum(clean[..., 2], limit), clean[..., 2])
    else:
        for channel in (0, 2):
            limit = clean[..., 1] + 18
            clean[..., channel] = np.where(near, np.minimum(clean[..., channel], limit), clean[..., channel])
    # Bras coupé par le cadre : fondu ajouté après, sinon retirer le fond y laisserait un liseré rose.
    side = np.clip(np.minimum(np.arange(alpha.shape[1]), np.arange(alpha.shape[1])[::-1]) / 28, 0, 1)
    alpha = alpha * side
    return Image.fromarray(np.dstack([clean, alpha * 255]).round().astype(np.uint8), "RGBA")


def portrait_of(body: Path, dest: Path) -> None:
    """Portrait sur fond sombre tiré du personnage détouré."""
    figure = Image.open(body).convert("RGBA")
    glow = Image.radial_gradient("L").resize((figure.width * 2, figure.height * 2)).crop(
        (figure.width // 2, figure.height // 2, figure.width * 3 // 2, figure.height * 3 // 2))
    back = ImageOps.colorize(glow, "#3a332f", "#0c0a0b").convert("RGBA")
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(back, figure).convert("RGB").save(dest, quality=90)


def face_token(portrait: Path, face: list[float], dest: Path) -> None:
    picture = Image.open(portrait).convert("RGB")
    x, y, half = face[0] * picture.width, face[1] * picture.height, face[2] * picture.width / 2
    dest.parent.mkdir(parents=True, exist_ok=True)
    token = picture.crop(tuple(round(v) for v in (x - half, y - half, x + half, y + half))).resize((192, 192))
    disc = Image.new("L", (768, 768))
    ImageDraw.Draw(disc).ellipse((0, 0, 767, 767), fill=255)
    token.putalpha(disc.resize((192, 192)))
    token.save(dest, quality=90)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--only", default="", help="ne peindre que les images dont la sorte ou le nom contient ce texte")
    parser.add_argument("--redo", action="store_true", help="repeindre même si le fichier existe")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    jobs = []
    items = []
    for item in plan["images"]:
        standing = item["kind"] == "portraits" and "silhouettes" in plan["styles"] and item.get("cutout", True)
        items.append({"key": "green", **item, "kind": "silhouettes"} if standing else item)
    for item in items:
        dest = MEDIA_DIR / item["kind"] / f"{item['name']}.{'webp' if item['kind'] == 'silhouettes' else 'jpg'}"
        if args.only.lower() in f"{item['kind']}/{item['name']}".lower() and (args.redo or not dest.exists()):
            jobs.append((item, dest))
    if not jobs:
        print("Rien à peindre.")
    elif not _paint_all(plan, jobs):
        return 1
    for item in items:
        portrait = MEDIA_DIR / "portraits" / f"{item['name']}.jpg"
        body = MEDIA_DIR / "silhouettes" / f"{item['name']}.webp"
        if item["kind"] == "silhouettes" and body.exists() and not portrait.exists():
            portrait_of(body, portrait)
        if item.get("face") and portrait.exists():
            face_token(portrait, item["face"], MEDIA_DIR / "jetons" / f"{portrait.stem}.webp")
    return 0


def _paint_all(plan: dict[str, Any], jobs: list[tuple[dict[str, Any], Path]]) -> bool:
    started = None
    with tempfile.TemporaryFile() as log:
        if not _alive():
            free = free_vram_mb()
            if free < FREE_MB:
                print(f"Carte graphique occupée ({free} Mo libres). Fermez la partie en cours puis relancez.")
                return False
            started = _start(log)
        try:
            for n, (item, dest) in enumerate(jobs, 1):
                begin = time.time()
                prompt = f"{item['prompt']} {plan['styles'][item['kind']]}".replace("{key}", item.get("key", ""))
                seed = int(item.get("seed") or zlib.crc32(item["name"].encode()))
                picture = paint(prompt, seed, SIZES[item["kind"]])
                dest.parent.mkdir(parents=True, exist_ok=True)
                if item["kind"] == "silhouettes":
                    picture = cut_out(picture, item["key"])
                picture.save(dest, quality=90)
                print(f"[{n}/{len(jobs)}] {item['kind']}/{dest.name} ({time.time() - begin:.0f} s)", flush=True)
        finally:
            if started:
                started.terminate()
                started.wait(20)
    return True


if __name__ == "__main__":
    sys.exit(main())
