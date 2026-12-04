"""La fabrique d'une page rendue (M7) écrit le `chargement` quand le défilement ou le bouton « voir plus » apporte des
éléments nouveaux (vérifié sur la page rendue, jamais deviné) ; sans preuve, la limite est dite (sans navigateur)."""

from __future__ import annotations

import pytest

from wisp.demande import comprendre
from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode

ADRESSE = "https://exemple.com/liste"


def page(n: int, bouton: str = "") -> str:
    blocs = "".join(
        f'<div class="quote"><span class="text">Citation numéro {i}</span>'
        f'<small class="author">Auteur {i}</small></div>'
        for i in range(1, n + 1)
    )
    return f"<html><head><title>Liste</title></head><body><div id='liste'>{blocs}</div>{bouton}</body></html>"


BOUTON = '<button id="plus" class="btn plus">Load More</button>'


def rendu_de(html: str):
    return lambda adresse: Reponse(200, adresse, html, 1.0)


def fabriquer_m7(html: str, charge=None):
    demande = comprendre("texte et auteur de chaque citation")
    appels: list[dict] = []

    def rendu_charge(adresse: str, chargement: dict) -> Reponse:
        appels.append(chargement)
        return Reponse(200, adresse, charge(chargement), 1.0)

    fab = fabriquer(
        Etape(1, Methode.M7, "page rendue", adresse=ADRESSE),
        demande.champs,
        adresse=ADRESSE,
        nom="citations",
        collection=demande.collection,
        autorisation="test",
        lire=rendu_de(html),
        rendu=rendu_de(html),
        rendu_charge=rendu_charge if charge is not None else None,
    )
    return fab, appels


def test_un_bouton_voir_plus_qui_apporte_des_elements_est_ecrit():
    def charge(chargement):
        return page(20, BOUTON) if chargement.get("cliquer") == "button#plus" else page(10, BOUTON)

    fab, appels = fabriquer_m7(page(10, BOUTON), charge)
    regle = fab.recette.pages["liste"].chargement
    assert regle is not None and regle.cliquer == "button#plus" and regle.defiler is None
    assert appels == [{"cliquer": "button#plus", "element": "div.quote", "lots_max": 3}]
    assert "cliquer: button#plus" in fab.texte
    assert any("chargement" in a and "bouton" in a for a in fab.avertissements)
    assert not any("ne clique pas" in a for a in fab.avertissements)


def test_un_defilement_infini_qui_apporte_des_elements_est_ecrit():
    def charge(chargement):
        return page(30) if chargement.get("defiler") else page(10)

    fab, appels = fabriquer_m7(page(10), charge)
    regle = fab.recette.pages["liste"].chargement
    assert regle is not None and regle.defiler is True and regle.cliquer is None
    assert appels == [{"defiler": True, "element": "div.quote", "lots_max": 3}]


def test_la_recette_ecrite_relit_la_page_chargee():
    fab, _ = fabriquer_m7(page(10), lambda chargement: page(30))
    assert fab.completude >= 0.9
    assert any(len(corps) > len(page(10)) for _, _, corps in fab.modeles)  # le modèle relu est la page chargée


def test_un_defilement_sans_element_nouveau_n_est_pas_ecrit():
    fab, appels = fabriquer_m7(page(10), lambda chargement: page(10))
    assert fab.recette.pages["liste"].chargement is None
    assert appels == [{"defiler": True, "element": "div.quote", "lots_max": 3}]
    assert any("aucun élément de plus" in a for a in fab.avertissements)


def test_le_bouton_sans_effet_puis_le_defilement_sont_essayes_dans_l_ordre():
    def charge(chargement):
        return page(25, BOUTON) if chargement.get("defiler") else page(10, BOUTON)

    fab, appels = fabriquer_m7(page(10, BOUTON), charge)
    assert [list(a)[0] for a in appels] == ["cliquer", "defiler"]
    assert fab.recette.pages["liste"].chargement.defiler is True


def test_sans_navigateur_charge_la_limite_est_dite_comme_avant():
    fab, _ = fabriquer_m7(page(10, BOUTON))
    assert fab.recette.pages["liste"].chargement is None
    assert any("ne clique pas" in a for a in fab.avertissements)


@pytest.mark.parametrize("n", [10])
def test_une_page_avec_lien_page_suivante_n_essaie_pas_de_chargement(n):
    html = page(n, '<a rel="next" href="/liste?page=2">Next</a>')
    fab, appels = fabriquer_m7(html, lambda chargement: page(30))
    assert appels == [] and fab.recette.pages["liste"].chargement is None
