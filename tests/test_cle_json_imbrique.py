"""Champs imbriqués d'une API, lus sans recette (16/12/2026) : l'événement d'une billetterie (Live Nation, même API
que Ticketmaster et la Fnac) porte `venue` (un objet : `venue.name` pour le lieu, `venue.city` pour la ville) et
`tickets` (une liste d'objets : `tickets[0].priceFrom` pour le prix, le `priceTo` écarté par le lexique). Un titre
n'est pas deviné dans un objet `name` (`localizations[0].name`, `venue.name` : `name` désigne le `nom`), ni une date
dans `timeZoneInfoId`, ni un prix dans deux listes : la valeur reste vide et la raison est dite.

Structure inventée d'après la réponse réelle de `https://www.livenation.fr/__api/search/events` gardée le 16/12/2026
(aucun réseau ici)."""

from __future__ import annotations

from wisp.demande import comprendre
from wisp.plan import _cle_json, _lignes_json, _meilleure_liste, chemin_json
from wisp.qualite import SpecChamp, completude_par_champ

TITRE = SpecChamp("titre", "texte", True)
DATE = SpecChamp("date", "texte", True)
LIEU = SpecChamp("lieu", "texte", True)
VILLE = SpecChamp("ville", "texte", True)
PRIX = SpecChamp("prix", "nombre", True)

EVENEMENT = {
    "id": "1669136",
    "announceDateUtc": "2026-05-27T14:47:18Z",
    "eventDate": "2026-12-17T00:00:00Z",
    "eventDateUtc": "2026-12-17T22:59:00Z",
    "eventDateTo": "2026-12-17T00:00:00Z",
    "eventDateToUtc": "2026-12-17T22:59:00Z",
    "eventSortDateUtc": "2026-12-17T22:59:00Z",
    "name": "Nono la Grinta",
    "localizations": [{"cultureName": "fr-FR", "name": "Nono la Grinta", "url": "/event/nono-la-grinta"}],
    "venue": {"name": "La Lune des Pirates", "city": "Amiens", "address": "5/1 passage Belu, 80000 Amiens"},
    "tickets": [{"priceFrom": 0, "priceTo": 45, "ticketStatus": 1}],
}


def _reponse() -> dict:
    """La réponse de l'API : les villes des agrégations, puis les événements (`documents`)."""
    villes = [{"country": "France", "city": "Amiens", "countryId": 74, "cityId": 28760, "autre": i} for i in range(4)]
    documents = [{**EVENEMENT, "id": f"166913{i}"} for i in range(3)]
    return {"aggregations": {"countryCities": villes}, "documents": documents}


# ── Le lieu et la ville dans l'objet `venue` ───────────────────────────────────────────────────────────────────


def test_le_lieu_se_lit_dans_venue_name() -> None:
    assert chemin_json(LIEU, EVENEMENT) == ("venue.name", False)
    assert chemin_json(LIEU, {"venue": {"name": "Arkéa Arena", "city": "Floirac"}}) == ("venue.name", False)


def test_le_lieu_plat_gagne_sur_l_objet_venue() -> None:
    # La clé `lieu` porte le lieu à plat : l'objet `venue` n'est pas fouillé pour lui.
    assert chemin_json(LIEU, {"venue": {"name": "Zénith Paris"}, "lieu": "Zénith Paris"}) == ("lieu", False)
    assert chemin_json(LIEU, {"lieu": "Zénith Paris"}) == ("lieu", False)


def test_le_lieu_ne_se_lit_pas_dans_un_identifiant() -> None:
    # Eventbrite (page gardée le 17/12/2026) : `primary_venue_id` (« 297424707 ») est un identifiant, pas le lieu ;
    # le lieu est `primary_venue.name` (même objet que `venue` de Live Nation). Un événement en ligne, sans lieu,
    # porte `primary_venue_id: "None"` : la valeur reste vide, rien n'est deviné.
    evenement = {
        "id": "2003391998397",
        "primary_venue_id": "297424707",
        "primary_venue": {"id": "297424707", "name": "Reflet Médicis", "address": {"city": "Paris"}},
    }
    assert chemin_json(LIEU, evenement) == ("primary_venue.name", False)
    assert chemin_json(LIEU, {"primary_venue_id": "297424707"}) is None
    assert chemin_json(LIEU, {"primary_venue_id": "None"}) is None


def test_la_ville_se_lit_dans_venue_city() -> None:
    assert chemin_json(VILLE, EVENEMENT) == ("venue.city", False)
    assert chemin_json(VILLE, {"venue": {"name": "La Lune des Pirates", "city": "Amiens"}}) == ("venue.city", False)


def test_le_nom_d_un_lieu_n_est_pas_une_ville() -> None:
    assert chemin_json(VILLE, {"venue": {"name": "Zénith Paris"}}) is None


# ── Le prix dans la liste d'objets `tickets` ───────────────────────────────────────────────────────────────────


def test_le_prix_se_lit_dans_la_premiere_liste_d_objets() -> None:
    assert chemin_json(PRIX, EVENEMENT) == ("tickets[0].priceFrom", False)
    assert [ligne["prix"] for ligne in _lignes_json([EVENEMENT, {**EVENEMENT, "tickets": []}], [PRIX], "x", 10)] == [
        0,
        None,
    ]


def test_le_prix_n_est_pas_lu_dans_une_liste_de_scalaires() -> None:
    # Le prix en liste (`[149]`) reste l'affaire de la clé à plat, pas de la fouille des listes d'objets.
    assert chemin_json(PRIX, {"price": [149], "tickets": ["12"]}) == ("price[0]", False)
    assert chemin_json(PRIX, {"tickets": ["12"]}) is None
    assert chemin_json(PRIX, {"tickets": []}) is None


def test_le_prix_hors_bornes_ou_vide_reste_vide() -> None:
    assert chemin_json(PRIX, {"tickets": [{"priceTo": 45}]}) is None
    assert chemin_json(PRIX, {"tickets": [{"priceFrom": ""}]}) is None
    assert chemin_json(PRIX, {"tickets": [{"priceFrom": True}]}) is None
    assert chemin_json(PRIX, {"tickets": [{"priceFrom": None}]}) is None


def test_deux_listes_avec_un_prix_ne_sont_pas_departagees() -> None:
    element = {"tickets": [{"priceFrom": 12}], "options": [{"price": 20}]}
    assert chemin_json(PRIX, element) is None


def test_le_prix_to_est_ecarte_par_le_lexique() -> None:
    assert _cle_json(PRIX, ["priceFrom", "priceTo"], [{"priceFrom": 10, "priceTo": 45}]) == "priceFrom"
    assert _cle_json(PRIX, ["priceMax", "price"], [{"priceMax": 90, "price": 10}]) == "price"


# ── Ce qui n'est pas deviné ────────────────────────────────────────────────────────────────────────────────────


def test_le_titre_ne_se_devine_pas_dans_une_liste_d_objets() -> None:
    # `name` désigne le `nom` (le concept du titre l'écarte) ; deux libellés de ticket ne se départagent pas.
    assert chemin_json(TITRE, {"localizations": [{"name": "Nono la Grinta", "url": "/e/1"}]}) is None
    assert chemin_json(TITRE, {"tickets": [{"displayLabel": "Acheter", "loggedInLabel": "Acheter"}]}) is None


def test_la_date_ne_se_devine_pas_dans_un_objet_ou_une_liste() -> None:
    assert chemin_json(DATE, {"venue": {"timeZoneInfoId": "Europe/Paris"}}) is None
    assert chemin_json(DATE, {"tickets": [{"validFromUtc": "2026-12-17T00:00:00Z"}]}) is None
    # Sept clés de date à plat (`eventDate`, `eventDateUtc`, `announceDateUtc`…) : rien n'est deviné.
    assert chemin_json(DATE, EVENEMENT) is None


# ── Le choix de la liste et la demande ──────────────────────────────────────────────────────────────────────────


def test_la_meilleure_liste_choisit_les_evenements_et_non_les_villes() -> None:
    reponse = _reponse()
    champs = [TITRE, DATE, LIEU, VILLE, PRIX]
    liste = _meilleure_liste(reponse, champs)
    assert len(liste) == 3 and liste[0]["venue"]["name"] == "La Lune des Pirates"
    lignes = _lignes_json(liste, champs, "https://www.livenation.fr/", 20)
    completude = completude_par_champ(lignes, champs)
    assert completude == {"titre": 0.0, "date": 0.0, "lieu": 1.0, "ville": 1.0, "prix": 1.0}, completude
    assert lignes[0] == {"titre": None, "date": None, "lieu": "La Lune des Pirates", "ville": "Amiens", "prix": 0}


def test_le_lieu_n_est_plus_un_mot_inconnu_de_la_demande() -> None:
    d = comprendre("titre, date, lieu et prix de chaque concert")
    assert d.inconnus == ()
    assert [(c.nom, c.type) for c in d.champs] == [
        ("titre", "texte"),
        ("date", "texte"),
        ("lieu", "texte"),
        ("prix", "nombre"),
    ]
