"""La carte qui se découvre : les lieux visités et ceux dont quelqu'un a parlé.

Tout se déduit du journal de la partie : annuler un tour referme la carte comme elle était. Un lieu inconnu, ou un passage que
l'histoire tient encore fermé, n'y figure pas du tout : ni son nom, ni une case vide.
"""
from __future__ import annotations

import copy
import math
import random
import re
from collections import Counter
from functools import lru_cache
from itertools import combinations
from typing import Any

from . import guide, tv

_plain = lru_cache(maxsize=4096)(tv.plain)
_ARTICLE = r"(?:le|la|les|l|au|aux|du)"


def note(db: Any, campaign_id: str, place_id: str) -> None:
    """Un trajet fait au bouton ne laisse rien dans le journal : on retient qu'on y est passé."""
    meta = copy.deepcopy((db.get_campaign(campaign_id) or {}).get("director_meta") or {})
    if place_id not in meta.setdefault("been", []):
        meta["been"].append(place_id)
        db.update_campaign(campaign_id, {"director_meta": meta})


def heard(places: list[dict[str, Any]], told: list[tuple[str, str]], near: dict[str, set[str]]) -> set[str]:
    """Les lieux nommés par le MJ ou un personnage. `told` : (lieu où c'est dit, paroles), dans l'ordre du journal.

    Un lieu que tout le monde connaît se reconnaît à un seul mot (« va voir au marché »). Un lieu encore caché doit être dit en
    entier. S'il porte un nom ordinaire (Le Toit), ce doit être avec sa majuscule, ou depuis la pièce d'à côté : sinon « le toit
    d'une voiture » le dévoilerait.
    """
    count = Counter(w for l in places for w in set(_plain(l["name"]).split()))
    rules: dict[str, re.Pattern[str]] = {}
    proper: dict[str, re.Pattern[str]] = {}
    for l in places:
        bare = re.sub(r"^(?:les?|la|l)\s+", "", _plain(l["name"]))
        if not bare:
            continue
        says = [bare if " " in bare else rf"{_ARTICLE}\s+{bare}"]
        if l.get("discovered"):
            says += [rf"{_ARTICLE}\s+{w}(?!\s+(?:de|du|des|d)\b)" for w in bare.split() if len(w) >= 5 and count[w] == 1]
        elif " " not in (own := re.sub(r"^(?:Les?\s+|La\s+|L['’]\s*)", "", l["name"].strip())):
            proper[l["id"]] = re.compile(rf"\b(?:(?i:les?|la|aux?|du)\s+|(?i:l)['’]){re.escape(own)}\b")
        rules[l["id"]] = re.compile(rf"\b(?:{'|'.join(says)})\b")
    found: set[str] = set()
    been: set[str] = set()
    for where, raw in told:
        been.add(where)
        text = _plain(raw)
        found |= {pid for pid, rule in rules.items() if pid not in found and rule.search(text)
                  and (pid not in proper or near.get(pid, set()) & been or proper[pid].search(raw))}
    return found


# ===================== PLACE DE CHACUN SUR LA CARTE =====================


def _side(a: tuple[int, int], b: tuple[int, int], c: tuple[int, int]) -> int:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def crosses(a: tuple[int, int], b: tuple[int, int], c: tuple[int, int], d: tuple[int, int]) -> bool:
    """Deux chemins se coupent-ils ailleurs qu'à un lieu commun ?"""
    if {a, b} & {c, d}:
        return False
    return _side(a, b, c) * _side(a, b, d) < 0 and _side(c, d, a) * _side(c, d, b) < 0


def over(a: tuple[int, int], b: tuple[int, int], c: tuple[int, int]) -> bool:
    """Le chemin de a à b passe-t-il sur la case c ?"""
    if c in (a, b):
        return False
    length = math.dist(a, b)
    along = ((c[0] - a[0]) * (b[0] - a[0]) + (c[1] - a[1]) * (b[1] - a[1])) / length ** 2
    return 0 < along < 1 and abs(_side(a, b, c)) / length < 0.45


@lru_cache(maxsize=64)
def layout(ids: tuple[str, ...], pairs: frozenset[tuple[str, str]], later: frozenset[str] = frozenset()) -> dict[str, tuple[int, int]]:
    """Une case par lieu. Ceux du scénario se placent ensemble ; ceux ajoutés en jeu (`later`) viennent après, sans déplacer personne."""
    near: dict[str, set[str]] = {i: set() for i in ids}
    for a, b in pairs:
        near[a].add(b)
        near[b].add(a)
    at: dict[str, tuple[int, int]] = {}

    def best(pid: str, tangle: float = 15) -> tuple[int, int]:
        others = {i: spot for i, spot in at.items() if i != pid}
        if not others:
            return 0, 0
        links = [others[n] for n in sorted(near[pid]) if n in others]
        roads = [(others[a], others[b]) for a, b in sorted(pairs) if a in others and b in others]
        taken = set(others.values())
        spots = {(x + dx, y + dy) for x, y in links or taken for dx in range(-3, 4) for dy in range(-2, 3)} - taken

        def cost(spot: tuple[int, int]) -> tuple[float, bool, tuple[int, int]]:
            # Un long chemin coûte plus que plusieurs courts : personne ne reste à l'écart.
            total = sum(math.hypot(spot[0] - x, 1.2 * (spot[1] - y)) ** 1.6 for x, y in links)
            total += tangle * sum(crosses(spot, l, *r) for l in links for r in roads)
            total += tangle * (sum(over(spot, l, t) for l in links for t in taken) + sum(over(*r, spot) for r in roads))
            # Rester groupé, plus large que haut : la télé l'est aussi.
            total += sum(math.hypot(spot[0] - x, 1.8 * (spot[1] - y)) for x, y in taken) * (0.2 if links else 1) / len(taken)
            return round(total, 6), spot != at.get(pid), spot

        return min(spots | ({at[pid]} if pid in at else set()), key=cost)

    def place(group: list[str], tangle: float = 15) -> None:
        met: set[str] = set()
        waiting: list[str] = []
        for i in group:
            if i not in met:  # Premier lieu d'un ensemble relié : il se pose, les siens viendront autour.
                queue = [i]
                while queue:
                    met.add(queue[-1])
                    queue += near[queue.pop()] - met
                at[i] = best(i, tangle)
            else:
                waiting.append(i)
            while ready := next((w for w in waiting if near[w] & at.keys()), None):
                waiting.remove(ready)
                at[ready] = best(ready, tangle)

    if later:
        first = tuple(i for i in ids if i not in later)
        at.update(layout(first, frozenset(p for p in pairs if not later & set(p))))
        place([i for i in ids if i in later], 60)
        return at

    def flaws() -> tuple[int, float]:
        roads = [(at[a], at[b]) for a, b in sorted(pairs)]
        tangled = sum(crosses(*r, *q) for r, q in combinations(roads, 2)) + sum(over(*r, spot) for r in roads for spot in at.values())
        return tangled, round(sum(math.dist(*r) ** 1.6 for r in roads), 6)

    tries = []
    order, chance = list(ids), random.Random(1)  # Toujours le même tirage : la carte ne change pas d'une fois à l'autre.
    for n in range(8):  # L'ordre de pose décide de tout : quelques essais, on garde le mieux démêlé puis le plus court.
        at.clear()
        tangle = (15, 9)[n % 2]
        place(order, tangle)
        chance.shuffle(order)
        for strict in (tangle, 15):
            for _ in range(5):
                before = dict(at)
                for i in ids:
                    at[i] = best(i, strict)
                if at == before:
                    break
        tries.append((flaws(), dict(at)))
    return min(tries, key=lambda t: t[0])[1]


# ===================== CE QUE LES JOUEURS EN VOIENT =====================


def public(engine: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    """{'places': [...], 'links': [[id, id]]} : uniquement ce que le groupe connaît."""
    camp, places = snapshot["campaign"], snapshot["locations"]
    here = (snapshot.get("current_location") or {}).get("id", "")
    by_id = {l["id"]: l for l in places}
    pairs = frozenset(tuple(sorted((l["id"], o))) for l in places for o in l.get("connections") or [] if o in by_id and o != l["id"])
    meta = camp.get("director_meta") or {}
    seen_in, told = engine.db.told(camp["id"])
    rooms = meta.get("rooms") or {}
    visited = ({here} | seen_in | set(meta.get("been") or []) | {r.get("parent") for r in rooms.values()}) & by_id.keys()
    sealed = {l["id"] for l in places if not l["discovered"] and l["id"] not in visited
              and engine.director.is_sealed(camp["id"], l)}
    near: dict[str, set[str]] = {i: set() for i in by_id}
    for a, b in pairs:
        near[a].add(b)
        near[b].add(a)
    # Une sortie que personne n'a nommée n'est pas connue : arriver quelque part ne dit pas où mènent les portes.
    said = [*told, *((here, text) for text in guide.goals_seen(snapshot))]
    known = visited | ((heard(places, said, near) | set(meta.get("told_of") or [])) & by_id.keys()) - sealed
    links = [p for p in sorted(pairs) if visited & set(p) and known >= set(p)]
    spots = layout(tuple(by_id), pairs, frozenset(rooms).intersection(by_id))
    genre = f"{camp.get('genre', '')} {camp.get('title', '')}"

    def card(l: dict[str, Any]) -> dict[str, Any]:
        scene = tv.scene_of(l, genre)
        x, y = spots[l["id"]]
        return {"id": l["id"], "name": l["name"], "x": x, "y": y, "scene": scene, "room": l["id"] in rooms,
                "state": "here" if l["id"] == here else "visited" if l["id"] in visited else "known",
                # Un lieu où l'on n'est jamais allé n'a pas encore de visage.
                "image": (tv.media_url("decors", l["name"]) or tv.backdrop_url(l, scene, "", genre)) if l["id"] in visited else ""}

    return {"places": [card(l) for l in places if l["id"] in known], "links": [list(p) for p in links]}
