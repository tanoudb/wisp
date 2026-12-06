"""Essais réels du 06/12, partie 1.4 : une méthode rejetée dit l'étape qui a échoué, jamais seulement
« aucun enregistrement lu ». Sans réseau : l'accès est un faux qui sert des pages écrites ici."""

from __future__ import annotations

import json

import pytest

from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, essayer
from wisp.qualite import SpecChamp

CHAMPS = [SpecChamp("titre"), SpecChamp("prix", "nombre"), SpecChamp("lien", "lien")]
ADRESSE = "http://exemple.test/liste"


def acces_de(pages: dict[str, tuple[int, str]], **en_plus) -> Acces:
    def lire(adresse: str) -> Reponse:
        statut, corps = pages.get(adresse, (404, "introuvable"))
        return Reponse(statut, adresse, corps, 1.0)

    return Acces(http=lire, **en_plus)


def motif_de(methode: Methode, pages, **etape) -> str:
    plan = [Etape(1, methode, "test", adresse=ADRESSE, **etape)]
    essai = essayer(plan, CHAMPS, acces_de(pages))
    (resultat,) = essai.resultats
    # Rejetée, ou gardée faute de mieux (« meilleure sans atteindre le seuil ») : le motif dit l'étape.
    assert resultat.statut in ("rejetée", "retenue"), (resultat.statut, resultat.motif)
    return resultat.motif


def cartes(n, lien=True, classe="annonce"):
    return "".join(
        f'<article class="{classe}"><h2 class="titre">Maison {i}</h2><span class="prix">{100 + i} 000 €</span>'
        + (f'<a href="/fiche/{i}">voir</a>' if lien else "")
        + "</article>"
        for i in range(n)
    )


def page(corps: str) -> tuple[int, str]:
    return 200, f"<html><head><title>t</title></head><body><main>{corps}</main></body></html>"


def test_aucune_methode_ne_rend_plus_le_motif_nu():
    for methode, pages in [
        (Methode.M9, {ADRESSE: page("<p>Rien à voir ici</p>")}),
        (Methode.M6, {ADRESSE: page("<p>Rien à voir ici</p>")}),
        (Methode.M1, {ADRESSE: (200, "{}")}),
    ]:
        assert motif_de(methode, pages) != "aucun enregistrement lu"


def test_m9_sans_liste_reperee_le_dit():
    motif = motif_de(Methode.M9, {ADRESSE: page("<p>Une seule phrase, aucune liste.</p>")})
    assert motif.startswith("M9 : aucune liste repérée") and "bloc répété" in motif


def test_m9_sans_lien_de_fiche_dit_le_nombre_de_blocs():
    motif = motif_de(Methode.M9, {ADRESSE: page(cartes(6, lien=False))})
    assert motif.startswith("M9 : aucun lien de fiche") and "6 blocs" in motif


def test_m9_page_de_depart_illisible_dit_le_statut():
    motif = motif_de(Methode.M9, {ADRESSE: (403, "<html>Accès refusé</html>")})
    assert "page de départ illisible" in motif and "403" in motif


def test_m9_fiches_illisibles_disent_les_statuts():
    pages = {ADRESSE: page(cartes(6))}  # les fiches répondent 404 (absentes du faux site)
    motif = motif_de(Methode.M9, pages)
    assert "aucune fiche lisible" in motif and "404" in motif


def test_m9_liens_vers_un_autre_hote():
    corps = "".join(
        f'<article class="annonce"><h2>Maison {i}</h2><span>{i} €</span><a href="http://autre.test/f/{i}">v</a></article>'
        for i in range(6)
    )
    motif = motif_de(Methode.M9, {ADRESSE: page(corps)})
    assert "autre hôte" in motif or "même hôte" in motif


def test_m6_sans_bloc_repete_dit_la_raison_du_reperage():
    motif = motif_de(Methode.M6, {ADRESSE: (200, "<html><body></body></html>")})
    assert "M6 : aucune liste repérée" in motif


def test_m6_page_illisible_dit_le_statut_et_la_taille():
    motif = motif_de(Methode.M6, {ADRESSE: (403, "<html>non</html>")})
    assert "403" in motif and "illisible" in motif


def test_api_reponse_non_json_dit_le_type():
    motif = motif_de(Methode.M1, {ADRESSE: (200, "<html>pas du json</html>")})
    assert motif.startswith("M1 :") and "JSON" in motif


def test_api_statut_refuse():
    motif = motif_de(Methode.M1, {ADRESSE: (401, "{}")})
    assert "401" in motif


def test_api_sans_liste_dans_le_json():
    motif = motif_de(Methode.M1, {ADRESSE: (200, json.dumps({"total": 3}))})
    assert "aucune liste" in motif


def test_api_dont_les_elements_n_ont_aucun_champ_demande():
    motif = motif_de(Methode.M1, {ADRESSE: (200, json.dumps([{"foo": 1}, {"foo": 2}]))})
    assert "2 éléments" in motif and "champ" in motif


def test_m4_bloc_absent_de_la_page():
    motif = motif_de(Methode.M4, {ADRESSE: page("<p>pas de json embarqué</p>")}, bloc="next_data")
    assert motif.startswith("M4 :") and "next_data" in motif and "absent" in motif


def test_m5_sitemap_vide():
    motif = motif_de(Methode.M5, {ADRESSE: (200, "<urlset></urlset>")})
    assert motif.startswith("M5 : sitemap") and "aucune adresse" in motif


def test_m5_sitemap_introuvable_dit_le_statut():
    motif = motif_de(Methode.M5, {ADRESSE: (404, "non")})
    assert "404" in motif


@pytest.mark.parametrize("methode", [Methode.M6, Methode.M9])
def test_un_motif_reste_une_ligne(methode):
    motif = motif_de(methode, {ADRESSE: page("<p>x</p>")})
    assert "\n" not in motif and len(motif) < 700
