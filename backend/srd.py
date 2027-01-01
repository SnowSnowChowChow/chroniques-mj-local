"""Règles de personnage et de magie, d'après le SRD 5.2.1 (« règles 2024 »). Aucune base, aucun modèle.

This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast LLC,
available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0
International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.

Modifications : textes réécrits en français et raccourcis, règles simplifiées pour des débutants à table.
Écarts voulus, tous listés dans docs/REGLES_DND.md.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import cyber, rats
from .database import new_id
from .dice import SKILL_TO_STAT, STAT_NAMES, proficiency_bonus, stat_modifier

STATS = tuple(STAT_NAMES)
MAX_LEVEL = 5  # au-delà, le héros garde les emplacements du niveau 5
START_LEVELS = 3  # les adversaires de la table sont calibrés pour des héros qui ont les PV d'un niveau 3
POINTS = 27
COST = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9}
START_GOLD = 25
FREE_SKILLS = 2  # celles que donne l'historique

_FULL = {1: (2,), 2: (3,), 3: (4, 2), 4: (4, 3), 5: (4, 3, 2)}
_HALF = {1: (2,), 2: (2,), 3: (3,), 4: (3,), 5: (4, 2)}


# ===================== SORTS ET CAPACITÉS =====================
#
# level : 0 = tour de magie (à volonté), 1 et 2 = coûte un emplacement, None = capacité de classe ou d'espèce.
# who : foe, friend, self ou scene. kind : comment le moteur la résout (voir spellcraft.py).
# reach : portée en cases de 1,5 m, bornée à la carte. minutes : durée. focus : demande de la concentration.
# say : mots qui la désignent dans une phrase. bare : ces mots suffisent, sans « je lance ».

def _p(name: str, level: int | None, who: str, kind: str, say: str, text: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "level": level, "who": who, "kind": kind, "say": say, "text": text, "reach": 12, **more}


POWERS: dict[str, dict[str, Any]] = {
    # --- Tours de magie ---
    "trait_feu": _p("Trait de feu", 0, "foe", "attack", r"traits?\s+de\s+feu|(?:carreau|jet)\s+de\s+feu",
                    "Un projectile de feu : 1d10 dégâts s'il touche.", dice="1d10", like=r"\bfeu\b|flamm|enflamm|br[ûu]l"),
    "rayon_givre": _p("Rayon de givre", 0, "foe", "attack", r"rayons?\s+de\s+(?:givre|glace|froid)",
                      "1d8 dégâts de froid, et la cible avance de 3 m de moins.", dice="1d8", effect="gel",
                      like=r"\bglac|givre|\bgel|froid"),
    "flamme_sacree": _p("Flamme sacrée", 0, "foe", "save", r"flammes?\s+sacr[ée]es?|lumi[èe]re\s+sacr[ée]e",
                        "Une lumière tombe sur la cible : 1d8 dégâts, sauf si elle l'évite.", dice="1d8", save="DEX",
                        like=r"sacr|divin|saint|lumi[èe]re|\bfeu\b"),
    "produire_flamme": _p("Flamme en main", 0, "foe", "attack", r"flammes?\s+en\s+main|produi\w+\s+(?:une\s+)?flammes?",
                          "Une flamme éclaire la main du druide, qui la lance : 1d8 dégâts.", dice="1d8",
                          like=r"\bfeu\b|flamm"),
    "moquerie": _p("Moquerie cruelle", 0, "foe", "save", r"moqueries?\s+(?:cruelles?|cinglantes?)|moquerie",
                   "Une insulte magique : 1d6 dégâts, et la cible rate plus facilement sa prochaine attaque.",
                   dice="1d6", save="SAG", effect="moque", like=r"insult|moqu"),
    "assistance": _p("Assistance", 0, "friend", "buff", r"assistance|guidance",
                     "Un allié ajoute 1d4 à ses jets de compétence.", reach=1, minutes=1, focus=True, effect="assistance"),
    "lumiere": _p("Lumière", 0, "scene", "scene", r"lumi[èe]re|[ée]clairer?", "Un objet éclaire comme une torche pendant une heure.",
                  minutes=60),
    "main_mage": _p("Main de mage", 0, "scene", "scene", r"mains?\s+d[eu]\s+mage|main\s+(?:spectrale|magique)|l[ée]vit\w*|t[ée]l[ée]kin\w*",
                    "Une main fantôme déplace un objet léger, à 9 m au plus. Elle ne peut pas frapper."),
    "illusion": _p("Illusion mineure", 0, "scene", "scene", r"illusions?(?:\s+mineures?)?",
                   "Un son, ou l'image immobile d'un petit objet, pendant une minute."),
    # --- Niveau 1 ---
    "projectile": _p("Projectile magique", 1, "foe", "missile", r"projectiles?\s+magiques?|missiles?\s+magiques?",
                     "Trois fléchettes de force qui ne ratent jamais : 1d4+1 dégâts chacune."),
    "bouclier": _p("Bouclier", 1, "self", "reaction", r"(?:sort\s+(?:de\s+)?)?bouclier(?:\s+magique)?",
                   "Se lance tout seul quand un coup va toucher : +5 en défense jusqu'à votre prochain tour."),
    "mains_brulantes": _p("Mains brûlantes", 1, "foe", "save", r"mains?\s+br[ûu]lantes?",
                          "Un éventail de flammes de 4,5 m : 3d6 dégâts, la moitié pour ceux qui l'évitent.",
                          dice="3d6", more="1d6", save="DEX", half=True, area="cone", reach=3),
    "armure_mage": _p("Armure de mage", 1, "friend", "buff", r"armure\s+d[eu]\s+(?:mage|magicien)|armure\s+magique",
                      "Pour qui ne porte pas d'armure : défense de 13 + Dextérité pendant huit heures.",
                      reach=1, minutes=480, effect="armure_mage"),
    "sommeil": _p("Sommeil", 1, "foe", "save", r"sommeil|(?<!m['’])endor[ms]\w*",
                  "Un petit groupe vacille puis s'endort. Un coup réveille le dormeur.", save="SAG", area=3, focus=True,
                  minutes=1, effect="endormi", bare=r"\bj['’]endor[ms]\w*"),
    "vague_tonnante": _p("Vague tonnante", 1, "foe", "save", r"(?:vague|onde)\s+(?:tonnante|de\s+choc|de\s+tonnerre)",
                         "Une onde de choc juste devant soi : 2d8 dégâts et la cible est repoussée de 3 m, moitié si elle résiste.",
                         dice="2d8", more="1d8", save="CON", half=True, area="wave", reach=3, push=2),
    "soins": _p("Soins", 1, "friend", "heal", r"(?:sort\s+de\s+)?soins?|gu[ée]rison",
                "Touchez quelqu'un : il récupère 2d8 PV + votre bonus de magie.", dice="2d8", more="2d8", reach=1,
                bare=r"\bsoign\w*|\bgu[ée]ri(?:s|r|t)?\b"),
    "mot_guerison": _p("Mot de guérison", 1, "friend", "heal", r"(?:mots?|paroles?)\s+de\s+gu[ée]rison",
                       "D'un mot, à 18 m : 2d4 PV + votre bonus de magie, et vous pouvez encore agir.",
                       dice="2d4", more="2d4", bonus=True),
    "benediction": _p("Bénédiction", 1, "friend", "buff", r"b[ée]n[ée]diction", "Jusqu'à trois alliés ajoutent 1d4 à leurs attaques.",
                      reach=6, minutes=1, focus=True, effect="beni", crowd=3, bare=r"\bje\s+(?:nous\s+|les\s+|l[ea]\s+)?b[ée]ni(?:s|r)\b"),
    "eclair_guide": _p("Éclair guidé", 1, "foe", "attack", r"[ée]clairs?\s+guid[ée]s?|rayon\s+(?:tra[çc]ant|guid[ée])",
                       "Un trait de lumière : 4d6 dégâts, et l'attaque suivante contre la cible a l'avantage.",
                       dice="4d6", more="1d6", effect="repere"),
    "bouclier_foi": _p("Bouclier de la foi", 1, "friend", "buff", r"bouclier\s+de\s+(?:la\s+)?foi",
                       "+2 en défense pour un allié pendant dix minutes, et vous pouvez encore agir.",
                       minutes=10, focus=True, bonus=True, effect="bouclier_foi"),
    "lueurs": _p("Lueurs féeriques", 1, "foe", "save", r"lueurs?\s+f[ée]+riques?",
                 "Des lueurs entourent les ennemis : tout le monde a l'avantage pour les attaquer.",
                 save="DEX", area=4, focus=True, minutes=1, effect="feerique"),
    "enchevetrement": _p("Enchevêtrement", 1, "foe", "save", r"enchev[êe]tr\w*|(?:pousser|surgir|invoqu\w*|sort\s+de)\b.{0,20}(?:racines|ronces|lianes|plantes)",
                         "Des plantes immobilisent les ennemis d'une zone, plus faciles à toucher.",
                         save="FOR", area=4, focus=True, minutes=1, effect="entrave"),
    "marque": _p("Marque du chasseur", 1, "foe", "mark", r"marque\s+du\s+chasseur",
                 "Désignez une proie : chaque attaque réussie contre elle fait 1d6 dégâts de plus. Deux fois par jour sans emplacement.",
                 minutes=60, focus=True, bonus=True, effect="marque", free=2,
                 bare=r"\bje\s+(?:l[ea]\s+)?marque\b.{0,30}(?:proie|cible|\bl[ea]\s+marque)|\bmarque\s+du\s+chasseur"),
    "charme": _p("Charme-personne", 1, "foe", "save", r"charme[- ](?:une\s+)?personne|(?:sort\s+de\s+)?charme\b",
                 "Un humanoïde vous prend pour un ami pendant une heure, sauf s'il résiste. Il saura ensuite.",
                 save="SAG", effect="charme", minutes=60, social=True, person=True, reach=6,
                 bare=r"\b(?:je\s+(?:l[ea]\s+)?|j['’])charm\w+"),
    "detection": _p("Détection de la magie", 1, "scene", "scene", r"d[ée]tect\w*\s+(?:de\s+)?(?:la\s+)?magie",
                    "Vous sentez la magie à 9 m autour de vous pendant dix minutes.", minutes=10, focus=True),
    "injonction": _p("Injonction", 1, "foe", "save", r"injonctions?", "Un ordre d'un mot (« halte », « fuis ») : la cible perd son prochain tour, sauf si elle résiste.",
                     save="SAG", effect="halte", social=True),
    # --- Niveau 2 ---
    "rayon_ardent": _p("Rayon ardent", 2, "foe", "attack", r"rayons?\s+ardents?", "Trois rayons de feu : 2d6 dégâts chacun s'il touche.",
                       dice="2d6", shots=3),
    "pas_brumeux": _p("Foulée brumeuse", 2, "self", "step", r"(?:foul[ée]e|pas)\s+brum\w+|t[ée]l[ée]port\w*",
                      "Vous disparaissez et reparaissez à 9 m, loin des ennemis, et vous pouvez encore agir.", bonus=True),
    "fracassement": _p("Fracassement", 2, "foe", "save", r"fracassement", "Un bruit terrible dans une zone : 3d8 dégâts, moitié si on résiste.",
                       dice="3d8", more="1d8", save="CON", half=True, area=5),
    "immobilisation": _p("Immobiliser une personne", 2, "foe", "save", r"immobilis\w+\s+(?:de\s+|une\s+)?personne|paralys\w*",
                         "Un humanoïde est paralysé tant qu'il ne résiste pas.", save="SAG", focus=True, minutes=1,
                         effect="paralyse", person=True),
    "arme_spirituelle": _p("Arme spirituelle", 2, "foe", "spirit", r"armes?\s+spirituelles?",
                           "Une arme de lumière frappe : 1d8 dégâts + votre bonus. Elle peut frapper encore à chaque tour, en plus de votre action.",
                           dice="1d8", more="1d8", focus=True, minutes=1, bonus=True),
    "aide": _p("Aide", 2, "friend", "aid", r"sort\s+d['’]aide|lanc\w*\s+aide\b", "Trois alliés gagnent 5 PV et 5 PV maximum pendant huit heures.",
               reach=6, minutes=480, crowd=3, effect="aide"),
    # --- Capacités ---
    "second_souffle": _p("Second souffle", None, "self", "wind", r"second\s+souffle", "Récupérez 1d10 PV + votre niveau, et vous pouvez encore agir.",
                         bonus=True, uses=2, short=1, bare=r"\bsecond\s+souffle|\breprend\w*\s+mon\s+souffle"),
    "rage": _p("Rage", None, "self", "rage", r"\brage\b", "Jusqu'à la fin du combat : dégâts reçus divisés par deux, +2 dégâts avec la Force. Pas de sorts.",
               bonus=True, uses=2, short=1, minutes=10, effect="rage", bare=r"\b(?:entre|mets|laisse)\w*\b.{0,20}\brage\b|\benrag\w*"),
    "inspiration": _p("Inspiration bardique", None, "friend", "buff", r"inspir\w*", "Un allié pourra ajouter 1d6 à un jet raté dans l'heure.",
                      bonus=True, uses="CHA", minutes=60, effect="inspire", other=True, bare=r"\b(?:j['’]|je\s+(?:l['’])?)inspir\w*"),
    "souffle_dragon": _p("Souffle de dragon", None, "foe", "save", r"souffle\s+(?:de|du|draconique|enflamm)\w*", "Un cône de feu de 4,5 m : 1d10 dégâts, moitié si on l'évite.",
                         dice="1d10", save="DEX", half=True, area="cone", reach=3, uses="prof", bare=r"\bcrach\w*\s+(?:du\s+|le\s+)?feu|\bsouffle\s+(?:de\s+)?(?:dragon|feu|draconique)"),
}
for _id, _power in POWERS.items():
    _power["id"] = _id


# ===================== CLASSES =====================

def _item(name: str, kind: str, text: str = "", **more: Any) -> dict[str, Any]:
    return {"name": name, "kind": kind, "quantity": 1, "description": text, **more}


def _weapon(name: str, damage: str, stat: str, text: str = "", **more: Any) -> dict[str, Any]:
    return _item(name, "weapon", text, damage=damage, stat=stat, equipped=False, **more)


def _stats(*values: int) -> dict[str, int]:
    return dict(zip(STATS, values))


_PACK = [_item("Potion de soin mineure", "consumable", "Rend des PV.", heal="2d4+2") | {"quantity": 2},
         _item("Torche", "misc", "Éclaire dans l'obscurité.") | {"quantity": 3}]
_LONGBOW = _weapon("Arc long", "1d8", "DEX", "Porte sur toute la carte.")
_SHORTSWORD = _weapon("Épée courte", "1d6", "DEX", "Légère et rapide.")
_DAGGERS = _weapon("Dagues", "1d4", "DEX", "Faciles à cacher.")

# kits : équipement de départ. ac = (base, Dextérité maximum comptée, bonus fixe).
CLASSES: dict[str, dict[str, Any]] = {
    "guerrier": {
        "name": "Guerrier", "icon": "⚔️", "pitch": "Solide et simple à jouer. Il frappe fort et encaisse.", "die": 10, "stat": "",
        "main": "FOR", "saves": ("FOR", "CON"), "pick": 2,
        "skills": ["Athlétisme", "Intimidation", "Acrobaties", "Histoire", "Intuition", "Persuasion", "Perception", "Survie"],
        "advice": ["Athlétisme", "Intimidation", "Perception", "Survie", "Intuition"],
        "powers": ["second_souffle"], "traits": ["Style de défense : +1 en défense avec une armure (déjà compté)."],
        "kits": {
            "lourd": {"name": "Armure lourde et grande épée", "ac": (16, 0, 1), "stats": _stats(15, 13, 14, 8, 12, 10), "bonus": {"FOR": 2, "DEX": 1},
                      "items": [_weapon("Épée à deux mains", "2d6", "FOR", "Lourde et redoutable."), _weapon("Javelots", "1d6", "FOR", "Se lancent.", thrown=True),
                                _item("Cotte de mailles", "armor", "Armure robuste.")]},
            "archer": {"name": "Armure légère et arc long", "ac": (12, 9, 1), "stats": _stats(12, 15, 14, 8, 13, 10), "bonus": {"DEX": 2, "SAG": 1},
                       "items": [_LONGBOW, _SHORTSWORD, _item("Armure de cuir clouté", "armor", "Souple.")]},
        }},
    "barbare": {
        "name": "Barbare", "icon": "🪓", "pitch": "Une force de la nature. Sa rage divise les dégâts par deux.", "die": 12, "stat": "",
        "main": "FOR", "saves": ("FOR", "CON"), "pick": 2,
        "skills": ["Athlétisme", "Intimidation", "Nature", "Perception", "Survie"],
        "advice": ["Athlétisme", "Survie", "Intimidation", "Perception", "Nature"],
        "powers": ["rage"], "traits": ["Sans armure, sa défense compte la Dextérité et la Constitution (déjà compté)."],
        "kits": {"hache": {"name": "Grande hache", "ac": (10, 9, "CON"), "stats": _stats(15, 13, 14, 8, 12, 10), "bonus": {"FOR": 2, "DEX": 1},
                           "items": [_weapon("Hache à deux mains", "1d12", "FOR", "Énorme."), _weapon("Hachettes", "1d6", "FOR", "Se lancent.", thrown=True)]}}},
    "roublard": {
        "name": "Roublard", "icon": "🗡️", "pitch": "Discret et rusé. Il frappe là où ça fait mal et ouvre les serrures.", "die": 8, "stat": "",
        "main": "DEX", "saves": ("DEX", "INT"), "pick": 4,
        "skills": ["Discrétion", "Perception", "Tromperie", "Acrobaties", "Athlétisme", "Intuition", "Intimidation", "Investigation", "Persuasion", "Escamotage"],
        "advice": ["Discrétion", "Perception", "Escamotage", "Investigation", "Tromperie", "Acrobaties", "Persuasion"],
        "gift": ["Crochetage"], "powers": [],
        "traits": ["Attaque sournoise : dégâts en plus quand un allié est au contact de la cible, ou avec l'avantage.",
                   "Expert dans deux compétences : bonus de maîtrise doublé."],
        "kits": {"ombre": {"name": "Épée courte et arc court", "ac": (11, 9, 0), "stats": _stats(8, 15, 14, 13, 12, 10), "bonus": {"DEX": 2, "INT": 1},
                           "items": [_SHORTSWORD, _weapon("Arc court", "1d6", "DEX", "Porte sur toute la carte."), _DAGGERS,
                                     _item("Armure de cuir", "armor", "Silencieuse."), _item("Outils de voleur", "misc", "Pour les serrures et les pièges.")]}}},
    "rodeur": {
        "name": "Rôdeur", "icon": "🏹", "pitch": "Chasseur et pisteur. Son arc touche de loin, avec un peu de magie.", "die": 10, "stat": "SAG",
        "main": "DEX", "saves": ("FOR", "DEX"), "pick": 3, "slots": _HALF, "cantrips": 0, "prepared": (2, 3, 4, 5, 6),
        "skills": ["Survie", "Perception", "Discrétion", "Nature", "Athlétisme", "Intuition", "Investigation"],
        "advice": ["Survie", "Perception", "Discrétion", "Nature", "Athlétisme", "Investigation"],
        "always": ["marque"], "learn": ["soins", "enchevetrement", "detection", "aide"], "powers": [], "traits": [],
        "kits": {"arc": {"name": "Arc long et épée courte", "ac": (12, 9, 0), "stats": _stats(12, 15, 13, 10, 14, 8), "bonus": {"DEX": 2, "CON": 1},
                         "items": [_LONGBOW, _SHORTSWORD, _item("Armure de cuir clouté", "armor", "Souple.")]}}},
    "clerc": {
        "name": "Clerc", "icon": "✨", "pitch": "Il soigne le groupe, le protège et frappe avec la lumière.", "die": 8, "stat": "SAG",
        "main": "SAG", "saves": ("SAG", "CHA"), "pick": 2, "slots": _FULL, "cantrips": 3, "prepared": (4, 5, 6, 7, 9),
        "skills": ["Médecine", "Intuition", "Histoire", "Persuasion"], "advice": ["Médecine", "Intuition", "Persuasion", "Perception", "Histoire"],
        "small": ["flamme_sacree", "assistance", "lumiere"],
        "learn": ["soins", "eclair_guide", "benediction", "bouclier_foi", "mot_guerison", "arme_spirituelle", "aide", "immobilisation", "injonction", "detection"],
        "powers": [], "traits": [],
        "kits": {"foi": {"name": "Marteau, bouclier et chemise de mailles", "ac": (13, 2, 2), "stats": _stats(13, 10, 14, 8, 15, 12), "bonus": {"SAG": 2, "FOR": 1},
                         "items": [_weapon("Marteau de guerre", "1d8", "FOR", "Béni."), _item("Chemise de mailles et bouclier", "armor", "Bonne protection."),
                                   _item("Symbole sacré", "misc", "Pour lancer ses sorts.")]}}},
    "druide": {
        "name": "Druide", "icon": "🌿", "pitch": "La nature lui répond : il soigne, enracine et brûle.", "die": 8, "stat": "SAG",
        "main": "SAG", "saves": ("INT", "SAG"), "pick": 2, "slots": _FULL, "cantrips": 2, "prepared": (4, 5, 6, 7, 9),
        "skills": ["Nature", "Survie", "Perception", "Médecine", "Arcanes", "Intuition"], "advice": ["Nature", "Survie", "Perception", "Médecine", "Intuition"],
        "small": ["produire_flamme", "assistance"],
        "learn": ["soins", "enchevetrement", "vague_tonnante", "lueurs", "mot_guerison", "immobilisation", "aide", "charme", "detection"],
        "powers": [], "traits": [],
        "kits": {"nature": {"name": "Bâton, bouclier et armure de cuir", "ac": (11, 9, 2), "stats": _stats(8, 13, 14, 12, 15, 10), "bonus": {"SAG": 2, "DEX": 1},
                            "items": [_weapon("Bâton noueux", "1d6", "FOR", "Sert aussi à lancer les sorts."), _item("Armure de cuir et bouclier", "armor", "Légère.")]}}},
    "barde": {
        "name": "Barde", "icon": "🎶", "pitch": "Il charme, encourage ses amis et se moque des ennemis.", "die": 8, "stat": "CHA",
        "main": "CHA", "saves": ("DEX", "CHA"), "pick": 3, "slots": _FULL, "cantrips": 2, "prepared": (4, 5, 6, 7, 9),
        "skills": sorted({s.capitalize() for s in SKILL_TO_STAT if s not in ("athletisme", "discretion", "medecine", "representation")}),
        "advice": ["Représentation", "Persuasion", "Tromperie", "Intuition", "Discrétion", "Perception"],
        "small": ["moquerie", "main_mage", "illusion", "lumiere"],
        "learn": ["mot_guerison", "charme", "sommeil", "vague_tonnante", "lueurs", "fracassement", "immobilisation", "soins", "injonction", "aide", "detection"],
        "powers": ["inspiration"], "traits": [],
        "kits": {"scene": {"name": "Dagues, instrument et armure de cuir", "ac": (11, 9, 0), "stats": _stats(8, 14, 13, 10, 12, 15), "bonus": {"CHA": 2, "CON": 1},
                           "items": [_DAGGERS, _item("Armure de cuir", "armor", "Légère."), _item("Luth", "misc", "Son instrument.")]}}},
    "magicien": {
        "name": "Magicien", "icon": "🔮", "pitch": "Fragile, mais le plus varié : feu, sommeil, boucliers.", "die": 6, "stat": "INT",
        "main": "INT", "saves": ("INT", "SAG"), "pick": 2, "slots": _FULL, "cantrips": 3, "prepared": (4, 5, 6, 7, 9),
        "skills": ["Arcanes", "Histoire", "Investigation", "Intuition", "Médecine", "Nature"],
        "advice": ["Arcanes", "Investigation", "Histoire", "Perception", "Intuition"],
        "small": ["trait_feu", "rayon_givre", "main_mage", "lumiere", "illusion"],
        "learn": ["projectile", "bouclier", "sommeil", "mains_brulantes", "armure_mage", "rayon_ardent", "pas_brumeux", "fracassement", "immobilisation",
                  "vague_tonnante", "charme", "detection"],
        "powers": [], "traits": ["Restauration arcanique : une fois par jour, un repos court lui rend un peu de magie."],
        "kits": {"grimoire": {"name": "Bâton et grimoire", "ac": (10, 9, 0), "stats": _stats(8, 14, 13, 15, 12, 10), "bonus": {"INT": 2, "CON": 1},
                              "items": [_weapon("Bâton de mage", "1d6", "FOR", "Sert aussi à lancer les sorts."), _DAGGERS, _item("Grimoire", "misc", "Ses sorts y sont écrits.")]}}},
}

SPECIES: dict[str, dict[str, Any]] = {
    "humain": {"name": "Humain", "icon": "🧑", "pitch": "Polyvalent : une compétence de plus, et relance un jet raté par jour.", "skills": 1},
    "elfe": {"name": "Elfe", "icon": "🧝", "pitch": "Sens aiguisés : maîtrise la Perception, voit dans le noir, aucune magie ne l'endort.", "gift": ["Perception"]},
    "nain": {"name": "Nain", "icon": "🧔", "pitch": "Coriace : des points de vie en plus à chaque niveau, voit dans le noir.", "hp": 1},
    "halfelin": {"name": "Halfelin", "icon": "🍀", "pitch": "Chanceux : relance le dé quand il fait 1."},
    "gnome": {"name": "Gnome", "icon": "🧙", "pitch": "Malin : connaît Illusion mineure, voit dans le noir.", "powers": ["illusion"]},
    "orc": {"name": "Orc", "icon": "💪", "pitch": "Tenace : une fois par jour, reste debout avec 1 PV au lieu de tomber."},
    "goliath": {"name": "Goliath", "icon": "⛰️", "pitch": "Colossal : 1,5 m de plus par tour, encaisse une partie d'un gros coup.", "pace": 1},
    "drakeide": {"name": "Drakéide", "icon": "🐉", "pitch": "Sang de dragon : crache un cône de feu deux fois par jour.", "powers": ["souffle_dragon"]},
    # Absent des espèces jouables du SRD : ajouté pour la table, d'après la ruse des gobelins du bestiaire.
    "gobelin": {"name": "Gobelin", "icon": "👺", "pitch": "Insaisissable : quitte le contact d'un ennemi sans prendre de coup, maîtrise la Discrétion.", "gift": ["Discrétion"], "slippery": True},
    "tieffelin": {"name": "Tieffelin", "icon": "😈", "pitch": "Sang infernal : connaît Trait de feu, voit dans le noir.", "powers": ["trait_feu"]},
}

# Un monde à part a ses propres listes, sur les mêmes mécaniques (voir cyber.py et rats.py).
_PACKS, _GOLD, _WORDS = {"": _PACK}, {"": START_GOLD}, {"": {}}
for _book, _tables in ((cyber, cyber.tables(_p, _item, _weapon, _stats, _FULL, _HALF)), (rats, rats.tables(POWERS, _item, _weapon, _stats, _FULL))):
    _powers, _classes, _species, _PACKS[_book.WORLD] = _tables
    _GOLD[_book.WORLD], _WORDS[_book.WORLD] = _book.START_GOLD, _book.WORDS
    for _id, _power in _powers.items():
        _power["id"] = _id
    POWERS.update(_powers)
    CLASSES.update(_classes)
    SPECIES.update(_species)


def world(build: dict[str, Any]) -> str:
    """Le monde de ce héros : 'cyber', 'rats', ou '' pour la fantasy."""
    return CLASSES.get(build.get("class") or "", {}).get("world", "")


def kin(build: dict[str, Any]) -> str:
    """L'espèce dont le héros a la capacité : une origine cyberpunk reprend celle d'une espèce du SRD."""
    return SPECIES.get(build["species"], {}).get("like", build["species"])


# Fiches écrites avant ces règles, prétirés de scénario et créations libres : la classe se lit dans l'archétype.
_CLASS_WORDS = (
    ("clerc", r"clerc|pr[êe]tre|cur[ée]\b|gu[ée]risseu"), ("druide", r"druid|cham[ae]n"), ("barde", r"\bbarde|m[ée]nestrel"),
    ("magicien", r"\bmages?\b|magicien|sorci|ensorcel|occult|technomanc"),
    ("barbare", r"barbare|berserk"), ("rodeur", r"r[ôo]deu|ranger|pisteu|\barch[eè]re?\b|chasseu"),
    ("roublard", r"voleu|roublard|assassin|cambriol"), ("guerrier", r"guerri|chevali|soldat|mercenaire|paladin"),
)
_SPECIES_WORDS = (("halfelin", r"halfelin|hobbit"), ("drakeide", r"drak[ée]ide|dragon"), ("tieffelin", r"tieff?elin|tiefling"),
                  ("goliath", r"goliath"), ("elfe", r"\belfe|elfique"), ("gobelin", r"gob[ei]?lin"), ("nain", r"\bnain"), ("gnome", r"gnome"),
                  ("orc", r"\borcs?\b|\borque"), ("humain", r"humain"))


# ===================== LECTURE D'UNE FICHE =====================

def build_of(player: dict[str, Any]) -> dict[str, Any]:
    """Classe, sorts et réserves du héros. Une fiche d'avant ces règles reçoit ceux de son archétype."""
    stored = player.get("build") or {}
    if stored.get("v"):
        return copy.deepcopy(stored)
    arch, race = str(player.get("archetype") or ""), str(player.get("race") or "")
    cls = next((c for c, words in _CLASS_WORDS if re.search(words, arch, re.I)), "")
    # « Elfe magicienne » écrit dans l'origine donnait déjà des sorts.
    cls = cls or next((c for c, words in _CLASS_WORDS[:4] if re.search(words, race, re.I)), "")
    species = next((s for s, words in _SPECIES_WORDS if re.search(words, race, re.I)), "")
    stats = player.get("stats") or {}
    out = {"v": 1, "class": cls, "species": species, "stat": "", "cantrips": [], "spells": [], "used": {}, "effects": [], "focus": None}
    if CLASSES.get(cls, {}).get("stat"):
        out["stat"] = max(("INT", "SAG", "CHA"), key=lambda s: int(stats.get(s, 10)))
    out.update(default_spells(cls, int(player.get("level", 1))))
    return out


def _slots_max(cls: str, level: int) -> dict[int, int]:
    table = CLASSES.get(cls, {}).get("slots")
    return {i + 1: n for i, n in enumerate(table[min(MAX_LEVEL, max(1, level))])} if table else {}


def slots(build: dict[str, Any], level: int) -> dict[int, dict[str, int]]:
    used = build.get("used") or {}
    return {n: {"max": top, "left": max(0, top - int(used.get(str(n), 0)))} for n, top in _slots_max(build["class"], level).items()}


def default_spells(cls: str, level: int) -> dict[str, list[str]]:
    c = CLASSES.get(cls, {})
    if not c.get("slots"):
        return {"cantrips": [], "spells": []}
    top = max(_slots_max(cls, level))
    count = c["prepared"][min(MAX_LEVEL, max(1, level)) - 1]
    return {"cantrips": list(c.get("small", []))[:c["cantrips"] + (1 if level >= 4 else 0)],
            "spells": [s for s in c["learn"] if POWERS[s]["level"] <= top][:count]}


def known(build: dict[str, Any]) -> list[str]:
    """Tout ce que le héros sait faire, capacités comprises, sans doublon."""
    c, s = CLASSES.get(build["class"], {}), SPECIES.get(build["species"], {})
    return [p for p in dict.fromkeys([*c.get("powers", []), *s.get("powers", []), *build["cantrips"], *c.get("always", []), *build["spells"]])
            if p in POWERS]


def cast_stat(player: dict[str, Any], build: dict[str, Any]) -> str:
    stats = player.get("stats") or {}
    return build.get("stat") or max(("INT", "SAG", "CHA"), key=lambda s: int(stats.get(s, 10)))


def modifier(player: dict[str, Any], stat: str) -> int:
    return stat_modifier(int((player.get("stats") or {}).get(stat, 10)))


def spell_bonus(player: dict[str, Any], build: dict[str, Any]) -> int:
    return modifier(player, cast_stat(player, build)) + proficiency_bonus(int(player.get("level", 1)))


def save_dc(player: dict[str, Any], build: dict[str, Any], power: dict[str, Any] | None = None) -> int:
    stat = "CON" if power and power["id"] == "souffle_dragon" else cast_stat(player, build)
    return 8 + modifier(player, stat) + proficiency_bonus(int(player.get("level", 1)))


def uses_max(player: dict[str, Any], power: dict[str, Any]) -> int:
    top = power.get("uses", 0)
    if top == "prof":
        return proficiency_bonus(int(player.get("level", 1)))
    return max(1, modifier(player, top)) if isinstance(top, str) else int(top)


def uses_left(player: dict[str, Any], build: dict[str, Any], power: dict[str, Any]) -> int:
    return max(0, uses_max(player, power) - int((build.get("used") or {}).get(power["id"], 0)))


def has_effect(build: dict[str, Any], key: str) -> bool:
    return any(e["key"] == key for e in build.get("effects") or [])


def armor_class(player: dict[str, Any]) -> int:
    """Défense de la fiche, plus ce que la magie y ajoute."""
    base, build = int(player.get("ac", 10)), player.get("build") or {}
    if not build.get("effects"):
        return base
    if has_effect(build, "armure_mage"):
        base = max(base, 13 + modifier(player, "DEX"))
    return base + (2 if has_effect(build, "bouclier_foi") else 0)


def slippery(player: dict[str, Any]) -> bool:
    return bool(SPECIES.get(build_of(player)["species"], {}).get("slippery"))


def pace(player: dict[str, Any]) -> int:
    """Cases de déplacement en plus."""
    return int(SPECIES.get(build_of(player)["species"], {}).get("pace", 0))


def expert_in(player: dict[str, Any], build: dict[str, Any]) -> list[str]:
    if build["class"] != "roublard" and not CLASSES.get(build["class"], {}).get("sneak"):
        return []
    owned = list(player.get("proficient_skills") or [])
    first = [s for s in ("Discrétion", "Crochetage") if s in owned]
    return [*first, *(s for s in owned if s not in first)][:2]


def hit_dice(player: dict[str, Any], build: dict[str, Any]) -> tuple[int, int]:
    """(dés de vie restants, faces)."""
    die = CLASSES.get(build["class"], {}).get("die", 0)
    top = int(player.get("level", 1)) + START_LEVELS - 1
    return max(0, top - int((build.get("used") or {}).get("des", 0))) if die else 0, die


def cost_label(player: dict[str, Any], build: dict[str, Any], power: dict[str, Any]) -> str:
    if power["level"] is None:
        return f"{uses_left(player, build, power)} fois encore"
    return "à volonté" if power["level"] == 0 else f"niveau {power['level']}"


def view(player: dict[str, Any]) -> dict[str, Any]:
    """Ce que les écrans et le MJ lisent : sorts, emplacements, capacités et effets en cours."""
    build = build_of(player)
    level = int(player.get("level", 1))
    left = slots(build, level)
    spells = []
    for pid in known(build):
        p = POWERS[pid]
        ready = (uses_left(player, build, p) > 0 if p["level"] is None else p["level"] == 0
                 or any(n >= p["level"] and s["left"] for n, s in left.items())
                 or bool(p.get("free")) and int(build["used"].get(pid, 0)) < p["free"]
                 or (build.get("focus") or {}).get("power") == pid and p["kind"] in ("mark", "spirit"))
        spells.append({"id": pid, "name": p["name"], "level": p["level"], "who": p["who"], "bonus": bool(p.get("bonus")),
                       "auto": p["kind"] == "reaction", "text": p["text"], "cost": cost_label(player, build, p), "ready": ready})
    focus = (build.get("focus") or {}).get("power", "")
    species, cls = SPECIES.get(build["species"], {}), CLASSES.get(build["class"], {})
    dice, die = hit_dice(player, build)
    return {
        "class": build["class"], "class_name": cls.get("name", ""), "species": build["species"],
        "caster": bool(_slots_max(build["class"], level)), "slots": [{"level": n, **s} for n, s in left.items()], "powers": spells,
        "dc": save_dc(player, build) if spells else 0, "attack": spell_bonus(player, build) if spells else 0,
        "focus": POWERS[focus]["name"] if focus in POWERS else "",
        "effects": list(dict.fromkeys(e["name"] for e in build.get("effects") or [])),
        "traits": [*cls.get("traits", []), *([species["pitch"]] if species else [])],
        "expert": expert_in(player, build), "hit_dice": f"{dice}d{die}" if die else "",
    }


def summary(player: dict[str, Any]) -> str:
    """Une ligne pour le MJ et pour les questions hors jeu. '' si le héros n'a rien de particulier."""
    v = view(player)
    parts = []
    if v["powers"]:
        parts.append("sorts et capacités : " + ", ".join(f"{p['name']} ({p['cost']})" for p in v["powers"]))
    if v["slots"]:
        parts.append("emplacements restants : " + ", ".join(f"{s['left']}/{s['max']} de niveau {s['level']}" for s in v["slots"]))
    if v["effects"]:
        parts.append("effets en cours : " + ", ".join(v["effects"]))
    if v["focus"]:
        parts.append(f"concentré sur {v['focus']}")
    return " ; ".join(parts)


# ===================== CRÉATION =====================

class RuleError(ValueError):
    """Création refusée, avec une phrase à montrer au joueur."""


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise RuleError(message)


def start_hp(cls: str, species: str, con: int) -> int:
    die, mod = CLASSES[cls]["die"], stat_modifier(con) + SPECIES[species].get("hp", 0)
    return die + mod + (START_LEVELS - 1) * max(1, die // 2 + 1 + mod)


def _defense(kit: dict[str, Any], stats: dict[str, int]) -> int:
    base, cap, extra = kit["ac"]
    return base + min(cap, stat_modifier(stats["DEX"])) + (stat_modifier(stats[extra]) if isinstance(extra, str) else extra)


def skill_count(cls: str, species: str) -> int:
    return CLASSES[cls]["pick"] + FREE_SKILLS + SPECIES[species].get("skills", 0)


def make_hero(choice: dict[str, Any]) -> dict[str, Any]:
    """Fiche complète à partir de choix simples. Tout ce qui n'est pas choisi prend la valeur conseillée."""
    cls, species = str(choice.get("class_id") or ""), str(choice.get("species_id") or "")
    _need(cls in CLASSES, "Choisissez une classe de la liste.")
    _need(species in SPECIES and SPECIES[species].get("world") == CLASSES[cls].get("world"), "Choisissez une espèce de la liste.")
    c, s = CLASSES[cls], SPECIES[species]
    kit_id = choice.get("kit") or next(iter(c["kits"]))
    _need(kit_id in c["kits"], "Choisissez un équipement proposé pour cette classe.")
    kit = c["kits"][kit_id]

    base, bonus = choice.get("base") or kit["stats"], choice.get("bonus") or kit["bonus"]
    _need(set(base) == set(STATS), "Il faut une valeur pour chacune des six caractéristiques.")
    _need(all(v in COST for v in base.values()), "Avant les bonus, chaque caractéristique va de 8 à 15.")
    spent = sum(COST[v] for v in base.values())
    _need(spent <= POINTS, f"Ces caractéristiques coûtent {spent} points, le maximum est {POINTS}.")
    _need(set(bonus) <= set(STATS) and sorted(v for v in bonus.values() if v) in ([1, 2], [1, 1, 1]),
          "Les bonus sont +2 et +1, ou trois fois +1, sur des caractéristiques différentes.")
    stats = {k: base[k] + int(bonus.get(k, 0)) for k in STATS}

    total = skill_count(cls, species)
    skills = list(dict.fromkeys(choice.get("skills") if choice.get("skills") is not None else c["advice"][:total]))
    _need(all(k.lower() in SKILL_TO_STAT for k in skills) and len(skills) <= total, f"Choisissez au plus {total} compétences de la liste.")
    _need(sum(k not in c["skills"] for k in skills) <= total - c["pick"],
          f"Au moins {c['pick']} compétences doivent venir de la liste du {c['name']}.")
    skills = list(dict.fromkeys([*skills, *c.get("gift", []), *s.get("gift", [])]))

    magic = default_spells(cls, 1)
    for key, pool, count, what in (("cantrips", c.get("small", []), c.get("cantrips", 0), "tours de magie"),
                                   ("spells", [p for p in c.get("learn", []) if POWERS[p]["level"] == 1], (c.get("prepared") or [0])[0], "sorts")):
        if choice.get(key) is not None:
            picked = list(dict.fromkeys(choice[key]))
            _need(set(picked) <= set(pool), f"Un des {what} choisis n'est pas dans la liste du {c['name']}.")
            _need(len(picked) == min(count, len(pool)), f"Choisissez exactement {min(count, len(pool))} {what}.")
            magic[key] = picked

    bag = [{**copy.deepcopy(i), "id": new_id("item")} for i in [*kit["items"], *_PACKS[c.get("world", "")]]]
    bag[0]["equipped"] = True
    for item in bag:
        if item["kind"] == "armor":
            item["equipped"] = True
    hp = start_hp(cls, species, stats["CON"])
    return {
        "archetype": c["name"], "race": s["name"], "stats": stats, "proficient_skills": skills, "hp_max": hp, "hp": hp,
        "ac": _defense(kit, stats), "gold": _GOLD[c.get("world", "")], "inventory": bag,
        "build": {"v": 1, "class": cls, "species": species, "stat": c["stat"], **magic, "used": {}, "effects": [], "focus": None},
    }


def level_up(player: dict[str, Any], level: int) -> tuple[dict[str, Any], list[str]]:
    """Ce que ce niveau change : PV, sorts appris, caractéristique. `player` porte déjà ses valeurs à jour."""
    build = build_of(player)
    c, s = CLASSES.get(build["class"]), SPECIES.get(build["species"], {})
    if not c:
        return {"hp_gain": 6}, []
    patch: dict[str, Any] = {}
    notes: list[str] = []
    name, stats = player["name"], dict(player.get("stats") or {})
    if level == 4 and stats.get(c["main"], 20) < 20:
        stats[c["main"]] = min(20, int(stats[c["main"]]) + 2)
        patch["stats"] = stats
        notes.append(f"💪 {name} : {STAT_NAMES[c['main']]} passe à {stats[c['main']]}.")
    patch["hp_gain"] = max(1, c["die"] // 2 + 1 + stat_modifier(int(stats.get("CON", 10))) + s.get("hp", 0))
    before, now = default_spells(build["class"], level - 1), default_spells(build["class"], level)
    learned: list[str] = []
    for key, pool in (("cantrips", c.get("small", [])), ("spells", c.get("learn", []))):
        missing = max(0, len(now[key]) - len(before[key]))
        top = max(_slots_max(build["class"], level), default=0)
        # Les sorts du nouveau niveau d'abord : ce sont ceux qu'on attend.
        fresh = sorted((p for p in pool if p not in build[key] and POWERS[p]["level"] <= top), key=lambda p: -POWERS[p]["level"])
        build[key] += fresh[:missing]
        learned += fresh[:missing]
    if learned:
        notes.append(f"📖 {name} apprend : {', '.join(POWERS[p]['name'] for p in learned)}.")
    if _slots_max(build["class"], level) != _slots_max(build["class"], level - 1):
        notes.append(f"🔹 {name} peut lancer plus de sorts : "
                     + ", ".join(f"{n} de niveau {k}" for k, n in _slots_max(build["class"], level).items()) + ".")
    patch["build"] = build
    return patch, notes


def raise_to(player: dict[str, Any], level: int) -> dict[str, Any]:
    """La fiche neuve d'un héros qui commence plus haut que le niveau 1, avec tout ce qu'il a appris en chemin."""
    out = copy.deepcopy(player)
    for step in range(int(out.get("level", 1)) + 1, min(MAX_LEVEL, level) + 1):
        patch, _ = level_up(out, step)
        out["hp_max"] = out["hp"] = int(out["hp_max"]) + patch.pop("hp_gain")
        out.update(patch, level=step)
    return out


def catalog(world: str = "") -> dict[str, Any]:
    """Tout ce qu'il faut au téléphone pour créer un héros de ce monde."""
    classes = {k: c for k, c in CLASSES.items() if c.get("world", "") == world}
    kinds = {k: s for k, s in SPECIES.items() if s.get("world", "") == world}

    def power(pid: str) -> dict[str, Any]:
        p = POWERS[pid]
        return {"id": pid, "name": p["name"], "text": p["text"], "level": p["level"]}

    return {
        "stats": STAT_NAMES, "cost": COST, "points": POINTS,
        "skills": sorted({s for c in classes.values() for s in [*c["skills"], *c["advice"], *c.get("gift", [])]} | {"Technologie"}),
        "classes": [{
            "id": cid, "name": c["name"], "icon": c["icon"], "pitch": c["pitch"], "die": c["die"], "main": c["main"], "pick": c["pick"],
            "skills": c["skills"], "advice": c["advice"], "gift": c.get("gift", []), "traits": c["traits"],
            "powers": [power(p) for p in [*c["powers"], *c.get("always", [])]],
            "small": [power(p) for p in c.get("small", [])], "small_count": min(c.get("cantrips", 0), len(c.get("small", []))),
            "spells": [power(p) for p in c.get("learn", []) if POWERS[p]["level"] == 1], "spell_count": (c.get("prepared") or [0])[0],
            "kits": [{"id": k, "name": v["name"], "ac": v["ac"], "stats": v["stats"], "bonus": v["bonus"],
                      "items": [i["name"] + (f" ({i['damage']})" if i.get("damage") else "") for i in v["items"]]} for k, v in c["kits"].items()],
        } for cid, c in classes.items()],
        "species": [{"id": sid, "name": s["name"], "icon": s["icon"], "pitch": s["pitch"], "skills": s.get("skills", 0), "gift": s.get("gift", []),
                     "hp": s.get("hp", 0)} for sid, s in kinds.items()],
        "free_skills": FREE_SKILLS, "start_levels": START_LEVELS, "words": _WORDS[world],
    }
