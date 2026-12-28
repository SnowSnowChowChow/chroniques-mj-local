"""Pourquoi le MJ ne démarre pas : cherche la cause et la dit en français, sans chemin de fichier ni jargon.

Le jeu ne remplace jamais le MJ par un autre modèle. S'il manque, tout s'arrête proprement et ce texte s'affiche.
"""
from __future__ import annotations

import ctypes
import re
import socket
import subprocess
from pathlib import Path
from typing import Any

# En dessous, la voix (4,9 Go réservés) et le MJ se partagent trop peu : il démarre, mais répond au ralenti.
ROOMY_VRAM_MB = 9500
LOW_RAM_GB = 2.0
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_WINDOWS = {"dwm", "csrss", "explorer", "llama-server"}

_CLUES = (
    ("vram", r"out of memory|outofmemory|failed to allocate|unable to allocate|cudamalloc|failed to fit"),
    ("port", r"couldn't bind|address already in use|failed to bind"),
    ("file", r"invalid magic|not within the file bounds|corrupted|failed to read|missing tensor|failed to load model|error loading model"),
    ("driver", r"no cuda-capable device|driver version is insufficient|no usable gpu|unknown cuda error"),
)


def ram_info() -> dict[str, Any]:
    """RAM libre et totale du PC (Windows), sans dépendance."""
    try:
        class _Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "free", "page_total", "page_free", "v_total", "v_free", "v_ext")]

        st = _Status(length=ctypes.sizeof(_Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return {"total_gb": round(st.total / 1024**3, 1), "free_gb": round(st.free / 1024**3, 1)}
    except Exception:
        pass
    return {}


def vram_mb() -> tuple[int, int] | None:
    """Mémoire de la carte graphique : (libre, totale), en Mo. None si la carte ne répond pas."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=_HIDDEN).stdout
        free, total = (int(x) for x in out.strip().splitlines()[0].split(","))
        return free, total
    except Exception:
        return None


def vram_users(least_mb: int = 500) -> list[str]:
    """Programmes qui occupent la carte, du plus gros au plus petit. nvidia-smi ne le dit pas sous Windows."""
    script = (
        "Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory | ForEach-Object {"
        " if ($_.Name -match '^pid_(\\d+)_') { $p = Get-Process -Id $Matches[1] -ErrorAction SilentlyContinue;"
        " if ($p) { '{0}|{1}' -f $p.ProcessName, [int64]($_.DedicatedUsage / 1MB) } } }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=20, creationflags=_HIDDEN).stdout
    except Exception:
        return []
    sizes: dict[str, int] = {}
    for line in out.splitlines():
        name, _, size = line.strip().partition("|")
        if size.isdigit() and name.lower() not in _WINDOWS:
            sizes[name] = sizes.get(name, 0) + int(size)
    big = sorted(((mb, name) for name, mb in sizes.items() if mb >= least_mb), reverse=True)
    return [f"{name} ({gb(mb)})" for mb, name in big[:4]]


def gb(mb: float) -> str:
    return f"{mb / 1024:.1f} Go".replace(".", ",")


def port_taken(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True


def missing_parts(model: Path) -> list[str]:
    """Morceaux absents d'un modèle livré en plusieurs fichiers."""
    found = re.search(r"-00001-of-(\d{5})\.gguf$", model.name)
    if not found:
        return []
    names = [model.name.replace("-00001-of-", f"-{i:05d}-of-") for i in range(1, int(found[1]) + 1)]
    return [n for n in names if not (model.parent / n).is_file()]


def missing_note(model: Path) -> str:
    gone = missing_parts(model)
    return f"Il manque {len(gone)} fichier(s) du modèle Qwen 4 : {', '.join(gone)}. Il faut le télécharger de nouveau." if gone else ""


def clue(log: str) -> str:
    """Ce que le journal du moteur dit de la panne : « vram », « port », « file », « driver » ou rien."""
    return next((kind for kind, words in _CLUES if re.search(words, log, re.I)), "")


def _others() -> str:
    users = vram_users()
    return f" Programmes qui l'occupent : {', '.join(users)}." if users else ""


def slow_warning(free_mb: int) -> str:
    return (f"Le MJ va répondre lentement : il ne reste que {gb(free_mb)} libres sur la carte graphique."
            f"{_others()} Fermez-les, puis relancez le jeu.")


def why_stopped(log: str, model: Path, code: int | None = None, waited: int = 0) -> str:
    """Cause la plus probable d'un démarrage raté, avec ce qu'il faut faire. Les faits mesurés passent avant le journal."""
    if gone := missing_note(model):
        return gone
    kind, card, ram = clue(log), vram_mb(), ram_info()
    if card is None or kind == "driver":
        return "La carte graphique ne répond pas. Redémarrez le PC. Si cela continue, réinstallez le pilote NVIDIA."
    if kind == "vram":
        return f"La carte graphique est pleine : {gb(card[0])} libres sur {gb(card[1])}.{_others()} Fermez-les, puis réessayez."
    if ram.get("free_gb", 99) < LOW_RAM_GB:
        return f"La mémoire du PC est pleine : {str(ram['free_gb']).replace('.', ',')} Go libres. Fermez des programmes, puis réessayez."
    if kind == "file":
        return "Le fichier du modèle Qwen 4 est abîmé ou illisible. Il faut le télécharger de nouveau."
    if kind == "port":
        return "Un autre programme occupe la place réseau du MJ. Fermez le jeu, puis relancez-le."
    if waited:
        return (f"Il n'a pas fini de charger en {waited} secondes. La carte a {gb(card[0])} libres sur {gb(card[1])}."
                " Le disque ou le PC est sans doute très occupé.")
    last = next((s for s in (re.sub(r"^\S+ [IWE] ", "", x).strip() for x in reversed(log.splitlines())) if s), "")
    last = re.sub(r"['\"]?[A-Za-z]:\\\S+(?: \S+?\.gguf)?['\"]?", "…", last)[:160]
    return f"Il s'est arrêté tout seul (code {code})." + (f" Dernière ligne de son journal : « {last} »." if last else "")
