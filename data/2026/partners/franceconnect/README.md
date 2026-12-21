# Source franceconnect — fabriquer des codes pour les `eligible_pending`

Cette source n'est pas un fichier partenaire : c'est une requête sur la table
`eligibility_results` du worker, en production.

Le parcours FranceConnect du site n'écrit plus que deux des verdicts documentés dans
[worker/src/db/schema.ts](../../../../worker/src/db/schema.ts) : `not_eligible` quand aucune
route n'est ouverte, et `eligible_pending` quand les réponses d'API Particulier en ouvrent une.
Ce second-là n'est pas terminal : il désigne quelqu'un que **nos** règles jugent
éligible et à qui aucun code n'a été servi — ce parcours n'interroge plus la base LCA du tout,
son `pass_sport_code` est donc toujours NULL et il n'a reçu que l'accusé de réception de sa
demande. Ce dossier est ce qui transforme cette promesse en code.

## Les 6 étapes, dans cet ordre

| # | Quoi | À la main | En ligne de commande |
|---|------|-----------|----------------------|
| 1 | Extraire les `eligible_pending` de la base | `export_eligible_pending.sql` | idem |
| 2 | Nettoyer vers le schéma PSP | `clean_franceconnect.ipynb` | `fc_pipeline.py clean` |
| 3 | Chercher chacun dans la base bénéficiaires | `match_beneficiaires.sql` | idem |
| 4 | Marquer les **retrouvés** `eligible_confirmed` | `writeback_confirmed.sql` | idem |
| 5 | Fabriquer les codes des **non retrouvés** | `../generate_new_codes.ipynb` avec `SOURCE = 'FC'` | `fc_pipeline.py codes` |
| 6 | Marquer les servis `eligible_confirmed`, code compris, en base | `writeback_codes.ipynb` puis `writeback_verdict.sql` | `fc_pipeline.py writeback` puis les `.sql` |

**L'étape 3 est ce qui remplace l'appel LCA** que ce parcours ne fait plus. Sans elle, une
personne déjà présente dans la base bénéficiaires — parce que la CNAF, la MSA ou le CNOUS
l'ont déclarée — recevrait un second code. Elle doit passer **avant** l'étape 5 : un code
tiré est comptabilisé dans `EXISTING_CODES_PATHFILE_2026` et ne se reprend pas.

⚠️ **Deux bases, à ne pas confondre.** Les étapes 1, 4 et 6 visent la base du site, sur
Scalingo, à travers un tunnel. L'étape 3 vise la base bénéficiaires locale du lamp
([lamp01/](../../../../lamp01/)), en direct.

```mermaid
flowchart TD
    DB[("eligibility_results<br/>verdict = eligible_pending")]
    LAMP[("base bénéficiaires du lamp<br/>CNAF + MSA + CNOUS + codes FC")]

    DB -->|"1 · export_eligible_pending.sql"| F1["fc_2026_eligible_pending.csv<br/>export brut"]
    F1 -->|"2 · fc_pipeline.py clean"| F2["DB_FC_EXPORT_2026<br/>schéma PSP"]
    F1 -->|"2 · fc_pipeline.py clean --match-out"| M1["fc_2026_match_candidates.csv<br/>colonnes de rapprochement"]
    F1 -->|"2 · fc_pipeline.py clean --cnaf-extra-out"| C1["fc_2026_cnaf_extra_field.csv<br/>champs CNAF des codes CAF"]

    M1 -->|"3 · match_beneficiaires.sql"| LAMP
    LAMP -->|"retrouvés"| M2["fc_2026_confirmed.csv<br/>eligibility_result_id;id_psp"]
    LAMP -->|"non retrouvés"| M3["ids des non-appariés"]
    M2 -->|"4 · writeback_confirmed.sql<br/>verdict eligible_confirmed"| DB

    F2 --> SPLIT{"fc_pipeline.py<br/>split-matched"}
    M3 --> SPLIT
    SPLIT -->|"non-appariés seuls"| F2B["fc_2026_non_apparies.csv"]

    F2B -->|"export_cnaf_candidats.sql"| CNAF[("cnaf_fichiers_bruts du lamp<br/>les 2 fichiers CNAF")]
    CNAF -->|"lignes aux dates des non-appariés CAF"| ENR{"fc_pipeline.py<br/>enrich-cnaf"}
    F2B --> ENR
    M1 --> ENR
    ENR -->|"unique : + matricule, code organisme, adresse"| F2C["fc_2026_non_apparies_cnaf.csv"]
    ENR -->|"unique déjà codé : son plus ancien code"| R1["cnaf/fc_2026_confirmed.csv<br/>eligibility_result_id;id_psp"]
    R1 -->|"writeback_confirmed.sql -v rapprochement=cnaf"| DB
    F2C -->|"5 · fc_pipeline.py codes"| F3["AAAA-MM-JJ-fc-with-codes.csv<br/>+ pass_sport_code, + eligibility_result_id"]
    F3 -. met à jour .-> CODES[("EXISTING_CODES_PATHFILE_2026<br/>codes déjà distribués")]
    F3 -->|"6 · fc_pipeline.py writeback"| F4A["fc_2026_writeback.csv<br/>eligibility_result_id;id_psp"]
    F3 -->|"6 · fc_pipeline.py writeback"| F4B["AAAA-MM-JJ-fc-prod.csv<br/>sans colonne technique"]
    F3 -->|"6 · fc_pipeline.py writeback --lamp-out"| F4C["fc-lamp01.csv<br/>CSV de prod + colonnes cnaf_*"]
    C1 --> F4C
    F4A -->|"writeback_verdict.sql"| DB
    F4B -->|"copie + renommage atomique"| DEPOT["beneficiaires-insertion-N-TS.csv<br/>déposé dans FC_PROD_DROP_DIR"]
    DEPOT -->|"injecteur de production"| SUCCES["FC_PROD_DROP_DIR/succes/"]
    SUCCES -.->|"attendu avant"| F4C
    F4C -->|"inject_csv.sh"| LAMP
```

### Comment le rapprochement identifie quelqu'un

**Une stratégie par (situation, caisse)**, choisie par la `situation` et l'`organisme` du
candidat (résolus par `clean_fc_lib`), et qui ne cherche que les lignes de base portant cette
même situation et cette même caisse (plus `exercice_id` et un `id_psp` non nul). Le verdict
est **strict** : un candidat est apparié ssi sa stratégie retourne **exactement un** `id_psp`
distinct. Zéro = non apparié → code neuf. Plusieurs : non apparié aussi pour l'AAH et le
boursier, sans départageur.

**Le premier code de l'enfant** (stratégies `aeeh_*` et `qf_*`) : plusieurs `id_psp` veut dire
que l'enfant a déjà plusieurs codes — un par parent, ou un fichier partenaire codé par-dessus
un code FranceConnect (le lot CNAF AEEH du 14/10 en a laissé une centaine à trois codes). Chaque
ligne atteinte correspond à l'enfant sur son identité complète et à l'un des allocataires du
foyer : le candidat reçoit la plus ancienne (`beneficiaires.created_at`, NULL en dernier, puis le
plus petit `id_psp`) au lieu d'un code de plus. Les deux parents repartent ainsi avec le même
code. Les codes déjà distribués ne sont pas touchés. Le récap compte ces appariements dans
`par_premier_code`, en plus de leur stratégie.

**Un enfant est cherché sous sa situation, puis sous l'autre** (AEEH ↔ jeune), seulement si la
première n'atteint personne. Les sources ne classent pas les deux aides pareil : ce pipeline met
en `jeune` un enfant couvert par le quotient même s'il touche l'AEEH, dn-pipeline met en `AEEH` une
AEEH déclarée, les fichiers CNAF déclarent l'AEEH sans regarder le quotient. Le repli applique la
stratégie de la ligne de base atteinte (`aeeh_*` sur une ligne AEEH, `qf_*` sur une ligne jeune),
dans la même caisse. Un enfant codé sous les deux situations reçoit celui de la sienne. Le récap
compte ces appariements dans `par_repli_situation`.

**Un étudiant est cherché entre la route boursier et celle de l'enfant**, en dernier palier :
le même étudiant peut être codé `boursier` par sa propre connexion et `AEEH`/`jeune` par celle de
son parent (le worker n'interroge le CNOUS sur un enfant que si ni le QF ni l'AEEH ne le
couvrent). Un candidat boursier que son INE n'atteint pas est cherché sur les lignes AEEH/jeune,
un enfant AEEH/jeune que rien n'atteint sur les lignes `cnous`/`boursier` — sur l'identité du
bénéficiaire seule (nom sous ses deux formes, prénoms contenus dans un sens ou dans l'autre,
genre, naissance), verdict strict inchangé. Ces appariements sont comptés dans
`par_repli_situation`.

**Au moins un des deux allocataires du foyer** (AEEH et jeune) : la base partenaire porte le
responsable dossier, qui peut être l'AUTRE parent que celui qui s'est connecté. Chaque candidat
présente donc jusqu'à deux personas allocataire — le connecté, et le conjoint quand
`resolve_allocataire_conjoint` en identifie un — et la stratégie apparie si l'un des deux
atteint la ligne. Le verdict reste posé par candidat : deux personas sur la même personne
comptent pour un `id_psp` ; un code par parent relève du premier code de l'enfant.

| stratégie | allocataire | bénéficiaire |
|---|---|---|
| **boursier** | `allocataire_matricule` = INE, exact — le CNOUS y range l'INE du boursier ; rien d'équivalent CNAF/MSA. Même clé que l'étudiant se connecte ou que son parent le fasse | — |
| **AAH MSA** | — | nom de **naissance** (`family_name`) · prénoms ⊆ · genre · naissance |
| **AAH CAF** | — | nom d'**usage** (`preferred_username`), ou nom de **naissance** (`family_name`) confronté à `beneficiaire_cnaf_extra_field` · prénoms ⊆ · genre · naissance |
| **AEEH MSA** | *l'un des deux allocataires du foyer* : nom de naissance · prénoms ⊆ · qualité (M/Mme) · naissance | nom · prénoms stricts · genre · naissance |
| **AEEH CAF** | *l'un des deux allocataires du foyer* : nom d'usage (`RESPDOS`), ou nom de naissance confronté à `beneficiaire_cnaf_extra_field` · prénoms ⊆ · qualité · *pas* de naissance (la CNAF ne la sérialise pas) | nom (`NOMENF`, accepté sous ses deux formes candidat) · prénoms stricts · genre · naissance |
| **jeune MSA** | *l'un des deux allocataires du foyer* : nom de naissance · prénoms ⊆ · qualité · naissance | nom · prénoms ⊆ · genre · naissance |
| **jeune CAF** | *l'un des deux allocataires du foyer* : nom de **naissance**, genre et naissance depuis `beneficiaire_cnaf_extra_field` (rempli pour l'origine ARS, la population QF, et pour les codes CAF de ce dossier) · prénoms ⊆ | nom (deux formes) · prénoms ⊆ · genre · naissance |

**⊆ — le containment des prénoms** : les prénoms venus de la base LAMP doivent être
**contenus** dans les prénoms FranceConnect — sous-ensemble de mots, ordre libre, après
normalisation des deux côtés. La CNAF ne stocke qu'un prénom (`PRENOMDOS`, `NOMENF`),
FranceConnect les porte tous.

**Les codes fabriqués ici, eux aussi, doivent être retrouvés** — un bénéficiaire remis en
`eligible_pending` côté worker repasse par le rapprochement. Une ligne que la cron injecte sous
l'organisme `CAF` porte le nom de naissance dans `nom`, là où les stratégies CAF attendent le nom
d'usage de la CNAF, et FranceConnect ne sert pas toujours de `preferred_username` : elles ne la
retrouvent que par `beneficiaire_cnaf_extra_field`. La cron y écrit donc la ligne de chacun de
ses codes CAF (`fc-lamp01.csv`, voir [Étape 4](#étape-4--write-back)), avec exactement les
valeurs que le candidat présentera au passage suivant
(`clean_fc_lib.build_cnaf_extra_field_rows`). Limite connue : en QF et en AEEH, la base garde les
prénoms du pivot quand le candidat présente ceux de la caisse — si le pivot en porte davantage,
le containment échoue et un code neuf est fabriqué.

**AAH, cas particulier** : la caisse est indéterminable depuis l'API (aucun appel
`quotient_familial` sur cette route), les **deux** stratégies sont donc essayées. Concluant
ssi exactement une des deux retourne exactement une ligne et l'autre aucune — deux stratégies
à une ligne, même identique, restent inconcluantes.

Côté candidat, les noms viennent de la réponse `quotient_familial` d'abord (le vocabulaire
même de la caisse), du pivot FranceConnect en repli : nom de naissance =
`qf_allocataires[].nom_naissance` à défaut `family_name`, nom d'usage =
`qf_allocataires[].nom_usage` à défaut `preferred_username`. Pour un enfant, l'usage est
celui que le worker stocke dans `enfant_identite`, à défaut `qf_enfants[].nom_usage` ; sur
une ligne `self`, c'est celui de l'allocataire.

Le **conjoint** est l'autre entrée du couple `qf_allocataires`, une fois le connecté identifié
par la date de naissance du pivot, à défaut par son nom de naissance ; toujours ambigu → pas de
persona conjoint, le rapprochement se fait comme avant sur le seul connecté. Sa date, sa
qualité et son genre sont ceux de **l'entrée elle-même** (`date_naissance`, `sexe`), pas ceux
du pivot : c'est une autre personne. Le worker persiste la même identification dans
`eligibility_results.allocataire_conjoint_identite` (au vocabulaire pivot), mais le pipeline
lit toujours `qf_allocataires` depuis `eligibility_history` — ce qui couvre aussi les lignes
antérieures à cette colonne.

À la main, `fc_2026_eligible_pending.csv` et `DB_FC_EXPORT_2026` sont réécrits à chaque passage.
La cron, elle, range tout ce qu'un passage produit dans son propre dossier horodaté — voir
[Un dossier par passage](#un-dossier-par-passage). `EXISTING_CODES_PATHFILE_2026` seul survit à
travers les passages : c'est la mémoire des codes déjà distribués, toutes sources confondues.

Les notebooks et la ligne de commande appellent les **mêmes fonctions**, dans
[fc_pipeline.py](fc_pipeline.py) : passer à la main et passer automatiquement ne peuvent pas
diverger. Les notebooks gardent leur intérêt pour regarder les comptes d'un passage et
reprendre une étape isolément.

**L'étape 4 n'est pas optionnelle.** La génération de codes déduplique les *codes*, jamais
les *personnes* : sans elle, le prochain passage réextrairait les mêmes bénéficiaires et leur
fabriquerait un second code. C'est elle qui bascule les lignes traitées en
`eligible_confirmed` avec leur code, que l'étape 1 exclut ensuite. La question ne se pose pas pour les fichiers partenaires, qui sont des
exports figés ; ici la table continue de vivre entre deux passages.

## Passage automatique — la cron

[run_fc_pipeline.sh](run_fc_pipeline.sh) enchaîne les 4 étapes sans interaction : il ouvre et
referme lui-même le tunnel Scalingo, et dépose le CSV final dans `FC_PROD_DROP_DIR`
(`/nfs/run` par défaut), d'où il est injecté en base de production. Il attend que l'injecteur de
production range le fichier dans `succes/`, reporte alors ses bénéficiaires dans la base
bénéficiaires du lamp, et finit en posant le job `fc_code_emails` du worker, qui envoie leur
code par courriel — voir [Après le write-back](#après-le-write-back).

L'entrée de crontab n'est plus posée à la main : elle l'est par
[deploy/ansible/lamp-setup.yml](../../../../deploy/ansible/lamp-setup.yml), qui la nomme
`pass-sport-fc` — rejouer le playbook ne la duplique donc pas.

```crontab
*/30 6-23 * * * /chemin/vers/data/2026/partners/franceconnect/run_fc_pipeline.sh
```

⚠️ **Elle est posée désactivée (commentée) par défaut.** Le passage dépose un CSV en
production et marque `eligibility_results` : il ne part seul qu'une fois l'empreinte SSH
Scalingo amorcée à la main et un [passage à blanc](#passage-à-blanc) validé. Pour
l'activer, rejouer le playbook avec `--extra-vars pass_sport_fc_cron_enabled=true` — voir
[deploy/ansible/README.md](../../../../deploy/ansible/README.md).

Ce que le script garantit, et qu'un passage à la main doit respecter aussi :

- **le dépôt vient après le marquage.** Le CSV ne part vers `FC_PROD_DROP_DIR` qu'une fois la
  base marquée *et* le marquage vérifié par `check_writeback.sql`. Un fichier déposé sans
  marquage ferait fabriquer un second code aux mêmes personnes au passage suivant ;
- **la production d'abord.** La base bénéficiaires et le job courriel attendent que l'injecteur
  de production ait rangé le dépôt dans `FC_PROD_DROP_DIR/succes/` : la base bénéficiaires ne
  doit porter aucun code que la production n'a pas (un rapprochement ultérieur confirmerait
  quelqu'un avec un code qui n'ouvre rien), et aucun code n'est envoyé avant d'ouvrir quelque
  chose. Le report dans la base bénéficiaires est joué puis annulé avant le marquage, pour
  qu'un refus se voie avant que quiconque soit marqué ;
- **un passage inachevé bloque les suivants.** Du marquage Scalingo jusqu'au report dans la base
  bénéficiaires, `run/a-reprendre` désigne le passage. Chaque passage réel commence par le
  terminer — attendre `succes/` (au plus `FC_ATTENTE_PROD_MIN` minutes), puis reporter dans la
  base bénéficiaires — et s'arrête en `echec` tant qu'il n'y arrive pas, sans poser de job
  courriel sauf quand seul le report manque (les codes sont alors en production) : dépôt
  toujours pas rangé (le passage suivant reprend l'attente), report refusé (le
  passage suivant le retente), dépôt rangé dans `failed/` ou passage arrêté avant le dépôt (à
  traiter à la main, puis supprimer `run/a-reprendre`). Un dépôt rangé dans `failed/` n'est
  jamais rejoué ; ses bénéficiaires sont pourtant marqués `eligible_confirmed` avec leur code
  dans Scalingo : supprimer le témoin sans les avoir traités laisserait le job courriel leur
  envoyer un code que la production n'a pas ;
- **un seul passage à la fois** — un verrou `flock` fait renoncer un passage qui en
  chevaucherait un autre, pour la même raison ;
- **rien à traiter n'est pas une erreur** : si l'export ne rend qu'un en-tête, le script sort
  en 0 sans rien déposer. C'est le cas nominal d'une cron plus fréquente que les
  resoumissions, et c'est aussi la preuve que le passage précédent a bien refermé la boucle ;
- **le job courriel est posé à chaque sortie réussie**, même sans nouveau bénéficiaire : il
  retente les courriels échoués et sert les appariés d'un passage précédent. Il ne l'est ni
  sur une erreur ni quand le verrou est déjà pris — le passage suivant s'en charge.

Une panne durable prévient les opérateurs : [alerte_echecs.sh](alerte_echecs.sh), enchaîné
après chaque passage par la même ligne de crontab, envoie un seul courriel après 3 passages
`echec` d'affilée, ou 3 passages `ignore-verrou` (un passage bloqué), et retient l'envoi dans
`run/alerte-echec-envoyee` / `run/alerte-blocage-envoyee` — voir
[deploy/ansible/README.md](../../../../deploy/ansible/README.md#alerte-courriel-quand-le-passage-fc-est-en-panne).

### Passage à blanc

Avant d'activer la cron, ou pour juger l'appariement sur les données du moment :

```bash
./run_fc_pipeline.sh --dry-run
cat run/latest/run.log
```

Le passage est joué en entier, sur les vraies bases, mais n'écrit rien hors de son dossier
(`run/<AAAA-MM-JJTHH-MM-SS>-dry-run/`) :

| Étape | En passage à blanc |
| --- | --- |
| extraction, nettoyage, rapprochement | réels — ils ne font que lire |
| write-backs Scalingo (étapes 4 et 6) | joués avec leur contrôle dans la transaction, puis annulés (`psql -v dry_run=1`) |
| génération des codes | sur une copie de `EXISTING_CODES_PATHFILE_2026`, effacée en sortie |
| dépôt dans `FC_PROD_DROP_DIR` | aucun ; `fc-prod.csv` reste dans le dossier, et un dépôt non consommé n'est qu'un avertissement |
| attente de `succes/`, reprise d'un passage inachevé | aucune ; un `run/a-reprendre` présent n'est qu'un avertissement |
| report dans la base bénéficiaires | `inject_csv.sh --dry-run` sur `fc-lamp01.csv`, avant le marquage : chargement, contrôles et INSERT, puis annulation |
| job `fc_code_emails` | non posé, rien n'est écrit dans Redis |

Ce qui ferait échouer un passage réel le fait échouer aussi : un code apparié à deux candidats,
un marquage incomplet, une colonne refusée par l'injection. Les comptes par stratégie du
rapprochement et ceux des deux write-backs se lisent dans le journal.

Annuler n'est pas tout à fait ne rien toucher : le temps de leur transaction, les write-backs
verrouillent les lignes `eligibility_results` du passage, et un identifiant tiré d'une séquence
n'est pas rendu.

### Un dossier par passage

Tout ce qu'un passage produit est rangé dans `FC_RUN_DIR/<AAAA-MM-JJTHH-MM-SS>/` (`run/` de ce
dossier par défaut), et rien n'y est effacé :

```text
run/
├── passages.log                        une ligne par passage, quelle qu'en soit l'issue
├── a-reprendre                         le passage dont les codes n'ont pas encore atteint
│                                       la production et la base bénéficiaires
├── latest -> …                         le dernier passage
├── derniere-erreur -> …                le dernier passage en échec
└── 2026-09-14T04-30-00/
    ├── STATUT                          la ligne de passages.log de ce passage
    ├── run.log                         son journal complet
    ├── fc_2026_eligible_pending.csv    étape 1, export brut
    ├── fc_2026_clean.csv               étape 2, schéma PSP
    ├── fc_2026_match_candidates.csv    étape 2, candidats au rapprochement
    ├── fc_2026_cnaf_extra_field.csv    étape 2, champs CNAF des codes CAF
    ├── fc_2026_confirmed.csv           étape 3, appariés
    ├── fc_2026_non_apparies_ids.csv    étape 3
    ├── fc_2026_non_apparies.csv        étape 4
    ├── fc_2026_cnaf_candidats.csv      complément CNAF, lignes CNAF lues dans le lamp
    ├── fc_2026_non_apparies_cnaf.csv   complément CNAF, entrée de l'étape 5
    ├── fc_2026_cnaf_enrichissement.csv complément CNAF, verdict de chaque ligne CAF
    ├── cnaf/fc_2026_confirmed.csv      complément CNAF, codes existants redonnés
    ├── fc-with-codes.csv               étape 5
    ├── fc_2026_writeback.csv           étape 6
    ├── fc-prod.csv                     étape 6, copie exacte du fichier déposé
    ├── fc-lamp01.csv                   étape 6, reporté dans la base bénéficiaires
    ├── depose                          chemin du fichier déposé
    ├── en-production                   où l'injecteur l'a rangé dans succes/
    └── lamp01                          témoin du report dans la base bénéficiaires
```

Horodaté à la seconde, là où les notebooks s'en tiennent au jour : une cron peut passer plusieurs
fois par jour. Seuls restent hors du dossier `EXISTING_CODES_PATHFILE_2026`, mémoire commune à
tous les passages, et le fichier déposé dans `FC_PROD_DROP_DIR`.

Pour retrouver un échec, l'index suffit — le nom du dossier est en première colonne :

```bash
grep echec run/passages.log        # tous les passages en erreur
cat run/derniere-erreur/run.log    # le journal du dernier
```

```text
2026-09-14T04-30-00  succes           0  1 déposé(s) (beneficiaires-insertion-1-2026-09-14T04-30-00.csv), 1 apparié(s)
2026-09-14T10-30-00  rien-a-faire     0  aucun eligible_pending
2026-09-14T12-30-00  succes           0  0 déposé, 1 apparié(s)
2026-09-14T16-30-00  echec            3  étape 6/6 — codes fabriqués — échec (code 3) ligne <n> : psql "$FC_DATABASE_URL" -v ON_ERROR_STOP=1 "$@"
2026-09-14T16-30-02  ignore-verrou    0  un autre passage est déjà en cours
```

Un passage écarté par le verrou n'a pas de dossier, seulement sa ligne. Un dossier sans `STATUT`
est celui d'un passage tué sans avoir pu se clore (`kill -9`, coupure). Toute sortie non nulle
reste une anomalie, que cron envoie par courriel.

**Après un échec marqué « codes fabriqués »**, reprendre à la main à partir de
`writeback_codes.ipynb` avec le `fc-with-codes.csv` **du dossier de ce passage**, jamais celui
d'un autre, et **sans jamais rejouer le rapprochement ni la génération** — les codes sont déjà
comptabilisés dans `EXISTING_CODES_PATHFILE_2026`, y compris lorsque le passage a échoué après
les avoir tirés.

### Prérequis de la machine

La machine doit porter : `psql`, un `scalingo` authentifié sans interaction
(`SCALINGO_API_TOKEN`) avec une clé SSH sans phrase de passe, et le virtualenv `data/.venv`.

`db-tunnel` monte sa propre connexion SSH, indépendante de l'authentification `scalingo` :
`scalingo login --ssh-identity` ne configure que la poignée de main de login, pas `db-tunnel`.
Sans indication, `db-tunnel` retombe sur l'agent SSH puis sur `~/.ssh/id_rsa`. Si la clé à
utiliser porte un autre nom, soit passer `-i`/`--identity` à la main (voir ci-dessous), soit
renseigner `SCALINGO_SSH_IDENTITY` dans `data/.env` pour que `run_fc_pipeline.sh` la reprenne
automatiquement.

## Étape 1 — extraction

Ouvrir le tunnel Scalingo dans un terminal dédié, et le laisser tourner :

```bash
scalingo --app "$SCALINGO_APP" db-tunnel SCALINGO_POSTGRESQL_URL
# Si la clé n'est ni dans l'agent SSH ni ~/.ssh/id_rsa, ajouter -i ~/.ssh/<la-clé> :
# scalingo --app "$SCALINGO_APP" db-tunnel -i ~/.ssh/<la-clé> SCALINGO_POSTGRESQL_URL
# -> Tunnel ouvert, port local 10000
```

Dans un autre terminal, depuis ce dossier :

```bash
cd data/2026/partners/franceconnect

# L'URL de la base, hôte et port remplacés par ceux du tunnel :
scalingo --app "$SCALINGO_APP" env-get SCALINGO_POSTGRESQL_URL
export FC_DATABASE_URL="postgres://<user>:<pwd>@127.0.0.1:10000/<db>?sslmode=disable"

psql "$FC_DATABASE_URL" -f export_eligible_pending.sql
# -> fc_2026_eligible_pending.csv, ou -v out=<chemin> pour choisir la destination
```

Le CSV produit contient des données personnelles (identités pivot, courriels) : il est
couvert par le `*.csv` de [data/.gitignore](../../../.gitignore) et n'a rien à faire ailleurs
que sur le poste qui traite la campagne.

Contrôle utile avant de lancer la suite — le compte doit correspondre, aux resoumissions
près :

```sql
select count(*) from eligibility_results where verdict = 'eligible_pending';
```

## Étape 2 — nettoyage

`clean_franceconnect.ipynb` reconstruit ce que la table ne mémorise pas, puis écrit
`DB_FC_EXPORT_2026` au schéma de production. Trois manques sont comblés là :

- **la situation** — `eligibility_results` ne retient que `source` (self/enfant) et un
  booléen d'éligibilité, jamais quelle aide a ouvert le droit. Elle se redéduit des réponses
  brutes d'API Particulier, conservées dans `eligibility_history.response_payload`, en rejouant les
  règles de [candidates.ts](../../../../worker/src/eligibility/candidates.ts). Exception, la route
  boursier d'un enfant : le CNOUS est interrogé sur les enfants de 17 ans et plus que ni le QF ni
  l'AEEH ne couvrent, et c'est la ligne elle-même (`situation`, `ine`) qui porte la réponse —
  l'export ne lit que les appels du pivot (`subject = 'self'`) dans l'historique ;
- **le genre des enfants** — `enfant_identite` ne porte que nom, prénom et date de naissance ;
  le sexe est retrouvé par appariement dans le tableau `enfants` de la réponse quotient
  familial ;
- **le schéma PSP** — l'identité arrive au vocabulaire FranceConnect, répartie sur deux
  colonnes JSON selon `source`. `adresse_allocataire` reçoit l'adresse du foyer que porte la
  réponse quotient_familial (`data.adresse`, colonne `qf_adresse` de l'export), FranceConnect
  n'en fournissant aucune. Voir `clean_fc_lib.qf_adresse_columns` :
  - `voie` vient de `numero_libelle_voie` ;
  - `cplt_adresse` réunit `complement_information`, `complement_information_geographique` et
    `lieu_dit` ;
  - `code_postal` et `commune` viennent de `code_postal_ville`, découpé ;
  - `nom_adresse_postale` vient de `destinataire`, la clé de la MSA.

  La réponse ne porte pas de code INSEE : `code_insee` reste absent. Sans réponse QF (route AAH,
  boursier sans QF), l'adresse vaut `{}`. Rien ne rend ce champ obligatoire : les colonnes
  requises sont `nom, prenom, date_naissance, genre` (`partners_lib.NECESSARY_COLUMNS`) plus
  `situation`.
- **l'origine** — le JSON `allocataire` de chaque ligne reçoit `"origine": "FC"`
  (`clean_fc_lib.ORIGINE`). C'est ce qui distingue, dans LCA comme dans lamp01, un code fabriqué
  ici d'un code injecté depuis un fichier partenaire, qui n'a pas cette clé. Un code que le
  rapprochement retrouve reste celui du fichier : il n'est pas marqué. lamp01 range la clé dans
  `allocataire_origine` ([03-allocataire-origine.sql](../../../../lamp01/db-init/03-allocataire-origine.sql)).
  La cron ajoute cette colonne, si elle manque, avant chaque injection dans lamp01.

Ces règles vivent dans `clean_fc_lib.py` ; leur enchaînement, dans `fc_pipeline.clean` :

```bash
source data/.venv/bin/activate
pytest 2026/partners/franceconnect/test_clean_fc_lib.py 2026/partners/franceconnect/test_fc_pipeline.py

# ou, sans notebook :
python 2026/partners/franceconnect/fc_pipeline.py clean
```

La fenêtre AEEH de cette source est celle de `partners_lib` (6-19 ans) : le worker interroge
l'AEEH pour chaque enfant de cette tranche que le quotient familial ne couvre pas déjà. C'est
ce `& ~jeune` qui reste la seule différence avec le fichier partenaire, où la CNAF déclare
elle-même l'AEEH sans regarder le quotient.

Après la déduplication sur l'identité, une seconde ne garde qu'une ligne boursier par INE :
l'étudiant et son parent remontent le même boursier sous deux identités que la première ne
réunit pas (tous les prénoms côté FranceConnect, ceux de la caisse côté quotient). La ligne écartée
reste `eligible_pending` et retrouve par l'INE, au passage suivant, le code servi à l'autre — le
même mécanisme que pour les deux parents d'un même enfant.

## Complément CNAF — avant la génération des codes

API Particulier ne donne ni numéro d'allocataire ni caisse, et son adresse n'a pas de code
INSEE. Un code CAF fabriqué ici partait donc vers LCA et le lamp sans matricule et sans
`code_organisme`. La cron cherche maintenant chaque non-apparié CAF (`jeune`, `AEEH`, `AAH`) dans les deux
fichiers CNAF bruts, chargés une fois pour toutes dans la table `cnaf_fichiers_bruts` du lamp.
Voir [lamp01/README.md](../../../../lamp01/README.md#les-fichiers-cnaf-bruts).

- **`export_cnaf_candidats.sql`** sort les lignes CNAF nées le jour d'un non-apparié CAF.
- **`fc_pipeline.py enrich-cnaf`** ([cnaf_enrichment_lib.py](cnaf_enrichment_lib.py)) applique
  le matching de l'export CNAF des inscrits.
  - Il compare les cinq champs d'identité : nom, prénom et date de naissance du bénéficiaire,
    nom et prénom de l'allocataire. Une date de naissance de l'allocataire, une qualité ou un
    genre contradictoires écartent la paire.
  - Il essaie les deux noms de l'enfant et ceux de l'allocataire, puis le conjoint qu'a déclaré
    la CAF.
- **Seul un verdict `unique` trouvé par l'allocataire connecté** complète la ligne. Le JSON
  `allocataire` reçoit `matricule` (sur 7 chiffres) et `code_organisme`. L'adresse CNAF, code INSEE compris, remplace l'adresse QF
  dans `adresse_allocataire`. Le nom et le
  prénom restent ceux de FranceConnect, car `match_beneficiaires.sql` en a besoin pour
  retrouver ces codes.
- **Un `unique` trouvé par le seul conjoint** n'est pas complété. Le matricule est alors celui de
  l'autre parent, alors que les fichiers envoyés à la CAF portent le nom et le prénom du
  connecté : ils ne correspondraient pas.
- **`ambigu` et `aucun`** partent comme avant.

Le journal compte :
- les candidats CAF, les complétés, les ambigus et les `aucun` ;
- les enfants retrouvés dont l'allocataire ne correspond pas ;
- les `unique` laissés sans matricule car trouvés par le conjoint (`non_completes_via_conjoint`) ;
- `codes_redonnes` : l'enfant a déjà un code CAF sous ce matricule, que
  `match_beneficiaires.sql` n'a pas retrouvé. Il ne reçoit pas de second code : son plus ancien
  code existant (`id_psp_en_base` du rapport, le plus ancien d'abord) part dans
  `cnaf/fc_2026_confirmed.csv`. La cron le marque `eligible_confirmed` avec
  `writeback_confirmed.sql`, comme un apparié de l'étape 4, et le contrôle de
  `check_confirmed.sql` doit rendre 0. Rien n'est déposé en production ni injecté dans le lamp
  pour lui : son code y est déjà. L'historique porte `rapprochement: cnaf` ;
- `a_coder` : les non-appariés qui passent à l'étape 5.

Le complément passe **avant** `codes`, donc un échec ne coûte aucun code. Une table
`cnaf_fichiers_bruts` vide arrête aussi le passage.

### Mesurer les faux positifs avant de redonner le code existant

Pour redonner son code existant à un enfant `deja_en_base` au lieu de lui en fabriquer un
second, le matching du complément, plus souple que `match_beneficiaires.sql`, ne doit jamais
pointer vers un autre enfant. [diagnostic_cnaf_faux_positifs.py](diagnostic_cnaf_faux_positifs.py)
le mesure sur tous les passages passés de `run/`. Sur ceux de la campagne 2026 jusqu'en
décembre, tous les faux positifs étaient `faux_positif_meme_enfant` : c'est ce qui a permis de
redonner le code (`codes_redonnes`, plus haut). Depuis, un enfant à qui la cron a redonné son
code apparaît en `doublon_probable` dans les passages suivants.

Le diagnostic distingue deux cas :

- **Appariés par `match_beneficiaires.sql`** : leur code est connu, c'est la vérité terrain. On
  rejoue le complément et on compare : `concorde` (même code) ou `faux_positif` (un autre code).
  Un `faux_positif` est ensuite détaillé en lisant les deux codes dans `beneficiaires` :
  - `faux_positif_meme_enfant` : les deux codes portent le même enfant (même date de naissance,
    noms et prénoms inclus l'un dans l'autre). Il avait déjà deux codes, le complément ne se
    trompe pas ;
  - `faux_positif_autre_enfant` : un autre enfant. **C'est le vrai faux positif**, compté par
    `taux_faux_positifs_autre_enfant`, qui doit être nul ;
  - `faux_positif_code_introuvable` : un des deux codes n'est plus en base.
- **Non appariés** : `doublon_probable` liste ceux que le complément relie à un code existant.
  C'est exactement ce que l'option « redonner le code » leur aurait rendu. Le plus ancien de ces
  codes est daté par rapport au passage :
  - `doublon_probable_manque` : il existait déjà, `match_beneficiaires.sql` l'a manqué ;
  - `doublon_probable_posterieur` : il a été créé après, par un fichier injecté plus tard ;
  - `doublon_probable_date_inconnue` : `created_at` vide.

  Ils n'ont pas de vérité terrain : les relire à la main dans `revue.csv`, identité
  FranceConnect et identité CNAF côte à côte, avec l'identité et la date du code apparié.

```bash
cd data && source .venv/bin/activate
read -rsp 'LAMP_DB_PASSWORD : ' PGPASSWORD && export PGPASSWORD && echo
PGHOST=127.0.0.1 PGPORT=55432 PGUSER=u_passsport PGDATABASE=passsport \
  python 2026/partners/franceconnect/diagnostic_cnaf_faux_positifs.py
```

Il ne lit que lamp01, avec la requête de la cron, et n'écrit rien en base. Les comptes
s'affichent sans donnée nominative. `rapport.csv` (tous les bénéficiaires CAF) et `revue.csv`
restent dans `run/diagnostic-cnaf-<horodatage>/`. Ce dossier est ignoré par git et lisible
par son seul propriétaire.

## Étape 3 — génération des codes

`../generate_new_codes.ipynb`, avec `SOURCE = 'FC'` dans la cellule de configuration. Rien
d'autre à y changer — ou `python fc_pipeline.py codes`, qui appelle la même fonction. Il
produit `AAAA-MM-JJ-fc-with-codes.csv` à côté de `DB_FC_EXPORT_2026`, et met à jour
`EXISTING_CODES_PATHFILE_2026`.

Ce fichier porte une colonne de plus que les fichiers partenaires :
`eligibility_result_id`, l'identifiant de la ligne d'origine en base. C'est la clé du
write-back, et l'étape 4 la retire avant l'injection en production.

## Étape 4 — write-back

`writeback_codes.ipynb` — ou `python fc_pipeline.py writeback` — découpe le fichier daté en
deux, trois pour la cron :

- `fc_2026_writeback.csv` — deux colonnes `eligibility_result_id;id_psp`, dans ce dossier (dans
  celui du passage pour la cron) ;
- `AAAA-MM-JJ-fc-prod.csv` — le CSV final sans la colonne technique, prêt pour l'injection en
  base de production ;
- `fc-lamp01.csv` — cron seulement (`--cnaf-extra` et `--lamp-out`, qui vont ensemble) : le CSV
  de prod joint aux colonnes `beneficiaire_cnaf_extra_field` qu'a écrites
  `clean --cnaf-extra-out`, reporté dans la base bénéficiaires du lamp. Il ne part jamais en
  production, dont l'injecteur refuse ces colonnes ; un bénéficiaire codé sans sa ligne de
  champs CNAF fait échouer l'étape avant toute écriture.

Puis, tunnel ouvert, **depuis ce dossier** :

```bash
cd data/2026/partners/franceconnect
psql "$FC_DATABASE_URL" -f writeback_verdict.sql
psql "$FC_DATABASE_URL" -At -f check_writeback.sql   # doit afficher 0
```

Le nom `fc_2026_writeback.csv` est figé et le `cd` obligatoire : `\copy` est la seule commande
psql qui n'interpole aucune variable dans ses arguments, le chemin ne peut donc pas lui être
passé, et comme elle s'exécute côté client il est relatif au dossier d'où psql est lancé. La
cron lance donc ses `psql` depuis le dossier du passage, en désignant les `.sql` par leur chemin
complet.

`writeback_verdict.sql` écrit deux tables dans la même transaction : le verdict et le code dans
`eligibility_results`, et une ligne `actor = 'cron'`, `action = 'psp.code_writeback'` dans
`eligibility_history` — la fabrication d'un code est la seule action du parcours qui ne passe
pas par le worker, et n'aurait sinon aucune trace.

Il affiche quatre comptes : `lignes_csv`, `lignes_marquees` et `lignes_historisees` doivent
être égaux, et `ids_introuvables` valoir 0. Il est idempotent — rejoué, il affiche `UPDATE 0`,
le filtre `verdict = 'eligible_pending'` empêchant de re-marquer une ligne ou d'écraser un code
déjà confirmé.

`check_writeback.sql` rend une seule valeur, celle sur laquelle la cron s'arrête : combien des
bénéficiaires de ce passage sont **encore** en `eligible_pending` ou sans ligne d'historique.
Ce doit être 0. Le CSV de production ne part en injection qu'une fois ce contrôle passé.

**Contrôle final** : relancer `export_eligible_pending.sql`. Le CSV doit être vide, en-tête
seul — à ceci près que le site continue de tourner, et qu'une resoumission survenue
entre-temps y apparaîtra légitimement. C'est pour cela que la cron s'appuie sur
`check_writeback.sql`, qui ne regarde que les ids du passage, et non sur ce contrôle-ci.

## Variables d'environnement

À ajouter dans `data/.env` pour les notebooks (elles ne sont pas dans `.env.example`, qui n'est
pas versionné ici) — la cron n'en lit aucune, ses fichiers naissent dans le dossier du passage :

```bash
# Sortie brute de export_eligible_pending.sql
FC_EXPORT_PATHFILE_2026="./2026/partners/franceconnect/fc_2026_eligible_pending.csv"
# CSV nettoyé au schéma PSP, écrit par clean_franceconnect.ipynb
DB_FC_EXPORT_2026="./2026/partners/franceconnect/FC_2026.csv"
# Fichier daté produit par generate_new_codes.ipynb, relu par writeback_codes.ipynb.
# Seuls les notebooks le lisent : la cron recalcule ce chemin à chaque passage, il n'y a donc
# plus de date à éditer à la main entre deux étapes.
FC_WITH_CODES_PATHFILE_2026="./2026/partners/franceconnect/AAAA-MM-JJ-fc-with-codes.csv"
```

Ce dont la cron a besoin en plus, à ajouter au même `data/.env` sur la machine (jamais
versionné, `data/.gitignore` couvre déjà `.env*`). Les valeurs déjà présentes dans
l'environnement l'emportent sur ce fichier, ce qui permet un passage d'essai avec un dossier
de dépôt détourné — `FC_PROD_DROP_DIR=/tmp/fc-drop ./run_fc_pipeline.sh`. Aucun injecteur n'y
range le fichier : le déplacer à la main dans `/tmp/fc-drop/succes/` dans les
`FC_ATTENTE_PROD_MIN` minutes, faute de quoi le passage s'arrête et laisse `run/a-reprendre`.

```bash
SCALINGO_APP="<application hébergeant la base>"   # obligatoire
SCALINGO_API_TOKEN="<jeton>"                      # pour un scalingo non interactif
FC_PROD_DROP_DIR="/nfs/run"                       # où le CSV final est déposé
FC_ATTENTE_PROD_MIN="20"                          # attente max de succes/ ou failed/, par passage
FC_ATTENTE_PAS_S="30"                             # secondes entre deux regards
FC_TUNNEL_PORT="10000"                            # port local du tunnel Postgres
FC_REDIS_TUNNEL_PORT="10001"                      # port local du tunnel Redis (job courriel)
FC_CODE_EMAILS_DRY_RUN="1"                        # essai : job courriel posé en dry-run
FC_RUN_DIR="./2026/partners/franceconnect/run"    # un dossier par passage, journal compris
FC_LOCK_FILE="/tmp/pass-sport-fc.lock"            # verrou anti-chevauchement
PASS_SPORT_IS_CLOSED=""                           # yes / no force la fermeture ; vide : la date
```

### Fermeture de la campagne

Le **31 décembre 2026 à 23h59** (heure de Paris), plus aucun code n'est fabriqué :
`generate_codes_lib.assign_new_codes`, par où passent tous les tirages 2026, refuse d'en tirer.
`run_fc_pipeline.sh` termine alors le passage laissé inachevé s'il y en a un, pose le job courriel
pour les codes déjà créés, et s'arrête en `fermee` : les demandes encore `eligible_pending` le
restent, sans code ni rapprochement avec lamp01. Le site suit la même règle
(`site/utils/closure.ts`) et ferme l'espace FranceConnect : ni connexion, ni consultation d'un
code déjà obtenu. Changer la date, c'est la changer aux deux endroits.

`PASS_SPORT_IS_CLOSED=yes ./run_fc_pipeline.sh --dry-run` joue la fermeture à l'avance. Ne jamais
laisser `no` dans `data/.env` : la campagne ne se fermerait plus toute seule.

## Après le write-back

Les deux write-backs posent `eligible_confirmed` et le code : le site affiche celui-ci tout de
suite, et l'attestation PDF est servie. Seule l'action d'historique distingue un code
**fabriqué** (`psp.code_writeback`, étape 6) d'un code **retrouvé** (`psp.code_match_base`,
étape 4, ou complément CNAF). Son `response_payload.rapprochement` dit lequel des deux l'a
retrouvé : `base` ou `cnaf`.

L'envoi par courriel n'est pas dans ce dossier : c'est le job `fc_code_emails` du worker
([worker/src/jobs/fc-code-emails.ts](../../../../worker/src/jobs/fc-code-emails.ts)), que
`run_fc_pipeline.sh` pose sur sa queue en fin de passage, une fois les codes du passage rangés
par la production dans `succes/` et reportés dans la base bénéficiaires, à travers un second
tunnel, vers le Redis de Scalingo. Il ramasse toute ligne FranceConnect à `eligible_confirmed` portant un code
et pas encore d'`email_kind`, sans distinguer les deux issues du rapprochement.

Le template dépend de l'aide, que la colonne `situation` retient désormais — le worker l'écrit à
l'insert, ce qui rend à terme `clean_fc_lib.resolve_situation` inutile. Les lignes antérieures à
cette colonne n'en portent pas : celles de `source = 'enfant'` s'en passent (QF et AEEH mènent au
même courriel), celles de `source = 'self'` sont laissées de côté avec une alerte Sentry plutôt que
de partir sur le mauvais texte.

## Réparer l'adresse des codes déjà fabriqués

Avant que l'adresse QF entre dans le nettoyage, les codes fabriqués ici partaient avec
`adresse_allocataire = {}`, sauf ceux qu'avait complétés le complément CNAF. La réparation
reprend l'adresse QF de chacun dans la base du worker et la reporte dans lamp01 et dans la BDD
LCA. Elle ne touche que les codes **fabriqués** (`psp.code_writeback`) : un code retrouvé
appartient à une ligne partenaire, qui a sa propre adresse.

1. Sur le lamp, préparer le CSV. Le script ouvre un tunnel vers la base du worker (port local
   `FC_REPARATION_TUNNEL_PORT`, 10004 par défaut) et n'écrit dans aucune base :

   ```bash
   ./run_reparation_adresse_qf.sh
   ```

   - `export_adresses_qf.sql` sort, pour chaque code fabriqué, l'adresse de la dernière réponse
     QF du foyer **antérieure au code**.
   - `fc_pipeline.py adresses-qf` en tire l'adresse PSP, avec la même fonction que le
     nettoyage. Il écarte les adresses vides et écrit `fc_2026_adresses_qf.csv`
     (`id_psp;adresse_allocataire`).
   - Tout est rangé dans `run/reparation-adresse-qf-<AAAA-MM-JJTHH-MM-SS>/`. Le script finit en
     affichant les commandes de l'étape suivante.

2. Depuis ce dossier (le `\copy` lit `fc_2026_adresses_qf.csv` à cet endroit), jouer chaque
   script **à blanc** d'abord (`-v dry_run=1`), puis pour de bon, dans cet ordre :
   - `reparation_adresse_qf_lamp01.sql` sur lamp01, qui range l'adresse dans les colonnes
     `adresse_allocataire_*` ;
   - `reparation_adresse_qf_lca.sql` sur la BDD LCA de préproduction ;
   - le même script sur la BDD LCA de production, où l'adresse est une colonne JSON.

Seule une adresse vide est écrite : colonnes toutes vides sur lamp01 ; NULL, `null` ou `{}`
sur LCA. Une adresse CNAF déjà posée est gardée, et un script rejoué ne met plus rien à jour.
`updated_at` est mis à jour sur chaque ligne écrite.

Chaque script affiche quatre comptes : `lignes_csv`, `lignes_mises_a_jour`, `deja_adressees` et
`id_psp_introuvables`. Les trois derniers doivent faire le premier. Un `id_psp_introuvables`
non nul sur LCA désigne un code absent de cette base : un code révoqué, ou un dépôt encore dans
`FC_PROD_DROP_DIR`.

Limites :
- l'adresse QF n'a pas de code INSEE, donc l'index LCA sur `code_insee` ne retrouve pas ces
  lignes ;
- les codes AAH n'ont pas d'adresse, faute d'appel QF sur cette route.

## Réparer l'origine et le matricule des codes déjà fabriqués

Les codes fabriqués avant le marqueur `origine` n'en portent pas. Ceux d'avant le complément
CNAF sont partis sans matricule ni `code_organisme`. La réparation fait trois choses :
- elle marque chaque code **fabriqué** (`psp.code_writeback`) avec `origine: "FC"` ;
- elle cherche chaque code CAF dans les fichiers CNAF avec le matching de la cron ;
- pour un verdict `unique` trouvé par l'allocataire connecté, elle ajoute le matricule et la
  caisse, et remplace l'adresse par l'adresse CNAF. Un `unique` trouvé par le seul conjoint n'est
  pas complété, comme dans la cron.

Un code retrouvé (`psp.code_match_base`) n'est pas touché : il appartient à une ligne de fichier.

```text
 base worker (tunnel, lecture seule)
   export_codes_fabriques.sql      un code par write-back, identités et réponses API d'avant lui
        │
        ▼
 fc_pipeline.py matricules-cnaf-prepare   clean de la cron, réutilisé tel quel
        │                                 -> fc_2026_non_apparies.csv (codes CAF seulement)
        ▼
 lamp01 (lecture seule)
   export_cnaf_candidats.sql       lignes CNAF nées le même jour + codes CAF déjà en base
        │
        ▼
 fc_pipeline.py matricules-cnaf-build     enrich de la cron (deux noms, conjoint QF)
        │                                 -> fc_2026_codes_fc.csv, un code par ligne
        │                                    (matricule, caisse et adresse vides sauf « unique »)
        │                                 -> doublons_cnaf.csv, rapport_matricules_cnaf.csv
        ▼
 psql à la main, à blanc d'abord : lamp01, puis LCA préprod, puis LCA prod
   reparation_codes_fc_lamp01.sql / reparation_codes_fc_lca.sql
```

1. Sur le lamp, préparer le CSV. Le script ouvre un tunnel vers la base du worker (port local
   `FC_REPARATION_TUNNEL_PORT`, 10005 par défaut) et ne fait que lire, dans le worker comme dans
   lamp01 :

   ```bash
   ./run_reparation_matricule_cnaf.sh
   ```

   Tout est rangé dans `run/reparation-matricule-cnaf-<AAAA-MM-JJTHH-MM-SS>/`. Le script finit en
   affichant les commandes de l'étape suivante.

2. Depuis ce dossier (le `\copy` lit `fc_2026_codes_fc.csv` à cet endroit), jouer chaque script
   **à blanc** d'abord (`-v dry_run=1`), puis pour de bon :
   - `reparation_codes_fc_lamp01.sql` sur lamp01, dans les colonnes aplaties. Il ajoute
     `allocataire_origine` à une base créée avant cette colonne ;
   - `reparation_codes_fc_lca.sql` sur la BDD LCA de préproduction, puis de production. Les clés
     sont fusionnées dans le JSON `allocataire`, dont les autres clés sont gardées.

Règles d'écriture :
- `origine` n'est posée que là où elle est vide ;
- le matricule, la caisse et l'adresse CNAF ne vont que sur une ligne `organisme = 'CAF'` sans
  matricule. L'adresse CNAF remplace l'adresse en place, sauf si elle est vide ;
- un script rejoué ne met plus rien à jour, et `updated_at` suit chaque ligne écrite.

Chaque script affiche sept comptes :
- `lignes_csv = codes_trouves + id_psp_introuvables` ;
- parmi les codes trouvés, `origines_posees` et `matricules_poses` ;
- `deja_renseignes` : codes dont le CSV porte un matricule, mais qui en avaient déjà un ;
- `autre_caisse` : codes dont le CSV porte un matricule, mais dont l'organisme en base n'est pas
  CAF. Ils sont laissés sans
  matricule, comme le veut la règle « même caisse ».

**Doublons.** Un code `unique` dont l'enfant détient déjà un autre code CAF sous ce matricule
suit la même règle que les autres : complété s'il a été trouvé par l'allocataire connecté, laissé
sans matricule s'il l'a été par le conjoint. Tous sont listés dans `doublons_cnaf.csv` : `id_psp`,
les autres codes (`id_psp_en_base`, le plus ancien d'abord), le matricule, `score`,
`via_conjoint` et `complete` (le code a-t-il reçu le matricule). Rien n'est révoqué. Le code réparé
n'est jamais compté comme son propre doublon, même au second passage.

Limites :
- `ambigu`, `aucun` et les `unique` trouvés par le conjoint restent sans matricule, avec la
  seule origine ;
- un code dont `clean` écarte la ligne (doublon d'identité, ligne incomplète) reçoit l'origine,
  mais pas de matricule ;
- l'application LCA doit tolérer la clé `origine` dans `allocataire`, à confirmer avec son équipe.
