"""Le banc à règles cachées du faux site : chaque type de page échoue sous son cran et réussit à son cran.

La vérité (`site_factice.VERITE_CRANS`) : `liste` suffit au cran `rapide` ; `fiche` demande `navigateur` (contenu
écrit par JavaScript) ; `zone` demande `navigateur-identite` (cookie d'un visiteur déjà connu : posé lors d'une session
précédente du site, que seul le profil Chrome persistant d'une identité garde). Le premier test lit en HTTP seulement ;
`test_verite_du_banc` ouvre un vrai Chrome (intégration). Faux site local, aucun réseau hors de la machine.
"""

from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

import pytest
from site_factice import REGLES_RC, STRUCTURES_RC, VERITE_CRANS, SiteFactice

from wisp import DriverWisp
from wisp.blocage import juger
from wisp.navigateur import MoteurNavigateur
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte
from wisp.reglages import Reglages

REGLAGES = Reglages(hotes_autorises=("127.0.0.1",))
CHROME_MAC = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _etat(reponse) -> str:
    return juger(reponse.statut, reponse.entetes, reponse.html, attendu=[".annonce"]).etat


def _adresses(site) -> dict[str, str]:
    return {"fiche": f"{site.racine}/rc/fiche/1", "zone": f"{site.racine}/rc/zone/1"}


def test_la_verite_est_ecrite_pour_les_trois_types():
    assert VERITE_CRANS == {"liste": "rapide", "fiche": "navigateur", "zone": "navigateur-identite"}


def test_verite_du_banc_au_cran_rapide():
    with SiteFactice() as site:
        recette = lire_texte(site.recette_regles_cachees())
        rapide = MoteurRapide(REGLAGES.hotes_autorises, tuple(recette.hotes))
        rapide.ouvrir()
        try:
            liste = rapide.lire(f"{site.racine}/rc/liste?page=1")
            assert liste.statut == 200 and 'class="fiche"' in liste.html and 'class="zone"' in liste.html
            assert juger(liste.statut, liste.entetes, liste.html, attendu=[".lien"]).etat == "ok"
            assert _etat(rapide.lire(_adresses(site)["fiche"])) == "vide"  # coquille : le contenu vient du JS
            zone = rapide.lire(_adresses(site)["zone"])
            assert zone.statut == 403 and _etat(zone) == "bloque"
        finally:
            rapide.fermer()


def test_un_visiteur_d_une_session_precedente_est_connu():
    with SiteFactice() as site:

        def demander(cookie=None):
            requete = urllib.request.Request(f"{site.racine}/rc/zone/1")
            if cookie:
                requete.add_header("Cookie", cookie)
            try:
                with urllib.request.urlopen(requete, timeout=5) as r:  # noqa: S310 — faux site local
                    return r.status, r.headers.get("Set-Cookie")
            except HTTPError as erreur:
                return erreur.code, erreur.headers.get("Set-Cookie")

        statut, pose = demander()
        assert statut == 403 and pose.startswith("rcv=0") and "Max-Age" in pose
        assert demander("rcv=0")[0] == 403  # même session : pas encore un visiteur connu
        site.nouvelle_session()
        assert demander("rcv=0")[0] == 200
        assert demander("rcv=1")[0] == 403 and demander("rcv=x")[0] == 403


@pytest.mark.parametrize(
    ("regles", "chemin", "entete"), [("standard", "zone", "cf-ray"), ("lourde", "fiche", "x-datadome")]
)
def test_le_refus_d_un_visiteur_inconnu_porte_le_signe_de_la_famille(regles, chemin, entete):
    """Le 403 d'un type `navigateur-identite` est signé par le fournisseur de sa famille (`cf-ray` en `standard`,
    `x-datadome` en `lourde`) : un 403 muet ne monterait plus (plafond 6), et le moteur `auto` n'atteindrait jamais
    le cran de l'identité."""
    with SiteFactice(rc_regles=regles) as site:
        requete = urllib.request.Request(f"{site.racine}/rc/{chemin}/1")
        with pytest.raises(HTTPError) as erreur:
            urllib.request.urlopen(requete, timeout=5)  # noqa: S310 — faux site local
        assert erreur.value.code == 403 and erreur.value.headers.get(entete)


def _chrome_installe() -> bool:
    if sys.platform == "darwin":
        return CHROME_MAC.exists()
    return any(shutil.which(nom) for nom in ("google-chrome", "google-chrome-stable", "chrome"))


@pytest.mark.integration
@pytest.mark.skipif(DriverWisp.manque() is not None, reason="patchright non installé")
@pytest.mark.skipif(not _chrome_installe(), reason="Google Chrome non installé (identité native)")
def test_verite_du_banc(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    with SiteFactice() as site:
        recette = lire_texte(site.recette_regles_cachees())
        adresses = _adresses(site)

        def lire(adresse, identite=None):
            moteur = MoteurNavigateur.depuis(recette, REGLAGES, empecher_veille=False, identite=identite)
            moteur.ouvrir()
            try:
                return moteur.lire(adresse)
            finally:
                moteur.fermer()

        assert _etat(lire(adresses["fiche"])) == "ok"  # le navigateur exécute le JavaScript
        assert _etat(lire(adresses["zone"])) == "bloque"  # un navigateur neuf n'est pas un visiteur connu
        assert _etat(lire(adresses["zone"], identite="banc-rc")) == "bloque"  # première visite de l'identité
        site.nouvelle_session()
        assert _etat(lire(adresses["zone"], identite="banc-rc")) == "ok"  # son profil garde le cookie d'avant
        assert _etat(lire(adresses["zone"])) == "bloque"  # un navigateur sans identité : jamais


# ── Trois structures × trois jeux de règles ────────────────────────────────────────────────────

TYPES_PAR_STRUCTURE = {
    "paginee": {"liste", "fiche", "zone"},
    "plate": {"liste", "fiche", "zone"},
    "catalogue": {"liste", "categorie", "fiche", "zone"},
    "suivie": {"liste", "fiche", "zone"},
}


def _adresse_de(site, type_page: str) -> str:
    return {
        "liste": f"{site.racine}/rc/liste?page=1",
        "categorie": f"{site.racine}/rc/cat/1",
        "fiche": f"{site.racine}/rc/fiche/1",
        "zone": f"{site.racine}/rc/zone/1",
    }[type_page]


@pytest.mark.parametrize("regles", sorted(REGLES_RC))
@pytest.mark.parametrize("structure", STRUCTURES_RC)
def test_chaque_type_de_chaque_combinaison_reussit_au_cran_rapide_seulement_si_sa_regle_le_dit(structure, regles):
    """Lu en HTTP seulement : `rapide` réussit exactement les types dont la règle est `rapide` ; un type qui demande
    `navigateur` rend une coquille (`vide`), un type qui demande `navigateur-identite` rend 403 à un visiteur neuf."""
    with SiteFactice(rc_structure=structure, rc_regles=regles) as site:
        recette = lire_texte(site.recette_regles_cachees())
        rapide = MoteurRapide(REGLAGES.hotes_autorises, tuple(recette.hotes))
        rapide.ouvrir()
        try:
            assert set(site.verite_crans) == TYPES_PAR_STRUCTURE[structure]
            for type_page, cran in site.verite_crans.items():
                requis = ".lien" if type_page in ("liste", "categorie") else ".annonce"
                reponse = rapide.lire(_adresse_de(site, type_page))
                etat = juger(reponse.statut, reponse.entetes, reponse.html, attendu=[requis]).etat
                attendu = {"rapide": "ok", "navigateur": "vide", "navigateur-identite": "bloque"}[cran]
                assert etat == attendu, (structure, regles, type_page, cran, etat)
        finally:
            rapide.fermer()


@pytest.mark.parametrize("structure", STRUCTURES_RC)
def test_la_recette_de_chaque_structure_se_lit_et_decrit_ses_types(structure):
    with SiteFactice(rc_structure=structure) as site:
        recette = lire_texte(site.recette_regles_cachees())
        assert set(recette.pages) == TYPES_PAR_STRUCTURE[structure]


def test_les_regles_et_structures_inconnues_sont_refusees():
    with pytest.raises(ValueError):
        SiteFactice(rc_structure="ronde")
    with pytest.raises(ValueError):
        SiteFactice(rc_regles="secrete")
