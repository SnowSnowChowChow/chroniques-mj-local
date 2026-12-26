"""Grille de combat vue de dessus : positions, trajets, portées et couverts. Aucune base, aucun modèle.

Une case vaut 1,5 m. La grille vit dans l'état du combat (`combat["map"]`), chaque combattant porte `x` et `y`.
"""
from __future__ import annotations

import random
import re
from typing import Any

WIDTH, HEIGHT = 12, 9
SPEED = 6  # cases par tour, soit 9 m
RANGED = 12
CELL_M = 1.5

Cell = tuple[int, int]

_THEMES = (
    ("cimetiere", r"cimeti[èe]re"),
    ("foret", r"for[êe]t|bois\b|clairi[èe]re|jungle|marais|sentier|bosquet|campement"),
    ("grotte", r"grotte|caverne|mine\b|souterrain|crypte|catacombe|tunnel|donjon|égout"),
    ("vaisseau", r"vaisseau|station|cyber|labo|hangar|néon"),
    ("interieur", r"auberge|taverne|salle|couloir|ch[âa]teau|manoir|temple|tour\b|maison|chapelle|biblioth"),
    ("ville", r"ville|rue|ruelle|march[ée]|place\b|port\b|quai|village"),
)
_RANGED_WEAPON = re.compile(r"\b(?:arc|arbal[èe]te|fronde|pistolets?|fusils?|carabine|r[ée]volver|blaster|lance-pierres?|"
                            r"javelots?)\b", re.I)
_RANGED_FOE = re.compile(r"\b(?:archer|arbal[ée]trier|tireur|sniper|frondeur|cracheuse?)", re.I)


def theme_of(text: str) -> str:
    return next((name for name, words in _THEMES if re.search(rf"\b(?:{words})", text or "", re.I)), "plaine")


def meters(cells: int) -> str:
    return f"{cells * CELL_M:g}".replace(".", ",") + " m"


def pos(c: dict[str, Any]) -> Cell:
    return int(c["x"]), int(c["y"])


def distance(a: Cell, b: Cell) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def standing(combat: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in combat.get("combatants") or [] if c.get("alive", True) and int(c.get("hp", 0)) > 0]


def weapon_range(weapon: dict[str, Any]) -> int:
    return RANGED if weapon.get("thrown") or _RANGED_WEAPON.search(str(weapon.get("name", ""))) else 1


def foe_range(foe: dict[str, Any]) -> int:
    return RANGED if _RANGED_FOE.search(str(foe.get("name", ""))) else 1


def _walls(combat: dict[str, Any]) -> set[Cell]:
    return {(int(x), int(y)) for x, y in combat["map"]["blocked"]}


def _around(cell: Cell) -> list[Cell]:
    x, y = cell
    # Les pas droits d'abord : à longueur égale, le trajet paraît plus naturel.
    steps = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
    return [(x + dx, y + dy) for dx, dy in steps if 0 <= x + dx < WIDTH and 0 <= y + dy < HEIGHT]


def explore(combat: dict[str, Any], who: dict[str, Any], limit: int = WIDTH * HEIGHT) -> dict[Cell, list[Cell]]:
    """Trajet le plus court vers chaque case accessible. On passe à travers un allié, jamais à travers un adversaire."""
    walls = _walls(combat)
    others = [c for c in standing(combat) if c["id"] != who["id"] and "x" in c]
    enemies = {pos(c) for c in others if c["kind"] != who["kind"]}
    taken = {pos(c) for c in others}
    start = pos(who)
    paths: dict[Cell, list[Cell]] = {start: []}
    queue = [start]
    while queue:
        here = queue.pop(0)
        if len(paths[here]) >= limit:
            continue
        for cell in _around(here):
            if cell in paths or cell in walls or cell in enemies:
                continue
            # Pas de passage en diagonale entre deux obstacles.
            if cell[0] != here[0] and cell[1] != here[1] and (cell[0], here[1]) in walls and (here[0], cell[1]) in walls:
                continue
            paths[cell] = [*paths[here], cell]
            queue.append(cell)
    return {cell: path for cell, path in paths.items() if cell == start or cell not in taken}


def approach(combat: dict[str, Any], who: dict[str, Any], target: dict[str, Any], reach: int) -> list[Cell] | None:
    """Trajet complet jusqu'à portée de la cible ([] si déjà à portée, None si elle est inaccessible)."""
    goal = pos(target)
    paths = [p for cell, p in explore(combat, who).items() if distance(cell, goal) <= reach]
    return min(paths, key=len) if paths else None


def toward(combat: dict[str, Any], who: dict[str, Any], path: list[Cell], budget: int) -> list[Cell]:
    """Début du trajet que le combattant peut parcourir, en s'arrêtant sur une case libre."""
    free = explore(combat, who, budget)
    for n in range(min(budget, len(path)), 0, -1):
        if path[n - 1] in free:
            return path[:n]
    return []


def covered(combat: dict[str, Any], a: Cell, b: Cell) -> bool:
    """Un obstacle se trouve-t-il sur la ligne de tir ?"""
    walls, n = _walls(combat), distance(a, b)
    return any((round(a[0] + (b[0] - a[0]) * i / n), round(a[1] + (b[1] - a[1]) * i / n)) in walls for i in range(1, n))


def escape(combat: dict[str, Any], who: dict[str, Any]) -> list[Cell]:
    """Trajet d'un fuyard ce tour-ci vers le bord de son camp (à droite de la carte)."""
    paths = explore(combat, who, SPEED)
    heroes = [pos(c) for c in standing(combat) if c["kind"] != who["kind"]]
    return paths[max(paths, key=lambda c: (c[0], min((distance(c, h) for h in heroes), default=0), -len(paths[c])))]


def left_behind(path: list[Cell], start: Cell, foes: list[dict[str, Any]]) -> list[tuple[int, dict[str, Any]]]:
    """Ennemis dont on quitte le contact : (numéro du pas, ennemi). Chacun ne riposte qu'une fois."""
    hits: list[tuple[int, dict[str, Any]]] = []
    for foe in foes:
        before = start
        for i, cell in enumerate(path):
            if distance(before, pos(foe)) == 1 and distance(cell, pos(foe)) > 1:
                hits.append((i, foe))
                break
            before = cell
    return sorted(hits, key=lambda h: h[0])


def free_near(combat: dict[str, Any], cell: Cell, who: dict[str, Any]) -> Cell | None:
    taken = _walls(combat) | {pos(c) for c in standing(combat) if "x" in c and c["id"] != who["id"]}
    cells = [(x, y) for x in range(WIDTH) for y in range(HEIGHT) if (x, y) not in taken]
    return min(cells, key=lambda c: (distance(c, cell), abs(c[0] - cell[0]) + abs(c[1] - cell[1]))) if cells else None


def ensure(combat: dict[str, Any], place: str = "") -> bool:
    """Crée la grille si besoin et place tout combattant qui n'y est pas encore. Vrai si quelque chose a changé."""
    fresh = not combat.get("map")
    if fresh:
        combat["map"] = {"w": WIDTH, "h": HEIGHT, "theme": theme_of(place), "blocked": []}
    missing = [c for c in combat.get("combatants") or [] if "x" not in c]
    for c in missing:
        column = 2 if c["kind"] == "player" else 8 if fresh else WIDTH - 1
        # Une ligne sur deux : chacun a de la place pour bouger dès le premier tour.
        rank = sum("x" in o and o["kind"] == c["kind"] for o in combat["combatants"])
        row = (4, 2, 6, 0, 8, 3, 5, 1, 7)[rank % HEIGHT]
        c["x"], c["y"] = free_near(combat, (column, row), c) or (column, row)
    if fresh:
        _scatter(combat)
    return bool(fresh or missing)


def _scatter(combat: dict[str, Any]) -> None:
    """Pose des obstacles sans jamais rallonger le chemin entre deux adversaires."""
    rng = random.Random()
    heroes = [c for c in standing(combat) if c["kind"] == "player"]
    foes = [c for c in standing(combat) if c["kind"] != "player"]

    def lengths() -> list[int]:
        return [len(p) if (p := approach(combat, h, f, 1)) is not None else 999 for h in heroes for f in foes]

    base = lengths()
    taken = {pos(c) for c in combat["combatants"]}
    cells = [(x, y) for x in range(WIDTH) for y in range(HEIGHT) if (x, y) not in taken]
    rng.shuffle(cells)
    blocked = combat["map"]["blocked"]
    for cell in cells[:14]:
        blocked.append(list(cell))
        if lengths() != base:
            blocked.pop()
