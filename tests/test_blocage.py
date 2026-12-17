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


def test_le_widget_recaptcha_d_un_formulaire_sur_une_page_pleine_n_est_pas_un_defi():
    """Relevé sur billetweb (Nuxt, 17/12) : le widget invisible de reCAPTCHA v3 du site est dans la page rendue ;
    sans contenu attendu (profil) il était jugé défi. Une page pleine (texte visible ≥ 600 caractères) dit que c'est
    le widget d'un formulaire ; une page courte garde le défi, et le motif dit le widget écarté."""
    pleine = (
        "<html><head><title>Concerts</title></head><body>"
        + "".join(
            f"<article><h2>Concert {i}</h2><p>Un descriptif de spectacle assez long ({i}).</p></article>"
            for i in range(40)
        )
        + '<script src="https://www.google.com/recaptcha/api.js?render=explicit"></script>'
        + '<div class="grecaptcha-badge"></div></body></html>'
    )
    verdict = juger(200, {}, pleine)
    assert verdict.etat == "ok" and "widget recaptcha écarté" in verdict.motif and "page est pleine" in verdict.motif
    # une page du même genre sans le widget reste un verdict ordinaire, sans mention du widget
    assert "widget" not in juger(200, {}, pleine.replace("recaptcha", "x")).motif
    courte = (
        "<html><head><title>Vérification</title></head><body><p>Vérification en cours.</p>"
        '<script src="https://www.google.com/recaptcha/api.js?render=explicit"></script></body></html>'
    )
    assert juger(200, {}, courte).etat == "defi"


def test_une_page_pleine_garde_son_defi_de_fournisseur_entier():
    """Seul le widget d'un formulaire est écarté sur une page pleine : une signature de fournisseur entier reste un
    défi, même page pleine."""
    page = (
        "<html><head><title>x</title></head><body>"
        + "".join(f"<p>Un texte de page assez long ({i}).</p>" for i in range(60))
        + '<form id="challenge-form"></form></body></html>'
    )
    assert juger(200, {}, page).etat == "defi"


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


def test_429_portant_le_script_de_mesure_cloudflare_reste_une_limite():
    # Le script `__CF$cv$params` est servi sur les pages ordinaires de Cloudflare, pas seulement les défis : un 429
    # qui le porte est une limite de débit, pas un défi (découvert sur vinted.fr, 2026-12-10).
    html = '<html><body><script>window.__CF$cv$params={r:"x",t:"MTcw"};</script></body></html>'
    assert juger(429, {}, html).etat == "limite"


def test_503_avec_html_sans_retry_after_est_un_blocage_et_avec_retry_after_une_limite():
    html = "<html><body><h1>Service Unavailable</h1></body></html>"
    assert juger(503, {}, html).etat == "bloque"
    assert juger(503, {"retry-after": "10"}, html).etat == "limite"


def test_les_erreurs_serveur_et_les_introuvables_ne_sont_pas_des_blocages():
    for statut in (404, 410, 500, 502, 504):
        assert juger(statut, {}, "<html><body>erreur</body></html>").etat == "ok"


# --- Pages hostiles : temps borné ---------------------------------------------------------------

_PATHOLOGIQUES = {
    "pre_jamais_fermes": "<html><body>" + "<pre>" * 20_000 + "<p>x</p>" * 400_000 + "</body></html>",
    "code_et_script_jamais_fermes": "<code>" * 10_000 + "<script>" * 10_000 + "<style>" * 10_000 + "a" * 3_000_000,
    "commentaires_jamais_fermes": "<!--" * 50_000 + "a" * 3_000_000,
    "chevrons_sans_fin": "<" * 2_000_000 + "<script <script <iframe src=" * 20_000,
    "formulaires_sans_fin": '<form id="challenge-form" ' * 30_000 + "a" * 3_000_000,
    "titres_jamais_fermes": "<title>" * 50_000 + "<h1>" * 50_000 + "a" * 3_000_000,
    "div_sans_fin": "<div " * 1_000_000,
    "form_sans_fin": "<form " * 1_000_000,
    "h1_sans_fin": "<h1 " * 1_000_000,
    "title_sans_fin": "<title " * 1_000_000,
    "div_au_milieu": "<p>x</p>" * 200_000 + "<div " * 600_000 + "<p>y</p>" * 200_000,
    "plateformes_repetees": "/cdn-cgi/challenge-platform/" * 100_000 + "awswaf.com/" * 100_000,
    "crochets_imbriques": "[" * 200_000,
}


@pytest.mark.parametrize("nom", sorted(_PATHOLOGIQUES))
@pytest.mark.budget
def test_une_page_hostile_est_jugee_en_moins_d_une_seconde(nom, tmp_path):
    """Jugée dans un sous-processus : une expression régulière qui s'emballe n'est pas interruptible, le test doit
    pouvoir échouer sans geler la suite."""
    import subprocess
    import sys
    import time

    fichier = tmp_path / "page.html"
    fichier.write_text(_PATHOLOGIQUES[nom], encoding="utf-8")
    code = (
        "import sys, time\n"
        "from wisp.blocage import juger\n"
        "html = open(sys.argv[1], encoding='utf-8').read()\n"
        "t = time.perf_counter()\n"
        "juger(200, {}, html, attendu=['.annonce'])\n"
        "print(time.perf_counter() - t)\n"
    )
    depart = time.perf_counter()
    termine = subprocess.run([sys.executable, "-c", code, str(fichier)], capture_output=True, text=True, timeout=20)
    assert termine.returncode == 0, termine.stderr
    assert float(termine.stdout.strip()) < 1.0, f"{nom} : {termine.stdout.strip()} s"
    assert time.perf_counter() - depart < 15


def test_une_signature_au_milieu_d_une_page_enorme_est_trouvee():
    milieu = '<span class="cf-error-code">1020</span>'
    page = (
        "<html><body>"
        + "<p>texte ordinaire</p>" * 60_000
        + milieu
        + "<p>texte ordinaire</p>" * 60_000
        + "</body></html>"
    )
    assert len(page) > 2_000_000
    assert juger(200, {}, page).etat == "bloque"


def test_une_balise_de_code_jamais_fermee_ne_cache_pas_une_signature_qui_la_suit():
    page = '<html><body><pre>exemple <span class="cf-error-code">1020</span></body></html>'
    assert juger(200, {}, page).etat == "bloque"


def test_juger_ne_leve_jamais_meme_sur_un_json_profondement_imbrique():
    assert juger(200, {"content-type": "application/json"}, "[" * 200_000).etat in {"ok", "bloque", "vide"}
    assert juger(200, {}, '{"bloque_par":' * 100_000).etat in {"ok", "bloque", "vide"}


def test_les_signatures_a_balise_sont_trouvees_au_milieu_d_une_page_enorme():
    gros = "<p>texte ordinaire</p>" * 80_000
    pages = {
        "defi": '<form id="challenge-form" action="/a?__cf_chl_f_tk=zz" method="POST"></form>',
        "bloque": "<title>Sucuri WebSite Firewall - Access Denied</title>",
        "defi ": "<h1>Pardon Our Interruption</h1>",
        "defi  ": '<div class="x" id="px-captcha"></div>',
    }
    for attendu, balise in pages.items():
        assert juger(200, {}, gros + balise + gros).etat == attendu.strip()


def test_ces_memes_textes_hors_balise_ne_sont_pas_des_signatures():
    texte = (
        "<p>"
        + "mot " * 400
        + 'Sucuri WebSite Firewall, Pardon Our Interruption, __cf_chl_f_tk= et id="px-captcha".</p>'
    )
    assert juger(200, {}, "<html><body>" + texte + "</body></html>").etat == "ok"


# --- 403 muet : qui est devant ? (docs/analyse-403.md) -------------------------------------------


def test_un_403_muet_nomme_le_waf_que_les_entetes_laissent_voir():
    v = juger(403, {"server": "cloudflare", "cf-ray": "8f2a"}, "<html><body>Forbidden</body></html>")
    assert v.etat == "bloque" and v.fournisseur == "cloudflare"
    assert "WAF probable" in v.motif and "cf-ray" in v.motif
    assert v.escalade is True  # la conduite de l'escalade ne change pas


def test_un_403_muet_sans_en_tete_de_waf_est_un_refus_sans_signe_de_waf():
    v = juger(403, {"server": "nginx"}, "<html><body>Forbidden</body></html>")
    assert v.etat == "bloque" and v.fournisseur is None
    assert "sans signe de WAF" in v.motif
    assert v.sans_montee is True and v.escalade is False  # plafond 6 : le 403 muet ne monte plus


def test_un_403_muet_avec_un_signe_dans_le_corps_garde_sa_montee():
    page = "<html><head><title>Attention Required! | Cloudflare</title></head><body>Sorry</body></html>"
    v = juger(403, {}, page)
    assert v.etat == "bloque" and v.fournisseur == "cloudflare"
    assert v.sans_montee is False and v.escalade is True  # un signe de protection : la montée reste


def test_un_403_muet_avec_un_signe_de_waf_en_entete_garde_sa_montee():
    v = juger(403, {"server": "cloudflare", "cf-ray": "8f2a"}, "<html><body>Forbidden</body></html>")
    assert v.etat == "bloque" and v.fournisseur == "cloudflare"
    assert v.sans_montee is False and v.escalade is True  # `cf-ray` : WAF probable, la montée reste


def test_un_403_deja_signe_par_le_corps_garde_sa_signature():
    page = '<html><body><script src="https://ct.captcha-delivery.com/c.js"></script></body></html>'
    v = juger(403, {"server": "unknown"}, page)
    assert v.etat == "defi" and v.fournisseur == "datadome"


def test_un_401_ne_devient_jamais_un_waf_probable():
    v = juger(401, {"cf-ray": "8f2a"}, "")
    assert v.etat == "bloque" and v.fournisseur is None
    assert "WAF probable" not in v.motif


def test_un_bannissement_annonce_garde_la_priorite_sur_le_waf():
    v = juger(403, {"x-wisp-refus": "bannissement", "cf-ray": "8f2a"}, "")
    assert v.etat == "bloque" and "bannissement" in v.motif
