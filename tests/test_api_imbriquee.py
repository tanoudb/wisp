"""Une API dont la liste n'est pas à la racine (`data.reviews.edges[*].node`, connexion GraphQL) est décrite comme une
source de données ; le corps d'un POST relevé par le navigateur est gardé ; `--cliquer` est refusé sans navigateur."""

from __future__ import annotations

import json

from wisp import cli
from wisp.api_json import decrire

NOEUDS = [
    {"rid": f"r{i}", "text": f"Un avis assez long numéro {i} sur le produit", "date": "2023-05-01"} for i in range(20)
]


def reponse_graphql(aretes: list[dict]) -> str:
    return json.dumps({"data": {"reviews": {"edges": aretes, "pageInfo": {"endCursor": "c20", "hasNextPage": True}}}})


def test_une_connexion_graphql_donne_le_chemin_des_noeuds():
    corps = reponse_graphql([{"node": n, "cursor": f"c{i}"} for i, n in enumerate(NOEUDS)])
    r = decrire("https://x.fr/api/graphql", "POST", 200, "application/json", corps, corps_requete='{"query": "q"}')
    assert r.donnees and r.elements == 20 and r.liste == "data.reviews.edges[*].node"
    assert r.cles == ("rid", "text", "date") and "rid" in r.champs
    assert r.corps_requete == '{"query": "q"}'


def test_une_liste_imbriquee_sans_noeud_garde_son_chemin():
    corps = json.dumps({"data": {"items": [dict(n) for n in NOEUDS]}})
    r = decrire("https://x.fr/api", "GET", 200, "application/json", corps)
    assert r.donnees and r.liste == "data.items[*]"


def test_une_reponse_sans_liste_d_objets_n_est_pas_un_jeu_de_donnees():
    corps = json.dumps({"data": {"user": {"nom": "Ada", "bio": "x" * 800}}})
    assert not decrire("https://x.fr/api", "GET", 200, "application/json", corps).donnees


def test_cliquer_demande_le_navigateur(capsys):
    code = cli.main(["texte de chaque avis", "https://exemple.fr/", "--cliquer", "button#plus"])
    assert code == cli.USAGE
    assert "--cliquer demande --navigateur" in capsys.readouterr().err
