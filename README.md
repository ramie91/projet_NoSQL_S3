# MapGarage

Application NoSQL pour archiver des lectures ECU, explorer leurs tables avec une définition A2L, consulter les DTC déclarés et comparer des courbes moteur de référence.

**Python 3.13 · Flask · Flask-SocketIO · MongoDB/GridFS · S3 optionnel · Redis Streams**

Dépôt : [ramie91/projet_NoSQL_S3](https://github.com/ramie91/projet_NoSQL_S3). Application déployée : [http://43.131.0.138/](http://43.131.0.138/).

## Lancement

Prérequis : Docker Engine / Docker Desktop démarré et Docker Compose.

```sh
git clone -c core.longpaths=true https://github.com/ramie91/projet_NoSQL_S3.git
cd projet_NoSQL_S3
docker compose up --build -d
```

Ouvrir **http://localhost:8000**. Les trois conteneurs sont nommés `mapgarage-app-1`, `mapgarage-mongodb-1` et `mapgarage-redis-1`. Le nom du projet Compose est fixé à `mapgarage`.

```sh
docker compose ps
docker compose logs -f app
```

Le clone active les chemins longs sous Windows. Les sources utilisent des fins de ligne LF. Les cartographies et leurs manifestes restent dans les données locales ou déployées ; ils ne sont plus fournis avec le clone.

Sans import de l'échantillon, le catalogue démarre vide. Le formulaire « Ajouter une lecture ECU » permet d'enregistrer un fichier et son type de lecture. Le bouton « Ajouter les deux cartos de démo » crée deux courbes fictives pour tester la comparaison et les commentaires.

## Lancement avec Podman

Le fichier autonome [compose.podman.yaml](compose.podman.yaml) lance l'application, MongoDB et Redis, avec leurs volumes persistants. Il utilise des images qualifiées, un montage partagé `:z` pour SELinux et `keep-id:uid=1000,gid=1000` pour que l'application et la préparation accèdent aux fichiers de l'utilisateur en mode sans privilèges. Le Dockerfile fixe l'utilisateur `garage` à cet UID/GID. Voir la [documentation des volumes et espaces utilisateur Podman](https://docs.podman.io/en/stable/markdown/podman-run.1.html).

Prérequis : Podman démarré et un fournisseur Compose installé. Dans Podman Desktop : **Settings → Resources → Compose → Setup** ([documentation officielle](https://podman-desktop.io/docs/compose/setting-up-compose)). Sur Windows/macOS, démarrer aussi la machine Podman ; si aucune machine n'existe encore, la créer avec `podman machine init`, puis lancer `podman machine start`.

Depuis la racine du projet :

```sh
podman compose -f compose.podman.yaml config
podman compose -f compose.podman.yaml up --build -d mongodb redis app
podman compose -f compose.podman.yaml ps
podman compose -f compose.podman.yaml logs -f app
```

Ouvrir **http://localhost:8000**. Les variables de `.env.example` restent utilisables dans `.env`. Pour faire tourner Docker et Podman simultanément, attribuer un autre `APP_PORT` à l'une des piles. Les volumes MongoDB et Redis sont propres à chaque moteur ; le catalogue Podman se remplit avec l'import ci-dessous.

Préparer l'extrait plafonné à 1 Go puis l'importer :

```sh
podman compose -f compose.podman.yaml --profile tools run --rm prepare-ecu
podman compose -f compose.podman.yaml exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json
podman compose -f compose.podman.yaml exec -T app flask --app app identify-ecu
```

La préparation réutilise immédiatement un extrait déjà présent. L'application monte les données en lecture seule ; le service ponctuel de préparation peut y écrire. Pour arrêter la pile en conservant les données :

```sh
podman compose -f compose.podman.yaml down
```

Le démarrage a été validé sur Ubuntu 24.04 avec Podman 4.9.3 et `podman-compose` 1.0.6. Les sondes utilisent `CMD-SHELL` pour préserver les guillemets avec cette version du fournisseur. Les services sont nommés explicitement dans la commande de lancement, car cette ancienne version ne respecte pas toujours les profils.

Pour un serveur accessible en HTTP et un démarrage automatique après déconnexion SSH : [déploiement Podman avec systemd et Nginx](docs/PODMAN_SERVER.md).

Pour stocker les cartographies dans un bucket privé avec un accès IAM dédié, migrer les fichiers et conserver les copies GridFS en secours : [installation S3](docs/S3_STORAGE.md). Le stockage GridFS reste utilisé par défaut ; MongoDB et Redis restent nécessaires en mode S3.

## Fonctionnalités

- Catalogue de fichiers ECU et d'archives, recherche paginée par nom ou provenance, filtres Full BDM / BDM / OBD / non précisé.
- Détails : taille, SHA-256, provenance, date, état de synchronisation Redis et en-tête binaire.
- Ajout de fichiers via un formulaire (512 octets à 16 Mo), téléchargement du contenu original et déduplication par SHA-256.
- Ajout de courbes JSON, comparaison puissance / couple entre deux versions de la même voiture, commentaires persistants et temps réel.
- Reprise des événements Redis en attente après une panne et récupération des commentaires lors d'une reconnexion.
- Fiche « ID ECU & courbes théoriques » : indices de famille, HW/SW, références et emplacements ; simulations avec source et hypothèses visibles, export JSON lié au SHA-256.
- Atelier **Calibration & DTC** : images mémoire BIN / Intel HEX / Motorola S-record, sous-ensemble A2L, cartes nommées avec axes et unités, comparaison point par point et exports JSON/CSV avec provenance.
- Catalogues de DTC directement déclarés dans les ODX et lecture des constantes OBD16 des paires Bosch couvertes par un profil vérifié. Aucun défaut véhicule ni état d’activation n’est déduit de ces fichiers.

L'identification et les modèles de courbes sont décrits dans [docs/ECU_IDENTIFICATION.md](docs/ECU_IDENTIFICATION.md). Une puissance indiquée dans un nom ne suffit pas à retrouver la courbe réelle : les estimations automatiques restent explicitement génériques et non mesurées.

Ouvrir **http://localhost:8000/calibration** pour les cartes décrites par un A2L et les descriptions diagnostic. Le [guide de l’atelier](docs/CALIBRATION_WORKBENCH.md) précise les formats couverts, les preuves EPK, les limites, les paires de référence et la procédure de validation. Une courbe de calibration extraite conserve sa fonction et son unité déclarées ; elle ne constitue pas une mesure de puissance moteur.

Les types de lecture des fichiers importés sont indiqués par les noms / chemins ; ceux des uploads sont déclarés. Ils ne constituent pas une validation du contenu ECU. Les archives d'origine sont conservées sur disque ; le visualiseur peut aussi lire en mémoire un fichier contenu dans un ZIP, RAR ou 7z de 16 Mio maximum. Le visualiseur lit les zones binaires en 2D/3D avec des paramètres manuels ; il ne décode pas les formats ECU propriétaires et ne déduit pas de courbe de puissance d'un binaire. Les courbes fournies pour la démonstration sont explicitement fictives.

## Architecture et persistance

```text
Navigateur : HTML/CSS/JavaScript + client Socket.IO local
                         │ HTTP + Socket.IO
                         ▼
            Flask / Flask-SocketIO / Gunicorn
              │           │                │
              ▼           ▼                ▼
      MongoDB + GridFS   S3 privé     Redis Streams + AOF
     catalogue / copies  blobs ECU   événements / commentaires
                         optionnel
```

`compose.yaml` orchestre trois conteneurs, avec deux volumes persistants. Les ports des bases ne sont pas publiés. L'application est liée à `127.0.0.1:8000` par défaut.

| Stockage | Données |
| --- | --- |
| MongoDB `mapgarage.ecu_maps` | Métadonnées, SHA-256 et état de synchronisation des fichiers ECU |
| MongoDB `ecu_blobs.files` / `ecu_blobs.chunks` | Contenus binaires GridFS |
| S3 privé, préfixe `cartos/` (optionnel) | Contenus ECU adressés par SHA-256 ; pointeurs conservés dans MongoDB |
| MongoDB `mapgarage.cartos` | Voiture, version et points de courbes JSON |
| MongoDB `mapgarage.ecu_calibration_links` | Historique des associations firmware/A2L, réglages d’adresses et preuves EPK |
| Redis `mapgarage:events` | Événements `ecu_imported`, `carto_created`, `comment_added` |
| Redis `mapgarage:comments:<UUID>` | Commentaires des courbes |
| Redis `mapgarage:ecu:<SHA256>:imported` | Marqueur de déduplication de l'événement ECU |

Chaque ajout de fichier écrit son contenu dans GridFS ou S3 selon la configuration, ses métadonnées dans MongoDB, puis son événement dans Redis. Les courbes JSON restent dans MongoDB. Le serveur retourne HTTP 201 pour une création complète, HTTP 200 pour un fichier déjà présent et HTTP 202 si le fichier et ses métadonnées sont conservés mais que l'événement Redis est en attente. Un worker réessaie toutes les cinq secondes. Événement et marqueur sont écrits atomiquement dans Redis avec WATCH/MULTI.

C'est une synchronisation éventuelle, pas une transaction distribuée entre les bases. Un fichier et ses métadonnées sont également deux écritures distinctes : le code nettoie le blob GridFS en cas d'échec des métadonnées ou de concurrence ; un arrêt brutal entre ces étapes peut laisser un blob orphelin. En mode S3, un objet partagé n'est pas supprimé après un échec MongoDB et peut également rester orphelin. La déduplication de nouvelles tentatives est basée sur le SHA-256.

Redis utilise `appendonly yes`, `appendfsync everysec` et un volume. Un redémarrage normal conserve les données ; une panne brutale de l'hôte peut perdre environ une seconde d'écritures Redis avec cette politique. Les volumes ne remplacent pas les sauvegardes.

## Préparer les archives ECU locales

Déposer les archives `.7z` dans `data/ecu-sample/`. Le lot fourni contient 38 archives, avec 3 710 fichiers et environ 25,9 Go avant décompression des archives imbriquées. Pour la démo, **seul un extrait de 243 fichiers, 999 999 641 octets, issu de 35 groupes de marques est importé**. Le bilan est dans `docs/ecu-sample-summary.json` et l'analyse générale dans [docs/ANALYSE.md](docs/ANALYSE.md).

```sh
docker compose build app
docker compose --profile tools run --rm prepare-ecu
docker compose up -d --wait
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json
```

Le service ponctuel `prepare-ecu` prépare directement un extrait plafonné à environ 1 Go, sans écrire toute la bibliothèque décompressée. Il réutilise immédiatement un `sample-manifest.json` existant si ses fichiers et tailles sont présents. Lors d'une nouvelle préparation, il sélectionne des formats ECU de 512 octets à 16 Mio en alternant archives et formats. Les archives d'origine restent intactes. Pour choisir une autre limite sur un dossier neuf :

```sh
docker compose --profile tools run --rm prepare-ecu --directory /data/ecu --target-bytes 100000000
```

`manifest.json` et `sample-manifest.json` décrivent désormais le même extrait, sa provenance et ses SHA-256. Les fichiers décompressés hors extrait ont été supprimés après vérification des données conservées : **environ 35 Go libérés**. Le dossier `files/` contient environ 1 Go de données. Les archives `.7z` originales restent présentes ; `source-inventory.json` conserve l'ancien inventaire complet à titre historique, avec des chemins qui ne sont plus tous présents.

Les A2L pris en charge peuvent être associés aux lectures BIN ou aux images reconstruites depuis Intel HEX / Motorola S-record dans l’atelier de calibration. Celui-ci contrôle les adresses, les dispositions, les axes et les conversions avant de lire une table ; les éléments non couverts sont signalés. Les formats propriétaires `.dam`, `.ols`, `.kp` et `.BdmToGo` restent téléchargeables sans import de leurs structures. Le visualiseur binaire manuel conserve son accès aux binaires et archives compatibles de 16 Mio maximum. L’ajout depuis le navigateur et les sources de l’atelier restent limités à 16 Mio.

Pour réduire un extrait existant, le sélecteur peut travailler sur son manifeste sans recopier les fichiers. Le nettoyage du dossier généré vérifie d'abord tous les SHA-256 à conserver et laisse les archives originales intactes :

```sh
python scripts/select_ecu_manifest.py --manifest data/ecu-sample/manifest.json --target-bytes 100000000
python scripts/prune_ecu_sample.py --directory data/ecu-sample
```

`cleanup-report.json` indique la place libérée. `preparation-report.json` conserve le bilan historique de l'extraction complète ; deux RAR Renault protégés avaient été laissés hors extrait. Les anciens reçus d'extraction complète ont été retirés après le nettoyage. `scripts/extract_ecu_archives.py` reste disponible pour une extraction complète explicite, mais Compose utilise maintenant `scripts/prepare_ecu_excerpt.py`.

**Tout le dossier `data/ecu-sample/` est exclu de Git**, y compris les cartographies, archives, manifestes et rapports générés. Les synthèses présentes dans `docs/` et les scripts de préparation restent versionnés. Le dossier `data/` est également exclu du contexte de build Docker. L'application monte les données locales en lecture seule dans `/data/ecu` ; seul le service de préparation peut y écrire.

Après clonage, fournir les archives locales et préparer l'extrait avant d'importer `sample-manifest.json`. Le catalogue S3 déployé conserve ses fichiers dans le bucket et ses métadonnées dans MongoDB ; une nouvelle installation doit aussi restaurer ces métadonnées pour réutiliser ce catalogue. Le retrait du suivi Git conserve les données locales et déployées ; les anciens commits contiennent encore l'extrait historique.

Pour réimporter un manifeste existant :

```sh
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json
```

Le SHA-256 et la taille sont vérifiés avant chaque écriture. L'import se fait explicitement, pas au démarrage. Une relance ne duplique ni les contenus ni les événements. Pour un contrôle rapide :

```sh
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json --limit 10
```

L'ancien script `scripts/prepare_ecu_sample.py` reste disponible pour sélectionner un échantillon plafonné depuis une bibliothèque déjà décompressée, vers un dossier de destination vide distinct.

## Constater la persistance dans deux terminaux

### Terminal MongoDB

```sh
docker compose exec mongodb mongosh mapgarage
```

Puis :

```javascript
db.ecu_maps.countDocuments({})
db.ecu_maps.findOne({}, { _id: 0, file_id: 0 })
db.ecu_blobs.files.countDocuments({})
db.cartos.find({}, { _id: 0, id: 1, name: 1, redis_synced: 1 })
```

### Terminal Redis

```sh
docker compose exec redis redis-cli
```

Puis :

```text
XLEN mapgarage:events
XREVRANGE mapgarage:events + - COUNT 5
XRANGE mapgarage:comments:REMPLACER_PAR_UUID - +
CONFIG GET appendonly
CONFIG GET appendfsync
```

### Redémarrage

```sh
docker compose down
docker compose up -d --wait
```

Retrouver les fichiers, les cartographies et les commentaires. **`docker compose down -v` supprime les volumes et leurs données.**

### Panne Redis

```sh
docker compose stop redis
```

Ajouter une courbe ou un fichier depuis le formulaire : l'enregistrement reste en attente après l'écriture MongoDB. Puis :

```sh
docker compose start redis
```

Le worker termine la synchronisation et l'interface actualise l'état. `/health` retourne 503 tant que l'une des bases est indisponible.

## Temps réel

Ouvrir la même courbe dans deux fenêtres. Un commentaire envoyé depuis l'une apparaît dans l'autre. Chaque connexion rejoint une room Socket.IO par UUID. Les commentaires sont sauvegardés avant leur diffusion. La reconnexion recharge les commentaires manqués.

Les notifications de création de courbes et d'import ECU sont globales. Redis sert aussi de bus Socket.IO entre le serveur Gunicorn et la commande CLI d'import. Un rafraîchissement toutes les quinze secondes récupère les états de synchronisation et les notifications éventuellement manquées.

Le client Socket.IO est fourni dans le dépôt avec sa licence ; les graphiques sont des SVG générés localement, sans CDN requis à l'exécution.

## Développement et qualité du code

Le code Python suit la configuration [ruff.toml](ruff.toml). Prettier formate les fichiers JavaScript, CSS et HTML ; Node.js est utilisé uniquement pour ces outils de développement.

| Emplacement | Rôle |
| --- | --- |
| `mapgarage/__init__.py` | Fabrique Flask, API des courbes et commentaires, synchronisation différée |
| `mapgarage/ecu.py`, `cli.py` | Catalogue et téléchargements HTTP ; import et réindexation en CLI |
| `mapgarage/storage.py`, `s3.py` | Catalogue MongoDB, contenus GridFS/S3, associations de calibration, Redis et publication sans doublons |
| `mapgarage/validation.py` | Validation des courbes et commentaires |
| `mapgarage/assets.py`, `vehicles.py`, `identification.py` | Formats, classement véhicule et indices d'identité ECU |
| `mapgarage/binary.py`, `performance.py` | Lecture binaire et modèle de courbes théoriques |
| `mapgarage/inspector.py`, `analysis.py` | API et pages du visualiseur et de l'analyse ECU |
| `mapgarage/memory.py` | Images mémoire BIN / Intel HEX / S-record, checksums des records, segments et lectures bornées |
| `mapgarage/calibration.py`, `calibration_profiles.py` | Sous-ensemble A2L, décodage de paramètres/axes/conversions et paires de référence par SHA-256 |
| `mapgarage/calibration_web.py` | Atelier de calibration, contrôle EPK, cache d’analyse, recherche, comparaison et exports |
| `mapgarage/diagnostics.py` | Catalogue DTC ODX avec `defusedxml` et affichage OBD16 réservé aux profils appropriés |
| `scripts/ecu_files.py` | Chemins portables, contrôles SHA-256 et écriture des manifestes partagés |
| `tests/` | Tests métier, API, stockage et préparation des extraits |

Après installation de `requirements-dev.txt` et de Node.js :

```sh
python -m ruff check .
python -m ruff format --check .
npm ci
npm run format:check
```

Pour appliquer le formatage : `python -m ruff format .` et `npm run format`. Les dossiers `data/`, `work/` et les bibliothèques JavaScript tierces sont exclus des outils concernés.

## Tests

Windows PowerShell :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Linux :

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Les tests avec mongomock/fakeredis couvrent les doubles écritures, les rooms Socket.IO, la validation, le CSRF, GridFS, les téléchargements, la reprise Redis, la déduplication et la sécurité des chemins du manifeste. Les nouveaux tests couvrent aussi les formats mémoire, le sous-ensemble A2L, les conversions, le catalogue DTC et les API de l’atelier ; leurs fixtures synthétiques ne nécessitent pas les cartographies locales.

Vérification HTTP de vrais conteneurs avec l'échantillon importé :

```sh
docker compose exec -T app python scripts/check_stack.py --manifest /data/ecu/sample-manifest.json
```

Cette commande vérifie les bases, recharge un fichier déjà importé sans doublon, contrôle son téléchargement par SHA-256 et compare le total du catalogue au manifeste. Sans `--manifest`, elle utilise une petite fixture binaire de test identifiée comme telle.

GitHub Actions contrôle les imports et le formatage, exécute les tests, valide le Compose, construit les images et lance cette vérification HTTP sur des conteneurs réels.

## Déploiement actuel sur le VPS

L'application est déployée sur **[http://43.131.0.138/](http://43.131.0.138/)**. L'[atelier Calibration & DTC](http://43.131.0.138/calibration) est accessible sur la même instance.

Le déploiement validé utilise Ubuntu 24.04, Podman 4.9.3 en mode sans privilèges et `podman-compose` 1.0.6 avec [compose.podman.yaml](compose.podman.yaml). Les trois conteneurs sont `mapgarage_app_1`, `mapgarage_mongodb_1` et `mapgarage_redis_1`. Nginx reçoit les requêtes HTTP sur le port 80 et les transmet à l'application sur `127.0.0.1:8000`, y compris les connexions WebSocket.

Le service utilisateur systemd `mapgarage.service`, avec `linger` activé, assure le démarrage automatique et le fonctionnement après déconnexion SSH. MongoDB conserve les métadonnées, les courbes et les copies GridFS du lot migré ; Redis conserve les événements et commentaires. Les contenus ECU sont lus depuis le bucket S3 privé et les copies GridFS du lot migré restent disponibles en secours. Les procédures sont dans [PODMAN_SERVER.md](docs/PODMAN_SERVER.md) et [S3_STORAGE.md](docs/S3_STORAGE.md).

Vérification publique du **20 novembre 2026** : l'atelier répond en HTTP 200 et [`/health`](http://43.131.0.138/health) retourne :

```json
{"mongodb": true, "redis": true, "s3": true}
```

Les accès SSH et les identifiants AWS sont conservés dans la configuration privée. Un clone neuf fonctionne par défaut avec GridFS, sans compte AWS ni cartographies privées ; les formulaires et les courbes de démonstration permettent de vérifier MongoDB et Redis.

### Déployer une autre instance avec Docker

1. Installer Docker et son plugin Compose sur le VPS, puis cloner le dépôt.
2. Copier `.env.example` vers `.env`.
3. Générer une clé avec `python3 -c "import secrets; print(secrets.token_hex(32))"` et la renseigner dans `SECRET_KEY`.
4. Pour une démonstration par IP, mettre `APP_BIND=0.0.0.0`, lancer `docker compose up --build -d` et ouvrir le port TCP 8000 dans le pare-feu du VPS et de l'hébergeur. Adresse : `http://IP_DU_SERVEUR:8000`.
5. Pour un domaine HTTPS, garder `APP_BIND=127.0.0.1`, utiliser un reverse proxy sur l'hôte et mettre `COOKIE_SECURE=true`. Exemple Caddyfile :

```text
cartos.votre-domaine.fr {
    reverse_proxy 127.0.0.1:8000
}
```

Pointer le DNS vers le VPS et ouvrir les ports 80/443. Le proxy doit prendre en charge les WebSockets. Gunicorn utilise un worker et seize threads : ne pas augmenter le nombre de workers sans adapter la coordination Socket.IO.

Cette version est collaborative et publique, sans comptes utilisateurs ni limitation de débit. Pour une exposition durable, ajouter ces contrôles ou protéger l'accès via le reverse proxy. Les POST utilisent un jeton CSRF ; les textes sont rendus avec `textContent` et les tailles de requêtes sont limitées. Les fichiers sont servis en pièces jointes et ne sont jamais exécutés. Les membres ZIP/RAR sont décompressés en mémoire, sans extraction dans le système de fichiers.

## Historique des milestones

1. `80a4385` — Infrastructure Docker, MongoDB, Redis et volumes.
2. `79b63c2` — API Flask, Socket.IO et double persistance.
3. `6350d2b` — Interface, courbes comparatives et commentaires.
4. `e2a2dc7` — Catalogue ECU, GridFS, import et échantillonnage.
5. `04fc12c` — Vérification de la pile réelle, CI et documentation de déploiement.
6. `332a4db` — Navigation par marque et modèle.
7. `bec44c9` — Visualiseur binaire 2D, tables et 3D.
8. `dbcb134` — Documentation du classement et des limites d'interprétation.

Les étapes historiques (extrait ECU, formats, identification, qualité du code et Podman) sont détaillées dans [docs/MILESTONES.md](docs/MILESTONES.md), avec leurs commits et la distinction entre dates d'auteur reconstituées et dates d'enregistrement réelles.

Afficher l'historique : `git log --oneline --reverse`.

## Dépôt GitHub

Le projet est publié sur [github.com/ramie91/projet_NoSQL_S3](https://github.com/ramie91/projet_NoSQL_S3), sur la branche `main`. Le clonage ci-dessus configure automatiquement ce dépôt comme remote `origin`. Pour publier de nouveaux commits :

```sh
git push origin main
```

Les fichiers `.env`, les identifiants AWS et `data/ecu-sample/` sont exclus du suivi Git.

Le calendrier annoncé par le sujet prévoit une remise le **13 novembre** et une soutenance le **19 novembre**. L'atelier de calibration et sa recette en production ont été ajoutés le **17 novembre 2026**, après la date de remise annoncée. La démonstration peut montrer le catalogue réel, l'ajout d'un fichier ou d'une courbe, les deux terminaux de stockage, un redémarrage et les commentaires en direct.

## Documentation technique

- [Déploiement Flask-SocketIO](https://flask-socketio.readthedocs.io/en/latest/deployment.html)
- [GridFS avec PyMongo](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/crud/gridfs/)
- [Redis Streams](https://redis.io/docs/latest/develop/use-cases/streaming/)
- [Persistance Redis](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

## Navigation marque → modèle

Ouvrir **http://localhost:8000/vehicles** ou cliquer sur « Marques & modèles » dans la navigation.

1. Choisir une marque : la liste des modèles disponibles se charge avec le nombre de fichiers.
2. Choisir un modèle, puis éventuellement un type de lecture ou un texte de recherche.
3. Cliquer sur « Ouvrir le visualiseur » pour consulter les octets d'un binaire compatible, ou télécharger une définition / un projet pour l'utiliser avec son outil.

Les noms des marques sont normalisés (VW et Volkswagen, par exemple). Le classement est inféré des dossiers et des noms, avec priorité aux dossiers. Les données ambiguës restent dans les catégories « Marque non identifiée » et « Modèle non identifié ». Il s'agit d'une aide au classement, pas d'une validation de compatibilité avec un véhicule.

L'index des fichiers existants est mis à jour automatiquement au démarrage. Pour le relancer manuellement :

```sh
docker compose exec -T app flask --app app index-vehicles
```

API : `GET /api/ecu/vehicles` pour les marques, `GET /api/ecu/vehicles?make=Volkswagen` pour les modèles et `GET /api/ecu?make=Volkswagen&model=Golf` pour les fichiers.

## Visualiseur binaire inspiré des vues WinOLS

Depuis un fichier, ouvrir **`/ecu/<SHA256>`**. Le contenu est chargé depuis GridFS ou S3 selon son pointeur de stockage. Cette vue conserve ses paramètres manuels ; l’atelier sémantique est accessible séparément par **Calibration & DTC**.

- Détection ZIP/RAR/7z par signature, même si le nom porte une extension `.ori`. Sélection d'un fichier contenu dans l'archive ; les membres sont lus en mémoire.
- Adresse en décimal ou hexadécimal (`0x…`), formats 8/16/32 bits signés ou non signés et float32, ordre little/big-endian.
- Dimensions manuelles, facteur multiplicatif et décalage. Jusqu'à 4 096 valeurs, 64 lignes et 512 colonnes.
- Courbe 2D selon la position en mémoire, tableau coloré et surface 3D avec rotation. Aperçu hexadécimal et déplacement à la zone précédente / suivante.
- Export et import JSON des paramètres de lecture, liés au SHA-256 du conteneur et de la source. Ces JSON décrivent une vue manuelle, pas un fichier A2L/DAMOS ni un export WinOLS compatible.

Les vues utilisent les valeurs réellement décodées. **Sans définition adaptée, elles ne portent aucune identification automatique de table d'injection, de pression turbo, de couple ou de régime moteur.** Les indices de ligne / colonne sont les axes par défaut. Facteur et décalage sont choisis par l'utilisateur ; aucune unité physique n'est validée. Une courbe de puissance moteur ne peut pas être déduite de cette simple lecture.

Les noms `.BdmToGo`, `.ols`, `.kp` et `.dam` indiquent des formats qui restent téléchargeables sans import propriétaire. L’inspecteur manuel ne traite pas une définition A2L ni un firmware texte comme une image binaire linéaire : le nouvel atelier associe les A2L prises en charge et reconstruit les adresses des Intel HEX / Motorola S-record. Dans le visualiseur manuel, les archives imbriquées, fichiers chiffrés, compressions non prises en charge ou membres dépassant 16 Mo sont refusés. Maximum : 2 000 entrées d’archive. La préparation locale peut décompresser les archives imbriquées avant l’import.

Après une mise à jour des indications de format, les métadonnées d'un catalogue existant peuvent être actualisées sans modifier les fichiers ni les événements : `docker compose exec -T app flask --app app index-ecu-formats`.

L’atelier peut maintenant analyser un sous-ensemble des A2L du lot et les associer aux SHA-256 des firmwares, avec contrôle de l’EPK à l’adresse déclarée. Un EPK contradictoire empêche le décodage sémantique ; une concordance ne certifie ni l’authenticité constructeur ni l’absence de modification. La [documentation de calibration](docs/CALIBRATION_WORKBENCH.md) décrit les cas vérifiés localement et les étapes de recette à effectuer avant mise en service.

Vérification sur l'échantillon local :

```sh
docker compose exec -T app python scripts/check_inspector.py --manifest /data/ecu/sample-manifest.json
```

Ce contrôle en lecture seule vérifie les filtres Volkswagen/Golf et une zone de 256 valeurs sur un binaire et sur les formats d'archives encore présents. Les formats absents après extraction sont explicitement indiqués. Pour le binaire et le ZIP, les valeurs sont aussi comparées à un décodage indépendant avec `struct.unpack`.

Documentation : [WinOLS — vues 2D/3D](https://evc.de/en/product/ols/software/), [ASAM MCD-2 MC — adresses, axes et conversions A2L](https://www.asam.net/standards/detail/mcd-2-mc/), [libarchive-c](https://pypi.org/project/libarchive-c/).
