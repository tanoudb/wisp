"""Détecteur de blocage : corpus de pages de refus et de pages normales (fichiers), cas limites, garde-fous.

Le corpus (`corpus_blocage/`, décrit par `manifeste.json`) est écrit à la main d'après les signatures documentées des
fournisseurs. Critère : 0 faux négatif sur les refus, 0 faux positif sur les pages normales, y compris les pièges
(mots « access » ou « blocked » dans un article, balise de mesure Cloudflare ordinaire, widget d'un formulaire).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wisp.blocage import ESCALADE, Verdict, juger

DOSSIER = Path(__file__).parent / "corpus_blocage"
MANIFESTE = json.loads((DOSSIER / "manifeste.json").read_text(encoding="utf-8"))


def _juger(nom: str) -> Verdict:
    m = MANIFESTE[nom]
    html = (DOSSIER / nom).read_text(encoding="utf-8")
    return juger(m["statut"], m["entetes"], html, attendu=m.get("attendu"), integrite=m["integrite"])


@pytest.mark.parametrize("nom", sorted(MANIFESTE))
def test_chaque_page_du_corpus_a_le_verdict_attendu(nom):
    attendu = MANIFESTE[nom]
    verdict = _juger(nom)
    assert verdict.etat == attendu["verdict"], f"{nom} : {verdict}"
    assert verdict.motif
    if "fournisseur" in attendu:
        assert verdict.fournisseur == attendu["fournisseur"], f"{nom} : {verdict}"
    if "motif_contient" in attendu:
        assert attendu["motif_contient"] in verdict.motif


def test_zero_faux_negatif_sur_les_refus():
    refus = [n for n, m in MANIFESTE.items() if m["verdict"] != "ok"]
    assert len(refus) >= 40
    ratees = [n for n in refus if _juger(n).etat == "ok"]
    assert ratees == []


def test_zero_faux_positif_sur_les_pages_normales():
    normales = [n for n, m in MANIFESTE.items() if m["verdict"] == "ok"]
    assert len(normales) >= 15
    fausses = [n for n in normales if _juger(n).etat != "ok"]
    assert fausses == []


def test_le_corpus_couvre_chaque_fournisseur_et_chaque_verdict():
    fournisseurs = {m.get("fournisseur") for m in MANIFESTE.values()}
    assert {
        "cloudflare", "akamai", "datadome", "perimeterx", "imperva", "awswaf", "recaptcha", "hcaptcha", "turnstile",
    } <= fournisseurs  # fmt: skip
    assert {m["verdict"] for m in MANIFESTE.values()} == {"ok", "bloque", "defi", "limite", "vide"}


def test_seuls_bloque_defi_et_vide_font_monter_d_un_cran():
    assert ESCALADE == frozenset({"bloque", "defi", "vide"})
    assert Verdict("limite", "x").escalade is False and Verdict("vide", "x").escalade is True


# --- Cas limites et garde-fous ------------------------------------------------------------------


def test_les_entetes_se_lisent_sans_tenir_compte_de_la_casse():
    v = juger(403, {"CF-Mitigated": "challenge"}, "<html><body>x</body></html>")
    assert v.etat == "defi" and v.fournisseur == "cloudflare"


def test_un_html_malforme_ou_non_texte_ne_leve_pas():
    assert juger(200, {}, "<<<<>>> <body").etat in {"ok", "vide"}
    assert juger(200, None, "\x00\x01 <p>").etat in {"ok", "vide"}
    assert juger(None, {}, "").etat in {"ok", "vide", "bloque"}  # pas de statut : aucune exception


def test_une_signature_dans_du_code_cite_ne_compte_pas_mais_la_meme_dans_le_balisage_oui():
    cite = "<html><body><p>Texte.</p><pre>Pardon Our Interruption</pre>" + "<p>" + "mot " * 400 + "</p></body></html>"
    reel = "<html><head><title>Pardon Our Interruption</title></head><body><p>Texte.</p></body></html>"
    assert juger(200, {}, cite).etat == "ok"
    assert juger(200, {}, reel).etat == "defi"


def test_les_mots_generiques_ne_comptent_pas_sur_une_grande_page_en_succes():
    page = (
        "<html><body><p>Access Denied est un message courant.</p>"
        + "<p>"
        + "texte ordinaire " * 900
        + "</p></body></html>"
    )
    assert len(page) > 10_000
    assert juger(200, {}, page).etat == "ok"
    assert juger(403, {}, page).etat == "bloque"  # en erreur, les mots comptent quelle que soit la taille


def test_une_signature_de_fournisseur_vaut_seule_meme_sur_une_page_enorme():
    page = "<html><body>" + "<p>" + "contenu " * 20000 + '</p><span class="cf-error-code">1020</span></body></html>'
    assert len(page) > 100_000
    assert juger(200, {}, page).etat == "bloque"


def test_le_widget_d_un_formulaire_est_ecarte_seulement_quand_le_contenu_attendu_est_la():
    page = (
        '<html><body><ul><li class="annonce">A</li></ul><div class="g-recaptcha" data-sitekey="k"></div></body></html>'
    )
    assert juger(200, {}, page, attendu=[".annonce"]).etat == "ok"
    assert juger(200, {}, page).etat == "defi"
    assert juger(200, {}, page, attendu=[".absent"]).etat == "defi"


def test_un_defi_de_page_entiere_n_est_jamais_ecarte_par_le_contenu_attendu():
    page = (
        '<html><body><ul><li class="annonce">A</li></ul>'
        '<form id="challenge-form" action="/?__cf_chl_f_tk=zz"></form></body></html>'
    )
    assert juger(200, {}, page, attendu=[".annonce"]).etat == "defi"


def test_un_selecteur_attendu_invalide_n_est_pas_un_blocage():
    page = "<html><body><p>" + "texte " * 100 + "</p></body></html>"
    assert juger(200, {}, page, attendu=["[[["]).etat == "ok"


def test_429_sans_signature_est_une_limite_et_avec_signature_garde_la_signature():
    assert juger(429, {}, "<html><body>Slow down</body></html>").etat == "limite"
    assert juger(429, {}, "KPSDK.scriptStart = KPSDK.now();").etat == "defi"


def test_503_avec_html_sans_retry_after_est_un_blocage_et_avec_retry_after_une_limite():
    html = "<html><body><h1>Service Unavailable</h1></body></html>"
    assert juger(503, {}, html).etat == "bloque"
    assert juger(503, {"retry-after": "10"}, html).etat == "limite"


def test_les_erreurs_serveur_et_les_introuvables_ne_sont_pas_des_blocages():
    for statut in (404, 410, 500, 502, 504):
        assert juger(statut, {}, "<html><body>erreur</body></html>").etat == "ok"
