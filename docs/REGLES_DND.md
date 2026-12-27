# Règles D&D dans Chroniques

Les personnages et la magie suivent le SRD 5.2.1, la version libre des règles 2024. Le moteur applique les règles, le MJ raconte le résultat. Le code est dans `backend/srd.py` (fiches et sorts) et `backend/spellcraft.py` (sorts en jeu).

> This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0 International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.

Les textes ont été réécrits en français et raccourcis.

## Un joueur, un héros

- Une partie démarre sans héros. Chacun crée le sien, ou en prend un tout prêt d'un seul bouton : ceux du scénario d'abord, puis les dix de `backend/ready_heroes.py`.
- Dès qu'un joueur a son héros, ceux que personne ne joue sortent de l'histoire et des combats. Ils ne sont pas supprimés : le PC les retrouve sous « Sans joueur » et peut les jouer ou les retirer.
- Un héros pris, créé, libéré ou retiré en plein combat met aussitôt l'ordre des tours à jour.
- Un téléphone absent depuis 45 secondes ne bloque plus le combat : dès qu'un autre joueur agit, son héros se défend.

## Création

Trois étapes : espèce, classe, nom. Le reste a une valeur conseillée, modifiable dans « Régler les détails ».

- **Classes** : guerrier, barbare, roublard, rôdeur, clerc, druide, barde, magicien.
- **Espèces** : humain, elfe, nain, halfelin, gnome, orc, goliath, drakéide, tieffelin, gobelin.
- **Caractéristiques** : 27 points, de 8 à 15, puis un bonus de +2 et un de +1.
- Le serveur vérifie tout : points, compétences, nombre et liste des sorts.
- Le PC garde une « fiche libre » pour les univers sans magie.

## Magie

- Les tours de magie sont à volonté. Les autres sorts coûtent un emplacement, rendu par une nuit de repos.
- Un sort se lance en le disant (« je lance un trait de feu sur le garde »), depuis l'onglet Combat, ou depuis la fiche pour aider quelqu'un.
- Le moteur fait le jet d'attaque ou de sauvegarde, les dégâts, les soins, la concentration et la durée.
- Un sort inconnu, ou sans emplacement, est refusé sans faire perdre le tour.
- Les sorts sans effet chiffré (Lumière, Illusion mineure, Main de mage) laissent le MJ raconter.

## Écarts voulus avec les règles officielles

- Un héros de niveau 1 a les points de vie d'un niveau 3 : les adversaires de la table sont réglés pour cela.
- La progression s'arrête au niveau 5 pour les sorts. Il n'y a pas de sous-classe.
- Les sorts sont une sélection d'une trentaine. Leur portée et leur zone sont arrondies aux cases de 1,5 m.
- Une seule action par tour, qui le termine. Un sort en « action bonus » laisse agir ensuite.
- Repos court : les dés de vie sont dépensés tout seuls.
- Le gobelin n'est pas une espèce jouable du SRD. Il est ajouté pour la table.
- L'historique est remplacé par deux compétences au choix.

## Anciens personnages

Leurs points de vie, leur défense, leur sac et leurs caractéristiques ne changent pas. Leur classe est lue dans leur archétype : un « Mage » ou un « Clerc » reçoit les sorts conseillés. Un métier que les règles ne connaissent pas, comme « Ingénieur », reste jouable sans magie.