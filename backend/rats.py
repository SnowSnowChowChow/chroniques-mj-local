"""Le monde des Trottemenus, un petit peuple d'hommes-rats inventé pour ce jeu : familles, métiers, tours et héros prêts à jouer.

Les mécaniques sont celles de srd.py, avec d'autres mots. Chaque entrée porte « world » : "rats".
"""
from __future__ import annotations

import re
from typing import Any, Callable

WORLD = "rats"
GENRE = re.compile(r"trottemenus?|hommes?[- ]rats?", re.I)
START_GOLD = 30
GM = ("\nMONDE : les héros sont des Trottemenus, des hommes-rats d'un mètre vingt qui vivent sous la ville des humains. Leurs tours sont des bricolages, "
      "de la cuisine, du théâtre et de la poudre aux yeux : raconte-les ainsi. Comédie d'infiltration : les personnages prennent tout très au sérieux, c'est "
      "la situation qui est drôle. Jamais de clin d'œil au joueur, jamais de blague expliquée. Un mensonge énorme dit avec aplomb peut marcher. "
      "Un déguisement tient tant que personne ne touche la queue, le museau ou les oreilles d'un héros. Les autres gens sont humains, sauf ceux que leur fiche dit Trottemenus : ne donne jamais un pelage ou un museau à un humain. "
      "Les bagarres sont burlesques : pas de sang ni de plaie, un adversaire battu est assommé, coincé ou en fuite.")


def tables(powers: dict[str, dict[str, Any]], _item: Callable, _weapon: Callable, _stats: Callable, full: dict) -> tuple[dict, dict, dict, list]:
    """(tours, métiers, familles, sac de départ)."""

    def like(source: str, name: str, say: str, text: str, **more: Any) -> dict[str, Any]:
        base = {k: v for k, v in powers[source].items() if k not in ("id", "like", "bare")}
        return {**base, "name": name, "say": say, "text": text, **more}

    tricks = {
        # --- À volonté ---
        "ra_petard": like("trait_feu", "Pétard", r"p[ée]tards?", "Un pétard bien lancé : 1d10 dégâts s'il touche.", like=r"\bfeu\b|explos|br[ûu]l"),
        "ra_poivre": like("moquerie", "Poivre aux yeux", r"poivre\w*", "Une pincée en pleine figure : 1d6 dégâts, et sa prochaine attaque part plus mal.", like=r"[ée]pice|poivr"),
        "ra_insulte": like("moquerie", "Insulte fleurie", r"insultes?(?:\s+fleuries?)?", "Une vexation si précise qu'elle fait mal : 1d6 dégâts, et sa prochaine attaque part plus mal.", like=r"insult|moqu"),
        "ra_louche": like("produire_flamme", "Louche brûlante", r"louch\w*(?:\s+br[ûu]lantes?)?", "De la soupe bouillante, à distance : 1d8 dégâts si elle touche.", like=r"soupe|bouill"),
        "ra_combine": like("assistance", "Bon conseil", r"(?:bons?\s+)?conseils?", "Un allié ajoute 1d4 à son prochain jet de compétence."),
        "ra_imite": like("illusion", "Imitation", r"imitations?|imit\w+", "Vous imitez une voix, un bruit ou un animal à la perfection pendant une minute."),
        "ra_ficelle": like("main_mage", "Ficelle et hameçon", r"ficelles?|hame[çc]ons?", "Attrapez un petit objet à 9 m sans bouger de votre cachette."),
        # --- Niveau 1 ---
        "ra_rafale": like("projectile", "Trois pétards", r"trois\s+p[ée]tards|chapelet\s+de\s+p[ée]tards", "Trois pétards qui ne ratent jamais : 1d4+1 dégâts chacun."),
        "ra_couvercle": like("bouclier", "Couvercle de marmite", r"couvercles?", "Part tout seul quand un coup va toucher : +5 en défense jusqu'à votre prochain tour."),
        "ra_fumigene": like("lueurs", "Poudre collante", r"poudre\s+collante", "Une poudre jaune vif colle aux ennemis d'une zone : tout le monde a l'avantage pour les attaquer."),
        "ra_huile": like("mains_brulantes", "Jet d'huile en feu", r"(?:jets?\s+d['’])?huile(?:\s+en\s+feu)?", "Un éventail de flammes de 4,5 m : 3d6 dégâts, la moitié pour qui l'évite."),
        "ra_tonneau": like("vague_tonnante", "Gros boum", r"gros\s+boum", "Une détonation devant vous : 2d8 dégâts et la cible recule de 3 m, moitié si elle résiste."),
        "ra_sieste": like("sommeil", "Tisane du soir", r"tisanes?(?:\s+du\s+soir)?|somnif[èe]res?", "Une vapeur sucrée endort un petit groupe. Un coup réveille le dormeur."),
        "ra_soupe": like("soins", "Soupe qui requinque", r"soupes?(?:\s+qui\s+requinque\w*)?|soins?", "On ne demande pas ce qu'il y a dedans : 2d8 PV + votre bonus.", bare=r"\bsoign\w*|\bgu[ée]ri(?:s|r|t)?\b"),
        "ra_bouchee": like("mot_guerison", "Bouchée lancée", r"bouch[ée]es?(?:\s+lanc[ée]es?)?", "Un morceau de fromage en plein bec, à 18 m : 2d4 PV + votre bonus, et vous pouvez encore agir."),
        "ra_banquet": like("benediction", "Casse-croûte", r"casse[- ]cro[ûu]te", "Jusqu'à trois alliés bien nourris ajoutent 1d4 à leurs attaques."),
        "ra_flatterie": like("charme", "Flatterie", r"flatteries?|flatt\w+", "La cible vous trouve charmant pendant une heure, sauf si elle résiste."),
        "ra_ordre": like("injonction", "Voix du chef", r"voix\s+du\s+chef", "Vous imitez son supérieur : la cible obéit à un ordre d'un mot et perd son tour, sauf si elle résiste."),
        # --- Niveau 2 ---
        "ra_disparait": like("pas_brumeux", "Nuage de suie", r"nuages?\s+de\s+suie|suie", "Un nuage noir, et vous voilà 9 m plus loin. Vous pouvez encore agir."),
        "ra_bombe": like("fracassement", "Bombe maison", r"bombes?(?:\s+maison)?", "Elle explose presque toujours au bon moment : 3d8 dégâts dans une zone, moitié si on résiste."),
        "ra_glu": like("immobilisation", "Pot de glu", r"pots?\s+de\s+glu|\bglu\b", "La cible reste collée sur place tant qu'elle ne résiste pas."),
        "ra_festin": like("aide", "Plat du jour", r"plats?\s+du\s+jour", "Trois alliés gagnent 5 PV et 5 PV maximum pendant huit heures."),
        # --- Capacités ---
        "ra_repit": like("second_souffle", "Même pas mal", r"m[êe]me\s+pas\s+mal", "Récupérez 1d10 PV + votre niveau, et vous pouvez encore agir."),
        "ra_nerfs": like("rage", "Crise de nerfs", r"crises?\s+de\s+nerfs", "Jusqu'à la fin du combat : dégâts reçus divisés par deux, +2 dégâts avec la Force."),
        "ra_ovation": like("inspiration", "Encouragements", r"encourag\w*", "Un allié pourra ajouter 1d6 à un jet raté dans l'heure."),
    }
    knife = _weapon("Couteau à beurre affûté", "1d6", "DEX", "Il a servi à tout, sauf au beurre.")
    sling = _weapon("Lance-pierre", "1d6", "DEX", "Porte sur toute la carte.")
    caster = {"slots": full, "prepared": (4, 5, 6, 7, 9), "cantrips": 2}
    trades: dict[str, dict[str, Any]] = {
        "ra_chapardeur": {
            "name": "Chapardeur", "icon": "🧀", "pitch": "Discret et agile. Rien n'est vraiment fermé, rien n'est vraiment à quelqu'un.", "die": 8, "stat": "", "main": "DEX",
            "saves": ("DEX", "INT"), "pick": 4, "sneak": True,
            "skills": ["Discrétion", "Escamotage", "Perception", "Tromperie", "Acrobaties", "Athlétisme", "Intuition", "Investigation", "Persuasion"],
            "advice": ["Discrétion", "Escamotage", "Perception", "Acrobaties", "Tromperie", "Investigation", "Intuition"], "gift": ["Crochetage"], "powers": [],
            "traits": ["Attaque sournoise : dégâts en plus quand un allié est au contact de la cible, ou avec l'avantage.", "Expert dans deux compétences : bonus de maîtrise doublé."],
            "kits": {"ombre": {"name": "Couteau, lance-pierre et crochets", "ac": (12, 9, 0), "stats": _stats(8, 15, 14, 13, 12, 10), "bonus": {"DEX": 2, "INT": 1},
                               "items": [knife, sling, _item("Gilet de cuir rapiécé", "armor", "Plein de poches."), _item("Crochets en arêtes de poisson", "misc", "Pour les serrures.")]}}},
        "ra_bravache": {
            "name": "Bravache", "icon": "🤺", "pitch": "Il raconte ses duels avant de les avoir livrés. Il se bat bien, c'est le plus étonnant.", "die": 10, "stat": "", "main": "DEX",
            "saves": ("FOR", "CON"), "pick": 2, "skills": ["Acrobaties", "Intimidation", "Athlétisme", "Perception", "Persuasion", "Intuition", "Histoire"],
            "advice": ["Intimidation", "Acrobaties", "Athlétisme", "Perception", "Persuasion"], "powers": ["ra_repit"], "traits": ["Garde haute : +1 en défense (déjà compté)."],
            "kits": {"rapiere": {"name": "Broche à rôtir et plastron en casserole", "ac": (14, 2, 1), "stats": _stats(12, 15, 14, 8, 10, 13), "bonus": {"DEX": 2, "CON": 1},
                                 "items": [_weapon("Broche à rôtir", "1d8", "DEX", "Une rapière, dit-il."), sling, _item("Plastron en casserole", "armor", "Il sonne quand on frappe.")]}}},
        "ra_grosbras": {
            "name": "Gros Bras", "icon": "💪", "pitch": "Le plus grand de la portée. Calme, jusqu'à sa crise de nerfs.", "die": 12, "stat": "", "main": "FOR",
            "saves": ("FOR", "CON"), "pick": 2, "skills": ["Athlétisme", "Intimidation", "Perception", "Survie", "Nature"],
            "advice": ["Athlétisme", "Intimidation", "Perception", "Survie", "Nature"], "powers": ["ra_nerfs"],
            "traits": ["Cuir épais : sa défense compte la Dextérité et la Constitution (déjà compté)."],
            "kits": {"maillet": {"name": "Maillet de tonnelier", "ac": (10, 9, "CON"), "stats": _stats(15, 13, 14, 8, 12, 10), "bonus": {"FOR": 2, "CON": 1},
                                 "items": [_weapon("Maillet de tonnelier", "1d12", "FOR", "Plus lourd que son propriétaire."), _weapon("Boulets de charbon", "1d6", "FOR", "Se lancent.", thrown=True)]}}},
        "ra_bricoleur": {
            "name": "Bricoleur", "icon": "💣", "pitch": "Pétards, bombes et fumée. Ses moustaches ont déjà repoussé deux fois.", "die": 6, "stat": "INT", "main": "INT",
            "saves": ("INT", "SAG"), "pick": 2, **caster, "cantrips": 3, "skills": ["Technologie", "Investigation", "Perception", "Histoire", "Escamotage"],
            "advice": ["Technologie", "Investigation", "Perception", "Escamotage", "Histoire"], "gift": ["Crochetage"], "small": ["ra_petard", "ra_ficelle", "ra_imite"],
            "learn": ["ra_rafale", "ra_couvercle", "ra_fumigene", "ra_tonneau", "ra_huile", "ra_sieste", "ra_bombe", "ra_disparait", "ra_glu"], "powers": [],
            "traits": ["Ouvre, démonte ou sabote presque toutes les machines."],
            "kits": {"sacoche": {"name": "Sacoche de pétards et clé à molette", "ac": (11, 9, 0), "stats": _stats(8, 14, 13, 15, 12, 10), "bonus": {"INT": 2, "CON": 1},
                                 "items": [_weapon("Clé à molette", "1d6", "FOR", "Presque aussi grande que lui."), sling, _item("Tablier roussi", "armor", "Il sent le soufre."),
                                           _item("Sacoche de pétards", "misc", "Ne pas secouer.")]}}},
        "ra_marmiton": {
            "name": "Marmiton", "icon": "🍲", "pitch": "Il soigne à la soupe et assomme à la louche. Personne ne demande la recette.", "die": 8, "stat": "SAG", "main": "SAG",
            "saves": ("SAG", "CHA"), "pick": 2, **caster, "skills": ["Médecine", "Intuition", "Nature", "Persuasion", "Perception"],
            "advice": ["Médecine", "Intuition", "Persuasion", "Perception", "Nature"], "small": ["ra_louche", "ra_combine", "ra_poivre"],
            "learn": ["ra_soupe", "ra_bouchee", "ra_banquet", "ra_sieste", "ra_couvercle", "ra_huile", "ra_festin", "ra_glu"], "powers": [],
            "traits": ["Reconnaît à l'odeur ce qu'un plat contient, et qui l'a touché."],
            "kits": {"marmite": {"name": "Louche, marmite et tablier épais", "ac": (13, 2, 1), "stats": _stats(10, 13, 14, 12, 15, 8), "bonus": {"SAG": 2, "CON": 1},
                                 "items": [_weapon("Louche en fonte", "1d8", "FOR", "Deux usages."), _item("Tablier de cuir épais", "armor", "Taché d'histoires."),
                                           _item("Marmite de voyage", "misc", "Toujours tiède.")]}}},
        "ra_cabotin": {
            "name": "Cabotin", "icon": "🎭", "pitch": "Comédien raté, menteur de génie. Il peut être qui vous voulez.", "die": 8, "stat": "CHA", "main": "CHA",
            "saves": ("DEX", "CHA"), "pick": 3, **caster, "skills": ["Représentation", "Tromperie", "Persuasion", "Intuition", "Discrétion", "Histoire", "Intimidation"],
            "advice": ["Tromperie", "Représentation", "Persuasion", "Intuition", "Histoire", "Discrétion"], "small": ["ra_insulte", "ra_imite"],
            "learn": ["ra_flatterie", "ra_ordre", "ra_bouchee", "ra_sieste", "ra_fumigene", "ra_banquet", "ra_disparait", "ra_festin"], "powers": ["ra_ovation"],
            "traits": ["Connaît trois langues étrangères, dont deux qui n'existent pas."],
            "kits": {"scene": {"name": "Épée de théâtre et malle à costumes", "ac": (12, 9, 0), "stats": _stats(8, 14, 13, 10, 12, 15), "bonus": {"CHA": 2, "DEX": 1},
                               "items": [_weapon("Épée de théâtre aiguisée", "1d6", "DEX", "Personne ne s'y attend."), _item("Pourpoint matelassé", "armor", "Il a joué un roi."),
                                         _item("Malle à costumes", "misc", "Moustaches postiches, rubans, faux nez.")]}}},
    }
    # « like » : l'espèce du SRD dont la famille reprend la capacité.
    families: dict[str, dict[str, Any]] = {
        "ra_egout": {"name": "Rat d'égout", "icon": "🕳️", "pitch": "Increvable : des points de vie en plus à chaque niveau.", "hp": 1},
        "ra_grenier": {"name": "Rat de grenier", "icon": "🏠", "pitch": "Insaisissable : quitte le contact d'un ennemi sans prendre de coup, maîtrise l'Acrobaties.", "gift": ["Acrobaties"], "slippery": True},
        "ra_cale": {"name": "Rat de cale", "icon": "⚓", "pitch": "A survécu à trois naufrages : relance le dé quand il fait 1.", "like": "halfelin"},
        "ra_champs": {"name": "Rat des champs", "icon": "🌾", "pitch": "Têtu : une fois par jour, reste debout avec 1 PV au lieu de tomber.", "like": "orc"},
        "ra_papier": {"name": "Rat de bibliothèque", "icon": "📚", "pitch": "A lu les livres avant de les manger : maîtrise l'Histoire et l'Investigation.", "gift": ["Histoire", "Investigation"]},
        "ra_cuisine": {"name": "Gros rat de cuisine", "icon": "🍗", "pitch": "Imposant : 1,5 m de plus par tour, encaisse une partie d'un gros coup.", "pace": 1, "like": "goliath"},
        "ra_salon": {"name": "Rat de salon", "icon": "🎀", "pitch": "Bien élevé : une compétence de plus, et relance un jet raté par jour.", "skills": 1, "like": "humain"},
    }
    for table in (tricks, trades, families):
        for entry in table.values():
            entry["world"] = WORLD
    pack = [_item("Fiole de remontant", "consumable", "Goût oignon. Rend des PV.", heal="2d4+2") | {"quantity": 2},
            _item("Bout de chandelle", "misc", "Éclaire, et se mange."), _item("Croûte de fromage", "misc", "Pour négocier.")]
    return tricks, trades, families, pack


WORDS = {
    "species": "Votre famille", "class": "Votre métier", "small": "Petits tours, à volonté", "spells": "Grands tours", "magic": "Tours et capacités",
    "slots": "Grands tours restants : ils reviennent après une nuit de repos", "potion": "🧪 Fiole de remontant", "item": "fiole", "remedy": "Fiole ou tour pour",
    "drink": "Je bois une fiole de remontant !", "give": "Je fais boire une fiole de remontant à", "name_hint": "Ex : Rognure",
    "look_hint": "Ex : pelage roux, oreille gauche mordue, monocle fêlé, redingote verte trop grande, bague volée, air supérieur",
}


def fit(text: str) -> str:
    """Les soins écrits par le moteur, dans les mots de ce monde."""
    return re.sub(r"\bpotions?\s+de\s+soins?(?:\s+mineures?)?\b", "fiole de remontant", text, flags=re.I)


# Ce que le peintre voit : une famille, puis un métier.
BODIES = (
    (r"rat d egout", "wiry anthropomorphic rat person with patchy dark brown fur, a notched ear and yellow eyes"),
    (r"rat de grenier", "slim anthropomorphic rat person with dusty pale grey fur, very large round ears and black eyes"),
    (r"rat de cale", "weathered anthropomorphic rat person with salt-stained black fur, a scarred muzzle and amber eyes"),
    (r"rat des champs", "sturdy anthropomorphic rat person with warm sandy brown fur, a cream belly and hazel eyes"),
    (r"rat de bibliotheque", "thin anthropomorphic rat person with neat silver grey fur, long white whiskers and bright eyes"),
    (r"(?:gros )?rat de cuisine", "big heavy anthropomorphic rat person with thick chestnut fur, round cheeks and small eyes"),
    (r"rat de salon", "elegant anthropomorphic rat person with glossy white fur with pale beige ears, a pink nose and dark eyes"),
)
OUTFITS = (
    (r"chapardeur\w*", "a sneaky burglar in a long-sleeved white shirt, patched brown leather waistcoat with many pockets, dark trousers and a neckerchief"),
    (r"bravache\w*", "a boastful duellist in a puffy long-sleeved shirt, blue trousers, a dented copper breastplate made from a cooking pot, ragged lace collar and a feathered hat"),
    (r"gros bras", "a hulking cooper in a thick buttoned blue canvas shirt, suspenders, brown trousers, wide belt and rope wraps on the forearms"),
    (r"bricoleur\w*", "a reckless tinkerer in a long-sleeved yellow shirt, scorched leather apron, brass goggles on the forehead and a satchel of homemade firecrackers"),
    (r"marmiton\w*", "a tavern cook in a dark red long-sleeved wool garment, thick stained leather apron and headscarf, spoons and spice pouches hanging from the belt"),
    (r"cabotin\w*", "a theatrical actor in a worn long-sleeved burgundy velvet doublet, black trousers with mismatched ribbons and a short cape"),
)


def _hero(name: str, class_id: str, species_id: str, gender: str, color: str, look: str, backstory: str) -> dict[str, Any]:
    return {"name": name, "class_id": class_id, "species_id": species_id, "gender": gender, "avatar_color": color, "look": look, "backstory": backstory}


READY_HEROES = [
    _hero("Rognure", "ra_chapardeur", "ra_grenier", "femme", "#9aa7b5", "Pelage gris pâle, grandes oreilles rondes, chemise blanche à manches longues, gilet de cuir brun à poches, pantalon sombre, foulard rouge, sourire en coin.",
          "Elle n'a jamais rien volé. Les choses la suivent, c'est différent."),
    _hero("Balthazar", "ra_bravache", "ra_cale", "homme", "#d48a53", "Pelage noir, cicatrice sur le museau, chemise bouffante crème à manches longues, plastron de cuivre cabossé, pantalon bleu, grand chapeau à plume blanche, pose héroïque.",
          "Vainqueur de quarante duels. Il est seul à tenir le compte."),
    _hero("Tartine", "ra_grosbras", "ra_cuisine", "femme", "#c9a06a", "Très grande et large, pelage châtain épais, grosse chemise de toile bleue boutonnée, bretelles, pantalon brun, large ceinture, cordes autour des avant-bras, regard doux.",
          "Elle s'excuse toujours avant de frapper. Parfois après, quand elle est pressée."),
    _hero("Mèche", "ra_bricoleur", "ra_egout", "homme", "#e0c36a", "Maigre, pelage brun roussi par endroits, lunettes de cuivre sur le front, chemise jaune à manches longues, tablier de cuir brûlé, une moustache plus courte que l'autre.",
          "Sa dernière invention a très bien marché. C'était un tabouret."),
    _hero("Mijote", "ra_marmiton", "ra_champs", "femme", "#6da38c", "Ronde, pelage beige, foulard à carreaux sur la tête, robe de laine rouge sombre à manches longues, tablier de cuir taché, louche en fonte à la main, air sévère.",
          "Elle a nourri tout le quartier pendant la grande crue. Personne n'a jamais retrouvé le chien du notaire."),
    _hero("Floridor", "ra_cabotin", "ra_salon", "homme", "#b0587a", "Pelage blanc, oreilles beiges, pourpoint de velours bordeaux à manches longues, col blanc plissé, rubans dépareillés, pantalon noir, petite cape, patte sur le cœur.",
          "Il a joué tous les grands rôles, souvent le même soir, souvent devant personne."),
]
