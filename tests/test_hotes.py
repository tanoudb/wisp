"""Hôtes autorisés : la fonction de correspondance (`wisp.hotes.correspond`), le refus des jokers trop larges, et un
test par contrôle de périmètre qui s'en sert (recette, sentinelle, sitemap, périmètre des moteurs, verrou réseau,
relais)."""

from __future__ import annotations

import dataclasses
import socket

import pytest

from wisp.base import liste_directe, proxy_verrou
from wisp.hotes import (
    SUFFIXES_PARTAGES,
    controler_motif,
    correspond,
    hotes_du_site,
    lignes_hors_site,
    meme_site,
    normaliser,
)
from wisp.perimetre import DestinationRefusee, est_autorisee, verifier_url
from wisp.proxy_identite import ProxyIdentite, RelaisProxy
from wisp.recettes import RecetteInvalide, lire_texte
from wisp.sentinelle import Sentinelle
from wisp.sitemap import Lecture, lire_sitemap

# ── La fonction de correspondance ───────────────────────────────────────


@pytest.mark.parametrize(
    ("hote", "motifs", "attendu"),
    [
        ("exemple.fr", ["exemple.fr"], True),  # exact
        ("autre.fr", ["exemple.fr"], False),
        ("www.exemple.fr", ["exemple.fr"], False),  # un hôte exact ne couvre pas ses sous-domaines
        ("www.exemple.fr", ["*.exemple.fr"], True),  # joker
        ("a.b.exemple.fr", ["*.exemple.fr"], True),  # tous les niveaux
        ("exemple.fr", ["*.exemple.fr"], False),  # le joker ne couvre pas le domaine lui-même
        ("exemple.fr", ["exemple.fr", "*.exemple.fr"], True),  # ... à lister à part
        ("malexemple.fr", ["*.exemple.fr"], False),  # suffixe `.exemple.fr` entier, jamais `exemple.fr` tout court
        ("www.malexemple.fr", ["*.exemple.fr"], False),
        ("exemple.fr.pirate.com", ["*.exemple.fr"], False),
        ("WWW.Exemple.FR", ["*.exemple.fr"], True),  # majuscules, côté hôte
        ("www.exemple.fr", ["*.EXEMPLE.fr"], True),  # majuscules, côté motif
        ("www.exemple.fr.", ["*.exemple.fr"], True),  # point final (nom absolu)
        ("exemple.fr.", ["exemple.fr"], True),
        ("", ["exemple.fr"], False),  # hôte vide : jamais
        ("", ["*.exemple.fr"], False),
        ("a.exemple.fr", [], False),
        ("::1", ["::1"], True),  # IPv6
        ("::1", ["[::1]"], True),  # ... écrite avec crochets
        ("www.xn--caf-dma.fr", ["*.café.fr"], True),  # IDN : l'hôte arrive en punycode, le motif en Unicode
        ("www.café.fr", ["*.xn--caf-dma.fr"], True),  # ... et l'inverse
        ("xn--caf-dma.fr", ["café.fr"], True),
        ("cafe.fr", ["*.café.fr"], False),
    ],
)
def test_correspondance(hote, motifs, attendu):
    assert correspond(hote, motifs) is attendu


def test_l_etoile_seule_n_est_pas_un_joker_de_la_fonction():
    """`*` (périmètre illimité) est traité avant, par `perimetre` : la fonction ne le lit jamais comme « tout »."""
    assert correspond("exemple.fr", ["*"]) is False


def test_normaliser():
    assert normaliser(" WWW.Exemple.FR. ") == "www.exemple.fr"
    assert normaliser("[::1]") == "::1"
    assert normaliser("café.fr") == "xn--caf-dma.fr"


# ── Les jokers refusés au contrôle de la recette ────────────────────────


@pytest.mark.parametrize(
    "motif",
    [
        "*",  # tout le web
        "*.fr",  # un seul label
        "*.com",
        "*.localhost",
        "*.",
        "*.exemple.fr.*",  # un seul joker
        "www.*.fr",  # en tête seulement
        "ex*.fr",
        "*exemple.fr",
        "*.co.uk",  # suffixes partagés
        "*.org.uk",
        "*.com.au",
        "*.co.jp",
        "*.com.br",
        "*.github.io",
        "*.GitLab.io",
        "*.netlify.app",
        "*.vercel.app",
        "*.pages.dev",
        "*.herokuapp.com",
        "*.blogspot.com",
        "*.appspot.com",
        "*.cloudfront.net",
        "*.azurewebsites.net",
        "",
        "https://exemple.fr",
        "exemple.fr/chemin",
        "*.exemple.fr/",
    ],
)
def test_motifs_refuses(motif):
    assert controler_motif(motif)


@pytest.mark.parametrize(
    "motif",
    [
        "exemple.fr",
        "*.exemple.fr",
        "*.toscrape.com",
        "*.monsite.github.io",
        "*.a.b.fr",
        "127.0.0.1",
        "localhost",
        "::1",
    ],
)
def test_motifs_acceptes(motif):
    assert controler_motif(motif) is None


def test_liste_des_suffixes_partages_contient_les_plus_courants():
    for suffixe in ("co.uk", "org.uk", "com.au", "co.jp", "com.br", "github.io", "gitlab.io", "netlify.app"):
        assert suffixe in SUFFIXES_PARTAGES


def recette_avec_hotes(*hotes: str) -> str:
    return (
        "recette: 1\nnom: essai\nautorisation: accord\n"
        f"hotes: {list(hotes)}\n"
        "depart: [{url: 'https://www.exemple.fr/a', type: p}]\npages: {p: {url: '.*'}}\n"
    )


def test_la_recette_refuse_un_joker_trop_large():
    with pytest.raises(RecetteInvalide) as erreur:
        lire_texte(recette_avec_hotes("*.co.uk"))
    assert "suffixe" in str(erreur.value) and "hotes" in str(erreur.value)
    with pytest.raises(RecetteInvalide):
        lire_texte(recette_avec_hotes("*"))
    with pytest.raises(RecetteInvalide):
        lire_texte(recette_avec_hotes("*.fr"))


def test_la_recette_accepte_un_joker_et_le_depart_est_controle_avec_la_meme_fonction():
    recette = lire_texte(recette_avec_hotes("*.exemple.fr"))  # le départ www.exemple.fr est un sous-domaine
    assert recette.hotes == ["*.exemple.fr"]
    with pytest.raises(RecetteInvalide) as erreur:
        lire_texte(recette_avec_hotes("exemple.fr"))  # `www.` n'est pas couvert par l'hôte exact
    assert "n'est pas dans hotes" in str(erreur.value)


# ── Hôtes écrits par Wisp ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("adresse", "attendu"),
    [
        ("https://exemple.fr/liste", ["exemple.fr", "*.exemple.fr"]),
        ("https://www.exemple.fr/liste", ["exemple.fr", "*.exemple.fr"]),  # `www.` de tête retiré
        ("https://WWW.Exemple.FR/liste", ["exemple.fr", "*.exemple.fr"]),
        ("https://annonces.exemple.fr/", ["annonces.exemple.fr", "*.annonces.exemple.fr"]),
        ("http://127.0.0.1:8770/", ["127.0.0.1"]),  # une adresse IP n'a pas de sous-domaines
        ("http://localhost/", ["localhost"]),
        ("https://monsite.github.io/", ["monsite.github.io", "*.monsite.github.io"]),
        ("https://github.io/", ["github.io"]),  # le joker serait refusé : l'hôte seul
        ("https://www.fr/", ["www.fr", "*.www.fr"]),  # `www.fr` n'a qu'un `www.` : c'est le domaine lui-même
    ],
)
def test_hotes_ecrits_par_wisp(adresse, attendu):
    assert hotes_du_site(adresse) == attendu
    assert all(controler_motif(h) is None for h in hotes_du_site(adresse))  # une recette écrite par Wisp est valide


def test_les_hotes_ecrits_couvrent_www():
    hotes = hotes_du_site("https://www.exemple.fr/liste")
    assert correspond("www.exemple.fr", hotes) and correspond("exemple.fr", hotes)
    assert correspond("fiches.exemple.fr", hotes) and not correspond("autre.fr", hotes)


# ── Un test par contrôle de périmètre ───────────────────────────────────


def test_perimetre_des_moteurs(monkeypatch):
    autorises = ("*.exemple.fr", "exemple.fr")
    assert est_autorisee("http://127.0.0.1/", ("127.0.0.1", "*.exemple.fr"))
    with pytest.raises(DestinationRefusee):
        verifier_url("https://malexemple.fr/", autorises)
    with pytest.raises(DestinationRefusee):
        verifier_url("https://www.exemple.fr.pirate.com/", autorises)
    # un hôte reconnu par un joker qui résout vers un réseau interne reste refusé (même contrôle que l'hôte exact)
    monkeypatch.setattr(socket, "getaddrinfo", lambda hote, *a, **k: [(2, 1, 6, "", ("10.0.0.5", 80))])
    with pytest.raises(DestinationRefusee, match="réseau interne"):
        verifier_url("https://www.exemple.fr/", autorises)
    monkeypatch.setattr(socket, "getaddrinfo", lambda hote, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 80))])
    assert verifier_url("https://www.exemple.fr/", autorises) == "https://www.exemple.fr/"


def test_verrou_reseau_du_navigateur():
    assert liste_directe(("*.exemple.fr", "Exemple.FR")) == ["*.exemple.fr", "exemple.fr"]
    verrou = proxy_verrou(("*.exemple.fr", "exemple.fr"))
    assert verrou is not None and verrou["bypass"] == "*.exemple.fr,exemple.fr"


def test_verrou_reseau_joint_les_hotes_localhost_en_direct():
    # Chrome ne contourne pas le mandataire pour `x.localhost` avec la seule règle `*.localhost` : on ajoute `localhost`
    assert liste_directe(("chrome-000.localhost",)) == ["chrome-000.localhost", "localhost"]
    assert liste_directe(("*.localhost", "localhost")) == ["*.localhost", "localhost"]


class RouteFausse:
    """Une requête de navigation du cadre principal, comme Playwright la donne à `DriverWisp._filtrer`."""

    def __init__(self, url: str) -> None:
        self.request = type(
            "R",
            (),
            {"url": url, "is_navigation_request": lambda self: True, "frame": None, "resource_type": "document"},
        )()
        self.abandon: str | None = None
        self.continuee = False

    def abort(self, raison: str) -> None:
        self.abandon = raison

    def continue_(self, *a, **k) -> None:
        self.continuee = True


def test_garde_de_navigation_du_navigateur(monkeypatch):
    from wisp.moteur import DriverWisp

    public = [(2, 1, 6, "", ("93.184.216.34", 80))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda hote, *a, **k: public)  # pas de DNS
    moteur = DriverWisp(("*.exemple.fr", "exemple.fr"))
    moteur.mesures.details["requetes_bloquees"] = 0  # réglé à l'ouverture du navigateur
    # une requête autorisée repart telle quelle
    moteur._config = dataclasses.replace(moteur._config, identite_native=True)
    moteur.hotes_navigation = ("*.exemple.fr",)
    refusee = RouteFausse("https://exemple.fr/")  # le domaine lui-même n'est pas dans la garde de la recette
    moteur._filtrer(refusee)
    assert refusee.abandon == "blockedbyclient"
    moteur.hotes_navigation = ("exemple.fr", "*.exemple.fr")
    for url in ("https://exemple.fr/", "https://www.exemple.fr/liste"):
        route = RouteFausse(url)
        moteur._filtrer(route)
        assert route.abandon is None
    etrangere = RouteFausse("https://malexemple.fr/")
    moteur._filtrer(etrangere)
    assert etrangere.abandon == "blockedbyclient"


def test_relais_des_identites():
    amont = ProxyIdentite("http", "127.0.0.1", 9)
    relais = RelaisProxy(amont, ("*.exemple.fr",), ("challenges.cloudflare.com",))
    assert relais._autorise("www.exemple.fr") and relais._autorise("WWW.EXEMPLE.FR")
    assert relais._autorise("challenges.cloudflare.com")
    assert not relais._autorise("exemple.fr")  # le joker ne couvre pas le domaine lui-même
    assert not relais._autorise("malexemple.fr")
    assert not relais._autorise("")


def test_sentinelle_hors_site_et_refus_de_ressource():
    sentinelle = Sentinelle(["exemple.fr", "*.exemple.fr"])
    ok = sentinelle.examiner(
        type_page="p",
        adresse="https://exemple.fr/a",
        statut=200,
        adresse_finale="https://www.exemple.fr/a",  # redirection vers un sous-domaine reconnu : pas une alerte
        dans_le_motif=True,
    )
    assert ok is None
    alerte = sentinelle.examiner(
        type_page="p",
        adresse="https://exemple.fr/a",
        statut=200,
        adresse_finale="https://malexemple.fr/a",
        dans_le_motif=True,
    )
    assert alerte is not None and alerte.signe == "hors_site"
    # un 403 de ressource d'un sous-domaine reconnu est un refus du site ; celui d'un autre hôte ne dit rien
    refus = sentinelle.examiner_ressources([("https://cdn.exemple.fr/x.js", 403, None)])
    assert refus is not None
    assert sentinelle.examiner_ressources([("https://cdn.autre.fr/x.js", 403, None)]) is None


def urlset(*adresses: str) -> bytes:
    blocs = "".join(f"<url><loc>{a}</loc></url>" for a in adresses)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{blocs}</urlset>'.encode()


def test_sitemap_garde_les_sous_domaines_reconnus_et_compte_les_autres_par_hote():
    fichiers = {
        "https://exemple.fr/sitemap.xml": urlset(
            "https://exemple.fr/a",
            "https://www.exemple.fr/b",
            "https://malexemple.fr/c",
            "https://autre.fr/d",
            "https://autre.fr/e",
        )
    }
    resultat = lire_sitemap(
        "https://exemple.fr/sitemap.xml", lambda a: Lecture(200, fichiers[a]), ("exemple.fr", "*.exemple.fr")
    )
    assert [e.adresse for e in resultat.entrees] == ["https://exemple.fr/a", "https://www.exemple.fr/b"]
    assert resultat.hors_hotes == 3
    assert resultat.hors_hotes_par_hote == {"malexemple.fr": 1, "autre.fr": 2}


@pytest.mark.parametrize(
    ("origine", "cible", "attendu"),
    [
        ("www.airfrance.fr", "wwws.airfrance.fr", True),  # un sous-domaine du même site
        ("www.airfrance.fr", "airfrance.fr", True),  # le domaine nu du même site
        ("www.airfrance.fr", "WWW.AirFrance.fr.", True),  # la casse et le point final ne comptent pas
        ("airfrance.fr", "a.b.airfrance.fr", True),
        ("www.airfrance.fr", "airfrance.com", False),  # un autre domaine
        ("www.airfrance.fr", "malairfrance.fr", False),  # le suffixe se compare entier
        ("www.airfrance.fr", "airfrance.fr.pirate.test", False),
        ("monsite.github.io", "autre.github.io", False),  # un suffixe partagé n'est pas un site
        ("www.github.io", "x.github.io", False),
        ("exemple.co.uk", "autre.co.uk", False),
        ("127.0.0.1", "127.0.0.2", False),  # une adresse IP n'a pas de sous-domaines
        ("", "airfrance.fr", False),
    ],
)
def test_meme_site(origine, cible, attendu):
    assert meme_site(origine, cible) is attendu


def test_phrase_a_copier():
    lignes = lignes_hors_site(
        {"total": 7, "hotes": [{"hote": "books.exemple.fr", "nb": 5}, {"hote": "x.fr", "nb": 1}], "autres": 1}
    )
    assert lignes[0].startswith("Liens hors périmètre écartés : 7")
    assert "  5 vers books.exemple.fr : ajoutez --hote books.exemple.fr" in lignes
    assert "  1 vers d'autres hôtes" in lignes
    assert lignes_hors_site({"total": 0, "hotes": [], "autres": 0}) == []
