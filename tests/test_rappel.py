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


def test_un_lien_page_suivante_ecrit_avec_une_fleche_est_suivi():
    from parsel import Selector

    from wisp.sans_recette import lien_page_suivante

    html = (PAGES / "web-scraping-dev-produits.html").read_text(encoding="utf-8")
    base = "https://web-scraping.dev/products"
    assert lien_page_suivante(Selector(text=html).root, base) == "https://web-scraping.dev/products?page=2"
    # un retour en arrière (« < ») n'est jamais la page suivante
    arriere = '<div><a href="/p?page=1">&lt;</a><a href="/p?page=3">&raquo;</a></div>'
    assert lien_page_suivante(Selector(text=arriere).root, "https://x.test/p?page=2") == "https://x.test/p?page=3"
    assert lien_page_suivante(Selector(text='<a href="/p?page=1">&lt;</a>').root, "https://x.test/p?page=2") is None


def test_la_recette_des_produits_suit_les_pages():
    html = (PAGES / "web-scraping-dev-produits.html").read_text(encoding="utf-8")
    d = comprendre("titre, prix, lien et image de chaque produit")
    base = "https://web-scraping.dev/products"
    fab = fabriquer(
        Etape(1, Methode.M6, "x", adresse=base),
        d.champs,
        adresse=base,
        nom="produits",
        collection=d.collection,
        autorisation="test",
        lire=lambda adresse: Reponse(200, adresse, html, 1.0),
    )
    regle = fab.recette.pages["liste"].suivre
    assert regle, "la pagination n'est pas écrite dans la recette"
    # Le sélecteur ne désigne que le lien « suivant » : pas le « < » (qui renvoie à la page 1 déjà lue) ni les numéros.
    from parsel import Selector

    trouves = Selector(text=html).css(regle[0].liens)
    assert [a.attrib["href"] for a in trouves] == ["https://web-scraping.dev/products?page=2"]


def test_la_recette_des_oscars_passe_le_controle_de_qualite():
    exemple = recettes.lire(Path(__file__).parent.parent / "exemples" / "oscars-scrapethissite.yaml")
    corps = (PAGES / "oscars-annee.json").read_text(encoding="utf-8")
    adresse = "https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015"
    resultat = recettes.extraire(exemple, corps, adresse, "annee")
    lignes = [dict(e.donnees) for e in resultat.enregistrements]
    assert len(lignes) == 16 and sum(bool(ligne["meilleur_film"]) for ligne in lignes) == 1
    c = qualite.controler({"films": lignes}, qualite.specs_de_recette(exemple), hotes=("scrapethissite.com",))
    assert c.verdict != qualite.BLOQUE and len(c.retenues["films"]) == 16


ADRESSE_OSCARS = "https://exemple.test/oscars?ajax=true&year=2015"


def _profil_de_json(tmp_path, corps: str, statut: int = 200, type_contenu: str = "application/json"):
    import httpx

    from wisp.profil import profiler
    from wisp.robots_lecteur import LecteurRobots

    def robots(requete):
        return httpx.Response(200, text="User-agent: *\nAllow: /\n")

    def lire(adresse: str) -> Reponse:
        return Reponse(statut, adresse, corps, 5.0, entetes={"content-type": type_contenu})

    lecteur = LecteurRobots(["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(robots))
    return profiler(ADRESSE_OSCARS, lire, lecteur_robots=lecteur, champs=("titre", "nominations", "annee"))


def test_une_adresse_qui_repond_du_json_est_profilee_comme_une_api(tmp_path):
    from wisp.plan import dresser_plan

    profil = _profil_de_json(tmp_path, (PAGES / "oscars-annee.json").read_text(encoding="utf-8"))
    assert profil.recommandation == "api"
    assert profil.api_adresse == ADRESSE_OSCARS and profil.api_liste == "[*]"
    plan = dresser_plan(profil, ("titre", "nominations", "annee"))
    assert plan[0].methode is Methode.M1 and plan[0].adresse == ADRESSE_OSCARS and plan[0].liste == "[*]"
    assert "directement" in plan[0].raison


def test_une_page_html_n_est_pas_prise_pour_une_api(tmp_path):
    corps = "<html><body><p>" + "texte " * 200 + "</p></body></html>"
    profil = _profil_de_json(tmp_path, corps, type_contenu="text/html")
    assert profil.recommandation != "api" and profil.api is None


def test_un_json_sans_liste_ou_en_erreur_n_est_pas_une_api(tmp_path):
    assert _profil_de_json(tmp_path, '{"ok": true, "version": "1.2"}').recommandation != "api"
    assert _profil_de_json(tmp_path, '{"erreur": "interdit"}', statut=403).recommandation != "api"


def test_une_surface_isolee_hors_plage_reste_douteuse():
    spec = SpecCollection(champs=[SpecChamp("ref"), SpecChamp("surface_m2", "entier")], cle=("ref",))
    lignes = [{"ref": f"R{i}", "surface_m2": 40 + i % 20} for i in range(100)]
    lignes[9]["surface_m2"] = 250_000
    c = qualite.controler({"f": lignes}, {"f": spec}, hotes=("exemple.test",))
    assert c.chiffres["f"]["douteuses"] == 1
