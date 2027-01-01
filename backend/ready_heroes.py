"""Héros préfaits, complets et prêts à jouer. Ils n'existent dans la partie qu'une fois choisis par un joueur."""
from __future__ import annotations

import copy
from typing import Any

from . import cyber, rats, srd
from .database import Database


def _hero(name: str, class_id: str, species_id: str, gender: str, color: str, look: str, backstory: str) -> dict[str, Any]:
    return {"name": name, "class_id": class_id, "species_id": species_id, "gender": gender, "avatar_color": color,
            "look": look, "backstory": backstory}


# Leurs portraits sont peints d'avance d'après ces textes : en changer un oblige à repeindre.
READY_HEROES: list[dict[str, Any]] = [
    _hero("Thorin", "guerrier", "nain", "homme", "#d48a53", "Nain trapu, longue barbe rousse tressée, cotte de mailles, grande épée.",
          "Ancien garde des mines du Nord. Il protège ses amis avant sa propre peau."),
    _hero("Lyana", "roublard", "elfe", "femme", "#6da38c", "Elfe fine, cheveux noirs courts, cape grise à capuche, épée courte.",
          "Éclaireuse au passé trouble. Aucune serrure ne lui résiste bien longtemps."),
    _hero("Aldric", "magicien", "humain", "homme", "#7b9acc", "Jeune homme mince, robe bleue usée, bâton de bois sombre, grimoire à la ceinture.",
          "Élève renvoyé d'une académie pour avoir lu le mauvais livre."),
    _hero("Elara", "clerc", "humain", "femme", "#e0c36a", "Femme aux cheveux blonds nattés, chemise de mailles, marteau, symbole solaire.",
          "Guérisseuse de village. Elle a promis de ne plus laisser personne derrière."),
    _hero("Corvus", "rodeur", "tieffelin", "homme", "#a3563f", "Tieffelin à la peau cuivrée, cornes courbes, manteau de voyage, arc long.",
          "Chasseur solitaire, habitué aux regards méfiants des villageois."),
    _hero("Ysolde", "druide", "gnome", "femme", "#7fa650", "Gnome aux cheveux verts ébouriffés, armure de cuir, bâton noueux couvert de mousse.",
          "Elle parle aux arbres et soutient qu'ils répondent."),
    _hero("Milo", "barde", "halfelin", "homme", "#c77bb0", "Halfelin souriant, boucles brunes, veste colorée, luth dans le dos.",
          "Il connaît une chanson sur chaque ville, et une dette dans la plupart."),
    _hero("Ragna", "barbare", "orc", "femme", "#8a9a5b", "Orque musclée à la peau verte, petites défenses, fourrure sur les épaules, énorme hache.",
          "Partie de son clan pour voir la mer. Elle ne l'a pas encore trouvée."),
    _hero("Varek", "guerrier", "drakeide", "homme", "#b5523b", "Drakéide aux écailles rouge sombre, cotte de mailles, grande épée.",
          "Garde du corps sans maître, il cherche une cause qui mérite son feu."),
    _hero("Grik", "magicien", "gobelin", "homme", "#5ba88a", "Petit gobelin aux grandes oreilles, robe trop longue, lunettes rondes, bâton de mage.",
          "Il a appris la magie en volant un livre, puis en volant la suite."),
]


def offers(db: Database, campaign_id: str) -> list[dict[str, Any]]:
    """Préfaits encore libres : ceux du scénario d'abord, puis les nôtres."""
    camp = db.get_campaign(campaign_id) or {}
    taken = {p["name"].casefold() for p in db.list_players(campaign_id, everyone=True)}
    own = [{**copy.deepcopy(h), "scenario": True} for h in (camp.get("director_meta") or {}).get("ready_heroes") or []]
    ours = {cyber.WORLD: cyber.READY_HEROES, rats.WORLD: rats.READY_HEROES}.get(cyber.world_of(camp), READY_HEROES)
    return [h for h in [*own, *ours] if h["name"].casefold() not in taken]


def card(hero: dict[str, Any]) -> dict[str, Any]:
    """Ce qu'un téléphone affiche avant de choisir."""
    cls, species = srd.CLASSES.get(hero.get("class_id", ""), {}), srd.SPECIES.get(hero.get("species_id", ""), {})
    return {"name": hero["name"], "archetype": hero.get("archetype") or cls.get("name", ""), "race": hero.get("race") or species.get("name", ""),
            "icon": cls.get("icon", "🛡️"), "pitch": cls.get("pitch") or hero.get("backstory", "")[:120], "scenario": bool(hero.get("scenario"))}


def pick(db: Database, campaign_id: str, name: str = "") -> dict[str, Any] | None:
    """Le préfait demandé. Sans nom : le premier dont la classe manque au groupe."""
    free = offers(db, campaign_id)
    if name:
        return next((h for h in free if h["name"].casefold() == name.casefold()), None)
    group = {srd.build_of(p)["class"] for p in db.list_players(campaign_id)}

    def role(h: dict[str, Any]) -> str:
        return h.get("class_id") or srd.build_of(h)["class"]

    return next((h for h in free if role(h) not in group), free[0] if free else None)


def sheet(hero: dict[str, Any]) -> dict[str, Any]:
    """Fiche complète, prête pour la base."""
    if hero.get("class_id"):
        return {**hero, **srd.make_hero(hero)}
    out = {k: v for k, v in hero.items() if k != "scenario"}
    return {**out, "hp": out.get("hp_max", 22)}
