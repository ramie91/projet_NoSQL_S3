# Vérification de MapGarage — 12 octobre 2026

## Résultats

- 16 tests Python réussis : API, validation, CSRF, commentaires / rooms Socket.IO, GridFS, filtres, téléchargements, import, déduplication, reprise Redis et échantillonnage.
- Syntaxe JavaScript et compilation Python vérifiées.
- Configuration Compose valide et image construite avec succès.
- Trois conteneurs réellement démarrés et healthy : application Flask/Gunicorn, MongoDB 8.0 et Redis 7.4.
- Échantillon réel importé : 3 002 fichiers, 999 999 628 octets, tous synchronisés avec Redis.
- Relance de l'import sur 10 fichiers : 0 création, 10 doublons reconnus, 0 événement en attente.
- Vérification HTTP avec l'échantillon : ajout répété sans doublon, téléchargement identique par SHA-256, nombre de fichiers et total des octets conformes au manifeste.
- Après redémarrage des trois conteneurs : mêmes 3 002 fichiers et 999 999 628 octets ; historique Redis conservé.
- Dans deux fenêtres de navigateur connectées aux vrais conteneurs : un commentaire apparaît immédiatement dans la deuxième fenêtre.
- Catalogue et filtres OBD vérifiés dans le navigateur ; captures d'aperçu enregistrées séparément du dépôt.

## Limites

Les tests unitaires utilisent mongomock et fakeredis. Les vérifications Docker et HTTP listées ci-dessus utilisent les vraies bases locales. La reprise après panne Redis est couverte par les tests unitaires ; une panne brutale de l'hôte n'a pas été simulée.

La CI GitHub Actions est configurée, mais ne peut être exécutée sur GitHub avant publication du dépôt. Le serveur public n'a pas été provisionné ou déployé : cette étape nécessite le VPS et ses accès.

Les types BDM/OBD sont indiqués par les noms de fichiers ou déclarés à l'ajout. Aucun décodage de tables ECU ni extraction automatique de courbes moteur n'est effectué.
