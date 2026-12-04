"""M7 : la page est écrite par JavaScript. La recette fabriquée utilise le moteur navigateur ; un vrai Chrome la
récolte contre un faux site local dont le HTML servi est une coquille vide, et sa sortie est celle de la recette
écrite à la main.

Le « navigateur » de l'essai et de la fabrique est celui du banc (la page rendue est écrite dans le cas) ; la
récolte, elle, est faite par le vrai moteur. Aucun réseau hors de la machine."""

from __future__ import annotations

import pytest
from banc_methodes import CHAMPS, Reseau, Serveur
from banc_recettes import cas_rendus, recette_de_reference, recolter

from wisp import DriverWisp
from wisp.fabrique import fabriquer
from wisp.plan import dresser_plan, essayer
from wisp.profil import profiler
from wisp.recettes import lire_texte
from wisp.robots_lecteur import LecteurRobots

NOMS = tuple(c.nom for c in CHAMPS)


def fabriquer_le_cas(fabrique, dossier):
    with Serveur(fabrique) as serveur:
        reseau = Reseau(serveur)
        try:
            adresse = f"{serveur.racine}{serveur.cas.depart}"
            profil = profiler(
                adresse,
                reseau.http,
                reseau.rendu,
                observateur=reseau.observateur(),
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
                champs=NOMS,
            )
            plan = dresser_plan(profil, NOMS)
            essai = essayer(plan, list(CHAMPS), reseau.acces())
            etape = next(e for e in plan if e.methode == essai.retenue)
            fabrication = fabriquer(
                etape,
                list(CHAMPS),
                adresse=adresse,
                nom="fabriquee",
                collection="annonces",
                autorisation="banc local",
                lire=reseau.http,
                rendu=reseau.rendu,
            )
            (dossier / "fabriquee.yaml").write_text(fabrication.texte, encoding="utf-8")
            (dossier / "reference.yaml").write_text(recette_de_reference(serveur.cas, serveur.racine), encoding="utf-8")
            return essai, fabrication, serveur, dossier
        finally:
            reseau.fermer()


def test_la_recette_de_page_rendue_utilise_le_moteur_navigateur(tmp_path):
    fabrique = next(f for f in cas_rendus() if f("http://127.0.0.1:1").nom == "html_js_3p")
    essai, fabrication, _, _ = fabriquer_le_cas(fabrique, tmp_path)
    assert essai.retenue == "M7" and fabrication.methode == "M7"
    recette = lire_texte(fabrication.texte, "x")
    assert recette.moteur == "navigateur"
    assert recette.pages["liste"].requis == "article.annonce"
    assert {s.vers for s in recette.pages["liste"].suivre} == {"liste"}
    assert fabrication.completude >= 0.9


def test_une_page_rendue_sans_page_suivante_dit_la_limite_du_defilement(tmp_path):
    fabrique = next(f for f in cas_rendus() if f("http://127.0.0.1:1").nom == "html_js_1p")
    _, fabrication, _, _ = fabriquer_le_cas(fabrique, tmp_path)
    assert any("défilement infini" in a and "limite" in a for a in fabrication.avertissements), (
        fabrication.avertissements
    )


@pytest.mark.integration
@pytest.mark.parametrize("nom", ["html_js_1p", "html_js_3p"])
def test_un_vrai_chrome_recolte_la_recette_fabriquee_comme_la_recette_humaine(tmp_path, nom):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    fabrique = next(f for f in cas_rendus() if f("http://127.0.0.1:1").nom == nom)
    with Serveur(fabrique) as serveur:
        reseau = Reseau(serveur)
        try:
            adresse = f"{serveur.racine}{serveur.cas.depart}"
            profil = profiler(
                adresse,
                reseau.http,
                reseau.rendu,
                observateur=reseau.observateur(),
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
                champs=NOMS,
            )
            plan = dresser_plan(profil, NOMS)
            essai = essayer(plan, list(CHAMPS), reseau.acces())
            etape = next(e for e in plan if e.methode == essai.retenue)
            fabrication = fabriquer(
                etape,
                list(CHAMPS),
                adresse=adresse,
                nom="fabriquee",
                collection="annonces",
                autorisation="banc local",
                lire=reseau.http,
                rendu=reseau.rendu,
            )
            (tmp_path / "fabriquee.yaml").write_text(fabrication.texte, encoding="utf-8")
            (tmp_path / "reference.yaml").write_text(
                recette_de_reference(serveur.cas, serveur.racine), encoding="utf-8"
            )
            fabriquee = recolter(tmp_path / "fabriquee.yaml", tmp_path / "sortie-fabriquee")
            reference = recolter(tmp_path / "reference.yaml", tmp_path / "sortie-reference")
        finally:
            reseau.fermer()
    assert fabriquee and fabriquee == reference
    assert len(fabriquee) == (12 if nom == "html_js_1p" else 18)
