"""M3 : une API en POST JSON (GraphQL) dont la page suivante se demande avec un curseur ou un numéro de page placé
dans le corps. La fabrique relève la variable de page dans le corps relevé, vérifie la suite sur la page suivante, et
écrit dans la recette `post.variable` (où mettre la valeur) et `suivre: suite` (d'où elle vient). Faux site local."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from banc_methodes import Cas, Serveur

from wisp import cli
from wisp.demande import comprendre
from wisp.fabrique import Infabricable, fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.recettes import RecetteInvalide, lire_texte

AVIS = [{"rid": f"r{i}", "text": f"Très bon produit numéro {i}", "date": f"2023-05-{i:02d}"} for i in range(1, 26)]
REQUETE = "query GetReviews($first: Int, $after: String) { reviews(first: $first, after: $after) { edges { node { rid text date } cursor } pageInfo { endCursor hasNextPage } } }"  # noqa: E501
HTML = '<html><head><title>Avis</title></head><body><div id="reviews"></div></body></html>'


def reponse_graphql(corps: str, taille: int = 10) -> tuple[int, str, str]:
    """Le serveur GraphQL des avis : `after` est le curseur de la dernière arête déjà lue (« c<n> »), vide au début."""
    variables = json.loads(corps)["variables"]
    apres = variables.get("after") or ""
    debut = int(apres[1:]) if apres else 0
    lot = AVIS[debut : debut + int(variables.get("first", taille))]
    fin = debut + len(lot)
    aretes = [{"node": noeud, "cursor": f"c{debut + i + 1}"} for i, noeud in enumerate(lot)]
    donnees = {
        "data": {"reviews": {"edges": aretes, "pageInfo": {"endCursor": f"c{fin}", "hasNextPage": fin < len(AVIS)}}}
    }
    return 200, "application/json", json.dumps(donnees)


def reponse_par_page(corps: str) -> tuple[int, str, str]:
    """Une API qui se pagine par un numéro de page dans le corps (`page`), avec un drapeau de fin."""
    page = int(json.loads(corps)["page"])
    lot = AVIS[(page - 1) * 10 : page * 10]
    return 200, "application/json", json.dumps({"hasNext": page * 10 < len(AVIS), "items": lot})


def site(racine: str, forme: str = "curseur") -> Cas:
    route = reponse_graphql if forme == "curseur" else reponse_par_page
    return Cas(f"post_{forme}", "M3", {("GET", "/reviews"): (200, "text/html", HTML), ("POST", "/api/graphql"): route})


def corps_curseur(apres: str = "") -> str:
    return json.dumps({"query": REQUETE, "variables": {"first": 10, "after": apres}})


def poster(serveur: Serveur):
    """L'accès POST de la fabrique : le vrai serveur local, une requête à la fois."""
    import httpx

    def post(adresse: str, corps: str) -> Reponse:
        r = httpx.post(adresse, content=corps, headers={"Content-Type": "application/json"}, timeout=10)
        return Reponse(r.status_code, adresse, r.text, 1.0, None, {"content-type": r.headers["content-type"]})

    return post


def fabriquer_m3(serveur: Serveur, corps: str, forme: str = "curseur", champs: str = "texte et date de chaque avis"):
    demande = comprendre(champs)
    adresse = f"{serveur.racine}/api/graphql"
    etape = Etape(1, Methode.M3, "api POST", adresse=adresse, liste=None, corps=corps)
    return fabriquer(
        etape, demande.champs, adresse=f"{serveur.racine}/reviews", nom="avis", collection=demande.collection,
        autorisation="test", lire=lambda a: Reponse(404, a, "", 1.0), post=poster(serveur),
    )  # fmt: skip


def test_la_fabrique_ecrit_le_post_pagine_par_curseur():
    with Serveur(site) as serveur:
        fab = fabriquer_m3(serveur, corps_curseur())
    page = fab.recette.pages["api"]
    assert fab.methode is Methode.M3 and fab.recette.moteur == "http"
    assert page.post is not None and page.post.variable is not None
    assert page.post.variable.chemin == "variables.after"
    suite = page.suivre[0].suite
    assert suite is not None and suite.parametre == page.post.variable.parametre
    assert suite.jeton == "data.reviews.pageInfo.endCursor" and suite.tant_que == "data.reviews.pageInfo.hasNextPage"
    assert any("suite" in a for a in fab.avertissements)


def test_le_post_pagine_lit_tous_les_avis_sans_requete_en_trop(tmp_path):
    with Serveur(site) as serveur:
        fab = fabriquer_m3(serveur, corps_curseur())
        recette = tmp_path / "recette.yaml"
        recette.write_text(fab.texte, encoding="utf-8")
        avant = len(serveur.requetes)
        code = cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s"), "--sans-memoire"])
        posts = [c for m, c in serveur.requetes[avant:] if m == "POST"]
    assert code == 0
    lignes = [
        json.loads(ligne)
        for ligne in next((tmp_path / "s").glob("passe-*/avis.jsonl")).read_text(encoding="utf-8").splitlines()
    ]
    assert sorted(ligne["texte"] for ligne in lignes) == sorted(a["text"] for a in AVIS)
    assert len(posts) == 3  # 10 + 10 + 5 : le drapeau de fin évite le quatrième POST


def test_une_variable_de_page_numerique_est_ecrite_en_nombre():
    with Serveur(lambda r: site(r, "page")) as serveur:
        fab = fabriquer_m3(serveur, json.dumps({"page": 1}), "page", "texte et date de chaque avis")
    variable = fab.recette.pages["api"].post.variable
    assert variable.chemin == "page"
    assert fab.recette.pages["api"].suivre[0].suite.tant_que == "hasNext"


def test_un_corps_sans_variable_de_page_ne_lit_qu_une_page_et_le_dit():
    with Serveur(site) as serveur:
        corps = json.dumps({"query": REQUETE, "variables": {"first": 10}})  # pas de `after`
        fab = fabriquer_m3(serveur, corps)
    assert fab.recette.pages["api"].post.variable is None
    assert any("une seule page" in a for a in fab.avertissements)


def test_une_variable_qui_ne_change_pas_la_page_n_est_pas_ecrite():
    """Le corps porte un paramètre de page que le site ignore : la page suivante répète la première, la règle tombe."""

    def toujours_la_meme(racine: str) -> Cas:
        def route(corps: str) -> tuple[int, str, str]:
            return reponse_par_page(json.dumps({"page": 1}))

        return Cas("post_fixe", "M3", {("POST", "/api/graphql"): route})

    with Serveur(toujours_la_meme) as serveur:
        fab = fabriquer_m3(serveur, json.dumps({"page": 1}))
    assert fab.recette.pages["api"].post.variable is None


BASE = {
    "recette": 1,
    "nom": "x",
    "autorisation": "test",
    "moteur": "http",
    "hotes": ["api.exemple.com"],
    "depart": [{"url": "https://api.exemple.com/g", "type": "api"}],
}


def recette_post(post: dict[str, Any], suivre: list[dict[str, Any]] | None = None) -> str:
    import yaml

    page: dict[str, Any] = {
        "url": "^/g",
        "reponse": "json",
        "post": post,
        "enregistrements": [{"collection": "avis", "cle": "id", "json": {"bloc": "reponse", "elements": "[*]"},
                             "champs": {"id": {"json": "id"}}}],
    }  # fmt: skip
    if suivre:
        page["suivre"] = suivre
    return yaml.safe_dump({**BASE, "pages": {"api": page}})


def test_la_variable_doit_etre_dans_le_corps():
    lire_texte(recette_post({"corps": {"v": {"after": ""}}, "variable": {"chemin": "v.after", "parametre": "_s"}}), "t")
    with pytest.raises(RecetteInvalide, match="variable"):
        lire_texte(recette_post({"corps": {"v": {}}, "variable": {"chemin": "v.after", "parametre": "_s"}}), "t")


def test_la_variable_est_refusee_sans_corps_objet():
    with pytest.raises(RecetteInvalide, match="variable"):
        lire_texte(recette_post({"corps": [1, 2], "variable": {"chemin": "a", "parametre": "_s"}}), "t")


def test_infabricable_sans_acces_post():
    demande = comprendre("texte et date de chaque avis")
    etape = Etape(1, Methode.M3, "api POST", adresse="http://127.0.0.1:1/api/graphql", corps=corps_curseur())
    with pytest.raises(Infabricable, match="POST"):
        fabriquer(etape, demande.champs, adresse="http://127.0.0.1:1/", nom="avis", collection="avis",
                  autorisation="t", lire=lambda a: Reponse(404, a, "", 1.0))  # fmt: skip


def test_le_post_sans_corps_est_lu_et_un_corps_texte_vide_est_refuse():
    r = lire_texte(recette_post({}), "t")
    assert r.pages["api"].post is not None and r.pages["api"].post.corps is None
    with pytest.raises(RecetteInvalide):
        lire_texte(recette_post({"corps": ""}), "t")


def site_sans_corps(racine: str) -> Cas:
    """Une API en POST sans corps (Viagogo, 18/12) : le site ne répond le JSON qu'à un POST **sans corps** ; l'objet
    vide `{}` envoyé en JSON rend la page HTML (mesuré sur le site le 18/12)."""
    lignes = [
        {"eventId": f"e{i}", "formattedDate": f"{i:02d}/03/2027", "url": f"{racine}/Billets/E-{i}"}
        for i in range(1, 21)
    ]

    def table(corps: str) -> tuple[int, str, str]:
        if corps != "":
            return 200, "text/html", HTML  # l'objet vide `{}` en JSON rend la page HTML (mesuré)
        return 200, "application/json", json.dumps({"performerEventTableRows": lignes})

    return Cas("post_sans_corps", "M3", {("GET", "/Billets"): (200, "text/html", HTML), ("POST", "/api/table"): table})


def fabriquer_m3_sans_corps(serveur: Serveur) -> tuple[Any, list[str]]:
    """La fabrique d'un POST sans corps relevé : le plan écrit `post: {}` (aucun corps), jamais l'objet vide `{}`."""
    recus: list[str] = []

    def post(adresse: str, corps: str) -> Reponse:
        recus.append(corps)
        r = httpx.post(adresse, content=corps, headers={"Content-Type": "application/json"}, timeout=10)
        return Reponse(r.status_code, adresse, r.text, 1.0, None, {"content-type": r.headers["content-type"]})

    demande = comprendre("date et lien de chaque billet")
    etape = Etape(
        1,
        Methode.M3,
        "api POST sans corps",
        adresse=f"{serveur.racine}/api/table?method=GetPerformerSeoTableRows",
        liste="performerEventTableRows[*]",
        corps="",
    )
    fab = fabriquer(
        etape,
        demande.champs,
        adresse=f"{serveur.racine}/Billets",
        nom="billets",
        collection=demande.collection,
        autorisation="test",
        lire=lambda a: Reponse(404, a, "", 1.0),
        post=post,
    )
    return fab, recus


def test_un_post_sans_corps_ecrit_post_sans_corps_et_jamais_l_objet_vide():
    """M3 sans corps relevé : la recette porte `post: {}` (aucun corps) et le POST part sans corps (`""`) ; l'objet
    vide `{}` en JSON rendrait la page HTML, le faux site le refuse pour le JSON."""
    with Serveur(site_sans_corps) as serveur:
        fab, recus = fabriquer_m3_sans_corps(serveur)
    page = fab.recette.pages["api"]
    assert page.post is not None and page.post.corps is None and page.post.variable is None
    assert fab.methode is Methode.M3 and fab.recette.moteur == "http"
    assert recus and set(recus) == {""}
    assert "post: {}" in fab.texte
    champs = page.enregistrements[0].champs
    assert champs["date"].chemin_json == "formattedDate" and champs["lien"].chemin_json == "url"
    assert any("une seule page" in a for a in fab.avertissements)


def test_la_recette_du_post_sans_corps_relit_les_20_lignes(tmp_path):
    with Serveur(site_sans_corps) as serveur:
        fab, _ = fabriquer_m3_sans_corps(serveur)
        recette = tmp_path / "recette.yaml"
        recette.write_text(fab.texte, encoding="utf-8")
        code = cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s"), "--sans-memoire"])
    assert code == 0
    lignes = [
        json.loads(ligne)
        for ligne in next((tmp_path / "s").glob("passe-*/billets.jsonl")).read_text(encoding="utf-8").splitlines()
    ]
    assert len(lignes) == 20
    assert lignes[0]["date"] == "01/03/2027" and lignes[0]["lien"].endswith("/Billets/E-1")
