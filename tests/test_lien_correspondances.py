"""Tour 3 des essais réels, partie 1 : un modèle de lien à correspondances apprises. Chaque morceau du chemin (et la
requête) a une source qui reproduit tous les exemples : un champ de l'annonce, ce champ mis en forme d'adresse, une
table apprise (un pour un, valeurs répétées, champ présent partout), ou une constante (surveillée). Extraits
inventés."""

from __future__ import annotations

from wisp.lien_fiche import _hrefs, adresse_de, modele_de_lien, rendre

BASE = "https://www.exemple.fr/recherche/achat/ville-neuve"
REQUETE = "?q=%2Frecherche%2Fachat%2Fville-neuve"


def annonce(i, type_, pieces, **plus):
    return {
        "id": f"a{i}",
        "adTypeFR": "vente",
        "city": "Ville-Neuve",
        "propertyType": type_,
        "roomsQuantity": pieces,
        "price": 100000 + i * 7919,
        **plus,
    }


TYPES = {"flat": "appartement", "house": "maison"}


def echantillon(n=12, **plus_maison):
    """12 annonces : des appartements de 1 à 3 pièces, une seule maison de 6 pièces (vue une seule fois)."""
    elements = []
    for i in range(n - 1):
        elements.append(annonce(i, "flat", 1 + i % 3))
    elements.append(annonce(n - 1, "house", 6, **plus_maison))
    return elements


def page(elements, requete=REQUETE):
    liens = []
    for e in elements:
        morceau = f"{TYPES[e['propertyType']]}/{e['roomsQuantity']}pieces"
        liens.append(f'<a href="/annonce/vente/ville-neuve/{morceau}/{e["id"]}{requete}">x</a>')
    return "<html><body>" + "".join(liens) + "</body></html>"


def jamais(_adresse, _identifiant=None):
    raise AssertionError("un modèle à correspondances n'a pas besoin de requête de preuve")


def apprendre(elements, html=None):
    ids = [e["id"] for e in elements]
    return modele_de_lien(html or page(elements), BASE, ids, jamais, elements=elements)


def test_adresse_de_met_en_forme_d_adresse():
    assert adresse_de("Bordeaux") == "bordeaux"
    assert adresse_de("  Saint-Étienne (42) ") == "saint-etienne-42"
    assert adresse_de("L'Haÿ-les-Roses") == "l-hay-les-roses"


def test_une_table_apprise_dont_une_valeur_n_est_vue_qu_une_fois():
    modele, raison = apprendre(echantillon())
    assert modele is not None, raison
    assert modele.tables["propertyType"] == {"flat": "appartement", "house": "maison"}
    assert modele.tables["roomsQuantity"] == {"1": "1pieces", "2": "2pieces", "3": "3pieces", "6": "6pieces"}
    assert "{propertyType|table:propertyType}" in modele.gabarit
    assert "{roomsQuantity|table:roomsQuantity}" in modele.gabarit
    # la ville et le type d'annonce sont identiques partout : écrits tels quels
    assert modele.gabarit.startswith("https://www.exemple.fr/annonce/vente/ville-neuve/")
    assert modele.gabarit.endswith("/{id}" + REQUETE)
    assert modele.surveille == {"adTypeFR": "vente", "city": "Ville-Neuve"}


def test_le_modele_reproduit_tous_les_liens_de_l_echantillon():
    elements = echantillon()
    modele, _ = apprendre(elements)
    for e in elements:
        lien, alertes = rendre(modele.gabarit, modele.tables, modele.surveille, lambda c, e=e: e.get(c))
        morceau = f"{TYPES[e['propertyType']]}/{e['roomsQuantity']}pieces"
        assert lien == f"https://www.exemple.fr/annonce/vente/ville-neuve/{morceau}/{e['id']}{REQUETE}"
        assert alertes == []


def test_un_champ_absent_d_une_partie_des_exemples_n_est_pas_une_table():
    # `hasGarden` n'existe que pour la maison : il « explique » le type, mais n'est pas présent partout
    elements = [dict(e) for e in echantillon(hasGarden=True)]
    modele, raison = apprendre(elements)
    assert modele is not None, raison
    assert "hasGarden" not in modele.tables and "hasGarden" not in modele.gabarit


def test_un_champ_aux_valeurs_toutes_distinctes_n_est_pas_une_table():
    # le prix est différent partout : il « expliquerait » n'importe quel morceau, il ne doit jamais servir
    elements = echantillon()
    modele, _ = apprendre(elements)
    assert "price" not in modele.tables and "price" not in modele.gabarit


def test_deux_sources_candidates_pour_un_morceau_donnent_un_lien_vide_et_nomment_les_candidats():
    elements = echantillon()
    for e in elements:
        e["kind"] = e["propertyType"].upper()  # `kind` explique le type un pour un, comme propertyType
    modele, raison = apprendre(elements)
    assert modele is None
    assert "propertyType" in raison and "kind" in raison


def test_un_morceau_sans_source_donne_pas_de_modele():
    elements = [{k: v for k, v in e.items() if k != "roomsQuantity"} for e in echantillon()]
    ids = [e["id"] for e in elements]
    modele, raison = modele_de_lien(page(echantillon()), BASE, ids, lambda _a, _i: False, elements=elements)
    assert modele is None
    assert "aucun champ de l'annonce n'explique" in raison


def test_une_ville_differente_donne_un_lien_vide_et_une_alerte():
    elements = echantillon()
    modele, _ = apprendre(elements)
    autre = annonce(99, "flat", 2, city="Mérignac")
    lien, alertes = rendre(modele.gabarit, modele.tables, modele.surveille, lambda c: autre.get(c))
    assert lien is None
    assert len(alertes) == 1 and "city" in alertes[0] and "Mérignac" in alertes[0]


def test_une_valeur_absente_de_la_table_donne_un_lien_vide_et_une_alerte():
    elements = echantillon()
    modele, _ = apprendre(elements)
    sept = annonce(99, "flat", 7)
    lien, alertes = rendre(modele.gabarit, modele.tables, modele.surveille, lambda c: sept.get(c))
    assert lien is None
    assert len(alertes) == 1 and "roomsQuantity" in alertes[0] and "7" in alertes[0]


def test_un_champ_vide_ou_absent_donne_un_lien_vide():
    elements = echantillon()
    modele, _ = apprendre(elements)
    sans = {k: v for k, v in annonce(99, "flat", 2).items() if k != "propertyType"}
    lien, alertes = rendre(modele.gabarit, modele.tables, modele.surveille, lambda c: sans.get(c))
    assert lien is None and alertes


def test_une_source_directe_et_une_source_en_forme_d_adresse():
    # le morceau « ville » est la ville mise en forme d'adresse, et elle change d'une annonce à l'autre
    elements = [
        {"id": "a1", "city": "Saint-Étienne", "k": "x"},
        {"id": "a2", "city": "Lyon", "k": "y"},
        {"id": "a3", "city": "Nice", "k": "x"},
    ]
    html = '<a href="/annonce/saint-etienne/a1">1</a><a href="/annonce/lyon/a2">2</a><a href="/annonce/nice/a3">3</a>'
    modele, raison = modele_de_lien(html, BASE, ["a1", "a2", "a3"], jamais, elements=elements)
    assert modele is not None, raison
    assert "{city|adresse}" in modele.gabarit


def test_une_adresse_lue_dans_un_attribut_html_est_decodee():
    html = '<a href="/annonce/vente/x/a1?q=1&amp;depuis=oui">1</a>'
    assert _hrefs(html, BASE) == ["https://www.exemple.fr/annonce/vente/x/a1?q=1&depuis=oui"]
