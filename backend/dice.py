"""Moteur de dés déterministe (système D20 léger façon D&D 5e / Voyage.io)."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Literal

DICE_RE = re.compile(r"^\s*(\d+)?\s*[dD]\s*(\d+)\s*([+-]\s*\d+)?\s*$")

STAT_NAMES: dict[str, str] = {
    "FOR": "Force",
    "DEX": "Dextérité",
    "CON": "Constitution",
    "INT": "Intelligence",
    "SAG": "Sagesse",
    "CHA": "Charisme",
}

SKILL_TO_STAT: dict[str, str] = {
    "athlétisme": "FOR",
    "athletisme": "FOR",
    "acrobaties": "DEX",
    "discrétion": "DEX",
    "discretion": "DEX",
    "escamotage": "DEX",
    "crochetage": "DEX",
    "arcanes": "INT",
    "histoire": "INT",
    "investigation": "INT",
    "nature": "INT",
    "technologie": "INT",
    "perception": "SAG",
    "survie": "SAG",
    "médecine": "SAG",
    "medecine": "SAG",
    "intuition": "SAG",
    "persuasion": "CHA",
    "intimidation": "CHA",
    "tromperie": "CHA",
    "représentation": "CHA",
    "representation": "CHA",
}


def stat_modifier(score: int) -> int:
    return (int(score) - 10) // 2


def proficiency_bonus(level: int) -> int:
    return 2 + max(0, (int(level) - 1) // 4)


@dataclass
class DiceRollResult:
    expression: str
    rolls: list[int]
    kept: list[int]
    modifier: int
    total: int
    die_sides: int
    mode: Literal["normal", "advantage", "disadvantage"] = "normal"
    is_critical_success: bool = False
    is_critical_failure: bool = False
    label: str = ""
    dc: int | None = None
    success: bool | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "expression": self.expression,
            "rolls": self.rolls,
            "kept": self.kept,
            "modifier": self.modifier,
            "total": self.total,
            "die_sides": self.die_sides,
            "mode": self.mode,
            "is_critical_success": self.is_critical_success,
            "is_critical_failure": self.is_critical_failure,
            "label": self.label,
            "dc": self.dc,
            "success": self.success,
            **self.extra,
        }


def roll_expression(
    expr: str,
    mode: Literal["normal", "advantage", "disadvantage"] = "normal",
    label: str = "",
    dc: int | None = None,
    rng: random.Random | None = None,
) -> DiceRollResult:
    """Lance une expression de dés comme '1d20+4', '2d6+3', '1d8'."""
    r = rng or random
    clean = (expr or "1d20").strip()
    m = DICE_RE.match(clean)
    if not m:
        # Fallback sécurisé si le LLM envoie un nombre simple
        try:
            val = int(clean)
            return DiceRollResult(
                expression=clean,
                rolls=[val],
                kept=[val],
                modifier=0,
                total=val,
                die_sides=0,
                label=label,
                dc=dc,
                success=(val >= dc) if dc is not None else None,
            )
        except ValueError:
            clean = "1d20"
            m = DICE_RE.match(clean)

    count = max(1, min(20, int(m.group(1) or 1)))
    sides = max(2, min(100, int(m.group(2))))
    mod = int((m.group(3) or "0").replace(" ", ""))

    if count == 1 and sides == 20 and mode in ("advantage", "disadvantage"):
        r1 = r.randint(1, 20)
        r2 = r.randint(1, 20)
        rolls = [r1, r2]
        chosen = max(r1, r2) if mode == "advantage" else min(r1, r2)
        kept = [chosen]
    else:
        rolls = [r.randint(1, sides) for _ in range(count)]
        kept = list(rolls)

    total = sum(kept) + mod
    is_crit_ok = count == 1 and sides == 20 and kept[0] == 20
    is_crit_fail = count == 1 and sides == 20 and kept[0] == 1

    success: bool | None = None
    if dc is not None:
        if is_crit_ok:
            success = True
        elif is_crit_fail:
            success = False
        else:
            success = total >= dc

    return DiceRollResult(
        expression=f"{count}d{sides}{f'+{mod}' if mod > 0 else (str(mod) if mod < 0 else '')}",
        rolls=rolls,
        kept=kept,
        modifier=mod,
        total=total,
        die_sides=sides,
        mode=mode,
        is_critical_success=is_crit_ok,
        is_critical_failure=is_crit_fail,
        label=label,
        dc=dc,
        success=success,
    )


def roll_d20_check(
    stat_score: int,
    proficient: bool = False,
    level: int = 1,
    dc: int | None = None,
    mode: Literal["normal", "advantage", "disadvantage"] = "normal",
    label: str = "",
    bonus: int = 0,
    rng: random.Random | None = None,
) -> DiceRollResult:
    mod = stat_modifier(stat_score) + (proficiency_bonus(level) if proficient else 0) + bonus
    expr = f"1d20{'+' if mod >= 0 else ''}{mod}"
    return roll_expression(expr, mode=mode, label=label, dc=dc, rng=rng)
