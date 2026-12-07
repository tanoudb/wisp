"""Tour 3 des essais réels, partie 2 : la preuve d'un modèle raccourci ne se laisse pas tromper. Une fiche ne prouve le
modèle que si sa page répond 2xx, n'est pas un défi et porte une valeur de l'annonce qui n'est pas dans l'adresse. La
table apprise passe avant le modèle raccourci : si elle explique tous les liens, aucune requête de preuve. Extraits
inventés."""

from __future__ import annotations

from wisp.lien_fiche import page_porte_l_annonce
from wisp.parcours import Reponse
from wisp.plan import apprendre_le_lien

DEPART = "https://annonces.exemple.test/recherche/achat/ville-1"
VILLES = ["ville-1", "ville-2", "ville-3"]
ELEMENTS = [
    {"id": f"id-{i}", "title": f"Bel appartement lumineux numéro {i}", "price": 150_000 + 12_345 * i, "city": "x"}
    for i in range(1, 7)
]


def liste():
    liens = "".join(
        f'<a href="/annonce/vente/{VILLES[i % 3]}/maison/id-{i}">{i}</a>' for i in range(1, 7)
    )  # la ville varie, sans champ qui l'explique : seul le modèle raccourci est possible
    return f"<html><body>{liens}</body></html>"


def reponse(html, statut=200, adresse=DEPART):
    return Reponse(statut, adresse, html, 1.0)


def test_une_coquille_identique_a_toute_adresse_ne_prouve_pas_le_modele_raccourci():
    demandees = []

    def lire(adresse):
        demandees.append(adresse)
        if adresse == DEPART:
            return reponse(liste())
        return reponse("<html><body><div id='app'></div><p>Chargement…</p></body></html>", adresse=adresse)

    appris = apprendre_le_lien(ELEMENTS, DEPART, DEPART, lire)
    assert appris.modele is None
    assert "pas été prouvé" in appris.raison
    assert len(demandees) > 1  # la preuve a bien été tentée


def test_une_vraie_fiche_qui_porte_le_titre_prouve_le_modele_raccourci():
    def lire(adresse):
        if adresse == DEPART:
            return reponse(liste())
        numero = adresse.rsplit("-", 1)[-1]
        return reponse(f"<html><body><h1>Bel appartement lumineux numéro {numero}</h1></body></html>", adresse=adresse)

    appris = apprendre_le_lien(ELEMENTS, DEPART, DEPART, lire)
    assert appris.modele is not None
    assert appris.modele.gabarit == "https://annonces.exemple.test/annonce/vente/{id}"


def test_une_fiche_qui_porte_le_prix_tel_que_la_page_l_ecrit_prouve_aussi():
    def lire(adresse):
        if adresse == DEPART:
            return reponse(liste())
        numero = int(adresse.rsplit("-", 1)[-1])
        prix = f"{150_000 + 12_345 * numero:,}".replace(",", " ")  # « 162 345 » avec une espace fine
        return reponse(f"<html><body><span>{prix} €</span></body></html>", adresse=adresse)

    appris = apprendre_le_lien(ELEMENTS, DEPART, DEPART, lire)
    assert appris.modele is not None


def test_un_defi_ou_une_erreur_ne_prouve_rien():
    def defi(adresse):
        if adresse == DEPART:
            return reponse(liste())
        return reponse("<html><body>Bel appartement lumineux numéro 1</body></html>", statut=403, adresse=adresse)

    assert apprendre_le_lien(ELEMENTS, DEPART, DEPART, defi).modele is None


def test_la_valeur_doit_etre_hors_de_l_adresse():
    adresse = "https://annonces.exemple.test/annonce/vente/bel-appartement-lumineux-numero-1/id-1"
    element = {"title": "Bel appartement lumineux numéro 1"}
    page = "<html><body>annonces.exemple.test/annonce/vente/bel-appartement-lumineux-numero-1/id-1</body></html>"
    assert not page_porte_l_annonce(page, element, adresse)
    assert page_porte_l_annonce("<h1>Bel appartement lumineux numéro 1</h1>", element, "https://x.test/id-1")


def test_la_table_passe_avant_le_modele_raccourci_et_n_a_besoin_d_aucune_requete():
    elements = [{"id": f"id-{i}", "kind": ["flat", "house"][i % 2]} for i in range(1, 9)]
    html = "".join(f'<a href="/annonce/{["appart", "maison"][i % 2]}/id-{i}">{i}</a>' for i in range(1, 9))
    demandees = []

    def lire(adresse):
        demandees.append(adresse)
        return reponse(f"<html><body>{html}</body></html>")

    appris = apprendre_le_lien(elements, DEPART, DEPART, lire)
    assert appris.modele is not None and appris.modele.tables == {"kind": {"flat": "appart", "house": "maison"}}
    assert demandees == [DEPART]  # la page de liste seule : aucune fiche demandée
