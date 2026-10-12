# MapGarage

Application NoSQL pour archiver des lectures ECU, consulter leurs métadonnées et comparer des courbes moteur de référence.

**Python 3.13 · Flask · Flask-SocketIO · MongoDB/GridFS · Redis Streams**

## Lancement

Prérequis : Docker Engine / Docker Desktop démarré et Docker Compose.

```sh
git clone <URL_DU_DEPOT>
cd <DOSSIER_DU_DEPOT>
docker compose up --build -d
```

Ouvrir **http://localhost:8000**. Les trois conteneurs sont nommés `mapgarage-app-1`, `mapgarage-mongodb-1` et `mapgarage-redis-1`. Le nom du projet Compose est fixé à `mapgarage`.

```sh
docker compose ps
docker compose logs -f app
```

Sans échantillon local, le catalogue démarre vide. Le formulaire « Ajouter une lecture ECU » permet d'enregistrer un fichier et son type de lecture. Le bouton « Ajouter les deux cartos de démo » crée deux courbes fictives pour tester la comparaison et les commentaires.

## Fonctionnalités

- Catalogue de fichiers ECU et d'archives, recherche paginée par nom ou provenance, filtres Full BDM / BDM / OBD / non précisé.
- Détails : taille, SHA-256, provenance, date, état de synchronisation Redis et en-tête binaire.
- Ajout de fichiers via un formulaire (512 octets à 16 Mo), téléchargement du contenu original et déduplication par SHA-256.
- Ajout de courbes JSON, comparaison puissance / couple entre deux versions de la même voiture, commentaires persistants et temps réel.
- Reprise des événements Redis en attente après une panne et récupération des commentaires lors d'une reconnexion.

Les types de lecture des fichiers importés sont indiqués par les noms / chemins ; ceux des uploads sont déclarés. Ils ne constituent pas une validation du contenu ECU. Les archives stockées restent intactes ; le visualiseur peut lire en mémoire un fichier contenu dans un ZIP ou RAR. Le visualiseur lit les zones binaires en 2D/3D avec des paramètres manuels ; il ne décode pas les formats ECU propriétaires et ne déduit pas de courbe de puissance d'un binaire. Les courbes fournies pour la démonstration sont explicitement fictives.

## Architecture et persistance

```text
Navigateur : HTML/CSS/JavaScript + client Socket.IO local
                         │ HTTP + Socket.IO
                         ▼
            Flask / Flask-SocketIO / Gunicorn
                    │                │
                    ▼                ▼
           MongoDB + GridFS      Redis Streams + AOF
          fichiers / métadonnées  événements / commentaires
```

`compose.yaml` orchestre trois conteneurs, avec deux volumes persistants. Les ports des bases ne sont pas publiés. L'application est liée à `127.0.0.1:8000` par défaut.

| Stockage | Données |
| --- | --- |
| MongoDB `mapgarage.ecu_maps` | Métadonnées, SHA-256 et état de synchronisation des fichiers ECU |
| MongoDB `ecu_blobs.files` / `ecu_blobs.chunks` | Contenus binaires GridFS |
| MongoDB `mapgarage.cartos` | Voiture, version et points de courbes JSON |
| Redis `mapgarage:events` | Événements `ecu_imported`, `carto_created`, `comment_added` |
| Redis `mapgarage:comments:<UUID>` | Commentaires des courbes |
| Redis `mapgarage:ecu:<SHA256>:imported` | Marqueur de déduplication de l'événement ECU |

Chaque formulaire enregistre des données dans les deux systèmes : contenu et métadonnées dans MongoDB, événement dans Redis. Le serveur retourne HTTP 201 pour une création complète, HTTP 200 pour un fichier déjà présent et HTTP 202 si MongoDB a conservé les données mais que l'événement Redis est en attente. Un worker réessaie toutes les cinq secondes. Événement et marqueur sont écrits atomiquement dans Redis avec WATCH/MULTI.

C'est une synchronisation éventuelle, pas une transaction distribuée entre les bases. Un fichier GridFS et ses métadonnées sont également deux écritures distinctes : le code nettoie le blob en cas d'échec des métadonnées ou de concurrence ; un arrêt brutal entre ces étapes peut laisser un blob orphelin. La déduplication de nouvelles tentatives est basée sur le SHA-256.

Redis utilise `appendonly yes`, `appendfsync everysec` et un volume. Un redémarrage normal conserve les données ; une panne brutale de l'hôte peut perdre environ une seconde d'écritures Redis avec cette politique. Les volumes ne remplacent pas les sauvegardes.

## Échantillon ECU local de 1 Go

Un échantillon a été préparé depuis la bibliothèque fournie par l'équipe : **3 002 fichiers, 999 999 628 octets**, 63 groupes de dossiers et 312 archives. Les noms indiquent 69 Full BDM, 33 BDM et 8 OBD. Les 2 892 autres fichiers restent « non précisé ».

Chemin local : `data/ecu-sample/`. Le manifeste y contient taille, type indiqué, provenance et SHA-256 de chaque fichier. Le résumé de la sélection est versionné dans `docs/ecu-sample-summary.json`.

**Les fichiers et le manifeste local sont exclus de Git et du contexte de build Docker.** L'échantillon est monté en lecture seule dans `/data/ecu`. Un clone GitHub ne télécharge donc pas ce gigaoctet. Pour le serveur, copier l'échantillon séparément dans le même dossier, ou utiliser le formulaire pour charger des fichiers.

Pour préparer un nouvel échantillon sur une machine disposant de la bibliothèque :

```powershell
python scripts/prepare_ecu_sample.py --source "D:\3.ECU maps\ECU maps" --destination "data/ecu-sample" --target-bytes 1000000000
```

La destination doit être vide. La sélection utilise une graine fixe, priorise les indications BDM/OBD, alterne dossiers et formats, exclut les fichiers annexes connus et élimine les contenus dupliqués. Chaque copie est vérifiée par SHA-256. Les fichiers sources ne sont pas modifiés.

Importer les fichiers dans les bases :

```sh
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/manifest.json
```

Le SHA-256 et la taille sont vérifiés avant chaque écriture. Une relance ne duplique ni les contenus ni les événements. Pour un contrôle rapide :

```sh
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/manifest.json --limit 10
```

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

Les tests avec mongomock/fakeredis couvrent les doubles écritures, les rooms Socket.IO, la validation, le CSRF, GridFS, les téléchargements, la reprise Redis, la déduplication et la sécurité des chemins du manifeste.

Vérification HTTP de vrais conteneurs avec l'échantillon importé :

```sh
docker compose exec -T app python scripts/check_stack.py --manifest /data/ecu/manifest.json
```

Cette commande vérifie les bases, recharge un fichier déjà importé sans doublon, contrôle son téléchargement par SHA-256 et compare le total du catalogue au manifeste. Sans `--manifest`, elle utilise une petite fixture binaire de test identifiée comme telle.

GitHub Actions exécute les tests, valide le Compose, construit les images et lance cette vérification HTTP sur des conteneurs réels.

## Déploiement sur un VPS Linux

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

Le déploiement effectif nécessite les accès du serveur de l'équipe. Aucun VPS n'a été provisionné par le projet.

## Historique des milestones

1. `eb1e4eb` — Infrastructure Docker, MongoDB, Redis et volumes.
2. `c54f6b3` — API Flask, Socket.IO et double persistance.
3. `601a746` — Interface, courbes comparatives et commentaires.
4. `b464587` — Catalogue ECU, GridFS, import et échantillonnage.
5. Vérification de la pile réelle, CI et documentation de déploiement.

Afficher l'historique : `git log --oneline --reverse`.

## Publication GitHub

Après création du dépôt distant :

```sh
git remote add origin <URL_DU_DEPOT>
git push -u origin main
```

Si un remote existe déjà, utiliser celui-ci. Ne pas publier `.env` ou les fichiers ECU locaux par inadvertance.

Dépôt finalisé le **13 novembre** ; soutenance le **19 novembre**. La démonstration peut montrer le catalogue réel, l'ajout d'un fichier, les deux terminaux de stockage, un redémarrage et les commentaires en direct.

## Documentation technique

- [Déploiement Flask-SocketIO](https://flask-socketio.readthedocs.io/en/latest/deployment.html)
- [GridFS avec PyMongo](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/crud/gridfs/)
- [Redis Streams](https://redis.io/docs/latest/develop/use-cases/streaming/)
- [Persistance Redis](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

## Navigation marque → modèle

Ouvrir **http://localhost:8000/vehicles** ou cliquer sur « Marques & modèles » dans la navigation.

1. Choisir une marque : la liste des modèles disponibles se charge avec le nombre de fichiers.
2. Choisir un modèle, puis éventuellement un type de lecture ou un texte de recherche.
3. Cliquer sur « Ouvrir les courbes » pour consulter les valeurs du fichier sélectionné.

Les noms des marques sont normalisés (VW et Volkswagen, par exemple). Le classement est inféré des dossiers et des noms, avec priorité aux dossiers. Les données ambiguës restent dans les catégories « Marque non identifiée » et « Modèle non identifié ». Il s'agit d'une aide au classement, pas d'une validation de compatibilité avec un véhicule.

L'index des 3 002 fichiers existants est ajouté automatiquement au démarrage. Pour le relancer manuellement :

```sh
docker compose exec -T app flask --app app index-vehicles
```

API : `GET /api/ecu/vehicles` pour les marques, `GET /api/ecu/vehicles?make=Volkswagen` pour les modèles et `GET /api/ecu?make=Volkswagen&model=Golf` pour les fichiers.

## Visualiseur binaire inspiré des vues WinOLS

Depuis un fichier, ouvrir **`/ecu/<SHA256>`**. Le contenu est chargé depuis MongoDB/GridFS.

- Détection ZIP/RAR par signature, même si le nom porte une extension `.ori`. Sélection d'un fichier contenu dans l'archive ; les membres sont lus en mémoire.
- Adresse en décimal ou hexadécimal (`0x…`), formats 8/16/32 bits signés ou non signés et float32, ordre little/big-endian.
- Dimensions manuelles, facteur multiplicatif et décalage. Jusqu'à 4 096 valeurs, 64 lignes et 512 colonnes.
- Courbe 2D selon la position en mémoire, tableau coloré et surface 3D avec rotation. Aperçu hexadécimal et déplacement à la zone précédente / suivante.
- Export et import JSON des paramètres de lecture, liés au SHA-256 du conteneur et de la source. Ces JSON décrivent une vue manuelle, pas un fichier A2L/DAMOS ni un export WinOLS compatible.

Les vues utilisent les valeurs réellement décodées. **Sans définition adaptée, elles ne portent aucune identification automatique de table d'injection, de pression turbo, de couple ou de régime moteur.** Les indices de ligne / colonne sont les axes par défaut. Facteur et décalage sont choisis par l'utilisateur ; aucune unité physique n'est validée. Une courbe de puissance moteur ne peut pas être déduite de cette simple lecture.

Les noms `.BdmToGo`, `.ols` et `.kp` déclenchent une indication de format propriétaire : le visualiseur peut montrer les octets du conteneur mais ne convertit pas ces formats en image ECU et n'importe pas leurs définitions. Les archives imbriquées, fichiers chiffrés, compressions non prises en charge ou membres dépassant 16 Mo sont refusés. Maximum : 2 000 entrées d'archive.

Une version ultérieure pourrait associer des définitions validées aux références exactes des firmwares, avec adresses, dimensions, axes et méthodes de conversion. Aucune définition A2L/DAMOS correspondante n’a été fournie pour cette étape.

Vérification sur l'échantillon local :

```sh
docker compose exec -T app python scripts/check_inspector.py --manifest /data/ecu/manifest.json
```

Ce contrôle en lecture seule vérifie les filtres Volkswagen/Golf et une zone de 256 valeurs sur un binaire, un ZIP et un RAR. Pour le binaire et le ZIP, les valeurs sont aussi comparées à un décodage indépendant avec `struct.unpack`.

Documentation : [WinOLS — vues 2D/3D](https://evc.de/en/product/ols/software/), [ASAM MCD-2 MC — adresses, axes et conversions A2L](https://www.asam.net/standards/detail/mcd-2-mc/), [libarchive-c](https://pypi.org/project/libarchive-c/).
