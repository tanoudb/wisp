"""Le repérage sur des cartes d'annonces aux classes pauvres (extraits réduits et inventés de deux sites réels, noms,
téléphones et adresses remplacés) : la surface est dans un `li` sans classe, à une place qui change d'une carte à
l'autre ; le lien du titre se distingue des liens des photos ; les attributs de suivi ne sont pas des titres."""

from parsel import Selector

from wisp.demande import comprendre
from wisp.liste_fiches import blocs_et_lien
from wisp.reperage import Repere, lire_bloc, reperer

BASE = "https://annonces.exemple.test/"


def carte_li(prix, chambres, pieces, surface, terrain, numero):
    """Une carte : prix dans un `p`, lien du titre, puis des `li` sans classe dont la place varie."""
    infos = [f"<li>{chambres} chambres</li>", f"<li>{pieces} pièces</li>", f"<li>{surface} m²</li>"]
    if terrain:
        infos.insert(0, f"<li>{terrain} m² de terrain</li>")
    return (
        f"<article><p>{prix} €</p>"
        f'<a href="/annonce/maison-{numero}/r{numero}"><h2>Maison à VILLE-{numero}</h2></a>'
        f"<ul>{''.join(infos)}</ul></article>"
    )


def page(*cartes):
    return Selector(text=f"<html><body><main>{''.join(cartes)}</main></body></html>").root


def test_la_surface_se_lit_par_son_unite_quand_les_li_n_ont_ni_classe_ni_place_fixe():
    racine = page(
        carte_li("84 000", 2, 3, 58, None, 101),
        carte_li("325 000", 4, 9, 234, "2 700", 102),  # le terrain passe avant la surface
        carte_li("120 000", 3, 5, 92, None, 103),
        carte_li("210 000", 2, 4, 71, "1 100", 104),
    )
    blocs, lien = blocs_et_lien(racine)
    reperes = reperer(blocs, comprendre("prix, surface et lien").champs)
    assert isinstance(reperes["surface"], Repere), reperes["surface"]
    assert [lire_bloc(b, reperes["surface"], BASE) for b in blocs] == [58, 234, 92, 71]
    assert lire_bloc(blocs[1], reperes["prix"], BASE) == 325000


def test_une_valeur_de_surface_n_est_jamais_celle_du_terrain():
    racine = page(*[carte_li("100 000", 2, 3, 50 + i, f"{1000 + i}", 200 + i) for i in range(4)])
    blocs, _ = blocs_et_lien(racine)
    reperes = reperer(blocs, comprendre("surface").champs)
    assert [lire_bloc(b, reperes["surface"], BASE) for b in blocs] == [50, 51, 52, 53]


# ── Le sitemap : seules les adresses qui ressemblent aux liens de fiche de la page de départ ──────────────────────────


class _Reponse:
    def __init__(self, html):
        self.statut, self.html, self.adresse_finale = 200, html, None


class _Mesure:
    def __init__(self, html):
        self.html = html

    def http(self, adresse):
        return _Reponse(self.html)


def test_le_sitemap_n_essaie_que_des_adresses_de_la_forme_des_liens_de_fiche_de_la_liste():
    from wisp.plan import _qui_ressemblent_aux_fiches_de_la_liste

    html = (
        "<html><body><main>"
        + "".join(carte_li("90 000", 2, 3, 40 + i, None, 3000 + i) for i in range(4))
        + "</main></body></html>"
    )
    sitemap = [
        "https://annonces.exemple.test/avis",
        "https://annonces.exemple.test/estimer/maison",
        "https://annonces.exemple.test/annonce/maison-901/r901",
        "https://annonces.exemple.test/annonce/maison-902/r902",
    ]
    gardees = _qui_ressemblent_aux_fiches_de_la_liste(sitemap, BASE, _Mesure(html))
    assert gardees == sitemap[2:]


def test_le_sitemap_n_ecarte_rien_quand_la_page_de_depart_ne_donne_pas_de_fiches():
    from wisp.plan import _qui_ressemblent_aux_fiches_de_la_liste

    sitemap = ["https://annonces.exemple.test/avis", "https://annonces.exemple.test/estimer"]
    assert (
        _qui_ressemblent_aux_fiches_de_la_liste(sitemap, BASE, _Mesure("<html><body><p>Bonjour</p></body></html>"))
        == sitemap
    )


def test_le_sitemap_n_est_pas_filtre_par_des_liens_de_rubrique_sans_identifiant():
    from wisp.plan import _qui_ressemblent_aux_fiches_de_la_liste

    rubriques = "".join(f'<a href="/achat/ville-{i}/appartement">Ville {i}</a>' for i in range(4))
    sitemap = ["https://annonces.exemple.test/achat/ville-1/appartement/00822660.htm"]
    gardees = _qui_ressemblent_aux_fiches_de_la_liste(sitemap, BASE, _Mesure(f"<html><body>{rubriques}</body></html>"))
    assert gardees == sitemap
