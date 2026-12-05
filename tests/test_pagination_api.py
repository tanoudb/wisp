"""Pagination d'une API : la clé `suite` d'une règle `suivre` (page numérotée, décalage, curseur) et sa récolte de
bout en bout sur un faux site local (aucun réseau hors machine). Jamais de boucle sans fin."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.recettes import RecetteInvalide, extraire, lire_texte

ENTETE = """recette: 1
nom: essai
hotes: [localhost]
depart: [{url: 'http://localhost/api/lots?page=1', type: api}]
rythme: libre
pages:
  api:
    url: '^/api/lots'
    reponse: json
    enregistrements:
      - {collection: lots, cle: id, json: {bloc: reponse, elements: "items[*]"}, champs: {id: {json: id}}}
    suivre:
"""


def recette(suite: str):
    return lire_texte(ENTETE + f"      - {suite}\n")


def liens(suite: str, corps: dict, adresse: str = "http://localhost/api/lots?page=1") -> list[str]:
    resultat = extraire(recette(suite), json.dumps(corps), adresse, "api")
    return [lien.adresse for lien in resultat.liens]


LOT = [{"id": 1}, {"id": 2}]
PAGE = "{suite: {parametre: page, tant_que: has_next}, vers: api}"


# ── lecture d'une page : l'adresse suivante ────────────────────────────────────────────────────────────────────


def test_numero_de_page_suivant_tant_que_le_signe_de_fin_est_vrai():
    assert liens(PAGE, {"items": LOT, "has_next": True}) == ["http://localhost/api/lots?page=2"]


def test_le_signe_de_fin_faux_ou_absent_arrete():
    assert liens(PAGE, {"items": LOT, "has_next": False}) == []
    assert liens(PAGE, {"items": LOT}) == []


def test_un_lot_vide_arrete_meme_si_le_signe_dit_encore():
    """Une API qui répond des lots vides avec `has_next` vrai : la page vide n'ouvre pas de suite."""
    assert liens(PAGE, {"items": [], "has_next": True}) == []


def test_les_autres_parametres_de_l_adresse_sont_gardes():
    adresse = "http://localhost/api/lots?tri=nom&page=4&q=a%20b"
    assert liens(PAGE, {"items": LOT, "has_next": True}, adresse) == ["http://localhost/api/lots?tri=nom&page=5&q=a+b"]


def test_sans_parametre_dans_l_adresse_la_page_de_depart_compte():
    assert liens(PAGE, {"items": LOT, "has_next": True}, "http://localhost/api/lots") == [
        "http://localhost/api/lots?page=2"
    ]


def test_decalage_avance_du_pas_et_s_arrete_au_total():
    suite = "{suite: {parametre: offset, premier: 0, pas: 2, total: total}, vers: api}"
    base = "http://localhost/api/lots?limit=2"
    assert liens(suite, {"items": LOT, "total": 5}, base + "&offset=0") == [base + "&offset=2"]
    assert liens(suite, {"items": LOT, "total": 5}, base + "&offset=2") == [base + "&offset=4"]
    assert liens(suite, {"items": [{"id": 5}], "total": 5}, base + "&offset=4") == []


def test_dernier_numero_de_page_donne_par_le_corps():
    suite = "{suite: {parametre: page, dernier: pages}, vers: api}"
    assert liens(suite, {"items": LOT, "pages": 3}, "http://localhost/api/lots?page=2") == [
        "http://localhost/api/lots?page=3"
    ]
    assert liens(suite, {"items": LOT, "pages": 3}, "http://localhost/api/lots?page=3") == []


def test_curseur_du_corps_devient_le_parametre_suivant():
    suite = "{suite: {parametre: pageToken, jeton: nextPageToken}, vers: api}"
    assert liens(suite, {"items": LOT, "nextPageToken": "abc"}, "http://localhost/api/lots") == [
        "http://localhost/api/lots?pageToken=abc"
    ]
    assert liens(suite, {"items": LOT, "nextPageToken": None}, "http://localhost/api/lots?pageToken=abc") == []
    assert liens(suite, {"items": LOT, "nextPageToken": ""}, "http://localhost/api/lots?pageToken=abc") == []


def test_le_curseur_est_encode_dans_l_adresse():
    suite = "{suite: {parametre: c, jeton: next}, vers: api}"
    adresses = liens(suite, {"items": LOT, "next": "a&b=1 /é"}, "http://localhost/api/lots")
    assert adresses == ["http://localhost/api/lots?c=a%26b%3D1+%2F%C3%A9"]


def test_plafond_de_surete_sur_une_api_qui_ne_finit_jamais():
    assert liens(PAGE, {"items": LOT, "has_next": True}, "http://localhost/api/lots?page=1000") == []


# ── contrôle de format ─────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("suite", "morceau"),
    [
        ("{suite: {parametre: page}, liens: 'a', vers: api}", "un seul"),
        ("{suite: {parametre: page}, json: next, vers: api}", "un seul"),
        ("{suite: {parametre: page, pas: 0}, vers: api}", "pas"),
        ("{suite: {parametre: page, jeton: next, pas: 5}, vers: api}", "jeton"),
        ("{suite: {parametre: page, dernier: n, total: m}, vers: api}", "un seul"),
        ("{suite: {parametre: 'a b'}, vers: api}", "parametre"),
        ("{suite: {parametre: page, tant_que: 'a[['}, vers: api}", "tant_que"),
    ],
)
def test_une_suite_mal_ecrite_est_refusee(suite, morceau):
    with pytest.raises(RecetteInvalide) as erreur:
        recette(suite)
    assert morceau in str(erreur.value)


SUITE_HTML = """recette: 1
nom: essai
hotes: [localhost]
depart: [{{url: 'http://localhost/', type: liste}}]
pages:
  liste:
    url: '^/'
    suivre:
      - {{suite: {suite}, vers: liste}}
"""


def test_une_suite_numerique_sur_une_page_html_est_permise():
    assert lire_texte(SUITE_HTML.format(suite="{parametre: page}")).pages["liste"].suivre[0].suite is not None


@pytest.mark.parametrize(
    "suite", ["{parametre: page, jeton: next}", "{parametre: page, total: n}", "{parametre: page, dernier: n}"]
)
def test_une_suite_qui_lit_du_json_sur_une_page_html_est_refusee(suite):
    with pytest.raises(RecetteInvalide) as erreur:
        lire_texte(SUITE_HTML.format(suite=suite))
    assert "reponse: json" in str(erreur.value)


# ── la récolte entière, sur un faux site ───────────────────────────────────────────────────────────────────────

RECETTE = """recette: 1
nom: lots
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{racine}/api/lots?mode={mode}{debut}', type: api}}]
rythme: libre
{bornes}
pages:
  api:
    url: '^/api/lots'
    reponse: json
    enregistrements:
      - collection: lots
        cle: id
        json: {{bloc: reponse, elements: "items[*]"}}
        champs: {{id: {{json: id, format: entier}}}}
    suivre:
      - {suite}
"""

SUITES = {
    "page": ("{suite: {parametre: page, tant_que: has_next}, vers: api}", "&page=1"),
    "decalage": ("{suite: {parametre: offset, premier: 0, pas: 4, total: total}, vers: api}", "&offset=0&limit=4"),
    "jeton": ("{suite: {parametre: curseur, jeton: suivant}, vers: api}", ""),
    "dernier": ("{suite: {parametre: page, dernier: pages}, vers: api}", "&page=1"),
    "vide_suivi": ("{suite: {parametre: page, tant_que: has_next}, vers: api}", "&page=1"),
    "toujours": ("{suite: {parametre: page, tant_que: has_next}, vers: api}", "&page=1"),
}


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def recolter(tmp_path: Path, site: SiteFactice, mode: str, bornes: str = "") -> list[int]:
    suite, debut = SUITES[mode]
    texte = RECETTE.format(racine=site.racine, mode=mode, debut=debut, suite=suite, bornes=bornes)
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(texte, encoding="utf-8")
    cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "sortie")])
    chemin = tmp_path / "sortie" / "passe-001" / "lots.jsonl"
    return [json.loads(ligne)["id"] for ligne in chemin.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("mode", ["page", "decalage", "jeton", "dernier"])
def test_chaque_forme_de_suite_lit_les_dix_elements(tmp_path, site, mode):
    assert sorted(recolter(tmp_path, site, mode)) == list(range(1, 11))


def test_des_lots_vides_avec_has_next_vrai_s_arretent(tmp_path, site):
    assert sorted(recolter(tmp_path, site, "vide_suivi")) == list(range(1, 11))
    assert len([r for r in site.requetes if r.startswith("/api/lots")]) <= 5


def test_une_api_qui_rend_toujours_la_meme_page_est_bornee_par_pages_max(tmp_path, site):
    ids = recolter(tmp_path, site, "toujours", bornes="bornes: {pages_max: 6}")
    assert len([r for r in site.requetes if r.startswith("/api/lots")]) == 6
    assert sorted(set(ids)) == [1, 2, 3, 4]  # les mêmes éléments, jamais comptés deux fois (clé id)
