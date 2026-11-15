# Stockage des cartographies dans S3

MongoDB conserve le catalogue et les courbes ; Redis conserve les événements et commentaires. Le contenu des fichiers ECU peut résider dans GridFS (par défaut) ou dans un bucket S3 privé. Les téléchargements et le visualiseur passent par Flask : le navigateur ne reçoit ni identifiants AWS, ni adresse interne des objets.

## Accès AWS dédié

Le bucket du déploiement est `mapgarage-ecu-20261113-7d9c2a`, région `eu-north-1`. Conserver le blocage des accès publics et les ACL désactivées. Le service `mapgarage-s3` n'a pas besoin de connexion à la console AWS.

La politique [s3-policy.json](../deploy/aws/s3-policy.json) autorise la vérification du bucket et la lecture/écriture de `cartos/*`. Elle ne permet pas de supprimer les objets, de modifier les permissions ou d'accéder à un autre bucket. Adapter les ARN avant de l'utiliser avec un autre bucket. Une clé d'accès doit être créée uniquement pour ce service, sans droits d'administration.

Sur ce VPS extérieur à AWS, renseigner les variables suivantes dans le fichier `.env` privé du serveur, en préservant son `SECRET_KEY` et ses réglages HTTP :

```dotenv
ECU_STORAGE_BACKEND=gridfs
S3_BUCKET=mapgarage-ecu-20261113-7d9c2a
S3_REGION=eu-north-1
S3_PREFIX=cartos
S3_ENDPOINT_URL=
AWS_ACCESS_KEY_ID=<identifiant du service>
AWS_SECRET_ACCESS_KEY=<secret du service>
AWS_SESSION_TOKEN=
```

Limiter les droits du fichier avec `chmod 600 .env`. Les fichiers `.env`, `.env.s3`, `.secrets/` et les CSV `*_accessKeys.csv` sont ignorés par Git. Ne pas mettre les clés dans un fichier d'exemple, un ticket ou une commande journalisée. Les fournisseurs Compose anciens peuvent afficher l'environnement lors d'une recréation : conserver leurs sorties dans un fichier privé ou les masquer avant de les partager.

Les deux fichiers Compose transmettent ces variables à l'application. `S3_ENDPOINT_URL` reste vide pour AWS ; une URL peut être fournie pour un service compatible S3. Boto3 utilise sa chaîne habituelle de résolution des identifiants. Sur un hébergement AWS, privilégier un rôle d'instance plutôt qu'une clé permanente.

## Déploiement et migration

Reconstruire l'application avec ses dépendances, puis recréer uniquement son conteneur selon la procédure [Podman](PODMAN_SERVER.md). La présence de `S3_BUCKET` configure S3 même si les nouveaux fichiers sont encore écrits dans GridFS. Vérifier que `/health` renvoie `mongodb`, `redis` et `s3` à `true`.

```sh
podman compose -f compose.podman.yaml exec -T app flask --app app migrate-ecu-s3 --dry-run
podman compose -f compose.podman.yaml exec -T app flask --app app migrate-ecu-s3 --limit 1
podman compose -f compose.podman.yaml exec -T app flask --app app migrate-ecu-s3
```

Chaque fichier est envoyé sous `cartos/<SHA-256>` avec une somme de contrôle SHA-256 et une écriture conditionnelle. Un objet existant n'est pas écrasé. La migration relit entièrement l'objet S3 et vérifie sa taille et son SHA-256 avant de modifier le pointeur MongoDB. Une interruption laisse les fichiers déjà migrés utilisables et la commande peut être relancée. Elle conserve les blobs GridFS et leur `file_id`, et ne crée aucun nouvel événement Redis.

Après validation des téléchargements et du visualiseur, passer `ECU_STORAGE_BACKEND=s3` puis recréer le conteneur applicatif pour envoyer les prochains uploads directement dans S3. Les documents déjà migrés sont lus dans S3 indépendamment de cette variable.

## Secours GridFS

Les copies GridFS des fichiers migrés restent dans le volume MongoDB. Pour rétablir leurs lectures, sans supprimer les objets S3 :

```sh
podman compose -f compose.podman.yaml exec -T app flask --app app restore-gridfs-copies --dry-run
podman compose -f compose.podman.yaml exec -T app flask --app app restore-gridfs-copies
```

La commande vérifie chaque copie GridFS avant de retirer son pointeur S3. Pour que les nouveaux uploads reviennent aussi dans GridFS, remettre `ECU_STORAGE_BACKEND=gridfs` et recréer l'application. Le changement de variable seul ne rétablit pas les fichiers déjà migrés.

Les fichiers ajoutés directement dans S3 après la migration n'ont pas de copie GridFS automatique. La commande de secours ne sélectionne que les documents possédant encore un `file_id`. Le secours est manuel ; une erreur S3 est signalée par HTTP 503 et ne déclenche pas une bascule silencieuse. Conserver également une sauvegarde MongoDB et une politique de sauvegarde S3 adaptée.

Si tous les fichiers ont retrouvé GridFS et qu'aucun document ne dépend plus de S3, vider aussi `S3_BUCKET` puis recréer l'application pour désactiver sa sonde S3. Garder S3 configuré tant que des fichiers ajoutés directement dans ce stockage en dépendent.

## Vérification et exploitation

Comparer le nombre de documents migrés, les objets du préfixe `cartos/`, leurs tailles et les SHA-256 téléchargés. Le catalogue et le nombre d'événements Redis doivent rester identiques. L'extrait migré contient 243 fichiers pour 999 999 641 octets ; les données locales de `data/ecu-sample/` sont exclues de Git. Redémarrer le service et refaire un téléchargement pour vérifier la persistance.

La lecture séquentielle réutilise un flux S3 ; un déplacement dans le visualiseur ouvre une requête HTTP Range. La sonde S3 est mise en cache brièvement pour limiter les requêtes. Le stockage, les requêtes et les transferts sortants sont facturés par AWS ; la migration effectue un envoi et une relecture complète des fichiers. Les copies GridFS conservées occupent toujours leur espace local.

Références : [écritures conditionnelles et checksum Boto3](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/put_object.html), [lecture et requêtes Range](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/get_object.html), [blocage des accès publics S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html), [tarifs S3](https://aws.amazon.com/s3/pricing/).
