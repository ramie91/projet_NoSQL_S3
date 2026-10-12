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
