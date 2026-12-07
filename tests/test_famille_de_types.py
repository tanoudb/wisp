"""Tour 5, partie 1 : une règle de données structurées vise la famille schema.org du bien, pas le seul type vu ;
le motif d'adresse des fiches est appris sur tous les liens de la liste ; l'essai lit d'abord une fiche de chaque
forme ; un libellé « Villes à proximité » n'est jamais la ville.

Origine : l'essai réel iad du 07/12/2026 (16 h) : les trois premières fiches étaient trois lots d'un même programme
d'appartements ; la recette n'a appris que `Apartment` et le motif de ce programme, et une maison
(`SingleFamilyResidence`) restait sans surface ni ville. Les pages sont des extraits réduits et inventés.
"""

from __future__ import annotations

import json
import re

from wisp.fiches_structurees import FAMILLES, chercher, lire
from wisp.liste_fiches import echantillon_varie, formes_des_adresses, motif_de_la_liste
from wisp.plan import lire_champs

CHAMPS = lire_champs("prix, surface, ville, lien")


def _fiche(type_: str, i: int, *, agence: bool = True, bien_present: bool = True, ville: str | None = None) -> str:
    ville = ville or f"Ville{i}"
    bien = {
        "@context": "https://schema.org",
        "@type": type_,
        "name": f"Bien {i}",
        "floorSize": {"@type": "QuantitativeValue", "value": 50 + i},
        "address": {"@type": "PostalAddress", "addressLocality": ville},
        "offers": {"@type": "Offer", "price": 100000 + i},
    }
    objets: list[dict] = []
    if agence:
        # l'agence vient AVANT le bien et porte une adresse : ce n'est pas celle du bien
        objets.append(
            {
                "@type": "RealEstateAgent",
                "name": "Agence Exemple",
                "address": {"@type": "PostalAddress", "addressLocality": "Agenceville"},
            }
        )
    if bien_present:
        objets.append(bien)
    objets.append({"@type": "Organization", "name": "Réseau", "address": {"addressLocality": "Orgaville"}})
    objets.append({"@type": "WebSite", "name": "Site"})
    corps = json.dumps({"@context": "https://schema.org", "@graph": objets}, ensure_ascii=False)
    return (
        f'<html><head><script type="application/ld+json">{corps}</script></head><body><h1>Bien {i}</h1></body></html>'
    )


def test_une_maison_est_lue_par_une_regle_apprise_sur_des_appartements():
    appartements = [_fiche("Apartment", i) for i in range(3)]
    structure = chercher(appartements, CHAMPS)
    assert structure is not None and set(structure.chemins) >= {"surface", "ville"}
    maison = _fiche("SingleFamilyResidence", 7, ville="Champigny")
    lus = lire(maison, structure)
    assert lus["surface"] == 57 and lus["ville"] == "Champigny"
    assert "singlefamilyresidence" in structure.elements().lower()


def test_la_famille_du_logement_est_ecrite_en_clair_dans_la_regle():
    structure = chercher([_fiche("Apartment", i) for i in range(3)], CHAMPS)
    assert structure is not None
    ecrit = structure.elements()
    assert ecrit.startswith("[@type=") and ecrit.endswith("]")
    membres = {m.lower() for m in ecrit[len("[@type=") : -1].split("|")}
    assert {"accommodation", "apartment", "house", "singlefamilyresidence", "room", "suite"} <= membres
    assert not membres & {"realestateagent", "organization", "person", "website", "breadcrumblist"}
    assert "logement" in structure.decrire().lower()


def test_un_agent_immobilier_n_est_jamais_le_bien():
    # des fiches dont le seul objet à adresse est l'agence : rien n'est lu (jamais l'adresse de l'agence)
    sans_bien = [_fiche("Apartment", i, bien_present=False) for i in range(3)]
    assert chercher(sans_bien, CHAMPS) is None
    # avec le bien, la ville est celle du bien et jamais celle de l'agence
    fiches = [_fiche("House", i) for i in range(3)]
    structure = chercher(fiches, CHAMPS)
    assert structure is not None
    assert [lire(f, structure)["ville"] for f in fiches] == ["Ville0", "Ville1", "Ville2"]


def test_aucune_famille_ne_contient_un_objet_qui_n_est_pas_le_bien():
    interdits = {"realestateagent", "organization", "person", "website", "breadcrumblist", "localbusiness", "webpage"}
    for nom, types in FAMILLES.items():
        assert not {t.lower() for t in types} & interdits, nom


def test_la_famille_du_produit_couvre_ses_sous_types():
    def produit(type_: str, i: int) -> str:
        objet = {"@type": type_, "name": f"Article {i}", "brand": f"Marque{i}", "offers": {"price": 10 + i}}
        return f'<html><head><script type="application/ld+json">{json.dumps(objet)}</script></head></html>'

    champs = lire_champs("nom, marque, lien")
    structure = chercher([produit("Product", 0), produit("Product", 1), produit("Product", 2)], champs)
    assert structure is not None
    membres = {m.lower() for m in structure.elements()[len("[@type=") : -1].split("|")}
    assert {"product", "productmodel", "individualproduct", "someproducts"} <= membres
    assert lire(produit("IndividualProduct", 5), structure)["marque"] == "Marque5"
    assert lire(_fiche("Apartment", 1), structure)["marque"] is None  # un logement n'est pas un produit


# ── Le motif d'adresse appris sur tous les liens de la liste ─────────────────────────────────────────────────────────

LIENS = [
    "https://x.test/annonce/appartement-vente-3-pieces-ville-a-61m2/r2175588-18",
    "https://x.test/annonce/appartement-vente-3-pieces-ville-a-63m2/r2175588-16",
    "https://x.test/annonce/appartement-vente-3-pieces-ville-a-60m2/r2175588-17",
    "https://x.test/annonce/maison-vente-4-pieces-champigny-110m2/r2175164",
    "https://x.test/annonce/maison-vente-3-pieces-billere-61m2/r2175430",
    "https://x.test/annonce/appartement-vente-2-pieces-lyon-46m2/r2175531",
]


def test_le_motif_couvre_toutes_les_formes_de_la_liste_et_pas_un_seul_programme():
    motif = re.compile(motif_de_la_liste(LIENS))
    for adresse in LIENS:
        assert motif.match(re.sub(r"^https://x\.test", "", adresse)), adresse
    assert "ville" not in motif.pattern and "champigny" not in motif.pattern  # aucun nom de ville du lot


def test_le_motif_de_la_liste_garde_une_alternative_par_longueur_de_chemin():
    liens = [*LIENS, "https://x.test/annonce/neuf/programme-2/lot/17"]
    motif = re.compile(motif_de_la_liste(liens))
    assert motif.match("/annonce/neuf/programme-2/lot/17")
    assert motif.match("/annonce/maison-vente-4-pieces-champigny-110m2/r2175164")
    assert not motif.match("/annonces/vente")


# ── Une fiche de chaque forme d'abord ────────────────────────────────────────────────────────────────────────────────


def test_les_formes_distinguent_le_type_de_bien_et_le_suffixe_de_lot():
    formes = formes_des_adresses(LIENS)
    assert formes[0] == formes[1] == formes[2]  # trois lots d'un même programme
    assert formes[3] == formes[4] != formes[0]  # les maisons : autre mot, autre suffixe
    assert formes[5] not in (formes[0], formes[3])  # un appartement sans suffixe de lot : une troisième forme


def test_l_echantillon_lit_une_fiche_de_chaque_forme_avant_d_en_lire_deux_de_la_meme():
    # trois lots d'un programme, deux maisons : la 2ᵉ fiche lue est une maison ; la forme du dernier lien, seule de
    # son espèce, ne passe pas avant les formes courantes
    assert echantillon_varie(LIENS, 3) == [LIENS[0], LIENS[3], LIENS[1]]
    assert echantillon_varie(LIENS, 2) == [LIENS[0], LIENS[3]]
    assert echantillon_varie(LIENS, 6) == [LIENS[0], LIENS[3], LIENS[1], LIENS[2], LIENS[4], LIENS[5]]


def test_une_forme_rare_ne_passe_pas_avant_les_formes_courantes_d_une_longue_liste():
    def apt(i: int, suffixe: str = "") -> str:
        return f"https://x.test/annonce/appartement-vente-3-pieces-v{i}-6{i}m2/r21755{i}{suffixe}"

    maisons = [f"https://x.test/annonce/maison-vente-4-pieces-w{i}-11{i}m2/r21751{i}" for i in range(14)]
    immeuble = ["https://x.test/annonce/immeuble-vente-aubusson-421m2/r2169623"]
    locaux = [f"https://x.test/annonce/local-commercial-vente-l{i}-7{i}m2/r21720{i}" for i in range(2)]
    liste = [
        *(apt(i, f"-1{i}") for i in range(3)),  # trois lots d'un programme
        maisons[0],
        maisons[1],
        apt(9),  # un appartement hors programme
        *immeuble,
        *maisons[2:],
        *(apt(20 + i) for i in range(9)),
        *locaux,
    ]
    pris = echantillon_varie(liste, 6)
    assert len(pris) == 6
    assert pris[:3] == [liste[0], liste[3], liste[5]]  # une de chaque forme courante
    assert set(pris) <= set(liste[:6])  # et jamais hors des pages que l'essai lit de toute façon
    assert liste[6] not in pris  # l'immeuble, seul de son espèce


def test_le_premier_lien_reste_le_premier_meme_s_il_est_de_forme_rare():
    liste = ["https://x.test/annonce/studio-vente-1-piece-a-20m2/r2100001"] + [
        f"https://x.test/annonce/maison-vente-4-pieces-w{i}-11{i}m2/r21751{i}" for i in range(10)
    ]
    assert echantillon_varie(liste, 3)[0] == liste[0]


def test_le_choix_se_fait_parmi_les_pages_que_l_essai_lit_de_toute_facon():
    """Une maison au 8ᵉ lien n'est pas lue pour autant : le choix reste dans la fenêtre de l'essai."""
    apparts = [f"https://x.test/annonce/appartement-vente-3-pieces-v{i}-6{i}m2/r21755{i}-1{i}" for i in range(8)]
    maisons = [f"https://x.test/annonce/maison-vente-4-pieces-w{i}-11{i}m2/r21751{i}" for i in range(4)]
    assert echantillon_varie([*apparts, *maisons], 3) == apparts[:3]
    assert echantillon_varie([*apparts[:2], *maisons, *apparts[2:]], 3)[:2] == [apparts[0], maisons[0]]


def test_la_fenetre_de_formes_est_celle_des_pages_que_l_essai_peut_lire():
    from wisp.liste_fiches import FENETRE_DE_FORMES
    from wisp.plan import charger_seuils

    ech = charger_seuils()["echantillon"]
    assert FENETRE_DE_FORMES == ech["pages"] + ech["pages_en_plus"]


def test_une_seule_forme_garde_l_ordre_de_la_liste_et_aucune_requete_de_plus():
    memes = LIENS[:3]
    assert echantillon_varie(memes, 3) == memes[:3]
    assert echantillon_varie(LIENS, 0) == []
    assert len(echantillon_varie(LIENS, 3)) == 3  # jamais plus que `n`


def test_des_formes_toutes_differentes_gardent_l_ordre_de_la_liste():
    differentes = [
        f"https://x.test/agence-{i}/acheter/{c}/{t}-3-pieces-{i}"
        for i, (c, t) in enumerate(
            [("nice", "appartement"), ("brest", "maison"), ("lyon", "studio"), ("metz", "villa")]
        )
    ]
    assert echantillon_varie(differentes, 3) == differentes[:3]
