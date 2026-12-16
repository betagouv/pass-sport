# Provisioning de la machine de traitement

Ce playbook installe ce que la machine de traitement doit porter pour `qf-batch`
([worker/src/scripts/qf-batch.ts](../../worker/src/scripts/qf-batch.ts)), le passage
FranceConnect
([data/2026/partners/franceconnect/run_fc_pipeline.sh](../../data/2026/partners/franceconnect/run_fc_pipeline.sh))
et le passage Démarches Numériques
([data/2026/dn-pipeline/run_dn.sh](../../data/2026/dn-pipeline/run_dn.sh)) :
paquets système (`psql`, `flock`), CLI Scalingo, Node par apt/NodeSource et les dépendances du
worker (mails de code), le virtualenv `data/.venv` (dont `requests` pour l'API DN) et son kernel
Jupyter, l'unité systemd `qf-batch@` et les entrées crontab. Le provisioning échoue si le
pipeline DN ne peut pas importer ses modules (tasks/venv.yml).

`lamp-setup.yml` n'est qu'un sommaire : il définit les variables et importe, dans l'ordre où
elles sont jouées, les tâches réparties par sujet dans [tasks/](tasks/) (comptes, paquets,
propriété du dépôt, CLI Scalingo, Node, virtualenv, configuration, droits du groupe,
ordonnancement) — les commentaires détaillés de chaque tâche vivent dans son propre fichier.

## Le groupe d'exploitation

La campagne s'exploite à deux. Un groupe Unix `passsport` réunit trois comptes :

| Compte | Rôle |
|---|---|
| `passsport` | compte de service : exécute l'unité `qf-batch@` et la cron FC, possède les fichiers |
| `<opérateur 1>` | humain |
| `<opérateur 2>` | humain |

Les noms des deux comptes humains ne sont **pas** dans ce dépôt, qui est public. Ils se
déclarent dans `~/pass-sport-secrets.yml`, à côté des secrets :

```yaml
pass_sport_operators: [<compte1>, <compte2>]
```

### Les opérateurs ne deviennent jamais `passsport`

Chacun travaille **sous son propre compte** : `git pull`, notebooks, lecture et écriture des
CSV, journaux, passage FC à la main. L'accès passe par les bits de groupe, pas par le
propriétaire des fichiers — qui devient donc sans importance.

Le seul `sudo` est celui du `systemctl start`, et il ne fait pas *devenir* `passsport` : il
exécute une commande précise en tant que root, laquelle démarre l'unité, qui bascule ensuite
d'elle-même sur `passsport` par son `User=`. `sudo su passsport` est d'ailleurs refusé — le
fichier sudoers n'accorde que les trois `systemctl`.

C'est délibéré : si tout le monde travaillait sous le compte de service, on perdrait la trace
de qui a fait quoi.

### Ce que le groupe peut faire

| Action | Commande | sudo ? |
|---|---|---|
| Lancer un passage | `sudo systemctl start pass-sport-qf-batch@msa` | oui |
| L'arrêter, le relancer | `sudo systemctl stop\|restart pass-sport-qf-batch@msa` | oui |
| Voir son état | `systemctl status pass-sport-qf-batch@msa` | non |
| Suivre ses journaux | `journalctl -fu pass-sport-qf-batch@msa` | non |
| Écrire les fichiers de campagne | `nb <notebook.ipynb>`, CSV, `git pull` | non |
| Jouer un passage FC à la main | `./run_fc_pipeline.sh` | non |

`status` et `journalctl` se passent de `sudo` : le premier est lisible sans privilège, le
second l'est par l'appartenance au groupe `systemd-journal`. Si `journalctl` répond mais reste
vide, c'est ce groupe qui manque.

À l'inverse, `systemctl start` **sans** `sudo` échoue (`Access denied`) : il n'y a pas de règle
polkit, tout passe par sudoers.

### Ce que le groupe ne peut pas faire

```bash
sudo systemctl enable pass-sport-qf-batch@msa   # refusé
sudo systemctl start nginx                      # refusé
sudo -i                                         # refusé
```

`enable`/`disable` est volontairement hors périmètre, et **ne doit pas y être ajouté** : rien
ne doit démarrer au boot, et c'est le seul verbe dont l'octroi ouvrirait une escalade vers root
(activer une unité arbitraire revient à faire exécuter n'importe quoi par root au redémarrage).
La raison est répétée dans [templates/pass-sport-sudoers.j2](templates/pass-sport-sudoers.j2),
pour que personne ne l'ajoute plus tard sans voir ce que ça ouvre.

### Les fichiers, et pourquoi ils sont partagés

Un passage fait trois allers-retours entre les comptes : un humain exécute le notebook phase 1
qui écrit l'entrée qf-batch, le compte de service exécute l'unité qui écrit la sortie, un
humain exécute le notebook phase 2 qui la relit. Le playbook rend cela transparent :

- le dépôt est `group: passsport`, avec **setgid** sur tous les dossiers — tout fichier créé
  hérite du groupe, quel que soit le compte qui l'écrit ;
- `chmod -R g+rwX,o-rwx` — le groupe lit et écrit, **les autres comptes n'ont rien** ;
- `UMask=0007` sur l'unité et `umask 007` sur les sessions humaines
  (`/etc/profile.d/pass-sport-umask.sh`) : les fichiers naissent en `rw-rw----`.

Un script `/etc/profile.d` voisin, `pass-sport-nb.sh`, prédéfinit la fonction shell `nb` pour
le même groupe : elle exécute un notebook via `nbconvert` avec le chemin d'interpréteur du
virtualenv en dur, pour que l'opérateur n'ait plus à la redéfinir de session en session (voir
[data/2026/README.md](../../data/2026/README.md)).

Ce dernier point n'est pas cosmétique : ces CSV portent des identités pivot et des courriels.
Un fichier en `rw-r--r--` dans l'arbre signale que l'umask n'a pas été appliqué — typiquement
un shell non-login, `/etc/profile.d` n'étant lu qu'à la connexion.

Deux réglages git accompagnent le partage : `safe.directory` au niveau système (sans lui git
refuse un dépôt appartenant à un autre compte — « detected dubious ownership », le premier mur
d'un dépôt partagé) et `core.sharedRepository=group` (pour que git crée ses objets
group-writable sans dépendre de l'umask de la session).

## Ni qf-batch ni les crons ne démarrent tout seuls

C'est une garantie du playbook, pas un oubli à corriger :

- **l'unité systemd `pass-sport-qf-batch@`** est déposée mais jamais `enable`d ni démarrée.
  Chaque passage se déclenche à la main, un partenaire à la fois :
  `systemctl start pass-sport-qf-batch@msa`. Rien ne le lance au démarrage de la machine ni à
  l'issue du playbook ;
- **l'entrée crontab `pass-sport-fc`** est posée **activée** par défaut (toutes les 30 minutes de
  6 h à minuit, `*/30 6-23 * * *` : aucun passage entre minuit et 6 h),
  les deux prérequis suivants ayant été validés : l'empreinte SSH Scalingo amorcée (ci-dessous)
  et un passage à blanc réussi
  (`./run_fc_pipeline.sh --dry-run`, son journal
  dans `data/2026/partners/franceconnect/run/latest/run.log`, voir le
  [README de franceconnect/](../../data/2026/partners/franceconnect/README.md)). Le passage
  marque `eligibility_results`, dépose son CSV en production, attend que l'injecteur de
  production le range dans `/nfs/run/succes/`, le reporte dans lamp01 puis pose, à travers un
  tunnel Redis, le job qui envoie leur code par courriel (voir le
  [README du worker](../../worker/README.md)) : le laisser partir seul avant d'avoir vérifié tout
  le reste n'a pas d'utilité et un vrai coût si quelque chose est mal configuré. Il demande
  `pnpm install` fait dans `worker/`.

  L'ancienne entrée `pass-sport-lca-checks` n'existe plus : le playbook la retire (tag
  `lca-checks-cron`) là où une version précédente l'avait posée.
- **l'entrée crontab `pass-sport-tableaux-de-bord`** (tous les jours à 07:15) est posée
  **désactivée** tant que `pass_sport_tdb_cron_enabled` vaut `false`, sa valeur par défaut. Elle
  charge dans la base du site les statistiques que l'hébergeur de la base LCA dépose chaque matin dans `/nfs/stats`
  (voir le [README de dashboard/](../../data/2026/dashboard/README.md)). On
  l'active une fois que l'hébergeur de la base LCA a déposé une première extraction réelle et que
  `./run_dashboard.sh --dry-run` est passé dessus. La tâche qui vérifie que
  `tdb_drop_dir` est lisible porte le tag `tdb-cron` : `--skip-tags tdb-cron` la saute tant
  que l'hébergeur de la base LCA n'a pas créé le dossier.
- **l'entrée crontab `pass-sport-dn`** (chaque nuit à 3 h, `0 3 * * *`, pendant la pause
  de FranceConnect) est posée
  **désactivée** tant que `pass_sport_dn_cron_enabled` vaut `false`, sa valeur par défaut.
  Elle code les bénéficiaires des dossiers Démarches Numériques, les dépose dans `/nfs/run`,
  attend que l'injecteur de production range le fichier dans `/nfs/run/succes/`, puis répond à
  chaque dossier DN : codes, message, label, acceptation (voir le
  [README de dn-pipeline/](../../data/2026/dn-pipeline/README.md)). On l'active une
  fois que des passages à la main, `--dry-run` d'abord, ont été validés. Tag `dn-cron`, qui
  retire aussi l'ancienne entrée `pass-sport-grist-dn`.
- **l'entrée crontab `pass-sport-dn-doublons`** (chaque heure, `15 * * * *`) est posée
  **désactivée** tant que `pass_sport_dn_doublons_cron_enabled` vaut `false`, sa valeur par
  défaut. Elle signale aux instructeurs les doublons potentiels des dossiers en construction (voir
  le [README de dn-pipeline/](../../data/2026/dn-pipeline/README.md#doublons-potentiels-des-dossiers-en-construction)).
  On l'active une fois que des passages à la main, `--dry-run` d'abord, ont été validés. Tag
  `dn-doublons-cron`.
- **l'entrée crontab `pass-sport-suppression-lamp01`** (toutes les 10 minutes, `*/10 * * * *`)
  est posée **désactivée** tant que `pass_sport_suppression_cron_enabled` vaut `false`, sa valeur
  par défaut. Elle retire de lamp01 les bénéficiaires que la production a supprimés, en lisant les
  fichiers `beneficiaires-suppression-*` rangés dans `/nfs/run/succes/` (voir le
  [README de suppression/](../../data/2026/suppression/README.md)). On l'active une fois qu'un
  `--dry-run` sur un vrai fichier rangé a été validé. Tag `suppression-cron`.

### Reporter tout le volet FC (crontab Scalingo/tunnel)

`pass_sport_fc_cron_enabled` (ci-dessus, `true` par défaut) ne fait que commenter ou décommenter
l'entrée crontab : la tâche tourne toujours, seul son état change. Repasser cette variable à
`false` la pose désactivée sans la retirer. Si le volet FC n'est pas encore prêt (jeton
Scalingo, empreinte SSH),
`--skip-tags fc-cron` saute toutes les tâches qui en dépendent — rien n'est posé :

```bash
ansible-playbook -i localhost, -c local deploy/ansible/lamp-setup.yml \
  --extra-vars @~/pass-sport-secrets.yml \
  --skip-tags fc-cron
```

Portent ce tag : la crontab `pass-sport-fc`, le retrait de l'éventuel
`/etc/default/pass-sport-fc` d'une installation antérieure, et la vérification que
`fc_prod_drop_dir` (`/nfs/run` par défaut) est inscriptible — en deux tâches, un vrai fichier
créé puis retiré, et non un `test -w`, qui donne un faux négatif sur un montage NFS à ACL
NFSv4 (voir le commentaire dans [tasks/config.yml](tasks/config.yml)). Les sauter évite un
échec sur ce dernier point si le montage NFS n'existe pas encore. Le reste du provisioning
tourne normalement, CLI Scalingo comprise. Un passage ultérieur sans `--skip-tags fc-cron` pose
la crontab, activée par défaut (`pass_sport_fc_cron_enabled: true`).

À noter que, contrairement au reste du provisioning, aucune de ces tâches n'a besoin de
`--extra-vars @~/pass-sport-secrets.yml` : `SCALINGO_APP`/`SCALINGO_API_TOKEN` sont dans
`data/.env`, pas dans ce fichier de secrets. Il reste nécessaire pour le reste du playbook
(comptes opérateurs), d'où sa présence dans les deux commandes ci-dessus.

### Alerte courriel quand le passage FC est en panne

Avec `pass_sport_fc_alert_emails` renseigné dans `~/pass-sport-secrets.yml`, l'entrée
`pass-sport-fc` enchaîne après chaque passage
[alerte_echecs.sh](../../data/2026/partners/franceconnect/alerte_echecs.sh) :

```crontab
*/30 6-23 * * * …/run_fc_pipeline.sh; …/alerte_echecs.sh --seuil 3 --dossier-passages …/run --destinataire <adresse1> --destinataire <adresse2>
```

La vérification tourne donc à la même fréquence que le passage, juste après lui (`;` et non
`&&`, pour qu'elle suive aussi un passage en échec), et jamais quand la cron est désactivée.
Elle lit `run/passages.log` et envoie **un seul courriel par panne**, par le postfix de la
machine (`/usr/sbin/sendmail`) :

| Panne | Déclencheur | Témoin dans `run/` |
| --- | --- | --- |
| passage en échec | `pass_sport_fc_alert_threshold` (3 par défaut) passages `echec` d'affilée | `alerte-echec-envoyee` |
| passage bloqué | autant de passages `ignore-verrou` d'affilée : un passage garde le verrou sans finir | `alerte-blocage-envoyee` |

Les passages à blanc (`--dry-run`) ne comptent pas. L'alerte se réarme d'elle-même dès qu'un
passage casse la série ; supprimer le témoin force un nouvel envoi. Le courriel ne reprend que
les lignes de `passages.log`, jamais `run.log`, qui peut porter des données personnelles.

Liste vide (défaut) : la ligne de crontab reste le seul passage, comme avant.

## Premier déploiement — le clone

Le playbook vit dans le dépôt qu'il provisionne : le clone initial est donc un amorçage
manuel, fait par root, une seule fois.

```bash
sudo git clone <url du dépôt> /srv/pass-sport
```

**Ne pas chercher à ajuster le propriétaire à la main** : le compte `passsport` n'existe pas
encore à ce stade, et c'est le playbook qui remet propriétaire, groupe et modes en place — à ce
passage et à tous les suivants.

`/srv` et non `/opt` ni un `/home` : les données de campagne (CSV partenaires,
`qf-batch-workdir`, parquet, `data/.venv`, journaux FC) vivent **dans** le checkout. Ce n'est
pas du code déployé, c'est un plan de travail partagé — « data for services provided by this
system », au sens du FHS. Vérifier au passage que la partition tient : `df -h /srv`, l'arbre se
compte en giga-octets.

## Utilisation

L'accès à la machine passe par un bastion à session interactive (authentification par mot de
passe) : le transport SSH d'Ansible ne peut pas le traverser. Le playbook est donc joué **sur**
la machine, contre elle-même :

```bash
ssh <alias de ton ~/.ssh/config>      # session interactive, comme d'habitude
cd /chemin/du/depot && git pull
ansible-playbook -i localhost, -c local deploy/ansible/lamp-setup.yml \
  --extra-vars @~/pass-sport-secrets.yml
```

À blanc d'abord :

```bash
ansible-playbook -i localhost, -c local deploy/ansible/lamp-setup.yml \
  --extra-vars @~/pass-sport-secrets.yml --check --diff
```

### Ne rejouer que ce qui a changé

Après un `git pull` qui ne touche que quelques volets, `--tags` limite le passage à leurs
tâches :

| Tag | Ce qu'il rejoue |
|---|---|
| `venv` | `data/requirements.txt` dans `data/.venv`, le contrôle d'import du pipeline DN, puis le balayage final des permissions |
| `fc-cron` | la crontab `pass-sport-fc` et le contrôle d'écriture de `/nfs/run` |
| `tdb-cron` | la crontab `pass-sport-tableaux-de-bord` et le contrôle de lecture de `/nfs/stats` |
| `dn-cron` | la crontab `pass-sport-dn`, et le retrait de l'ancienne `pass-sport-grist-dn` |
| `dn-doublons-cron` | la crontab `pass-sport-dn-doublons` |
| `suppression-cron` | la crontab `pass-sport-suppression-lamp01` |
| `qf-batch-systemd` | l'unité `pass-sport-qf-batch@` |

Par exemple, pour l'arrivée du pipeline DN :

```bash
ansible-playbook -i localhost, -c local deploy/ansible/lamp-setup.yml \
  --extra-vars @~/pass-sport-secrets.yml --tags venv,fc-cron,dn-cron
```

## Secrets — rien dans ce dépôt, il est public

`SCALINGO_APP` et `SCALINGO_API_TOKEN` ne sont **pas** gérés par le playbook : ils vont
directement dans `data/.env`, à la main sur la machine, comme les autres variables lues par
`run_fc_pipeline.sh` (`data/.gitignore` couvre déjà `.env*`, donc rien à versionner). Le
playbook n'y touche jamais, au même titre que le reste de `data/.env` (voir « Ce que le
playbook ne fait pas » ci-dessous) :

Si `db-tunnel` ne trouve pas la clé attendue via l'agent SSH ou `~/.ssh/id_rsa` sous le compte
`passsport` (voir ci-dessous), renseigner aussi `SCALINGO_SSH_IDENTITY` dans ce même
`data/.env` :

```bash
# data/.env sur la machine, jamais versionné
SCALINGO_APP=<application hébergeant la base>
SCALINGO_API_TOKEN=<jeton>
SCALINGO_SSH_IDENTITY=/home/passsport/.ssh/<clé>   # optionnel, voir ci-dessous
```

Les noms des comptes opérateurs, eux, arrivent par `--extra-vars`, depuis un fichier gardé
**hors dépôt**, en mode `600` :

```yaml
# ~/pass-sport-secrets.yml — jamais versionné
pass_sport_operators: [<compte1>, <compte2>]
pass_sport_fc_alert_emails: [<adresse1>, <adresse2>]   # optionnel, voir « Alerte courriel »
```

Trois choses ne vont dans aucun dépôt, public ou privé — un dépôt privé n'étant pas un
gestionnaire de secrets, il ne ferait que déplacer le problème :

- le jeton Scalingo, comme ci-dessus ;
- **la configuration du bastion** (hôte, port, compte) : elle vit dans le `~/.ssh/config` de
  l'opérateur ;
- les noms d'hôtes d'infrastructure internes.

## Ce que le playbook ne fait pas

- **La clé SSH que `db-tunnel` utilise.** Ni générée ni copiée par le playbook : la déposer à
  la main sous le home de `passsport` (`sudo -u passsport -H bash` ou équivalent), en `600`,
  appartenant à `passsport` seul — OpenSSH refuse une clé privée lisible par le groupe
  (« UNPROTECTED PRIVATE KEY FILE »). Sa clé publique doit être enregistrée sur le compte
  Scalingo qui a accès à `$SCALINGO_APP`. Si son nom n'est pas `id_rsa`, indiquer son chemin
  via `SCALINGO_SSH_IDENTITY` (voir « Secrets » ci-dessus).
- **`data/.env` et `worker/.env.local`** — chemins de campagne, jeton API Particulier, et
  désormais `SCALINGO_APP`/`SCALINGO_API_TOKEN` (voir « Secrets » ci-dessus). Ils changent
  d'une campagne à l'autre, là où le playbook décrit la machine.
- **le montage `/nfs/run`** — il appartient à l'infra ; le playbook vérifie seulement
  qu'il est inscriptible.
- **le dossier `/nfs/stats`** — créé par l'hébergeur de la base LCA ; le playbook vérifie seulement qu'il est
  lisible par le compte de service.

## Vérification après un provisioning

1. `--check --diff` d'abord, puis le playbook joué **deux fois de suite** : le second passage
   doit être entièrement `ok` — seule exception admise, la tâche CLI Scalingo, qui ressort
   `changed` si une nouvelle version a été publiée entre les deux passages (comportement
   voulu, pas un défaut).
2. `scalingo --version`, `psql --version`, `data/.venv/bin/jupyter kernelspec list` (doit
   lister `python3`), `data/2026/dn-pipeline/apercu_dn.sh` (accès DN, une
   fois `data/.env` rempli), `systemctl cat pass-sport-qf-batch@`,
   `test ! -e /etc/default/pass-sport-fc` (retiré par le playbook — voir tasks/config.yml).
3. `crontab -l -u <utilisateur> | grep -E 'pass-sport-fc|pass-sport-lca-checks'` : seule la ligne
   `pass-sport-fc` doit apparaître, **active** tant que `pass_sport_fc_cron_enabled` (`true` par
   défaut) n'a pas été repassé à `false`.
   `crontab -l -u <utilisateur> | grep pass-sport-tableaux-de-bord` : la ligne est commentée tant
   que `pass_sport_tdb_cron_enabled` vaut `false`. Idem pour `pass-sport-dn` tant que
   `pass_sport_dn_cron_enabled` vaut `false`, pour `pass-sport-dn-doublons` tant que
   `pass_sport_dn_doublons_cron_enabled` vaut `false`, et pour `pass-sport-suppression-lamp01`
   tant que `pass_sport_suppression_cron_enabled` vaut `false`.
   Avec `pass_sport_fc_alert_emails` renseigné, la ligne `pass-sport-fc` se termine par
   `alerte_echecs.sh … --destinataire …`. Vérifier une fois que le courriel part vraiment, sur
   un faux dossier :
   ```bash
   sudo -u passsport bash -c 'd=$(mktemp -d); for i in 1 2 3; do echo "essai-$i  echec  1  test" >>"$d/passages.log"; done
     /srv/pass-sport/data/2026/partners/franceconnect/alerte_echecs.sh --dossier-passages "$d" --destinataire <adresse1>'
   mailq; sudo tail /var/log/mail.log   # remis, pas en attente
   ```
4. `systemctl list-units 'pass-sport-qf-batch@*'` doit être vide : aucune instance active tant
   que personne n'a lancé `systemctl start pass-sport-qf-batch@<partenaire>`.
5. Aucun secret n'est parti dans le dépôt public :
   `git grep -I -n 'SCALINGO_API_TOKEN=.\|api_token:' -- . ':!*.md'` doit être vide.

### Le groupe d'exploitation

6. `getent group passsport` liste le compte de service et les deux opérateurs ;
   `id <compte1>` montre `passsport` et `systemd-journal`.
7. `visudo -c` sans erreur, puis `sudo -l -U <compte1>` : les trois verbes attendus, et rien
   d'autre. Surtout, contrôler les refus :
   ```bash
   sudo systemctl enable pass-sport-qf-batch@msa   # doit être refusé
   sudo systemctl start  nginx                     # doit être refusé
   sudo systemctl start  pass-sport-qf-batch@msa   # doit passer
   ```
8. Sous `<compte1>` : `systemctl status pass-sport-qf-batch@msa` et
   `journalctl -u pass-sport-qf-batch@msa -n 20` doivent rendre le journal, **sans** `sudo` et
   sans « No journal files were found ».
9. Toujours sous `<compte1>`, en shell de connexion : `type nb` doit rendre une fonction shell
   (pas « not found »). Sous un compte hors du groupe `passsport`, elle doit être absente.
10. **Le va-et-vient de fichiers, le vrai test** : sous `<compte1>`, écrire un fichier d'essai
   dans `data/2026/partners/qf-batch-workdir/`, puis vérifier sous `<compte2>` qu'il est
   modifiable (`test -w`) et que son mode est `rw-rw----` avec le groupe `passsport`. Un
   `rw-r--r--` signale que `/etc/profile.d/pass-sport-umask.sh` n'a pas été appliqué — shell
   non-login.
10. **Rien pour les autres comptes** — ce qui protège les identités pivot. `-not -type l` est
    nécessaire : `node_modules/` de pnpm est plein de liens symboliques, toujours affichés
    `777` par le noyau quelle que soit la protection réelle — sans cette exclusion la commande
    ne sera jamais vide, même quand tout est correctement verrouillé (vérifié en testant ce
    playbook avec Molecule : ~750 faux positifs, tous des liens, la cible réelle en `2770`) :
    ```bash
    find /srv/pass-sport -perm /o=rwx -not -type l | head   # doit être vide
    ```
11. **git à deux** — sous `<compte1>` puis `<compte2>` : `cd /srv/pass-sport && git status` ne
    doit pas dire « detected dubious ownership », et
    `git config --get core.sharedRepository` doit rendre `0660`.

List fc cron tab
sudo crontab -l -u passsport 
