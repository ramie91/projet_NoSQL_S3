# Identification ECU et courbes théoriques

Dans le catalogue ou dans Marques & modèles, ouvrir **ID ECU & courbes théoriques**. Chaque fichier a une fiche avec son SHA-256, sa famille probable, les références trouvées et la provenance des indices.

## Ce que l'identification établit

Le scanner recherche les familles EDC/MED/MEVD/MG1/MD1, SID/SIMOS/MS/EMS, DCM et plusieurs variantes présentes dans l'extrait. Il relève les références Bosch et VAG, les mentions HW/SW et les identifiants A2L `ECU` / `EPK`. Les noms et chemins sont analysés, ainsi que 256 Kio au début et 256 Kio à la fin de chaque fichier. Les octets compressés d'une archive ne sont pas scannés comme du texte de firmware.

L'état distingue une famille probable d'après le nom, des indices présents dans le contenu, l'absence d'identification et les contradictions. Des références partageant une même famille peuvent correspondre à plusieurs motorisations. Le fabricant et le carburant proposés par la famille sont des inférences. Les fichiers sont inchangés ; la lecture bornée peut manquer des identifiants au milieu du contenu.

Les définitions du catalogue partageant une référence exacte sont proposées comme candidates. La famille seule ne suffit pas. Même une référence commune ne valide pas encore les adresses, variantes mémoire ou conversions : les candidats restent explicitement « compatibilité non vérifiée ».

Le standard A2L décrit les variables internes, adresses, axes et méthodes de conversion d'une ECU. La présence d'un A2L permet d'envisager une lecture sémantique si sa correspondance au firmware est établie ; le scanner actuel lit ses indices d'identité et ne décode pas ses tables. Source : [ASAM MCD-2 MC](https://www.asam.net/standards/detail/mcd-2-mc/wiki/).

## Ce que les courbes représentent

Une puissance nominale et une famille ECU ne déterminent pas une courbe unique. Les valeurs d'une table de demande ou de limitation de couple ne sont pas, à elles seules, une mesure de couple moteur. Le logiciel ne prétend pas retrouver une courbe au banc depuis les octets.

Trois modes sont proposés, toujours avec `measured: false` et `firmware_derived: false` :

1. **Estimation automatique générique** : une puissance explicite en kW, PS/CV/ch ou HP est relevée dans le nom ou le chemin. Si cette valeur est unique et la famille suggère un moteur essence ou diesel, une forme de courbe est simulée. La provenance et toutes les hypothèses sont affichées. Les gains de stage ne sont jamais calculés à partir d'un nom.
2. **Référence constructeur candidate** : les versions Golf VII GTI 220 PS et Performance 230 PS peuvent être choisies pour un fichier classé Volkswagen/Golf. La version, l'année et la motorisation doivent être confirmées. Leurs caractéristiques nominales viennent du [dossier Volkswagen du 22 avril 2013](https://www.volkswagen-newsroom.com/de/der-neue-golf-gti-internationale-pressevorstellung-2976). La forme entre les points est interpolée ; aucune correspondance HW/SW avec le fichier n'est établie.
3. **Paramètres manuels** : renseigner puissance, couple et plages de régimes provenant de données connues. La simulation vérifie les valeurs finies, l'ordre des régimes et la cohérence physique des maxima.

Sans puissance ou avec des indications ambiguës, aucune courbe automatique n'est créée. Les transmissions, chargeurs flash et hybrides signalés dans les noms sont exclus de cette estimation automatique.

La relation physique utilisée est :

```text
P(kW) = T(Nm) × régime(tr/min) × 2π / 60 000
1 ch (PS/CV) = 0,73549875 kW
1 hp mécanique ≈ 0,745699872 kW
```

Dans le mode générique, les valeurs suivantes sont **des hypothèses de simulation**, pas des caractéristiques retrouvées dans le fichier :

| Hypothèse | Diesel | Essence |
| --- | --- | --- |
| Régime de puissance maximale | 4 000 tr/min | 6 000 tr/min |
| Plateau de couple supposé | 1 800–2 800 tr/min | 2 500–4 000 tr/min |
| Couple maximal supposé | 1,25 × couple au régime de puissance maximale | 1,18 × couple au régime de puissance maximale |
| Intervalle simulé | 800–5 000 tr/min | 1 000–7 000 tr/min |

Le couple est interpolé, la puissance est plafonnée à la valeur nominale, puis diminuée de 15 % entre la fin du plateau de puissance et le régime maximal. La montée avant plateau commence à 50 % du couple maximal supposé. Ces choix donnent une forme illustrative ; ils n'ont pas été calibrés sur un moteur réel. Température, charge, rendement, pertes, boîte et conditions de mesure ne sont pas modélisés.

Les graphiques sont tracés en pointillés avec la mention « estimation non mesurée ». L'export JSON contient le SHA-256 du fichier associé, les points, unités, paramètres, source et hypothèses. La simulation manuelle reste une prévisualisation ; elle ne remplace pas les fichiers ou les courbes de référence enregistrées dans le garage.

## Commandes et API

Les nouveaux imports sont identifiés automatiquement. Pour les fichiers déjà en base :

```sh
docker compose exec -T app flask --app app identify-ecu
docker compose exec -T app flask --app app identify-ecu --refresh
```

L'index est versionné ; une relance normale ignore les fiches déjà à jour. L'opération ne réécrit ni les blobs ni les événements d'import.

- `GET /api/ecu/<SHA256>/analysis` : identité, indices, estimation éventuelle, références moteur et définitions candidates.
- `POST /api/ecu/<SHA256>/performance` : prévisualisation avec `{"reference_id": "golf7-gti-230"}` ou `{"parameters": {...}}`, avec le jeton CSRF de la page.
- `/ecu/<SHA256>/analysis` : interface complète et export JSON.

## Taille des données

L'extrait chargé reste à 243 fichiers, environ 1 Go. Les fichiers décompressés hors extrait ont été supprimés après vérification SHA-256 des fichiers conservés, libérant environ 35 Go. Les archives d'origine restent présentes.

Le service `prepare-ecu` prépare maintenant directement un extrait plafonné, sans écrire l'intégralité de la bibliothèque. Si `sample-manifest.json` existe déjà et que ses fichiers et tailles sont présents, il le réutilise immédiatement ; l'import vérifie ensuite les SHA-256. L'ancien script d'extraction complète reste disponible mais n'est plus le point d'entrée Compose.
