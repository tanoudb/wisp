# Wisp en service sous Linux (systemd)

Cette page installe la **veille** : une ou plusieurs recettes autorisées sont relues en boucle, les nouveautés sont
filtrées et alertées, et le service redémarre seul. C'est le mode « même cible indéfiniment ». Pour une récolte unique,
voir `docs/serveur.md` (Docker) et le README.

État au 09/12/2026 : l'unité et le lanceur sont écrits, testés pour leur syntaxe et leurs arguments, et **joués de
bout en bout sur un site local** (deux cycles, vraie commande `wisp recolte veiller`, journal à deux entrées,
`tests/test_deploiement_linux.py`). L'arrêt sur `SIGTERM` est propre (la passe en cours finit, puis sortie). Reste à
valider sur une vraie machine, dont Chromium sous systemd (dépendances dans `docs/serveur.md`) : commencez par une
recette HTTP.

## 1. Préparer la machine

```bash
sudo useradd --system --create-home --home-dir /var/lib/wisp --shell /usr/sbin/nologin wisp
sudo install -d -o wisp -g wisp /var/lib/wisp /etc/wisp /opt/wisp/recettes

sudo git clone <dépôt> /opt/wisp
cd /opt/wisp
sudo -u wisp uv sync --frozen          # dépendances dans /opt/wisp/.venv
sudo -u wisp .venv/bin/python -m wisp.cli --version
```

Si le moteur `navigateur` doit servir : installer les bibliothèques de Chromium (mêmes que l'image Docker) et vérifier
`xvfb-run`. Sans écran, une recette qui demande Chrome échoue proprement (alerte) ; elle ne bloque pas la veille.

## 2. Écrire la recette et le registre

- Une recette par cible : `recettes/veille.yaml`, avec sa ligne `autorisation` (le droit d'accès écrit).
- `/etc/wisp/autorisations.yaml` : les hôtes autorisés pour `wisp "<demande>"` (jamais nécessaire à la veille par
  recette, qui porte son autorisation).

## 3. Installer le service

```bash
sudo cp deploy/wisp-veille.service /etc/systemd/system/
sudo cp deploy/wisp.env.example /etc/wisp/wisp.env
sudo chown root:wisp /etc/wisp/wisp.env && sudo chmod 640 /etc/wisp/wisp.env
sudo systemctl daemon-reload
sudo systemctl enable --now wisp-veille
```

Le lanceur (`deploy/wisp-veille.sh`) ajoute `--continuer-sur-alerte --robots --sans-notif` et, si les variables sont
posées, `--pages-max`, `--webhook`, `--cycles`, `--sortie` et `--heures-calmes` (`WISP_HEURES_CALMES=22:00-07:00` :
aucune passe dans la plage, la veille attend la fin de la plage, `SIGTERM` la réveille ; `docs/serveur.md`,
`docs/essais/veiller-heures-calmes-2026-12-19.md`). `--robots` est le choix d'un service qui tourne des
semaines : pages interdites et `Crawl-delay` respectés. `--continuer-sur-alerte` met la veille en repli après un 403, un
défi ou un bannissement, puis la reprend : **elle attend, elle ne franchit rien**.

**Arrêt propre.** `systemctl stop wisp-veille` envoie `SIGTERM` : Wisp finit la passe en cours, écrit son journal, puis
sort (`interrompue`). `TimeoutStopSec=900` laisse le temps à une passe lente ; au-delà, systemd tue le processus. Une
passe coupée se reprend avec `wisp recolte reprendre` (l'état est gardé).

**Essai rapide** (deux cycles, puis sortie) :

```bash
sudo -u wisp WISP_CYCLES=2 WISP_INTERVALLE=5 WISP_BIN=/opt/wisp/.venv/bin/wisp \
  /opt/wisp/deploy/wisp-veille.sh /opt/wisp/recettes/veille.yaml
```

## 4. Surveiller

```bash
systemctl status wisp-veille
journalctl -u wisp-veille -f
tail -f /opt/wisp/outputs/recoltes/veille/veille.jsonl
cat /opt/wisp/outputs/recoltes/veille/sante.json
sudo -u wisp /opt/wisp/.venv/bin/wisp recolte etat veille --sortie /opt/wisp/outputs/recoltes/veille --sante
```

Le journal JSONL donne un enregistrement par cycle (passes, alertes, arrêt). La santé `sante.json`, à côté du journal,
dit le **dernier cycle**, le **dernier succès** (dernière passe `code` 0, ou `null`), le **dernier arrêt** (passe arrêtée
sur alerte, avec son `arret`), les compteurs `cycles`, `passes`, `alertes`, `calmes` et `depuis` (première écriture) :
elle est écrite à chaque passe et relue au démarrage, donc un redémarrage la continue (`docs/serveur.md`,
`docs/essais/sante-veille-2026-12-19.md`). Un service qui redémarre en boucle se voit
dans `systemctl status` (`Restart=always`, `RestartSec=30`) et dans `journalctl` : c'est une recette ou une autorisation,
pas une panne silencieuse.

## 5. Mettre à jour, sauvegarder

```bash
cd /opt/wisp && sudo -u wisp git pull && sudo -u wisp uv sync --frozen
sudo systemctl restart wisp-veille
```

À sauvegarder : `/opt/wisp/outputs` (récoltes, journaux) et `/var/lib/wisp` (mémoire des sites, méthodes, identités).
Le dépôt peut être recloné ; ces deux dossiers, non.

## 6. Ce que le service ne fait pas

- Il ne franchit ni CAPTCHA ni jeton : un défi qui résiste arrête la passe, la veille attend et reprend au cycle suivant.
- Il ne sort pas des recettes listées et ne crée aucune autorisation.
- Il ne tourne pas en root : `User=wisp`, `NoNewPrivileges=yes`, `ProtectSystem=full`, écriture limitée à
  `/opt/wisp/outputs` et `/var/lib/wisp`.

Si Chrome échoue à cause du durcissement (`ProtectHome`, `PrivateTmp`), relâchez d'abord `ProtectHome=read-only` puis
`PrivateTmp=yes`, et notez-le ici : c'est un réglage d'exploitation, pas une permission de contournement.
