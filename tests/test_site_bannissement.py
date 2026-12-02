"""Le mode `bannir_apres` du faux site : un visiteur est banni au bout de K pages, et le site garde la trace de ce qu'il
demande encore ensuite (de quoi prouver qu'une identité bannie ne demande plus rien)."""

from __future__ import annotations

import urllib.error
import urllib.request

from site_factice import SiteFactice

from wisp.sentinelle import ENTETE_REFUS, MOTIF_BANNISSEMENT


def demander(site, chemin, visiteur=None):
    requete = urllib.request.Request(f"{site.racine}{chemin}")
    if visiteur:
        requete.add_header("Cookie", f"visiteur={visiteur}")
    try:
        with urllib.request.urlopen(requete, timeout=5) as reponse:
            return reponse.status, dict(reponse.headers)
    except urllib.error.HTTPError as erreur:
        return erreur.code, dict(erreur.headers)


def test_le_visiteur_est_banni_apres_k_pages_avec_l_entete_de_refus_connu():
    with SiteFactice(annonces=12, par_page=5, bannir_apres=2) as site:
        assert demander(site, "/annonces?page=1", "v-a")[0] == 200
        assert demander(site, "/annonces/REF-001", "v-a")[0] == 200
        statut, entetes = demander(site, "/annonces/REF-002", "v-a")
        assert statut == 403
        assert entetes[ENTETE_REFUS.title()].lower() == MOTIF_BANNISSEMENT
        assert site.visiteurs_bannis == {"v-a"} and site.pages_lues_par("v-a") == 2
        assert site.requetes_apres_bannissement("v-a") == []  # la requête du bannissement n'est pas une « après »


def test_tout_ce_que_demande_un_banni_est_note_robots_compris():
    with SiteFactice(annonces=12, par_page=5, bannir_apres=1) as site:
        demander(site, "/annonces?page=1", "v-a")
        demander(site, "/annonces?page=2", "v-a")  # le bannissement
        assert demander(site, "/robots.txt", "v-a")[0] == 403
        assert demander(site, "/annonces?page=1", "v-a")[0] == 403
        assert site.requetes_apres_bannissement("v-a") == ["/robots.txt", "/annonces?page=1"]


def test_les_autres_visiteurs_ne_sont_pas_touches_et_robots_ne_compte_pas():
    with SiteFactice(annonces=12, par_page=5, bannir_apres=2) as site:
        for _ in range(5):
            assert demander(site, "/robots.txt", "v-a")[0] == 200
        for chemin in ("/annonces?page=1", "/annonces?page=2"):
            assert demander(site, chemin, "v-a")[0] == 200
        assert demander(site, "/annonces?page=3", "v-a")[0] == 403
        assert demander(site, "/annonces?page=1", "v-b")[0] == 200
        assert site.visiteurs_bannis == {"v-a"}


def test_sans_cookie_le_site_en_donne_un_et_sans_mode_rien_ne_change():
    with SiteFactice(annonces=12, par_page=5, bannir_apres=3) as site:
        statut, entetes = demander(site, "/annonces?page=1")
        assert statut == 200 and entetes["Set-Cookie"].startswith("visiteur=v1") and "Max-Age" in entetes["Set-Cookie"]
        assert "Set-Cookie" not in demander(site, "/robots.txt")[1]  # robots.txt ne crée aucun visiteur
    with SiteFactice(annonces=12, par_page=5) as site:
        for _ in range(8):
            assert demander(site, "/annonces?page=1", "v-a")[0] == 200
        assert site.visiteurs_bannis == set() and site.journal_visiteurs == []
