# Validation de Chroniques · 21 décembre 2026

## Campagne de 50 tours

Le [script de simulation](../tests/simulation_50.py) a exécuté 50 tours avec Qwen4-35B-A3B UD-IQ2_XS, sans TTS, dans une nouvelle base. Les actions du joueur étaient écrites à l’avance. Le moteur a enregistré quatre lieux, deux combats contre un pillard et un redémarrage du serveur du modèle avec réouverture de la base après le tour 25. Le test a imposé la révélation du secret de Bram et la découverte de la clé au tour 5, puis contrôlé leur contexte à la reprise. La base du joueur n’a pas servi à la simulation.

- Tour 10. Le MJ interprète la marche de cinq heures comme un dialogue. Le nouveau sélecteur de durée des trajets manuels a été testé séparément via l’API. 300 minutes font passer de 18 h 30 à 23 h 30. La durée reste interprétée librement pour une action saisie en texte.
- Tour 12. Le moteur enregistre la victoire mais le MJ ne renvoie aucune narration exploitable. Le repli restitue maintenant les faits et le coup final compte pour une minute.
- Tour 26. La forge est bien reconnue. Au tour 27, la clé est évoquée avec des détails inventés. Le contexte indique désormais les secrets déjà appris même quand le PNJ est absent.
- Tours 49 et 50. Le modèle confond une promesse de discrétion avec le premier engagement, une broche turquoise gravée du mot Orme. La première note est présente mais sans vecteur. Après la fin des écritures, 36 notes sur 37 ont un vecteur. Le premier rejeu après réindexation reste contradictoire. Le deuxième, avec consultation distincte des citations du joueur, restitue Bram, turquoise et Orme aux deux questions. Ce contrôle cible des formulations explicites d’engagement. Il ne garantit pas la cohérence générale des souvenirs.

La simulation initiale précède les correctifs. Les deux questions ont été rejouées sur une copie de la fin de partie. Les contrôles automatisés couvrent aussi la réparation progressive des notes lors des prochaines écritures, le repli lexical et la séparation des joueurs.

[Journal initial local](../data/simulation-xy2eirqd/tours.jsonl) · [Rejeu final local](../data/replay2.log)

## Scénarios

Les 50 PDF ont produit 323 blocs, jusqu’à 37 par document. La concaténation est identique au texte extrait. Chaque bloc est traité, avec fusions successives si nécessaire. Une condensation vide ou en erreur interrompt la compilation. Un scénario synthétique traité par le vrai modèle a conservé le code ZIRCON-742 et la délivrance d’Irena au dernier bloc sur sept. Un test simulé couvre plusieurs niveaux de fusion. Cela ne vérifie pas la fidélité sémantique des 50 packs. Les résumés peuvent encore perdre des détails et les passes JSON ont leurs propres replis.

## Sauvegardes

Au premier démarrage de chaque journée, la base existante est copiée dans `data/backups/parties-AAAA-MM-JJ.db`. Aucune purge automatique. Pour un export complet, laisser finir le tour et les imports, puis exécuter depuis le dossier du projet sous PowerShell.

```powershell
.\.venv\Scripts\python.exe -m backend.backup export
```

Depuis le 26 décembre, le ZIP comprend SQLite, les scénarios, les voix, les médias de la télé et les réglages présents. L'export standard exclut le cache audio temporaire. Conserver une copie privée sur un autre disque. Les modèles, exécutables et certificats restent hors archive. Le contrôle SHA-256 détecte les altérations accidentelles. Restaurer uniquement ses propres archives. Les anciens ZIP ne contiennent pas le dossier `tele`.

Pour restaurer dans un nouveau dossier et jouer sur cette copie, fermer d’abord le serveur habituel. Dans une nouvelle fenêtre PowerShell, adapter le nom du ZIP puis lancer les trois commandes. La destination doit être inexistante.

```powershell
.\.venv\Scripts\python.exe -m backend.backup restore ".\data\backups\chroniques-20261221-193932-145127.zip" ".\data\reprise"
$env:CHRONIQUES_DATA_DIR = "$PWD\data\reprise"
.\launch.bat
```

Fermer cette fenêtre et relancer normalement pour retrouver les données habituelles. L’export complet a été vérifié et restauré sur cette machine. Le dossier de restauration de test a ensuite servi aux essais.

## Audio et prochaine validation

Dans les réglages, activer le paysage sonore automatique ou choisir feu, pluie, vent, souterrain ou combat. Le niveau est local à chaque appareil. Les tests Node contrôlent les échantillons, les changements de scène, la réduction pendant la parole et l’arrêt. L’écoute en situation avec micro et haut-parleurs reste à faire.

Priorité suivante proposée : rejouer une campagne complète après les corrections, comparer les trajets et les rappels puis valider le dénouement d’un vrai module long en jeu.
