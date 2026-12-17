"""La fabrique écrit `attendre` quand la page servie en HTTP ne porte pas les éléments que la page rendue par Chrome
porte, et que l'essai de la fabrique (`lire_charge`, `{attendre: …}`) les retrouve : la page se remplit après un
délai. Jamais deviné : sans preuve, sans `rendu_charge`, ou quand le sélecteur ne vient pas, rien n'est écrit et
l'avertissement le dit."""

from __future__ import annotations

from collections.abc import Callable

from wisp.demande import comprendre
from wisp.fabrique import Fabrication, fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.recettes import lire_texte

ADRESSE = "https://exemple.com/liste"


def page(n: int) -> str:
    """Une page de n citations (le HTML rendu par Chrome) ; n = 0 : la coquille, sans citation."""
    blocs = "".join(
        f'<div class="quote"><span class="text">Citation numéro {i}</span>'
        f'<small class="author">Auteur {i}</small></div>'
        for i in range(1, n + 1)
    )
    return f"<html><head><title>Liste</title></head><body><div id='liste'>{blocs}</div></body></html>"


def fabriquer_m7(
    servie: str, rendue: str, essai: Callable[[dict], Reponse] | None = None
) -> tuple[Fabrication, list[dict]]:
    demande = comprendre("texte et auteur de chaque citation")
    appels: list[dict] = []

    def rendu_charge(adresse: str, chargement: dict) -> Reponse:
        appels.append(chargement)
        assert essai is not None
        return essai(chargement)

    fab = fabriquer(
        Etape(1, Methode.M7, "page rendue", adresse=ADRESSE),
        demande.champs,
        adresse=ADRESSE,
        nom="citations",
        collection=demande.collection,
        autorisation="test",
        lire=lambda adresse: Reponse(200, adresse, servie, 1.0),
        rendu=lambda adresse: Reponse(200, adresse, rendue, 1.0),
        rendu_charge=rendu_charge if essai is not None else None,
    )
    return fab, appels


def test_la_page_qui_se_remplit_apres_un_delai_ecrit_attendre():
    fab, appels = fabriquer_m7(page(0), page(4), lambda chargement: Reponse(200, ADRESSE, page(4), 1.0))
    page_lue = fab.recette.pages["liste"]
    assert page_lue.attendre == "div.quote" and page_lue.requis == "div.quote"
    assert appels[-1] == {"attendre": "div.quote"}  # la dernière lecture : l'essai de `attendre`
    assert "attendre: div.quote" in fab.texte
    assert any("attendre écrit" in a and "div.quote" in a for a in fab.avertissements)
    assert fab.completude >= 0.9


def test_la_page_servie_qui_porte_deja_les_elements_n_attend_pas():
    fab, appels = fabriquer_m7(page(4), page(4), lambda chargement: Reponse(200, ADRESSE, page(4), 1.0))
    assert fab.recette.pages["liste"].attendre is None
    assert not any("attendre" in a for a in appels) and "attendre" not in fab.texte


def test_un_selecteur_qui_ne_vient_pas_n_est_pas_ecrit():
    fab, appels = fabriquer_m7(page(0), page(4), lambda chargement: Reponse(200, ADRESSE, page(0), 1.0))
    assert fab.recette.pages["liste"].attendre is None
    assert appels[-1] == {"attendre": "div.quote"}
    assert any("le sélecteur ne vient pas" in a for a in fab.avertissements)


def test_sans_essai_du_navigateur_rien_n_est_prouve_ni_ecrit():
    """Sans `rendu_charge` (le banc), la fabrique ne peut pas essayer : rien n'est écrit."""
    fab, _ = fabriquer_m7(page(0), page(4), None)
    assert fab.recette.pages["liste"].attendre is None
    assert not any("attendre" in a for a in fab.avertissements)


def test_un_essai_qui_echoue_est_dit_sans_attendre():
    def essai(chargement):
        raise RuntimeError("page fermée")

    fab, appels = fabriquer_m7(page(0), page(4), essai)
    assert fab.recette.pages["liste"].attendre is None
    assert appels[-1] == {"attendre": "div.quote"}
    assert any("attendre par « div.quote » non essayé" in a and "page fermée" in a for a in fab.avertissements)


def test_la_page_servie_illisible_n_est_pas_une_preuve():
    def lire(adresse):
        raise PermissionError("robots.txt interdit https://exemple.com/liste")

    demande = comprendre("texte et auteur de chaque citation")
    fab = fabriquer(
        Etape(1, Methode.M7, "page rendue", adresse=ADRESSE),
        demande.champs,
        adresse=ADRESSE,
        nom="citations",
        collection=demande.collection,
        autorisation="test",
        lire=lire,
        rendu=lambda adresse: Reponse(200, adresse, page(4), 1.0),
        rendu_charge=lambda adresse, chargement: Reponse(200, adresse, page(4), 1.0),
    )
    assert fab.recette.pages["liste"].attendre is None
    assert any("attendre non prouvé" in a for a in fab.avertissements)


def test_une_page_seule_attend_le_selecteur_de_son_champ():
    """Une page à un seul élément (`/retard`) : le repérage HTML lit le champ `span` de l'élément ; l'attendre est
    ce sélecteur."""
    servie = (
        "<html><head><title>Liste tardive</title></head><body><h1>Liste tardive</h1><ul id='liste'></ul></body></html>"
    )
    rendue = (
        "<html><head><title>Liste tardive</title></head><body><h1>Liste tardive</h1><ul id='liste'>"
        '<li class="el"><span class="text">Élément 1</span></li></ul></body></html>'
    )
    demande = comprendre("texte de chaque élément")
    appels: list[dict] = []

    def rendu_charge(adresse: str, chargement: dict) -> Reponse:
        appels.append(chargement)
        return Reponse(200, adresse, rendue, 1.0)

    fab = fabriquer(
        Etape(1, Methode.M7, "page rendue", adresse=ADRESSE),
        demande.champs,
        adresse=ADRESSE,
        nom="elements",
        collection=demande.collection,
        autorisation="test",
        lire=lambda adresse: Reponse(200, adresse, servie, 1.0),
        rendu=lambda adresse: Reponse(200, adresse, rendue, 1.0),
        rendu_charge=rendu_charge,
    )
    attendre = fab.recette.pages["liste"].attendre
    assert attendre is not None and "span" in attendre and appels == [{"attendre": attendre}]
    assert fab.completude >= 0.9
    assert lire_texte(fab.texte, "x").pages["liste"].attendre == attendre
    assert any("attendre écrit" in a for a in fab.avertissements)
