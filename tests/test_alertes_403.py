"""L'alerte d'un 403 dit ce que les en-têtes laissent voir : WAF probable, ou refus sans signe de WAF.

C'est un diagnostic, pas un contournement : la sentinelle arrête toujours, et la règle d'identité (403 à la première
page = banni) ne change pas.
"""

from __future__ import annotations

from wisp.sentinelle import Sentinelle, verdict_identite

HTML = "<html><body><p>refus</p></body></html>"


def _alerte(entetes, statut=403, html=HTML, premiere=False):
    sentinelle = Sentinelle(["h.test"])
    alerte = sentinelle.examiner(
        type_page="liste",
        adresse="https://h.test/a",
        statut=statut,
        adresse_finale="https://h.test/a",
        dans_le_motif=True,
        html=html,
        entetes=entetes,
    )
    assert alerte is not None
    return alerte, verdict_identite(alerte, premiere)


def test_un_403_muet_nomme_le_fournisseur_que_les_entetes_laissent_voir():
    alerte, verdict = _alerte({"x-datadome": "protected"}, premiere=True)
    assert alerte.signe == "statut"
    assert "WAF probable" in alerte.detail and "datadome" in alerte.detail
    assert verdict == "banni"  # la règle existante ne bouge pas


def test_un_403_sans_en_tete_de_waf_le_dit_sans_inventer_de_fournisseur():
    alerte, _ = _alerte({"server": "nginx"})
    assert "refus sans signe de WAF" in alerte.detail
    assert "WAF probable" not in alerte.detail


def test_un_429_garde_son_message_sans_diagnostic_de_waf():
    alerte, _ = _alerte({"cf-ray": "8f2a"}, statut=429)
    assert alerte.signe == "statut" and alerte.detail == "statut 429"


def test_un_bannissement_annonce_garde_son_motif_et_son_detail():
    alerte, verdict = _alerte({"x-wisp-refus": "bannissement", "cf-ray": "8f2a"})
    assert alerte.motif == "bannissement"
    assert alerte.detail == "statut 403 (motif bannissement)"
    assert verdict == "banni"
