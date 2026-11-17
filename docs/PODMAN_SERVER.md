# Déploiement Podman sur un serveur Ubuntu

La configuration a été validée le 13 novembre 2026 avec Ubuntu 24.04, Podman 4.9.3 et `podman-compose` 1.0.6, dans le compte utilisateur qui possède le projet et ses conteneurs.

## Démarrage des conteneurs

Depuis le dossier du projet :

```sh
podman compose -f compose.podman.yaml up --build -d mongodb redis app
podman compose -f compose.podman.yaml ps
```

Les services sont explicites pour que l'ancien fournisseur Compose ne lance pas le service ponctuel `prepare-ecu` en ignorant son profil. Les sondes `CMD-SHELL` évitent son défaut de construction des commandes `CMD` contenant des guillemets. Le visualiseur, MongoDB et Redis doivent être déclarés `healthy`.

Pour importer un extrait local placé dans `data/ecu-sample/` avec son `sample-manifest.json` (ce dossier est exclu de Git) :

```sh
podman compose -f compose.podman.yaml exec -T app flask --app app import-ecu --manifest /data/ecu/sample-manifest.json
podman compose -f compose.podman.yaml exec -T app flask --app app identify-ecu
```

L'import vérifie les SHA-256 et déduplique les contenus. Les volumes nommés `mapgarage_mongo_data` et `mapgarage_redis_data` conservent les données.

## Démarrage automatique dans le compte utilisateur

Le fichier [mapgarage.service](../deploy/podman/mapgarage.service) démarre les trois conteneurs existants. Il suppose que le projet est dans `~/projet_NoSQL_S3` et que le fournisseur est `/usr/bin/podman-compose` ; adapter `WorkingDirectory` et les chemins si nécessaire.

```sh
mkdir -p ~/.config/systemd/user
cp deploy/podman/mapgarage.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now mapgarage.service
sudo loginctl enable-linger "$USER"
```

Le mode `linger` maintient le gestionnaire de services utilisateur après déconnexion et permet son lancement au démarrage du serveur. Une connexion SSH ouverte en permanence n'est donc pas nécessaire. Voir la [documentation Podman 4.9.3 sur les services utilisateur](https://docs.podman.io/en/v4.9.3/markdown/podman-generate-systemd.1.html).

Commandes courantes :

```sh
systemctl --user status mapgarage.service
systemctl --user restart mapgarage.service
journalctl --user -u mapgarage.service -n 50 --no-pager
podman logs --tail 50 mapgarage_app_1
```

Le nom de conteneur ci-dessus correspond à `podman-compose` 1.0.6 ; `podman compose ... ps` donne les noms utilisés par le fournisseur installé. Le service systemd utilise les noms de services Compose pour rester indépendant de cette convention.

Pour une mise à jour du code applicatif avec `compose.podman.yaml` et `.env` inchangés, reconstruire l’image puis recréer explicitement le seul conteneur applicatif :

```sh
git pull --ff-only
podman tag localhost/mapgarage-app:latest localhost/mapgarage-app:before-update
podman build -t localhost/mapgarage-app:latest .
podman stop --time 30 mapgarage_app_1
podman rm mapgarage_app_1
podman compose -f compose.podman.yaml up -d --no-deps --no-build app
curl --fail --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:8000/health
podman exec mapgarage_app_1 python scripts/check_calibration.py
```

Cette opération interrompt brièvement l’application. Le service systemd reste actif ; ses prochaines commandes utilisent le conteneur recréé. Conserver une étiquette de l’image précédente permet de revenir à celle-ci si la recette échoue.

**Avec `podman-compose` 1.0.6, `--force-recreate` déclenche un `down` de tout le projet avant de filtrer les services.** `--no-deps` ne protège donc pas MongoDB/Redis contre cette recréation. Un changement du hash de configuration Compose déclenche aussi ce chemin : la procédure applicative ci-dessus suppose bien une configuration inchangée. Ce comportement a été constaté sur le VPS et confirmé dans le code du fournisseur installé le 17 novembre 2026. Les volumes nommés sont conservés, mais les bases subissent un redémarrage.

Un conteneur ponctuel arrêté peut aussi conserver un ancien hash et provoquer ce redémarrage à chaque `up`. Le résidu `mapgarage_prepare-ecu_1` du VPS a été identifié ainsi : terminé avec succès, données dans le bind mount `data/ecu-sample`, aucune donnée utilisateur dans sa couche interne. Après ces contrôles, `podman rm mapgarage_prepare-ecu_1` retire seulement ce conteneur, sans `-v` et sans supprimer les fichiers hôtes. Utiliser `run --rm` pour les prochaines préparations et garder la liste explicite `mongodb redis app` lors du démarrage initial.

Après ce nettoyage, la procédure applicative a été testée sur le VPS : identifiants MongoDB/Redis inchangés, 243 fichiers et copies GridFS conservés, 243 événements Redis, santé des trois stockages et recette des 17 cartes validées après recréation de l’application.

Après modification de Compose ou de sa configuration, prévoir une interruption des trois services puis appliquer leur mise à jour :

```sh
systemctl --user stop mapgarage.service
podman compose -f compose.podman.yaml up --build -d --force-recreate mongodb redis app
systemctl --user start mapgarage.service
```

## Accès HTTP avec Nginx

Le modèle [nginx.conf](../deploy/podman/nginx.conf) transmet les requêtes vers `127.0.0.1:8000`, accepte les uploads jusqu'à 20 Mio et transmet les en-têtes nécessaires aux WebSockets Socket.IO, selon la [configuration Nginx documentée](https://nginx.org/en/docs/http/websocket.html).

Installer Nginx, copier le modèle et remplacer `server_name mapgarage.example;` par le domaine ou l'adresse IP publique du serveur :

```sh
sudo apt-get update
sudo apt-get install -y --no-install-recommends nginx
sudo install -m 0644 deploy/podman/nginx.conf /etc/nginx/conf.d/mapgarage.conf
sudoedit /etc/nginx/conf.d/mapgarage.conf
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
```

Le port TCP 80 doit être autorisé par le pare-feu du serveur et par les règles réseau de l'hébergeur. Le navigateur peut alors utiliser `http://ADRESSE_DU_SERVEUR` même si le port 8000 n'est pas accessible depuis l'extérieur.

## Vérification

```sh
curl http://ADRESSE_DU_SERVEUR/health
curl http://ADRESSE_DU_SERVEUR/api/ecu/stats
systemctl --user is-enabled mapgarage.service
systemctl --user is-active mapgarage.service
loginctl show-user "$USER" -p Linger
podman compose -f compose.podman.yaml ps
```

La sonde `/health` doit renvoyer `{"mongodb":true,"redis":true}` et également `"s3":true` lorsque S3 est configuré. Le catalogue importé doit contenir 243 fichiers pour 999 999 641 octets. Les scripts `check_stack.py` et `check_inspector.py` vérifient également les téléchargements, la déduplication et une zone binaire réelle. Voir la procédure [S3 avec secours GridFS](S3_STORAGE.md) pour externaliser les contenus.
