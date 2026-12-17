"""Découverte d'une API JSON par le profil (`wisp profiler --navigateur [--cliquer]`) : relevé des réponses JSON que la
page reçoit, un seul clic sur la page elle-même, recommandation `api`. Les premiers tests injectent un faux navigateur ;
les derniers (`integration`) lancent un vrai Chrome sans interface contre le faux site local."""

from __future__ import annotations

import json

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.api_json import Releve, decrire
from wisp.moteur import DriverWisp
from wisp.navigateur import MoteurNavigateur
from wisp.parcours import Reponse
from wisp.profil import Profil, profiler, texte
from wisp.rapide import MoteurRapide


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


# --- avec un faux navigateur -----------------------------------------------------------------------------------


def reponse_json(adresse: str, **kw):
    corps = json.dumps({"results": [{"id": i, "texte": "x" * 30} for i in range(3)], "next": None})
    return decrire(adresse, "GET", 200, "application/json", corps, **kw)


class Faux:
    """Un navigateur de test : `lire` rend la page, `releve_json` les réponses prévues (une liste par relevé)."""

    def __init__(
        self, releves: list[Releve], *, refus_clic: str | None = None, html: str = "<html><body>ok</body></html>"
    ):
        self.releves, self.refus_clic, self.html = list(releves), refus_clic, html
        self.clics: list[str] = []
        self.hotes: list[str] = []

    def lire(self, adresse: str) -> Reponse:
        return Reponse(200, adresse, self.html, 10.0, None, {})

    def releve_json(self, hote: str) -> Releve:
        self.hotes.append(hote)
        return self.releves.pop(0) if self.releves else Releve()

    def cliquer_une_fois(self, selecteur: str) -> None:
        if self.refus_clic:
            raise ValueError(self.refus_clic)
        self.clics.append(selecteur)


def profil_avec(site: SiteFactice, chemin: str, faux: Faux, **options) -> Profil:
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        return profiler(
            f"{site.racine}{chemin}", moteur.lire, faux.lire, observateur=faux, respecter_robots=True, **options
        )
    finally:
        moteur.fermer()


def test_une_reponse_json_qui_porte_des_donnees_fait_recommander_api(site):
    adresse = f"{site.racine}/api/citations?page=1"
    faux = Faux([Releve((reponse_json(adresse),), autres_hotes=2)])
    profil = profil_avec(site, "/profil/texte", faux)
    assert profil.recommandation == "api" and profil.api_adresse == adresse and profil.api_liste == "results[*]"
    assert adresse in profil.raison and profil.bloc is None
    assert profil.api is not None and profil.api.autres_hotes == 2 and profil.api.clic is None
    assert faux.hotes == ["127.0.0.1"] and faux.clics == []  # sans --cliquer : aucun clic


def test_sans_appel_json_le_profil_le_dit_et_garde_sa_recommandation(site):
    profil = profil_avec(site, "/profil/texte", Faux([Releve()]))
    assert profil.recommandation == "http" and profil.api is not None and profil.api.au_chargement == ()
    assert "aucun appel JSON au chargement" in texte(profil)


def test_un_petit_json_sans_liste_ne_change_pas_la_recommandation(site):
    petit = decrire(f"{site.racine}/api/config", "GET", 200, "application/json", '{"debug": false}')
    profil = profil_avec(site, "/profil/texte", Faux([Releve((petit,))]))
    assert profil.recommandation == "http" and profil.api.au_chargement == (petit,)


def test_le_clic_est_unique_et_ses_reponses_sont_relevees_a_part(site):
    adresse = f"{site.racine}/api/citations?page=1"
    faux = Faux([Releve(), Releve((reponse_json(adresse),), autres_hotes=1)])
    profil = profil_avec(site, "/profil/texte", faux, cliquer="#charger")
    assert faux.clics == ["#charger"]
    assert profil.api.clic == "fait" and profil.api.au_chargement == () and len(profil.api.apres_clic) == 1
    assert profil.api.autres_hotes_apres_clic == 1
    assert profil.recommandation == "api" and profil.api_adresse == adresse
    ecrit = texte(profil)
    assert "Clic demandé sur « #charger » : fait" in ecrit and "Réponses JSON après le clic" in ecrit
    assert "1 réponse(s) JSON d'un autre hôte : comptée(s), non listée(s)" in ecrit
    assert "Recommandation : API" in ecrit and 'json: {bloc: "reponse", elements: "results[*]"}' in ecrit


def test_un_clic_refuse_par_le_navigateur_se_dit_sans_casser_le_profil(site):
    faux = Faux([Releve()], refus_clic="l'élément est invisible : on ne clique pas sur un piège")
    profil = profil_avec(site, "/profil/texte", faux, cliquer="#piege")
    assert profil.recommandation == "http" and profil.api.clic.startswith("non fait : l'élément est invisible")
    assert profil.api.apres_clic == ()


def test_jamais_de_clic_quand_la_page_rendue_est_un_defi(site):
    defi = (
        "<html><head><title>Just a moment...</title></head><body>"
        '<form id="challenge-form" action="/x?__cf_chl_f_tk=zz"></form></body></html>'
    )
    faux = Faux([Releve()], html=defi)
    profil = profil_avec(site, "/profil/texte", faux, cliquer="#charger")
    assert faux.clics == [] and "défi" in profil.api.clic and profil.api.clic.startswith("non fait")


def test_un_releve_en_erreur_se_dit_sans_casser_le_profil(site):
    class Casse(Faux):
        def releve_json(self, hote):
            raise RuntimeError("page fermée")

    profil = profil_avec(site, "/profil/texte", Casse([]), cliquer="#x")
    assert profil.recommandation == "http" and "page fermée" in profil.api.erreur and profil.api.clic is None


def test_pas_de_navigateur_pas_de_releve_et_robots_qui_interdit_garde_l_arret():
    with SiteFactice(robots="User-agent: *\nDisallow: /\n") as ferme:
        faux = Faux([Releve((reponse_json("http://x/api"),))])
        profil = profil_avec(ferme, "/profil/texte", faux, cliquer="#charger")
    assert profil.recommandation == "arret" and profil.api is None and faux.hotes == [] and faux.clics == []


def test_le_profil_sans_observateur_reste_celui_d_avant(site):
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        profil = profiler(
            f"{site.racine}/profil/texte", moteur.lire, lambda a: Reponse(200, a, "<p>x</p>", 1.0, None, {})
        )
    finally:
        moteur.fermer()
    assert profil.api is None and profil.recommandation == "http"


def test_le_texte_et_le_json_d_un_profil_api_sont_surs(site, capsys):
    """Une clé ou une adresse hostile venue d'une réponse JSON n'arrive jamais brute au terminal."""
    hostile = decrire(
        f"{site.racine}/api/x?a=\x9b‮",
        "GET",
        200,
        "application/json",
        json.dumps({"cl\x9b‮": [{"a": "x" * 80}] * 3}),
    )
    faux = Faux([Releve((hostile,))])
    profil = profil_avec(site, "/profil/texte", faux)
    sortie = json.dumps(profil.en_dict(), ensure_ascii=True)
    assert sortie.isascii() and "\x9b" not in sortie
    assert profil.recommandation == "api"


def test_la_charge_nuxt_d_une_autre_page_n_est_pas_une_api_de_la_page(site):
    """Relevé sur billetweb (Nuxt) : les charges `_payload.json` de toutes les pages du menu sont préchargées ;
    seule la charge de la page elle-même est ses données, celle d'une autre page est écartée et comptée."""
    autre = reponse_json(f"{site.racine}/profil/autre/_payload.json?b=1")
    propre = reponse_json(f"{site.racine}/profil/texte/_payload.json?b=1")
    profil = profil_avec(site, "/profil/texte", Faux([Releve((autre, propre))]))
    assert profil.api is not None
    assert [r.adresse for r in profil.api.au_chargement] == [propre.adresse]
    assert profil.api.charges_autres == 1
    assert profil.recommandation == "api" and profil.api_adresse == propre.adresse
    ecrit = texte(profil)
    assert "1 charge(s) Nuxt `_payload.json` d'une autre page" in ecrit
    assert "écartée(s), pas une API de la page" in ecrit
    assert autre.adresse not in ecrit


def test_seule_la_charge_nuxt_d_une_autre_page_ne_fait_pas_recommander_api(site):
    autre = reponse_json(f"{site.racine}/profil/autre/_payload.json?b=1")
    profil = profil_avec(site, "/profil/texte", Faux([Releve((autre,))]))
    assert profil.api is not None and profil.api.charges_autres == 1 and profil.api.au_chargement == ()
    assert profil.recommandation == "http"
    assert "charge(s) Nuxt `_payload.json` d'une autre page" in texte(profil)


def test_la_charge_nuxt_d_une_autre_page_apres_le_clic_est_ecartee_aussi(site):
    propre = reponse_json(f"{site.racine}/profil/texte/_payload.json?b=2")
    autre = reponse_json(f"{site.racine}/profil/autre/_payload.json?b=2")
    faux = Faux([Releve(), Releve((autre, propre))])
    profil = profil_avec(site, "/profil/texte", faux, cliquer="#charger")
    assert profil.api is not None and profil.api.clic == "fait"
    assert [r.adresse for r in profil.api.apres_clic] == [propre.adresse]
    assert profil.api.charges_autres == 1
    assert profil.recommandation == "api" and profil.api_adresse == propre.adresse


# --- la ligne de commande ----------------------------------------------------------------------------------------


def test_cliquer_sans_navigateur_est_refuse_avant_toute_requete(site, capsys):
    assert cli.main(["profiler", f"{site.racine}/spa/clic", "--cliquer", "#charger"]) == cli.USAGE
    assert "--cliquer demande --navigateur" in capsys.readouterr().err and site.requetes == []


# --- un vrai Chrome (sans interface) contre le faux site local ----------------------------------------------------


def chrome() -> MoteurNavigateur:
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(
        ("127.0.0.1", "localhost"), {"headless": True, "interaction_post_page": False, "resoudre_defis": False}
    )
    return MoteurNavigateur(pilote, ("127.0.0.1",), empecher_veille=False)


def profil_reel(site: SiteFactice, chemin: str, **options) -> Profil:
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    nav = chrome()
    moteur.ouvrir()
    nav.ouvrir()
    try:
        return profiler(f"{site.racine}{chemin}", moteur.lire, nav.lire, observateur=nav, **options)
    finally:
        nav.fermer()
        moteur.fermer()


@pytest.mark.integration
def test_reel_les_reponses_json_du_chargement_sont_relevees_et_celles_d_un_autre_hote_comptees(site):
    with SiteFactice() as autre:
        site.api_externe = f"http://localhost:{autre.port}"
        profil = profil_reel(site, "/spa/chargement")
        assert autre.requetes == ["/api/citations?page=1"]  # la page l'a bien appelé : il est compté, pas listé
    api = profil.api
    assert api is not None and [r.adresse for r in api.au_chargement] == [f"{site.racine}/api/citations?page=1"]
    r = api.au_chargement[0]
    assert (r.methode, r.statut, r.type_contenu) == ("GET", 200, "application/json")
    assert r.forme == "objet" and r.elements == 3 and r.liste == "results[*]" and r.cles == ("count", "results", "next")
    assert r.octets == len(json.dumps(site.api_citations(1)).encode()) and r.donnees
    assert api.autres_hotes == 1  # `/api/texte` (text/plain) n'est pas du JSON : ni listé ni compté
    assert profil.recommandation == "api" and profil.api_adresse == r.adresse and profil.api_liste == "results[*]"
    assert "localhost" not in texte(profil) and "/api/texte" not in texte(profil)


@pytest.mark.integration
def test_reel_une_page_sans_appel_json_le_dit(site):
    profil = profil_reel(site, "/spa/rien")
    assert profil.api is not None and profil.api.au_chargement == () and profil.recommandation != "api"
    assert "aucun appel JSON au chargement" in texte(profil)


@pytest.mark.integration
def test_reel_les_donnees_chargees_au_clic_se_trouvent_avec_cliquer(site):
    sans_clic = profil_reel(site, "/spa/clic")
    assert sans_clic.api.au_chargement == () and sans_clic.recommandation != "api"
    assert [r for r in site.requetes if r.startswith("/api/")] == []  # rien n'a été appelé sans le clic
    avec_clic = profil_reel(site, "/spa/clic", cliquer="#charger")
    api = avec_clic.api
    assert api.clic == "fait" and api.au_chargement == ()
    assert [r.adresse for r in api.apres_clic] == [f"{site.racine}/api/citations?page=1"]
    assert avec_clic.recommandation == "api" and avec_clic.api_adresse == api.apres_clic[0].adresse
    assert site.requetes.count("/api/citations?page=1") == 1  # UN seul clic, un seul appel


@pytest.mark.integration
@pytest.mark.parametrize("selecteur", ["#absent", "iframe"])
def test_reel_un_selecteur_sans_element_ou_un_cadre_n_est_pas_clique(site, selecteur):
    profil = profil_reel(site, "/spa/clic", cliquer=selecteur)
    assert profil.api.clic.startswith("non fait") and profil.api.apres_clic == () and profil.recommandation != "api"


@pytest.mark.integration
def test_reel_la_commande_releve_et_recommande_api(site, monkeypatch, capsys):
    monkeypatch.setattr(MoteurNavigateur, "depuis", classmethod(lambda cls, *a, **k: chrome()))
    code = cli.main(["profiler", f"{site.racine}/spa/clic", "--navigateur", "--cliquer", "#charger", "--json"])
    sortie = json.loads(capsys.readouterr().out)
    assert code == 0 and sortie["recommandation"] == "api"
    assert sortie["api_adresse"] == f"{site.racine}/api/citations?page=1" and sortie["api"]["clic"] == "fait"
