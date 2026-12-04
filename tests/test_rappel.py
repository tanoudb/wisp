"""Le rappel : aucun enregistrement réel ne se perd entre la page et la sortie (pages enregistrées, sans réseau).

Causes trouvées sur le banc des sites d'entraînement : (1) une clé de dédoublonnage qui contient un champ parfois
illisible (la surface d'un pays écrite « 1.4E7 ») : la ligne est ignorée ; (2) une plage de bon sens faite pour des
logements (surface ≤ 10 000) qui écarte les grands pays, dont la surface médiane la dépasse.
"""

from __future__ import annotations

from pathlib import Path

from wisp import qualite, recettes
from wisp.demande import comprendre
from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.qualite import SpecChamp, SpecCollection

PAGES = Path(__file__).parent / "pages_reelles"
ADRESSE = "https://www.scrapethissite.com/pages/simple/"
DEMANDE = "nom, capitale, population et superficie de chaque pays"


def _fabriquer_pays():
    html = (PAGES / "pays-liste.html").read_text(encoding="utf-8")
    d = comprendre(DEMANDE)
    fab = fabriquer(
        Etape(1, Methode.M6, "x", adresse=ADRESSE),
        d.champs,
        adresse=ADRESSE,
        nom="pays",
        collection=d.collection,
        autorisation="test",
        lire=lambda adresse: Reponse(200, adresse, html, 1.0),
    )
    return fab, d, html


def test_la_cle_ne_contient_pas_un_champ_parfois_illisible():
    fab, _, _ = _fabriquer_pays()
    cle = fab.recette.pages["liste"].enregistrements[0].cle
    assert "superficie" not in cle and "surface" not in cle
    assert "nom" in cle


def test_les_250_pays_sont_lus_par_la_recette_fabriquee():
    fab, _, html = _fabriquer_pays()
    resultat = recettes.extraire(fab.recette, html, ADRESSE, "liste")
    assert len(resultat.enregistrements) == 250


def test_de_grands_pays_ne_sont_pas_des_valeurs_douteuses():
    fab, d, html = _fabriquer_pays()
    resultat = recettes.extraire(fab.recette, html, ADRESSE, "liste")
    lignes = [dict(e.donnees) for e in resultat.enregistrements]
    spec = SpecCollection(champs=d.champs, cle=tuple(fab.recette.pages["liste"].enregistrements[0].cle))
    c = qualite.controler({d.collection: lignes}, {d.collection: spec}, hotes=("scrapethissite.com",))
    assert c.chiffres[d.collection]["douteuses"] == 0
    assert len(c.retenues[d.collection]) == 250


def test_une_surface_isolee_hors_plage_reste_douteuse():
    spec = SpecCollection(champs=[SpecChamp("ref"), SpecChamp("surface_m2", "entier")], cle=("ref",))
    lignes = [{"ref": f"R{i}", "surface_m2": 40 + i % 20} for i in range(100)]
    lignes[9]["surface_m2"] = 250_000
    c = qualite.controler({"f": lignes}, {"f": spec}, hotes=("exemple.test",))
    assert c.chiffres["f"]["douteuses"] == 1
