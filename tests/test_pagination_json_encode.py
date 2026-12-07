"""Essais réels du 06/12, partie 2.e : la pagination d'une API dont le décalage ou le numéro de page est dans un
paramètre JSON encodé (`filters={"size":24,"from":0,"page":1,…}`) est reconnue, écrite dans la recette (`suite.dans`) et
suivie. Logique pure : aucune requête."""

from __future__ import annotations

import json
from urllib.parse import parse_qsl, quote, urlsplit

import pytest

from wisp.pagination import reconnaitre
from wisp.recettes import RecetteInvalide, extraire, lire_texte


def adresse(filtres: dict, *, autre: str = "&extensionType=extendedIfNoResult") -> str:
    return f"https://exemple.test/realEstateAds.json?filters={quote(json.dumps(filtres, separators=(',', ':')))}{autre}"


FILTRES = {"size": 24, "from": 0, "filterType": "buy", "page": 1, "zoneIds": ["-105270"]}
CORPS = {"realEstateAds": [{"id": i} for i in range(24)], "total": 61}


def test_un_decalage_dans_un_parametre_json_est_reconnu():
    suivi = reconnaitre(adresse(FILTRES), CORPS, 24)
    assert suivi is not None
    assert suivi.regle == {"suite": {"parametre": "filters", "dans": "from", "premier": 0, "pas": 24, "total": "total"}}
    assert "filters" in suivi.raison and "from" in suivi.raison


def test_un_numero_de_page_dans_un_parametre_json_est_reconnu_sans_decalage():
    filtres = {k: v for k, v in FILTRES.items() if k not in ("from", "size")}
    suivi = reconnaitre(adresse(filtres), {"realEstateAds": [{"id": 1}], "totalPages": 3}, 1)
    assert suivi is not None
    assert suivi.regle == {"suite": {"parametre": "filters", "dans": "page", "dernier": "totalPages"}}


def test_un_parametre_json_sans_signe_de_page_ne_donne_rien():
    assert reconnaitre(adresse({"filterType": "buy", "zoneIds": ["1"]}), CORPS, 24) is None


def test_un_parametre_qui_n_est_pas_du_json_ne_donne_rien():
    assert reconnaitre("https://exemple.test/api?filters=%7Bpas-du-json", CORPS, 24) is None


ENTETE = """recette: 1
nom: essai
hotes: [exemple.test]
depart: [{url: 'https://exemple.test/api', type: api}]
rythme: libre
pages:
  api:
    url: '^/'
    reponse: json
    enregistrements:
      - {collection: annonces, cle: id, json: {bloc: reponse, elements: "realEstateAds[*]"}, champs: {id: {json: id}}}
    suivre:
"""


def recette(suite: str):
    return lire_texte(ENTETE + f"      - {{suite: {suite}, vers: api}}\n")


def prochaine(depart: str, corps: dict, suite: str) -> list[str]:
    resultat = extraire(recette(suite), json.dumps(corps), depart, "api")
    return [lien.adresse for lien in resultat.liens]


def filtres_de(adr: str) -> dict:
    return json.loads(dict(parse_qsl(urlsplit(adr).query))["filters"])


DECALAGE = "{parametre: filters, dans: from, premier: 0, pas: 24, total: total}"


def test_la_regle_s_ecrit_et_se_relit_dans_une_recette():
    suite = recette(DECALAGE).pages["api"].suivre[0].suite
    assert suite.dans == "from" and suite.parametre == "filters"


@pytest.mark.parametrize(
    "mauvais",
    ["{parametre: filters, dans: 'a b', pas: 2}", "{parametre: filters, dans: from, jeton: nextPage}"],
)
def test_dans_mal_ecrit_est_refuse(mauvais):
    with pytest.raises(RecetteInvalide):
        recette(mauvais)


def test_la_suite_avance_le_decalage_dans_le_json_et_garde_le_reste():
    (suivante,) = prochaine(adresse(FILTRES), CORPS, DECALAGE)
    filtres = filtres_de(suivante)
    assert filtres["from"] == 24 and filtres["size"] == 24 and filtres["page"] == 1
    assert filtres["zoneIds"] == ["-105270"] and filtres["filterType"] == "buy"
    assert "extensionType=extendedIfNoResult" in suivante


def test_la_suite_s_arrete_au_total():
    (troisieme,) = prochaine(adresse({**FILTRES, "from": 24}), CORPS, DECALAGE)
    assert filtres_de(troisieme)["from"] == 48
    assert prochaine(adresse({**FILTRES, "from": 48}), CORPS, DECALAGE) == []  # 48 + 24 >= 61


def test_la_suite_par_numero_de_page_dans_le_json():
    suite = "{parametre: filters, dans: page, dernier: totalPages}"
    corps = {"realEstateAds": [{"id": 1}], "totalPages": 2}
    (suivante,) = prochaine(adresse({**FILTRES, "page": 1}), corps, suite)
    assert filtres_de(suivante)["page"] == 2
    assert prochaine(adresse({**FILTRES, "page": 2}), corps, suite) == []


def test_un_parametre_json_illisible_arrete_la_suite():
    assert prochaine("https://exemple.test/api?filters=%7Bcasse", CORPS, DECALAGE) == []
