# Catalogue des Meilleurs Scénarios Humains Gratuits (Anti-Slop IA)

Principe retenu pour **Chroniques** : **séparer l'Auteur (humain) du Metteur en scène (IA)**.  
Les scénarios ci-dessous sont tous **gratuits ou Pay-What-You-Want (0 \$)**, reconnus par la communauté JDR, et structurés en **situations ouvertes / graphes de nœuds** (parfaits pour notre **Directeur d'Histoire** + **Compilateur de Scénario** avec traduction FR automatique si le module est en anglais).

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
| **Lady Blackbird** | John Harper | EN *(+ versions FR)* | Évasion d'un vaisseau impérial steampunk avec équipage aux secrets croisés — **exceptionnel pour exploiter nos 200 voix FR verrouillées**. | https://ladyblackbird.org/ |
| **Mini-campagne de Laelith** (*À la chasse aux gobs → L'Œil de Gruumsh → La Secte du Crâne → Le Masque Utruz*) | AideDD | **FR** | 4 aventures D&D 5e gratuites en français déjà reliées en mini-campagne urbaine & donjon, très propres à compiler. | https://www.aidedd.org/ |
| **A Wild Sheep Chase** & **A Most Potent Brew** | Winghorn Press | EN | Les one-shots les plus plébiscités sur Reddit : rythme impeccable, humour décalé, combats inventifs. | Winghorn Press / DMsGuild *(Gratuit)* |
| **Mothership** *(Player's Survival Guide + modules gratuits)* | Tuesday Knight Games / Itch.io | EN | Horreur spatiale façon *Alien* : huis clos, paranoïa, secrets d'équipage et panique (parfait avec `ia_froide` et `narrateur_horreur`). | Itch.io *(tag Mothership Free)* |

---

## 4. Architecture implémentée dans Chroniques (Directeur d'Histoire & Compilateur V3)

Chaque module importé (`.pdf`, `.md`, `.txt` ou `.json`) via le bouton **📚 Scénarios** ou `python -m backend.scenario_compiler <fichier>` est compilé **une seule fois hors-partie** en un pack réutilisable (`data/scenarios/<pack_id>.json`) puis chargé dans SQLite :
1. **Graphe de Nœuds (`story_nodes`)** : lieux clés, scènes pivots, indices découvrables (`clues`), rencontres prêtes et *flags* de déblocage (`story_flags`) — liberté totale d'approche pour les joueurs.
2. **Horloges de Menace (`threat_clocks`)** : compteurs *Blades in the Dark* qui avancent automatiquement sur les échecs D20, le temps qui passe ou la stagnation (3 tours sans progrès) et injectent des rebondissements concrets au MJ IA.
3. **Casting PNJ verrouillé à la volée** : chaque PNJ du scénario reçoit automatiquement une des **200 voix FR verrouillées** (`.npz` + table SQLite `voice_catalog` filtrée par univers, espèce, genre, archétype physique et accent) + ses champs stricts (`motivations`, `knows`, `secrets` + `crack_condition`).

### Scénarios déjà compilés & prêts en 1 clic dans `data/scenarios/`
- ✅ ***La Flèche Aveugle au Ciel*** (*The Sky-Blind Spire*, Michael Prescott — CC BY-NC 3.0) : 9 lieux, 5 PNJ, 8 nœuds, 3 horloges.
- ✅ ***Lady Blackbird — Évasion de la Main du Chagrin*** (John Harper — CC BY-NC-SA 4.0) : 6 lieux, 6 PNJ, 6 nœuds, 3 horloges, 2 PJ prétirés.

---

## 5. Catalogue local des 50 scénarios humains téléchargés (`data/scenarios/sources/`)

Les **50 PDF réels** ci-dessous (10 par catégorie) ont été téléchargés localement dans `data/scenarios/sources/<categorie>/`, vérifiés extractibles via `PyMuPDF`, et indexés dans `data/scenarios/source_catalog.json`. Ils sont directement filtrables et compilables en **1 clic via `Qwen 4`** depuis l'interface **📚 Scénarios → Catalogue (50 PDF)** (`POST /api/scenarios/sources/{source_id}/compile`).

### 5.1 Warhammer (10 scénarios FR — *La Scénariothèque*)
| # | Titre | Pages | Caractères | Fichier |
|---:|---|---:|---:|---|
| 1 | *Requiem pour l'Illuminé* (WJRF v1) | 126 | 23 135 | `5ca6d037_warhammer-v1-requiem-pour-l-illumine.pdf` |
| 2 | *Que la fête continue...* (Nuln, WJRF v2) | 7 | 38 510 | `2dcc0c13_que-la-fete-continue.pdf` |
| 3 | *Affaires louches à Therud* (Middenland) | 20 | 47 380 | `10658_Affaires_louches__Therud_-_Scenariotheque.pdf` |
| 4 | *Chaos Ultima Ratio* (Campagne WJRF v1) | 100 | 27 886 | `10636_Chaos_Ultima_Ratio.pdf` |
| 5 | *Enquête à l'Auberge-Relais* | 4 | 9 339 | `10560_10560_enquete_a_lauberge_relais.pdf` |
| 6 | *Des choses étranges — Partie 1* (WJRF v4) | 9 | 30 315 | `9758_Scenario__Des_choses_etranges__Partie_1.pdf` |
| 7 | *Des choses étranges — Partie 2* (WJRF v4) | 14 | 41 223 | `9759_Scenario__Des_choses_etranges__Partie_2.pdf` |
| 8 | *Des choses étranges — Partie 3* (WJRF v4) | 37 | 40 538 | `9977_Scnario_Des_choses_tranges_Partie_3.pdf` |
| 9 | *Les écrits s'envolent et le chaos reste* | 6 | 21 299 | `9306_Scenario_WH.pdf` |
| 10 | *Farces et Maléfices* (WJRF v2) | 18 | 21 453 | `8996_Farces_et_malefices.pdf` |

### 5.2 Cthulhu (10 scénarios FR — *La Scénariothèque*)
| # | Titre | Pages | Caractères | Fichier |
|---:|---|---:|---:|---|
| 1 | *Cthulhu Hack — Le Réveil du Sable v2* | 5 | 22 109 | `944c052c_cthulhu-hack-le-reveil-du-sable-v2.pdf` |
| 2 | *Les Noces de Sant Morvan* (Monts d'Arrée, 1934) | 59 | 18 822 | `593c9dc7_les-noces-de-sant-morvan.pdf` |
| 3 | *The Autopsy of John Doe* (Clarksfield, Minnesota) | 11 | 13 439 | `11007_The_Autopsy_Of_John_Doe.pdf` |
| 4 | *Il faut retrouver Monsieur Thomas !* | 14 | 50 359 | `10490_Il_faut_retrouver_Monsieur_Thomas.pdf` |
| 5 | *Merveilleuses Créatures* (Allemagne) | 12 | 47 620 | `10471_Merveilleuses_Cratures.pdf` |
| 6 | *Le Mal de Nino Briochin* | 8 | 32 405 | `10472_Le_Mal_de_Nino_Briochin.pdf` |
| 7 | *Le Reflet de la Mer* (Townsville, Australie) | 8 | 32 463 | `10461_Le_Reflet_de_la_Mer.pdf` |
| 8 | *La Liste de la Rose-Croix* | 24 | 50 088 | `10445_La_liste_de_la_Rose-Croix.pdf` |
| 9 | *Une Mélodie Oubliée* (Tournan-en-Brie, 1903) | 43 | 29 541 | `10127_UNE_MELODIE_OUBLIEE.pdf` |
| 10 | *Mala Soror* (Paris Belle Époque) | 70 | 30 074 | `10000_MALA_SOROR_.pdf` |

### 5.3 Médiéval-Fantastique (10 scénarios FR — *La Scénariothèque*)
| # | Titre | Pages | Caractères | Fichier |
|---:|---|---:|---:|---|
| 1 | *Les Chroniques d'Evillious — Mission I : La Chute de Ly Li* | 15 | 13 128 | `c9ff7336_mission-1-le-chemin-des-pelerins.pdf` |
| 2 | *Les Chroniques d'Evillious — Mission II : Le Prix de la Liberté* | 12 | 13 794 | `9d3f6fe7_mission-2-une-mort-parfaite.pdf` |
| 3 | *Les Chroniques d'Evillious — Mission III : Le Dernier Sacrifice* | 17 | 11 728 | `140c0a13_les-chroniques-d-evillious-mission32-le-dernier-sacrifice.pdf` |
| 4 | *Campagne Asterhavn — Saison 1 : L'Œuf des Cendres* | 26 | 15 991 | `07edac42_campagne-asterhavn-saison-1-l-oeuf-des-cendres.pdf` |
| 5 | *Vaeloria — La Cargaison de Saint-Orme* (HS 4) | 16 | 16 694 | `90693807_hs-4-pour-la-grande-fete.pdf` |
| 6 | *Contrebande à l'Auberge du Pont-Vieux* (d20 / COF) | 48 | 13 333 | `7ef5cead_contrebande-a-l-auberge-du-pont-vieux.pdf` |
| 7 | *Grabuge à Roche-Brune ou Le Vol de la Larme d'Aubéron* | 33 | 10 713 | `af835a7f_grabuge-a-roche-brune-ou-le-vol-de-la-larme-d-auberon.pdf` |
| 8 | *Le Tombeau du Roi Nain* (D&D3, niv. 4–5) | 23 | 29 379 | `00eed5a7_le-tombeau-du-roi-nain.pdf` |
| 9 | *Un Flacon Éloquent* (niv. 4) | 15 | 12 716 | `11259_Un_flacon_eloquant.pdf` |
| 10 | *La Révolte en Héritage* (Port-Serre) | 7 | 17 673 | `10986_La_revolte_en_heritage.pdf` |

### 5.4 Cyberpunk (10 scénarios FR — *La Scénariothèque : Cyberpunk & Shadowrun*)
| # | Titre | Pages | Caractères | Fichier |
|---:|---|---:|---:|---|
| 1 | *Premier Boulot* (Night City — Cyberpunk) | 35 | 19 565 | `10398_Premier-boulot.pdf` |
| 2 | *Ça Smile dans la Rue* (Cyberpunk) | 8 | 23 815 | `Smile_Rue.pdf` |
| 3 | *Parasite Eve — Chapitre I : Les Fantômes de Tacoma* | 66 | 20 905 | `ec6b79de_parasite-eve-chapitre-1-les-fantomes-de-tacoma.pdf` |
| 4 | *Parasite Eve — Chapitre II : Roméo doit mourir* | 37 | 18 536 | `a63ceaaf_parasite-eve-chapitre-2-romeo-doit-mourir.pdf` |
| 5 | *Parasite Eve — Chapitre III : L'Artefact de Glow City* | 34 | 14 984 | `33c66b8f_parasite-eve-chapitre-3-l-artefact-de-glow-city.pdf` |
| 6 | *Parasite Eve — Chapitre IV : La Reine des Profondeurs* | 47 | 21 850 | `6072b187_parasite-eve-chapitre-4-la-reine-des-profondeurs.pdf` |
| 7 | *Parasite Eve — Chapitre V : Le Réveil du Prophète* | 38 | 19 206 | `31692964_parasite-eve-chapitre-5-le-reveil-du-prophete.pdf` |
| 8 | *Parasite Eve — Chapitre VI : La Voix de la Reine* | 102 | 17 249 | `d3368e92_parasite-eve-chapitre-6-la-voix-de-la-mere.pdf` |
| 9 | *Enfer Rampant — Quand l'Amour est un Festin* (Seattle) | 11 | 44 422 | `38ab27cd_enfer-rampant.pdf` |
| 10 | *La Coupe est Pleine* (Biomax Inc.) | 1 | 4 382 | `11361_La_Coupe_est_pleine.pdf` |

### 5.5 Fantasy (10 scénarios EN CC BY-NC — *Trilemma Adventures*, traduits auto en FR à la compilation)
| # | Titre | Pages | Caractères | Fichier |
|---:|---|---:|---:|---|
| 1 | *Terrible Salt* | 2 | 9 799 | `56_Terrible_Salt_v1.0.pdf` |
| 2 | *Hour of Death* | 2 | 10 939 | `55_Hour_of_Death.pdf` |
| 3 | *Thwarted Course* | 2 | 9 973 | `54_Thwarted_Course.pdf` |
| 4 | *Incursion Egg* | 2 | 10 612 | `53_Incursion_Egg.pdf` |
| 5 | *Sequence of Deel* | 2 | 9 705 | `52_Sequence_of_Deel.pdf` |
| 6 | *Mouth of Spring* | 2 | 8 564 | `50_Mouth_of_Spring.pdf` |
| 7 | *Raindrinkers* | 2 | 10 238 | `49_Raindrinkers.pdf` |
| 8 | *Wagoner's Table* | 2 | 10 560 | `48_Wagoner_s_Table.pdf` |
| 9 | *Man from Before* | 2 | 9 893 | `47_Man_from_Before.pdf` |
| 10 | *Haunted* | 1 | 4 186 | `46_Haunted.pdf` |
