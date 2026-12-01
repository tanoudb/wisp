"""Enregistrements lus dans un bloc JSON de la page (`json:`), contrôle de la recette, `_source`, contenu attendu."""

import pytest

from wisp.blocage import contenu_attendu_present, juger
from wisp.recettes import RecetteInvalide, contenu_json, extraire, lire_texte

ADRESSE = "http://127.0.0.1:8765/liste#haut"

MODELE = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:8765/liste', type: liste}}]
pages:
  liste:
    url: '^/liste'
{requis}    enregistrements:
      - collection: citations
        cle: texte
{json}        champs:
{champs}
"""

SOURCE = '        json: {bloc: "variable:data", elements: "[*]"}\n'
CHAMPS = """          texte: {json: "text"}
          auteur: {json: "author.name"}
          etiquettes: {json: "tags[*]", tous: true}"""

DONNEES = (
    '[{"text": "A", "author": {"name": "Zoé"}, "tags": ["x", "y"]},'
    ' {"text": "B", "author": {"name": "Jo"}, "tags": []}]'
)


def texte_recette(source=SOURCE, champs=CHAMPS, requis=""):
    return MODELE.format(json=source, champs=champs, requis=requis)


def recette(**kw):
    return lire_texte(texte_recette(**kw))


def lire(html, **kw):
    return extraire(recette(**kw), html, ADRESSE, "liste")


def page(script):
    return f"<html><body><p>Liste</p><script>{script}</script></body></html>"


def refus(**kw):
    with pytest.raises(RecetteInvalide) as erreur:
        recette(**kw)
    return str(erreur.value)


# --- lecture -----------------------------------------------------------------------------------------


def test_un_enregistrement_par_element_du_bloc():
    resultat = lire(page(f"var data = {DONNEES};"))
    assert [e.donnees for e in resultat.enregistrements] == [
        {"texte": "A", "auteur": "Zoé", "etiquettes": ["x", "y"]},
        {"texte": "B", "auteur": "Jo", "etiquettes": []},
    ]
    assert [e.cle for e in resultat.enregistrements] == [("A",), ("B",)]
    assert all(e.source == "json" for e in resultat.enregistrements)
    assert resultat.alertes == []


def test_un_enregistrement_du_dom_a_pour_source_dom():
    texte = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/liste', type: liste}]
pages: {liste: {url: '^/liste', enregistrements: [{collection: c, cle: t, champs: {t: "p"}}]}}
"""
    resultat = extraire(lire_texte(texte), "<p>Un</p>", ADRESSE, "liste")
    assert [e.source for e in resultat.enregistrements] == ["dom"]


def test_sans_elements_le_bloc_est_l_enregistrement():
    html = page('window.__ETAT__ = {"text": "A", "author": {"name": "Zoé"}, "tags": ["t"]};')
    resultat = lire(html, source='        json: {bloc: "etat:__ETAT__"}\n')
    assert [e.donnees["auteur"] for e in resultat.enregistrements] == ["Zoé"]


def test_les_quatre_formes_donnent_les_memes_enregistrements():
    un = '{"text": "A", "author": {"name": "Zoé"}, "tags": ["x", "y"]}'
    pages = {
        "ld+json": f'<script type="application/ld+json">{un}</script>',
        "next_data": f'<script id="__NEXT_DATA__" type="application/json">{un}</script>',
        "etat:S": f"<script>window.S = {un};</script>",
        "variable:v": f"<script>var v = {un};</script>",
    }
    for bloc, html in pages.items():
        elements = ', elements: "[*]"' if bloc == "ld+json" else ""
        source = f'        json: {{bloc: "{bloc}"{elements}}}\n'
        resultat = lire(f"<html><body>{html}</body></html>", source=source)
        assert [e.donnees["texte"] for e in resultat.enregistrements] == ["A"], bloc


def test_format_motif_correspondance_et_vide_si_s_appliquent_comme_au_dom():
    donnees = '[{"id": "n° 12", "p": "£51.77", "note": "Three", "ville": "n/a", "q": 7, "r": 2.5, "ok": true}]'
    champs = """          texte: {json: "id", motif: 'n° (\\d+)', format: entier}
          prix: {json: "p", format: nombre, decimale: point}
          note: {json: "note", correspondance: {One: 1, Three: 3}, format: entier}
          ville: {json: "ville", vide_si: ["n/a"]}
          q: {json: "q"}
          r: {json: "r", format: nombre}
          ok: {json: "ok"}
          q_entier: {json: "q", format: entier}
          q_texte: {json: "q", motif: '(\\d)'}
          absent: {json: "n.existe.pas"}"""
    resultat = lire(page(f"var data = {donnees};"), champs=champs)
    assert resultat.alertes == []
    assert resultat.enregistrements[0].donnees == {
        "texte": 12,
        "prix": 51.77,
        "note": 3,
        "ville": None,
        "q": 7,  # un nombre JSON reste un nombre quand rien ne le transforme
        "r": 2.5,
        "ok": True,
        "q_entier": 7,
        "q_texte": "7",
        "absent": None,
    }
    assert isinstance(resultat.enregistrements[0].donnees["q"], int)


def test_entier_refuse_un_nombre_a_virgule():
    champs = '          texte: {json: "t"}\n          n: {json: "n", format: entier}'
    resultat = lire(page('var data = [{"t": "a", "n": 2.5}, {"t": "b", "n": 3.0}];'), champs=champs)
    assert [e.donnees["n"] for e in resultat.enregistrements] == [None, 3]
    assert any("« n »" in a for a in resultat.alertes)


def test_present_et_adresse_page_dans_un_enregistrement_json():
    champs = """          texte: {json: "text"}
          a_des_tags: {json: "tags[0]", present: true}
          page: {adresse_page: true}"""
    resultat = lire(page(f"var data = {DONNEES};"), champs=champs)
    assert [(e.donnees["a_des_tags"], e.donnees["page"]) for e in resultat.enregistrements] == [
        (True, "http://127.0.0.1:8765/liste"),
        (False, "http://127.0.0.1:8765/liste"),
    ]


def test_lien_dans_un_champ_json():
    champs = '          texte: {json: "text"}\n          lien: {json: "u", lien: true}'
    resultat = lire(page('var data = [{"text": "A", "u": "/a/1#x"}];'), champs=champs)
    assert resultat.enregistrements[0].donnees["lien"] == "http://127.0.0.1:8765/a/1"


def test_valeur_non_scalaire_alerte():
    champs = '          texte: {json: "text"}\n          auteur: {json: "author"}'
    resultat = lire(page(f"var data = {DONNEES};"), champs=champs)
    assert [e.donnees["auteur"] for e in resultat.enregistrements] == [None, None]
    assert any("auteur" in a and "objet ou une liste" in a for a in resultat.alertes)


def test_cle_sans_valeur_ignore_l_enregistrement_avec_alerte():
    resultat = lire(page('var data = [{"text": "A"}, {"autre": 1}];'), champs='          texte: {json: "text"}')
    assert [e.donnees["texte"] for e in resultat.enregistrements] == ["A"]
    assert any("clé « texte » sans valeur" in a for a in resultat.alertes)


def test_bloc_absent_alerte_et_rien_n_est_lu():
    resultat = lire("<html><body><p>Rien</p></body></html>")
    assert resultat.enregistrements == []
    assert any("variable:data" in a and "absent" in a for a in resultat.alertes)


def test_bloc_casse_alerte_avec_le_motif():
    resultat = lire(page("var data = [undefined];"))
    assert resultat.enregistrements == []
    assert any("variable:data" in a and "undefined" in a for a in resultat.alertes)


def test_bloc_trouve_sans_element_alerte():
    resultat = lire(page("var data = [];"))
    assert resultat.enregistrements == []
    assert any("aucun élément" in a for a in resultat.alertes)


# --- contrôle de la recette ---------------------------------------------------------------------------


def test_champ_json_dans_un_enregistrement_du_dom_est_refuse_avec_la_cle():
    message = refus(source="", champs='          texte: {json: "text"}')
    assert "champ « texte »" in message and "json" in message


def test_champ_css_dans_un_enregistrement_json_est_refuse_avec_la_cle():
    message = refus(champs='          texte: {json: "text"}\n          auteur: "small.author"')
    assert "champ « auteur »" in message and "json" in message


def test_json_avec_lignes_ou_similaires_est_refuse():
    for ligne in ('        lignes: "tr"\n', '        similaires: ".q"\n'):
        assert "json" in refus(source=SOURCE + ligne)


def test_champ_json_ne_se_combine_pas():
    for autre in (
        'css: "p"',
        'attribut: "href"',
        "colonne: 1",
        "adresse: '(\\d+)'",
        "adaptatif: true",
        "adresse_page: true",
    ):
        message = refus(champs=f'          texte: {{json: "text", {autre}}}')
        assert "json ne se combine pas avec" in message, autre


def test_bloc_et_chemins_invalides_refuses_avec_leur_chemin():
    assert "json.bloc" in refus(source='        json: {bloc: "variable:"}\n')
    assert "elements" in refus(source='        json: {bloc: "variable:data", elements: "a["}\n')
    message = refus(champs='          texte: {json: "a..b"}')
    assert "champs.texte.json" in message
    assert "clé inconnue" in refus(source='        json: {bloc: "variable:data", chose: 1}\n')


def test_json_sans_bloc_est_refuse():
    assert "bloc" in refus(source='        json: {elements: "[*]"}\n')


# --- contenu attendu : le bloc JSON ---------------------------------------------------------------------

COQUILLE = '<html><head><script src="/app.js"></script></head><body><div id="root"></div></body></html>'


def test_contenu_json_dit_si_le_bloc_donne_un_element():
    verifier = contenu_json(recette().pages["liste"])
    assert verifier(page(f"var data = {DONNEES};")) is True
    assert verifier(page("var data = [];")) is False
    assert verifier(COQUILLE) is False
    assert verifier(page("var data = [undefined];")) is False


def test_contenu_json_est_none_pour_un_type_lu_dans_le_dom():
    texte = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/liste', type: liste}]
pages: {liste: {url: '^/liste', enregistrements: [{collection: c, cle: t, champs: {t: "p"}}]}}
"""
    assert contenu_json(lire_texte(texte).pages["liste"]) is None


def test_le_bloc_json_vaut_contenu_attendu_pour_le_detecteur():
    verifier = contenu_json(recette().pages["liste"])
    bonne = page(f"var data = {DONNEES};")
    assert juger(200, {}, bonne, attendu=None, contenu_json=verifier).etat == "ok"
    verdict = juger(200, {}, COQUILLE, attendu=None, contenu_json=verifier)
    assert verdict.etat == "vide" and "bloc JSON" in verdict.motif
    # une page sans contenu JSON mais au HTML d'apparence normale est tout de même « vide » (le contenu attendu manque)
    texte_long = "<html><body><h1>Citations</h1>" + "<p>Un texte assez long pour ressembler à une page. </p>" * 40
    assert juger(200, {}, texte_long + "</body></html>", contenu_json=verifier).etat == "vide"
    assert contenu_attendu_present(200, bonne, None, verifier) is True
    assert contenu_attendu_present(200, COQUILLE, None, verifier) is False
    assert contenu_attendu_present(200, bonne, None) is False  # sans recette JSON : comportement d'avant


def test_requis_du_dom_ou_bloc_json_l_un_des_deux_suffit():
    verifier = contenu_json(recette().pages["liste"])
    avec_dom = '<html><body><div class="q">Un</div></body></html>'
    assert juger(200, {}, avec_dom, attendu=[".q"], contenu_json=verifier).etat == "ok"


def test_bloc_json_apres_3_mo_est_vu_par_le_detecteur():
    """Un `__NEXT_DATA__` en fin de page de 4 Mo : le détecteur lit le corps entier (json_embarque se borne seul)."""
    verifier = contenu_json(recette().pages["liste"])
    remplissage = "<p>Un texte de remplissage assez long pour peser. </p>" * 80_000
    html = f"<html><body>{remplissage}<script>var data = {DONNEES};</script></body></html>"
    assert len(html) > 4_000_000
    assert juger(200, {}, html, contenu_json=verifier).etat == "ok"
    assert contenu_attendu_present(200, html, None, verifier) is True
