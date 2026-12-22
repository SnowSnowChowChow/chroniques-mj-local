# Parties de 100 tours

## V3.5 · 100 tours libres avec le vrai modèle (22 décembre 2026)

[partie_libre_100.py](../tests/partie_libre_100.py) joue 50 tours de *Val-d'Ombre* et 50 tours de *La Flèche Aveugle au Ciel*. Qwen joue le MJ et aussi le joueur. Le script ne valide aucune étape, ne donne aucun indice et ne lance aucun combat. Il glisse 20 phrases pièges à des tours fixes. La voix est coupée.

Trois passages ont été faits, avec des corrections entre chacun. Le premier a été arrêté après 78 tours.

| Mesure | 1er passage (78 tours) | 3e passage (100 tours) |
|---|---|---|
| Erreurs du serveur | 0 | 0 |
| Fausse fin d'histoire | 0 | 0 |
| Pistolet laser, 5 000 pièces, clé magique, téléportation | Acceptés dans le récit | Refusés |
| Lieux différents atteints (Val-d'Ombre / Flèche) | 1 / 1 | 4 / 5 |
| Menace principale de Val-d'Ombre remplie | Tour 16 | Tour 46 |
| Longueur médiane d'une réponse | 213 mots | 138 mots |
| Durée médiane d'un tour, sans voix | 12 à 13 s | 10 à 11 s |
| Données internes dites au joueur | 3 tours, puis d'autres défauts de balises | 1 phrase, corrigée ensuite |

Limites :
- Les dernières corrections (repos, résumé court, or, potion bue en texte libre, phrases internes) ont été faites après le 3e passage. Elles sont couvertes par les tests automatiques et par 10 tours de contrôle avec le vrai modèle, pas par 100 nouveaux tours.
- Aucune des parties n'est allée jusqu'à la fin de son scénario.
- Le joueur est simulé : il ne remplace pas de vraies personnes à table.
- Le délai avant la première voix n'a pas été remesuré.

Pour rejouer, depuis la racine, avec environ 20 minutes et la carte graphique libre :

```powershell
$data = "$env:TEMP\chroniques-partie"
New-Item -ItemType Directory -Force "$data\scenarios"
Copy-Item data\scenarios\la_fleche_aveugle_au_ciel.json "$data\scenarios\"
$env:PYTHONPATH = "."; $env:CHRONIQUES_DATA_DIR = $data
Remove-Item Env:MJ_LLM_BACKEND, Env:OLLAMA_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -X utf8 tests\partie_libre_100.py 50
```

---

# V3.2 · Reprendre le travail sur les PNJ

**Point de reprise.** Le prochain test doit comparer le déroulé raconté aux changements réellement enregistrés. Commencer par le tour 100 ci-dessous. Le MJ raconte la destruction de l’autel, mais ne valide pas la résolution. Un bouton de confirmation est désormais disponible sur la table PC.

## Jouer

Relancer le serveur avec `launch.bat`. Dans **PNJ**, cliquer sur **Parler** à côté d’un personnage présent, écrire sa réplique et envoyer. On peut aussi écrire `Bram, que sais-tu de la clé ?` si le prénom est unique dans la pièce. Pour une action comme un vol, une persuasion avec jet ou un échange d’objet, utiliser la narration normale. Le dialogue direct coûte une minute et ne donne aucun droit de mutation au modèle.

Le moteur et les dialogues utilisent le même Qwen4-35B-A3B UD-IQ2_XS. Aucun modèle supplémentaire, aucune boucle de calcul par PNJ inactif. La [mémoire de dialogue](../backend/npc_dialogue.py) est persistée dans SQLite, par campagne et par PNJ. Elle retient le premier échange, les quatre plus récents et jusqu’à quatre autres retrouvés par le vocabulaire. Le contexte contient aussi la fiche, le lieu, le nom et l’espèce visible de l’interlocuteur. Les secrets non révélés, la chronique et les notes globales du MJ en sont exclus. Les dialogues sont visibles des joueurs à la table.

Les répliques de groupe restent gérées par le MJ avec sa connaissance globale. Les PNJ ne s’échangent pas encore de renseignements et les anciens dialogues ne sont pas reconstruits. Un souvenir rapporté peut être erroné. Le filtrage de décisions imposées et de changements d’inventaire est heuristique, avec un risque de rejeter une action légitime. Les phrases sont contrôlées avant envoi vocal, ce qui peut augmenter la latence. La latence audio n’a pas été remesurée.

## Parcours réel avec entrées guidées

Le 21 décembre 2026, [simulation_100.py](../tests/simulation_100.py) a exécuté 100 tours avec le modèle local sur le pack existant de *The Sky-Blind Spire* de Michael Prescott. Huit lieux visités, cinq PNJ, 85 dialogues directs et 15 tours MJ dont trois attaques dans deux combats de test. Synthèse vocale coupée. Serveur du modèle relancé et base rouverte à mi-parcours. Les déplacements, les combats de test, la découverte des indices restants et la validation des étapes étaient pilotés par le script. Les huit étapes résolues ne prouvent donc pas que le MJ termine le module seul.

| Tours | Observation |
|---|---|
| 1, 18, 21 | Vrik restitue Loutre-57. Néréa ignore le mot de passe. |
| 39, 55 | Le Mentor retrouve la plume violette après redémarrage. |
| 60, 61, 94 | Faroch se souvient d’Opale-84. Sossa, présente au même endroit, ne révèle pas ce code. |
| 96 à 98 | Échec d’investigation, puis découverte des plans et déverrouillage du sommet par le MJ. Examiner l’autel ne résout plus automatiquement la fin. |
| 99 et 100 | Le joueur demande les risques puis choisit la destruction de l’autel. La narration suit le choix. Le script a confirmé la résolution finale. |

Traces locales hors Git dans `data/spire100-f5xyqn8n/tours.jsonl` et `data/smoke32.log`. Un second essai sur une copie a confirmé la séparation des codes des quatre PNJ. Les réponses peuvent être répétitives. Le filtre de répétition exacte a été ajouté après cet essai.

## Écarts avec la source et contrôles après simulation

- Le PDF source local comporte une page dense. Le pack résume la tour en neuf lieux. Il omet des salles numérotées indispensables pour faire croître l’étincelle. Le chemin du vœu reste à modéliser, y compris le seuil de 1d3 vœux avant la mort du lac. Le parcours a testé le choix de destruction.
- La malédiction progressait au camp par stagnation. Pour les nouvelles instances de ce pack, la durée est désormais calculée sur les minutes cumulées dans la tour. Contrôle séparé à 0, 59 et 60 minutes avec reprise. La dissipation deux jours après la sortie reste à traiter. Les campagnes existantes gardent leurs anciennes horloges.
- Si une résolution racontée manque, utiliser **Scénario → Confirmer la résolution** sur l’étape active, hors combat. Contrôles API effectués sur une base temporaire, dont double validation refusée et persistance après reprise. Cette commande ne termine pas automatiquement toutes les quêtes. Les droits MJ côté serveur restent à renforcer avant partage sur Internet.
- Les derniers ajustements ont eu des tests ciblés. Les 100 tours complets n’ont pas été rejoués après ces ajustements. L’interface et le micro restent à vérifier en partie.

## Relancer les contrôles

Depuis la racine en PowerShell, avec le pack, les modèles et les ressources locales restaurés, utiliser de préférence une copie des données comme indiqué dans [VALIDATION_50.md](VALIDATION_50.md). Le script de simulation crée sa propre base dans le dossier de données et utilise le port local 18097.

```powershell
$env:PYTHONPATH = "."
.\.venv\Scripts\python.exe -X utf8 tests/test_perspective.py
.\.venv\Scripts\python.exe -X utf8 tests/test_regression.py
.\.venv\Scripts\python.exe -X utf8 tests/check_spire.py
node --check frontend/app.js
node tests/scene_audio.cjs
.\.venv\Scripts\python.exe -X utf8 tests/simulation_100.py
```

Le test de 100 tours dépend du modèle et peut produire des réponses différentes. Pour la suite, conserver les résultats avant toute validation guidée et ajouter un deuxième parcours sans résolution injectée.
