"""Le cas d'une navigation que Chrome n'a pas pu faire : sa page d'erreur n'est pas une sortie du site."""

from __future__ import annotations

from wisp.sentinelle import Sentinelle


def _examiner(adresse_finale: str, statut: int | None = None):
    return Sentinelle(["h.test"]).examiner(
        type_page="liste",
        adresse="https://h.test/a",
        statut=statut,
        adresse_finale=adresse_finale,
        dans_le_motif=True,
        html="<html><body>erreur</body></html>",
    )


def test_une_page_d_erreur_de_chrome_est_dite_navigation_echouee_pas_sortie_du_site():
    alerte = _examiner("chrome-error://chromewebdata/")
    assert alerte is not None and alerte.signe == "hors_site"
    assert "navigation échouée" in alerte.detail
    assert "redirection vers un autre hôte" not in alerte.detail


def test_une_vraie_sortie_du_site_reste_une_redirection_vers_un_autre_hote():
    alerte = _examiner("https://autre.test/a")
    assert alerte is not None and alerte.signe == "hors_site"
    assert "redirection vers un autre hôte" in alerte.detail
