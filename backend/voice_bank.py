"""Banque de Voix Françaises Verrouillées (empreintes .npz pré-calculées pour Qwen3-TTS-0.6B-Base).

Chaque voix de la banque possède :
- Un extrait de référence propre en français natif (`data/voice_bank/<id>.wav`, 5–8 s, 24 kHz mono)
- Sa transcription exacte vérifiée par Whisper (`ref_text`)
- Son empreinte acoustique pré-extraite (`data/voice_bank/<id>.npz` : `ref_code` + `ref_spk_embedding`)

En partie, `FasterQwen3TTS` (`0.6B-Base` CUDA Graphs) charge directement le `.npz` depuis la RAM
(< 1 ms, zéro ré-encodage audio) en mode ICL : chaque personnage garde exactement le même timbre
et un vrai accent français natif d'une phrase et d'un tour à l'autre.
"""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .config import DATA_DIR
from .voice_catalog_200 import build_full_200_voice_catalog

logger = logging.getLogger("chroniques.voice_bank")

VOICE_BANK_DIR = DATA_DIR / "voice_bank"
VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
VOICE_BANK_INDEX = VOICE_BANK_DIR / "bank.json"

# Catalogue des 18 archétypes français haute distinction (générés via VoiceDesign 1.7B + QA Whisper)
FRENCH_VOICE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "narrateur_cinema",
        "label": "Narrateur Cinéma — Homme grave, posé & théâtral",
        "gender": "M",
        "archetype": "Maître du Jeu, narrateur principal, dark fantasy, épique",
        "tags": ["narrator", "mj", "fantasy", "grave", "cinema"],
        "default_fx": "narrator",
        "f0_range": [80, 128],
        "instruct": (
            "A 48-year-old French man with a very deep, rich, warm, resonant bass-baritone male voice. "
            "Slow, calm, authoritative cinematic dark-fantasy audiobook narrator with a deep chest voice."
        ),
        "ref_text": (
            "La pluie de cendres tombe sans bruit sur les toits d'ardoise, tandis que les lanternes "
            "vacillent dans la brume épaisse du crépuscule."
        ),
    },
    {
        "id": "narrateur_horreur",
        "label": "Narrateur Suspense — Homme sombre, feutré & tendu",
        "gender": "M",
        "archetype": "Narrateur horreur, Cthulhu, enquête, thriller nocturne",
        "tags": ["narrator", "horreur", "cthulhu", "enquete", "sombre"],
        "default_fx": "none",
        "f0_range": [82, 132],
        "instruct": (
            "A 52-year-old French man with a very low, dark, hushed, slightly raspy bass male voice "
            "speaking close to the microphone, eerie calm suspenseful thriller narrator."
        ),
        "ref_text": (
            "Derrière la porte condamnée du sous-sol, quelque chose gratte lentement le bois humide "
            "en attendant que vous osiez approcher la lampe."
        ),
    },
    {
        "id": "narratrice_conteuse",
        "label": "Narratrice Conteuse — Femme claire, chaleureuse & posée",
        "gender": "F",
        "archetype": "Narratrice principale alternative, conte, féerie, aventure",
        "tags": ["narrator", "conteuse", "femme", "aventure"],
        "default_fx": "narrator",
        "instruct": (
            "Femme française de 38 ans, voix médium chaleureuse, posée, expressive et parfaitement "
            "articulée de narratrice professionnelle de roman fantastique."
        ),
        "ref_text": (
            "Aux confins des terres oubliées, les anciennes pierres gardent encore la mémoire "
            "des serments prêtés sous la lumière pâle des étoiles."
        ),
    },
    {
        "id": "aubergiste_bourru",
        "label": "Aubergiste Bourru — Homme mûr, rauque & chaleureux",
        "gender": "M",
        "archetype": "Aubergiste, vétéran, vieux marin, marchand bourru, Bram",
        "tags": ["aubergiste", "bram", "vieux", "veteran", "marin", "bourru", "taverne"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 58 ans, voix grave, légèrement rauque et fatiguée par l'âge, "
            "ton bourru mais humain d'un vieil aubergiste qui a trop vu de mauvais jours."
        ),
        "ref_text": (
            "Assieds-toi près du feu, mon garçon, et baisse d'un ton si tu veux pas attirer "
            "les oreilles indiscrètes de la milice ce soir."
        ),
    },
    {
        "id": "nain_forgeron",
        "label": "Nain Forgeron — Homme rocailleux, fort & massif",
        "gender": "M",
        "archetype": "Nain, forgeron, colosse, guerrier lourd, Torin, Thorin",
        "tags": ["nain", "forgeron", "colosse", "guerrier", "torin", "thorin", "marteau"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 48 ans, voix très grave, rocailleuse, robuste et énergique "
            "de forgeron ou de guerrier massif, articulation franche et directe."
        ),
        "ref_text": (
            "Cet acier n'a jamais plié sous le marteau, et ce ne sont pas trois brigands "
            "mal armés qui vont me faire reculer d'un seul pas."
        ),
    },
    {
        "id": "inquisiteur_glacial",
        "label": "Inquisiteur Glacial — Homme froid, autoritaire & tranchant",
        "gender": "M",
        "archetype": "Inquisiteur, seigneur cruel, antagoniste noble, assassin froid",
        "tags": ["inquisiteur", "malcor", "seigneur", "mechant", "noble", "assassin", "froid"],
        "default_fx": "none",
        "instruct": (
            "Homme français de 42 ans, voix posée, glaciale, sèche et autoritaire d'aristocrate "
            "impitoyable, diction chirurgicale avec un calme menaçant."
        ),
        "ref_text": (
            "Vous confondez ma patience avec de la clémence. Remettez-moi cette lettre maintenant, "
            "ou je ferai parler chaque témoin de cette ruelle."
        ),
    },
    {
        "id": "erudit_vieux",
        "label": "Vieil Érudit — Homme âgé, lent, sage & réfléchi",
        "gender": "M",
        "archetype": "Vieux sage, archiviste, mage âgé, alchimiste, médecin",
        "tags": ["vieux", "sage", "mage", "archiviste", "alchimiste", "erudit", "medecin", "bailli"],
        "default_fx": "none",
        "instruct": (
            "Vieil homme français de 72 ans, voix douce, fatiguée, légèrement tremblante et posée "
            "de savant ou d'archiviste âgé, rythme lent et réfléchi."
        ),
        "ref_text": (
            "J'ai passé quarante hivers à déchiffrer ces manuscrits poussiéreux, et crois-moi, "
            "certains secrets méritent de rester enfouis sous la pierre."
        ),
    },
    {
        "id": "voleur_nerveux",
        "label": "Voleur Rusé — Jeune homme vif, nerveux & sarcastique",
        "gender": "M",
        "archetype": "Voleur, contact louche, espion, escroc, Vex, informateur",
        "tags": ["voleur", "vex", "contact", "espion", "escroc", "malin", "nerveux", "roublard"],
        "default_fx": "none",
        "instruct": (
            "Jeune homme français de 27 ans, voix vive, légèrement nasillarde, rapide et malicieuse "
            "de roublard des bas-fonds, ton sarcastique et sur ses gardes."
        ),
        "ref_text": (
            "Hé, on se calme ! Je vends des informations, pas des miracles. Si tu veux passer "
            "les égouts vivant, faudra allonger la monnaie d'abord."
        ),
    },
    {
        "id": "jeune_eclaireur",
        "label": "Jeune Éclaireur — Jeune homme clair, franc & dynamique",
        "gender": "M",
        "archetype": "Jeune aventurier, barde, apprenti, messager, éclaireur",
        "tags": ["jeune", "eclaireur", "barde", "apprenti", "messager", "aventurier"],
        "default_fx": "none",
        "instruct": (
            "Jeune homme français de 22 ans, voix claire, légère, dynamique et sincère, "
            "ton vif et alerte de jeune aventurier ou d'éclaireur."
        ),
        "ref_text": (
            "J'ai repéré des traces fraîches près de la vieille tour ce matin ! Si on part tout de suite, "
            "on peut les rattraper avant la tombée de la nuit."
        ),
    },
    {
        "id": "capitaine_milice",
        "label": "Capitaine de Garde — Homme ferme, sec & militaire",
        "gender": "M",
        "archetype": "Capitaine, sergent, garde, chevalier, soldat, mercenaire",
        "tags": ["capitaine", "sergent", "garde", "milice", "chevalier", "soldat", "mercenaire"],
        "default_fx": "none",
        "f0_range": [88, 138],
        "instruct": (
            "A 40-year-old military captain man with a deep, firm, commanding, dry baritone male voice. "
            "Authoritative, stern, direct soldier accustomed to barking orders."
        ),
        "ref_text": (
            "Halte ! Montrez vos mains et déclinez vos noms immédiatement. Le couvre-feu est déclaré "
            "dans tout le quartier jusqu'au lever du jour."
        ),
    },
    {
        "id": "gobelin_hysterique",
        "label": "Gobelin Sournois — Voix aiguë, rapide & grinçante",
        "gender": "M",
        "archetype": "Gobelin, lutin, créature rusée, fou, Skrix",
        "tags": ["gobelin", "skrix", "lutin", "imp", "kobold", "fou", "creature"],
        "default_fx": "none",
        "instruct": (
            "Voix masculine très aiguë, grinçante, rapide, sournoise et nerveuse de petite créature "
            "rusée ou de gobelin excité, parler saccadé et théâtral en français."
        ),
        "ref_text": (
            "Héhé, pas touche au coffre brillant ! Les grands lourdauds n'ont rien vu dans le noir, "
            "mais moi j'entends tout et je pique tout !"
        ),
    },
    {
        "id": "monstre_abyssal",
        "label": "Entité Abyssale — Voix très grave, lente & caverneuse",
        "gender": "M",
        "archetype": "Démon, dragon, golem, mort-vivant, boss, monstre",
        "tags": ["monstre", "demon", "dragon", "golem", "boss", "mort-vivant", "abyssal"],
        "default_fx": "none",
        "f0_range": [68, 118],
        "instruct": (
            "An ancient male demon overlord with an extremely deep, booming, cavernous, low-pitched "
            "guttural bass male voice, slow, heavy, and deeply menacing."
        ),
        "ref_text": (
            "Mortels imprudents, vous avez brisé le sceau de ma prison. Vos petites lames "
            "ne vous protégeront pas de la nuit qui approche."
        ),
    },
    {
        "id": "dame_noble",
        "label": "Dame Noble / Elfe — Femme altière, calme & assurée",
        "gender": "F",
        "archetype": "Dame noble, reine, émissaire elfe, magicienne, diplomate, Lyra",
        "tags": ["dame", "lyra", "elfe", "reine", "noble", "magicienne", "emissaire", "diplomate"],
        "default_fx": "none",
        "f0_range": [182, 255],
        "instruct": (
            "A 35-year-old aristocratic French woman with a clearly feminine, poised, elegant, "
            "slightly haughty female voice, refined and confident noblewoman."
        ),
        "ref_text": (
            "Je n'ai pas traversé la province pour écouter des rumeurs de taverne. "
            "Dites-moi exactement ce que vous savez, et choisissez bien vos mots."
        ),
    },
    {
        "id": "espionne_railleuse",
        "label": "Espionne Railleuse — Femme grave, sèche & ironique",
        "gender": "F",
        "archetype": "Espionne, mercenaire, voleuse, netrunner cyberpunk, Vespera",
        "tags": ["espionne", "vespera", "voleuse", "mercenaire", "cyberpunk", "railleuse", "assassine"],
        "default_fx": "none",
        "instruct": (
            "Femme française de 31 ans, voix grave et veloutée, sèche, ironique et confiante, "
            "ton pragmatique d'espionne ou de mercenaire aguerrie."
        ),
        "ref_text": (
            "Trente secondes pour me convaincre ? T'es ambitieux pour un type qui saigne déjà "
            "sur le parquet. Parle vite, la patrouille tourne au coin de la rue."
        ),
    },
    {
        "id": "sorciere_mystique",
        "label": "Sorcière / Oracle — Femme âgée, murmurée & mystérieuse",
        "gender": "F",
        "archetype": "Herboriste, sorcière, oracle, voyante, spectre, Mère Morwen",
        "tags": ["sorciere", "morwen", "herboriste", "oracle", "voyante", "spectre", "mystique"],
        "default_fx": "none",
        "f0_range": [175, 250],
        "instruct": (
            "A 60-year-old older French woman with a clearly feminine, hushed, slightly raspy, "
            "mysterious female voice, slow eerie fortune-teller and herbalist cadence."
        ),
        "ref_text": (
            "Les racines de la forêt murmurent votre nom depuis l'aube. Buvez cette décoction "
            "si vous voulez voir ce qui se cache derrière le voile."
        ),
    },
    {
        "id": "aventuriere_vive",
        "label": "Aventurière Vive — Jeune femme lumineuse & énergique",
        "gender": "F",
        "archetype": "Aventurière, éclaireuse, jeune rebelle, messagère, Lyana",
        "tags": ["aventuriere", "lyana", "jeune", "rebelle", "messagere", "fée", "fille"],
        "default_fx": "none",
        "instruct": (
            "Jeune femme française de 23 ans, voix fraîche, vive, expressive et énergique, "
            "ton alerte et audacieux de jeune aventurière."
        ),
        "ref_text": (
            "On ne va quand même pas rester plantés ici à attendre qu'ils nous encerclent ! "
            "Passez par les toits, je couvre vos arrières."
        ),
    },
    {
        "id": "pretresse_douce",
        "label": "Prêtresse / Guérisseuse — Femme douce, apaisante & claire",
        "gender": "F",
        "archetype": "Prêtresse, guérisseuse, alliée, marchande bienveillante",
        "tags": ["pretresse", "guerisseuse", "soin", "alliee", "marchande", "douce", "claire"],
        "default_fx": "none",
        "instruct": (
            "Femme française de 34 ans, voix douce, chaleureuse, rassurante et limpide "
            "de guérisseuse ou de prêtresse bienveillante."
        ),
        "ref_text": (
            "Ne bougez pas, laissez-moi nettoyer cette blessure avant qu'elle ne s'infecte. "
            "Vous êtes en sécurité ici jusqu'à demain matin."
        ),
    },
    {
        "id": "ia_froide",
        "label": "IA / Androïde — Femme calme, neutre & précise",
        "gender": "F",
        "archetype": "IA de vaisseau, androïde, système cyberpunk, voix synthétique",
        "tags": ["ia", "robot", "androide", "vaisseau", "systeme", "scifi", "radio"],
        "default_fx": "radio",
        "instruct": (
            "Femme française de 30 ans, voix parfaitement neutre, calme, lisse, sans émotion "
            "et très articulée d'intelligence artificielle ou d'interface de vaisseau spatial."
        ),
        "ref_text": (
            "Alerte détectée dans le secteur inférieur. Probabilité de survie estimée à "
            "trente-deux pour cent. Veuillez confirmer votre itinéraire."
        ),
    },
]

# Catalogue complet des 200 voix françaises naturelles (18 historiques + 182 archétypes physiques & accents)
ALL_VOICE_PRESETS: list[dict[str, Any]] = build_full_200_voice_catalog(FRENCH_VOICE_PRESETS)

# Voix choisie pour le narrateur. Présente dans la banque, elle passe avant celle du scénario.
NARRATOR_VOICE = "narrateur_titan"

# Correspondance automatique des anciens IDs CustomVoice (Ryan, Uncle_Fu, etc.) vers la Banque FR
LEGACY_SPEAKER_MAP: dict[str, str] = {
    "Ryan": "narrateur_cinema",
    "Uncle_Fu": "aubergiste_bourru",
    "Eric": "nain_forgeron",
    "Aiden": "jeune_eclaireur",
    "Dylan": "voleur_nerveux",
    "Serena": "dame_noble",
    "Vivian": "sorciere_mystique",
    "Ono_Anna": "aventuriere_vive",
    "Sohee": "pretresse_douce",
}

_UNIVERSE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "cyberpunk": ("cyberpunk", "cyber", "néon", "neon", "corpo", "arasaka", "netrunner", "hacker", "charcudoc", "ripperdoc", "fixer", "night city", "2077", "2099", "drone", "implant", "mégapole"),
    "cthulhu": ("cthulhu", "lovecraft", "arkham", "miskatonic", "1920", "1925", "horreur", "enquête", "enquete", "détective", "detective", "occulte", "mythe", "manoir", "innsmouth"),
    "warhammer": ("warhammer", "vieux monde", "altdorf", "sigmar", "skaven", "répurgateur", "repurgateur", "chaos", "nuln", "kislev", "bretonnien", "tiléen", "malepierre", "grimdark"),
    "medieval": ("médiéval", "medieval", "chevalier", "seigneur", "donjon", "taverne", "auberge", "village", "royaume", "bailli", "paysan", "forgeron"),
    "fantasy": ("fantasy", "fantastique", "elfe", "nain", "gobelin", "orque", "dragon", "mage", "sorcier", "rune", "donjon", "halfelin", "tieffelin"),
    "scifi": ("sci-fi", "scifi", "space", "spatial", "vaisseau", "étoile", "station", "androïde", "androide", "robot", "ia"),
}

_SPECIES_KEYWORDS: dict[str, tuple[str, ...]] = {
    "nain": ("nain", "naine", "dwarf", "dwarven", "barbu", "forgeron", "mineur"),
    "elfe": ("elfe", "elf", "haut-elfe", "drow", "sylvain", "elven"),
    "orque": ("orque", "orc", "peau-verte", "uruk"),
    "gobelin": ("gobelin", "goblin", "lutin", "kobold", "imp", "ricalu", "snargle"),
    "skaven": ("skaven", "homme-rat", "rat-man", "hommes-rats"),
    "halfelin": ("halfelin", "halfling", "hobbit"),
    "tieffelin": ("tieffelin", "tiefling", "démoniaque"),
    "mort_vivant": ("vampire", "spectre", "fantôme", "fantome", "esprit", "nécromancien", "mort-vivant", "liche", "zombi"),
    "monstre": ("monstre", "démon", "demon", "dragon", "troll", "ogre", "géant", "geant", "golem", "colosse"),
    "androide": ("androïde", "androide", "robot", "ia ", "synthétique", "drone", "terminal", "ordinateur"),
}

_ACCENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "japonais": ("japonais", "japonaise", "tokyo", "kyoto", "arasaka", "yakuza", "samouraï", "kunoichi", "ninja", "kenji", "akira", "yuki", "haruka", "sato", "tanaka"),
    "chinois": ("chinois", "chinoise", "shanghai", "canton", "chinatown", "triade", "wei", "mei", "chen", "lin", "vietnam", "asiatique"),
    "coreen": ("coréen", "coreen", "coréenne", "séoul", "seoul", "ji-hoon", "min-ji", "kim", "park"),
    "americain": ("américain", "americain", "américaine", "boston", "new york", "new-york", "chicago", "arkham", "night city", "usa", "yankee", "gangster", "privé", "fixer"),
    "americain_sud": ("texas", "louisiane", "sudiste", "shérif", "sherif", "cowboy", "nomade", "badlands"),
    "africain_ouest": ("africain", "africaine", "sénégal", "senegal", "dakar", "abidjan", "ivoirien", "mali", "nigeria", "nigérian", "ghana", "vaudou", "caribéen", "antillais", "amadou", "aminata", "kofi", "kwame"),
    "africain_central": ("cameroun", "congo", "kinshasa", "gabon", "afrique centrale", "bantou"),
    "maghrebin": ("maghrébin", "maghrebin", "maroc", "algérie", "alger", "tunisie", "égypte", "egypte", "caire", "désert", "desert", "touareg", "arabe", "tariq", "nadia", "karim"),
    "britannique": ("anglais", "anglaise", "britannique", "londres", "lord", "lady", "oxford", "gentleman", "gouvernante"),
    "ecossais": ("écossais", "ecossais", "highland", "glasgow", "edimbourg"),
    "irlandais": ("irlandais", "dublin", "celtique"),
    "italien": ("italien", "italienne", "sicilien", "mafia", "parrain", "tiléen", "tileen", "venise", "rome", "marco", "giovanni", "elena"),
    "espagnol": ("espagnol", "espagnole", "latino", "latina", "mexicain", "hispanique", "carlos", "mateo", "carmen", "sofia"),
    "allemand": ("allemand", "allemande", "berlin", "vienne", "nuln", "altdorf", "impérial", "hans", "klaus", "greta"),
    "slave": ("russe", "slave", "kislev", "moscou", "pétersbourg", "ukrainien", "polonais", "vlad", "boris", "svetlana", "katia", "ivan"),
    "nordique": ("nordique", "viking", "norvégien", "suédois", "bjorn", "freya", "astrid", "ragnar"),
    "francais_aristocrate": ("distingué", "distingue", "distinguée", "noble", "aristocrate", "duchesse", "comte", "comtesse", "marquis", "prince", "princesse", "altier", "raffiné", "raffine", "académicien", "haut-elfe"),
    "francais_rural": ("paysan", "fermier", "village", "rural", "bourru", "brut", "rustre", "bûcheron", "meunier", "breton", "pêcheur"),
    "francais_parisien": ("parisien", "parisienne", "rue", "gouailleur", "bas-fonds", "voleur", "punk", "ratier"),
    "francais_marseillais": ("marseillais", "sud", "provençal", "ensoleillé"),
}


_WOMAN_WORDS = (
    "femme", "féminine", "féminin", "female", "reine", "dame", "lady", "fille", "mère", "sœur", "soeur", "prêtresse", "pretresse",
    "sorcière", "sorciere", "voleuse", "espionne", "herboriste", "marchande", "duchesse", "comtesse", "baronne", "princesse",
    "abbesse", "naine", "gobeline", "géante", "halfeline", "tieffeline", "guerrière", "guerriere", "paladine", "servante",
    "serveuse", "fermière", "paysanne", "tenancière", "gladiatrice", "sirène", "ondine", "chasseresse", "journaliste",
    "fixeuse", "hackeuse", "chanteuse", "cantatrice", "gouvernante", "héritière", "heritiere", "grand-mère", "adolescente",
    "cheffe", "patronne", "enquêtrice", "enquetrice", "forgeronne", "haute-elfe",
    "lyra", "lyana", "vespera", "morwen", "naomi", "natasha", "sossa", "néréa", "sélène", "elara",
)
_MAN_WORDS = (
    "homme", "masculine", "masculin", "male", "roi", "seigneur", "comte", "duc", "baron", "prince", "père", "fils", "frère",
    "nain", "forgeron", "garde", "gardien", "aubergiste", "tenancier", "bourgmestre", "maire", "vieux", "vieillard", "guerrier",
    "capitaine", "gobelin", "orque", "orc", "bandit", "brigand", "prêtre", "pretre", "moine", "chevalier", "barbare",
    "détective", "detective", "inspecteur", "shérif", "sherif", "commissaire", "professeur", "parrain", "yakuza", "voleur",
    "marchand", "sorcier", "paysan", "fermier", "skaven", "troll", "ogre", "géant", "bram", "torin", "thorin", "vex", "malcor",
    "inquisiteur", "hollas", "vance", "kale", "snargle", "uriah", "faroch", "vrik", "silas",
)
_FILLER_WORDS = {"dans", "avec", "pour", "sans", "sous", "mais", "plus", "très", "tout", "tous", "comme", "voix", "leur", "leurs",
                 "elle", "être", "cette", "français", "française"}


@lru_cache(maxsize=4096)
def _word_re(word: str) -> re.Pattern[str]:
    """Le mot entier, au pluriel ou au féminin. Un mot long accepte ses dérivés (« village », « villageois »)."""
    word = word.strip()
    return re.compile(rf"(?<!\w){re.escape(word)}" + (r"\w*" if len(word) >= 7 else r"(?:e?s|e)?(?!\w)"))


def _has(word: str, low: str) -> bool:
    """« roi » n'est pas dans « froid », ni « lin » dans « gobelin »."""
    return bool(word.strip()) and bool(_word_re(word).search(low))


def _first_word(words: tuple[str, ...], low: str) -> int:
    found = re.search(rf"(?<!\w)(?:{'|'.join(map(re.escape, words))})s?(?!\w)", low)
    return found.start() if found else len(low) + 1


def wanted_gender(hint: str) -> str:
    """« F », « M » ou vide. Un genre écrit en toutes lettres décide, sinon le premier indice : nom et rôle passent avant le reste."""
    low = (hint or "").lower()
    woman = bool(re.search(r"(?<!\w)(?:femmes?|f[ée]minine?|female)(?!\w)", low))
    man = bool(re.search(r"(?<!\w)(?:hommes?|masculine?|male)(?!\w)", low))
    if woman != man:
        return "F" if woman else "M"
    f_at, m_at = _first_word(_WOMAN_WORDS, low), _first_word(_MAN_WORDS, low)
    if min(f_at, m_at) > len(low):
        return ""
    return "F" if f_at <= m_at else "M"


def detect_universe_slug(genre_or_hint: str) -> str:
    low = (genre_or_hint or "").lower()
    for slug, kws in _UNIVERSE_KEYWORDS.items():
        if any(_has(k, low) for k in kws):
            return slug
    return ""


class VoiceBankManager:
    """Charge la Banque de Voix FR verrouillées (200+ archétypes physiques en `.npz` + SQLite)."""

    def __init__(self, bank_dir: Path = VOICE_BANK_DIR) -> None:
        self.bank_dir = bank_dir
        self.bank_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.bank_dir / "bank.json"
        self._entries: dict[str, dict[str, Any]] = {}
        self._catalog: dict[str, dict[str, Any]] = {}
        self._npz_cache: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        """Recharge le catalogue des 200 voix, `bank.json` et tout `.wav`/`.npz` présent dans `data/voice_bank/`."""
        entries: dict[str, dict[str, Any]] = {}
        catalog: dict[str, dict[str, Any]] = {}
        preset_map = {p["id"]: p for p in ALL_VOICE_PRESETS}

        saved_entries: dict[str, dict[str, Any]] = {}
        if self.index_path.exists():
            try:
                raw = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    saved_entries = raw
                elif isinstance(raw, list):
                    saved_entries = {e["id"]: e for e in raw if isinstance(e, dict) and e.get("id")}
            except Exception as exc:
                logger.warning("Erreur lecture bank.json: %s", exc)

        # 1. Peupler tout le catalogue des 200 voix (qu'elles soient déjà verrouillées ou en attente)
        for preset in ALL_VOICE_PRESETS:
            vid = preset["id"]
            saved = saved_entries.get(vid, {})
            wav_p = self.bank_dir / f"{vid}.wav"
            npz_p = self.bank_dir / f"{vid}.npz"
            merged = {
                "id": vid,
                "label": saved.get("label") or preset["label"],
                "gender": saved.get("gender") or preset["gender"],
                "age_group": saved.get("age_group") or preset.get("age_group", "adulte"),
                "age_years": int(saved.get("age_years") or preset.get("age_years", 35)),
                "universes": saved.get("universes") or preset.get("universes", ["universel"]),
                "species": saved.get("species") or preset.get("species", "humain"),
                "accent": saved.get("accent") or preset.get("accent", "francais_neutre"),
                "timbre": saved.get("timbre") or preset.get("timbre", ""),
                "physical_archetype": saved.get("physical_archetype") or preset.get("physical_archetype", ""),
                "archetype": saved.get("archetype") or preset.get("archetype", ""),
                "tags": saved.get("tags") or preset.get("tags", []),
                "default_fx": saved.get("default_fx") or preset.get("default_fx", "none"),
                "f0_range": preset.get("f0_range", [80, 160]),
                "f0_measured": float(saved.get("f0_measured", 0.0)),
                "whisper_score": float(saved.get("whisper_score", 0.0)),
                "instruct": preset.get("instruct", ""),
                "ref_text": saved.get("ref_text") or preset.get("ref_text", ""),
                "wav_path": str(wav_p) if wav_p.exists() else "",
                "npz_path": str(npz_p) if npz_p.exists() else "",
                "locked": npz_p.exists(),
                "custom": False,
            }
            catalog[vid] = merged
            if wav_p.exists() or npz_p.exists():
                entries[vid] = merged

        # 2. Ajouter les voix personnalisées (non présentes dans les 200 presets)
        custom_ids = set(saved_entries.keys()) | {p.stem for p in self.bank_dir.glob("*.wav")} | {p.stem for p in self.bank_dir.glob("*.npz")}
        for vid in sorted(custom_ids):
            if vid in preset_map or vid.startswith("_tmp_"):
                continue
            wav_p = self.bank_dir / f"{vid}.wav"
            npz_p = self.bank_dir / f"{vid}.npz"
            if not wav_p.exists() and not npz_p.exists():
                continue
            saved = saved_entries.get(vid, {})
            merged = {
                "id": vid,
                "label": saved.get("label") or f"Voix perso — {vid}",
                "gender": saved.get("gender") or "M",
                "age_group": saved.get("age_group") or "adulte",
                "age_years": int(saved.get("age_years") or 35),
                "universes": saved.get("universes") or ["universel"],
                "species": saved.get("species") or "humain",
                "accent": saved.get("accent") or "francais_neutre",
                "timbre": saved.get("timbre") or "personnalisé",
                "physical_archetype": saved.get("physical_archetype") or "Échantillon vocal importé par l'utilisateur.",
                "archetype": saved.get("archetype") or "Voix personnalisée",
                "tags": saved.get("tags") or [],
                "default_fx": saved.get("default_fx") or "none",
                "f0_range": [80, 280],
                "f0_measured": float(saved.get("f0_measured", 0.0)),
                "whisper_score": float(saved.get("whisper_score", 0.0)),
                "instruct": "",
                "ref_text": saved.get("ref_text") or "",
                "wav_path": str(wav_p) if wav_p.exists() else "",
                "npz_path": str(npz_p) if npz_p.exists() else "",
                "locked": npz_p.exists(),
                "custom": True,
            }
            catalog[vid] = merged
            entries[vid] = merged

        # Remplacées d'un coup : une réplique lue pendant le rechargement trouve toujours sa voix.
        self._entries, self._catalog, self._npz_cache = entries, catalog, {}

    def sync_to_database(self, db: Any) -> int:
        """Synchronise l'ensemble du catalogue (200+ voix & archétypes physiques) dans la table SQLite `voice_catalog`."""
        return db.upsert_voice_profiles(self.list_catalog())

    def save_index(self) -> None:
        serializable = {}
        for vid, e in self._entries.items():
            serializable[vid] = {
                "id": vid,
                "label": e.get("label", vid),
                "gender": e.get("gender", "M"),
                "age_group": e.get("age_group", "adulte"),
                "age_years": e.get("age_years", 35),
                "universes": e.get("universes", ["universel"]),
                "species": e.get("species", "humain"),
                "accent": e.get("accent", "francais_neutre"),
                "timbre": e.get("timbre", ""),
                "physical_archetype": e.get("physical_archetype", ""),
                "archetype": e.get("archetype", ""),
                "tags": e.get("tags", []),
                "default_fx": e.get("default_fx", "none"),
                "f0_measured": e.get("f0_measured", 0.0),
                "whisper_score": e.get("whisper_score", 0.0),
                "ref_text": e.get("ref_text", ""),
            }
        self.index_path.write_text(json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8")

    def has_ready_bank(self) -> bool:
        return any(e.get("locked") for e in self._entries.values())

    def narrator_voice(self) -> str:
        """La voix du narrateur choisie pour la table, ou vide si elle n'est pas installée."""
        return NARRATOR_VOICE if self._entries.get(NARRATOR_VOICE, {}).get("locked") else ""

    def table_narrator(self, saved: dict[str, Any]) -> dict[str, Any]:
        """La voix du narrateur d'une partie : celle de la table, sauf si quelqu'un en a choisi une à l'écran."""
        voice = self.narrator_voice()
        if not voice or saved.get("chosen"):
            return saved
        return {**saved, "speaker": voice, "fx": self._entries[voice].get("default_fx") or "titan"}

    def list_catalog(self) -> list[dict[str, Any]]:
        """Retourne les 200+ voix du catalogue complet (verrouillées ou non)."""
        order = {p["id"]: i for i, p in enumerate(ALL_VOICE_PRESETS)}
        items = list(self._catalog.values())
        items.sort(key=lambda e: (order.get(e["id"], 9999), e["id"]))
        return items

    def list_voices(self) -> list[dict[str, Any]]:
        """Retourne les voix disponibles sur disque (.wav/.npz prêtes à parler)."""
        order = {p["id"]: i for i, p in enumerate(ALL_VOICE_PRESETS)}
        items = list(self._entries.values())
        items.sort(key=lambda e: (order.get(e["id"], 9999), e["id"]))
        return items

    def resolve_voice_id(self, speaker_or_id: str, hint: str = "", universe: str = "") -> str:
        """Convertit un ID de voix banque, un ancien preset CustomVoice (`Ryan`, `Uncle_Fu`...), ou un indice textuel."""
        if not self._entries:
            return ""
        if speaker_or_id in self._entries:
            return speaker_or_id
        mapped = LEGACY_SPEAKER_MAP.get(speaker_or_id, "")
        if mapped and mapped in self._entries:
            return mapped
        if hint:
            picked = self.pick_voice_for_hint(hint, universe=universe)
            if picked:
                return picked
        if "narrateur_cinema" in self._entries:
            return "narrateur_cinema"
        return next(iter(self._entries.keys()))

    def get(self, voice_id: str) -> dict[str, Any] | None:
        vid = self.resolve_voice_id(voice_id)
        return self._entries.get(vid)

    def pick_voice_for_hint(
        self,
        hint: str,
        exclude_ids: set[str] | None = None,
        universe: str = "",
        locked_only: bool = True,
    ) -> str:
        """Choisit à la volée la voix la plus fidèle (univers, espèce, accent, genre, âge, archétype physique)."""
        pool = [e for e in self._entries.values() if (e.get("locked") or not locked_only)]
        if not pool:
            pool = list(self._entries.values())
        if not pool:
            return ""

        excl = exclude_ids or set()
        available = [e for e in pool if e["id"] not in excl]
        if available:
            pool = available
        low = (hint or "").lower()
        uni = (universe or "").lower().strip() or detect_universe_slug(low)

        gender = wanted_gender(low)

        # Détecter espèce, accent et tranche d'âge
        want_species = {sp for sp, kws in _SPECIES_KEYWORDS.items() if any(_has(k, low) for k in kws)}
        want_accents = {ac for ac, kws in _ACCENT_KEYWORDS.items() if any(_has(k, low) for k in kws)}
        want_age = ""
        if any(_has(w, low) for w in ("enfant", "gamin", "ado", "jeune", "apprenti", "écuyer", "servante")):
            want_age = "jeune"
        elif any(_has(w, low) for w in ("vieux", "vieille", "âgé", "ancien", "vieillard", "grand-mère", "doyen")):
            want_age = "age"

        want_narrator = any(_has(w, low) for w in ("narrateur", "narratrice", "maître du jeu", "maitre du jeu", "mj"))
        raw_tokens = set(re.findall(r"\w{4,}", low)) - _FILLER_WORDS

        best_id = ""
        best_score = -9999.0
        for entry in pool:
            vid = entry["id"]
            score = 0.0

            is_narr = vid.startswith("narr")
            if is_narr and not want_narrator:
                score -= 40.0
            elif is_narr and want_narrator:
                score += 25.0

            # 1. Univers (Cyberpunk, Cthulhu, Warhammer, Fantasy, Médiéval...)
            ent_unis = entry.get("universes") or []
            if uni:
                if uni in ent_unis:
                    score += 14.0
                elif "universel" in ent_unis:
                    score += 4.0
                else:
                    score -= 6.0

            # 2. Espèce (nain -> brut, elfe -> distingué, orque, gobelin, skaven, androïde...)
            ent_sp = entry.get("species", "humain")
            if want_species:
                if ent_sp in want_species:
                    score += 28.0
                elif ent_sp != "humain":
                    score -= 14.0
            elif ent_sp != "humain":
                # Ne pas donner une voix de monstre, d'elfe ou d'IA à un PNJ humain normal !
                score -= 18.0

            # 3. Accent / origine culturelle (japonais, chinois, américain, africain, maghrébin, britannique, slave...)
            ent_acc = entry.get("accent", "francais_neutre")
            if want_accents:
                if ent_acc in want_accents:
                    score += 26.0
                elif any(a.startswith("africain") for a in want_accents) and ent_acc.startswith("africain"):
                    score += 20.0
                elif any(a in ("japonais", "chinois", "coreen") for a in want_accents) and ent_acc in ("japonais", "chinois", "coreen"):
                    score += 14.0
            else:
                # Sans indice d'accent précis, léger bonus cosmopolite sur Cthulhu/Cyberpunk, neutre ailleurs
                if uni in ("cthulhu", "cyberpunk") and ent_acc != "guttural_brut":
                    score += 2.0
                elif ent_acc in ("francais_neutre", "francais_rural", "francais_aristocrate", "francais_parisien"):
                    score += 3.0
                elif not ent_acc.startswith("francais"):
                    score -= 8.0  # pas d'accent étranger sans raison

            # 4. Genre
            if gender:
                score += 18.0 if entry.get("gender") == gender else -60.0

            # 5. Âge
            if want_age and entry.get("age_group") == want_age:
                score += 10.0

            # 6. Tags & Archétype physique / timbre
            for tag in entry.get("tags") or []:
                if _has(tag or "", low):
                    score += 11.0
            phys_blob = f"{entry.get('physical_archetype', '')} {entry.get('timbre', '')} {entry.get('label', '')}".lower()
            overlap = len(raw_tokens & set(re.findall(r"\w{4,}", phys_blob)))
            score += min(18.0, overlap * 3.5)

            if score > best_score:
                best_score = score
                best_id = vid

        return best_id or pool[0]["id"]

    def load_voice_clone_prompt(self, voice_id: str, device: str = "cuda", dtype: Any = None) -> tuple[dict[str, Any] | None, str]:
        """Charge depuis la RAM (ou le `.npz` disque) le `voice_clone_prompt` prêt pour FasterQwen3TTS."""
        import torch

        entry = self.get(voice_id)
        if not entry:
            return None, ""
        vid = entry["id"]
        npz_path_str = entry.get("npz_path", "")
        if not npz_path_str or not Path(npz_path_str).exists():
            return None, entry.get("ref_text", "")

        if vid not in self._npz_cache:
            arrs = np.load(npz_path_str, allow_pickle=False)
            ref_code_np = arrs["ref_code"].astype(np.int64)
            ref_spk_np = arrs["ref_spk_embedding"].astype(np.float32)
            ref_text = str(arrs["ref_text"].item()) if "ref_text" in arrs else entry.get("ref_text", "")
            self._npz_cache[vid] = {
                "ref_code_np": ref_code_np,
                "ref_spk_np": ref_spk_np,
                "ref_text": ref_text,
            }

        cached = self._npz_cache[vid]
        dev = torch.device(device if (device.startswith("cuda") and torch.cuda.is_available()) else "cpu")
        ref_code_t = torch.from_numpy(cached["ref_code_np"]).to(device=dev, dtype=torch.long)
        spk_dtype = dtype if dtype is not None else torch.float32
        ref_spk_t = torch.from_numpy(cached["ref_spk_np"]).to(device=dev, dtype=spk_dtype)

        vcp = {
            "ref_code": [ref_code_t],
            "ref_spk_embedding": [ref_spk_t],
            "x_vector_only_mode": [False],
            "icl_mode": [True],
        }
        return vcp, cached["ref_text"]

    def save_extracted_prompt(
        self,
        voice_id: str,
        ref_code: Any,
        ref_spk_embedding: Any,
        ref_text: str,
    ) -> Path:
        """Sauvegarde les tenseurs extraits dans `data/voice_bank/<voice_id>.npz` (sans pickle)."""
        code_np = ref_code.detach().cpu().numpy().astype(np.int32)
        spk_np = ref_spk_embedding.detach().cpu().float().numpy().astype(np.float32)
        out_npz = self.bank_dir / f"{voice_id}.npz"
        np.savez_compressed(
            str(out_npz),
            ref_code=code_np,
            ref_spk_embedding=spk_np,
            ref_text=np.array(ref_text),
        )
        if voice_id in self._entries:
            self._entries[voice_id]["npz_path"] = str(out_npz)
            self._entries[voice_id]["locked"] = True
            self._entries[voice_id]["ref_text"] = ref_text
        self._npz_cache.pop(voice_id, None)
        return out_npz


voice_bank = VoiceBankManager()
