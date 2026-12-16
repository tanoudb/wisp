"""Banc du régime rapide, protocole v7 (`docs/ia/objectifs-et-metriques-v7.md`) : ce que le faux site ajoute.

- structure `suivie` : listes `/rc/liste?page=k`, fiches `/rc/fiche/k` et zones `/rc/zone/k`, chacune avec son lien
  `a.suivante` vers la page de même type qui suit (`k+1`), jamais sur la dernière ;
- sitemap `suite-<type>-<debut>.xml` : les 40 pages de la chaîne à partir de `debut`, puis 960 adresses de
  remplissage, toutes de l'hôte qui demande (`Host`), 1 000 adresses en tout ;
- `latence_page` : attente avant la réponse de chaque page d'un hôte simulé.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request

import pytest
from site_factice import SITEMAP_SUITE_PAGES, SITEMAP_SUITE_TOTAL, SiteFactice

from wisp.ia.banc import HoteSimule, Periode


def _lire(adresse: str, hote: str | None = None) -> tuple[int, str]:
    requete = urllib.request.Request(adresse)
    if hote is not None:
        requete.add_header("Host", hote)
    with urllib.request.urlopen(requete, timeout=10) as r:  # noqa: S310 — faux site local
        return r.status, r.read().decode("utf-8")


_TOUT_RAPIDE = HoteSimule(
    "hote-000.localhost",
    "standard",
    "cloudflare",
    (Periode(0, {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}),),
)


def test_la_structure_suivie_donne_le_lien_suivant_a_chaque_page_jusqu_a_la_derniere():
    with SiteFactice(rc_structure="suivie", rc_elements=3, rc_par_page=1, hotes_simules=[_TOUT_RAPIDE]) as site:
        assert site.rc_pages == 3 and site.rc_categories == 0
        racine = f"http://hote-000.localhost:{site.port}"
        for numero in (1, 2, 3):
            _, html = _lire(f"{racine}/rc/liste?page={numero}")
            attendu = f'href="/rc/liste?page={numero + 1}"' if numero < 3 else None
            assert ('class="suivante"' in html) is (attendu is not None)
            assert (attendu in html) if attendu is not None else True
            assert 'class="lien"' in html
        for type_page in ("fiche", "zone"):
            for rang in (1, 2, 3):
                _, html = _lire(f"{racine}/rc/{type_page}/{rang}")
                assert 'class="annonce"' in html
                attendu = f'href="/rc/{type_page}/{rang + 1}"'
                if rang < 3:
                    assert 'class="suivante"' in html and attendu in html
                else:
                    assert 'class="suivante"' not in html


def test_les_autres_structures_n_ont_pas_le_lien_suivant_sur_les_fiches():
    with SiteFactice(rc_structure="paginee", rc_elements=3, rc_par_page=1) as site:
        _, html = _lire(f"{site.racine}/rc/fiche/1")
        assert 'class="suivante"' not in html
        _, liste = _lire(f"{site.racine}/rc/liste?page=1")
        assert 'href="/rc/liste?page=2"' in liste  # la liste paginée garde son lien, comme avant


def test_le_sitemap_suite_liste_les_40_pages_puis_le_remplissage_de_l_hote_qui_demande():
    with SiteFactice(rc_structure="suivie", rc_elements=80, rc_par_page=1) as site:
        hote = "hote-1200.localhost:4321"
        statut, xml = _lire(f"{site.racine}/sm/suite-liste-5.xml", hote=hote)
        assert statut == 200
        locs = re.findall(r"<loc>([^<]+)</loc>", xml)
        assert len(locs) == SITEMAP_SUITE_TOTAL == 1000
        base = f"http://{hote}"
        assert locs[:40] == [f"{base}/rc/liste?page={k}" for k in range(5, 5 + SITEMAP_SUITE_PAGES)]
        assert locs[40] == f"{base}/rc/liste?page=1001"
        assert locs[-1] == f"{base}/rc/liste?page={1000 + SITEMAP_SUITE_TOTAL - SITEMAP_SUITE_PAGES}"
        assert all(loc.startswith(f"{base}/rc/") for loc in locs)
        for nom, attendu in (("suite-fiche-1.xml", "/rc/fiche/"), ("suite-zone-41.xml", "/rc/zone/")):
            _, xml = _lire(f"{site.racine}/sm/{nom}", hote=hote)
            locs = re.findall(r"<loc>([^<]+)</loc>", xml)
            assert len(locs) == 1000 and all(attendu in loc for loc in locs[:40])
        # début hors des pages qui laissent 40 pages après lui : 404
        for nom in ("suite-liste-0.xml", "suite-liste-42.xml", "suite-categorie-1.xml"):
            with pytest.raises(urllib.error.HTTPError) as erreur:
                _lire(f"{site.racine}/sm/{nom}", hote=hote)
            assert erreur.value.code == 404


def test_le_sitemap_sans_hote_explicite_garde_l_origine_du_site():
    with SiteFactice(rc_structure="suivie", rc_elements=80, rc_par_page=1) as site:
        _, xml = _lire(f"{site.racine}/sm/suite-fiche-3.xml")
        locs = re.findall(r"<loc>([^<]+)</loc>", xml)
        assert locs[0] == f"{site.racine}/rc/fiche/3" and locs[39] == f"{site.racine}/rc/fiche/42"


@pytest.mark.budget
def test_la_latence_par_page_retient_la_reponse_de_l_hote_simule():
    hote = HoteSimule(
        "hote-1200.localhost",
        "standard",
        "cloudflare",
        (Periode(0, {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}),),
    )
    with SiteFactice(
        rc_structure="suivie", rc_elements=3, rc_par_page=1, hotes_simules=[hote], latence_page=0.05
    ) as site:
        debut = time.monotonic()
        statut, html = _lire(f"http://hote-1200.localhost:{site.port}/rc/fiche/1")
        ecoule = time.monotonic() - debut
        assert statut == 200 and 'class="annonce"' in html
        assert ecoule >= 0.045, ecoule
        # une page ordinaire (hors hôte simulé) ne paie pas la latence des hôtes simulés
        debut = time.monotonic()
        _lire(f"{site.racine}/annonces?page=1")
        assert time.monotonic() - debut < 0.045
        with pytest.raises(ValueError):
            SiteFactice(latence_page=-0.1)
