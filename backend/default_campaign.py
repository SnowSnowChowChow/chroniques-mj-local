"""Campagne Fantasy médiévale par défaut ("Les Cendres de Val-d'Ombre") et archétypes de PJ."""
from __future__ import annotations

from typing import Any

from .database import Database, new_id


PLAYER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tpl_guerrier",
        "label": "Guerrier Nain — Thorin Martel-de-Fer",
        "name": "Thorin",
        "archetype": "Guerrier",
        "race": "Nain",
        "hp_max": 28,
        "ac": 16,
        "gold": 30,
        "avatar_color": "#d48a53",
        "stats": {"FOR": 16, "DEX": 11, "CON": 16, "INT": 10, "SAG": 12, "CHA": 10},
        "proficient_skills": ["Athlétisme", "Intimidation", "Survie"],
        "backstory": "Ancien garde des mines du Nord, fidèle à ses compagnons et méfiant envers la magie noire.",
        "inventory": [
            {"id": "w_hache", "name": "Hache de bataille runique", "kind": "weapon", "quantity": 1, "damage": "1d8+1", "stat": "FOR", "equipped": True, "description": "Lourde hache naine gravée."},
            {"id": "a_cotte", "name": "Cotte de mailles", "kind": "armor", "quantity": 1, "ac_bonus": 4, "equipped": True, "description": "Armure robuste."},
            {"id": "c_potion1", "name": "Potion de soin mineure", "kind": "consumable", "quantity": 2, "heal": "2d4+2", "description": "Rend des PV."},
            {"id": "m_torche", "name": "Torche de résine", "kind": "misc", "quantity": 3, "description": "Éclaire dans l'obscurité."},
        ],
    },
    {
        "id": "tpl_voleuse",
        "label": "Voleuse Elfe — Lyana Ombrelame",
        "name": "Lyana",
        "archetype": "Voleuse",
        "race": "Elfe",
        "hp_max": 22,
        "ac": 14,
        "gold": 45,
        "avatar_color": "#6da38c",
        "stats": {"FOR": 10, "DEX": 17, "CON": 12, "INT": 13, "SAG": 13, "CHA": 14},
        "proficient_skills": ["Discrétion", "Acrobaties", "Crochetage", "Perception", "Tromperie"],
        "backstory": "Éclaireuse urbaine au passé trouble, experte en serrures et en secrets qui ne devraient pas être vendus.",
        "inventory": [
            {"id": "w_dagues", "name": "Dagues jumelles d'obsidienne", "kind": "weapon", "quantity": 1, "damage": "1d6+1", "stat": "DEX", "equipped": True, "description": "Rapides et silencieuses."},
            {"id": "w_arc", "name": "Arc court de chasse", "kind": "weapon", "quantity": 1, "damage": "1d6", "stat": "DEX", "equipped": False, "description": "Portée moyenne."},
            {"id": "m_crochets", "name": "Outils de voleur", "kind": "misc", "quantity": 1, "description": "Pour crocheter serrures et pièges."},
            {"id": "c_potion2", "name": "Potion de soin mineure", "kind": "consumable", "quantity": 2, "heal": "2d4+2", "description": "Rend des PV."},
        ],
    },
    {
        "id": "tpl_mage",
        "label": "Mage Humain — Aldric de Cendre-Tour",
        "name": "Aldric",
        "archetype": "Mage",
        "race": "Humain",
        "hp_max": 18,
        "ac": 12,
        "gold": 35,
        "avatar_color": "#7b9acc",
        "stats": {"FOR": 9, "DEX": 13, "CON": 12, "INT": 17, "SAG": 14, "CHA": 12},
        "proficient_skills": ["Arcanes", "Histoire", "Investigation", "Persuasion"],
        "backstory": "Érudit banni de l'Académie pour avoir étudié les anciennes reliques des Cendres.",
        "inventory": [
            {"id": "w_baton", "name": "Trait de feu (Bâton d'ambre)", "kind": "weapon", "quantity": 1, "damage": "1d10", "stat": "INT", "equipped": True, "description": "Canalise une décharge enflammée."},
            {"id": "m_grimoire", "name": "Grimoire scellé", "kind": "misc", "quantity": 1, "description": "Notes d'arcanes et rituels."},
            {"id": "c_potion3", "name": "Potion de soin mineure", "kind": "consumable", "quantity": 2, "heal": "2d4+2", "description": "Rend des PV."},
        ],
    },
    {
        "id": "tpl_clerc",
        "label": "Clerc — Sœur Elara de l'Aube",
        "name": "Elara",
        "archetype": "Clerc",
        "race": "Demi-Elfe",
        "hp_max": 24,
        "ac": 15,
        "gold": 25,
        "avatar_color": "#d4a853",
        "stats": {"FOR": 13, "DEX": 10, "CON": 14, "INT": 11, "SAG": 16, "CHA": 14},
        "proficient_skills": ["Médecine", "Intuition", "Persuasion", "Histoire"],
        "backstory": "Guérisseuse itinérante venue à Val-d'Ombre enquêter sur la brume maudite qui ronge la vallée.",
        "inventory": [
            {"id": "w_masse", "name": "Masse bénie de l'Aube", "kind": "weapon", "quantity": 1, "damage": "1d8", "stat": "FOR", "equipped": True, "description": "Brille faiblement face aux morts-vivants."},
            {"id": "c_baume", "name": "Baume sacré de guérison", "kind": "consumable", "quantity": 3, "heal": "2d6+2", "description": "Soin puissant."},
            {"id": "m_symbole", "name": "Symbole solaire d'argent", "kind": "misc", "quantity": 1, "description": "Focaliseur divin."},
        ],
    },
    {
        "id": "tpl_rodeur",
        "label": "Rôdeur — Corvus le Pisteur",
        "name": "Corvus",
        "archetype": "Rôdeur",
        "race": "Humain",
        "hp_max": 25,
        "ac": 14,
        "gold": 25,
        "avatar_color": "#a87bc7",
        "stats": {"FOR": 13, "DEX": 16, "CON": 14, "INT": 11, "SAG": 15, "CHA": 10},
        "proficient_skills": ["Survie", "Perception", "Discrétion", "Nature"],
        "backstory": "Chasseur de monstres solitaire qui connaît chaque sentier du Bois des Murmures.",
        "inventory": [
            {"id": "w_arclong", "name": "Arc long en if noir", "kind": "weapon", "quantity": 1, "damage": "1d8+1", "stat": "DEX", "equipped": True, "description": "Précis à longue distance."},
            {"id": "w_epee", "name": "Épée courte de pisteur", "kind": "weapon", "quantity": 1, "damage": "1d6", "stat": "DEX", "equipped": False, "description": "Arme de secours."},
            {"id": "c_potion4", "name": "Potion de soin mineure", "kind": "consumable", "quantity": 2, "heal": "2d4+2", "description": "Rend des PV."},
        ],
    },
]


def seed_default_fantasy_campaign(db: Database) -> dict[str, Any]:
    """Crée la campagne Fantasy 'Les Cendres de Val-d'Ombre' si aucune campagne n'existe."""
    existing = db.list_campaigns()
    if existing:
        return existing[0]

    camp_id = "camp_val_dombre"
    loc_auberge = "loc_auberge"
    loc_marche = "loc_marche"
    loc_forge = "loc_forge"
    loc_bois = "loc_bois"
    loc_ruines = "loc_ruines"

    camp = db.create_campaign(
        {
            "id": camp_id,
            "title": "Les Cendres de Val-d'Ombre",
            "genre": "Fantasy Médiévale",
            "tone": "Sombre, cinématique et immersif, riche en mystères et choix moraux",
            "pitch": (
                "La bourgade frontalière de Val-d'Ombre est isolée depuis trois nuits par une brume cendreuse. "
                "Le bailli a disparu, des silhouettes rôdent dans le Bois des Murmures, et une ancienne cloche "
                "résonne chaque minuit depuis les Ruines de la Tour d'Écume."
            ),
            "world_lore": (
                "Val-d'Ombre est un bourg fortifié aux marches d'un ancien royaume déchu. "
                "Autrefois, les Veilleurs scellèrent un Brasero d'Obsidienne sous la Tour d'Écume. "
                "Depuis une semaine, les récoltes pourrissent, des gobelins pillards osent approcher des remparts, "
                "et les habitants soupçonnent une trahison au sein même du conseil."
            ),
            "gm_secret_plot": (
                "TRAME SECRÈTE DU MJ : Le bailli Aldren n'a pas été assassiné ; il a été enlevé par un culte mineur "
                "mené en secret par le conseiller de Dame Lyra (elle-même soupçonne une taupe mais ignore qui). "
                "Bram l'aubergiste a caché la clé de la crypte de la Tour d'Écume dans sa cave par peur des représailles. "
                "Les gobelins de Grizak travaillent à contrecœur pour les ombres de la Tour, qui retiennent leur chef."
            ),
            "current_location_id": loc_auberge,
            "day": 1,
            "time_of_day": "Crépuscule",
            "weather": "Pluie fine et brume cendreuse",
            "narrator_voice": {
                "speaker": "Ryan",
                "style": "Voix grave, cinématique et posée de conteur de dark fantasy, diction claire en français.",
                "fx": "narrator",
            },
        }
    )

    locations = [
        {
            "id": loc_auberge,
            "name": "L'Auberge du Cerf Borgne",
            "description": "Une salle basse enfumée aux poutres noircies, éclairée par un âtre crépitant. Les villageois chuchotent devant leurs chopes.",
            "atmosphere": "Chaleur du feu, odeur de ragoût épicé, pluie battant les volets, tension sourde.",
            "danger_level": 1,
            "connections": [loc_marche, loc_forge],
            "discovered": True,
        },
        {
            "id": loc_marche,
            "name": "La Place du Marché Brumeux",
            "description": "Pavés luisants de pluie, étals à moitié fermés, lanterne de fer grinçant au vent devant la maison du bailli scellée.",
            "atmosphere": "Brume épaisse, cris lointains de corbeaux, gardes nerveux.",
            "danger_level": 2,
            "connections": [loc_auberge, loc_forge, loc_bois],
            "discovered": True,
        },
        {
            "id": loc_forge,
            "name": "La Forge des Pierres-Rouges",
            "description": "Un atelier de pierre sombre où l'enclume résonne encore tard le soir. Des armes runiques pendent aux murs.",
            "atmosphere": "Chaleur ardente, étincelles, odeur de charbon et d'acier trempé.",
            "danger_level": 1,
            "connections": [loc_auberge, loc_marche],
            "discovered": True,
        },
        {
            "id": loc_bois,
            "name": "Le Bois des Murmures",
            "description": "Des chênes centenaires tordus enveloppés de brume grise. Des empreintes griffues et des totems gobelins bordent le sentier.",
            "atmosphere": "Silence oppressant, craquements de branches, bruissements invisibles.",
            "danger_level": 3,
            "connections": [loc_marche, loc_ruines],
            "discovered": True,
        },
        {
            "id": loc_ruines,
            "name": "Les Ruines de la Tour d'Écume",
            "description": "Un donjon brisé surplombant la vallée. Une lueur violacée filtre d'une grille de crypte sous les gravats.",
            "atmosphere": "Vent glacial, bourdonnement arcanique, danger imminent.",
            "danger_level": 4,
            "connections": [loc_bois],
            "discovered": False,
        },
    ]
    for loc in locations:
        db.upsert_location(camp_id, loc)

    npcs = [
        {
            "id": "npc_bram",
            "name": "Bram l'Aubergiste",
            "role": "Tenancier du Cerf Borgne",
            "location_id": loc_auberge,
            "personality": "Bourru, pragmatique, protecteur envers ses clients, mais tendu et sur ses gardes.",
            "motivations": "Protéger le village et éviter que la milice ne découvre ce qu'il cache dans sa cave.",
            "secrets": "Le bailli Aldren lui a confié une clé en fer noir gravée d'un œil juste avant de disparaître.",
            "relation": 10,
            "mood": "Inquiet",
            "hp_max": 20,
            "ac": 11,
            "met_by_party": True,
            "voice_speaker": "Uncle_Fu",
            "voice_style": "Voix d'homme mûr, chaude mais bourrue et fatiguée, ton d'aubergiste inquiet.",
            "voice_fx": "none",
            "avatar_color": "#d48a53",
        },
        {
            "id": "npc_lyra",
            "name": "Dame Lyra de Val-Claire",
            "role": "Émissaire elfe du Conseil",
            "location_id": loc_auberge,
            "personality": "Raffinée, incisive, méfiante, parle avec élégance et autorité.",
            "motivations": "Retrouver le bailli vivant et identifier qui manipule le sceau de la Tour d'Écume.",
            "secrets": "Elle soupçonne la présence d'un espion dans sa propre escorte et dispose de 150 pièces d'or pour des mercenaires discrets.",
            "relation": 0,
            "mood": "Observatrice",
            "hp_max": 24,
            "ac": 14,
            "met_by_party": True,
            "voice_speaker": "Serena",
            "voice_style": "Voix féminine noble, calme, assurée et légèrement distante.",
            "voice_fx": "none",
            "avatar_color": "#a87bc7",
        },
        {
            "id": "npc_kaelen",
            "name": "Kaelen Martel-Rouge",
            "role": "Forgeron nain",
            "location_id": loc_forge,
            "personality": "Franc, bruyant, loyal, adore parler d'acier et déteste les nobles hypocrites.",
            "motivations": "Forger des lames capables de blesser les créatures de cendre qui rôdent la nuit.",
            "secrets": "Il sait graver des runes d'argent sur les armes si on lui rapporte du minerai de la Tour.",
            "relation": 15,
            "mood": "Déterminé",
            "hp_max": 30,
            "ac": 15,
            "met_by_party": False,
            "voice_speaker": "Eric",
            "voice_style": "Voix masculine rocailleuse, forte et enthousiaste de forgeron nain.",
            "voice_fx": "deep",
            "avatar_color": "#c96b5a",
        },
        {
            "id": "npc_selene",
            "name": "Sélène l'Herboriste",
            "role": "Apothicaire de la Place",
            "location_id": loc_marche,
            "personality": "Douce, énigmatique, observe tout avec un sourire calme qui met mal à l'aise.",
            "motivations": "Étudier la cendre magique qui tombe sur la vallée et vendre ses élixirs.",
            "secrets": "Elle a vu des hommes encapuchonnés traîner un prisonnier vers le Bois des Murmures à l'aube.",
            "relation": 5,
            "mood": "Mystérieuse",
            "hp_max": 16,
            "ac": 11,
            "met_by_party": False,
            "voice_speaker": "Vivian",
            "voice_style": "Voix féminine douce, murmurée et intrigante.",
            "voice_fx": "none",
            "avatar_color": "#6da38c",
        },
        {
            "id": "npc_grizak",
            "name": "Grizak l'Oreille-Fendue",
            "role": "Éclaireur gobelin rusé",
            "location_id": loc_bois,
            "personality": "Lâche, nerveux, sarcastique mais prêt à marchander sa peau contre des informations.",
            "motivations": "Survivre et libérer son clan de l'emprise du sorcier des Ruines.",
            "secrets": "Il connaît un passage secret qui évite les pièges de l'entrée de la Tour d'Écume.",
            "relation": -25,
            "mood": "Craintif et agressif",
            "hp_max": 12,
            "ac": 13,
            "attack_bonus": 4,
            "damage_dice": "1d6+2",
            "met_by_party": False,
            "voice_speaker": "Dylan",
            "voice_style": "Voix rapide, sournoise et nerveuse de gobelin.",
            "voice_fx": "goblin",
            "avatar_color": "#5ba8a0",
        },
    ]
    for npc in npcs:
        db.upsert_npc(camp_id, npc)

    quests = [
        {
            "id": "quest_bailli",
            "title": "La Disparition du Bailli Aldren",
            "description": "Le bailli de Val-d'Ombre s'est volatilisé depuis trois nuits. Retrouvez sa trace et découvrez ce qui réveille la brume cendreuse.",
            "status": "active",
            "objectives": [
                "Interroger les témoins à l'Auberge du Cerf Borgne ou sur la Place du Marché",
                "Suivre les pistes dans le Bois des Murmures",
                "Découvrir ce qui se trame aux Ruines de la Tour d'Écume",
            ],
            "reward": "150 pièces d'or & faveur du Conseil",
            "giver_npc_id": "npc_lyra",
        }
    ]
    for q in quests:
        db.upsert_quest(camp_id, q)

    # Deux personnages par défaut prêts à jouer (les joueurs peuvent les prendre ou en créer de nouveaux)
    for tpl in PLAYER_TEMPLATES[:2]:
        data = {k: v for k, v in tpl.items() if k not in ("id", "label")}
        data["id"] = new_id("pj")
        db.create_player(camp_id, data)

    # Scène d'introduction multi-voix prête à écouter !
    db.add_message(
        camp_id,
        {
            "role": "narrator",
            "speaker_id": "narrator",
            "speaker_name": "Maître du Jeu",
            "emotion": "grave, immersif et atmosphérique",
            "text": (
                "La pluie d'automne cingle les volets de l'Auberge du Cerf Borgne. "
                "Dehors, une brume couleur de cendre enveloppe les toits de Val-d'Ombre. "
                "Autour de l'âtre, les villageois baissent la voix tandis que Bram l'aubergiste essuie nerveusement un verre fêlé. "
                "Dans un recoin ombragé, une femme elfe drapée d'un manteau sombre vous observe en silence."
            ),
            "location_id": loc_auberge,
        },
    )
    db.add_message(
        camp_id,
        {
            "role": "npc",
            "speaker_id": "npc_bram",
            "speaker_name": "Bram l'Aubergiste",
            "emotion": "inquiet et bourru",
            "text": (
                "Si vous comptez quitter le village avant la nuit, oubliez ça... "
                "La cloche de la vieille tour a encore sonné hier soir, et personne n'a revu le bailli depuis trois jours. "
                "Vous cherchez du travail, étrangers, ou juste un toit sec ?"
            ),
            "location_id": loc_auberge,
        },
    )

    return camp
