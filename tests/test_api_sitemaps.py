"""Le contrat public des sitemaps : la Veille moissonne par `wisp.api` (carte t_2c980e74).

Ce que la carte demande : les trois projets n'importent plus que `wisp.api` (le contrat public) ; or la Veille
lisait `wisp.sitemap` pour moissonner (`sitemap_interencheres.py`) — un import hors contrat, qui marchait (la
roue porte tout le paquet) sans être promis. `lire_sitemap`, `Resultat`, `Entree`, `Fichier` et `decompresser`
sont désormais dans `wisp.api` et dans son `__all__`.

Ce qui est vérifié ici, sans réseau : les noms sont dans `__all__` et le README les documente ; les classes et
la fonction sont celles du module (aucun emballage) ; les six cas du moisson de la Veille (index, `items-*`,
gzip, dédoublement, borne de profondeur, adresse d'un autre hôte écartée) se lisent par la façade seule, avec
les fixtures de `corpus_robots/` et un `lire` injecté — comme la Veille rend ses octets (son `Vue` n'est pas
notre `Lecture`, la façade se contente de ce que le moisson lit).
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import wisp.api as api
from wisp import sitemap
from wisp.sitemap import Lecteur

RACINE = Path(__file__).resolve().parent.parent
CORPUS = Path(__file__).parent / "corpus_robots"
BASE = "https://exemple.test"
INDEX = f"{BASE}/sitemap.xml"
ITEMS_1 = f"{BASE}/sitemap.items-1.xml"
ITEMS_2 = f"{BASE}/sitemap.items-2.xml"
HOTES = ("exemple.test",)
# Les noms promis (carte t_2c980e74) : le moisson et les types des objets rendus, plus `decompresser`.
NOMS = ("lire_sitemap", "Resultat", "Entree", "Fichier", "decompresser")
# Ce que l'index de fixture annonce : deux `items-*` du site et un sitemap d'un autre hôte.
LOCS_1 = [f"{BASE}/ventes/vente-696724/lot-9039744{n}.html" for n in (5, 6, 7)]


@dataclass(frozen=True)
class Vue:
    """Le `lire` de la Veille (`sitemap_interencheres.Vue`) : ses champs, jamais notre `Lecture`."""

    statut: int | None = None
    corps: bytes = b""
    motif: str | None = None
    tronque: bool = False


class Reseau:
    """Un faux réseau : adresse -> corps (ou `Vue`). Note les adresses demandées, dans l'ordre."""

    def __init__(self, fichiers: dict[str, bytes | Vue]) -> None:
        self.fichiers = fichiers
        self.demandes: list[str] = []

    def __call__(self, adresse: str) -> Vue:
        self.demandes.append(adresse)
        trouve = self.fichiers.get(adresse)
        return Vue(404) if trouve is None else trouve if isinstance(trouve, Vue) else Vue(200, trouve)


def corpus(nom: str) -> bytes:
    """Les octets d'une fixture de `corpus_robots/` : le fichier de sitemap tel qu'un site le sert."""
    return (CORPUS / nom).read_bytes()


def lire(fichiers: dict[str, bytes | Vue], depart: str = INDEX, **options):
    """Le moisson par la façade, sur un faux réseau : (résultat, réseau), comme la Veille le lit.

    `Reseau` est un `Vue`-callable, pas un `Lecture` : le moisson ne lit que `statut`, `motif`, `corps` et
    `tronque`, donc le `Vue` de la Veille suffit (le `cast` ne dit que ce que le moisson lit, jamais un autre
    type à l'exécution).
    """
    reseau = Reseau(fichiers)
    return api.lire_sitemap(depart, cast(Lecteur, reseau), HOTES, **options), reseau


def index_de(*adresses: str) -> bytes:
    """Un index de sitemaps écrit pour un cas : les adresses qu'il annonce, dans l'ordre."""
    blocs = "".join(f"<sitemap><loc>{adresse}</loc></sitemap>" for adresse in adresses)
    return (
        f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{blocs}</sitemapindex>'
    ).encode()


def test_les_noms_promis_sont_dans_all():
    assert set(NOMS) <= set(api.__all__)


def test_le_readme_documente_les_noms_promis():
    texte = (RACINE / "README.md").read_text(encoding="utf-8")
    manquants = [nom for nom in NOMS if f"`{nom}" not in texte]
    assert not manquants, f"le README ne documente pas : {', '.join(manquants)}"


def test_les_classes_et_la_fonction_sont_celles_du_module():
    assert api.lire_sitemap is sitemap.lire_sitemap
    assert api.Resultat is sitemap.Resultat
    assert api.Entree is sitemap.Entree
    assert api.Fichier is sitemap.Fichier
    assert api.decompresser is sitemap.decompresser


def test_l_index_lit_les_items_et_ecarte_un_autre_hote():
    resultat, reseau = lire(
        {
            INDEX: corpus("sitemap.xml"),
            ITEMS_1: corpus("sitemap.items-1.xml"),
            ITEMS_2: corpus("sitemap.items-2.xml"),
        }
    )
    assert reseau.demandes == [INDEX, ITEMS_1, ITEMS_2]  # l'ordre de l'index, jamais un autre fichier
    assert [e.adresse for e in resultat.entrees] == LOCS_1 + [f"{BASE}/ventes/vente-696667/lot-90400001.html"]
    assert [e.lastmod for e in resultat.entrees] == ["2026-12-08", "2026-12-09", None, "2026-12-07"]
    assert [(f.profondeur, f.forme) for f in resultat.fichiers] == [
        (1, "sitemapindex"),
        (2, "urlset"),
        (2, "urlset"),
    ]
    # L'adresse d'un autre hôte est écartée et comptée : le sitemap annoncé, puis le `<loc>` d'`items-2`.
    assert resultat.hors_hotes == 2
    assert resultat.hors_hotes_par_hote == {"autre.test": 2}
    assert resultat.motifs == []
    assert resultat.avec_lastmod == 3


def test_un_urlset_lu_directement_sans_index():
    resultat, reseau = lire({ITEMS_1: corpus("sitemap.items-1.xml")}, depart=ITEMS_1)
    assert reseau.demandes == [ITEMS_1]
    assert [e.adresse for e in resultat.entrees] == LOCS_1
    assert [(f.profondeur, f.forme) for f in resultat.fichiers] == [(1, "urlset")]


def test_gzip_se_lit_et_decompresser_est_promis():
    corps = corpus("sitemap.items-1.xml")
    resultat, _ = lire({ITEMS_1: gzip.compress(corps)}, depart=ITEMS_1)
    assert [e.adresse for e in resultat.entrees] == LOCS_1  # reconnu à l'en-tête, pas au nom
    assert resultat.motifs == []
    # `decompresser` promis pour un projet qui lit les octets lui-même : mêmes octets, aucun motif.
    octets, motif = api.decompresser(gzip.compress(corps))
    assert (octets, motif) == (corps, None)


def test_le_meme_fichier_annonce_deux_fois_n_est_lu_qu_une_fois():
    resultat, reseau = lire(
        {INDEX: index_de(ITEMS_1, ITEMS_1), ITEMS_1: corpus("sitemap.items-1.xml")},
        depart=INDEX,
    )
    assert reseau.demandes == [INDEX, ITEMS_1]  # le doublon n'est pas redemandé
    assert [e.adresse for e in resultat.entrees] == LOCS_1
    assert len(resultat.fichiers) == 2


def test_la_profondeur_d_un_index_est_bornee_a_trois():
    quatrieme = f"{BASE}/sitemap.profond-4.xml"
    resultat, reseau = lire(
        {
            INDEX: index_de(f"{BASE}/sitemap.profond-2.xml"),
            f"{BASE}/sitemap.profond-2.xml": index_de(f"{BASE}/sitemap.profond-3.xml"),
            f"{BASE}/sitemap.profond-3.xml": index_de(quatrieme),
            quatrieme: corpus("sitemap.items-1.xml"),
        },
        depart=INDEX,
    )
    assert reseau.demandes == [INDEX, f"{BASE}/sitemap.profond-2.xml", f"{BASE}/sitemap.profond-3.xml"]
    assert resultat.entrees == []  # le quatrième niveau n'est jamais lu
    assert resultat.fichiers[-1].motif == "index imbriqué sur plus de 3 niveaux : sitemaps enfants non lus"
