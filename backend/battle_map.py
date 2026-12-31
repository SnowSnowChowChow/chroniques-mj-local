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
    ("foret", r"for[êe]t|bois\b|clairi[èe]re|jungle|marais|sentier|bosquet|campement"),
    ("grotte", r"grotte|caverne|mine\b|souterrain|crypte|catacombe|tunnel|donjon|égout"),
    ("vaisseau", r"vaisseau|station|cyber|labo|hangar|néon"),
    ("interieur", r"auberge|taverne|salle|couloir|ch[âa]teau|manoir|temple|tour\b|maison|chapelle|biblioth|"
                  r"cave\b|cellier|grange|boutique|[ée]choppe|entrep[ôo]t|cuisine|chambre|cachot|prison|forge\b"),
    ("ville", r"ville|rue|ruelle|march[ée]|place\b|port\b|quai|village|faubourg|cour\b"),
    ("route", r"route|chemin|piste|carrefour"),
)
_RANGED_WEAPON = re.compile(r"\b(?:arc|mitraill\w+|canon|arbal[èe]te|fronde|pistolets?|fusils?|carabine|r[ée]volver|blaster|lance-pierres?|"
                            r"javelots?)\b", re.I)
_RANGED_FOE = re.compile(r"\b(?:archer|arbal[ée]trier|tireur|sniper|frondeur|cracheuse?)", re.I)


def theme_of(name: str, description: str = "") -> str:
    """Le nom du lieu passe avant sa description : une ruelle derrière l'auberge reste une ruelle."""
    return next((theme for text in (name, description) for theme, words in _THEMES
                 if re.search(rf"\b(?:{words})", text or "", re.I)), "plaine")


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
    return RANGED if foe.get("ranged") or _RANGED_FOE.search(str(foe.get("name", ""))) else 1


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


# Places des témoins, à l'écart de la ligne qui sépare les deux camps.
_ASIDE = ((5, 1), (6, 7), (9, 1), (10, 7), (3, 8), (4, 0), (8, 8), (11, 4), (0, 1), (0, 7), (7, 0), (11, 0))


def ensure(combat: dict[str, Any], place: str = "", description: str = "", people: list[str] | None = None,
           beside: tuple[str, list[str]] = ("", [])) -> bool:
    """Crée la grille si besoin et place tous ceux qui n'y sont pas encore. Vrai si quelque chose a changé.

    `people` : les témoins présents dans le lieu. Ils ont une place, jamais un rôle : ni obstacle, ni cible.
    `beside` : (héros, victimes). Qui se fait agresser se tient à deux pas de son agresseur.
    """
    fresh = not combat.get("map")
    if fresh:
        combat["map"] = {"w": WIDTH, "h": HEIGHT, "theme": theme_of(place, description), "blocked": []}
    seats = combat["map"].setdefault("people", {})
    order = combat.get("combatants") or []
    missing = [c for c in order if "x" not in c]
    # Les agresseurs d'abord : leurs victimes se placent par rapport à eux.
    for c in sorted(missing, key=lambda c: c["id"] in beside[1]):
        near = next((o for o in order if o["id"] == beside[0] and "x" in o), None) if c["id"] in beside[1] else None
        seat = seats.pop(c["id"], None)
        if near or seat:
            # Un témoin qui se joint au combat part de là où il se tenait.
            wanted = (int(near["x"]) + 2, int(near["y"])) if near else (int(seat[0]), int(seat[1]))
            c["x"], c["y"] = free_near(combat, wanted, c) or wanted
            continue
        column = 2 if c["kind"] == "player" else 8 if fresh else WIDTH - 1
        # Une ligne sur deux : chacun a de la place pour bouger dès le premier tour.
        rank = sum("x" in o and o["kind"] == c["kind"] for o in combat["combatants"])
        row = (4, 2, 6, 0, 8, 3, 5, 1, 7)[rank % HEIGHT]
        c["x"], c["y"] = free_near(combat, (column, row), c) or (column, row)
    fighting = {c["id"] for c in order}
    arrived = [p for p in people or [] if p not in seats and p not in fighting]
    for who in arrived:
        taken = _walls(combat) | {tuple(s) for s in seats.values()}
        crowd = [pos(c) for c in standing(combat)]
        cells = [*_ASIDE, *((x, y) for x in range(WIDTH) for y in range(HEIGHT))]
        cell = next((c for c in cells if c not in taken and all(distance(c, o) >= 2 for o in crowd)), None)
        if cell:
            seats[who] = list(cell)
    if fresh:
        _scatter(combat)
    return bool(fresh or missing or any(p in seats for p in arrived))


def bystanders(combat: dict[str, Any], people: list[str], scared: set[str] = frozenset()) -> dict[str, Cell]:
    """Où dessiner chaque témoin. Il s'écarte de qui lui passe dessus, et un témoin terrifié se tient au bord."""
    fighting = {c["id"] for c in combat["combatants"]}
    crowd = [pos(c) for c in standing(combat)]
    taken = _walls(combat) | set(crowd)
    seats = combat["map"].get("people") or {}
    out: dict[str, Cell] = {}
    for who in people:
        if who not in seats or who in fighting:
            continue
        home = (int(seats[who][0]), int(seats[who][1]))
        free = [(x, y) for x in range(WIDTH) for y in range(HEIGHT) if (x, y) not in taken]
        if who in scared:
            free = [c for c in free if c[0] in (0, WIDTH - 1) or c[1] in (0, HEIGHT - 1)] or free
        if not free:
            break
        out[who] = min(free, key=lambda c: (
            -min((distance(c, o) for o in crowd), default=0) if who in scared else 0,
            distance(c, home), abs(c[0] - home[0]) + abs(c[1] - home[1])))
        taken.add(out[who])
    return out


def _scatter(combat: dict[str, Any]) -> None:
    """Pose des obstacles sans jamais rallonger le chemin entre deux adversaires."""
    rng = random.Random()
    heroes = [c for c in standing(combat) if c["kind"] == "player"]
    foes = [c for c in standing(combat) if c["kind"] != "player"]

    def lengths() -> list[int]:
        return [len(p) if (p := approach(combat, h, f, 1)) is not None else 999 for h in heroes for f in foes]

    base = lengths()
    taken = {pos(c) for c in combat["combatants"]} | {tuple(s) for s in combat["map"]["people"].values()}
    cells = [(x, y) for x in range(WIDTH) for y in range(HEIGHT) if (x, y) not in taken]
    rng.shuffle(cells)
    blocked = combat["map"]["blocked"]
    for cell in cells[:14]:
        blocked.append(list(cell))
        if lengths() != base:
            blocked.pop()
