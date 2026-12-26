"""Fiche de personnage côté joueur : création équilibrée depuis un téléphone et gestion du sac."""
from __future__ import annotations

import copy
from typing import Any

from .database import new_id
from .dice import SKILL_TO_STAT, STAT_NAMES

STAT_MIN, STAT_MAX = 6, 17
STAT_BUDGET = 79  # total du mieux doté des archétypes prêts à jouer
MAX_SKILLS = 5
BASE_HP, BASE_AC, BASE_GOLD = 22, 13, 25


class SheetError(ValueError):
    """Demande refusée, avec une phrase à montrer au joueur."""


def fair_hero(data: dict[str, Any], template: dict[str, Any] | None) -> dict[str, Any]:
    """Un téléphone répartit ses points. PV, armure, or et équipement viennent de l'archétype, pas du joueur."""
    base = template or {}
    out = {**data, "hp_max": base.get("hp_max", BASE_HP), "ac": base.get("ac", BASE_AC), "gold": base.get("gold", BASE_GOLD),
           "inventory": copy.deepcopy(base.get("inventory") or [])}
    out["hp"] = out["hp_max"]
    stats = data.get("stats")
    if stats:
        if set(stats) != set(STAT_NAMES):
            raise SheetError("Il faut une valeur pour chacune des six caractéristiques.")
        if any(not STAT_MIN <= v <= STAT_MAX for v in stats.values()):
            raise SheetError(f"Chaque caractéristique va de {STAT_MIN} à {STAT_MAX}.")
        if sum(stats.values()) > STAT_BUDGET:
            raise SheetError(f"Vous avez réparti {sum(stats.values())} points, le maximum est {STAT_BUDGET}.")
    skills = list(dict.fromkeys(data.get("proficient_skills") or []))
    if len(skills) > MAX_SKILLS or any(s.lower() not in SKILL_TO_STAT for s in skills):
        raise SheetError(f"Choisissez au plus {MAX_SKILLS} compétences de la liste.")
    out["proficient_skills"] = skills
    return out


def custom_weapon(name: str, stat: str) -> dict[str, Any]:
    return {"id": new_id("item"), "name": name, "kind": "weapon", "quantity": 1, "damage": "1d8", "stat": stat,
            "equipped": True, "description": "Arme choisie à la création."}


def _find(bag: list[dict[str, Any]], wanted: str) -> int:
    for key in ("id", "name"):
        for i, item in enumerate(bag):
            if item.get(key) == wanted:
                return i
    raise SheetError("Cet objet n'est plus dans le sac.")


def equip(bag: list[dict[str, Any]], wanted: str) -> list[dict[str, Any]]:
    out = copy.deepcopy(bag)
    chosen = _find(out, wanted)
    if out[chosen].get("kind") != "weapon":
        raise SheetError("Seule une arme peut être prise en main.")
    for i, item in enumerate(out):
        if item.get("kind") == "weapon":
            item["equipped"] = i == chosen
    return out


def take_one(bag: list[dict[str, Any]], wanted: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Retire un exemplaire. Retourne (sac restant, objet retiré)."""
    out = copy.deepcopy(bag)
    i = _find(out, wanted)
    if out[i].get("kind") == "armor":
        raise SheetError("Cette armure compte dans la défense du héros : demandez au MJ pour la changer.")
    item = {**out[i], "quantity": 1, "equipped": False}
    left = int(out[i].get("quantity", 1)) - 1
    if left > 0:
        out[i]["quantity"] = left
    else:
        out.pop(i)
    return out, item


def put(bag: list[dict[str, Any]], item: dict[str, Any]) -> list[dict[str, Any]]:
    out = copy.deepcopy(bag)
    same = next((o for o in out if all(o.get(k) == item.get(k) for k in ("name", "kind", "damage", "heal"))), None)
    if same:
        same["quantity"] = int(same.get("quantity", 1)) + 1
    else:
        out.append({**item, "id": new_id("item")})
    return out
