"""Le faux site à hôtes simulés (`*.localhost`) : règles par hôte, jour qui change, parité avec le simulateur."""

from __future__ import annotations

import dataclasses
import re

import pytest
from site_factice import SiteFactice

from wisp.blocage import juger
from wisp.ia.banc import HoteSimule, Periode, Simulateur, generer_hotes
from wisp.ia.calibration import ANCIENNE
from wisp.memoire.producteur import source_par_defaut
from wisp.rapide import MoteurRapide

CHEMINS = {
    "liste": "/rc/liste?page=1",
    "categorie": "/rc/cat/1",
    "fiche": "/rc/fiche/1",
    "zone": "/rc/zone/1",
}
ATTENDU = {"liste": [".lien"], "categorie": [".lien"], "fiche": [".annonce"], "zone": [".annonce"]}


def _sans_limite(h: HoteSimule) -> HoteSimule:
    """Le même hôte sans limite de débit ni bannissement : la parité des règles de page, seule."""
    return dataclasses.replace(
        h, periodes=tuple(dataclasses.replace(p, limite_par_fenetre=None, bannir_apres=None) for p in h.periodes)
    )


def _moteur(hote: str) -> MoteurRapide:
    moteur = MoteurRapide(("*",), (hote,), verifier_tls=False)
    moteur.ouvrir()
    return moteur


def _etat(moteur: MoteurRapide, site: SiteFactice, hote: str, type_page: str) -> str:
    reponse = moteur.lire(f"http://{hote}:{site.port}{CHEMINS[type_page]}")
    return juger(reponse.statut, reponse.entetes, reponse.html, attendu=ATTENDU[type_page]).etat


def test_le_client_http_resout_les_hotes_localhost() -> None:
    hotes = generer_hotes(1, 2)
    with SiteFactice(hotes_simules=hotes) as site:
        moteur = _moteur(hotes[0].nom)
        reponse = moteur.lire(f"http://{hotes[0].nom}:{site.port}/robots.txt")
        assert reponse.statut == 200


def test_source_par_defaut_localhost_et_sous_domaines() -> None:
    assert source_par_defaut("hote-001.localhost") == "synthetique"
    assert source_par_defaut("localhost") == "synthetique" and source_par_defaut("exemple.fr") == "reel"


def test_parite_simulateur_et_faux_site_au_cran_rapide() -> None:
    hotes = [_sans_limite(h) for h in generer_hotes(1, 6)]
    with SiteFactice(rc_structure="catalogue", hotes_simules=hotes) as site:
        for h in hotes:
            for jour in (0, 3):
                site.jour = jour
                # Les règles seules : le faux site ne pose aucun défi, donc on compare à la calibration sans défi.
                sim = Simulateur([h], 1, bruit_reseau=0, calibration=ANCIENNE)
                moteur = _moteur(h.nom)
                for type_page in CHEMINS:
                    attendu = sim.tenter(h.nom, type_page, "rapide", jour).issue
                    assert _etat(moteur, site, h.nom, type_page) == attendu, (h.nom, jour, type_page)


def test_le_jour_change_la_regle() -> None:
    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}
    apres = {**regles, "fiche": "navigateur"}
    hote = HoteSimule("hote-001.localhost", "legere", "aucun", (Periode(0, regles), Periode(3, apres)))
    with SiteFactice(rc_structure="catalogue", hotes_simules=[hote]) as site:
        moteur = _moteur(hote.nom)
        assert _etat(moteur, site, hote.nom, "fiche") == "ok"
        site.avancer_jour(3)
        assert _etat(moteur, site, hote.nom, "fiche") == "vide"  # une coquille JavaScript


def test_chaque_hote_a_ses_propres_cookies_de_visiteur() -> None:
    hotes = generer_hotes(2, 2)
    with SiteFactice(hotes_simules=hotes) as site:
        moteur = _moteur(hotes[0].nom)
        premiere = moteur.lire(f"http://{hotes[0].nom}:{site.port}/rc/liste?page=1")
        deuxieme = moteur.lire(f"http://{hotes[1].nom}:{site.port}/rc/liste?page=1")
        for reponse in (premiere, deuxieme):
            assert re.search(r"rch=\d+\.\d+", str(reponse.entetes))  # chacun a posé le sien (un par hôte)


def test_la_limite_repond_429_avec_retry_after() -> None:
    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}
    hote = HoteSimule("hote-001.localhost", "legere", "aucun", (Periode(0, regles, limite_par_fenetre=3),))
    with SiteFactice(hotes_simules=[hote]) as site:
        moteur = _moteur(hote.nom)
        statuts = [moteur.lire(f"http://{hote.nom}:{site.port}/rc/liste?page=1") for _ in range(5)]
        assert [r.statut for r in statuts] == [200, 200, 200, 429, 429]
        assert statuts[3].entetes.get("Retry-After") == "1" or statuts[3].entetes.get("retry-after") == "1"
        site.fenetre_s = 0.0  # la fenêtre est vide : le site accepte de nouveau
        assert moteur.lire(f"http://{hote.nom}:{site.port}/rc/liste?page=1").statut == 200


def test_bannissement_par_identite_sur_le_faux_site() -> None:
    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}
    hote = HoteSimule("hote-001.localhost", "legere", "aucun", (Periode(0, regles, bannir_apres=2),))
    with SiteFactice(hotes_simules=[hote]) as site:
        url = f"http://{hote.nom}:{site.port}/rc/liste?page=1"
        banni = _moteur(hote.nom)
        reponses = [banni.lire(url) for _ in range(3)]
        assert [r.statut for r in reponses] == [200, 200, 403]
        assert "bannissement" in str(reponses[2].entetes)
        neuf = _moteur(hote.nom)  # un autre visiteur (autre cookie) n'est pas banni
        assert neuf.lire(url).statut == 200


def test_refus_explicite_apres_n_pages() -> None:
    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}
    hote = HoteSimule("hote-001.localhost", "legere", "aucun", (Periode(0, regles, refus_apres=2),))
    with SiteFactice(hotes_simules=[hote]) as site:
        moteur = _moteur(hote.nom)
        statuts = [moteur.lire(f"http://{hote.nom}:{site.port}/rc/liste?page=1").statut for _ in range(4)]
        assert statuts == [200, 200, 401, 401]


def test_la_recette_d_un_hote_pointe_sur_cet_hote() -> None:
    with SiteFactice(hotes_simules=generer_hotes(1, 1)) as site:
        texte = site.recette_hotes("hote-000.localhost")
        assert "hotes: [hote-000.localhost]" in texte
        assert f"http://hote-000.localhost:{site.port}/rc/liste?page=1" in texte


@pytest.mark.integration
def test_parite_au_cran_navigateur_avec_chrome(tmp_path) -> None:
    from wisp.navigateur import MoteurNavigateur  # noqa: F401  (Chrome réel : tâche 14 pour la mesure complète)

    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "navigateur", "zone": "rapide"}
    hote = HoteSimule("hote-001.localhost", "legere", "aucun", (Periode(0, regles),))
    with SiteFactice(rc_structure="catalogue", hotes_simules=[hote]) as site:
        from wisp.recettes import lire_texte
        from wisp.reglages import charger

        recette = lire_texte(site.recette_hotes(hote.nom))
        moteur = MoteurNavigateur.depuis(recette, charger())
        moteur.ouvrir()
        try:
            reponse = moteur.lire(f"http://{hote.nom}:{site.port}/rc/fiche/1")
            verdict = juger(reponse.statut, reponse.entetes, reponse.html, attendu=[".annonce"])
            assert verdict.etat == "ok"
        finally:
            moteur.fermer()
