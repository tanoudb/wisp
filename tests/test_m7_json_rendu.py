"""Essais réels du 06/12, partie 3.c : quand M7 lit une page rendue par le navigateur, l'essai tente aussi M4 (blocs
JSON comme `__NEXT_DATA__`) sur ce même HTML rendu, sans requête de plus. Faux site Next.js et faux navigateur."""

from __future__ import annotations

import json

import pytest
from banc_methodes import CHAMPS, Cas, Reseau, Serveur

from wisp.plan import Etape, Methode, charger_seuils, essayer, etape_retenue

ANNONCES = [
    {
        "id": 100 + i,
        "title": f"Maison {i}",
        "price": 200_000 + 5_000 * i,
        "city": ("Lyon", "Nantes", "Lille")[i % 3],
        "url": f"/voi/{100 + i}",
    }
    for i in range(20)
]
DONNEES = {"props": {"pageProps": {"searchData": {"ads": ANNONCES, "total": 20}}}, "page": "/recherche"}
# Le DOM rendu n'a aucune carte répétée : le repérage HTML n'y lit rien, seul le bloc JSON porte les annonces.
RENDUE = (
    '<html><head><title>Annonces</title></head><body><div id="__next"><main><h1>Résultats de la recherche</h1>'
    "<p>Chargement des annonces…</p></main></div>"
    f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(DONNEES)}</script></body></html>'
)
COQUILLE = '<html><body><div id="__next"></div><script src="/_next/static/app.js"></script></body></html>'


def faux_next(_racine: str) -> Cas:
    return Cas(
        "faux_next",
        "M7",
        {("GET", "/recherche"): (200, "text/html", COQUILLE)},
        depart="/recherche",
        rendu={"/recherche": RENDUE},
    )


def jouer(avec_json: bool = True):
    with Serveur(faux_next) as serveur:
        if not avec_json:
            serveur.cas.rendu = {"/recherche": RENDUE.split("<script id=")[0] + "</body></html>"}
        reseau = Reseau(serveur)
        etape = Etape(
            1, Methode.M7, "page rendue", adresse=f"{serveur.racine}/recherche", depart=f"{serveur.racine}/recherche"
        )
        try:
            essai = essayer([etape], CHAMPS, reseau.acces(), seuils=charger_seuils())
        finally:
            reseau.fermer()
        return essai, etape, serveur


def test_m7_tente_m4_sur_la_page_rendue_sans_requete_de_plus():
    essai, etape, serveur = jouer()
    resultat = essai.resultats[0]
    # Les données structurées de la page rendue l'emportent : M4 est retenue, la ligne du navigateur reste celle de M7.
    assert essai.retenue is Methode.M4 and resultat.methode is Methode.M7 and resultat.statut == "retenue", (
        resultat.motif
    )
    assert resultat.enregistrements == 20
    assert resultat.par_champ["titre"] == resultat.par_champ["prix"] == resultat.par_champ["lien"] == 1.0
    assert etape_retenue([etape], essai).bloc == "next_data"  # la fabrique lit ce bloc sur la page rendue
    assert "bloc" in resultat.fiches and "page rendue" in resultat.fiches
    # le navigateur est le faux : aucune page n'est demandée en HTTP (hors robots.txt)
    assert [r for r in serveur.requetes if r[1] != "/robots.txt"] == []


def test_sans_bloc_json_dans_la_page_rendue_m7_reste_ce_qu_elle_etait():
    essai, etape, _ = jouer(avec_json=False)
    resultat = essai.resultats[0]
    assert resultat.bloc_rendu is None and etape_retenue([etape], essai).bloc is None
    assert "page rendue" not in resultat.fiches


@pytest.mark.parametrize("avec_json", [True])
def test_la_recette_lit_le_bloc_sur_la_page_rendue(avec_json, tmp_path):
    """La recette fabriquée pour M7 avec un bloc lit le JSON de la page rendue (moteur navigateur)."""
    from wisp.fabrique import fabriquer

    with Serveur(faux_next) as serveur:
        reseau = Reseau(serveur)
        etape = Etape(
            1,
            Methode.M7,
            "page rendue",
            adresse=f"{serveur.racine}/recherche",
            depart=f"{serveur.racine}/recherche",
            bloc="next_data",
        )
        acces = reseau.acces()
        try:
            fabrication = fabriquer(
                etape,
                CHAMPS,
                adresse=f"{serveur.racine}/recherche",
                nom="faux-next",
                collection="annonces",
                autorisation="local",
                lire=acces.http,
                rendu=acces.rendu,
                seuils=charger_seuils(),
            )
        finally:
            reseau.fermer()
    assert "next_data" in fabrication.texte and "moteur: navigateur" in fabrication.texte
    assert fabrication.completude == 1.0
