"""GOAT (17/12/2026) : un bandeau de page (`props.cmsBanners[*]`) et une constante de configuration
(`runtimeConfig.MAX_BID_AMOUNT`) ne donnent plus une ligne de sneakers.

Mesuré sur la page réelle `https://www.goat.com/fr-fr` gardée le 17/12 (structure inventée ici, aucun réseau) :
le prix de la fiche venait de `runtimeConfig.MAX_BID_AMOUNT` (29 023, une constante de configuration en
centimes) ; depuis le 16/12 (`_NEGATIFS_PRIX` : `max`), la clé n'est plus candidate au concept `prix` (jetons
`max`, `bid`, `amount`). M4 garde la liste des bandeaux (`title` → `titre`, `buttonLink` → `lien`), sans prix :
le prix 0 % rejette la méthode (« champ trop vide »), l'essai s'arrête à 67 % et n'écrit aucune recette.

Ce qui reste ouvert : pour une demande sans prix (« titre et lien »), le bandeau est encore accepté à 100 %
(1 ligne « Livraison avant les fêtes ») — décision à prendre, hors de ce fichier."""

from __future__ import annotations

from dataclasses import replace

from wisp import lexique, plan
from wisp.plan import (
    _juger,
    _lignes_json,
    _meilleure_liste,
    _rempli_dans,
    cause_non_lu_json,
    charger_seuils,
    chemin_json,
)
from wisp.qualite import SpecChamp, completude_par_champ

TITRE = SpecChamp("titre", "texte", True)
PRIX = SpecChamp("prix", "nombre", True)
LIEN = SpecChamp("lien", "lien", True)

BANDEAUX = [
    {
        "id": 1797519065,
        "type": "CtaBannerSection",
        "buttonLabel": "Shop Now",
        "buttonLink": "https://www.goat.com/collections/instant",
        "title": "Holiday Shipping",
        "subtitle": "Order ‘Instant’ by 11 AM local time on Dec 18.",
    },
    {
        "id": 1797519066,
        "type": "CtaBannerSection",
        "buttonLabel": "Shop Now",
        "buttonLink": "https://www.goat.com/collections/instant",
        "title": "Holiday Shipping ",
        "subtitle": "Order ‘Instant’ Express by 11 AM local time on Dec 18.",
    },
    {
        "id": 1797519067,
        "type": "CtaBannerSection",
        "buttonLabel": "Parcourir le site",
        "buttonLink": "https://www.goat.com/collections/instant",
        "title": "Livraison avant les fêtes ",
        "subtitle": "Commandez « Instant » Express avant le 18 décembre à 11 h.",
    },
]
CONFIGURATION = {"APP_VERSION": "1.2.3", "MAX_BID_AMOUNT": 29023, "PORT": 3000, "RELEASE_ENV": "production"}


def _bloc() -> dict:
    """Le bloc `next_data` de la page : les bandeaux, puis les sections de contenu (`discoverTabFeed`)."""
    sections = [{"id": i, "title": f"Section {i}"} for i in range(49)]
    return {
        "props": {"cmsBanners": BANDEAUX, "pageProps": {"discoverTabFeed": {"sections": sections}}},
        "runtimeConfig": dict(CONFIGURATION),
    }


def test_le_prix_ne_se_lit_plus_dans_la_constante_de_configuration(monkeypatch) -> None:
    assert chemin_json(PRIX, CONFIGURATION) is None
    assert cause_non_lu_json(PRIX, [CONFIGURATION]) == (
        "aucune clé du concept dans le JSON (« price », « prix », « preis »…) : rien n'est deviné"
    )
    # La cause : `max` dans les jetons qui écartent le prix (`_NEGATIFS_PRIX`, 16/12). Sans lui, la constante
    # de configuration était lue comme le prix (29 023) — c'est la ligne du 16/12.
    concept = lexique.CONCEPTS["prix"]
    assert "max" in concept.contre
    monkeypatch.setitem(plan.CONCEPTS, "prix", replace(concept, contre=tuple(c for c in concept.contre if c != "max")))
    assert chemin_json(PRIX, CONFIGURATION) == ("MAX_BID_AMOUNT", False)


def test_le_bandeau_est_lu_sans_prix_et_le_controle_rejette_la_methode() -> None:
    sd = _bloc()
    champs = [TITRE, PRIX, LIEN]
    liste = _meilleure_liste(sd, champs)
    # La liste des bandeaux (3) l'emporte sur les 49 sections de contenu : `title` et `buttonLink` sur les trois
    # éléments, contre un seul champ (`title`) pour les sections ; la vraie liste de sneakers n'est pas dans le bloc.
    assert [e["id"] for e in liste] == [1797519065, 1797519066, 1797519067]
    lignes = _lignes_json(liste, champs, "https://www.goat.com/fr-fr", 20)
    assert [ligne["titre"] for ligne in lignes] == [
        "Holiday Shipping",
        "Holiday Shipping ",
        "Livraison avant les fêtes ",
    ]
    assert [ligne["prix"] for ligne in lignes] == [None, None, None]
    assert [ligne["lien"] for ligne in lignes] == ["https://www.goat.com/collections/instant"] * 3
    assert completude_par_champ(lignes, champs) == {"titre": 1.0, "prix": 0.0, "lien": 1.0}
    globale, par_champ, rejet = _juger(lignes, champs, charger_seuils())
    assert globale == 2 / 3 and par_champ == {"titre": 1.0, "prix": 0.0, "lien": 1.0}
    assert rejet == "prix 0% : champ trop vide"  # sous `obligatoire_rejet` (50 %) : la méthode est rejetée
    # L'objet `runtimeConfig` de la fiche ne porte plus de prix : aucun objet lu par les fiches n'en donne.
    assert _rempli_dans(sd["runtimeConfig"], PRIX) is None


def test_le_bandeau_reste_lu_pour_une_demande_sans_prix() -> None:
    # Mesuré le 17/12 (`wisp "titre et lien de chaque sneaker" … --essai --rejouer-pages`) : sans le prix dans la
    # demande, le bandeau passe à 100 % et une ligne « Livraison avant les fêtes » est acceptée. Point restant :
    # une liste de bannières de page n'est pas une liste de données ; décision à prendre (aucun seuil ne bouge ici).
    champs = [TITRE, LIEN]
    lignes = _lignes_json(_meilleure_liste(_bloc(), champs), champs, "https://www.goat.com/fr-fr", 20)
    globale, par_champ, rejet = _juger(lignes, champs, charger_seuils())
    assert (globale, par_champ, rejet) == (1.0, {"titre": 1.0, "lien": 1.0}, None)
