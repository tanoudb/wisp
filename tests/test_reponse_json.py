"""Type de page `reponse: json` : le corps de la réponse est du JSON (pas du HTML), lu par `json: {bloc: "reponse"}` ;
liens à suivre lus dans le JSON ; contenu attendu (verdict `vide`) ; contrôle de la recette avec la clé fautive."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wisp.blocage import contenu_attendu_present, juger
from wisp.recettes import RecetteInvalide, contenu_json, extraire, lire_texte
from wisp.recettes import lire as lire_fichier

ADRESSE = "http://127.0.0.1:8765/api/citations?page=1"

RECETTE = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/api/citations?page=1', type: api}]
pages:
  api:
    url: '^/api/citations'
    reponse: json
    enregistrements:
      - collection: citations
        cle: id
        json: {bloc: "reponse", elements: "results[*]"}
        champs:
          id: {json: "id", format: entier}
          texte: {json: "texte"}
          auteur: {json: "auteur.nom"}
    suivre:
      - {json: "next", vers: api}
"""

PAGE_1 = {
    "results": [{"id": 1, "texte": "A", "auteur": {"nom": "Zoé"}}, {"id": 2, "texte": "B", "auteur": {"nom": "Jo"}}],
    "next": "/api/citations?page=2",
}


def recette(texte: str = RECETTE):
    return lire_texte(texte)


def lire(corps, adresse: str = ADRESSE, texte: str = RECETTE):
    return extraire(recette(texte), corps if isinstance(corps, str) else json.dumps(corps), adresse, "api")


def refus(ancien: str, nouveau: str) -> str:
    """Le message de refus d'une recette dont `ancien` est remplacé par `nouveau`."""
    assert ancien in RECETTE
    with pytest.raises(RecetteInvalide) as erreur:
        recette(RECETTE.replace(ancien, nouveau))
    return str(erreur.value)


# --- lecture -----------------------------------------------------------------------------------------


def test_les_enregistrements_se_lisent_dans_le_corps_json():
    resultat = lire(PAGE_1)
    assert resultat.conforme and resultat.alertes == []
    assert [e.donnees for e in resultat.enregistrements] == [
        {"id": 1, "texte": "A", "auteur": "Zoé"},
        {"id": 2, "texte": "B", "auteur": "Jo"},
    ]
    assert all(e.source == "json" for e in resultat.enregistrements)


def test_un_tableau_a_la_racine_se_lit_avec_elements_etoile():
    texte = RECETTE.replace('elements: "results[*]"', 'elements: "[*]"')
    resultat = lire(PAGE_1["results"], texte=texte)
    assert [e.cle for e in resultat.enregistrements] == [(1,), (2,)]


def test_un_corps_json_plus_gros_qu_une_page_html_se_lit_en_entier():
    gros = {"results": [{"id": i, "texte": "x" * 40, "auteur": {"nom": "n"}} for i in range(30_000)], "next": None}
    assert len(json.dumps(gros)) > 1_500_000
    assert len(lire(gros).enregistrements) == 30_000


def test_les_nombres_restent_des_nombres_et_les_hostiles_sont_ecartes():
    corps = '{"results": [{"id": 5, "texte": 1e400, "auteur": {"nom": "x"}}], "next": null}'
    resultat = lire(corps, texte=RECETTE.replace("texte: {json", "texte: {format: nombre, json"))
    assert resultat.enregistrements[0].donnees["id"] == 5 and resultat.enregistrements[0].donnees["texte"] is None
    assert any("non fini" in a for a in resultat.alertes)


# --- liens à suivre dans le JSON -------------------------------------------------------------------------


def test_le_lien_suivant_relatif_devient_une_adresse_absolue():
    resultat = lire(PAGE_1)
    assert [(lien.adresse, lien.type) for lien in resultat.liens] == [
        ("http://127.0.0.1:8765/api/citations?page=2", "api")
    ]


def test_le_lien_suivant_absolu_du_meme_hote_est_garde_sans_fragment():
    resultat = lire({**PAGE_1, "next": "http://127.0.0.1:8765/api/citations?page=2#haut"})
    assert [lien.adresse for lien in resultat.liens] == ["http://127.0.0.1:8765/api/citations?page=2"]


def test_le_lien_suivant_vers_un_autre_hote_est_ecarte_et_compte():
    resultat = lire({**PAGE_1, "next": "http://autre.test/api/citations?page=2"})
    assert resultat.liens == [] and resultat.hors_site == 1


@pytest.mark.parametrize("suivant", [None, "", "   "])
def test_pas_de_lien_suivant_en_fin_de_liste(suivant):
    resultat = lire({**PAGE_1, "next": suivant})
    assert resultat.liens == [] and resultat.hors_site == 0 and resultat.alertes == []


def test_un_lien_suivant_qui_n_est_pas_un_texte_est_une_alerte():
    resultat = lire({**PAGE_1, "next": {"page": 2}})
    assert resultat.liens == [] and any("next" in a and "pas un texte" in a for a in resultat.alertes)


def test_un_schema_non_http_n_est_pas_suivi():
    assert lire({**PAGE_1, "next": "javascript:alert(1)"}).liens == []
    assert lire({**PAGE_1, "next": "file:///etc/passwd"}).liens == []


def test_tous_les_liens_d_un_chemin_en_etoile_sont_suivis_une_fois():
    texte = RECETTE.replace('json: "next"', 'json: "pages[*]"')
    resultat = lire(
        {"results": PAGE_1["results"], "pages": ["/api/citations?page=2", "/api/citations?page=3"]}, texte=texte
    )
    assert [lien.adresse[-6:] for lien in resultat.liens] == ["page=2", "page=3"]


# --- contenu attendu : JSON valide avec au moins un élément ---------------------------------------------


@pytest.mark.parametrize(
    "corps",
    [
        '{"results": [',  # coupé
        "<html><body><p>Désolé</p></body></html>",  # du HTML à la place
        "",
        '{"results": [], "next": null}',  # JSON valide sans aucun élément
        '{"autre": [1]}',  # le chemin des éléments ne mène à rien
        '{"results": [NaN]}',  # constante hors JSON
    ],
)
def test_json_casse_ou_vide_est_non_conforme_avec_une_alerte(corps):
    resultat = lire(corps)
    assert not resultat.conforme and resultat.enregistrements == [] and resultat.alertes


def test_le_contenu_attendu_est_un_json_valide_avec_au_moins_un_element():
    present = contenu_json(recette().pages["api"])
    assert present(json.dumps(PAGE_1)) is True
    assert present('{"results": []}') is False
    assert present("pas du json") is False
    assert contenu_attendu_present(200, json.dumps(PAGE_1), None, present) is True
    assert contenu_attendu_present(200, '{"results": []}', None, present) is False


@pytest.mark.parametrize("corps", ['{"results": []}', "{casse", "<html><body>Désolé</body></html>", ""])
def test_le_verdict_est_vide_et_n_escalade_pas(corps):
    verdict = juger(200, {"content-type": "application/json"}, corps, contenu_json=contenu_json(recette().pages["api"]))
    assert verdict.etat == "vide" and not verdict.escalade
    assert "JSON" in verdict.motif


def test_le_verdict_est_ok_quand_le_json_donne_un_element():
    verdict = juger(
        200, {"content-type": "application/json"}, json.dumps(PAGE_1), contenu_json=contenu_json(recette().pages["api"])
    )
    assert verdict.etat == "ok"


def test_un_refus_signe_ou_un_defi_escaladent_toujours_et_un_403_muet_non():
    present = contenu_json(recette().pages["api"])
    # Plafond 6 : un 403 muet (aucun signe de protection) ne monte plus ; un refus signé monte toujours.
    assert not juger(403, {}, "<html><body>Forbidden</body></html>", contenu_json=present).escalade
    refus = "<html><head><title>Attention Required! | Cloudflare</title></head><body>Sorry</body></html>"
    assert juger(403, {}, refus, contenu_json=present).escalade
    defi = (
        "<html><head><title>Just a moment...</title></head><body>"
        '<form id="challenge-form" action="/x?__cf_chl_f_tk=zz"></form></body></html>'
    )
    verdict = juger(200, {}, defi, contenu_json=present)
    assert verdict.etat == "defi" and verdict.escalade


def test_un_type_html_garde_son_verdict_pour_un_corps_json():
    """Le comportement d'avant : une réponse JSON à un type HTML est des données, pas un blocage."""
    texte = RECETTE.replace("    reponse: json\n", "").replace(
        'json: {bloc: "reponse", elements: "results[*]"}', 'json: {bloc: "variable:data"}'
    )
    texte = texte.replace('      - {json: "next", vers: api}', '      - {liens: "a", vers: api}')
    present = contenu_json(recette(texte).pages["api"])
    assert juger(200, {"content-type": "application/json"}, '{"a": 1}', contenu_json=present).etat == "ok"


# --- contrôle de la recette : la clé fautive est nommée --------------------------------------------------


def test_requis_n_a_pas_de_sens_pour_reponse_json():
    message = refus("    reponse: json\n", "    reponse: json\n    requis: '.fiche'\n")
    assert "pages.api.requis" in message and "reponse" in message


def test_attendre_n_a_pas_de_sens_pour_reponse_json():
    assert "pages.api.attendre" in refus("    reponse: json\n", "    reponse: json\n    attendre: '.fiche'\n")


def test_reponse_inconnue_est_refusee_avec_la_cle():
    assert "pages.api.reponse" in refus("reponse: json", "reponse: xml")


def test_un_enregistrement_json_d_un_autre_bloc_est_refuse_dans_un_type_json():
    message = refus('bloc: "reponse"', 'bloc: "variable:data"')
    assert "pages.api.enregistrements[0].json.bloc" in message and "reponse" in message


def test_un_enregistrement_du_dom_est_refuse_dans_un_type_json():
    texte = RECETTE.replace('        json: {bloc: "reponse", elements: "results[*]"}\n', "")
    for champ in ('{json: "id", format: entier}', '{json: "texte"}', '{json: "auteur.nom"}'):
        texte = texte.replace(champ, '".x"')
    with pytest.raises(RecetteInvalide) as erreur:
        recette(texte)
    assert "pages.api.enregistrements[0]" in str(erreur.value) and "reponse: json" in str(erreur.value)


def test_un_champ_css_est_refuse_dans_un_type_json():
    message = refus('          texte: {json: "texte"}', '          texte: ".texte"')
    assert "texte" in message and "css" in message


def test_le_bloc_reponse_est_refuse_dans_un_type_html():
    message = refus("    reponse: json\n", "")
    assert "pages.api.enregistrements[0].json.bloc" in message and "reponse: json" in message


def test_suivre_par_liens_est_refuse_dans_un_type_json():
    message = refus('{json: "next", vers: api}', '{liens: "a.suivante", vers: api}')
    assert "pages.api.suivre[0].liens" in message and "reponse: json" in message


def test_suivre_par_json_est_refuse_dans_un_type_html():
    texte = RECETTE.replace("    reponse: json\n", "").replace(
        'json: {bloc: "reponse", elements: "results[*]"}', 'json: {bloc: "variable:data"}'
    )
    with pytest.raises(RecetteInvalide) as erreur:
        recette(texte)
    assert "pages.api.suivre[0].json" in str(erreur.value) and "reponse: json" in str(erreur.value)


def test_suivre_veut_liens_ou_json_mais_pas_les_deux_ni_aucun():
    assert "liens" in refus('{json: "next", vers: api}', "{vers: api}") and "json" in refus(
        '{json: "next", vers: api}', "{vers: api}"
    )
    message = refus('{json: "next", vers: api}', '{json: "next", liens: "a", vers: api}')
    assert "pages.api.suivre[0]" in message and "pas les deux" in message


def test_suivre_json_refuse_garder_si_et_un_chemin_illisible():
    assert "garder_si" in refus('{json: "next", vers: api}', '{json: "next", vers: api, garder_si: {contient: "x"}}')
    assert "pages.api.suivre[0].json" in refus('json: "next"', 'json: "a["')


def test_l_exemple_des_oscars_est_valide_et_lit_la_forme_de_l_api_reelle():
    """`exemples/oscars-scrapethissite.yaml` : six départs, un type `reponse: json`, le film primé en booléen."""
    exemple = lire_fichier(Path(__file__).parent.parent / "exemples" / "oscars-scrapethissite.yaml")
    assert len(exemple.depart) == 6 and exemple.pages["annee"].reponse == "json"
    corps = [
        {"title": "Spotlight  ", "year": 2015, "awards": 2, "nominations": 6, "best_picture": True},
        {"title": "Mad Max: Fury Road ", "year": 2015, "awards": 6, "nominations": 10},
    ]
    adresse = "https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015"
    resultat = extraire(exemple, json.dumps(corps), adresse, "annee")
    assert resultat.conforme and resultat.alertes == []
    assert [(e.donnees["titre"], e.donnees["annee"], e.donnees["meilleur_film"]) for e in resultat.enregistrements] == [
        ("Spotlight", 2015, True),
        ("Mad Max: Fury Road", 2015, False),
    ]
