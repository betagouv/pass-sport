# suppression — report dans lamp01 des bénéficiaires supprimés en production

La production supprime des bénéficiaires à partir d'un fichier `beneficiaires-suppression-*.csv`
déposé **à la main** dans `/nfs/run`. Son injecteur le traite (préproduction puis production) et le
range dans `succes/` ou `failed/` : voir
[l'expression de besoin](../../../lamp01/expression-besoin-suppression-beneficiaires.md).

`run_suppression_lamp01.sh` répercute ensuite ces suppressions dans lamp01. Il tourne toutes les
10 minutes (crontab `pass-sport-suppression-lamp01`, voir
[deploy/ansible/README.md](../../../deploy/ansible/README.md)) et ne lit que `/nfs/run/succes/` :
seul le rangement dans `succes/` prouve que la production a été modifiée.

```bash
cd /srv/pass-sport/data/2026/suppression
./run_suppression_lamp01.sh --dry-run   # rien n'est retiré, appliques.csv inchangé
./run_suppression_lamp01.sh
```

## Déposer un fichier

CSV UTF-8, fins de ligne LF, une seule colonne `id_psp`, sans doublon. Le nom porte le nombre de
codes et l'horodatage, et le dépôt passe par un fichier caché renommé ensuite, pour que l'injecteur
ne lise jamais un fichier à moitié copié :

```bash
n=$(( $(wc -l < codes.csv) - 1 ))
name="beneficiaires-suppression-$n-$(date '+%Y-%m-%dT%H-%M-%S').csv"
cp codes.csv "/nfs/run/.$name.partiel" && mv "/nfs/run/.$name.partiel" "/nfs/run/$name"
```

## Règle : miroir de la production

Le script lit la section `PRODUCTION` du log que l'injecteur range à côté du CSV, une ligne
`statut;id_psp` par code :

| Statut en production | lamp01 |
|---|---|
| `supprime` | retiré |
| `introuvable` | retiré : le code n'existe pas en production |
| `inscrit` | **gardé** |
| `bloque` | **gardé** |

Un code gardé par la production reste dans lamp01. Sans lui, `match_beneficiaires.sql` ne
retrouverait plus la personne et la cron FranceConnect lui fabriquerait un second code. La
suppression emporte la ligne de `beneficiaire_cnaf_extra_field` (`ON DELETE CASCADE`).

Les retraits d'un fichier se font dans une seule transaction.

La base Scalingo (`eligibility_results`) n'est pas mise à jour, puisqu'elle sera décommissionnée.
D'ici là, l'espace FranceConnect continue d'afficher un code supprimé.

## Passages

- Les fichiers de `succes/` pas encore appliqués sont traités du plus ancien au plus récent
  (horodatage du nom). Les deux rangements de l'injecteur sont lus : `succes/<nom>/<nom>.csv` et
  `succes/<nom>.csv`, chacun avec son `.log` à côté.
- Un fichier appliqué est noté dans `run/appliques.csv`. Il n'est jamais rejoué.
- Les fichiers de `failed/` sont ignorés : la production n'a rien supprimé.
- Rien à appliquer : sortie immédiate, aucune trace.
- Un passage encore en cours : le suivant s'arrête (`ignore-verrou` dans `run/passages.log`).

Chaque passage avec du travail a son dossier `run/<horodatage>[-dry-run]/`, pointé par
`run/latest` :

```text
run/
├── appliques.csv          fichier;applique_le;retires_lamp01;absents_lamp01;gardes_production
├── passages.log           une ligne par passage : succes, echec ou ignore-verrou
├── latest -> 2026-12-07T10-10-00
└── 2026-12-07T10-10-00/
    ├── run.log
    └── beneficiaires-suppression-3-2026-12-07T10-00-00/
        ├── statuts-production.csv   statut;id_psp lus dans le log de production
        ├── a-retirer.csv            les codes supprime et introuvable
        └── lamp01.csv               retire;<id_psp> ou absent;<id_psp> (déjà absent de lamp01)
```

## Échecs

Le passage s'arrête en `echec`, sans toucher lamp01 pour ce fichier ni pour les suivants, si :

- le `.log` est absent ;
- la section `PRODUCTION` ne donne pas un statut, et un seul, à chaque code du CSV ;
- `psql` échoue.

Le fichier n'est pas noté dans `appliques.csv` : le passage suivant le reprend tel quel. Corriger
la cause (log incomplet : voir avec ATE), puis attendre le passage suivant ou le lancer à la main.

## Configuration

`data/.env`, l'environnement de l'appelant l'emporte :

| Variable | Défaut |
|---|---|
| `LAMP_DB_PASSWORD` | obligatoire |
| `LAMP_DB_HOST` / `LAMP_DB_PORT` / `LAMP_DB_USER` / `LAMP_DB_NAME` | `127.0.0.1` / `55432` / `u_passsport` / `passsport` |
| `FC_PROD_DROP_DIR` | `/nfs/run` |
| `SUPPRESSION_RUN_DIR` | `data/2026/suppression/run` |

## Tests

Bout en bout, contre un lamp01 jetable (docker, schéma de `lamp01/db-init/`) :

```bash
cd data && source .venv/bin/activate && pytest 2026/suppression/test_run_suppression_lamp01.py
```
