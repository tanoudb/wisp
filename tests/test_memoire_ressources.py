"""Les compteurs de sous-ressources du bloc structurel (`ressources_demandees`, `ressources_refusees`).

Cause du zéro d'avant : aucun moteur ne relevait le nombre de sous-ressources demandées (la valeur était écrite en
dur à 0) ; et `ressources_refusees` ne recevait jamais la liste des refus (aucun appelant ne la passait). Le navigateur
compte maintenant chaque requête qui n'est pas une navigation et chaque 403 du même hôte ; un moteur sans navigateur
n'en charge aucune (0 exact). Le test d'intégration ouvre un vrai Chrome contre le faux site.
"""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

from wisp import DriverWisp
from wisp.memoire.producteur import structurel
from wisp.parcours import MoteurDriver, Reponse


def test_le_bloc_structurel_lit_les_compteurs_de_la_reponse():
    reponse = Reponse(200, "http://h/", "<html></html>", 1.0, ressources_demandees=7, ressources_refusees=2)
    bloc = structurel(reponse)
    assert bloc["ressources_demandees"] == 7 and bloc["ressources_refusees"] == 2


def test_sans_compteur_un_moteur_sans_navigateur_ecrit_zero():
    bloc = structurel(Reponse(200, "http://h/", "<html></html>", 1.0))
    assert bloc["ressources_demandees"] == 0 and bloc["ressources_refusees"] == 0


def test_une_liste_de_refus_passee_a_structurel_l_emporte():
    reponse = Reponse(200, "http://h/", "", 1.0, ressources_refusees=1)
    assert structurel(reponse, [("a", 403), ("b", 403)])["ressources_refusees"] == 2


def _lire(site, nom: str) -> Reponse:
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        return moteur.lire(f"{site.racine}/spa/{nom}")
    finally:
        moteur.fermer()


@pytest.mark.integration
def test_un_vrai_chrome_compte_les_sous_ressources_demandees_et_refusees():
    with SiteFactice() as site:
        rien = _lire(site, "rien")
        chargement = _lire(site, "chargement")  # deux appels de données (citations, texte)
        refus = _lire(site, "refus")  # deux appels de données, dont un 403
    assert rien.ressources_demandees == 0 and rien.ressources_refusees == 0
    assert chargement.ressources_demandees == 2 and chargement.ressources_refusees == 0
    assert refus.ressources_demandees == 2 and refus.ressources_refusees == 1
    assert structurel(chargement)["ressources_demandees"] == 2
    assert structurel(refus)["ressources_refusees"] == 1
