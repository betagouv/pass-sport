# Calcul QPV / FRR des adresses des bénéficiaires

Géocode les adresses des bénéficiaires avec un addok local (BAN), détermine pour chacune si elle est :

- en **QPV** (quartier prioritaire de la politique de la ville) : le point géocodé est dans un périmètre QPV 2024 ;
- en **FRR** (France Ruralités Revitalisation, ex-ZRR) : sa commune est classée FRR,

puis produit un CSV pour mettre à jour les colonnes `qpv` / `zrr` de la table `beneficiaires` en production.

Tous les chemins ci-dessous sont relatifs à ce dossier : `data/2026/qpv-frr-pipeline/`.

```
PROD                         LOCAL (ce dossier)                                        PROD
beneficiaires ──export──▶ adresses_*.csv ──▶ pnpm traitement ──▶ csv/qpv-zrr-to-inject-*.csv ──▶ UPDATE beneficiaires
 (sql/prod-export-adresses.sql)               (5 étapes, logs)                      (sql/import-updated-qpv-frr.sql)
```

## Prérequis

- Docker
- `ogr2ogr` (GDAL) et `psql` : `brew install gdal libpq`
- Node 26 (version du `.nvmrc` à la racine du dépôt : `nvm use`) et pnpm, puis une fois : `cd scripts && pnpm install`
- Les référentiels et l'index addok, à télécharger (section suivante)

## Données à télécharger (une fois, non versionnées)

Aucun référentiel n'est versionné : les télécharger et les déposer à la main aux emplacements ci-dessous.
L'étape 0 de `pnpm traitement` vérifie la présence des référentiels.

| Donnée | Emplacement | Source |
|---|---|---|
| Index addok de la BAN (~2,5 Go zippé) | `addok/addok.db` (~2,3 Go) et `addok/dump.rdb` (~800 Mo) | [Base Adresse Nationale, format addok](https://adresse.data.gouv.fr/data/ban/adresses/latest/addok/) : `addok-france-bundle.zip` |
| Périmètres QPV 2024 | `latest-qpv/geojson/QP2024_France_Hexagonale_Outre_Mer_WGS84.geojson` | [ANCT sur data.gouv.fr](https://www.data.gouv.fr/datasets/quartiers-prioritaires-de-la-politique-de-la-ville-qpv) : ressource « Perimètre des quartiers prioritaires de la politique de la ville 2024 (format geojson) », `qpv-2024-geojson.zip` |
| Communes FRR 2026 | `latest-frr/frr-2026.xlsx` | [Observatoire des territoires (ANCT)](https://www.observatoire-des-territoires.gouv.fr/) : indicateur « France ruralités revitalisation », maille Commune (2026), export Excel |

Index addok : n'extraire que les deux fichiers de données. Le zip contient aussi un `addok.conf`, qui écraserait celui du dépôt
(corrigé pour l'image Docker, voir Dépannage) :

```bash
curl -LO https://adresse.data.gouv.fr/data/ban/adresses/latest/addok/addok-france-bundle.zip
unzip -o addok-france-bundle.zip addok.db dump.rdb -d addok/
rm addok-france-bundle.zip
```

QPV : seul le fichier `QP2024_France_Hexagonale_Outre_Mer_WGS84.geojson` du zip est utilisé (voir [Référentiels](#qpv-2024)) :

```bash
mkdir -p latest-qpv/geojson
unzip -j qpv-2024-geojson.zip 'GEOJSON/QP2024_France_Hexagonale_Outre_Mer_WGS84.geojson' -d latest-qpv/geojson/
```

FRR : le fichier doit garder sa structure (feuille `Data`, colonnes `codgeo`, `libgeo`, `codefrr`). Sous un autre nom,
mettre à jour la commande `import:frr` de `scripts/package.json`.

## Arborescence

| Chemin | Contenu | Versionné |
|---|---|---|
| `docker-compose.yml` | addok + redis (géocodage), PostGIS (calculs) | ✅ |
| `addok/addok.conf` | Configuration addok | ✅ |
| `addok/addok.db`, `addok/dump.rdb` | Index addok de la BAN | ❌ à télécharger |
| `latest-qpv/geojson/` | Référentiel QPV 2024 | ❌ à télécharger |
| `latest-frr/frr-2026.xlsx` | Référentiel FRR 2026 (ANCT) | ❌ à télécharger |
| `scripts/package.json`, `scripts/pnpm-lock.yaml` | Commandes pnpm (une par étape), dépendances | ✅ |
| `scripts/traitement.sh` | Traitement complet (`pnpm traitement`) | ✅ |
| `scripts/logs/` | Un log par traitement | ❌ |
| `sql/init.sql` | Création des tables `qpv`, `zrr`, `adresse` (exécuté au premier démarrage de PostGIS) | ✅ |
| `sql/` | Toutes les requêtes SQL utilisées (local et prod) | ✅ chaque fichier est listé en exception dans `data/.gitignore` |
| `csv/` | Exports pour la prod (monté sur `/csv` dans PostGIS) | ❌ (seul `csv/.gitkeep` l'est) |
| `*.csv` | Adresses des bénéficiaires, fichiers géocodés, exports | ❌ **données nominatives, jamais versionnées** |

Une nouvelle requête ajoutée dans `sql/` doit être ajoutée aux exceptions de `data/.gitignore` (règle `*.sql`), sinon git l'ignore.

---

## 1. Extraire les adresses depuis la prod

Exécuter `sql/prod-export-adresses.sql` sur la base de **production** (adapter `exercice_id` à l'exercice traité).
Le `COPY` écrit `/csv/adresse_des_beneficiaires_2026.csv` sur le serveur de base de données :
séparateur `;`, en-tête `id;voie;code_postal;commune;code_insee`.

Récupérer ce fichier dans ce dossier (il n'est pas versionné : `*.csv` est ignoré), puis reporter son nom dans la commande `start` de `scripts/package.json` :

```json
"start": "cat ../adresse_des_beneficiaires_2026.csv | addok-geocode ...",
```

Un export du même résultat depuis un client SQL (CSV `;`, valeurs entre guillemets ou non) convient aussi.

## 2. Lancer les conteneurs

> docker compose up -d

- **addok** : `http://localhost:7878` (le chargement de l'index redis prend ~20 s au démarrage).
- **PostGIS** : `localhost:9000`, user `gis`, password `password`, base `postgres`.
  Au **premier** démarrage (base vide), `sql/init.sql` crée l'extension PostGIS, les tables `qpv`, `zrr`, `adresse` et leurs index.

Les données PostGIS sont dans un volume Docker anonyme : conservées quand le conteneur est recréé (`docker compose up`),
perdues après `docker compose down`. Ce n'est pas gênant : `pnpm traitement` reconstruit tout.

## 3. Lancer le traitement complet

> cd scripts && pnpm traitement

| Étape | Commande | Ce qu'elle fait |
|---|---|---|
| 0. Vérifications | — | Outils installés, `package.json` cohérent, fichier d'entrée et référentiels présents, PostGIS et addok joignables |
| 1. Référentiels | `pnpm import:all` | Recharge les tables `qpv` (QPV 2024) et `zrr` (communes FRR) |
| 2. Géocodage | `pnpm start` | Géocode le CSV d'entrée avec addok → `scripts/geocoded-addresses-2026-12-31.csv` |
| 3. Import adresses | `pnpm import:adresse` | Charge le fichier géocodé dans la table `adresse` |
| 4. Calcul | `pnpm update:all` | Remplit `adresse.qpv` et `adresse.zrr` |
| 5. Export | `pnpm export:qpv-zrr` | Écrit `csv/qpv-zrr-to-inject-AAAAMMJJ-HHMMSS.csv` (adresses en QPV ou FRR : `id, qpv, zrr`) |

- Chaque étape affiche début, durée et ✅ / ❌. Le traitement **s'arrête à la première erreur** en indiquant l'étape en cause.
- Toute la sortie est enregistrée dans `scripts/logs/traitement-AAAAMMJJ-HHMMSS.log`
  (même horodatage que le fichier exporté).
- Les étapes 1, 3, 4 sont transactionnelles : en cas d'erreur, les tables ne sont pas modifiées.
- Le traitement peut être relancé autant de fois que voulu (chaque étape remplace son résultat),
  mais **pas deux fois en même temps** (fichiers et tables partagés).

Exemple de sortie (1000 adresses) :

```
[10:52:33] ▶ 0/5 Vérifications préalables
           ✓ outils présents (pnpm, node, psql, ogr2ogr, curl)
           ✓ addok-geocode installé
           ✓ package.json cohérent (sortie géocodage : geocoded-addresses-2026-12-31.csv)
           ✓ fichier d'entrée : ../adresses_2026_202612070943.csv (1000 adresses)
           ✓ PostGIS joignable (localhost:9000)
           ✓ addok répond (http://localhost:7878)
[10:52:33] ✅ 0/5 Vérifications préalables (0s)
[10:52:33] ▶ 1/5 Import des référentiels QPV + FRR
[10:52:36] ✅ 1/5 Import des référentiels QPV + FRR (3s)
[10:52:36] ▶ 2/5 Géocodage (1000 adresses)
           ✓ 1000 adresses géocodées → geocoded-addresses-2026-12-31.csv
[10:52:38] ✅ 2/5 Géocodage (1000 adresses) (2s)
...
[10:52:39] ✅ 5/5 Export CSV pour la prod (0s)
[10:52:39] 🏁 Traitement terminé avec succès en 6s
-[ RECORD 1 ]---+------
qpv_referentiel | 1584
communes_frr    | 19903
adresses        | 1000
score_sup_0_8   | 864
non_geocodees   | 0
en_qpv          | 166
en_zrr          | 152
en_qpv_et_zrr   | 11
[10:52:39] Fichier à injecter en prod : csv/qpv-zrr-to-inject-20261207-105233.csv — log : scripts/logs/traitement-20261207-105233.log
[10:52:39] À reporter dans sql/import-updated-qpv-frr.sql : '/csv/qpv-zrr-to-inject-20261207-105233.csv'
```

## 4. Injecter le résultat en prod

1. Déposer `csv/qpv-zrr-to-inject-AAAAMMJJ-HHMMSS.csv` sur le serveur de **production**, dans le dossier lu par la requête (`/csv/`).
2. Dans `sql/import-updated-qpv-frr.sql`, remplacer `AAAAMMJJ-HHMMSS` par l'horodatage du fichier
   (la ligne exacte est affichée à la fin de `pnpm traitement`).
3. Exécuter `sql/import-updated-qpv-frr.sql` sur la base de production : met à jour `beneficiaires.qpv` et `beneficiaires.zrr`
   en une transaction.

⚠️ Seules les adresses en QPV ou FRR sont exportées : les autres bénéficiaires ne sont pas modifiés et gardent leurs valeurs actuelles.

---

## Commandes disponibles

Depuis `scripts/` :

| Commande | Rôle | SQL |
|---|---|---|
| `pnpm traitement` | Traitement complet (étapes 0 à 5) | `sql/bilan.sql` |
| `pnpm import:all` | `import:qpv` puis `import:frr` | |
| `pnpm import:qpv` | Recharge la table `qpv` | |
| `pnpm import:frr` | Recharge la table `zrr` depuis l'Excel ANCT | `sql/import-frr.sql` |
| `pnpm start` | Géocode le CSV d'entrée | |
| `pnpm import:adresse` | Recharge la table `adresse` depuis le fichier géocodé | `sql/import-adresse.sql` |
| `pnpm update:all` | `update:qpv` puis `update:zrr` | |
| `pnpm update:qpv` | Calcule `adresse.qpv` | `sql/update-qpv.sql` |
| `pnpm update:zrr` | Calcule `adresse.zrr` | `sql/update-zrr.sql` |
| `pnpm export:qpv-zrr` | Exporte le CSV pour la prod (horodaté) | `sql/export-qpv-zrr.sql` |

Requêtes à exécuter en **production** : `sql/prod-export-adresses.sql` (étape 1), `sql/import-updated-qpv-frr.sql` (étape 4).

## Règles de calcul

| Colonne | Règle | Fichier |
|---|---|---|
| `qpv` | Le point géocodé (longitude, latitude) est dans un périmètre QPV (`ST_Covers`) **et** le score de géocodage est > 0,8 | `sql/update-qpv.sql` |
| `zrr` | Le `code_insee` de l'adresse est une commune FRR retenue (codes 1, 4, 5) | `sql/update-zrr.sql`, `sql/import-frr.sql` |

Une adresse peut être à la fois en QPV et en FRR.

## Référentiels

### QPV 2024

`pnpm import:qpv` charge `latest-qpv/geojson/QP2024_France_Hexagonale_Outre_Mer_WGS84.geojson` dans la table `qpv`.

- Ce seul fichier suffit : il contient **tous** les QPV 2024, **outre-mer compris** (1584, en WGS84) :

  | Territoire | QPV |
  |---|---|
  | France hexagonale (+ Corse) | 1362 |
  | Polynésie française | 88 |
  | La Réunion | 57 |
  | Guyane | 29 |
  | Guadeloupe | 19 |
  | Mayotte | 17 |
  | Martinique | 9 |
  | Saint-Martin | 3 |

- Les 8 autres fichiers du zip contiennent les **mêmes QPV**, découpés par territoire et en projections locales (LB93, UTM…) :
  inutile de les extraire, les importer en plus créerait des doublons.
- `-makevalid` corrige les géométries invalides (ex. auto-intersection sur `QN09131I`), sinon `ST_Covers` peut échouer.

### FRR 2026 (table `zrr`)

Le zonage FRR remplace les ZRR ; la table garde le nom `zrr`.
`pnpm import:frr` lit directement `latest-frr/frr-2026.xlsx` (Observatoire des territoires – ANCT) :

1. `ogr2ogr` charge la feuille `Data` telle quelle dans une table temporaire `frr_brut`
   (`FIELD_TYPES=STRING` conserve les zéros initiaux des codes INSEE) ;
2. `sql/import-frr.sql` remplit `zrr` avec les communes retenues, puis supprime `frr_brut`.
   Si aucune commune n'est trouvée (format du fichier modifié), rien n'est modifié.

Communes retenues selon la colonne `codefrr` :

| `codefrr` | Classement | Retenu | Communes |
|---|---|---|---|
| 1 | FRR bénéficiaire | ✅ | 2134 |
| 2 | FRR bénéficiaire partiellement | ❌ | 11 |
| 3 | Classée FRR partiellement | ❌ | 20 |
| 4 | FRR socle | ✅ | 13313 |
| 5 | FRR+ | ✅ | 4456 |
| vide | Non classée | ❌ | 14941 |

Pour changer la règle : modifier la liste `IN ('1', '4', '5')` dans `sql/import-frr.sql`.

**Nouveau référentiel ANCT** : déposer le fichier dans `latest-frr/`, mettre à jour son nom dans la commande `import:frr`
de `scripts/package.json`, vérifier que la structure est inchangée (feuille `Data`, colonnes `codgeo`, `libgeo`, `codefrr`)
et que les codes retenus sont toujours valables.

---

## Dépannage

| Symptôme | Cause / solution |
|---|---|
| Le géocodage reste bloqué, addok ne répond pas | Vérifier `docker compose logs addok`. `invalid syntax (addok.patched.conf, …)` : `addok/addok.conf` doit **se terminer par un retour à la ligne** (le conteneur y ajoute des lignes au démarrage) et ne pas définir `SQLITE_DB_PATH` (l'image utilise `/data/addok.db`). |
| `FormData.append: Expected value … to be an instance of Blob` | Bug de `addok-geocode-stream` 0.27.0 : garder la version `^0.26.0` dans `scripts/package.json`. |
| PostGIS redémarre en boucle (`in 18+, these Docker images are configured to store database data…`) | Avec PostgreSQL 18+, un volume doit être monté sur `/var/lib/postgresql`, pas sur `/var/lib/postgresql/data`. |
| `pnpm update` met à jour les dépendances au lieu de lancer un script | `update` est une commande intégrée de pnpm : utiliser `pnpm update:all`. |
| Repartir d'une base vierge | `docker compose rm -sfv postgis && docker compose up -d postgis` (**supprime toutes les données** ; `-v` supprime aussi le volume). Anciens volumes orphelins : `docker volume prune`. |
| Appliquer `sql/init.sql` sur une base existante | Depuis ce dossier : `PGPASSWORD=password psql -h localhost -p 9000 -U gis -d postgres -f sql/init.sql` (idempotent, sans perte de données). |
