"""Défi AWS WAF reconnu à la structure de la page, pas à la seule présence d'un script.

Deux écarts mesurés après la correction du défaut 3 (script passif sur page pleine) :
- une page **courte** qui porte son contenu attendu et le script passif d'AWS WAF était jugée « défi » (faux positif) ;
- une page de défi qui a beaucoup de texte autour (200, longue) était jugée `ok` (faux négatif).
Un défi AWS WAF est une page dont l'en-tête charge le script `challenge.js` ou `captcha.js` et dont le conteneur
`#challenge-container` est un enfant direct du corps. Pages écrites à la main (aucun contenu de site réel).
"""

from __future__ import annotations

import json
from pathlib import Path

from wisp.blocage import juger

SCRIPT_DEFI = '<script src="https://abc123.token.awswaf.com/abc/x/challenge.js"></script>'
SCRIPT_PASSIF = (
    '<script src="https://abc123.token.awswaf.com/abc/x/jsapi.js"></script>'
    "<script>AwsWafIntegration.saveReferrer()</script>"
)
TEXTE = "<p>Contenu de la page, fiches et résultats de recherche pour les visiteurs.</p>"
HTML = {"content-type": "text/html"}


def page(tete: str, corps: str) -> str:
    return f"<html><head>{tete}</head><body>{corps}</body></html>"


def test_une_page_courte_avec_son_contenu_attendu_et_le_script_passif_n_est_pas_un_defi():
    html = page(SCRIPT_PASSIF, f"<main class='annonce'>{TEXTE * 3}</main>")
    assert juger(200, HTML, html, attendu=[".annonce"]).etat == "ok"


def test_une_page_courte_sans_son_contenu_attendu_avec_le_script_reste_un_defi():
    html = page(SCRIPT_DEFI, "<noscript>Enable JavaScript</noscript>")
    verdict = juger(200, HTML, html, attendu=[".annonce"])
    assert verdict.etat == "defi" and verdict.fournisseur == "awswaf"


def test_un_defi_noye_dans_beaucoup_de_texte_se_reconnait_a_sa_structure():
    html = page(SCRIPT_DEFI, "<div id='challenge-container'></div>" + TEXTE * 400)
    verdict = juger(200, HTML, html)
    assert verdict.etat == "defi" and verdict.fournisseur == "awswaf" and "structure" in verdict.motif


def test_un_defi_202_de_16_ko_avec_un_texte_d_attente_reste_un_defi():
    """Relecture, point 8 : la taille ne neutralise pas la signature (régression de `7b2666d`, corrigée par `54b0a0d`)."""
    attente = "<p>Verifying you are human. This may take a few seconds. Please wait while we check your browser.</p>"
    html = page(SCRIPT_DEFI, "<div id='challenge-container'></div>" + attente + "<!--" + "x" * 16_000 + "-->")
    assert len(html) > 16_000
    verdict = juger(202, HTML, html)
    assert verdict.etat == "defi" and verdict.fournisseur == "awswaf"


def test_le_defi_de_structure_se_reconnait_aussi_avec_le_script_captcha():
    script = '<script src="https://abc123.token.awswaf.com/abc/x/captcha.js"></script>'
    html = page(script, "<div id='challenge-container'></div>" + TEXTE * 400)
    assert juger(200, HTML, html).etat == "defi"


def test_un_conteneur_plus_profond_ou_sans_script_de_defi_n_est_pas_un_defi():
    imbrique = page(SCRIPT_DEFI, "<main><div id='challenge-container'></div></main>" + TEXTE * 400)
    sans_script = page(SCRIPT_PASSIF, "<div id='challenge-container'></div>" + TEXTE * 400)
    assert juger(200, HTML, imbrique).etat == "ok"
    assert juger(200, HTML, sans_script).etat == "ok"


def test_une_page_pleine_avec_le_script_passif_reste_ok():
    assert juger(200, HTML, page(SCRIPT_PASSIF, f"<main>{TEXTE * 400}</main>")).etat == "ok"


def test_le_corpus_de_blocage_ne_change_pas():
    dossier = Path(__file__).parent / "corpus_blocage"
    manifeste = json.loads((dossier / "manifeste.json").read_text(encoding="utf-8"))
    for nom, m in manifeste.items():
        html = (dossier / nom).read_text(encoding="utf-8")
        verdict = juger(m["statut"], m["entetes"], html, attendu=m.get("attendu"), integrite=m["integrite"])
        assert verdict.etat == m["verdict"], nom
