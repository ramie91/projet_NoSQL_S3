# Vérification de MapGarage — 15 octobre 2026

## Contrôles de la codebase

- **95 tests réussis** dans un conteneur Python 3.13 avec libarchive, mongomock et fakeredis.
- Ruff : imports, erreurs courantes et formatage Python conformes.
- Prettier : JavaScript, CSS et templates HTML conformes ; bibliothèque Socket.IO tierce exclue.
- Syntaxe des quatre scripts JavaScript et `git diff --check` vérifiés.
- Instantanés des milestones vérifiés indépendamment : 42, 67 puis 95 tests. Les 243 blobs ECU versionnés ont été relus depuis Git et validés par SHA-256 ; l'export Git de fichiers A2L, HEX et BIN conserve également leurs octets.
- Commandes CLI séparées des routes HTTP ; validation des commentaires centralisée ; publication Redis dédupliquée partagée entre courbes et fichiers ECU.
- Utilitaires communs de préparation : chemins portables, décodage des noms d'archives, SHA-256, limites d'extrait et remplacement atomique des manifestes.

Les tests couvrent les API, le CSRF, les commentaires et rooms Socket.IO, GridFS, les filtres, la déduplication, la reprise Redis et les imports. Ils couvrent également les chemins d'archives dangereux, noms OEM, plafonds de décompression, nettoyage borné, identification ECU et cohérence physique des simulations.

## Extrait et identification ECU

- Catalogue local : **243 fichiers, 999 999 641 octets**, issus de 35 groupes de provenance.
- Formats : 39 binaires accessibles au visualiseur, 96 définitions/descriptions, 49 firmwares texte et 59 projets propriétaires.
- Identification : 183 familles proposées, dont 108 par nom/chemin et 75 avec indices dans le contenu ; 47 inconnus et 13 cas contradictoires. 101 fichiers contiennent au moins une référence relevée.
- 22 fichiers permettent une simulation automatique selon une puissance nominale déclarée et des hypothèses génériques. Les calculs puissance/couple respectent la relation physique sur chaque point ; aucune performance n'est présentée comme mesurée ou décodée du firmware.
- Les références constructeur Golf VII GTI restent des candidates de version, sans correspondance HW/SW validée. Les paramètres incohérents et références hors véhicule sont rejetés.
- Les 38 archives originales sont conservées. Les fichiers décompressés hors extrait ont été supprimés après vérification SHA-256 des données retenues : 34 976 911 254 octets libérés.
- `prepare-ecu` réutilise l'extrait existant ; une nouvelle préparation extrait uniquement la sélection plafonnée. L'ancien inventaire complet est conservé dans `source-inventory.json` à titre historique, avec des chemins qui ne sont plus tous présents.

## Vérifications avec les bases réelles

Les contrôles Docker/HTTP utilisent MongoDB et Redis locaux, en complément des tests avec bases simulées :

```sh
docker compose config --quiet
docker compose up --build -d --wait
docker compose exec -T app python scripts/check_stack.py --manifest /data/ecu/sample-manifest.json
docker compose exec -T app python scripts/check_inspector.py --manifest /data/ecu/sample-manifest.json
docker compose exec -T app flask --app app identify-ecu
```

Ces contrôles vérifient l'état des bases, les totaux du manifeste, un ajout répété sans doublon, le SHA-256 du téléchargement, les filtres Volkswagen/Golf et le décodage indépendant de 256 valeurs binaires. Les formats d'archives absents de l'extrait sont signalés comme ignorés. Les trois services ont été reconstruits ou redémarrés et sont healthy après le nettoyage.

Les vérifications précédentes ont également confirmé la conservation des données après redémarrage, les téléchargements des quatre catégories d'actifs, et une simulation HTTP avec une session CSRF neuve.

## Limites et rapports

La recette visuelle des nouvelles pages n'a pas été automatisée : aucun navigateur CUA n'est connecté. Les pages HTML, API et calculs ont été vérifiés. Une panne brutale de l'hôte n'a pas été simulée. La CI GitHub Actions est configurée ; son exécution distante et le déploiement VPS restent distincts des vérifications locales.

- [Synthèse du lot](ecu-sample-summary.json)
- [Synthèse d'identification](ecu-identification-summary.json)
- [Méthode ECU et limites des courbes](ECU_IDENTIFICATION.md)
- [Milestones et chronologie Git](MILESTONES.md)
- Rapport détaillé local : `data/ecu-sample/ecu-analysis-report.json`.

Lors de cette recette initiale, les 243 cartographies de l'extrait, leurs manifestes et rapports étaient versionnés dans Git. Depuis le 15 novembre 2026, tout `data/ecu-sample/` est retiré du suivi et ignoré ; les données locales, S3 et GridFS sont conservées. Les anciens commits gardent l'extrait historique. Les données, caches et dépendances de développement restent exclus du contexte de build Docker.

## Recette serveur Podman — 13 novembre 2026

- Serveur Ubuntu 24.04, Podman 4.9.3 rootless et fournisseur `podman-compose` 1.0.6.
- Les commandes de santé `CMD` contenant des guillemets étaient mal converties par ce fournisseur. Le passage à `CMD-SHELL` a été appliqué dans `compose.podman.yaml` et les trois conteneurs sont maintenant `healthy`.
- Le catalogue était vide. L'import a créé 243 fiches, soit 999 999 641 octets, avec zéro événement Redis en attente. L'identification retrouve 183 familles proposées, 101 fichiers avec références et 22 simulations théoriques.
- Le service utilisateur `mapgarage.service` et Nginx sont activés ; `Linger=yes` conserve les services utilisateur après déconnexion SSH. Les modèles et commandes sont dans [PODMAN_SERVER.md](PODMAN_SERVER.md).
- Le port 8000 répondait localement mais était inaccessible depuis le poste de validation. Le reverse proxy HTTP sur le port 80 répond publiquement avec `/health` à 200 et les deux bases disponibles.
- Depuis le poste client : atelier, catalogue véhicules, visualiseur et analyse ECU à 200 ; fichiers statiques accessibles ; téléchargement vérifié par SHA-256 ; simulation POST avec une session CSRF neuve ; montée WebSocket Socket.IO confirmée par HTTP 101.
- Après redémarrage du service systemd, les 243 fiches, le même total d'octets et les 243 événements Redis sont conservés. Les volumes nommés existants ont été réutilisés. Le VPS n'a pas été redémarré pendant la recette.
- Les scripts `check_stack.py` et `check_inspector.py` passent sur les vrais conteneurs Podman avec l'extrait importé. Cette recette complète la suite de 95 tests précédemment validée ; elle ne constitue pas une nouvelle exécution de cette suite.

## Stockage S3 et migration — 15 novembre 2026

- **105 tests passent sous Linux** dans un conteneur Python 3.13 isolé, dont dix tests S3 : lecture séquentielle et Range, écriture conditionnelle, déduplication, erreurs, migration avec contrôle d'intégrité et retour GridFS. Ruff et son formatage passent ; les fichiers web passent Prettier. Les deux fichiers Compose sont valides.
- Bucket privé `mapgarage-ecu-20261113-7d9c2a`, région `eu-north-1`, avec préfixe `cartos/`. L'utilisateur IAM `mapgarage-s3` possède uniquement la politique [s3-policy.json](../deploy/aws/s3-policy.json), sans accès console ni droit de suppression. Les identifiants sont conservés dans la configuration privée et exclus de Git et du contexte de build.
- Migration réelle : **243 objets, 999 999 641 octets**. Chaque objet a été relu intégralement depuis S3 et validé par taille et SHA-256 avant la bascule de son pointeur MongoDB. Une première migration limitée à un fichier a aussi été vérifiée par téléchargement HTTP avant la migration complète.
- Les 243 `file_id` originaux sont identiques au point de retour, et les 243 copies GridFS sont toujours présentes. Le catalogue conserve 243 fiches et Redis conserve 243 événements. La relance en mode simulation ne trouve plus aucun fichier à migrer ; le retour GridFS en mode simulation sélectionne 243 copies.
- Le VPS utilise `ECU_STORAGE_BACKEND=s3` pour les nouveaux uploads. Après recréation de l'application puis redémarrage du service systemd, `/health` retourne `mongodb`, `redis` et `s3` à `true`.
- `check_stack.py` et `check_inspector.py` passent sur la pile réelle : téléchargement SHA-256, ajout répété dédupliqué, filtres véhicule et décodage indépendant de 256 valeurs d'un binaire lu dans S3.
- Depuis le poste client : pages et fichiers statiques accessibles, téléchargement SHA-256 valide, simulation POST avec une session CSRF neuve et montée WebSocket HTTP 101. La liste du bucket et le téléchargement direct d'un objet S3 refusent l'accès anonyme avec HTTP 403.
- Le point de retour privé du serveur conserve le code, la configuration, le catalogue avant migration et l'image précédente. Les volumes MongoDB et Redis n'ont pas été remplacés. Le VPS n'a pas été redémarré ; le redémarrage vérifié est celui du service systemd.

La procédure de secours est [documentée](S3_STORAGE.md). Les copies GridFS concernent les fichiers migrés ; les nouveaux fichiers envoyés directement dans S3 n'ont pas de copie GridFS automatique. Le retour réel sur le VPS n'a pas été déclenché après migration ; son contrôle d'intégrité et sa bascule sont couverts par les tests automatisés, et sa sélection a été vérifiée sur le catalogue réel.
