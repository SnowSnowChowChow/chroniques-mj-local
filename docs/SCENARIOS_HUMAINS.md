# Catalogue des Meilleurs Scénarios Humains Gratuits (Anti-Slop IA)

Principe retenu pour **Chroniques** : **séparer l'Auteur (humain) du Metteur en scène (IA)**.  
Les scénarios ci-dessous sont tous **gratuits ou Pay-What-You-Want (0 \$)**, reconnus par la communauté JDR, et structurés en **situations ouvertes / graphes de nœuds** (parfaits pour notre futur **Directeur d'Histoire** + **Compilateur de Scénario** avec traduction FR automatique si le module est en anglais).

---

## 1. Dark Fantasy, OSR & Survie (très adaptés à Qwen 4 débridé)

| Scénario | Auteur | Langue | Points forts pour un MJ IA | Lien officiel |
|---|---|---|---|---|
| **Trilemma Adventures** *(~50 lieux dont *The Sky-Blind Spire*, *Stellarium of the Vinteralf*)* | Michael Prescott | EN *(1–2 pages/lieu)* | Zéro linéarité : chaque page est une poudrière de factions, secrets et dilemmes. Format ultra-dense idéal pour tenir dans le contexte LLM. | https://blog.trilemma.com/search/label/adventure |
| **Tomb of the Serpent Kings** / **La Tombe des Rois Serpents** | Skerples | EN + **FR** | Le donjon-école de référence : narration environnementale brillante, pièges justes et résolution par la ruse plutôt que les jets bruts. | https://coinsandscrolls.blogspot.com/2017/06/osr-tomb-of-serpent-kings-megapost.html (EN) · https://www.aidedd.org/ (FR) |
| **Lair of the Lamb** | Arnold K. *(Goblin Punch)* | EN | Survie dark-fantasy haletante : les PJ se réveillent captifs dans un abattoir rituel face à une créature terrifiante. Tension dès la 1re minute. | https://goblinpunch.blogspot.com/2020/04/lair-of-lamb-final.html |
| **Prison of the Hated Pretender** | Gus L. | EN *(PWYW 0 \$)* | Tour maudite d'un tyran mort-vivant tourmenté par ses geôliers spectraux. Ambiance grimdark + dilemmes moraux. | DriveThruRPG *(PWYW)* |
| **The Alchemist's Repose** | Ben Milton | EN | Donjon 1 page génial : laboratoire abandonné envahi par des elfes fongiques et des automates programmables. | https://questingbeast.itch.io/the-alchemists-repose |

---

## 2. Horreur, Enquête & Mystère (parfait pour la garde de secrets PNJ)

| Scénario | Auteur / Éditeur | Langue | Points forts pour un MJ IA | Lien officiel |
|---|---|---|---|---|
| **The Haunting (*La Maison Corbitt*)** | Chaosium *(CoC 7e Quickstart)* | EN *(+ traductions FR)* | La référence absolue de l'enquête horrifique : recherches d'archives, témoins, indices croisés et maison hantée inoubliable. | https://www.chaosium.com/cthulhu-quickstart/ |
| **Alone Against the Flames** | Chaosium | EN | Folk-horror rural pensé dès le départ pour jouer en solo ou petit groupe, très riche en ambiance et secrets villageois. | https://www.chaosium.com/ |
| **La Scénariothèque** *(archive communautaire)* | Communauté FR | **FR** | Des milliers de vrais scénarios gratuits en français (*L'Appel de Cthulhu*, *Warhammer*, *Cyberpunk*, *Dark Fantasy*, enquêtes historiques). | https://www.scenariotheque.org/ |

---

## 3. Aventure Rythmée, Steampunk & Sci-Fi

| Scénario | Auteur / Éditeur | Langue | Points forts pour un MJ IA | Lien officiel |
|---|---|---|---|---|
| **Lady Blackbird** | John Harper | EN *(+ versions FR)* | Évasion d'un vaisseau impérial steampunk avec équipage aux secrets croisés — **exceptionnel pour exploiter nos 18 voix FR verrouillées**. | https://ladyblackbird.org/ |
| **Mini-campagne de Laelith** (*À la chasse aux gobs → L'Œil de Gruumsh → La Secte du Crâne → Le Masque Utruz*) | AideDD | **FR** | 4 aventures D&D 5e gratuites en français déjà reliées en mini-campagne urbaine & donjon, très propres à compiler. | https://www.aidedd.org/ |
| **A Wild Sheep Chase** & **A Most Potent Brew** | Winghorn Press | EN | Les one-shots les plus plébiscités sur Reddit : rythme impeccable, humour décalé, combats inventifs. | Winghorn Press / DMsGuild *(Gratuit)* |
| **Mothership** *(Player's Survival Guide + modules gratuits)* | Tuesday Knight Games / Itch.io | EN | Horreur spatiale façon *Alien* : huis clos, paranoïa, secrets d'équipage et panique (parfait avec `ia_froide` et `narrateur_horreur`). | Itch.io *(tag Mothership Free)* |

---

## 4. Architecture cible pour importer ces scénarios (Directeur d'Histoire)

Chaque module importé sera compilé **une seule fois hors-partie** en un pack structuré stocké dans SQLite :
1. **Graphe de Nœuds (`story_nodes`)** : lieux clés, scènes pivots, indices découvrables et *flags* de déblocage (pas d'arbre rigide → liberté totale d'approche pour les joueurs).
2. **Horloges de Menace (`threat_clocks`)** : compteurs cachés qui avancent sur les échecs ou pertes de temps et déclenchent des événements concrets pour empêcher toute stagnation.
3. **Casting PNJ verrouillé** : chaque PNJ du scénario reçoit automatiquement une des **18 voix FR verrouillées** (`.npz`) + ses 3 champs stricts (`ce_qu_il_veut`, `ce_qu_il_sait`, `ce_qu_il_cache` + condition de craquage).
