"""Campagne Fantasy médiévale par défaut ("Les Cendres de Val-d'Ombre") et archétypes de PJ."""
from __future__ import annotations

from typing import Any

from .database import Database, new_id
from .voice_bank import voice_bank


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


def seed_default_campaign_director(db: Database, camp_id: str = "camp_val_dombre") -> None:
    """Enrichit la campagne par défaut (même sur une base existante) avec nœuds, horloges et fiches PNJ V3."""
    if not db.get_campaign(camp_id):
        return

    npc_enrichments = {
        "npc_bram": {
            "knows": "La cloche de la Tour d'Écume résonne chaque nuit depuis la disparition du bailli ; deux hommes encapuchonnés rôdaient près de la Place.",
            "crack_condition": "Relation >= 20 ou Persuasion/Intimidation DD 13, ou mentionner le sceau du bailli.",
        },
        "npc_lyra": {
            "knows": "Le Brasero d'Obsidienne sous la Tour ne peut être ouvert que par la clé du bailli et un rituel d'alignement lunaire.",
            "crack_condition": "Prouver sa valeur (indice concret ou Persuasion DD 14) pour qu'elle révèle ses soupçons sur la taupe.",
        },
        "npc_kaelen": {
            "knows": "Les créatures de cendre craignent le feu pur et l'argent gravé ; il a réparé une lanterne appartenant au bailli avant sa disparition.",
            "crack_condition": "Offrir du minerai d'obsidienne/argent ou gagner son respect (Relation >= 25).",
        },
        "npc_selene": {
            "knows": "La cendre n'est pas volcanique : c'est un résidu nécromantique issu de la crypte de la Tour d'Écume.",
            "crack_condition": "Acheter une fiole, montrer un indice du marché, ou réussir Intuition/Persuasion DD 12.",
        },
        "npc_grizak": {
            "knows": "Le sorcier de la Tour retient le chef gobelin dans la crypte et force le clan à patrouiller le bois.",
            "crack_condition": "Épargner sa vie, le payer (15 po) ou promettre de libérer son chef (Persuasion/Intimidation DD 11).",
        },
    }
    for nid, patch in npc_enrichments.items():
        npc = db.get_npc(nid)
        if npc and not npc.get("knows"):
            db.update_npc(nid, patch)

    if db.list_story_nodes(camp_id):
        return

    nodes = [
        {
            "node_key": "node_auberge_rumeurs",
            "title": "Les Murmures du Cerf Borgne",
            "location_id": "loc_auberge",
            "node_type": "scene",
            "status": "active",
            "summary": "L'auberge est tendue : Bram cache la clé de la crypte dans sa cave et Dame Lyra cherche des agents discrets pour retrouver le bailli.",
            "clues": [
                {
                    "id": "clue_cle_bram",
                    "text": "Clé en fer noir gravée d'un œil confiée à Bram par le bailli Aldren",
                    "flag": "has_crypt_key",
                    "skill": "Persuasion",
                    "dc": 13,
                    "found": False,
                },
                {
                    "id": "clue_contrat_lyra",
                    "text": "Dame Lyra confirme que la taupe du Conseil se sert du sceau du bailli",
                    "flag": "lyra_mandate",
                    "skill": "Intuition",
                    "dc": 12,
                    "found": False,
                },
            ],
            "required_flags": [],
            "unlock_flags": ["investigation_started"],
            "connected_nodes": ["node_marche_maison_bailli", "node_forge_armes"],
            "gm_notes": "Ne pas livrer la clé gratuitement : Bram a peur des représailles de la milice ou du culte.",
            "order_index": 1,
        },
        {
            "node_key": "node_marche_maison_bailli",
            "title": "La Maison Scellée du Bailli",
            "location_id": "loc_marche",
            "node_type": "clue",
            "status": "available",
            "summary": "La demeure du bailli est barrée de planches sous la brume. Sélène l'Herboriste observe la place depuis son étal.",
            "clues": [
                {
                    "id": "clue_temoin_selene",
                    "text": "Sélène a vu des hommes encapuchonnés traîner le bailli vers le Bois des Murmures à l'aube",
                    "flag": "trail_to_woods",
                    "skill": "Persuasion",
                    "dc": 12,
                    "found": False,
                },
                {
                    "id": "clue_journal_bailli",
                    "text": "Carnet brûlé mentionnant « le conseiller de Lyra négocie avec la Tour »",
                    "flag": "traitor_suspected",
                    "skill": "Investigation",
                    "dc": 13,
                    "found": False,
                },
            ],
            "required_flags": [],
            "unlock_flags": ["bailiff_house_searched"],
            "connected_nodes": ["node_bois_embuscade"],
            "gm_notes": "Des gardes nerveux surveillent la place ; forcer la porte sans discrétion alerte la patrouille.",
            "order_index": 2,
        },
        {
            "node_key": "node_forge_armes",
            "title": "L'Acier Runique de Kaelen",
            "location_id": "loc_forge",
            "node_type": "scene",
            "status": "available",
            "summary": "Kaelen travaille nuit et jour à forger des lames d'argent contre les créatures de cendre.",
            "clues": [
                {
                    "id": "clue_lanterne_bailli",
                    "text": "Lanterne de fer du bailli marquée de cendre violacée — même signature que la Tour d'Écume",
                    "flag": "spire_ash_confirmed",
                    "skill": "Arcanes",
                    "dc": 12,
                    "found": False,
                }
            ],
            "required_flags": [],
            "unlock_flags": ["forge_visited"],
            "connected_nodes": ["node_bois_embuscade"],
            "gm_notes": "Kaelen peut enduire une arme d'huile d'argent si le groupe gagne sa confiance.",
            "order_index": 3,
        },
        {
            "node_key": "node_bois_embuscade",
            "title": "L'Embuscade du Bois des Murmures",
            "location_id": "loc_bois",
            "node_type": "encounter",
            "status": "available",
            "summary": "Grizak et ses éclaireurs gobelins surveillent le sentier menant à la Tour sous la contrainte du sorcier.",
            "clues": [
                {
                    "id": "clue_passage_grizak",
                    "text": "Grizak connaît une brèche derrière la crypte évitant les pièges de l'entrée de la Tour",
                    "flag": "spire_secret_entrance",
                    "skill": "Intimidation",
                    "dc": 11,
                    "found": False,
                }
            ],
            "required_flags": [],
            "unlock_flags": ["spire_located"],
            "connected_nodes": ["node_tour_brasero"],
            "encounter": {
                "reason": "Éclaireurs gobelins du Bois des Murmures",
                "enemies": [
                    {"name": "Grizak l'Oreille-Fendue", "hp_max": 12, "ac": 13, "attack_bonus": 4, "damage_dice": "1d6+2"},
                    {"name": "Gobelin Rôdeur", "hp_max": 9, "ac": 12, "attack_bonus": 3, "damage_dice": "1d6+1"},
                ],
            },
            "gm_notes": "Résolution non-violente encouragée : Grizak préfère marchander sa peau contre la libération de son chef.",
            "order_index": 4,
        },
        {
            "node_key": "node_tour_brasero",
            "title": "La Crypte du Brasero d'Obsidienne",
            "location_id": "loc_ruines",
            "node_type": "climax",
            "status": "locked",
            "summary": "Sous la Tour d'Écume, le conseiller traître de Dame Lyra prépare le rituel pour briser le sceau du Brasero avec le sang du bailli prisonnier.",
            "clues": [
                {
                    "id": "clue_sceau_brasero",
                    "text": "La clé de Bram ou la destruction des trois braseros latéraux rompt immédiatement le rituel",
                    "flag": "ritual_weakness_known",
                    "skill": "Arcanes",
                    "dc": 13,
                    "found": False,
                }
            ],
            "required_flags": ["spire_located"],
            "unlock_flags": ["ritual_stopped", "bailiff_rescued"],
            "connected_nodes": [],
            "encounter": {
                "reason": "Rituel du Brasero d'Obsidienne",
                "enemies": [
                    {"name": "Conseiller Vaelen (Cultiste)", "hp_max": 26, "ac": 14, "attack_bonus": 5, "damage_dice": "1d8+2"},
                    {"name": "Sentinelle de Cendre", "hp_max": 18, "ac": 13, "attack_bonus": 4, "damage_dice": "1d6+2"},
                ],
            },
            "gm_notes": "Si le groupe a `has_crypt_key` ou `spire_secret_entrance`, ils surprennent le culte avant la fin du rituel.",
            "order_index": 5,
        },
    ]
    for n in nodes:
        db.upsert_story_node(camp_id, n)

    clocks = [
        {
            "clock_key": "clk_rituel_brasero",
            "title": "L'Éveil du Brasero d'Obsidienne",
            "description": "Le rituel souterrain progresse jusqu'à minuit. S'il s'achève, le bailli périt et la brume engloutit Val-d'Ombre.",
            "segments_filled": 0,
            "segments_max": 6,
            "status": "active",
            "hidden": False,
            "advance_on": ["time_advance", "stagnation", "failed_roll"],
            "milestones": [
                {"at": 2, "event": "La cloche de la Tour d'Écume sonne deux coups sourds ; la brume cendreuse s'épaissit dans les rues."},
                {"at": 4, "event": "Une lueur violacée perce l'horizon au-dessus du Bois des Murmures : le rituel entre dans sa phase finale !"},
            ],
            "trigger_event": "Minuit sonne : le sceau du Brasero se fissure et des ombres de cendre déferlent sur Val-d'Ombre !",
            "trigger_flag": "brasero_awakened",
            "stop_flag": "ritual_stopped",
        },
        {
            "clock_key": "clk_taupe_conseil",
            "title": "La Traque de la Taupe",
            "description": "Les agents du conseiller traître repèrent l'enquête des aventuriers et envoient des hommes de main pour les faire taire.",
            "segments_filled": 0,
            "segments_max": 4,
            "status": "active",
            "hidden": True,
            "advance_on": ["failed_roll", "combat_round"],
            "milestones": [
                {"at": 2, "event": "Une silhouette encapuchonnée quitte précipitamment l'ombre d'une ruelle après vous avoir observés."},
            ],
            "trigger_event": "Deux tueurs à la solde du conseiller surgissent pour éliminer les témoins et reprendre la clé !",
            "trigger_flag": "assassins_dispatched",
            "stop_flag": "ritual_stopped",
        },
    ]
    for clk in clocks:
        db.upsert_threat_clock(camp_id, clk)


def seed_default_fantasy_campaign(db: Database, force: bool = False, heroes: bool = False) -> dict[str, Any]:
    """Crée la campagne Fantasy 'Les Cendres de Val-d'Ombre' si aucune campagne n'existe (ou si `force`)."""
    existing = db.list_campaigns()
    if existing and not force:
        seed_default_campaign_director(db)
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
                "speaker": voice_bank.narrator_voice() or "Ryan",
                "style": "Voix grave, cinématique et posée de conteur de dark fantasy, diction claire en français.",
                "fx": "titan" if voice_bank.narrator_voice() else "narrator",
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

    # Une vraie partie démarre sans héros : chaque joueur crée le sien ou en prend un préfait. Les essais en demandent deux.
    for tpl in PLAYER_TEMPLATES[:2] if heroes else []:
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

    seed_default_campaign_director(db, camp_id)
    return camp
