"""Règles cyberpunk : les mécaniques de srd.py avec d'autres mots. Rôles, origines, implants et programmes d'un monde sans magie.

Chaque entrée porte « world » : "cyber". Les parties fantastiques ne les proposent jamais, et inversement.
"""
from __future__ import annotations

import re
from typing import Any, Callable

from . import rats

WORLD = "cyber"
_GENRE = re.compile(r"cyber\s?-?punk", re.I)


def world_of(camp: dict[str, Any] | None) -> str:
    """« cyber » pour une partie cyberpunk, « rats » chez les Trottemenus, '' pour toutes les autres."""
    genre = str((camp or {}).get("genre") or "")
    return WORLD if _GENRE.search(genre) else rats.WORLD if rats.GENRE.search(genre) else ""


def fit(text: str, world: str) -> str:
    """La monnaie et les soins écrits par le moteur, dans les mots de ce monde."""
    if world == rats.WORLD and text:
        return rats.fit(text)
    if world != WORLD or not text:
        return text
    text = re.sub(r"\bpi[èe]ces?\s+d['’]or\b", "eurodollars", text)
    return re.sub(r"\bpotions?\s+de\s+soins?(?:\s+mineures?)?\b", "stim de soin", text, flags=re.I)


def tables(_p: Callable, _item: Callable, _weapon: Callable, _stats: Callable, full: dict, half: dict) -> tuple[dict, dict, dict, list]:
    """(capacités, rôles, origines, sac de départ)."""
    powers: dict[str, dict[str, Any]] = {
        # --- À volonté ---
        "cy_surtension": _p("Surtension", 0, "foe", "attack", r"surtensions?|court[- ]circuit\w*",
                            "Vous grillez les implants de la cible à distance : 1d10 dégâts si le piratage passe.", dice="1d10", like=r"pirat|hack|[ée]lectr",
                            bare=r"\bje\s+(?:l[ea]\s+)?(?:grille|court-circuite)\b"),
        "cy_ping": _p("Piratage léger", 0, "scene", "scene", r"piratage\s+l[ée]ger", "Caméra, enseigne, téléphone : un appareil simple vous obéit une minute."),
        "cy_glitch": _p("Bug visuel", 0, "foe", "save", r"bugs?\s+visuels?|glitch\w*", "Des images parasites brouillent ses optiques : 1d6 dégâts, et sa prochaine attaque part plus mal.",
                        dice="1d6", save="SAG", effect="moque"),
        "cy_taser": _p("Décharge de taser", 0, "foe", "attack", r"tasers?|d[ée]charges?\s+(?:de\s+taser|[ée]lectriques?)", "Un arc électrique : 1d8 dégâts s'il touche.",
                       dice="1d8", like=r"[ée]lectr|taser"),
        "cy_analyse": _p("Analyse tactique", 0, "friend", "buff", r"analyses?\s+tactiques?|scan\w*\s+tactique", "Votre scanner guide un allié : +1d4 à son prochain jet de compétence.",
                         reach=6, minutes=1, focus=True, effect="assistance"),
        "cy_larsen": _p("Larsen", 0, "foe", "save", r"larsens?", "Un son strident dans son crâne : 1d6 dégâts, et sa prochaine attaque part plus mal.", dice="1d6", save="SAG", effect="moque"),
        "cy_minidrone": _p("Mini-drone", 0, "scene", "scene", r"mini[- ]?drones?|drones?\s+[ée]claireurs?", "Un drone de poche observe et filme un endroit à moins de 30 m."),
        # --- Niveau 1 ---
        "cy_salve": _p("Micro-missiles", 1, "foe", "missile", r"micro[- ]?missiles?|missiles?|roquettes?", "Trois micro-missiles guidés qui ne ratent jamais : 1d4+1 dégâts chacun."),
        "cy_contre": _p("Contre-mesures", 1, "self", "reaction", r"contre[- ]mesures?", "Partent toutes seules quand un coup va toucher : +5 en défense jusqu'à votre prochain tour."),
        "cy_incendiaire": _p("Jet incendiaire", 1, "foe", "save", r"jets?\s+incendiaires?|lance[- ]flammes?|grenades?\s+incendiaires?",
                             "Un éventail de feu de 4,5 m : 3d6 dégâts, la moitié pour qui l'évite.", dice="3d6", more="1d6", save="DEX", half=True, area="cone", reach=3),
        "cy_choc": _p("Onde de choc", 1, "foe", "save", r"ondes?\s+de\s+choc|mines?\s+de\s+choc", "Une impulsion juste devant vous : 2d8 dégâts et la cible recule de 3 m, moitié si elle résiste.",
                      dice="2d8", more="1d8", save="CON", half=True, area="wave", reach=3, push=2),
        "cy_flash": _p("Marquage optique", 1, "foe", "save", r"marquages?\s+optiques?|flash\w*", "Les ennemis d'une zone brillent sur toutes vos optiques : tout le monde a l'avantage pour les attaquer.",
                       save="DEX", area=4, focus=True, minutes=1, effect="feerique"),
        "cy_gaz": _p("Gaz soporifique", 1, "foe", "save", r"gaz\s+soporifiques?|grenades?\s+soporifiques?", "Un petit groupe vacille puis s'endort. Un coup réveille le dormeur.",
                     save="CON", area=3, focus=True, minutes=1, effect="endormi"),
        "cy_trauma": _p("Injection de trauma", 1, "friend", "heal", r"injections?(?:\s+de\s+trauma)?|(?:premiers?\s+)?soins?", "Une seringue de combat : 2d8 PV + votre bonus.",
                        dice="2d8", more="2d8", reach=1, bare=r"\bsoign\w*|\bgu[ée]ri(?:s|r|t)?\b"),
        "cy_nanites": _p("Spray de nanites", 1, "friend", "heal", r"sprays?(?:\s+de\s+nanites?)?|nanites?", "Un nuage réparateur, à 18 m : 2d4 PV + votre bonus, et vous pouvez encore agir.",
                         dice="2d4", more="2d4", bonus=True),
        "cy_boost": _p("Stimulants de combat", 1, "friend", "buff", r"stimulants?(?:\s+de\s+combat)?|drogues?\s+de\s+combat", "Jusqu'à trois alliés ajoutent 1d4 à leurs attaques.",
                       reach=6, minutes=1, focus=True, effect="beni", crowd=3),
        "cy_ecran": _p("Écran balistique", 1, "friend", "buff", r"[ée]crans?\s+balistiques?", "+2 en défense pour un allié pendant dix minutes, et vous pouvez encore agir.",
                       minutes=10, focus=True, bonus=True, effect="bouclier_foi"),
        "cy_tracante": _p("Tir traçant", 1, "foe", "attack", r"tirs?\s+tra[çc]ants?", "Un projectile chargé : 4d6 dégâts, et l'attaque suivante contre la cible a l'avantage.",
                          dice="4d6", more="1d6", effect="repere"),
        "cy_verrou": _p("Verrouillage de cible", 1, "foe", "mark", r"verrouillage(?:\s+de\s+cible)?", "Désignez une cible : chaque attaque réussie contre elle fait 1d6 dégâts de plus. Deux fois par jour sans charge.",
                        minutes=60, focus=True, bonus=True, effect="marque", free=2, bare=r"\bje\s+l[ea]\s+verrouille\b|\bje\s+verrouille\s+(?:ma\s+)?cible"),
        "cy_ordre": _p("Voix qui claque", 1, "foe", "save", r"voix\s+qui\s+claque|modulateur", "Votre modulateur lance un ordre d'un mot : la cible perd son prochain tour, sauf si elle résiste.",
                       save="SAG", effect="halte", social=True),
        # --- Niveau 2 ---
        "cy_triple": _p("Triple décharge", 2, "foe", "attack", r"triples?\s+d[ée]charges?", "Trois arcs électriques : 2d6 dégâts chacun s'il touche.", dice="2d6", shots=3),
        "cy_opto": _p("Camouflage optique", 2, "self", "step", r"camouflages?\s+optiques?|opto[- ]?camouflage", "Vous devenez flou et reparaissez à 9 m, loin des ennemis, et vous pouvez encore agir.", bonus=True),
        "cy_frag": _p("Grenade à fragmentation", 2, "foe", "save", r"grenades?(?!\s+(?:fumig|incend|sopor))", "Une explosion dans une zone : 3d8 dégâts, moitié si on résiste.",
                      dice="3d8", more="1d8", save="DEX", half=True, area=5),
        "cy_virus": _p("Virus de zone", 2, "foe", "save", r"virus(?:\s+de\s+zone)?", "Un virus saute d'implant en implant : 3d8 dégâts, moitié si on résiste.",
                       dice="3d8", more="1d8", save="CON", half=True, area=5),
        "cy_gel": _p("Blocage moteur", 2, "foe", "save", r"blocages?\s+moteurs?|paralys\w*", "Ses implants se figent : la cible est paralysée tant qu'elle ne résiste pas.",
                     save="SAG", focus=True, minutes=1, effect="paralyse"),
        "cy_drone": _p("Drone d'attaque", 2, "foe", "spirit", r"drones?(?:\s+d['’]attaque)?", "Un drone tire : 1d8 dégâts + votre bonus. Il peut tirer encore à chaque tour, en plus de votre action.",
                       dice="1d8", more="1d8", focus=True, minutes=1, bonus=True),
        "cy_plaques": _p("Plaques d'urgence", 2, "friend", "aid", r"plaques?\s+d['’]urgence", "Trois alliés gagnent 5 PV et 5 PV maximum pendant huit heures.", reach=6, minutes=480, crowd=3, effect="aide"),
        # --- Implants ---
        "cy_injecteur": _p("Injecteur d'adrénaline", None, "self", "wind", r"injecteur(?:\s+d['’]adr[ée]naline)?|adr[ée]naline", "Récupérez 1d10 PV + votre niveau, et vous pouvez encore agir.",
                           bonus=True, uses=2, short=1, bare=r"\badr[ée]naline\b"),
        "cy_berserk": _p("Mode berserk", None, "self", "rage", r"\bberserk\b", "Jusqu'à la fin du combat : dégâts reçus divisés par deux, +2 dégâts avec la Force.",
                         bonus=True, uses=3, short=1, minutes=10, effect="rage", bare=r"\bberserk\b|\b(?:entre|mets)\w*\b.{0,20}\brage\b"),
        "cy_galvanise": _p("Galvaniser", None, "friend", "buff", r"galvanis\w*", "Un allié pourra ajouter 1d6 à un jet raté dans l'heure.",
                           bonus=True, uses="CHA", minutes=60, effect="inspire", other=True, bare=r"\bgalvanis\w*"),
    }
    knife = _weapon("Couteau vibrant", "1d6", "DEX", "Il coupe l'acier.")
    pistol = _weapon("Pistolet lourd", "1d8", "DEX", "Il fait du bruit, et des trous.")
    caster = {"slots": full, "prepared": (4, 5, 6, 7, 9), "cantrips": 2}
    classes: dict[str, dict[str, Any]] = {
        "cy_solo": {
            "name": "Solo", "icon": "🔫", "pitch": "Le professionnel du combat. Il tire en rafale et il encaisse.", "die": 10, "stat": "", "main": "DEX", "saves": ("FOR", "CON"), "pick": 2,
            "skills": ["Athlétisme", "Intimidation", "Acrobaties", "Intuition", "Perception", "Survie", "Discrétion"],
            "advice": ["Perception", "Intimidation", "Athlétisme", "Acrobaties", "Survie"],
            "powers": ["cy_injecteur"], "burst": ("2d6", "Rafale"), "traits": ["Rafale : au niveau 5, chaque attaque d'arme réussie fait 2d6 dégâts de plus."],
            "kits": {"assaut": {"name": "Fusil d'assaut et armure tactique", "ac": (14, 2, 0), "stats": _stats(12, 15, 14, 8, 13, 10), "bonus": {"DEX": 2, "CON": 1},
                                "items": [_weapon("Fusil d'assaut", "1d10", "DEX", "Porte sur toute la carte."), knife, _item("Armure tactique", "armor", "Des plaques partout.")]},
                     "pompe": {"name": "Fusil à pompe et katana", "ac": (14, 2, 0), "stats": _stats(13, 15, 14, 8, 12, 10), "bonus": {"DEX": 2, "CON": 1},
                               "items": [_weapon("Fusil à pompe", "1d12", "DEX", "Personne n'aime être devant."), _weapon("Katana", "1d10", "DEX", "Une lame qui chante."),
                                         _item("Armure tactique", "armor", "Des plaques partout.")]}}},
        "cy_chrome": {
            "name": "Chromé", "icon": "🦾", "pitch": "Plus de métal que de chair. Son mode berserk divise les dégâts par deux.", "die": 12, "stat": "", "main": "FOR", "saves": ("FOR", "CON"), "pick": 2,
            "skills": ["Athlétisme", "Intimidation", "Perception", "Survie", "Technologie"], "advice": ["Athlétisme", "Intimidation", "Perception", "Survie", "Technologie"],
            "powers": ["cy_berserk"], "burst": ("1d10", "Frappe hydraulique"),
            "traits": ["Peau blindée : sa défense compte la Dextérité et la Constitution (déjà compté).", "Frappe hydraulique : au niveau 5, chaque attaque d'arme réussie fait 1d10 dégâts de plus."],
            "kits": {"lames": {"name": "Lames de bras et fusil à canon scié", "ac": (10, 9, "CON"), "stats": _stats(15, 13, 14, 8, 12, 10), "bonus": {"FOR": 2, "CON": 1},
                               "items": [_weapon("Lames de bras", "1d12", "FOR", "Elles jaillissent des avant-bras."), _weapon("Fusil à canon scié", "1d8", "DEX", "Pour les timides.")]}}},
        "cy_infiltre": {
            "name": "Infiltré", "icon": "🥷", "pitch": "Silencieux et précis. Il frappe là où ça fait mal et ouvre les serrures.", "die": 8, "stat": "", "main": "DEX", "saves": ("DEX", "INT"), "pick": 4, "sneak": True,
            "skills": ["Discrétion", "Perception", "Tromperie", "Acrobaties", "Athlétisme", "Intuition", "Intimidation", "Investigation", "Persuasion", "Escamotage", "Technologie"],
            "advice": ["Discrétion", "Perception", "Escamotage", "Investigation", "Tromperie", "Acrobaties", "Technologie"], "gift": ["Crochetage"], "powers": [],
            "traits": ["Attaque sournoise : dégâts en plus quand un allié est au contact de la cible, ou avec l'avantage.", "Expert dans deux compétences : bonus de maîtrise doublé."],
            "kits": {"ombre": {"name": "Pistolet silencieux et lame courte", "ac": (13, 9, 0), "stats": _stats(8, 15, 14, 13, 12, 10), "bonus": {"DEX": 2, "INT": 1},
                               "items": [_weapon("Pistolet silencieux", "1d8", "DEX", "Un simple soupir."), knife, _item("Combinaison furtive", "armor", "Silencieuse."),
                                         _item("Passe électronique", "misc", "Pour les serrures et les alarmes.")]}}},
        "cy_nomade": {
            "name": "Nomade", "icon": "🏍️", "pitch": "Pilote et tireur d'élite des terres mortes. Il ne rate pas sa cible.", "die": 10, "stat": "SAG", "main": "DEX", "saves": ("FOR", "DEX"), "pick": 3,
            "slots": half, "cantrips": 0, "prepared": (2, 3, 4, 5, 6), "burst": ("1d6", "Tir ajusté"),
            "skills": ["Survie", "Perception", "Discrétion", "Technologie", "Athlétisme", "Intuition", "Investigation"],
            "advice": ["Perception", "Survie", "Technologie", "Discrétion", "Athlétisme", "Intuition"],
            "always": ["cy_verrou"], "learn": ["cy_trauma", "cy_flash", "cy_incendiaire", "cy_plaques", "cy_frag", "cy_ecran"], "powers": [],
            "traits": ["Tir ajusté : au niveau 5, chaque attaque d'arme réussie fait 1d6 dégâts de plus.", "Conduit tout ce qui roule."],
            "kits": {"route": {"name": "Fusil de précision et pistolet lourd", "ac": (13, 9, 0), "stats": _stats(12, 15, 13, 10, 14, 8), "bonus": {"DEX": 2, "CON": 1},
                               "items": [_weapon("Fusil de précision", "1d10", "DEX", "Porte sur toute la carte."), pistol, _item("Blouson renforcé", "armor", "Cuir et kevlar.")]}}},
        "cy_netrunner": {
            "name": "Netrunner", "icon": "🧠", "pitch": "Fragile mais redoutable : il pirate les machines, et les gens.", "die": 6, "stat": "INT", "main": "INT", "saves": ("INT", "SAG"), "pick": 2, **caster, "cantrips": 3,
            "skills": ["Technologie", "Investigation", "Histoire", "Intuition", "Médecine"], "advice": ["Technologie", "Investigation", "Perception", "Intuition", "Discrétion"],
            "small": ["cy_surtension", "cy_ping", "cy_glitch"],
            "learn": ["cy_contre", "cy_salve", "cy_flash", "cy_choc", "cy_incendiaire", "cy_triple", "cy_virus", "cy_gel", "cy_opto"], "powers": [],
            "traits": ["Pirate les serrures, les caméras et les véhicules avec la compétence Technologie."],
            "kits": {"deck": {"name": "Cyberdeck et pistolet lourd", "ac": (12, 9, 0), "stats": _stats(8, 14, 13, 15, 12, 10), "bonus": {"INT": 2, "DEX": 1},
                              "items": [pistol, knife, _item("Combinaison de netrunner", "armor", "Froide et souple."), _item("Cyberdeck", "misc", "Son arme véritable.")]}}},
        "cy_medtech": {
            "name": "Medtech", "icon": "💉", "pitch": "Le médecin de rue. Il soigne, il drogue, il protège toute l'équipe.", "die": 8, "stat": "SAG", "main": "SAG", "saves": ("SAG", "CHA"), "pick": 2, **caster,
            "skills": ["Médecine", "Intuition", "Technologie", "Persuasion"], "advice": ["Médecine", "Intuition", "Persuasion", "Perception", "Technologie"],
            "small": ["cy_taser", "cy_analyse"], "learn": ["cy_trauma", "cy_nanites", "cy_tracante", "cy_boost", "cy_ecran", "cy_plaques", "cy_gel", "cy_gaz", "cy_choc"], "powers": [],
            "traits": ["Remet n'importe qui debout, même en plein combat."],
            "kits": {"trousse": {"name": "Fusil à fléchettes, blindage et trousse", "ac": (14, 2, 1), "stats": _stats(8, 13, 14, 12, 15, 10), "bonus": {"SAG": 2, "DEX": 1},
                                 "items": [_weapon("Fusil à fléchettes", "1d8", "DEX", "Une piqûre et au lit."), _item("Gilet blindé", "armor", "Avec une croix rouge effacée."),
                                           _item("Trousse de medtech", "misc", "Scalpels, agrafes, sang synthétique.")]}}},
        "cy_techie": {
            "name": "Techie", "icon": "🔧", "pitch": "Drones, grenades et bricolages explosifs. Il a toujours une solution.", "die": 8, "stat": "INT", "main": "INT", "saves": ("CON", "INT"), "pick": 2, **caster,
            "skills": ["Technologie", "Investigation", "Perception", "Médecine", "Athlétisme"], "advice": ["Technologie", "Investigation", "Perception", "Médecine", "Athlétisme"], "gift": ["Crochetage"],
            "small": ["cy_taser", "cy_minidrone"], "learn": ["cy_incendiaire", "cy_salve", "cy_ecran", "cy_choc", "cy_contre", "cy_drone", "cy_frag", "cy_plaques", "cy_trauma"], "powers": [],
            "traits": ["Répare et sabote à peu près tout."],
            "kits": {"atelier": {"name": "Pistolet à clous et tablier blindé", "ac": (13, 2, 1), "stats": _stats(8, 14, 13, 15, 12, 10), "bonus": {"INT": 2, "CON": 1},
                                 "items": [_weapon("Pistolet à clous", "1d8", "DEX", "Fait maison."), _weapon("Clé à chocs", "1d8", "FOR", "Répare aussi les gens."),
                                           _item("Tablier blindé", "armor", "Des plaques cousues main."), _item("Boîte à outils", "misc", "De quoi ouvrir ou réparer.")]}}},
        "cy_rockeur": {
            "name": "Rockeur", "icon": "🎸", "pitch": "Une voix, une guitare, une émeute. Il galvanise ses amis et retourne les foules.", "die": 8, "stat": "CHA", "main": "CHA", "saves": ("DEX", "CHA"), "pick": 3, **caster,
            "skills": ["Représentation", "Persuasion", "Tromperie", "Intimidation", "Intuition", "Discrétion", "Perception"],
            "advice": ["Représentation", "Persuasion", "Tromperie", "Intimidation", "Intuition", "Perception"],
            "small": ["cy_larsen", "cy_analyse"], "learn": ["cy_nanites", "cy_ordre", "cy_choc", "cy_flash", "cy_boost", "cy_frag", "cy_gel", "cy_plaques", "cy_gaz"], "powers": ["cy_galvanise"],
            "traits": ["Tout le monde a déjà entendu une de ses chansons."],
            "kits": {"scene": {"name": "Guitare amplifiée et pistolet lourd", "ac": (13, 9, 0), "stats": _stats(8, 14, 13, 10, 12, 15), "bonus": {"CHA": 2, "DEX": 1},
                               "items": [pistol, knife, _item("Veste de scène blindée", "armor", "Des clous et du kevlar."), _item("Guitare amplifiée", "misc", "Elle réveille un quartier entier.")]}}},
    }
    # « like » : l'espèce du SRD dont l'origine reprend la capacité.
    species: dict[str, dict[str, Any]] = {
        "cy_rue": {"name": "Enfant de la rue", "icon": "🌃", "pitch": "Débrouillard : une compétence de plus, et relance un jet raté par jour.", "skills": 1, "like": "humain"},
        "cy_corpo": {"name": "Ex-corpo", "icon": "💼", "pitch": "Connaît leurs codes : maîtrise la Persuasion et l'Investigation.", "gift": ["Persuasion", "Investigation"]},
        "cy_route": {"name": "Clan nomade", "icon": "🛣️", "pitch": "Insaisissable : quitte le contact d'un ennemi sans prendre de coup, maîtrise la Survie.", "gift": ["Survie"], "slippery": True},
        "cy_veteran": {"name": "Vétéran de guerre", "icon": "🎖️", "pitch": "Tenace : une fois par jour, reste debout avec 1 PV au lieu de tomber.", "like": "orc"},
        "cy_blinde": {"name": "Corps augmenté", "icon": "🤖", "pitch": "Squelette de titane : 1,5 m de plus par tour, encaisse une partie d'un gros coup.", "pace": 1, "like": "goliath"},
        "cy_veinard": {"name": "Miraculé", "icon": "🍀", "pitch": "Aurait dû mourir dix fois : relance le dé quand il fait 1.", "like": "halfelin"},
        "cy_labo": {"name": "Né en laboratoire", "icon": "🧬", "pitch": "Corps optimisé : des points de vie en plus à chaque niveau.", "hp": 1},
    }
    for table in (powers, classes, species):
        for entry in table.values():
            entry["world"] = WORLD
    pack = [_item("Stim de soin", "consumable", "Une piqûre qui referme les plaies.", heal="4d4+4") | {"quantity": 3},
            _item("Lampe tactique", "misc", "Éclaire loin dans le noir.")]
    return powers, classes, species, pack


START_GOLD = 200
WORDS = {
    "species": "Votre origine", "class": "Votre rôle", "small": "Programmes et gadgets à volonté", "spells": "Programmes et gadgets",
    "magic": "Programmes, gadgets et implants", "slots": "Charges : elles reviennent après une nuit de repos", "coin": "€$", "money": "eurodollars",
    "potion": "💉 Stim de soin", "item": "stim", "remedy": "Stim ou aide pour", "drink": "J'utilise un stim de soin !", "give": "J'injecte un stim de soin à",
    "name_hint": "Ex : Vega", "look_hint": "Ex : crâne rasé, bras gauche en chrome, veste en cuir rouge, tatouage lumineux dans le cou, lunettes noires, regard fatigué",
}


def _hero(name: str, class_id: str, species_id: str, gender: str, color: str, look: str, backstory: str) -> dict[str, Any]:
    return {"name": name, "class_id": class_id, "species_id": species_id, "gender": gender, "avatar_color": color, "look": look, "backstory": backstory}


READY_HEROES = [
    _hero("Vega", "cy_solo", "cy_veteran", "femme", "#d48a53", "Femme athlétique, cheveux noirs courts, cicatrice sur la joue, armure tactique grise, fusil.", "Ancienne soldate. Elle a quitté l'armée le jour où l'armée l'a quittée."),
    _hero("Zéro", "cy_netrunner", "cy_labo", "homme", "#7b9acc", "Homme mince, cheveux blancs, yeux bleus lumineux, câbles dans la nuque, combinaison noire.", "Personne ne connaît son vrai nom. Lui non plus."),
    _hero("Mako", "cy_medtech", "cy_corpo", "femme", "#6da38c", "Femme calme, chignon noir, lunettes rondes, gilet blindé blanc avec une croix rouge effacée.", "Chirurgienne virée pour avoir soigné des gens sans assurance."),
    _hero("Titan", "cy_chrome", "cy_blinde", "homme", "#8a9a5b", "Colosse chauve, deux bras en métal, veste sans manches, sourire doux.", "Ancien docker. Il a remplacé ce que le travail lui a pris."),
    _hero("Jinx", "cy_infiltre", "cy_rue", "femme", "#c77bb0", "Jeune femme aux cheveux roses, combinaison noire moulée de plaques, pistolet silencieux.", "Elle vole aux riches. Pour les pauvres, elle verra plus tard."),
    _hero("Rico", "cy_nomade", "cy_route", "homme", "#a3563f", "Homme bronzé, barbe brune, blouson de cuir usé, foulard, fusil de précision.", "Il a traversé trois déserts et une seule fois un parking sans rayure."),
    _hero("Bolt", "cy_techie", "cy_veinard", "homme", "#e0c36a", "Homme rond, cheveux roux en bataille, lunettes d'atelier, tablier blindé.", "Ses inventions marchent presque toujours. Presque."),
    _hero("Siren", "cy_rockeur", "cy_rue", "femme", "#9b8ad6", "Femme aux longs cheveux violets, veste de scène cloutée, guitare amplifiée.", "Son dernier concert a fini en émeute. C'était son meilleur."),
]
