"""Le sélecteur du bouton « voir plus » : le `data-testid` du site passe avant ses classes.

Mesuré le 17/12/2026 sur la page gardée de Viagogo (page d'événements, hors dépôt
`ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/pages/003-essai-M7-www.viagogo.fr.html`) : `bouton_de_chargement`
rendait un sélecteur de sept jetons de classe hachés (`button.bway-bedJrB.bway-llolYE…`, 1 élément) alors que le bouton
porte `data-testid="restGrid-see-more"` (1 élément aussi) : la recette écrite (`cliquer`) aurait gardé sept jetons
hachés. Après : `button[data-testid="restGrid-see-more"]` ; sur les 2 094 pages HTML gardées du cache, un seul bouton
« voir plus » est trouvé (celui de Viagogo). Aucun réseau.
"""

from __future__ import annotations

from parsel import Selector

from wisp.bouton import bouton_de_chargement


def selecteur(html: str):
    trouve = bouton_de_chargement(Selector(text=html).root)
    return trouve[0] if trouve else None


def test_le_data_testid_passe_avant_les_classes_hachees():
    html = (
        "<button class='bway-bedJrB bway-llolYE bway-fryQMh bway-iAnmRS' "
        "data-testid='restGrid-see-more'>Afficher plus</button>"
    )
    assert selecteur(html) == 'button[data-testid="restGrid-see-more"]'
    assert len(Selector(text=html).css('button[data-testid="restGrid-see-more"]')) == 1


def test_l_identifiant_reste_avant_le_data_testid():
    assert selecteur("<button id=m data-testid='plus'>Voir plus</button>") == "button#m"


def test_un_data_testid_qui_n_est_pas_un_nom_sur_laisse_les_classes():
    html = "<button class='bway-bedJrB plus' data-testid='a b'>Voir plus</button>"
    assert selecteur(html) == "button.bway-bedJrB.plus"


def test_un_bouton_avec_seul_data_testid_est_rendu():
    assert selecteur("<button data-testid='load-more'>Load more</button>") == 'button[data-testid="load-more"]'
