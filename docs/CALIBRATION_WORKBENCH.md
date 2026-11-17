# Atelier de calibration et diagnostic

L’atelier lit les paramètres décrits dans une définition A2L et les codes déclarés dans un ODX. Il complète le visualiseur binaire manuel : les axes, les unités, les conversions et les adresses proviennent ici de la définition sélectionnée.

Les originaux restent immuables. L’atelier exporte des tables et leur provenance en JSON/CSV ; il ne produit pas de firmware modifié, ne corrige pas ses signatures et ne communique pas avec un véhicule.

## Installation et sources

Les moteurs mémoire et A2L utilisent la bibliothèque standard Python. Le lecteur XML ODX utilise aussi `defusedxml`, installé par `requirements.txt`, pour refuser les DTD et entités sans dépendre de l’encodage du document. Aucune installation de WinOLS n’est requise. Reconstruire l’application avec le Dockerfile du projet. Pour la pile Podman :

```sh
podman compose -f compose.podman.yaml up --build -d mongodb redis app
```

Ouvrir `/calibration`, ou le lien **Calibration & DTC** de l’atelier. Les paires de référence ne sont proposées que si leurs deux fichiers sont présents dans le catalogue MongoDB. Un nouveau clone ne contient pas les cartographies : `data/ecu-sample/` est exclu de Git.

Ajouter les fichiers depuis le formulaire de lectures ECU, ou importer un extrait local déjà préparé avec son manifeste :

```sh
podman compose -f compose.podman.yaml exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json
```

En mode S3, les contenus sont lus depuis le bucket privé ; les métadonnées restent dans MongoDB. Restaurer le catalogue MongoDB est donc aussi nécessaire pour réutiliser un stockage S3 existant. Voir [S3_STORAGE.md](S3_STORAGE.md).

## Parcours d’utilisation

1. Choisir une paire de référence, ou un firmware BIN / Intel HEX / Motorola S-record dans le catalogue.
2. Sélectionner son A2L. Pour un BIN, renseigner la base mémoire connue de la lecture. Les HEX/S-record portent leurs propres adresses et refusent une base BIN non nulle.
3. Si nécessaire, renseigner un décalage explicite appliqué aux adresses A2L. Ce réglage ne transforme pas une définition différente en définition compatible.
4. Charger les paramètres et examiner le résultat du contrôle EPK ainsi que les segments réellement présents.
5. Rechercher une carte par son nom ou sa description, puis afficher la table, une coupe 2D ou une surface 3D. Les coupes d’une MAP sélectionnent une valeur de l’axe Y.
6. Exporter en JSON pour conserver la provenance complète, ou en CSV pour exploiter les valeurs numériquement.

**Mémoriser cette association** ajoute un enregistrement daté lié aux SHA-256 des deux sources, avec la base, le décalage et la preuve EPK. Les associations précédentes sont conservées. Cette opération ne modifie ni la définition ni le firmware ; l’interface reprend l’association la plus récente.

### Lire le contrôle EPK

| Résultat | Ce qui est établi |
| --- | --- |
| EPK concordant | Les octets de l’identifiant A2L ont été retrouvés à l’adresse déclarée, après le décalage explicite. |
| EPK contradictoire | Les octets présents diffèrent. Le décodage sémantique et la mémorisation de cette association sont refusés. |
| EPK hors image | La lecture ne couvre pas l’adresse nécessaire ; aucun identifiant concordant n’est établi. |
| Association non validée | La définition n’apporte pas d’EPK contrôlable, ou cette preuve manque. Les valeurs doivent être interprétées dans ce contexte. |

Un EPK concordant est un indice structurel de version logicielle. Il ne certifie ni l’origine constructeur, ni l’absence de modifications, ni l’égalité complète de deux fichiers. Les ORI et HEX Freemont du lot partagent par exemple leur EPK tout en différant de 51 715 octets sur leurs plages communes.

## Couverture du décodeur

| Élément | Couverture actuelle |
| --- | --- |
| Sources mémoire | BIN avec base explicite ; Intel HEX avec adresses étendues ; Motorola S-record avec en-tête, comptage et terminaison contrôlés. |
| Intégrité du conteneur | Longueurs et checksums des records texte vérifiés. Segments triés et fusionnés ; doublons identiques acceptés, chevauchements contradictoires et lectures dans les trous refusés. |
| A2L | Un `MODULE` autonome ; blocs imbriqués, chaînes et commentaires analysés. Identifiants de caractéristiques et références utiles conservés. |
| Paramètres | `VALUE`, `CURVE` et `MAP`, avec adresses directes. |
| Axes | `STD_AXIS`, `COM_AXIS` avec `AXIS_PTS_REF`, et `FIX_AXIS` avec valeurs ou paramètres fixes explicitement décrits. |
| Disposition | Compteurs d’axes, points d’axes, valeurs et champs réservés du sous-ensemble `RECORD_LAYOUT` pris en charge ; alignements déclarés, `ROW_DIR` et `COLUMN_DIR`. |
| Types numériques | Entiers signés/non signés 8, 16, 32 et 64 bits ; flottants IEEE 32/64 bits ; ordre d’octets explicite. |
| Conversions | Identité, linéaire, fonction rationnelle inversée lorsqu’une seule solution physique est déterminée, tables numériques avec/sans interpolation, tables verbales. |

Les tables verbales peuvent fournir des catégories : elles sont consultables dans la table, mais une représentation numérique 2D/3D n’est alors pas appropriée. Les axes textuels ne sont pas pris en charge.

Les constructions non couvertes sont refusées avec une raison : notamment `VAL_BLK`, `ASCII`, objets multidimensionnels au-delà de MAP, adressage indirect, axes différentiels, extensions d’adresse, opérations de bits et caractéristiques virtuelles/dépendantes. Les `/include` externes doivent être résolus avant l’import. Les formules `FORM`, transformateurs et DLL ne sont pas exécutés. Un fichier à plusieurs modules est refusé.

Une caractéristique dont l’en-tête est malformé reste visible avec une raison de refus et n’est pas décodée. Une table listée dans l’A2L n’est pas forcément lisible : sa disposition, ses références et ses plages mémoire sont encore contrôlées lors de son ouverture.

Le filtre **Adresses présentes dans cette image** vérifie seulement qu’un octet est disponible à l’adresse de départ déclarée, après le décalage choisi. Il aide à écarter les adresses hors image ; il ne démontre pas que toute la table ou ses axes sont présents, ni que sa disposition et sa conversion sont prises en charge. Le décodage complet réalise ces contrôles supplémentaires.

### Limites et ordre des données

- L’interface accepte des sources de 16 Mio maximum. Le moteur mémoire autonome a une limite de 32 Mio ; cela n’augmente pas la limite de l’API.
- Une extraction est limitée à 4 096 valeurs et un axe à 1 024 points. L’aperçu HTML est limité à 64 × 64 cellules ; l’export conserve l’extraction complète.
- Le parseur A2L borne aussi les tokens, blocs, profondeur et nombre de caractéristiques. Les XML ODX avec DTD/entités sont refusés.
- Les valeurs non finies, conversions indéterminées et zones mémoire absentes sont refusées. Les axes non strictement croissants et valeurs hors limites déclarées sont signalés.
- Les matrices exposées pour l’affichage et les exports suivent les lignes Y puis les colonnes X. L’ordre de stockage source reste indiqué séparément. `COLUMN_DIR` ne doit pas être assimilé à un stockage ligne par ligne.

Les analyses utilisent un cache borné par processus et un verrou de parsing. Après leur premier chargement, les sources sont exploitées en mémoire plutôt que relues dans S3 à chaque coefficient. Ce cache n’est pas une sauvegarde et ne remplace pas les données persistantes.

Les entiers dépassant la précision exacte de JavaScript sont transmis aussi sous forme de chaînes pour l’affichage, sans arrondi de leurs chiffres. Le JSON numérique et le CSV conservent les entiers du moteur ; les graphiques du navigateur refusent ces valeurs plutôt que de les arrondir silencieusement.

## Comparer et exporter

Choisir **Comparer avec une autre lecture** applique la même définition au second fichier. Sa base BIN et son décalage A2L sont explicitables. Les identifiants et les preuves des deux sources restent distincts.

Une comparaison point par point exige les mêmes dimensions, les mêmes valeurs d’axes physiques et les mêmes unités. Aucun rééchantillonnage ni recalage implicite n’est effectué. Les valeurs catégorielles ne sont pas comparées numériquement. Le pourcentage d’écart est absent lorsque la valeur de référence vaut zéro.

L’export JSON conserve notamment les SHA-256 firmware/définition, le nom de la carte, les adresses lues, les axes, les unités, les valeurs brutes et physiques, l’ordre de stockage et le contrôle EPK. L’export CSV fournit les coordonnées et les valeurs de la table, ainsi que les écarts si une comparaison a été demandée. Les chaînes pouvant être interprétées comme formules de tableur sont échappées.

Ces exports décrivent une extraction. Ils ne sont ni une image prête à flasher, ni une certification de compatibilité WinOLS.

## DTC : deux sources distinctes

### Constantes de calibration Bosch

Les paires Bentley ME17.1.1 et Fiat Freemont EDC17C49 enregistrées dans les profils permettent la lecture des `VALUE` nommées `DFES_DTCO.DFC_*_C`, sous contrôle des SHA-256 et d’un EPK concordant. Le lecteur exige des valeurs sur 16 bits et une conversion identité. L’interprétation SAE sur 16 bits s’applique à ce profil précis.

L’audit indépendant a relevé 883 constantes sur Bentley et 808 sur Freemont. Les valeurs `0` et `FFFF` restent visibles ; elles ne prouvent pas qu’un DTC est désactivé. Des constantes différentes peuvent partager le même code et ne sont pas fusionnées par leur libellé.

### Descriptions ODX

Dans `/calibration`, choisir **Descriptions diagnostic ODX**, puis ouvrir une source. Le catalogue conserve le `TROUBLE-CODE` numérique, le `DISPLAY-TROUBLE-CODE` constructeur, l’identifiant, la description et la variante/layer disponibles. Il n’invente pas un P-code à partir de toute valeur numérique.

Seuls les DTC directement déclarés dans le fichier sont listés. Les références externes et l’héritage entre fichiers ODX ne sont pas résolus. Un fichier sans DTC inline ne démontre pas qu’une ECU ne gère aucun défaut. Le sélecteur générique `0xFFFFFF` est distingué des définitions de défauts.

L’audit du lot a trouvé 715 définitions dans l’ODX MG1 `EV_ECM20TFS0118W0907115J_002001`, 451 dans l’ODX EDC17CP14 `EV_ECM20TDI03L906019BD_A01002`, et un sélecteur générique dans un autre fichier. Ces résultats d’audit ne constituent pas une lecture des défauts actifs d’un véhicule ni un repérage automatique de leurs adresses dans un firmware.

## Premier cas de référence et acceptation

Le premier cas est PSA ME7.4.4 P15Tb0 :

- A2L : `fd785316b3df01e8416a3f253792da2496d0da7b8d59c86367b3d0a02502406a`.
- HEX : `e56bf572983fc77e587d7748d3a34c99fedadd1d8b6e3e9aa7d29067c5f24aac`.
- EPK attendu : `30/1/////P15Tb0/D15Tb0/020310/`, à l’adresse `0xB0585`.

L’audit local du moteur a décodé 4 044 objets : 3 134 scalaires, 571 courbes et 339 MAP. Les autres objets du fichier comprennent 594 `VAL_BLK`, trois `ASCII` et onze en-têtes malformés, explicitement refusés. Ce bilan ne garantit pas la couverture d’une autre version d’A2L.

Les quatre vecteurs ont été décodés indépendamment et comparés au moteur :

| Carte | Contrôle |
| --- | --- |
| `KFMIRL` | Adresse `0xB54A4`, 16 × 16, axe régime de 440 à 6 500 tr/min et demande relative ; sortie de remplissage en %. |
| `KFMIOP` | Adresse `0xB52A0`, 16 colonnes × 11 lignes, couple optimal relatif en %. |
| `KFZW` | Adresse `0xB113F`, 16 × 12, valeurs signées et axes communs séparés ; avance en degrés vilebrequin. |
| `ABKKATTAB` | Adresse `0xBBD66`, six points ; compteur UBYTE puis alignement avant les UWORD. |

Pour reproduire l’acceptation avant mise en service :

1. Exécuter les tests des moteurs et de l’API, puis les contrôles Ruff et Prettier du projet. Les tests CI doivent utiliser leurs fixtures synthétiques ; les données locales restent optionnelles.
2. Charger la paire PSA et vérifier son EPK et ses deux plages mémoire, sans base BIN ni décalage A2L.
3. Comparer les axes et **toute** la matrice des quatre cartes aux vecteurs indépendants de `work/calibration-audit/psa_reference_vectors.json`. Ce rapport local est ignoré par Git et n’est pas une dépendance de CI.
4. Contrôler aussi une cellule hors diagonale dans l’interface et le CSV, pour détecter une erreur d’orientation `COLUMN_DIR`.
5. Comparer une copie de test dont une valeur connue est différente : vérifier la cellule, l’écart et la provenance. Des axes modifiés doivent empêcher la comparaison point par point.
6. Vérifier un A2L à EPK contradictoire et une image incomplète : les lectures correspondantes doivent être refusées, sans modification des sources.
7. Vérifier les exports DTC ODX et Bosch, en distinguant sélecteurs, valeurs réservées et échecs de lecture. Contrôler les totaux et les noms contre les rapports d’audit disponibles.
8. Après déploiement, refaire ces parcours HTTP et visuels, contrôler `/health`, les SHA-256 et les totaux du catalogue. L’exécution des tests du moteur seule ne vaut pas recette de l’interface ni du VPS.

## Recette HTTP reproductible

```sh
python scripts/check_calibration.py --url http://127.0.0.1:8000
# Ou dans le conteneur existant :
podman compose -f compose.podman.yaml exec -T app python scripts/check_calibration.py
```

Cette commande utilise uniquement des GET. Elle contrôle les paires disponibles, l’EPK, les dimensions, les unités et chaque cellule des exports CSV/JSON des raccourcis, puis les catalogues DTC connus. Elle échoue si aucune paire n’est disponible et signale les références optionnelles absentes. Elle ne remplace pas une validation indépendante des définitions ni un contrôle visuel.

Le 17 novembre 2026, les **235 tests ont passé sous Linux**, avec Ruff et Prettier conformes. Une image isolée connectée au vrai stockage S3/MongoDB/Redis a ensuite validé **17 cartes sur six paires, 1 691 constantes Bosch et 1 166 définitions ODX**, sur 72 requêtes HTTP. Les 243 fichiers, leurs copies GridFS et les événements Redis sont restés inchangés pendant cette recette.

La même recette est passée sur l’application mise en service, puis après une recréation du seul conteneur applicatif. L’interface publique, le contrôle EPK, une coupe de couple et le téléchargement CSV ont aussi été vérifiés dans le navigateur. La [procédure Podman](PODMAN_SERVER.md) documente le correctif d’exploitation nécessaire avec le fournisseur Compose 1.0.6.

## Ce qu’il faut demander pour aller plus loin

Le lot actuel suffit au premier atelier ; aucun nouveau gros pack ni exécutable n’est nécessaire. L’élément le plus utile est maintenant **un export numérique indépendant depuis WinOLS des quatre cartes PSA**, pour les SHA ci-dessus, avec axes, unités, valeurs, ordre des dimensions et version de l’outil.

Pour une courbe moteur absolue, il faut ensuite la documentation fonctionnelle de ce logiciel, les références de normalisation du couple, les variantes et conditions de calcul. Les cartes de couple de cet A2L sont souvent relatives ; les afficher en Nm créerait une information absente de la définition. Des mesures au banc liées à la configuration exacte sont nécessaires pour disposer de courbes mesurées : CSV avec régime, couple, puissance, distinction moteur/roues, correction et conditions d’essai.

Pour une nouvelle ECU, rechercher un couple firmware et A2L/DAMOS/XDF ou mappack de **la version exacte**, avec références HW/SW, mode de lecture et provenance. Pour un futur export modifié utilisable sur ECU, il faudra aussi une chaîne vérifiée de checksums/signatures, de format de sortie, d’écriture et de validation matérielle.

Une [discussion MHH publique sur ME7.4.4 Peugeot 206 TU5JP4](https://mhhauto.com/Thread-looking-for-Damos-me7-4-4-Peugeot-206-TU5JP4) propose `MHH Me7.4.4.zip` comme lecture d’origine et `ME7.4.4.rar` comme Damos. Les pièces jointes n’ont pas été téléchargées ni validées ; elles pourraient fournir un second jeu indépendant, sans garantie de correspondance à P15Tb0. Un téléchargement manuel autorisé par l’utilisateur serait à analyser avant toute association.

Références : [ASAM MCD-2 MC / A2L](https://www.asam.net/standards/detail/mcd-2-mc/wiki/), [ASAM MCD-2 D / ODX](https://www.asam.net/standards/detail/mcd-2-d/wiki/), [import DAMOS/ASAP2 de WinOLS](https://www.evc.de/en/product/ols/damos.asp). L’atelier implémente le sous-ensemble décrit ici ; ces standards et les fonctions de WinOLS couvrent d’autres constructions.
