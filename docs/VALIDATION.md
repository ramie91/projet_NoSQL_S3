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


## Navigation véhicules et visualiseur binaire

- Total actualisé : 37 tests réussis. Cas supplémentaires : normalisation des marques, priorité aux dossiers pour les modèles, migration idempotente, filtres dépendants, formats numériques, endianness, signe, facteur/décalage, bornes, valeurs float non finies et sélection de membres ZIP.
- Classement initial : 2 907 fichiers avec marque reconnue, 2 076 avec modèle reconnu. Le reste est explicitement non identifié.
- Navigateur : Volkswagen puis Golf ; 147 fichiers filtrés. Ouverture d'un fichier réel, passage de la zone 0x0 à 0x200, affichage d'une table de 256 valeurs et d'une surface 3D.
- Docker : visualiseur vérifié sur un binaire Alfa/156, un ZIP Audi Q7 et un RAR Dodge Journey. Chaque zone contient 256 valeurs. Les lectures du binaire et du ZIP correspondent à un décodage indépendant.
- Certains fichiers portant une extension .ori sont en réalité des ZIP ; un test et le contrôle sur les données réelles vérifient la détection par signature.
- Les binaires stockés ne sont pas modifiés. Les vues restent des interprétations manuelles et ne garantissent pas l'identification d'une table ECU.
