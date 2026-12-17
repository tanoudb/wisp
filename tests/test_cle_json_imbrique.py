"""Champs imbriqués d'une API, lus sans recette (16/12/2026) : l'événement d'une billetterie (Live Nation, même API
que Ticketmaster et la Fnac) porte `venue` (un objet : `venue.name` pour le lieu, `venue.city` pour la ville) et
`tickets` (une liste d'objets : `tickets[0].priceFrom` pour le prix, le `priceTo` écarté par le lexique). Un titre
n'est pas deviné dans un objet `name` (`localizations[0].name`, `venue.name` : `name` désigne le `nom`), ni une date
dans `timeZoneInfoId`, ni un prix dans deux listes : la valeur reste vide et la raison est dite.

Structure inventée d'après la réponse réelle de `https://www.livenation.fr/__api/search/events` gardée le 16/12/2026
(aucun réseau ici)."""

from __future__ import annotations

from wisp import json_embarque
from wisp.demande import comprendre
from wisp.fabrique import _champs_json, _chemin_de_la_liste, _chemins_de_listes
from wisp.plan import (
    _cle_json,
    _lignes_json,
    _meilleure_liste,
    cause_non_lu_json,
    chemin_json,
    listes_des_sections,
)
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
    # Six clés de date à plat (`eventDate`, `eventDateUtc`, `announceDateUtc`…) : rien n'est deviné.
    assert chemin_json(DATE, EVENEMENT) is None


def test_un_vide_n_est_pas_une_valeur_du_champ() -> None:
    # `curfewTime`, `doorTime`, `showTime` sont vides sur l'API Live Nation : ce ne sont pas des candidates de la date.
    assert (
        _cle_json(DATE, ["curfewTime", "eventDate"], [{"curfewTime": "", "eventDate": "2026-12-17T00:00:00Z"}])
        == "eventDate"
    )
    assert _cle_json(DATE, ["curfewTime", "showTime"], [{"curfewTime": "", "showTime": ""}]) is None
    # Le fuseau horaire (`ianaTimeZone`) n'est pas une date : le jeton `time` de `TimeZone` ne la désigne pas.
    assert (
        _cle_json(
            DATE, ["ianaTimeZone", "eventDate"], [{"ianaTimeZone": "Europe/Paris", "eventDate": "2026-12-17T00:00:00Z"}]
        )
        == "eventDate"
    )


def test_les_six_cles_de_date_a_egalite_ne_sont_pas_departagees() -> None:
    # Le départage par la clé la plus courte casserait `test_deux_cles_voisines_de_meme_type_ne_sont_pas_departagees`
    # (`priceWithoutFees` l'emporterait sur `pricePerSquareMeter`) : les six clés restent à égalité.
    assert _cle_json(DATE, EVENEMENT.keys(), [EVENEMENT]) is None


def test_la_cause_d_un_champ_json_non_lu_est_dite() -> None:
    assert cause_non_lu_json(TITRE, [EVENEMENT]) == (
        "aucune clé du concept dans le JSON (« title », « titre », « headline »…) ; "
        "indice faible seulement (« name ») : rien n'est deviné"
    )
    assert cause_non_lu_json(DATE, [EVENEMENT]) == (
        "6 clés du concept à égalité (« announceDateUtc », « eventDate », « eventDateUtc » …) : aucune n'est devinée"
    )
    assert cause_non_lu_json(LIEU, [{"venue": {"foo": "Zénith"}}]) == (
        "la clé « venue » porte un objet ou une liste, pas une valeur `texte`"
    )
    assert cause_non_lu_json(TITRE, [{"id": 1}]) == (
        "aucune clé du concept dans le JSON (« title », « titre », « headline »…) : rien n'est deviné"
    )


def test_l_avertissement_de_la_recette_dit_la_cause() -> None:
    avertissements: list[str] = []
    ecrits = _champs_json([EVENEMENT], [TITRE, DATE, LIEU], avertissements)
    assert ecrits == {"lieu": {"json": "venue.name"}}
    assert avertissements == [
        "champ « titre » : non lu, aucune clé du concept dans le JSON (« title », « titre », « headline »…) ; "
        "indice faible seulement (« name ») : rien n'est deviné",
        "champ « date » : non lu, 6 clés du concept à égalité (« announceDateUtc », « eventDate », "
        "« eventDateUtc » …) : aucune n'est devinée",
    ]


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


# ── Les événements de toutes les sections (`buckets[*].events`, 17/12/2026) ────────────────────────────────────


def _page_a_sections() -> dict:
    """Structure d'après la page Eventbrite gardée le 17/12/2026 : trois sections portent chacune leurs événements
    (2, 3, 1), la dernière n'en porte pas ; les villes du pied de page sont un leurre (titre seul)."""

    def evenement(i: int) -> dict:
        return {
            "id": f"200339199839{i}",
            "name": f"Concert {i}",
            "published": f"2026-11-0{i % 9 + 1}T10:00:00Z",
            "primary_venue_id": f"29742470{i}",
            "primary_venue": {"id": f"29742470{i}", "name": f"Reflet Médicis {i}", "address": {"city": "Paris"}},
        }

    return {
        "buckets": [
            {"name": "Après 20 h", "events": [evenement(0), evenement(1)]},
            {"name": "Événements populaires", "events": [evenement(2), evenement(3), evenement(4)]},
            {"name": "Ce week-end", "events": [evenement(5)]},
            {"name": "Recherches du moment"},
        ],
        "footerLinks": {
            "thirdFooterColumn": [
                {"pk": i, "link": "/d/france--ville/", "title": f"Événements Ville {i}"} for i in range(5)
            ]
        },
    }


def test_les_evenements_de_tous_les_buckets_sont_lus_ensemble() -> None:
    page = _page_a_sections()
    champs = [TITRE, DATE, LIEU, PRIX]
    # Une section seule porte 1 champ (`events[0].published`) et 2 ou 3 événements ; les sections réunies portent
    # plus d'événements et 2 champs (`published` et `primary_venue.name`) : elles gagnent.
    liste = _meilleure_liste(page, champs)
    assert len(liste) == 6
    assert [e["id"] for e in liste] == [f"200339199839{i}" for i in range(6)]
    assert list(listes_des_sections(page["buckets"])) == [("events", liste)]
    lignes = _lignes_json(liste, champs, "https://www.eventbrite.fr/d/France--Paris/", 20)
    assert len(lignes) == 6
    assert completude_par_champ(lignes, champs) == {"titre": 0.0, "date": 1.0, "lieu": 1.0, "prix": 0.0}
    assert lignes[0] == {
        "titre": None,
        "date": "2026-11-01T10:00:00Z",
        "lieu": "Reflet Médicis 0",
        "prix": None,
    }
    assert lignes[-1]["lieu"] == "Reflet Médicis 5"


def test_la_recette_ecrit_le_chemin_de_toutes_les_sections() -> None:
    page = _page_a_sections()
    champs = [TITRE, DATE, LIEU, PRIX]
    chemin, elements = _chemin_de_la_liste(page, champs, None)
    assert chemin == "buckets[*].events[*]"
    assert len(elements) == 6
    assert json_embarque.evaluer(page, chemin) == elements
    assert ("buckets[*].events[*]", elements) in list(_chemins_de_listes(page))


def test_une_seule_section_n_est_pas_aplatie() -> None:
    # Une seule section portant ses événements est déjà lue comme une liste à part : rien à aplatir.
    page = {"buckets": [{"name": "Après 20 h", "events": [{"published": "2026-11-01T10:00:00Z"}]}]}
    assert list(listes_des_sections(page["buckets"])) == []
    assert len(_meilleure_liste(page, [DATE, LIEU])) == 1
