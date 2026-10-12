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
