# Chroniques · Audit du 26 décembre 2026

## Peut-on jouer à trois ?

Les combats et la confidentialité des fiches ont progressé. Pour une première soirée, garder la fiche, le journal des dés et le lieu affiché comme références. Le récit peut encore annoncer un achat refusé ou faire agir un personnage absent. Le jeu gère une seule scène commune.

## Méthode

La référence est l'essai de Claude interrompu à 85 tours sur `fbe571a`. La reprise part de `49e0dee`. Les notes de Claude, les actions et les sorties locales du modèle ont été confrontées au code et au nouvel essai. Les textes privés et les sauvegardes restent sur le PC.

Le nouvel essai utilise Qwen4-35B-A3B UD-IQ2_XS via llama.cpp, température 0,65, trois héros, voix coupées, base indépendante et actions écrites à l'avance. Il passe par l'orchestrateur réel. Le pilote choisit le héros qui a l'initiative et adapte les cibles lorsque l'adversaire précédent est vaincu. Il place deux objets dans la scène pour éprouver le ramassage. Les tours 30 et 40 démarrent des séquences contrôlées avec repos et remise à zéro du combat précédent. Le premier de ces repositionnements interrompt une bagarre. Il ne faut donc pas interpréter ce parcours comme une campagne terminée en autonomie.

## Résultats des 50 tours

| Mesure | Résultat |
|---|---|
| Tours avec une réponse de Qwen et un récit enregistré | 50 sur 50 |
| Réponses réduites à un jet brut | 0, contre 7 sur 85 dans le journal initial |
| Attaques des héros résolues par le moteur | 20, dont 13 touches et 7 échecs |
| Attaque supplémentaire racontée sans jet | 1 au tour 32, corrigée et rejouée ensuite |
| Jets de compétence | 4, dont 2 réussites et 2 échecs |
| Commandes de contrôle hors décompte | 8 refus, sans changement des indicateurs de jeu contrôlés |
| Temps par tour hors voix et tâches de fond | Médiane 10,47 s, 90ᵉ centile 12,78 s, maximum 17,18 s |

Les deux parcours n'ont pas les mêmes actions. L'écart entre les nombres de jets bruts est un constat sur ces essais. Il ne suffit pas à estimer une fréquence de panne. La relance de secours n'a pas été nécessaire sur cette série.

Après la série, six tours ont été rejoués avec Qwen à partir de copies des sauvegardes. L'attaque du tour 32 est bien résolue et, au tour 24, la riposte manquée ne fait plus progresser la menace. Au tour 17, le solde reste inchangé mais le prix raconté demeure incohérent. L'absent a encore fait des gestes dans deux des trois scènes rejouées. Après une deuxième correction, les tours 12, 14 et 15 ont été rejoués une nouvelle fois. Le personnage absent n'y intervient plus. Ces neuf rejeux ciblés ne constituent pas une deuxième série complète.

## Les neuf remarques de Claude

| Point | Constat et résultat |
|---|---|
| 1. Attaques sans perte de PV | Hors combat, le bouton pouvait contourner le moteur. Il ouvre maintenant la rencontre et le premier coup compte. Aux tours 24 et 25, la cible passe de 12 à 7 puis à 0 PV. Un coup raté ne retire rien. Les deux commandes sur des adversaires improvisés sans fiche ni présence établie sont refusées. Au tour 32, « je les attaque » n'a déclenché aucun jet. Après correction, le rejeu de cette phrase sur la même sauvegarde provoque un déplacement, une attaque, 7 dégâts et une riposte. |
| 2. Mauvaise cible et PNJ absent | Cinq commandes avec un absent ont été refusées sans toucher un tiers. Une cible périmée ne consomme plus l'initiative. Qwen a toutefois décrit les gestes d'un absent aux tours 10, 12, 14 et 15. Un filtre supplémentaire et un marquage de l'historique du lieu précédent ont suivi. Les mentions indirectes et les homonymes restent délicats. |
| 3. Jet brut à la place du récit | Le second passage ne demande plus d'arbitrage. Si le texte est vide après un jet, une seule relance sert à raconter. Elle ne modifie ni les dés ni l'état. Les tests injectent aussi un modèle qui ne renvoie que des balises et vérifient le récit de secours. |
| 4. Secrets sur téléphone | La carte signale la découverte. Le texte privé reste dans la fiche MJ, même après révélation. Les champs privés sont filtrés dans les deux collections de PNJ. Quatre découvertes pendant l'essai, aucune copie intégrale détectée dans les états joueurs et les faits. Ce contrôle ne détecte pas une paraphrase indiscrète du modèle. |
| 5. Échecs racontés comme des réussites | Les deux échecs de compétence observés, aux tours 4 et 16, sont cohérents avec le récit. Le tour 24 a révélé un autre défaut. Une riposte ennemie manquée faisait progresser la menace. Les attaques et jets de moral ennemis sont désormais distingués des échecs des héros. |
| 6. Objets et argent | Les deux objets préparés sont entrés dans les sacs des bons héros aux tours 20 et 21. Le vol raté du tour 16 ne donne rien. Au tour 17, Qwen a raconté un paiement supérieur au solde. Le moteur l'a refusé. Une correction supplémentaire bloque les objets associés et la note mémoire de cet achat. Le texte déjà diffusé peut encore être erroné. Le vol réussi et les achats multiples restent à éprouver. |
| 7. Lieu et départ individuel | Trois déplacements enregistrés aux tours 9, 15 et 39. La demande explicite de partir seul a été refusée sans déplacer le groupe. Il manque la gestion de plusieurs lieux simultanés. Un trajet implicite ou une transition oubliée par le modèle restent possibles. |
| 8. Réaction des gardes | Le délai ordinaire dépend du temps fictif, du témoin et de la fin de la bagarre. Trois tours ne suffisent pas à le garantir. Un appel à l'aide lors d'une agression de niveau 3 peut maintenant déclencher l'alerte après dix minutes hors mêlée. Une riposte immédiate a été observée au tour 25 dans un cas plus grave. |
| 9. Combat incomplet | Les rencontres ont engagé deux adversaires au tour 30 puis trois au tour 40. Une victoire empêche la réouverture automatique de la même rencontre par le lecteur de gestes. Une seule série de dés ne mesure pas l'équilibre général. |

## Contrôles complémentaires

- **Tests**. 194 tests réussis avec `python -m unittest discover -s tests`. Les huit fonctions autonomes des scripts `test_api.py`, `test_story_director.py` et `test_world_engine.py` passent aussi. Ces scripts sont à exécuter séparément avec le dépôt dans `PYTHONPATH` et un `CHRONIQUES_DATA_DIR` de test contenant les scénarios et la banque de voix.
- **Données**. Intégrité SQLite et clés étrangères vérifiées en lecture seule. Export puis restauration d'une copie dans un dossier neuf. Les nombres de campagnes, héros, messages et PNJ concordent. Les empreintes des fichiers restaurés concordent également. Les nouveaux ZIP incluent les médias télé. Les modèles et exécutables restent à sauvegarder séparément.
- **Scénarios**. Les 50 PDF du catalogue ont donné 323 blocs. Le texte extrait est conservé après concaténation, y compris pour le document de 37 blocs. Les cinq packs locaux passent le validateur structurel. Il n'y a pas eu de recompilation IA intégrale des PDF.
- **Voix, télé et interface**. 200 WAV distincts et 200 empreintes chargées, 152 images vérifiées, six fichiers JavaScript contrôlés par Node et cinq ambiances testées. La note ancienne sur le test de sélection des voix n'est plus reproductible. Les chemins de la banque locale sont retirés des informations système destinées aux joueurs.
- **Installation**. La machine utilise Python 3.11 avec les paquets système partagés. `pip check` signale OmegaConf illisible pour fairseq, Hydra et RVC, une incompatibilité NumPy avec RVC et une incompatibilité Pillow avec Gradio. Le lancement de Qwen fonctionne. Une installation vierge et les fonctions audio de ces dépendances restent à valider avant de modifier cet environnement.
- **Limites**. Les contrôles HTTP, WebSocket, hors jeu, soins à zéro PV, reddition, limites de saisie et fins de scénario sont automatisés. L'essai n'inclut ni téléphones physiques, ni micro, ni synthèse vocale à trois, ni Fire Stick HD. La carte reste en 2D.

## Vérification des remarques vocales après les 50 tours

La suite Python passe à 196 tests réussis. Deux clients simulés ont démarré leurs remarques sur deux tours différents et les ont envoyées dans l’ordre inverse. Les heures de début, les tours et les héros sont restés associés aux bons enregistrements. Les tentatives d’utiliser le héros d’un autre joueur, d’envoyer deux fois la même note et d’écouter les notes depuis un compte joueur ont été refusées.

Les sept scripts du navigateur passent le contrôle de syntaxe. Le test `node tests/feedback.cjs` simule le micro, l’annulation, la reprise après une coupure réseau et le mode mains libres. FFmpeg a converti trois échantillons synthétiques WebM, Ogg et M4A en WAV mono à 16 kHz. La qualité de capture et les permissions sur les téléphones restent à vérifier en séance.

## Suite recommandée

1. Vérifier le prix, le stock et le solde avant la narration des achats. Afficher la même transaction dans le sac et le journal.
2. Formaliser les accompagnateurs et tester les déplacements sans repositionnement du pilote.
3. Jouer une séance complète avec micro, téléphones et télé. Mesurer les interruptions de voix, la latence et la mémoire sur les appareils réels.
