"""Les champs `texte` dans le JSON : une adresse du site n'est pas un texte, et à égalité de jetons un lieu n'est
pas une adresse mise en forme.

Mesuré hors ligne le 18/12/2026 sur la réponse gardée du POST `GetPerformerSeoTableRows` de Viagogo (20 lignes
`performerEventTableRows[*]`, aucune requête) : `ville` était lue à 100 % par `cityUrl` (l'adresse de la page de
la ville, pas son nom) et `lieu` restait à 0 % (trois clés à égalité : `venueName`, `venueUrl`,
`formattedVenueLocation`). Après : `ville` reste vide (aucune adresse n'est un texte) et `lieu` est lue par
`venueName` (100 %), quand `formattedVenueLocation` porte le mot proche `location` et `venueUrl` une adresse.
Structure inventée d'après cette réponse ; les autres champs (`date`, `lien`, `titre`, `prix`) ne changent pas.
"""

from __future__ import annotations

from wisp.plan import _cle_json, _lignes_json, chemin_json
from wisp.qualite import SpecChamp

TITRE = SpecChamp("titre", "texte", True)
LIEU = SpecChamp("lieu", "texte", True)
VILLE = SpecChamp("ville", "texte", True)

BASE = "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets"

LIGNE = {
    "name": "U2",
    "formattedDate": "23/02/2027",
    "venueName": "Estadio GNP Seguros Mexico City (formerly Foro Sol)",
    "venueUrl": "https://www.viagogo.fr/Mexico-DF/Estadio-GNP-Seguros-Mexico-City-formerly-Foro-Sol-Billets/_V-7854",
    "formattedVenueLocation": "Mexico City, Ciudad de México, Méxique",
    "cityUrl": "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/mexico-city-city/84283",
    "url": "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257",
}


def test_une_ville_n_est_pas_l_adresse_de_sa_page() -> None:
    # `cityUrl` porte le jeton `city`, mais sa valeur est une adresse du site, pas le nom de la ville.
    assert _cle_json(VILLE, LIGNE.keys(), [LIGNE]) is None
    assert chemin_json(VILLE, LIGNE) is None


def test_une_ville_lit_la_cle_suivante_quand_la_premiere_est_une_adresse() -> None:
    ligne = {
        "cityUrl": "https://www.exemple.test/ville/1",
        "cityLabel": "Mexico City",
    }
    assert _cle_json(VILLE, ligne.keys(), [ligne]) == "cityLabel"
    assert _cle_json(VILLE, ["city"], [{"city": "Mexico City"}]) == "city"


def test_un_lieu_lit_venueName_et_non_son_adresse_ni_son_lieu_mis_en_forme() -> None:
    assert _cle_json(LIEU, LIGNE.keys(), [LIGNE]) == "venueName"
    assert chemin_json(LIEU, LIGNE) == ("venueName", False)


def test_a_egalite_toutes_les_cles_portent_un_mot_proche_restent_non_departagees() -> None:
    # `venueLocation` et `formattedVenueLocation` portent tous deux le mot proche `location` : aucune n'est préférée.
    ligne = {"venueLocation": "Estadio GNP", "formattedVenueLocation": "Mexico City, Méxique"}
    assert _cle_json(LIEU, ligne.keys(), [ligne]) is None


def test_le_titre_n_est_toujours_pas_lu_dans_name_et_le_lien_reste_url() -> None:
    # `name` (« U2 ») n'est qu'un indice faible du concept `titre` : rien n'est deviné.
    assert _cle_json(TITRE, LIGNE.keys(), [LIGNE]) is None
    assert chemin_json(TITRE, LIGNE) is None
    assert chemin_json(SpecChamp("lien", "lien", True), LIGNE) == ("url", False)


def test_sur_la_ligne_de_viagogo_le_lieu_est_rempli_et_la_ville_reste_vide() -> None:
    lignes = _lignes_json([LIGNE, {**LIGNE, "url": f"{BASE}/E-162353258"}], [LIEU, VILLE], BASE, 20)
    assert [ligne["lieu"] for ligne in lignes] == [LIGNE["venueName"]] * 2
    assert [ligne["ville"] for ligne in lignes] == [None] * 2
