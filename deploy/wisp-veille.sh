#!/bin/sh
# Veille Wisp sous systemd : les recettes sont données en arguments, les réglages par l'environnement.
#
#   WISP_BIN=/opt/wisp/.venv/bin/wisp
#   WISP_INTERVALLE=300          # secondes entre deux cycles (minimum 5 hors hôte local)
#   WISP_PAGES_MAX=              # vide : pas de plafond par passe
#   WISP_WEBHOOK=                # vide : alertes au journal seulement
#   WISP_HEURES_CALMES=22:00-07:00  # vide : aucun répit ; plage où aucune passe n'est lancée
#
# `--continuer-sur-alerte` : un arrêt de site (403, défi, bannissement) met la veille en repli puis la reprend ;
# elle n'insiste pas et ne franchit rien. `--robots` : pages interdites et Crawl-delay respectés, ce qui est la
# bonne conduite d'un service qui tourne des semaines.
set -eu

BIN="${WISP_BIN:-/opt/wisp/.venv/bin/wisp}"
INTERVALLE="${WISP_INTERVALLE:-300}"

if [ "$#" -eq 0 ]; then
    echo "usage : $0 RECETTE.yaml [...]" >&2
    exit 2
fi

set -- recolte veiller "$@" --intervalle "$INTERVALLE" --continuer-sur-alerte --sans-notif --robots

if [ -n "${WISP_PAGES_MAX:-}" ]; then
    set -- "$@" --pages-max "$WISP_PAGES_MAX"
fi
if [ -n "${WISP_CYCLES:-}" ]; then
    set -- "$@" --cycles "$WISP_CYCLES"
fi
if [ -n "${WISP_SORTIE:-}" ]; then
    set -- "$@" --sortie "$WISP_SORTIE"
fi
if [ -n "${WISP_WEBHOOK:-}" ]; then
    set -- "$@" --webhook "$WISP_WEBHOOK"
fi
if [ -n "${WISP_HEURES_CALMES:-}" ]; then
    set -- "$@" --heures-calmes "$WISP_HEURES_CALMES"
fi

if [ "${WISP_DRY_RUN:-0}" = "1" ]; then
    printf '%s\n' "$BIN" "$@"
    exit 0
fi

exec "$BIN" "$@"