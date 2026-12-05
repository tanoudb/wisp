"""Le choix du transport : le client nu seulement quand le profil ne voit aucun signe de protection ET que la même
adresse lue par le client nu donne la même réponse ; au moindre doute, l'empreinte."""

from __future__ import annotations

from wisp.profil import ProfilPage
from wisp.transport import EMPREINTE, NU, choisir

HTML = "<html><body>" + "<p>bonjour</p>" * 200 + "</body></html>"


def page(**changes) -> ProfilPage:
    base = dict(
        statut=200,
        adresse_finale="https://exemple.test/",
        octets=len(HTML.encode()),
        duree_ms=10.0,
        fournisseurs=(),
        verdict="ok",
        motif="page lue",
    )
    base.update(changes)
    return ProfilPage(**base)


def nu_pareil(adresse):
    return 200, {}, HTML


def test_aucun_signe_et_meme_reponse_donne_le_nu():
    choix = choisir(page(), [], nu_pareil)
    assert choix.transport == NU
    assert any("aucun signe" in r for r in choix.raisons) and any("même réponse" in r for r in choix.raisons)


def test_un_reseau_anti_robot_donne_l_empreinte_sans_meme_essayer_le_nu():
    appels = []
    choix = choisir(page(fournisseurs=("cloudflare (en-tête cf-ray)",)), [], lambda a: appels.append(a))
    assert choix.transport == EMPREINTE and "cloudflare" in choix.dire()
    assert appels == []  # aucune requête de plus quand la preuve est déjà faite dans l'autre sens


def test_cloudfront_seul_n_est_pas_une_protection():
    assert choisir(page(fournisseurs=("cloudfront (en-tête x-amz-cf-id)",)), [], nu_pareil).transport == NU


def test_un_cookie_de_defi_donne_l_empreinte():
    choix = choisir(page(), ["session", "datadome"], nu_pareil)
    assert choix.transport == EMPREINTE and "datadome" in choix.dire()


def test_une_page_jugee_defi_ou_un_statut_d_erreur_donne_l_empreinte():
    assert choisir(page(verdict="defi", motif="Just a moment"), [], nu_pareil).transport == EMPREINTE
    assert choisir(page(statut=403, verdict="bloque", motif="403"), [], nu_pareil).transport == EMPREINTE


def test_un_refus_annonce_par_un_en_tete_donne_l_empreinte():
    assert choisir(page(fournisseurs=("refus annoncé (en-tête x)",)), [], nu_pareil).transport == EMPREINTE


def test_une_reponse_differente_du_nu_donne_l_empreinte():
    court = lambda adresse: (200, {}, "<html><body>autre chose</body></html>")  # noqa: E731
    choix = choisir(page(), [], court)
    assert choix.transport == EMPREINTE and "différente" in choix.dire()
    assert choisir(page(), [], lambda a: (302, {}, HTML)).transport == EMPREINTE


def test_un_nu_refuse_au_depart_donne_l_empreinte():
    choix = choisir(page(), [], lambda a: (403, {}, "<html>Forbidden</html>"))
    assert choix.transport == EMPREINTE and "refusé" in choix.dire()


def test_une_panne_du_nu_ou_pas_de_preuve_donne_l_empreinte():
    def panne(adresse):
        raise OSError("coupé")

    assert choisir(page(), [], panne).transport == EMPREINTE
    assert choisir(page(), [], None).transport == EMPREINTE
    assert choisir(None, [], nu_pareil).transport == EMPREINTE
    assert choisir(page(erreur="OSError: x"), [], nu_pareil).transport == EMPREINTE
