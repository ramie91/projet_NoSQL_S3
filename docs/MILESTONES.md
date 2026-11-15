# Milestones du 15 octobre 2026

Le travail a été découpé en six commits locaux sur `main`, à la suite de `dbcb134`.

Ce document décrit les étapes historiques. Depuis le 15 novembre 2026, `data/ecu-sample/` est retiré du suivi Git et ignoré ; les cartographies et leurs manifestes restent dans les données locales et déployées. Les anciens commits conservent leur contenu initial.

Les **dates d'auteur sont une chronologie reconstituée à la demande de l'utilisateur**, échelonnée à partir de 08:00, heure de Paris. Les dates d'enregistrement Git (`committer`) conservent l'heure réelle de création des commits. Chaque message de commit rappelle cette distinction.

| Étape | Date d'auteur reconstituée | Commit | Contenu |
| --- | --- | --- | --- |
| 1 | 08:00 | `73eb939` | Préparation plafonnée, nettoyage vérifié et versionnement des 243 cartographies de l'extrait (~1 Go), avec leurs manifestes et rapports de provenance. |
| 2 | 08:35 | `3d3dd39` | Classification des binaires, définitions, projets et firmwares texte ; import local jusqu'à 512 Mio ; visualiseur limité aux formats compatibles. Commandes CLI et validation séparées, publication Redis mutualisée. |
| 3 | 09:15 | `6d62f84` | Indices de famille ECU et références HW/SW, fiche d'analyse, liens de définitions, simulations puissance/couple avec hypothèses, provenance et export JSON. |
| 4 | 09:55 | `fe88241` | Ruff, Prettier, configurations de développement et contrôles CI. Fins de ligne LF pour les sources et conservation exacte des fichiers ECU dans Git. |
| 5 | 10:35 | `d8e56d9` | Compose Podman autonome, images qualifiées, partage SELinux et correspondance utilisateur pour le mode sans privilèges. |
| 6 | 11:10 | Commit de ce document | Documentation consolidée : analyse générale, validation, démarrage Docker/Podman, versionnement de l'extrait et historique corrigé. |

## Vérifications

- Les trois premières étapes ont été testées à partir de leur contenu exact dans l'index Git, exporté dans des dossiers isolés : **42, 67 puis 95 tests réussis**.
- L'étape de qualité a été validée avec Ruff et Prettier sur son propre instantané Git, y compris sous Windows. Les étapes suivantes conservent le même code applicatif et les mêmes tests.
- Les configurations Docker et Podman ont été validées avec Compose. Le démarrage Podman n'a pas été testé, car ce moteur n'est pas installé sur la machine de validation.
- Les **243 blobs enregistrés dans Git** ont été relus et vérifiés par SHA-256 contre le manifeste : **999 999 641 octets** conformes.
- L'export Git de fichiers A2L, HEX et BIN a également conservé leur SHA-256. `.gitattributes` évite la conversion des fins de ligne et les fusions textuelles des cartographies.
- Les **38 archives originales `.7z` restent exclues** du dépôt. Les cartographies sélectionnées, leurs manifestes et rapports sont inclus conformément au choix de l'utilisateur.

Pour afficher les deux dates de chaque commit :

```sh
git log -6 --reverse --format="%h | auteur=%aI | enregistrement=%cI | %s"
```

Sous Windows, le dépôt active `core.longpaths=true`. Pour un nouveau clone :

```sh
git clone -c core.longpaths=true <URL_DU_DEPOT>
```

L'historique antérieur et les commandes d'utilisation sont décrits dans le [README](../README.md). Les résultats fonctionnels sont détaillés dans [VALIDATION.md](VALIDATION.md).
