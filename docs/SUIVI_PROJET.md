# Suivi du Projet — Chroniques (MJ IA Local)

**Dernière mise à jour :** 28 décembre 2026  
**Dépôt GitHub :** https://github.com/SnowSnowChowChow/chroniques-mj-local  
**Machine cible :** NVIDIA RTX 5070 (12 Go VRAM) · AMD Ryzen 7 9800X3D · 32 Go DDR5 RAM

---

## 1. État actuel (V3.5 — Audit complet et parties libres)

### 1er janvier 2027 — Portraits libres, seule l'espèce est imposée

- **La description passe avant la classe** (`backend/hero_art.py`) : taille, carrure, couleur de tout le corps, habit ou objet décrits remplacent la tenue et l'arme du métier. Un homme-rat assassin
  de 2 m, ultra musclé et entièrement rose est peint ainsi. Une simple cicatrice garde la tenue du métier. Rien de tout cela n'entre dans l'histoire.
- **Espèces** : « homme-rat » ajouté partout. Une espèce inventée est traduite pour le peintre (« homme-lézard » essayé).
- **Toujours habillé** : sans tenue décrite, des habits simples sont nommés un à un, sinon un corps d'une seule couleur est peint nu.
- **Limite** : un humain entièrement vert prend des oreilles pointues.

### 28 décembre 2026 (nuit) — Portraits d'après la description du joueur

- **Détail par détail** (`backend/hero_art.py`) : la description de l'onglet de création (500 caractères) est coupée aux virgules, traduite ligne par ligne par le petit modèle de texte du
  peintre, puis remplace les traits, la tenue et l'arme habituels de l'espèce et de la classe. La couleur de peau est répétée, sinon un orc décrit devient humain.
- **Attente** : ouvrir la création prépare le peintre. Il reste prêt 150 s entre deux héros, puis le MJ et la voix reviennent. Environ 20 s par héros (partie du 28 : 22, 19 et 20 s).
- **Limites** : ni nudité ni détail sexuel. Une corne ou une oreille manquante est souvent ignorée.
- **Tests** : ajouter `MJ_UNDERSTAND=0`, `MJ_CAST=0` et `CHRONIQUES_PAINT=0` à `MJ_LLM_BACKEND=off`, sinon 12 tests échouent à tort. `test_api`, `test_story_director` et `test_world_engine` se lancent directement, pas avec `unittest`.

### 28 décembre 2026 (soir) — Qwen 4 et rien d'autre

- **Un seul MJ** : le remplacement silencieux par `qwen3.5:9b` (Ollama) est supprimé, comme le choix du moteur dans les réglages. Seuls les fichiers Qwen 4 de `data/models` sont proposés.
- **Panne expliquée** (`backend/llm_health.py`) : fichier absent, carte graphique pleine (avec les programmes qui l'occupent), mémoire du PC pleine, pilote, fichier abîmé, délai. Un bandeau
  s'affiche sur le PC et les téléphones. Le tour n'est pas joué : aucun dé, aucune attente perdue. Carte presque pleine au démarrage : bandeau jaune, le MJ marche mais au ralenti.
- **Port déjà pris** : le MJ s'installe sur le suivant. Un serveur déjà présent n'est repris que s'il fait tourner exactement le même fichier.
- **Tests** : `MJ_LLM_BACKEND=off` éteint le modèle.
- **Continuer librement** marche depuis un téléphone qui a un héros.
- **Dictée** (`names.vocabulary`) : les 400 caractères de noms propres vont d'abord aux héros, aux présents, au lieu et à ses voisins. Aucun nom n'est coupé.
- **Comprendre avant de jouer** (`backend/understand.py`) : le modèle traduit la phrase du joueur en action claire, puis le jeu lance les dés. Environ 2 s de plus. Réglages, « Lecture des actions des joueurs ».

### 28 décembre 2026 — Remarques de la deuxième partie

- **Pas son tour** : un geste de combat hors de son tour est refusé avant le récit (`world_engine.waits_for`). Rien n'est raconté ni compté. Parler, se rendre ou demander une trêve reste permis.
- **Ripostes** (`blows.untold`) : un coup adverse oublié par le récit est ajouté en une phrase.
- **Marchander** (`attempts._haggle`) : réclamer plus, moins cher ou une avance se joue en Persuasion, même en parlant directement à quelqu'un. Le prix convenu est retenu
  (`director_meta.deals`) et l'avance passe vraiment d'une bourse à l'autre, une seule fois.
- **Pièces à part** (`backend/rooms.py`) : « allons voir ta chambre », « on s'isole avec X » ouvrent une pièce en cours de partie. Seuls ceux qui y sont voient la suite. En sortant,
  chacun retrouve sa place ; sortir met aussi fin à la bagarre si la fuite réussit. Les indices du lieu d'origine restent accessibles.
- **Façons de parler** (`backend/manner.py`) : phrases simples pour tous, et une manière propre à chaque métier. « Parle : … » dans `personality` la remplace.
- **Indices** : un indice gardé par un jet n'est plus donné au MJ avant la réussite. Une fouille réussie montre ce que le scénario a prévu dans la pièce, pas une invention.
- **Argent, portes et objets** (`backend/props.py`) : chaque phrase est relue avant la voix. Une somme fausse est corrigée, des pièces remises dans le récit changent vraiment de bourse,
  une porte fermée ne claque pas deux fois, et personne ne prend sans jet ce qu'un héros porte. Ce qui est trouvé entre dans l'inventaire. Les verbes et objets reconnus sont une liste.
- **Mort précoce** : tuer l'adversaire final avant d'avoir ouvert le dénouement ne termine plus la partie.
- **Résumé** : il reçoit les bourses et les prix réels, et ne note un accord que si un héros l'a donné.
- **Bouton Remarque** : présent d'office à chaque partie, même après un redémarrage. On peut l'enlever.

### 27 décembre 2026 (soir) — Mémoire mot à mot, réflexion par défaut, lecture deux fois plus rapide

- **Mémoire** (`backend/recall.py`) : le MJ et les personnages retrouvent les vraies répliques d'avant, pas seulement ce que le modèle avait noté en base. Un personnage ne reçoit
  que les échanges auxquels il a répondu. Le MJ relit aussi au moins 16 répliques après un déplacement. Souvenirs justes à l'examen : 1 sur 9 avant, 25 sur 28 après.
- **Réflexion** : `llm_think_tokens` vaut 150 par défaut. 300 et une relecture du brouillon ont été essayés : pas plus justes, et plus lents.
- **Vitesse** : llama-server lit par paquets de 2048 (`-b`, `-ub`), deux fois plus vite, sans VRAM en plus. Plafond voulu par les joueurs : premier son sous 15 s, tours lents compris.
- **2 ou 4 bits** : Réglages, « Modèle GGUF », indique les bits. Le 4 bits (UD-IQ4_XS, 19 Go) tient avec la voix sur 12 Go de VRAM mais remplit les 32 Go de RAM. Le 2 bits reste le défaut.
- **Mesurer** : `--voix` dans `tools/examen.py` et `tools/partie.py` donne le délai du premier son ; `--reglage nom=valeur` essaie un réglage.

### 27 décembre 2026 — Liberté d'agir, contrôle du récit et fin de partie

- **Verdict du jeu** (`backend/attempts.py`) : avant le récit, le jeu lit l'action et répond « impossible, parce que… », « réussi » ou « aux dés ». Vol, fouille,
  serrure, escalade, eau, discrétion, mensonge, charme et persuasion sont toujours joués aux dés par le moteur. Ce qui est volé, ouvert, cassé ou brûlé le reste
  (`director_meta` : `scars`, `opened`, `fires`, `ruined`). « Pas prévu dans le scénario » n'est jamais une raison de refuser.
- **Cibles** (`combat_intent.py`) : « la tavernière » désigne l'aubergiste, « le mec devant moi » la seule personne possible. Si plusieurs conviennent, le jeu demande
  « Qui visez-vous ? » sans coûter de tour. Un absent donne un refus raconté, pas une erreur.
- **Contrôle avant affichage** (`control.py`) : une phrase contraire au résultat, ou un mort qui agit, n'est pas publiée. Le MJ reprend une seule fois.
- **Mémoire des témoins** (`witness.py`) : le MJ reçoit la liste de ce que chaque présent ignore ; une parole qui le révèle est reprise.
- **Pistes** (`story_director.lead`) : un indice dont la source est morte ou le lieu ravagé se trouve ailleurs. Des joueurs perdus reçoivent des pistes, jamais un ordre.
- **Fin de partie** (`ending.py`) : quête réussie, perdue, abandonnée ou groupe mort, puis épilogue et bilan (PC, téléphones, télé). « Continuer librement » rouvre la partie.
  La première défaite se paie, la seconde tue.
- **Sévérité** (Réglages, `severity`) : douce, normale ou dure. Elle règle la rancune, l'arrivée des gardes, le feu et la mort du groupe.
- **Mesurer** : `tools/examen.py` repose des phrases réelles au vrai modèle et les note ; `tools/partie.py` joue une partie d'essai par paquets. Leurs données restent dans `data/`.

### 27 décembre 2026 — Réflexion cachée, longueur selon la scène, coups et menaces

- **Réflexion** : réglage `llm_think_tokens` (PC, Réglages). 0 = aucune, 150 = courte (par défaut), 300 = moyenne. Elle précède chaque récit et chaque dialogue, trois fois plus courte quand le résultat est déjà tranché. Jamais affichée, enregistrée ni lue (`llama_service`, `brevity.formatted`).
- **Mesures** (20 phrases réelles, carte partagée avec d'autres programmes) : premier mot en 5,5 s sans réflexion, 9,6 s avec 150, 11,3 à 14,4 s avec 300. Les erreurs ne baissent pas nettement ; les actes risqués passent plus souvent par les dés. À remesurer sur une partie entière.
- **Longueur** (`backend/brevity.py`) : le jeu impose la taille quand il connaît la situation (combat, arrivée, fouille). Sinon le MJ annonce `[FORMAT: …]` parmi expéditif, dialogue, normal, grande scène, et le jeu coupe au-delà.
- **Tics** : phrase d'ouverture qui répète l'action retirée, mesures creuses (« de deux centimètres ») effacées, groupes de mots récents interdits.
- **Coups et menaces** : tout le monde peut être frappé, alliés compris (liste « Frapper un allié »). Une menace se joue aux dés, puis la cible cède, riposte, fuit, appelle ou refuse selon son caractère (`consequences.answer`).
- **Gardes** : personne ne prévient la ville depuis un lieu de danger 2 ou plus.
- **Passages** : le plus dangereux est signalé une fois, le raccourci reste permis.
- **Portes** (`party.shut`) : si le récit laisse la porte fermée, le groupe n'entre pas. Si le jeu a déjà ouvert le chemin, la phrase qui le ferme est retirée.
- **Actes refusés à tort** : un feu mis prend, la torche d'un compagnon s'allume, une réponse vide est redemandée.

### 27 décembre 2026 — Créer son héros, magie D&D et un héros par joueur

Détail et écarts avec les règles officielles : `docs/REGLES_DND.md`.

- **Départ** : aucune partie n'impose plus de héros. Création en trois étapes, ou héros tout prêt d'un bouton (`backend/ready_heroes.py`, `frontend/heroes.js`).
- **Un joueur, un héros** : `db.list_players(cid)` ne rend que le groupe en jeu, `everyone=True` rend aussi les héros sans joueur (`idle_players` dans l'état de partie). Le PC les joue ou les retire.
- **Absents** : après 45 secondes sans le téléphone, le combat avance sans attendre (`engine.skip_away`).
- **Règles** (`backend/srd.py`, SRD 5.2.1) : 8 classes, 10 espèces, une trentaine de sorts, emplacements, repos, niveaux 1 à 5. `backend/spellcraft.py` applique les sorts, dits à voix haute ou par bouton (`action_type="cast"`).
- **Commencer** : `POST /start` marque la partie lancée et prévient l'atelier de portraits.
- **Essais** : `tests/test_magie.py`. Les autres essais demandent deux héros avec `heroes=True` ou `tests/starters.py`.

### 27 décembre 2026 — Portrait des héros et « Création de l'univers en cours »

- **À la création** (`backend/hero_art.py`) : chaque nouveau héros est peint en local d'après son espèce, sa classe, son équipement et sa description, dès que sa fiche est validée. La carte ne contient pas le peintre et le MJ à la fois : `llama_service.ensure_running` attend la fin des portraits, puis charge le MJ.
- **MJ déjà chargé** : avant le premier tour, il se retire, puis revient. En cours de partie, rien ne s'interrompt : le PC propose « Peindre maintenant », sinon le portrait est peint au prochain lancement.
- **Secours** : une peinture ratée ou trop longue ne bloque jamais la partie. Le héros prend le visage peint de son espèce (« Passe-partout héros elfe »).
- **Écran de chargement** (`frontend/studio.js`, `GET /api/studio`) : même bloc sur la télé, les téléphones et le PC, avec les portraits qui apparaissent un à un. Un joueur qui remplit sa fiche n'est pas interrompu.
- **État de partie** : chaque héros porte `image` (visage rond), `portrait`, `cutout` et `art` (`pret` ou `attente`). Les fichiers sont rangés à l'identifiant du héros, dans `data/tele`, hors du dépôt.
- **Attente mesurée** (RTX 5070, trois héros validés en même temps) : 70 s de peinture, puis 10 s pour charger Qwen. Une image ratée (tête absente, fond non uni, cadre blanc) est refaite une fois.
- **Peinture d'avance** : `python -m backend.hero_art --presets`, hors partie. `CHRONIQUES_PAINT=0` coupe l'atelier ; il l'est toujours pendant les tests.

### 27 décembre 2026 — Corrections après la première vraie partie

Les 112 actions d'une soirée à six héros ont été relues une par une avec les remarques vocales. Le bilan détaillé dévoile l'intrigue : il reste dans `data/remarques/`, hors du dépôt.

- **Coups** : une attaque dite librement passe toujours par les dés, sur la bonne cible, même si le modèle ne demande qu'un simple jet. Une menace n'est plus un coup. Un héros peut en frapper un autre : c'est sa vraie fiche qui baisse, il tombe inconscient et se relève après trois tours. Aucun ennemi ne porte plus le nom d'un héros.
- **Personnages** : un absent ne répond plus. S'il est dans la pièce voisine et déjà rencontré, il arrive et répond.
- **Trajets** : le lieu nommé est atteint même si le modèle oublie de l'écrire. « Retourner en ville » ramène au lieu sûr le plus proche. Devant plusieurs passages inconnus, le MJ les montre et laisse choisir.
- **Or et objets** : dons, prises et destructions entre héros changent les fiches (`backend/party.py`). Une bourse devient de l'or.
- **Fin** : le dénouement se valide aussi quand le coupable meurt ailleurs que prévu.
- **Écrans** (`backend/visible.py`) : seuls les jets et leurs effets sont affichés, sans indice ni horloge. Les titres restent neutres jusqu'à la découverte : champs `public_role` et `role_reveal` des PNJ, dans les scénarios.
- **Longueur** (`backend/brevity.py`) : une ou deux phrases pour une action simple, davantage pour une arrivée ou un moment fort. Les phrases en trop sont retirées entières.

Vérifications : 233 tests Python (dont `tests/test_table.py`), les deux tests Node, puis 19 phrases de la soirée rejouées avec Qwen. Récit moyen par tour : 35 mots, contre 65 par bloc pendant la partie.

À surveiller : Qwen contredit encore parfois un détail du moteur (un feu qui « ne prend pas », une bourse déjà vide). Les consignes ont été renforcées après l'essai, sans nouvel essai.

### 26 décembre 2026 — Voix du MJ et des PNJ sur la télé

Une télé autorisée reçoit le flux vocal PCM quand son navigateur confirme le déblocage de Web Audio après un appui sur **OK**. Par défaut, la table évite de lire la voix en double. Elle reprend la diffusion des prochains paquets quand la télé quitte la page ou se déconnecte. La musique baisse pendant les répliques. Le bouton **Télé** sur le PC indique la sortie active. Après mise à jour, actualiser la page de la télé et appuyer sur **OK**.

Vérifications effectuées sur 198 tests Python et avec `node tests/tv_voice.cjs` pour la file audio, les interruptions et la baisse du volume musical. La qualité acoustique reste à apprécier sur le téléviseur.

### 26 décembre 2026 — Remarques vocales par joueur

Le PC active la collecte pour la partie ouverte dans **Session de test**. Chaque héros dispose alors du bouton **Remarque**. L’enregistrement est indépendant des commandes vocales du jeu. Le serveur fixe l’heure avec fuseau, le tour de campagne, le héros, le lieu, le round éventuel, la dernière action et les identifiants de messages dès le début de la prise. Une autre action pendant l’enregistrement ne décale donc pas la remarque.

Les fichiers privés restent dans `data/remarques/<session>/`. Pour retrouver le contexte exact, utiliser le JSON associé au WAV et les identifiants de campagne et de messages. [Mode d’emploi](../README.md#remarques-vocales-pendant-une-session-de-test).

### 26 décembre 2026 — Reprise et contrôle à trois héros

Voir le [bilan des neuf remarques et du nouvel essai de 50 tours](AUDIT_26_DECEMBRE.md). Le passage de relais ci-dessous décrit la version antérieure aux corrections.

- Les attaques par bouton et en texte libre utilisent les cibles locales et les rencontres du scénario. Une cible absente est signalée au joueur. Les jets ennemis ratés ne pénalisent plus le groupe.
- Le MJ dispose d'une relance de narration sans nouveau jet. Les appareils joueurs ne reçoivent plus la fiche secrète après une découverte ni les chemins de la banque de voix.
- Les objets déjà décrits sur place peuvent être ramassés. Un départ explicitement solitaire est refusé tant que le groupe partage un lieu. Les médias télé entrent dans les nouveaux ZIP.
- Prochaine priorité technique — vérifier les achats avant de les raconter et fiabiliser les déplacements et les personnages qui accompagnent le groupe. Garder la carte 2D.

### 26 décembre 2026 — Passage de relais initial

**État du code :** `main` contient tout le travail terminé. La carte de combat en relief est sur `claude/combat-3d` : essayée puis écartée, le jeu reste en 2D. Ne pas la fusionner.

**Essai à trois héros avec le vrai Qwen (version `fbe571a`, voix coupée) :** arrêté à 85 tours sur 100. Rien n'a été corrigé. Défauts, du plus grave au moins grave, avec les tours du journal :

1. Beaucoup d'attaques ne lancent pas de combat et n'enlèvent aucun PV, même sur un PNJ présent (t44-49, t79-80, t83-85).
2. Le récit place un PNJ là où le moteur ne le voit pas ; le coup part alors sur quelqu'un d'autre (t18-22, t37-39).
3. Le joueur reçoit « Jet de … DD … La scène reste ouverte » au lieu du récit (t44, 45, 47, 48, 51, 52, 63). Vu dans le journal : au second passage, le modèle réécrit une balise `[ROLL…]`, qui est retirée, et il ne reste rien. À reprendre dans `backend/gm_orchestrator.py`.
4. La carte « Secret percé » montre le texte complet du secret sur les téléphones (t20).
5. Un jet raté est parfois raconté comme réussi (t7, t38, t49).
6. Des objets pris ou volés dans le récit n'arrivent pas dans le sac (t16, t26, t29, t39).
7. Le lieu du moteur est parfois en retard sur le récit (t27-34), et un héros qui part seul emmène tout le groupe (t76-81).
8. Agresser une passante baisse les relations, mais aucun garde n'est venu dans les trois tours suivants (t83-85).
9. Le grand combat est trop facile : une partie des ennemis prévus n'y entre pas.

Ce qui marche : combats réellement lancés par le moteur, actions impossibles refusées, deux joueurs en même temps, création d'un lieu improvisé. Réponse en 8 à 18 s le plus souvent.

**Tests :** `.\.venv\Scripts\python.exe -m unittest discover -s tests` (178 tests, 75 s). Un échec connu, à corriger : `test_phone_plays_but_never_sees_secrets`. Quand la banque de voix locale est installée et choisie, `voice_speakers` dans `/api/system/info` envoie aux téléphones les chemins de fichiers du PC (`backend/main.py`, vers la ligne 396).

**Pas encore testé :** héros à 0 PV, reddition, texte vide ou très long, question hors jeu, fin du scénario ; vrais téléphones ; vrai Fire Stick HD 2024 (1 Go de mémoire) ; voix avec trois joueurs.

**Idées restantes :** équilibrer les combats par simulation, journal de partie sur téléphone.

**Commencer par** les défauts 1 à 3.

**Sur le PC seulement, jamais sur GitHub** (`data/` est ignoré par git ; certains scénarios n'autorisent qu'un usage privé) :
- `data/scenarios` : scénarios et leurs plans d'images ;
- `data/tele` : décors, cartes, silhouettes, jetons, musiques ;
- `data/voices`, `data/voice_bank`, `data/chroniques.db` : voix et parties ;
- `data/test-100-tours-SPOILERS` : journal de l'essai, captures, outils de pilotage (`outils/`) et notes de travail (`memoire/`). Ce dossier dévoile l'intrigue ; ne rien en citer au propriétaire du projet, qui joue peut-être un héros.

**Règles de travail :** pousser dans `main` dès que les tests passent, sans redemander. Ne pas arrêter un programme qu'on n'a pas lancé. Répondre en français.
### 27 décembre 2026 — Un visage peint pour les figurants

- « Premier garde », « Garde1 » ou « Brigand borgne » n'avaient aucune image : la télé dessinait un visage simple et le pion restait sans visage. Ils prennent maintenant un portrait `Passe-partout <métier> <n°>`, toujours le même pour un même nom. Un personnage qui a un prénom n'emprunte jamais ce visage.

### 26 décembre 2026 — Fiches des personnages : armes, combat et fouille

- Dans un scénario, chaque PNJ accepte `equipment` (noms simples ou fiches `name`, `kind`, `damage`, `stat`, `heal`, `description`) et `gold`. Son arme est nommée quand il frappe.
- « Je fouille le corps » ou « je ramasse la masse du sergent » : le moteur donne ce qui est écrit, une seule fois. Marche sur un mort ou un captif, jamais sur un vivant libre. Griffes et poings (`kind: natural`) ne se ramassent pas. Un captif privé de son arme se bat à mains nues.
- L'or d'un PNJ équipé n'est plus versé à la victoire : il se trouve en le fouillant. Les joueurs ne voient pas à l'avance ce qu'il porte.

### 26 décembre 2026 — Essai du scénario complet

- Le texte d'un secret n'est donné au MJ que si le joueur a fait de quoi l'obtenir (jet réussi, confiance, ou un mot de `crack_condition`). Avant, une simple question suffisait.
- Ranger son arme arrête le combat contre un innocent, jamais contre un monstre ou un garde. La victime d'une agression change d'humeur.
- Dialogue direct : jusqu'à trois phrases, pour ne plus couper une information.

### 26 décembre 2026 — Fin naturelle des dialogues

- `backend/topics.py` retient, pour chaque PNJ, les informations de `knows` déjà données (une par phrase). Le MJ voit ce qui est déjà dit et ce qui reste à dire.
- Quand tout est dit, ou après trois échanges sans rien de neuf, le PNJ répond puis prend congé. La phrase « Prend congé : … » à la fin de `personality` fixe sa manière ; sans elle, le MJ suit son caractère.
- En partant, il oriente vers une personne ou un lieu accessible où il reste à apprendre. Les actions proposées suivent.
- Si on insiste, il reste bref. Un indice, un fait nouveau, un jet réussi ou un nouveau jour rouvre la conversation.

### 26 décembre 2026 — Récit fidèle aux coups

- `backend/blows.py` relit chaque phrase du MJ avant affichage et lecture à voix haute : un coup qui porte raconté comme manqué (ou l'inverse) est remplacé par une phrase juste, un coup inventé sur un héros est tu. Dans le doute, la phrase est gardée.
- Le MJ reçoit en dernier la liste des coups du tour, sans chiffre.
- Un prisonnier qui veut partir ou se détacher fait un jet d'évasion. S'il échoue, il reste prisonnier.
- Les caractères chinois, russes, etc. sont retirés du récit. Les mots anglais isolés restent possibles.
- Essai avec le vrai Qwen : coups fidèles au jeu. Trois réglages comparés sur neuf scènes identiques ; sans pénalité de répétition et à température 0,65, nettement moins de mots anglais ou inventés. Il en reste parfois un, le modèle étant très compressé (IQ2).
- Un récit glissé dans la réplique d'un personnage revient au narrateur. Une évasion réussie annule la mise au cachot prévue.

### 26 décembre 2026 — Images peintes par scénario

- `data/tele/cartes/<lieu>.jpg` sert de fond à la carte de combat (télé, PC, téléphones). Un décor « <lieu> (nuit) » remplace celui du jour. Sans image, les dessins restent.
- [build_images.py](../backend/build_images.py) peint portraits, décors et fonds de carte avec le ComfyUI et le Z-Image Turbo du PC, seulement si la carte graphique est libre.
- Celui qui parle se tient dans le décor du lieu (`silhouettes/`) et les pions de combat portent son visage (`jetons/`). Le détourage repeint le personnage sur un fond vert avec la même graine : aucun modèle de plus.
- Seuls les obstacles dessinés bloquent les déplacements. La grille ne couvre que le centre du fond peint (72 %) : l'eau, les murs et les meubles du bord n'ont plus de cases. Dans quelques coins, un bout de meuble peut encore mordre sur une case libre. Un nouveau fond doit garder son centre dégagé.
- Un lieu sans fond à son nom prend `Passe-partout <thème>.jpg` (ville, route, foret, interieur, grotte, plaine, vaisseau ; « ville futur », « interieur futur » et « route futur » en science-fiction). Plans : `data/scenarios/images/passe_partout*.json`. Le thème se lit d'abord dans le nom du lieu, puis dans sa description.
- Le groupe peut aller dans un endroit ordinaire que le scénario ne prévoit pas (ruelle, route, cave). Le MJ l'écrit dans `new_locations`, et le moteur ne l'accepte que si le joueur se déplace, hors combat, et si le nom ne vise pas un lieu fermé.
- Une victime agressée commence à 3 m de son agresseur. Les autres PNJ présents sont des pions gris (`map.bystanders`) : ni obstacle, ni cible, ils s'écartent d'un combattant. Celui qui se joint au combat part de sa place, celui qui fuit disparaît de la carte. Un PNJ que le groupe ne connaît pas y est « Inconnu ».
- Vue 3D essayée le 26 décembre sur la branche `claude/combat-3d` : Thomas préfère rester en 2D.

### 26 décembre 2026 — Corrections après l'essai avec le vrai Qwen

- « Je me rends » (un héros) et « Nous nous rendons » (le groupe) comptent vraiment : l'ennemi cesse de frapper, le combat s'arrête quand plus aucun héros ne se bat, et les héros portent l'état « Prisonnier » jusqu'à une évasion réussie, une libération racontée ou un nouveau combat. Les morts-vivants ne font pas de quartier.
- Tuer quelqu'un qui ne menaçait pas le groupe, ou les gardes venus l'arrêter, ne rapporte ni XP ni or. Les monstres, bandits et autres malfaiteurs rapportent toujours.
- Chaque réplique porte le nom exact de son personnage. Un adversaire mort ou parti ne parle plus. « J'attaque le gobelin gris » vise bien le gris.
- Frapper un adversaire déjà mort ne coûte pas le tour et ne déclenche aucun jet. Le MJ est averti quand personne n'a frappé les héros.
- Deux mots ne se collent plus quand une espace finit le morceau reçu avec une balise.
- Limite connue : le MJ raconte encore parfois un coup réussi comme un coup manqué. Les PV affichés font foi.

### Poids des actes — 26 décembre 2026

- [x] **Gravité de 0 à 5** ([consequences.py](../backend/consequences.py)) : le moteur pèse l'acte, applique relations, réactions des témoins, gardes, rumeur et réputation, puis impose le résultat au MJ.
- [x] **Moral** ([world_engine.py](../backend/world_engine.py)) : chef tué, pertes ou blessure grave peuvent mener à la vengeance, à la fuite ou à la reddition.
- [x] **Phrases libres** ([combat_intent.py](../backend/combat_intent.py)) : distances en mètres, coups, sorts, potions, défense, intimidation, dictée sans virgule.
- [x] **Répétitions** : une idée déjà dite par un PNJ est filtrée et ses sujets épuisés sont signalés au MJ.
- [ ] À jouer avec le vrai Qwen : tests faits avec un faux MJ ([test_consequences.py](../tests/test_consequences.py)).
- [ ] `tests/test_story_director.py` échoue sur le choix des voix, déjà avant ce changement.

### V3.5 — 22 décembre 2026

Audit de tout le code, puis environ 280 tours libres avec le vrai Qwen 4 (voix coupée). Détail des parties : [VALIDATION_100.md](VALIDATION_100.md).

**Corrigé :**
- [x] **Accès Wi-Fi** ([access.py](../backend/access.py)) : sans la clé du QR Code, un appareil du réseau est refusé. Un téléphone ne peut plus se déclarer MJ. L'accès Wi-Fi peut être coupé dans ⚙️. Les noms de fichiers envoyés sont contrôlés.
- [x] **Secrets côté joueur** : le filtrage couvre l'API, le WebSocket et l'interface. Le rôle est décidé par le serveur, plus par l'adresse de la page.
- [x] **Règles** : tour de combat respecté, or gagné plafonné à 100 par action, trajets contrôlés, retour d'un héros à 0 PV, pas de fin déclenchée par une simple question ou promesse.
- [x] **Objets et or** : ce que le joueur prétend posséder est comparé à sa fiche. Un objet déjà découvert et réellement pris est inscrit. Une potion bue dans une phrase libre soigne et disparaît.
- [x] **Déplacements** : une salle franchie dans le récit est enregistrée. Un lieu encore fermé est annoncé comme tel au MJ. Négocier au lieu de combattre ouvre aussi la suite.
- [x] **Voix** : les données internes du modèle ne sont plus lues à voix haute. Un PNJ qui cite quelqu'un garde la parole.
- [x] **Rythme** : une menace n'avance plus plusieurs fois pour la même raison, et le modèle ne peut plus la remplir en quelques tours.
- [x] **Interface** : **Annuler le tour** (10 derniers), **Couper le MJ**, **Repos**, héros actif suivi en combat, affichage corrigé entre 375 et 1280 px de large.
- [x] **Compilateur** : reprise après coupure, réparation des paquets incomplets et copie de l'ancien fichier.

- [x] **Questions hors jeu** ([off_game.py](../backend/off_game.py)) : boutons **🎭 Action** et **💬 Question**, à la voix ou à l'écrit. Le MJ répond sans PNJ, sans faire passer le temps et sans rien écrire dans l'histoire. Or, points de vie et inventaire sont lus sur la fiche. Le modèle ne reçoit aucun secret pour les questions libres. « Répète-moi l'histoire » ou « combien d'argent il me reste » sont aussi reconnus sans le bouton.
- [x] **Lenteur du MJ** : le résumé lu à l'ouverture chargeait la voix avant Qwen, et la carte graphique débordait (7,7 tokens/s). Qwen se place maintenant toujours en premier : 59 tokens/s seul, environ 20 à 35 pendant que la voix parle. Marge portée à 4 900 Mo. Une alerte signale une RAM ou une VRAM saturée.
- [x] **Recommencer une histoire** : bouton **🔄 Recommencer**, l'ancienne partie est conservée.
- [x] **Otages et exécutions** ([combat_intent.py](../backend/combat_intent.py)) : une prise d'otage réussie est retenue. L'otage ne peut plus esquiver, fuir ni attaquer, il suit le groupe, et sa mise à mort réussit sans jet. Le coup qui ouvre un combat est réellement joué, un coup décrit en phrase libre inflige ses dégâts, et la fiche de combat n'est plus lue par un PNJ.
- [x] **Ennemis actifs** : en combat, un déplacement ou une tentative prend le tour du héros, puis les ennemis jouent. Traverser la mêlée expose à une attaque au passage. Un adversaire que le MJ fait surgir rejoint vraiment le combat.
- [x] **Carte de combat, étape 1** ([battle_map.py](../backend/battle_map.py), [battle_map.js](../frontend/battle_map.js)) : grille de 12 × 9 cases (1,5 m), obstacles et fond selon le lieu, déplacement au clic ou à la voix (9 m par tour), portée des armes, couvert, coup reçu en quittant un ennemi, ennemis qui avancent avant de frapper. Vue 3D écartée le 26 décembre.
- [x] **Multijoueur sur téléphone** ([hero_sheet.py](../backend/hero_sheet.py), [test_multijoueur.py](../tests/test_multijoueur.py)) : un téléphone joue un seul héros et parle toujours en son nom. Avant, la fenêtre de choix ne s'ouvrait pas et tous les téléphones jouaient le premier héros. Création du personnage avec budget de points, modification de la fiche, objets à équiper, donner ou jeter. Deux joueurs qui parlent en même temps passent l'un après l'autre. Les téléphones suivent la partie ouverte sur le PC, et une liaison de secours sert quand le navigateur refuse le WebSocket (cas connu de l'iPhone avec un certificat local). Contrôlé avec un PC et deux téléphones simulés dans Chrome, un faux MJ et un faux micro.
- [x] **Écran télé** ([tv.py](../backend/tv.py), [tv.js](../frontend/tv.js), [tv_art.js](../frontend/tv_art.js)) : page pour Fire Stick qui suit la partie ouverte sur le PC. 11 décors et portraits dessinés en SVG, 6 musiques composées par [build_ambiances.py](../backend/build_ambiances.py), carte de combat, paroles et dés. Télé autorisée par un code, port HTTP séparé qui ne sert que cet écran. 0 Go VRAM. Images et musiques personnelles dans `data/tele/`. Reste à essayer sur la vraie télé : veille du Fire Stick, fluidité, volume.
- [x] **Choix automatique des voix** ([voice_bank.py](../backend/voice_bank.py), [test_voix.py](../tests/test_voix.py)) : les indices sont cherchés par mots entiers (« roi » n'est plus trouvé dans « froid », ni « lin » dans « gobelin »), et le nom et le rôle priment pour le genre. Avant, un PNJ sans voix imposée pouvait recevoir une voix du mauvais genre ou un accent étranger sans raison. Les PNJ déjà créés gardent leur voix.
- [x] **Ménage** : code jamais appelé retiré (ancienne synthèse phrase par phrase, modèle d'objet, constantes).

**Reste ouvert :**
- [ ] Le modèle invente parfois un objet dans le récit (un « tube d'obsidienne » à la place du pistolet laser). La fiche reste juste, le récit non.
- [ ] Mots anglais ou fautes isolés dans le récit, liés au modèle très compressé (`IQ2_XS`).
- [ ] Une annonce fausse (« la quête est finie ») ne termine rien, mais le MJ l'ignore parfois au lieu de répondre.
- [ ] Voix réelles, micro, vrai téléphone et compilation d'un PDF avec le vrai modèle : non testés pendant cet audit.
- [ ] Multijoueur : à essayer sur un vrai iPhone et un vrai Android, avec le Wi-Fi, le pare-feu Windows, Whisper et Qwen réels.
- [ ] Une espace peut manquer dans le récit si elle arrive dans le même morceau de texte que la balise `[NARRATEUR]`. Vu avec le faux MJ, pas avec le vrai modèle (`gm_orchestrator.py`).
- [ ] Aucune partie libre n'est encore allée jusqu'à la fin d'un scénario.

### Audit précédent (V3.4)

Les points BUG-5 et BUG-7 étaient annoncés comme corrigés, mais ne l'étaient qu'en partie. Ils ont été repris en V3.5.

- [x] **BUG-1 (Audio Mains-libres)** : `toggleHandsFree` (`frontend/app.js`) bloque désormais l'enregistrement tant que `pcmActiveSources.size > 0` (avec marge anti-écho 180 ms), `audioPlaying`, `previewAudio` ou `speechSynthesis.speaking` est actif.
- [x] **BUG-2 (Fenêtre PC `<= 980px`)** : `IS_PLAYER_MODE` (`frontend/app.js`) ne dépend plus de `window.innerWidth <= 980` (uniquement `?mode=player`), préservant le son hôte et les outils MJ même en fenêtre PC réduite.
- [x] **BUG-3 (Réécoute 🔊 multi-phrases complète)** : ajout et migration de `audio_urls_json` sur la table `messages` (`database.py` + `gm_orchestrator.py`) pour persister tous les segments WAV d'une longue réplique après F5 / reprise.
- [x] **BUG-4 (Protection KV-cache `-np 1` & Autoplay rétrospective)** : verrou `_infer_lock` dans `llama_service.py` + espacement de `_refresh_campaign_recap`, briefing auto instantané à froid, et file `deferredVoiceItems` jouée automatiquement dès le 1er clic débloquant l'audio du navigateur.
- [x] **BUG-5 (Synchronisation élargie Narration ↔ SQLite & Promesses implicites)** : `reconcile_narration_with_state` (`story_director.py`) rattrape désormais les déplacements narrés oubliés, les indices intermédiaires et les secrets PNJ dévoilés, et `social_memory.py` capte les promesses implicites (*« marché conclu »*, *« compte sur moi »*) avec filtrage anti-bruit des rumeurs.
- [x] **BUG-6 (« ✨ Univers IA » mis à niveau V3)** : `universe_generator.py` utilise désormais `json_mode=True`, génère `story_nodes`, `threat_clocks`, `knows` et `crack_condition`, et passe par `normalize_scenario_pack` + `instantiate_scenario_pack` (voix narrateur `.npz` par univers et PJ prétirés).
- [x] **BUG-7 (Filtrage spoilers réseau `?mode=player`)** : `WorldEngine.redact_snapshot_for_player` masque `gm_secret_plot`, les secrets PNJ non percés, les horloges cachées et les indices non découverts sur l'API REST (`?role=player`) et le WebSocket (`role=mobile`/`player`).
- [x] **BUG-8 (Sauvegardes UI, `audio_cache` & hygiène `data/`)** : bouton **💾 Sauvegardes** + modale dans l'UI (clonage 1 clic d'une partie via `db.duplicate_campaign`, export ZIP hors `audio_cache`, purge du cache audio, liste des archives), rotation automatique d'`audio_cache` au démarrage (`prune_audio_cache`), et 37 scripts/logs de debug déplacés dans `data/archives_debug/`.

---

**[Reprise rapide · PNJ et 100 tours](VALIDATION_100.md)** — Qwen4 inchangé. Correctifs V3.3 déjà appliqués suite au playtest réel sur *Farces et Maléfices* :
- **Crash corrigé (`story_director.py` & `scenario_compiler.py`)** : tolérance native des listes d'ennemis sous forme de chaînes (`["Duk-Duk"]`) ou d'objets dans `encounter.enemies`, et verrouillage strict des nœuds ayant des `required_flags` non satisfaits.
- **Séparation vocale stricte MJ vs PNJ (`gm_orchestrator.py`)** : découpage en streaming des didascalies/actions 3e personne glissées dans `[PNJ:...]` (hors guillemets `« ... »`, entre crochets ou sujets 3e personne) vers la voix du **Maître du Jeu**, et bascule automatique des répliques `NomPNJ: ...` glissées dans `[NARRATEUR]` vers la voix du **PNJ**.
- **Anti-blocage & Anti-répétition** : réinitialisation de `in_meta_mode="ignore"` à chaque saut de ligne (plus de tour muet après un jet échoué), pénalités `repeat_penalty=1.12` / `presence_penalty=0.30`, filtrage des phrases perroquet et détection des tics lexicaux récents (*brume*, postures figées).
- **Rétrospective automatique & Boutons `📖 Résumé MJ` / `💡 Indice MJ`** : briefing vocal automatique à l'ouverture ou à la reprise d'une sauvegarde, boutons dédiés dans le bandeau de scène et interception hors-jeu quand le joueur s'adresse directement au MJ.
- **Refonte fidèle du pack `farces_et_malefices.json`** d'après le PDF original de Trompillon (accueil chaleureux d'Horst Tappert, contrat à 8 couronnes d'or d'Hans Clock, Gunther le brocanteur boiteux, père Patrick Roy, l'ogre Hob au village et Duk-Duk).

### Six améliorations à traiter après la V3.2 (avancement V3.4)

| Priorité | Objectif | État | Comment le vérifier |
|---|---|---|---|
| P1 | Synchroniser la narration et la sauvegarde | ✅ Implémenté | Détruire l’autel sans intervention du script ([story_director.py](../backend/story_director.py) `reconcile_narration_with_state`). Après redémarrage, la quête est résolue une seule fois (`test_p1_p2_features.py`). |
| P1 | Mémoriser les témoins, rumeurs et promesses | ✅ Implémenté | Table `social_facts` + [social_memory.py](../backend/social_memory.py) : un témoin se rappelle une promesse, un absent l'ignore jusqu'à transmission et cite sa source (`test_p1_p2_features.py`). |
| P1 | Jouer 100 tours libres et tester plusieurs fins | 🔄 Tours joués, fins à jouer | 100 tours libres faits avec Qwen 4 réel, sans étape validée par le script ([résultats](VALIDATION_100.md)). Les deux fins de la Flèche sont testées par programme, pas encore atteintes en partie libre. |
| P2 | Faire agir les PNJ selon leurs motivations | ✅ Implémenté | Promesses rompues et actes hostiles devant témoins injectés dans le contexte PNJ (`npc_dialogue.py` & `gm_orchestrator.py`) avec baisse de relation sans décider pour le joueur. |
| P2 | Poursuivre l’écoute des 200 voix en jeu | ⏳ À écouter | Comparer à l’aveugle les timbres proches (`data/comparatif.html`), puis régénérer et réécouter les voix qui posent problème. |
| P3 | Renforcer les ambiances sonores | ⏳ À tester | Tester les transitions entre lieux et combats avec le micro ouvert / mains-libres. Vérifier que les voix restent intelligibles. |

| Contrôle | Résultat et limite |
|---|---|
| PNJ | Mémoire individuelle persistante en dialogue direct. 100 tours guidés dont 85 dialogues, cinq PNJ et deux combats. La résolution finale a nécessité une confirmation. |
| Import | Les 323 blocs des 50 PDF restituent tout le texte extrait. Qwen4 a conservé le dénouement d’un test de sept blocs. La fidélité des 50 scénarios reste à vérifier en jeu. |
| Continuité | 50 tours, quatre lieux, deux combats et reprise au tour 26. Les deux questions finales ont échoué initialement puis réussi après correction sur une copie de la partie. |
| Voix et ambiance | 20 références renouvelées sur 200. Cinq ambiances testées par programme. L’écoute avec le micro ouvert reste à faire. |
| Sauvegardes | Copie SQLite au premier démarrage du jour. Export ZIP complet restauré dans un dossier de test. Les modèles et exécutables restent sur la machine. |

[Résultats détaillés et restauration](VALIDATION_50.md) · [Audit initial](AUDIT_PROJET.md)

| Brique | État | Implémentation actuelle | Performances mesurées (RTX 5070) |
|---|---|---|---|
| **Cerveau MJ (LLM)** | ✅ Terminé | `llama-server` b13548 CUDA 13.5 (`--fit on --fit-target 4200`, `-np 1`, KV-cache q8_0, thinking off, `json_mode` contraint) avec **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** par défaut *(GGUF Gemma 4 supprimé, 15,64 Go libérés)* sans repli : Qwen 4 uniquement | 47–52 tok/s à chaud, 1er token ~1,2–1,5 s, ~8,0–8,6 Go VRAM + 11,7 Go RAM |
| **Streaming bout-en-bout** | ✅ Terminé | Orchestrateur 1-passe streamé ([gm_orchestrator.py](../backend/gm_orchestrator.py)) → interception instantanée `[ROLL:]` / `[COMBAT_START:]` → file GPU parallèle `FasterQwen3TTS` → lecteur **WebAudio PCM16 gapless** ([app.js](../frontend/app.js)) | **1re voix audible en `1,8–2,3 s`** à chaud (`~3,4–3,5 s` avec vrai jet D20 World Engine) |
| **Base de 200 Voix FR verrouillées** | ✅ Terminé | **200 voix françaises** (archétypes physiques, espèces, accents multiculturels, 5 univers) indexées en SQLite `voice_catalog`, casting PNJ à la volée par univers ; socle initial de 18 voix générées via `Qwen3-TTS-1.7B-VoiceDesign` + double contrôle qualité (**Whisper FR** + **hauteur vocale F0 Hz**), empreintes ICL pré-extraites en `.npz` (~6,5 Ko/voix) chargées en RAM pour **`Qwen3-TTS-12Hz-0.6B-Base`** CUDA Graphs | **1er paquet audio en `0,30–0,34 s`** (`RTF ~0,33×`), ~2,1–2,3 Go VRAM, timbre verrouillé d'une phrase et d'un tour à l'autre |
| **Directeur d'Histoire (`Story Director`)** | ✅ Terminé | Moteur déterministe ([story_director.py](../backend/story_director.py) + tables SQLite `story_nodes`, `threat_clocks`, `story_flags`) : graphe de nœuds/indices/flags, horloges de menace *Blades in the Dark* (échecs, temps, anti-stagnation), fiches PNJ enrichies (`veut` / `sait` / `cache` + `condition de craquage`) et onglet UI **📜 Scénario** (avec bascule **👁️ Vue MJ**) | **0 Go VRAM**, < 1 ms/tour, préfixe KV-cache préservé |
| **Compilateur de Scénarios Humains** | ✅ Terminé | Pipeline hors-partie ([scenario_compiler.py](../backend/scenario_compiler.py)) : extraction PDF multi-colonnes (`pymupdf`), Markdown/TXT/JSON, détection EN→FR, 4 passes JSON contraintes sur `Qwen 4` partageant le même KV-cache + casting dans la banque de 200 voix + bibliothèque 1 clic (**📚 Scénarios**) | Compilation complète d'un PDF anglais → Pack FR jouable en **~90 s** (100 % local), 2 scénarios CC prêts à jouer |
| **World Engine (Règles D20)** | ✅ Terminé | Moteur déterministe Python + SQLite ([world_engine.py](../backend/world_engine.py), [dice.py](../backend/dice.py)) : 6 stats, compétences, critiques 1/20, combat/initiative, inventaire, quêtes, relations PNJ | 0 Go VRAM, exécution < 1 ms |
| **Mémoire Long Terme (RAG)** | ✅ Terminé | SQLite + `embeddinggemma-2:270m` forcé sur CPU (`num_gpu=0`) + fast-path lexical ([memory.py](../backend/memory.py)) | **0 Go VRAM** (laisse 100 % du GPU à Qwen 4 + TTS) |
| **Reconnaissance vocale (STT)** | ✅ Terminé | `faster-whisper` (`small` int8 sur CPU Ryzen 9800X3D) + vocabulaire dynamique de campagne ([stt_service.py](../backend/stt_service.py)) | **0 Go VRAM**, ~0,4–0,5 s |
| **Interface Web & Serveur LAN** | ✅ Terminé | FastAPI + WebSockets temps réel, texte streamé mot-à-mot, onglets Combat / Scénario / PNJ / Monde, modale **📚 Scénarios**, mode Table PC (`http://localhost:8000`) et mode Joueur Mobile HTTPS | Multi-appareils mis en pause volontairement pour prioriser l'expérience solo/scénario |

> **Coexistence GPU vérifiée :** `Qwen4-35B-A3B` (`~8,0 Go`) + `FasterQwen3TTS 0.6B-Base` CUDA Graphs (`~2,1–2,3 Go`) + Windows = **`~11,2–11,4 Go / 12,2 Go VRAM`** (~600–750 Mo de marge propre, zéro OOM, libération complète à l'arrêt).

---

## 2. Journal des jalons réalisés

### V1 — 12 décembre 2026 (`4e787f6`)
- Création complète du socle **Chroniques** : World Engine déterministe, base SQLite, campagne par défaut *Les Cendres de Val-d'Ombre*, Studio créateur d'univers, RAG `embeddinggemma-2:270m`, STT `faster-whisper`, TTS `FasterQwen3TTS` CUDA Graphs (`0.6B-CustomVoice`), serveur LAN HTTP/HTTPS + QR Code et interface Web responsive.
- Passage initial sur `qwen3.5:9b` (Ollama) + streaming phrase-par-phrase (~9,4 s avant 1re voix).
- Publication initiale sur GitHub.

### V2 — 20–21 décembre 2026
- **Benchmark comparatif de 3 LLM débridés/locaux** sur 5 scènes JDR FR (voir [BENCHMARK_LLM.md](BENCHMARK_LLM.md)) : victoire nette de **`Qwen4-35B-A3B-abliterated` (`UD-IQ2_XS`)** en hybride VRAM+RAM face à `Gemma-4-26B-A4B-uncensored` (`Q4_K_M`) et `qwen3.5:9b`.
- **Intégration `llama-server` MoE hybride** ([llama_service.py](../backend/llama_service.py)) avec gestion VRAM intelligente (`--fit-target 4200` avant TTS / `1400` si TTS déjà chargé) et sélection du moteur/modèle GGUF dans ⚙️.
- **Vrai streaming bout-en-bout** : orchestrateur 1-passe avec préfixe KV-cache stable, interception immédiate de `[ROLL:]`, streaming PCM16 sub-seconde (`chunk_size=10` → 800 ms d'audio dès `0,33 s`) et lecteur WebAudio API gapless avec effets zéro latence.
- **Banque de 18 Voix Françaises Verrouillées** ([voice_bank.py](../backend/voice_bank.py), [build_voice_bank.py](../backend/build_voice_bank.py)) :
  - Génération de 18 archétypes français distincts + validation automatique Whisper FR + validation acoustique F0 (Hz) pour garantir le genre/registre exact (ex. `narrateur_cinema` à `95,2 Hz`, `monstre_abyssal` à `75,6 Hz`, `dame_noble` à `216,2 Hz`).
  - Pré-extraction des 18 empreintes ICL en `.npz` pour `Qwen3-TTS-12Hz-0.6B-Base` (défaut automatique `qwen3_bank`).
  - Fusion des répliques consécutives d'un même personnage + température TTS verrouillée (`0,45`) pour supprimer toute dérive de voix entre phrases.
- **Filtrage anti-réflexion interne** : blocage strict des balises `[réflexion]`, `[analyse]`, `[think]`, `[note]`, etc. pour qu'elles ne soient jamais affichées comme PNJ ni lues à voix haute.
- **Veille scénarios humains (anti-slop)** : sélection des meilleurs scénarios gratuits FR & EN dans [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md).

### V3 — 21 décembre 2026 *(Directeur d'Histoire & Scénarios Humains)*
- **Directeur d'Histoire déterministe** ([story_director.py](../backend/story_director.py) + migration SQLite sans perte dans [database.py](../backend/database.py)) :
  - Tables `story_nodes`, `threat_clocks`, `story_flags` et fiches PNJ enrichies (`motivations` / `knows` / `secrets` / `crack_condition` / `secret_revealed`).
  - Déblocage automatique du graphe par *flags*, découverte d'indices (`clues_found`), horloges de menace *Blades in the Dark* (échecs D20, temps, déplacements, détecteur anti-stagnation au bout de 3 tours inactifs) et injection directe d'événements obligatoires dans le prompt MJ tout en préservant le préfixe KV-cache.
  - Campagne par défaut *Les Cendres de Val-d'Ombre* enrichie avec 5 nœuds, 2 horloges et conditions de craquage PNJ.
- **Compilateur / Importateur de Scénarios Humains** ([scenario_compiler.py](../backend/scenario_compiler.py)) :
  - Lecture PDF multi-colonnes (`pymupdf`), Markdown, TXT et packs JSON + détection automatique EN → FR.
  - Pipeline en **4 passes JSON contraintes** (`response_format: json_object`) partageant le même préfixe KV-cache GPU sur `Qwen4-35B-A3B` (vérifié en direct sur *The Sky-Blind Spire* : ~90 s sans troncature) + mode heuristique hors-ligne + CLI (`python -m backend.scenario_compiler`).
  - API REST (`/api/scenarios/library`, `/api/scenarios/import`, `/api/campaigns/{id}/director/...`) et interface Web (**📚 Scénarios** + onglet **📜 Scénario** avec bascule anti-spoiler **👁️ Vue MJ**).
- **Premiers vrais scénarios humains Creative Commons prêts à jouer** dans `data/scenarios/` et préchargés dans `data/chroniques.db` :
  - ***La Flèche Aveugle au Ciel*** (*The Sky-Blind Spire*, Michael Prescott, CC BY-NC 3.0 — 9 lieux, 5 PNJ, 8 nœuds, 3 horloges, voix FR verrouillées).
  - ***Lady Blackbird — Évasion de la Main du Chagrin*** (John Harper, CC BY-NC-SA 4.0 — 6 lieux, 6 PNJ, 6 nœuds, 3 horloges, 2 PJ prétirés, voix FR verrouillées).
- **Nettoyage disque** : suppression du GGUF Gemma 4 (`15,64 Go` libérés).
- **50 scénarios humains téléchargés** (10 × Cyberpunk, Fantasy, Warhammer, Cthulhu, Médiéval-Fantastique) dans `data/scenarios/sources/`, catalogue filtrable et compilation 1 clic dans **📚 Scénarios** (voir [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md)).
- **200 voix FR verrouillées** : `voice_catalog_200.py`, `.wav` + `.npz`, table SQLite, matcher universe-aware, **🎙️ Explorateur des 200 Voix** dans ⚙️. Audit Whisper FR + F0 ; quelques voix limites restent perfectibles.
- **Mémoire 3 niveaux, contexte `16 384` tokens** : scène instantanée (jusqu'à 36 messages + journal de combat, avec recherche de souvenirs), chronique glissante `campaign_recap`, état SQLite déterministe + RAG CPU.
- **Horloge de temps de fiction** : `elapsed_minutes` interprété par le MJ (jamais le temps réel des joueurs), tour de combat plafonné à 1 min, trajet manuel de 5 h validé à 300 min, horloges de menace liées au temps.
- Tests : `test_world_engine`, `test_api`, `test_story_director` OK.

---

## 3. Ce qu'il reste à faire (Roadmap priorisée)

**Ordre conseillé :**
1. Une vraie soirée de jeu avec micro et voix, jusqu'à la fin de *La Flèche Aveugle au Ciel*. C'est le seul essai qui manque vraiment.
2. Un journal de partie lisible : quêtes, indices trouvés, promesses et personnages rencontrés, avec leurs dates.
3. Un petit banc d'essai pour comparer le modèle actuel à une version moins compressée (fautes, mots anglais, vitesse, mémoire).
4. Le choix de la voix d'un PNJ avec préécoute, puis l'ajout de voix personnelles.
5. Ensuite seulement : plusieurs téléphones, portraits, musique, jeu à distance.

### Priorité 1 — Cohérence du MJ et mémoire des PNJ

- [x] Isoler la mémoire des dialogues directs et vérifier la reprise après 50 tours sur 100.
- [x] Tester un scénario humain jusqu’au choix final, avec contrôle des prérequis, de la cécité au bleu et de la confirmation manuelle.
- [x] Ajouter des protections contre les décisions imposées, les objets inventés et le retour des PNJ morts.
- [x] Comparer narration et SQLite avant chaque validation (`reconcile_narration_with_state`), résoudre automatiquement sans clic manuel et garantir l'idempotence après redémarrage.
- [x] Modéliser les témoins, les rumeurs avec source, les promesses, les actes hostiles et les baisses de relation (`social_facts` + `social_memory.py`).
- [x] Restaurer le suivi des salles numérotées (étincelle), la dissipation 2 jours de la cécité au bleu et la double fin (`1d3` vœux vs destruction de l'autel) sur *La Flèche Aveugle au Ciel*.
- [x] Ajouter le validateur post-compilation (`validate_scenario_pack`) et la reprise bloc par bloc sur checkpoint dans `scenario_compiler.py`.
- [x] Rejouer une passe libre de 100 tours avec Qwen 4 réel, sans résolution injectée ([résultats](VALIDATION_100.md)).
- [ ] Mener une partie libre jusqu'à la fin d'un scénario, puis valider un module long avec références aux pages.

### Priorité 2 — Confort de jeu et immersion

> Conseil de l'audit : mettre en pause les nouvelles voix, les portraits, la musique et le partage sur Internet tant que le micro, les voix et une partie complète n'ont pas été essayés en conditions réelles.

- [ ] Tester les voix en dialogue avec micro, bruit de fond et interruptions. Vérifier la distinction des PNJ proches et le retour du son après prise de parole.
- [x] Ajouter une interface de sauvegarde (**💾 Sauvegardes**) avec aperçu de la partie, date, taille, export ZIP hors `audio_cache`, purge du cache audio et clonage d'une partie.

- [x] **Revue vocale du 21 décembre** — extrait écouté pour les 200 voix, 20 références remplacées et testées sur une réplique commune en synthèse. 200 WAV distincts, 200 empreintes lisibles, index et SQLite concordants. 185 références passent les seuils automatiques, 10 sont hors plage de hauteur et 5 sous 80 % de mots retrouvés. Les alertes ne mesurent pas directement le naturel. [Comparatif avant, après et en jeu](../data/comparatif.html) et [banque complète](../data/ecoute.html) disponibles en local. Originaux dans `data/avant_revue/`. Relancer avec `python -m backend.audit_voice_bank`.
- [x] **[Validation de 50 tours et mode d’emploi des sauvegardes](VALIDATION_50.md)** — découpage sans perte des 50 PDF, reprise à mi-parcours, deux combats, rappel des engagements, sauvegarde quotidienne et export complet, ambiances Web Audio.
- [x] ~~Supprimer le GGUF Gemma 4 pour libérer ~16 Go~~ *(fait : 15,64 Go libérés)*.
- [ ] **UI d'ajout de voix perso dans la Banque FR** : brancher un bouton dans ⚙️ vers `POST /api/voices/bank/upload` pour importer directement des voix créées avec *VoiceStudio* ou des extraits `.wav`/`.mp3`.
- [x] **Musique locale et portraits** — sur l'écran télé (V3.5). Reste possible : portraits peints par un modèle d'images, préparés hors partie.
- [ ] **Affinage VAD `faster-whisper`** : ajuster `vad_filter` dans [stt_service.py](../backend/stt_service.py) si des phrases vocales très courtes (< 1,5 s) sont encore coupées.

### Priorité 3 — Accès à plusieurs joueurs
- [x] Filtrage côté serveur des secrets MJ (`WorldEngine.redact_snapshot_for_player`) sur `GET /api/campaigns/{id}?role=player` et WebSocket (`role=mobile`/`player`) : `gm_secret_plot`, secrets PNJ non percés, horloges cachées et indices non trouvés masqués.
- [ ] **Mode multi-joueurs LAN Wi-Fi** : essais réels à plusieurs téléphones autour d'une table.
- [ ] **Jeu à distance sur Internet** : bouton **🌐 Partager sur Internet** via Cloudflare Tunnel (`cloudflared`) + mot de passe de table optionnel.
- [x] **Duplication sélective d’une campagne** (`POST /api/campaigns/{id}/duplicate` + bouton **📌 Cloner cette partie** dans **💾 Sauvegardes**).

---

## 4. Documents liés
- [BENCHMARK_LLM.md](BENCHMARK_LLM.md) — Benchmark complet RTX 5070 (Qwen 4 vs Gemma 4 vs Qwen 3.5) et audit acoustique des 18 voix FR.
- [SCENARIOS_HUMAINS.md](SCENARIOS_HUMAINS.md) — Catalogue des meilleurs scénarios humains gratuits (FR & EN) prêts à adapter.
- [README.md](../README.md) — Guide d'installation et de lancement rapide.
