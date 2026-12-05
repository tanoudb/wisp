"""Audit de l’équipe du 05/12/2026 (traces `outputs/benchmark-antibots-2026-12-05/`), côté profil :

- une redirection interne (301, 302, 307, 308) vers le même site est suivie, trois sauts au plus (nike.com vers `/fr/`,
  foncia.com/achat vers `/acheter`, data.gouv.fr/fr/datasets/ vers `/datasets`) ;
- HTTP n'est pas recommandé quand la page est écrite par JavaScript ou n'a presque aucun texte visible (bienici.com,
  archive.org).

Pages écrites d'après les traces ; aucun réseau : un lecteur de faux sites (`Reponse` écrites à la main)."""

from __future__ import annotations

import httpx
import pytest

from wisp.parcours import Reponse
from wisp.profil import profiler
from wisp.robots_lecteur import LecteurRobots

PAGE_LISIBLE = (
    "<html><head><title>Boutique</title></head><body>"
    + "".join(
        f"<article><h2>Produit {i}</h2><p>Un texte de présentation assez long pour peser ({i}).</p></article>"
        for i in range(30)
    )
    + "</body></html>"
)


def _robots(tmp_path) -> LecteurRobots:
    return LecteurRobots(
        ["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(lambda requete: httpx.Response(404))
    )


def _faux_site(pages: dict[str, tuple[int, str, str | None]]):
    """`pages` : adresse → (statut, html, location). Rend le lecteur et la liste des adresses demandées."""
    demandees: list[str] = []

    def lire(adresse: str) -> Reponse:
        demandees.append(adresse)
        statut, html, location = pages[adresse]
        return Reponse(statut, adresse, html, 1.0, location, {"content-type": "text/html"})

    return lire, demandees


@pytest.mark.parametrize("statut", [301, 302, 307, 308])
def test_une_redirection_interne_est_suivie_quel_que_soit_son_statut(tmp_path, statut):
    lire, demandees = _faux_site(
        {
            "https://exemple.test/": (statut, "", "/fr/"),
            "https://exemple.test/fr/": (200, PAGE_LISIBLE, None),
        }
    )
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "http", profil.raison
    assert profil.page.statut == 200 and profil.page.adresse_finale == "https://exemple.test/fr/"
    assert demandees == ["https://exemple.test/", "https://exemple.test/fr/"]


def test_trois_sauts_sont_suivis_pas_quatre(tmp_path):
    pages = {f"https://exemple.test/{i}": (302, "", f"/{i + 1}") for i in range(0, 6)}
    pages["https://exemple.test/3"] = (200, PAGE_LISIBLE, None)
    lire, demandees = _faux_site(pages)
    assert profiler("https://exemple.test/0", lire, lecteur_robots=_robots(tmp_path)).recommandation == "http"
    assert len(demandees) == 4  # la page de départ puis trois sauts

    pages["https://exemple.test/4"] = (200, PAGE_LISIBLE, None)
    pages["https://exemple.test/3"] = (302, "", "/4")
    lire, demandees = _faux_site(pages)
    profil = profiler("https://exemple.test/0", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "arret" and "redirection" in profil.raison
    assert len(demandees) == 4


def test_une_redirection_vers_un_sous_domaine_du_meme_site_est_suivie(tmp_path):
    lire, demandees = _faux_site(
        {
            "https://exemple.test/": (301, "", "https://www.exemple.test/accueil"),
            "https://www.exemple.test/accueil": (200, PAGE_LISIBLE, None),
        }
    )
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "http", profil.raison
    assert demandees == ["https://exemple.test/", "https://www.exemple.test/accueil"]


def test_une_redirection_vers_un_domaine_tiers_n_est_pas_suivie(tmp_path):
    lire, demandees = _faux_site({"https://exemple.test/": (302, "", "https://tiers.test/")})
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "arret" and profil.page.statut == 302
    assert demandees == ["https://exemple.test/"]


def test_une_redirection_vers_un_suffixe_partage_n_est_pas_suivie(tmp_path):
    lire, demandees = _faux_site({"https://monsite.github.io/": (302, "", "https://autre.github.io/")})
    profil = profiler("https://monsite.github.io/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "arret" and demandees == ["https://monsite.github.io/"]


# ── HTTP recommandé à tort ───────────────────────────────────────────────────────────────────────────

COQUILLE_AVEC_BANDEAU = (
    "<html><head><title>Annonces</title></head><body><div id='app'></div>"
    + "".join(f'<script src="/bundle-{i}.js"></script>' for i in range(8))
    + "<script>window.__NUXT__={}; ReactDOM.render(App, document.getElementById('app'));</script></body></html>"
)
PAGE_PRESQUE_SANS_TEXTE = (
    "<html><head><title>Archive</title></head><body><div class='cadre'><a href='/web/'>Wayback</a>"
    "<p>Chargement…</p></div></body></html>"
)


@pytest.mark.parametrize("html", [COQUILLE_AVEC_BANDEAU, PAGE_PRESQUE_SANS_TEXTE])
def test_http_n_est_pas_recommande_sur_une_page_ecrite_par_javascript_ou_sans_texte(tmp_path, html):
    lire, _ = _faux_site({"https://exemple.test/": (200, html, None)})
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.recommandation == "navigateur", (profil.recommandation, profil.raison)


def test_http_reste_recommande_sur_une_page_lisible(tmp_path):
    lire, _ = _faux_site({"https://exemple.test/": (200, PAGE_LISIBLE, None)})
    assert profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path)).recommandation == "http"


def test_http_n_est_pas_recommande_sous_500_caracteres_de_texte_avec_un_script(tmp_path):
    """Entre 200 et 500 caractères (le seuil de `probable` est à 200) : ni conteneur vide ni coquille, un script."""
    html = (
        "<html><head><title>x</title></head><body><p>"
        + "Un peu de texte. " * 20
        + "</p><script src='/app.js'></script></body></html>"
    )
    lire, _ = _faux_site({"https://exemple.test/": (200, html, None)})
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert 200 <= profil.js.texte_visible < 500 and not profil.js.probable
    assert profil.recommandation == "navigateur", profil.raison


def test_une_page_courte_sans_aucun_script_reste_lue_en_http(tmp_path):
    html = "<html><head><title>x</title></head><body><p>" + "Un peu de texte. " * 20 + "</p></body></html>"
    lire, _ = _faux_site({"https://exemple.test/": (200, html, None)})
    profil = profiler("https://exemple.test/", lire, lecteur_robots=_robots(tmp_path))
    assert profil.js.texte_visible < 500 and profil.recommandation == "http"
