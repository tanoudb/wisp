"""Un `ld+json` à plusieurs objets et une ville à deux niveaux (Viagogo, 18/12/2026).

Mesuré hors ligne sur la page gardée `E-162353257` (aucun réseau) :
- `json_embarque.lire_bloc(html, "ld+json")` réunit les trois scripts en `[MusicEvent, WebSite, Organization]` ;
  `_meilleure_liste` en faisait trois lignes (deux vides, `date` 33 %, jugement 0,083) — avec `NON_BIENS` écartés
  et le même `@type`, une ligne (`date` 100 %, jugement 0,25), comme `[MusicEvent]` seul ;
- `chemin_json(VILLE, MusicEvent)` ne descendait qu'un niveau sous `location` (`None`) ; à deux niveaux il lit
  `location.address.addressLocality` (« Mexico City »), comme `fiches_structurees.chercher`.

Le 19/12/2026, la même page d'événements (gardée hors dépôt, lue une fois par Chrome) porte un `ld+json` de
12 objets : `BreadcrumbList`, `ProfilePage` et **10 `MusicEvent`** — `ProfilePage` n'était pas dans `NON_BIENS`,
deux types restaient et `_meilleure_liste` ne rendait plus rien (M4 rejetée : 0 enregistrement) ; avec
`ProfilePage` écarté (comme `WebPage`), elle rend les 10 `MusicEvent` (`date` 100 %, jugement 0,25).

Les structures sont inventées ici d'après la page, aucun réseau. Les clés de champ décidées par Ethan ne
changent pas : `name` comme `titre` (`t_aa82dc0c`), `offers.price` et `location.name` (`t_3a50cc96`).
"""

from __future__ import annotations

import json

from wisp import fabrique
from wisp.json_embarque import evaluer, lire_bloc
from wisp.plan import (
    _chemin_dans_un_lieu,
    _juger,
    _lignes_json,
    _meilleure_liste,
    charger_seuils,
    chemin_json,
)
from wisp.qualite import SpecChamp

TITRE = SpecChamp("titre", "texte", True)
DATE = SpecChamp("date", "texte", True)
LIEU = SpecChamp("lieu", "texte", True)
PRIX = SpecChamp("prix", "nombre", True)
VILLE = SpecChamp("ville", "texte", True)
ADRESSE = "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257"

MUSIC = {
    "@context": "http://schema.org",
    "@type": "MusicEvent",
    "name": "U2",
    "startDate": "2027-02-23T21:00:00",
    "location": {
        "@type": "Place",
        "name": "Estadio GNP Seguros Mexico City",
        "address": {
            "@type": "PostalAddress",
            "streetAddress": "Av. Viaducto Rio de la Piedad S/N",
            "addressLocality": "Mexico City",
        },
    },
    "offers": {"@type": "AggregateOffer", "price": 0.0},
}
SITE = {"@context": "http://schema.org", "@type": "WebSite", "url": "https://www.viagogo.fr/"}
ORGANISATION = {"@context": "http://schema.org", "@type": "Organization", "name": "viagogo"}
FIL = {
    "@context": "http://schema.org",
    "@type": "BreadcrumbList",
    "itemListElement": [{"@type": "ListItem", "position": 1, "item": {"@id": "https://www.viagogo.fr/", "name": "U2"}}],
}
PAGE_DE_PROFIL = {
    "@context": "http://schema.org",
    "@type": "ProfilePage",
    "name": "U2",
    "url": "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets",
    "mainEntity": {"@type": "MusicGroup", "name": "U2"},
}
DATES = ("2027-02-23T21:00:00", "2027-02-26T21:00:00", "2027-02-28T21:00:00")
EVENEMENTS = [{**MUSIC, "startDate": d} for d in DATES]


def _page(objets: list[dict]) -> str:
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(o, ensure_ascii=False)}</script>' for o in objets
    )
    return f"<html><head><title>Billets</title>{scripts}</head><body></body></html>"


# ── (a) un `ld+json` à plusieurs objets n'est pas une liste de trois enregistrements ──────────────────────────


def test_les_trois_scripts_ld_json_ne_font_plus_qu_une_ligne() -> None:
    html = _page([MUSIC, SITE, ORGANISATION])
    lecture = lire_bloc(html, "ld+json")
    assert [o.get("@type") for o in lecture.valeur] == ["MusicEvent", "WebSite", "Organization"]
    champs = [TITRE, DATE, LIEU, PRIX]
    elements = _meilleure_liste(lecture.valeur, champs)
    assert [e.get("@type") for e in elements] == ["MusicEvent"]
    lignes = _lignes_json(elements, champs, ADRESSE, 20)
    assert lignes == [{"titre": None, "date": "2027-02-23T21:00:00", "lieu": None, "prix": None}]
    globale, par_champ, rejet = _juger(lignes, champs, charger_seuils())
    assert globale == 0.25
    assert par_champ == {"titre": 0.0, "date": 1.0, "lieu": 0.0, "prix": 0.0}
    assert rejet == "lieu 0% : champ trop vide"


def test_une_page_de_profil_ne_casse_plus_la_liste_d_evenements() -> None:
    # La page du 19/12 : 3 scripts, le 3e est la liste `[MusicEvent, ...]` (10 sur la vraie page).
    html = _page([FIL, PAGE_DE_PROFIL, EVENEMENTS])
    lecture = lire_bloc(html, "ld+json")
    assert [o.get("@type") for o in lecture.valeur] == ["BreadcrumbList", "ProfilePage", *(["MusicEvent"] * 3)]
    champs = [TITRE, DATE, LIEU, PRIX]
    elements = _meilleure_liste(lecture.valeur, champs)
    assert [e.get("@type") for e in elements] == ["MusicEvent"] * 3
    assert [e["startDate"] for e in elements] == list(DATES)
    lignes = _lignes_json(elements, champs, ADRESSE, 20)
    assert [ligne["date"] for ligne in lignes] == list(DATES)
    globale, par_champ, rejet = _juger(lignes, champs, charger_seuils())
    assert globale == 0.25
    assert par_champ == {"titre": 0.0, "date": 1.0, "lieu": 0.0, "prix": 0.0}
    assert rejet == "lieu 0% : champ trop vide"
    chemin, lus = fabrique._chemin_de_la_liste(lecture.valeur, [DATE, TITRE], None)
    assert chemin == "[@type=MusicEvent]"
    assert [e["@type"] for e in lus] == ["MusicEvent"] * 3


def test_la_page_de_profil_seule_n_est_pas_une_liste_d_enregistrements() -> None:
    # Comme `WebPage` : la page de profil accompagne la fiche, elle n'est jamais un enregistrement.
    assert _meilleure_liste([PAGE_DE_PROFIL, MUSIC], [DATE]) == [MUSIC]
    assert _meilleure_liste([PAGE_DE_PROFIL], [DATE]) == []


def test_une_liste_sans_bien_ou_a_types_melees_ne_donne_aucun_enregistrement() -> None:
    assert _meilleure_liste([SITE, ORGANISATION], [DATE]) == []
    assert _meilleure_liste([MUSIC, {**MUSIC, "@type": "Event"}], [DATE]) == []
    # Un `@type` en liste ou avec le début d'adresse schema.org est comparé comme le type simple.
    assert len(_meilleure_liste([MUSIC, {**MUSIC, "@type": "https://schema.org/MusicEvent"}], [DATE])) == 2
    assert len(_meilleure_liste([{**MUSIC, "@type": ["MusicEvent", "Event"]}, MUSIC], [DATE])) == 2


def test_deux_objets_du_meme_type_restent_deux_enregistrements() -> None:
    autre = {**MUSIC, "startDate": "2027-02-24T21:00:00"}
    elements = _meilleure_liste([MUSIC, autre], [DATE])
    assert len(elements) == 2
    assert [ligne["date"] for ligne in _lignes_json(elements, [DATE], ADRESSE, 20)] == [
        "2027-02-23T21:00:00",
        "2027-02-24T21:00:00",
    ]


def test_la_recette_m4_lit_le_seul_type_music_event() -> None:
    html = _page([MUSIC, SITE, ORGANISATION])
    lecture = lire_bloc(html, "ld+json")
    chemin, elements = fabrique._chemin_de_la_liste(lecture.valeur, [DATE, TITRE], None)
    assert chemin == "[@type=MusicEvent]"
    assert [e.get("@type") for e in elements] == ["MusicEvent"]
    assert [e.get("@type") for e in evaluer(lecture.valeur, chemin) if isinstance(e, dict)] == ["MusicEvent"]


# ── (b) la ville sous `location`, à deux niveaux et pas plus ──────────────────────────────────────────────────


def test_la_ville_se_lit_a_deux_niveaux_sous_location() -> None:
    assert _chemin_dans_un_lieu(VILLE, MUSIC) == ("location.address.addressLocality", False)
    assert chemin_json(VILLE, MUSIC) == ("location.address.addressLocality", False)
    assert [ligne["ville"] for ligne in _lignes_json([MUSIC], [VILLE], ADRESSE, 20)] == ["Mexico City"]
    # Un seul niveau, comme avant : `location.city`, `venue.city`.
    assert chemin_json(VILLE, {"location": {"city": "Lorient"}}) == ("location.city", False)
    assert chemin_json(VILLE, {"venue": {"city": "Amiens"}}) == ("venue.city", False)


def test_la_ville_ne_descend_pas_au_dela_de_deux_niveaux() -> None:
    assert _chemin_dans_un_lieu(VILLE, {"location": {"address": {"zone": {"addressLocality": "Mexico City"}}}}) is None
    # Sans objet « lieu » à la racine, rien n'est fouillé.
    assert chemin_json(VILLE, {"images": {"address": {"addressLocality": "Mexico City"}}}) is None


def test_deux_chemins_de_ville_ne_sont_pas_departages() -> None:
    assert chemin_json(VILLE, {"location": {"city": "A", "address": {"addressLocality": "B"}}}) is None


def test_les_cles_de_champ_decidees_par_ethan_ne_changent_pas() -> None:
    assert chemin_json(TITRE, MUSIC) is None  # décision t_aa82dc0c : `name` n'est pas `titre`
    assert chemin_json(LIEU, MUSIC) is None  # décision t_3a50cc96 : `location.name` n'est pas lu
    assert chemin_json(PRIX, MUSIC) is None  # décision t_3a50cc96 : `offers.price` n'est pas fouillé
    assert chemin_json(DATE, MUSIC) == ("startDate", False)
