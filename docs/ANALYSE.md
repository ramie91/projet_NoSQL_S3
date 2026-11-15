# Analyse générale — 15 octobre 2026

MapGarage est une application d'archivage et d'exploration de fichiers ECU. La structure est claire : Flask fournit les pages et les API, MongoDB conserve les métadonnées et les fichiers via GridFS, Redis Streams conserve les événements et commentaires, Socket.IO diffuse les changements. Docker Compose orchestre les trois services et leurs volumes persistants.

## Points solides

- La déduplication par SHA-256 est cohérente entre le manifeste, GridFS et les événements Redis.
- Les écritures Redis différées sont reprises par un worker. Les événements utilisent un marqueur atomique pour éviter les doublons lors d'une relance.
- Le catalogue est paginé, les filtres MongoDB échappent les expressions régulières, les POST utilisent un jeton CSRF et les fichiers téléchargés sont servis en pièces jointes.
- Les modules séparent stockage, catalogue, inférence des véhicules, validation et lecture binaire. Les tests utilisent mongomock/fakeredis ; les scripts de contrôle HTTP complètent ces tests sur les vraies bases.
- Les données de `data/ecu-sample/` et les secrets sont exclus de Git ; les données locales sont également exclues du contexte de construction Docker. Les 243 cartographies sont conservées dans les stockages locaux et déployés. Les scripts et les synthèses dans `docs/` restent versionnés.

## Problèmes constatés dans le lot fourni et corrections

Le dossier contient des archives 7z, alors que la procédure existante attendait un échantillon déjà préparé avec `manifest.json`. La documentation décrivait un ancien lot de 1 Go absent sur cette machine ; le catalogue local était vide.

La préparation est reproductible avec `docker compose --profile tools run --rm prepare-ecu`. Elle sélectionne directement un extrait plafonné dans les archives principales, conserve les originaux, vérifie les chemins et produit un manifeste dédupliqué. Un extrait existant est réutilisé. L'extraction complète et imbriquée reste une commande distincte explicite, avec reçus de reprise vérifiés, dans `scripts/extract_ecu_archives.py`.

Les anciens noms ZIP sans encodage UTF-8 sont pris en charge avec un décodage OEM de secours. Les documents Office, eux-mêmes des conteneurs ZIP, restent des annexes : leurs composants internes ne sont pas importés comme des fichiers ECU. La collecte pytest est limitée au dossier `tests/` pour ne pas parcourir la bibliothèque locale.

Le lot mélange des binaires, des définitions A2L/DAMOS, des projets WinOLS, des firmwares texte et de la documentation. Certains fichiers dépassent les 16 Mio autorisés par l'ancien import : ils auraient interrompu le traitement. L'import local accepte maintenant jusqu'à 512 Mio par fichier ; l'ajout HTTP et le visualiseur restent plafonnés à 16 Mio. Les formats sont indiqués dans le catalogue, avec téléchargement et indication d'utilisation. Le visualiseur ne propose pas de lire les définitions ou projets comme une image ECU.

Pour la démonstration, le catalogue charge uniquement un extrait reproductible d'environ 1 Go : 243 fichiers, 35 groupes de marques, alternance des formats et priorité aux modes de lecture explicitement indiqués. Les fichiers générés hors extrait ont ensuite été supprimés après vérification des données retenues, libérant environ 35 Go. Les archives originales restent présentes. Compose prépare désormais directement un extrait plafonné et réutilise immédiatement un extrait existant.

Le lecteur d'archives reconnaît également le 7z par signature. Le classement par marque prend en compte les nouvelles marques du lot et sa version de migration est partagée avec le stockage, sans constante dupliquée.

## Limites fonctionnelles

Les vues 2D/3D décodent une zone d'octets choisie manuellement. Elles n'identifient pas les tables d'injection, de turbo ou de couple. Le classement marque/modèle et le type BDM/OBD restent des inférences de nom ou de dossier. La plupart des nouveaux noms ne précisent pas le mode de lecture : conserver « non précisé » évite d'inventer cette information.

Les A2L/DAMOS sont conservés et téléchargeables. L'application n'analyse pas encore leurs descriptions et ne vérifie pas leur correspondance aux firmwares. De même, les formats Intel HEX / S-record doivent être convertis avec leurs adresses avant une lecture comme image mémoire ; les projets OLS nécessitent un outil compatible. Les courbes moteur de démonstration restent fictives et indépendantes des fichiers importés.

Une fiche d'identification relève maintenant les familles et références ECU dans les noms et des fenêtres du contenu, avec emplacement et provenance. Les A2L apportent des indices `ECU`/`EPK`, sans décodage de leurs tables. Des courbes théoriques peuvent être simulées depuis une puissance nominale déclarée et des hypothèses génériques visibles, des paramètres manuels ou des valeurs constructeur sourcées. Elles sont distinguées des mesures et ne prédisent aucun gain de reprogrammation. La méthode et ses limites sont détaillées dans `ECU_IDENTIFICATION.md`.

## Points à prévoir pour une utilisation plus large

La persistance MongoDB et Redis est éventuelle, sans transaction distribuée. Un arrêt brutal entre la création d'un blob GridFS et celle de ses métadonnées peut laisser un blob orphelin ; une tâche de rapprochement pourrait les identifier. Les volumes assurent la persistance locale, pas la sauvegarde.

L'application convient à un catalogue local ou une démonstration collaborative. Pour un service public durable, les prochains chantiers sont l'authentification, les permissions, la limitation des requêtes et les sauvegardes. Une `SECRET_KEY` fixe configurée dans `.env` évite aussi l'invalidation des sessions à chaque redémarrage.

L'inférence des véhicules ne conserve qu'un classement par contenu unique. Un même binaire présent pour plusieurs véhicules est dédupliqué en une fiche ; un futur modèle séparant le contenu et ses différentes provenances permettrait de conserver toutes ces associations dans la navigation.

Les mesures du lot traité et les vérifications réelles sont consignées dans `ecu-sample-summary.json` et `VALIDATION.md`.
