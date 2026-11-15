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

Les 243 cartographies de l'extrait, leurs manifestes et rapports sont versionnés dans Git. `.gitattributes` conserve les fichiers ECU octet pour octet et impose des fins de ligne LF aux sources. Le `.gitignore` exclut les archives sources `.7z`. Les données, caches et dépendances de développement sont exclus du contexte de build Docker.

## Recette serveur Podman — 13 novembre 2026

- Serveur Ubuntu 24.04, Podman 4.9.3 rootless et fournisseur `podman-compose` 1.0.6.
- Les commandes de santé `CMD` contenant des guillemets étaient mal converties par ce fournisseur. Le passage à `CMD-SHELL` a été appliqué dans `compose.podman.yaml` et les trois conteneurs sont maintenant `healthy`.
- Le catalogue était vide. L'import a créé 243 fiches, soit 999 999 641 octets, avec zéro événement Redis en attente. L'identification retrouve 183 familles proposées, 101 fichiers avec références et 22 simulations théoriques.
- Le service utilisateur `mapgarage.service` et Nginx sont activés ; `Linger=yes` conserve les services utilisateur après déconnexion SSH. Les modèles et commandes sont dans [PODMAN_SERVER.md](PODMAN_SERVER.md).
- Le port 8000 répondait localement mais était inaccessible depuis le poste de validation. Le reverse proxy HTTP sur le port 80 répond publiquement avec `/health` à 200 et les deux bases disponibles.
- Depuis le poste client : atelier, catalogue véhicules, visualiseur et analyse ECU à 200 ; fichiers statiques accessibles ; téléchargement vérifié par SHA-256 ; simulation POST avec une session CSRF neuve ; montée WebSocket Socket.IO confirmée par HTTP 101.
- Après redémarrage du service systemd, les 243 fiches, le même total d'octets et les 243 événements Redis sont conservés. Les volumes nommés existants ont été réutilisés. Le VPS n'a pas été redémarré pendant la recette.
- Les scripts `check_stack.py` et `check_inspector.py` passent sur les vrais conteneurs Podman avec l'extrait importé. Cette recette complète la suite de 95 tests précédemment validée ; elle ne constitue pas une nouvelle exécution de cette suite.
