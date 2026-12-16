# La base bénéficiaires du lamp

Le PostgreSQL qui détient la table `beneficiaires` : celle que les pipelines CNAF, MSA et
CNOUS de [data/2026/partners/](../data/2026/partners/) alimentent, et que le passage
FranceConnect interroge désormais avant de fabriquer un code.

```
lamp01/
├── compose.yml            les deux services, integration et prod
├── db-init/               le schéma, chargé par les deux services
│   ├── 00-schema.sql      beneficiaires, le DDL de production au JSON près : aplati
│   ├── 01-beneficiaire-cnaf-extra-field.sql   ce que la CNAF laisse hors du JSON
│   ├── 02-cnaf-fichiers-bruts.sql             les fichiers CNAF bruts, pour la cron FC
│   └── 03-allocataire-origine.sql             allocataire_origine, 'FC' sur les codes de la cron
├── inject_csv.sh          injecte un CSV désigné par son chemin
└── untracked_scripts/     hors dépôt : l'injecteur automatique et son banc
```

## Les deux environnements

| | port | usage |
|---|---|---|
| `integration` | 127.0.0.1:55432 | cible par défaut partout : essais, répétitions, `inject_csv.sh` sans `--env` |
| `prod` | 127.0.0.1:55433 | jamais atteint sans l'avoir nommé explicitement |

Deux volumes nommés distincts : une répétition ne peut pas écrire dans la base dont le site
dépend. Les deux ports n'écoutent que sur la boucle locale — les pipelines tournent sur cette
même machine, rien n'a besoin d'atteindre la base depuis le réseau.

## Démarrer

Le mot de passe n'est pas dans le dépôt, qui est public. Le poser dans `lamp01/.env`
(gitignoré), que Compose lit tout seul :

```bash
printf 'LAMP_DB_PASSWORD=%s\n' '<le mot de passe>' > lamp01/.env
chmod 600 lamp01/.env
docker compose -f lamp01/compose.yml up -d
```

`LAMP_DB_USER` (défaut `u_passsport`) et `LAMP_DB_NAME` (défaut `passsport`) n'ont à être
renseignés que si la base a été créée sous d'autres noms. Sans `LAMP_DB_PASSWORD`, Compose
refuse de démarrer plutôt que de retomber sur une valeur par défaut que personne ne penserait
à changer.

## Changer le schéma

`db-init/` ne s'exécute que sur un volume **vierge** : modifier un de ses fichiers ne change
rien à une base déjà créée. Il n'y a pas de script de migration — on recrée les volumes, puis
on réinjecte les CSV. Exception : `03-allocataire-origine.sql` est idempotent, et la cron
FranceConnect l'applique avant chaque injection. Une base existante reçoit donc la colonne sans
être recréée.

```bash
docker compose -f lamp01/compose.yml down -v     # efface pgdata-integration ET pgdata-prod
docker compose -f lamp01/compose.yml up -d
./lamp01/inject_csv.sh <chaque CSV MSA, CNOUS et CNAF réconcilié>       # puis --env prod
```

`down -v` détruit les deux bases, prod comprise : garder sous la main tous les CSV à
réinjecter avant de le lancer. Recharger aussi les fichiers CNAF bruts (voir
[Les fichiers CNAF bruts](#les-fichiers-cnaf-bruts)).

## Injecter un CSV

```bash
./lamp01/inject_csv.sh data/2026/partners/msa/msa_2026_final.csv          # integration
./lamp01/inject_csv.sh --env prod data/2026/partners/msa/msa_2026_final.csv
```

Il accepte tel quel ce que produisent :

| notebook | fichier | tables alimentées |
|---|---|---|
| `msa/clean_msa_2_after_qf_batch.ipynb`, `msa/clean_msa_2a_aah_aeeh.ipynb` | `DB_MSA_EXPORT_2026`, `DB_MSA_EXPORT_2026_AAH_AEEH` | `beneficiaires` (sans `id_psp` : les codes viennent après, de `generate_new_codes.ipynb`) |
| `cnous/clean_cnous.ipynb` | `DB_CNOUS_EXPORT_2026` | `beneficiaires` |
| `cnaf/reconcile_cnaf_raw_with_codes.ipynb` | `CNAF_RECONCILED_PATHFILE_2026` | `beneficiaires` **et** `beneficiaire_cnaf_extra_field` |
| cron `franceconnect/run_fc_pipeline.sh` | `fc-lamp01.csv` du dossier de passage | `beneficiaires` **et** `beneficiaire_cnaf_extra_field` |

Les CSV portent l'allocataire et son adresse en JSON, dans les colonnes `allocataire` et
`adresse_allocataire`, comme la production les stocke. La base lamp01, elle, n'a pas de
colonne JSON : l'injection **aplatit** chaque clé dans sa colonne, `allocataire_<clé>` et
`adresse_allocataire_<clé>` (`{"matricule": "…"}` → `allocataire_matricule`). La liste des
colonnes aplaties est lue dans le schéma, rien n'est codé en dur dans le script. Et une clé
sans colonne correspondante fait échouer toute l'injection, qui la nomme, plutôt que d'être
perdue en silence : il suffit alors d'ajouter la colonne à `00-schema.sql`.

Chaque colonne du CSV qui n'existe pas dans `beneficiaires` mais existe dans
`beneficiaire_cnaf_extra_field` est chargée dans cette dernière, reliée par `id_psp`, dans la
même transaction que les bénéficiaires. Une colonne absente des deux, ou fournie à la fois
en colonne et dans le JSON, fait échouer le pré-vol.

Le fichier CNAF réconcilié porte les codes déjà distribués par les deux `*cnaf*-with-codes.csv` :
il **remplace** ces fichiers dans la base, il ne s'y ajoute pas. Si leurs `id_psp` y sont déjà,
la contrainte `beneficiaires_id_psp_unique` fait échouer toute l'injection, sans rien écrire.

C'est l'outil d'injection **manuelle** des sorties de notebooks. Le dépôt automatique de la
cron FranceConnect vers la production, lui, passe par `/nfs/run` et par l'injecteur de
`untracked_scripts/`, qui scanne ce répertoire tout seul : les deux ne se marchent pas dessus.
La même cron reporte ensuite ses codes dans lamp01 avec cet outil-ci, depuis `fc-lamp01.csv` :
le CSV déposé plus les colonnes `cnaf_*`, que l'injecteur de production refuserait.

## Les champs supplémentaires CNAF

La CNAF ne sérialise dans le JSON `allocataire` que le tronc commun (qualité, matricule, nom,
prénom, contact) - son "nom" y est déjà le nom d'usage (RESPDOS). Son nom de naissance, sa
date, son genre et son lieu de naissance, que `reconcile_cnaf_raw_with_codes.ipynb` retrouve
dans le fichier brut, vont dans `beneficiaire_cnaf_extra_field`, une ligne par `id_psp`, sous
des colonnes préfixées `cnaf_` (`cnaf_allocataire_date_naissance`…). Le préfixe est
nécessaire : l'injection range d'abord une colonne du CSV dans `beneficiaires`, qui a déjà
`allocataire_date_naissance` et consorts, aplatis du JSON des autres partenaires.

```sql
SELECT b.*, e.*
FROM beneficiaires b
LEFT JOIN beneficiaire_cnaf_extra_field e USING (id_psp);
```

Une table à part plutôt que des colonnes de plus dans `beneficiaires` : seules les lignes CAF
les portent, et seulement dans lamp01. La suppression d'un
bénéficiaire emporte sa ligne (`ON DELETE CASCADE`). Seules les lignes CNAF d'origine ARS ont la
date et le lieu de naissance : la CNAF ne les remplit pas pour l'AAH et l'AEEH.

La cron FranceConnect y écrit aussi la ligne de chaque code qu'elle fabrique sous l'organisme
`CAF` — nom de naissance, date et genre, toujours remplis. Sa ligne `beneficiaires` porte le nom
de naissance dans `nom`, là où les stratégies CAF de `match_beneficiaires.sql` attendent le nom
d'usage de la CNAF : sans cette ligne, un bénéficiaire remis en `eligible_pending` ne serait
jamais retrouvé et recevrait un second code. Les lignes MSA et CNOUS de la cron reçoivent une
ligne vide, qu'aucune stratégie ne lit.

## Les fichiers CNAF bruts

`cnaf_fichiers_bruts` contient toutes les lignes des deux fichiers CNAF de 2026 : le fichier
principal (`fichier` = 1) et le fichier AEEH du 06/10 (`fichier` = 2). Elle contient les lignes
codées comme les autres. Les valeurs sont déjà mises en forme : matricule sur 7 chiffres, dates
ISO, qualité M/Mme, adresse découpée comme celle des CSV CNAF.

La cron FranceConnect la lit avec `export_cnaf_candidats.sql`. Avant de fabriquer un code à un
bénéficiaire CAF que `match_beneficiaires.sql` n'a pas retrouvé, elle cherche l'enfant dans ces
lignes, sur ses cinq champs d'identité. Quand une seule correspondance existe, la ligne part en
production et dans lamp01 avec le matricule, le code organisme et l'adresse de la CNAF.
API Particulier ne donne aucun de ces champs.

La table se charge une première fois, puis à chaque nouveau fichier CNAF, et après tout
`down -v` :

```bash
cd data && source .venv/bin/activate
read -rsp 'LAMP_DB_PASSWORD : ' PGPASSWORD && export PGPASSWORD && echo
python 2026/partners/cnaf/export_cnaf_fichiers_bruts.py - \
  | psql -h 127.0.0.1 -p 55432 -U u_passsport -d passsport -1 -v ON_ERROR_STOP=1 \
         -f ../lamp01/load_cnaf_fichiers_bruts.sql
```

- **Base visée** : celle que lit la cron, donc le port de `LAMP_DB_PORT` dans `data/.env`
  (55432, `integration`, par défaut ; 55433 pour `prod`). L'autre base n'en a pas besoin :
  inutile d'y occuper la place.
- **Fichiers lus** : ceux que désignent `CNAF_PATHFILE_2026` et `CNAF_PATHFILE_10_06_2026`, dans `data/.env`.
- **Aucun fichier intermédiaire** : le CSV passe directement dans `psql`. Les comptes du
  script s'affichent sur la sortie d'erreur.
- **Rechargement** : `load_cnaf_fichiers_bruts.sql` crée la table si elle manque, puis remplace
  son contenu en une seule transaction. Il affiche les comptes par fichier et la taille de la table.
- **Échec** : si le script Python échoue, `psql` ne reçoit aucune ligne et annule tout. La
  table garde alors son contenu précédent.
- **Table vide** : la cron s'arrête avant de fabriquer des codes plutôt que de les fabriquer
  sans complément.

**Place disque.** Le lamp en a peu. La table ne garde que ce qui peut changer un verdict ou un complément :

- **Lignes** : les enfants nés entre le 01/01/1996 et le 31/12/2020, c'est-à-dire les fenêtres
  AAH, AEEH et QF réunies. Une ligne du fichier AEEH identique à une ligne du fichier principal,
  hors `fichier`, est écartée.
- **Colonnes** : pas de lieu de naissance de l'allocataire. Ce critère ne fait qu'ajouter des
  points au score, et FranceConnect ne le renseigne pas.
- **Stockage** : une valeur vide est stockée en `NULL`. L'index sur `date_naissance` est un BRIN,
  qui ne pèse que quelques Ko parce que les lignes arrivent triées par date.

Pendant un rechargement, les anciennes lignes occupent encore le disque jusqu'au commit :
prévoir environ deux fois la taille affichée.

## Les index de rapprochement

`match_beneficiaires.sql` est le seul lecteur de `beneficiaires` qui compte : les index de production qu'il
n'utilise pas ont été retirés. Il interroge la table par **stratégie** : une requête par
(situation, caisse), chacune ancrée sur une égalité. Trois index la servent — les deux
index d'expression reposent sur `normalise_recherche`, IMMUTABLE, ce qui les rend possibles :

```sql
beneficiaires_allocataire_matricule_idx (allocataire_matricule)
beneficiaires_match_nom_idx             (exercice_id, organisme, situation, normalise_recherche(nom))
beneficiaires_match_allocataire_nom_idx (exercice_id, organisme, situation, normalise_recherche(allocataire_nom))
```

Le premier sert la route boursier (l'INE) ; le deuxième, les stratégies qui cherchent le
bénéficiaire (AAH, et QF côté CAF, qui joint ensuite `beneficiaire_cnaf_extra_field` par sa
clé primaire) ; le troisième, celles qui cherchent l'allocataire (AEEH, et QF côté MSA).

## Le schéma de production

`db-init/` n'est plus le DDL de production : il en diffère par l'aplatissement du JSON et
par ses index, réduits à ceux du rapprochement. Le
banc de test de l'injecteur automatique (`untracked_scripts/test/`), qui écrit dans les vraies
bases où le JSON reste, charge donc sa propre copie figée du DDL de production, et non ce
dossier. Les valeurs d'énumération des deux sont déduites du code des pipelines partenaires,
pas d'un dump de production — **les réaligner sur la vraie base**, une valeur manquante ferait
passer les tests et échouer la production.
