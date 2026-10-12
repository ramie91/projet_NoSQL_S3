# MapGarage

Projet NoSQL : gestion de cartographies ECU avec Python, Flask et Socket.IO.

## Milestone 1 — Docker

Trois conteneurs : serveur Python, MongoDB 8.0 et Redis 7.4. Les deux bases disposent de volumes persistants. Redis utilise AOF. Les ports des bases restent internes au réseau Compose.

```sh
docker compose up --build -d
```

Ouvrir http://localhost:8000. À cette étape, le serveur affiche une page de contrôle de l’infrastructure. Le serveur Flask est ajouté au milestone suivant.

```sh
docker compose exec mongodb mongosh mapgarage
docker compose exec redis redis-cli
```

`docker compose down` conserve les volumes. `docker compose down -v` les détruit.

Les données ECU locales dans `data/` sont exclues de Git et du build Docker.

## Milestone 2 — Serveur Flask et double persistance

Le serveur statique est remplacé par Flask avec Gunicorn (un worker, seize threads), Flask-SocketIO et ses API. Les cartographies sont stockées dans MongoDB et leurs événements dans Redis Streams. Les commentaires sont sauvegardés dans Redis avant leur diffusion dans une room Socket.IO.

En cas de panne Redis, la création retourne HTTP 202 et conserve la cartographie en attente dans MongoDB. Un worker réessaie toutes les cinq secondes et déduplique les événements.

API : `GET /health`, `GET /api/cartos`, `POST /api/cartos`, `GET/POST /api/cartos/<UUID>/comments`. Les POST nécessitent le jeton CSRF créé par la page d’accueil.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Les tests utilisent mongomock et fakeredis. Le build des conteneurs doit encore être vérifié avec un moteur Docker accessible.

## Milestone 3 — Interface de l’atelier

Formulaire avec validation, import de courbes JSON, garage filtrable, comparaison de deux versions de la même voiture, graphiques SVG de puissance / couple et commentaires en temps réel. Le bouton de démonstration crée deux courbes fictives ; elles sont clairement identifiées comme telles. Les fichiers binaires ECU auront leur propre catalogue au milestone suivant : leurs courbes ne peuvent pas être déduites de leur seul nom.

Le client Socket.IO est fourni localement, avec sa licence, sans CDN nécessaire à l’exécution.
## Milestone 4 — Fichiers ECU réels

Le catalogue affiche les fichiers binaires et les archives, leurs tailles, leur SHA-256, leur provenance, leur état Redis et un aperçu hexadécimal de leur en-tête. Recherche paginée, filtres de lecture et téléchargement depuis MongoDB/GridFS. Un formulaire permet d'ajouter un fichier de 512 octets à 16 Mo : contenu dans GridFS, métadonnées dans `ecu_maps`, événement `ecu_imported` dans Redis.

L'échantillon local se trouve dans `data/ecu-sample/` : 3 002 fichiers, 999 999 628 octets, provenant de 63 groupes de dossiers. Les indications des noms donnent 69 Full BDM, 33 BDM et 8 OBD ; les 2 892 autres restent non précisés. Les 312 archives sont conservées intactes. Les types sont des indications et non une validation du contenu ECU.

Les fichiers et leur manifeste sont ignorés par Git et exclus du contexte Docker. Le conteneur reçoit l'échantillon via un montage en lecture seule.

Pour recréer un échantillon depuis une bibliothèque disponible localement :

```powershell
python scripts/prepare_ecu_sample.py --source "D:\3.ECU maps\ECU maps" --destination "data/ecu-sample" --target-bytes 1000000000
```

La destination doit être vide. Les fichiers sources ne sont pas modifiés. La sélection est déterministe, mélange dossiers et formats, priorise les lectures explicitement BDM/OBD et élimine les doublons SHA-256.

Pour importer l'échantillon dans les bases :

```sh
docker compose exec -T app flask --app app import-ecu --manifest /data/ecu/manifest.json
```

L'import vérifie chaque SHA-256 et taille avant enregistrement. Il peut être relancé sans dupliquer les fichiers ou leurs événements. Un import complet ne nécessite pas de republier l'image Docker.

API supplémentaires : `GET /api/ecu`, `GET /api/ecu/stats`, `GET /api/ecu/<SHA256>`, `GET /api/ecu/<SHA256>/download`, `POST /api/ecu` (multipart avec le jeton CSRF).
