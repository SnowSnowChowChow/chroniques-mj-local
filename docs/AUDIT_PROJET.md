# Chroniques — Audit du 21 décembre 2026

> État avant corrections. Voir la [validation des 50 tours](VALIDATION_50.md) pour les résultats et les limites actuelles.

## Décision proposée

Corriger d’abord la perte de contenu à l’import. Valider ensuite une campagne longue avant de lancer de nouveaux chantiers graphiques ou de changer de modèle.

## 1. Scénarios et continuité de campagne

**Défaut reproduit sur les sources locales.** Les 50 PDF du catalogue ont des contenus distincts, à raison de dix par catégorie. L’extraction de texte a réussi pour les 50. Avec le découpage du [compilateur](../backend/scenario_compiler.py), 15 dépassent six blocs, le plus long en contient 37. Le code limite la condensation à `chunks[:6]`, puis le texte transmis à 11 500 caractères. Des indices et le dénouement peuvent donc disparaître. Ce décompte mesure l’exposition au problème, pas le nombre de campagnes effectivement défectueuses.

Traiter tous les blocs, conserver les références aux pages, puis fusionner les résumés par étapes. Afficher la progression et signaler tout bloc manquant. Ajouter un scénario de test avec un indice obligatoire au dernier bloc et vérifier qu’il permet réellement de résoudre le dernier nœud. Recompiler ensuite les packs concernés sous un nouvel identifiant pour préserver les parties.

**Mémoire.** Le [MJ](../backend/gm_orchestrator.py) garde jusqu’à 36 messages, chacun coupé à 600 caractères dans le contexte dynamique. Le [module mémoire](../backend/memory.py) peut revenir à la recherche lexicale. L’appel local à Ollama a dépassé trois secondes pendant le contrôle. Le fonctionnement vectoriel reste à confirmer. Afficher le mode réellement actif et mesurer la taille du contexte à chaque tour.

**Test de réception proposé.** Jouer 50 tours incluant deux lieux, un secret, une promesse à un PNJ, un combat et un voyage. Redémarrer à mi-parcours. Vérifier les points de vie, les objets, les voix, l’heure, les indices et la récupération de la promesse après sortie de l’historique court.

## 2. Voix et jeu en direct

Écoute de 2,5 secondes par référence sur les 200 voix, puis écoute intégrale des prises candidates sélectionnées par le générateur. Comparaison des empreintes Qwen centrées sur la moyenne de la banque. Le classement sert à repérer les paires à écouter. Il ne garantit pas une distinction perceptible. Les accents régionaux et étrangers sont parfois discrets. En synthèse, le modèle de jeu atténue certaines différences de jeu et peut introduire des pauses.

Le [casting](../backend/voice_bank.py) réattribuait le même nain brasseur et le même chef orque malgré leur exclusion. Le filtre écarte désormais les voix déjà prises tant qu’il reste des candidates. Une mention explicite « homme » ou « femme » prime sur les indices de métier. L’attribution reste heuristique et peut choisir une profession éloignée. Ajouter une préécoute et un choix manuel par PNJ. Les deux chemins du [cache audio](../backend/tts_service.py) tiennent maintenant compte de la date de modification de l’empreinte.

Pour la validation finale, comparer plusieurs phrases identiques par rôle en dialogue neutre, urgence et confidence. Faire écouter les paires d’un même univers sans étiquette. Garder la prise la plus reconnaissable après clonage.

## 3. Sauvegardes, installation et réseau

- **Sauvegardes.** SQLite renvoie `ok` au contrôle d’intégrité et aucune violation de clé étrangère. Les données de jeu, modèles et voix sont hors Git. Prévoir un export cohérent via la sauvegarde SQLite avec index, WAV, NPZ et packs. Tester la restauration dans un dossier vide.
- **Installation.** PyMuPDF sert à lire les PDF et manque dans `requirements.txt`. Le contrôle `pip check` signale des conflits autour de RVC, OmegaConf, NumPy et Pillow. L’environnement actuel partage des paquets système. Tester une installation isolée et séparer les dépendances facultatives. La génération a nécessité un cache Numba accessible en écriture. L’avertissement SoX n’a pas bloqué les synthèses.
- **Réseau.** Le lanceur écoute sur toutes les interfaces et l’API autorise toutes les origines. Réserver le mode solo à la boucle locale par défaut. Avant le partage, distinguer les droits MJ et joueur côté serveur et tester la confidentialité des secrets sur mobile.

## Contrôles effectués

Les suites World Engine et TLS, Story Director et mémoire, API et WebSocket passent avec une base de test temporaire. La syntaxe de `frontend/app.js` passe avec Node. Les tests de casting couvrent maintenant les exclusions et deux cas de genre explicite. L’audit ne comprend pas une partie complète avec LLM, un essai micro et mobile, une réinstallation vierge ou une compilation IA des 50 PDF.
