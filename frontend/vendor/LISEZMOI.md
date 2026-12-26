# three.min.js

Extrait de [three.js](https://threejs.org) 0.188.0, licence MIT ([texte](three.LICENSE.txt)), pour la carte de combat en
relief (`battle_map_3d.js`). Le jeu le sert lui-même : aucun appel à un site externe.

Pour le refaire, dans un dossier vide contenant une copie de `three_extrait.js` :

    npm install --ignore-scripts three@0.188.0 esbuild
    npx esbuild three_extrait.js --bundle --minify --format=iife --global-name=THREE --target=chrome87 --legal-comments=inline --outfile=three.min.js
