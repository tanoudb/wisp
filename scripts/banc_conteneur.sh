#!/usr/bin/env bash
# Lance dans le conteneur Wisp : (1) les cas HTTP du banc des sites d'entraînement, (2) un cas Chromium, et rend leur code.
#
#   bash scripts/banc_conteneur.sh            # image « wisp » (docker build -t wisp .)
#   bash scripts/banc_conteneur.sh mon-image  # une autre image
#
# Code 0 seulement si les deux passes rendent 0. Les sorties vont sous outputs/banc-conteneur/ (ignoré par git) : le dossier
# du conteneur /opt/wisp/outputs y est monté. Seuls les sites d'entraînement du banc sont lus, une passe chacun.
set -uo pipefail

IMAGE="${1:-wisp}"
DEPOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SORTIE="$DEPOT/outputs/banc-conteneur"
mkdir -p "$SORTIE"
RESULTAT=0

# Le dossier monté appartient à l'utilisateur de la machine : le conteneur y écrit sous ce même numéro.
DOCKER=(docker run --rm --init --shm-size=1g --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SORTIE:/opt/wisp/outputs")

echo "== Passe 1 : cas HTTP du banc (scripts/banc_sites_reels.py), dans le conteneur $IMAGE"
# Les cas du banc, par leur nom (le banc choisit les sites dont le nom contient l'argument) :
#CAS books-toscrape-fiches
#CAS pays-scrapethissite
#CAS quotes-toscrape-api
#CAS oscars-scrapethissite
#CAS web-scraping-dev-temoignages
"${DOCKER[@]}" --entrypoint xvfb-run "$IMAGE" -a python scripts/banc_sites_reels.py \
  books-toscrape-fiches pays-scrapethissite quotes-toscrape-api oscars-scrapethissite web-scraping-dev-temoignages
CODE_HTTP=$?
echo "Passe 1 (HTTP) : code $CODE_HTTP"
[ "$CODE_HTTP" -eq 0 ] || RESULTAT=1

echo
echo "== Passe 2 : le Chromium dans le conteneur (profil de la page des témoignages rendue par le navigateur)"
# Les témoignages de web-scraping.dev se lisent aujourd'hui en HTTP (lots htmx) : le cas ci-dessus ne lance pas de navigateur.
# Ce profil, lui, ouvre le Chromium de Patchright (Chrome est absent de l'image) et compare la page rendue à la lecture HTTP.
"${DOCKER[@]}" "$IMAGE" profiler https://web-scraping.dev/testimonials --navigateur --json > "$SORTIE/profil-temoignages.json"
CODE_CHROME=$?
echo "Passe 2 (Chromium) : code $CODE_CHROME, profil dans $SORTIE/profil-temoignages.json"
[ "$CODE_CHROME" -eq 0 ] || RESULTAT=1

echo
echo "Banc du conteneur : HTTP $CODE_HTTP, Chromium $CODE_CHROME, résultat $RESULTAT"
exit $RESULTAT
