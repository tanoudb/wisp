"""Le profil d'un site (`profil.py`, `wisp profiler`), contre le faux site local : les quatre recommandations, le compte
des requêtes (trois au plus sans navigateur), la comparaison avec le navigateur, la commande."""

from __future__ import annotations

import json

import httpx
import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.parcours import Reponse
from wisp.profil import Profil, profiler, sitemaps_annonces, texte
from wisp.rapide import MoteurRapide
from wisp.robots_lecteur import LecteurRobots


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def lire_sans_robots(moteur: MoteurRapide):
    """La lecture du moteur du profil : jamais pour robots.txt, que le lecteur à part est seul à lire."""

    def lire(adresse: str, *reste):
        assert not adresse.endswith("/robots.txt"), "robots.txt ne se lit pas par le moteur du profil"
        return moteur.lire(adresse, *reste)

    return lire


def lecteur_neuf() -> LecteurRobots:
    """Un lecteur sans cache : chaque profil relit le robots.txt du faux site (il change d'un appel à l'autre)."""
    return LecteurRobots(["127.0.0.1"], sans_cache=True)


def profil_de(site: SiteFactice, chemin: str, **options) -> Profil:
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        return profiler(
            f"{site.racine}{chemin}",
            lire_sans_robots(moteur),
            lecteur_robots=lecteur_neuf(),
            respecter_robots=True,
            **options,
        )
    finally:
        moteur.fermer()


# --- les cinq recommandations -----------------------------------------------------------------------------


def test_page_lisible_en_http_recommande_http(site):
    profil = profil_de(site, "/profil/texte")
    assert profil.recommandation == "http" and profil.bloc is None
    assert profil.page.statut == 200 and profil.page.verdict == "ok"
    assert profil.robots.etat == "lu" and profil.robots.permis
    assert profil.js is not None and not profil.js.probable
    assert site.requetes == ["/robots.txt", "/profil/texte"] and profil.requetes == 2


@pytest.mark.parametrize(
    ("forme", "bloc"),
    [
        ("ld", "ld+json"),
        ("next", "next_data"),
        ("etat", "etat:__INITIAL_STATE__"),
        ("variable", "variable:data"),
    ],
)
def test_donnees_dans_un_bloc_json_recommandent_json(site, forme, bloc):
    profil = profil_de(site, f"/json/{forme}")
    assert profil.recommandation == "json" and profil.bloc == bloc, profil.raison
    assert bloc in profil.raison
    assert any(b.bloc == bloc for b in profil.json.blocs)


def test_le_bloc_json_donne_ses_premieres_cles(site):
    profil = profil_de(site, "/json/variable")
    bloc = next(b for b in profil.json.blocs if b.bloc == "variable:data")
    assert bloc.forme == "tableau de 3 éléments" and bloc.cles[:2] == ("text", "author")
    petit = next(b for b in profil.json.blocs if b.bloc == "variable:autre")
    assert petit.taille < 100  # trop petit pour être choisi : `variable:data` l'emporte


def test_page_vide_ecrite_par_javascript_recommande_le_navigateur(site):
    profil = profil_de(site, "/json/coque")
    assert profil.recommandation == "navigateur", profil.raison
    assert profil.js.probable and profil.js.racine_vide == "root"
    assert profil.json.blocs == () and profil.page.verdict == "vide"


def test_page_de_defi_recommande_chrome_par_defaut_et_l_arret_avec_defis_non(site):
    profil = profil_de(site, "/profil/defi")
    assert profil.recommandation == "navigateur" and profil.page.verdict == "defi"
    assert profil.page.fournisseur_verdict == "cloudflare"
    assert "défi" in profil.raison
    coupe = profil_de(site, "/profil/defi", resoudre_defis=False)
    assert coupe.recommandation == "arret" and "--defis oui" in coupe.raison


def test_refus_403_recommande_l_arret(site):
    profil = profil_de(site, "/profil/refus")
    assert profil.recommandation == "arret" and profil.page.verdict == "bloque"
    assert "403" in profil.raison
    assert site.requetes == ["/robots.txt", "/profil/refus"]  # un seul essai


def test_limite_de_debit_recommande_l_arret_sans_reessayer(site):
    profil = profil_de(site, "/profil/limite")
    assert profil.recommandation == "arret" and profil.page.verdict == "limite"
    assert site.requetes.count("/profil/limite") == 1


def test_robots_qui_interdit_recommande_l_arret_et_ne_demande_pas_la_page():
    with SiteFactice(robots="User-agent: *\nDisallow: /profil/\nCrawl-delay: 5\n") as site:
        profil = profil_de(site, "/profil/texte")
    assert profil.recommandation == "arret" and profil.page is None
    assert not profil.robots.permis and profil.robots.regles == ("Disallow: /profil/",)
    assert profil.robots.crawl_delay == 5 and profil.robots.groupe == "*"
    assert "robots.txt" in profil.raison
    assert site.requetes == ["/robots.txt"] and profil.requetes == 1


def test_robots_qui_cite_l_agent_wisp_l_emporte_sur_l_etoile():
    robots = "User-agent: *\nAllow: /\n\nUser-agent: wisp\nDisallow: /profil\n"
    with SiteFactice(robots=robots) as site:
        profil = profil_de(site, "/profil/texte")
    assert profil.recommandation == "arret" and profil.robots.groupe == "wisp"


def lecteur_de(repondre, tmp_path) -> LecteurRobots:
    return LecteurRobots(["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(repondre))


def test_robots_inaccessible_recommande_l_arret(tmp_path):
    def lire(adresse: str) -> Reponse:
        raise AssertionError("ni robots.txt ni la page ne se demandent au moteur du profil")

    lecteur = lecteur_de(lambda requete: httpx.Response(503), tmp_path)
    profil = profiler("https://exemple.test/page", lire, lecteur_robots=lecteur, respecter_robots=True)
    assert profil.recommandation == "arret" and profil.robots.etat == "inaccessible"


def test_robots_sans_reponse_recommande_l_arret(tmp_path):
    def coupe(requete):
        raise httpx.ConnectError("réseau coupé")

    def lire(adresse: str) -> Reponse:
        raise AssertionError("la page ne doit pas être demandée")

    profil = profiler(
        "https://exemple.test/page", lire, lecteur_robots=lecteur_de(coupe, tmp_path), respecter_robots=True
    )
    assert profil.recommandation == "arret" and "ConnectError" in profil.robots.erreur


def test_robots_en_page_de_verification_recommande_l_arret(tmp_path):
    """Le site rend 403 et une page de vérification : le fichier n'est pas lu, donc rien n'est permis."""

    def repondre(_requete: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="<html><body>Just a moment...</body></html>")

    def lire(adresse: str) -> Reponse:
        raise AssertionError("la page ne doit pas être demandée")

    profil = profiler(
        "https://exemple.test/page", lire, lecteur_robots=lecteur_de(repondre, tmp_path), respecter_robots=True
    )
    assert profil.recommandation == "arret" and profil.robots.etat == "non lu"
    assert profil.raison == "robots.txt non lu (page de vérification, statut 403) : rien n'est permis"
    assert "robots.txt : non lu (statut 403), une page à la place du fichier : rien n'est permis" in texte(profil)


def test_redirection_interne_est_suivie(site):
    """Lot 2.3 de l'audit du 05/12 : un 302 vers le même site est suivi (avant : arrêt au premier saut)."""
    profil = profil_de(site, "/profil/redirige")
    assert profil.recommandation == "http", profil.raison
    assert profil.page.statut == 200 and profil.page.adresse_finale.endswith("/profil/texte")
    assert site.requetes == ["/robots.txt", "/profil/redirige", "/profil/texte"]


def test_page_absente_recommande_l_arret(site):
    profil = profil_de(site, "/profil/inconnue")
    assert profil.recommandation == "arret" and "404" in profil.raison


# --- fournisseur, sitemap ---------------------------------------------------------------------------------


def test_en_tetes_de_fournisseur_reconnus(site):
    profil = profil_de(site, "/profil/cdn")
    assert profil.recommandation == "http"  # un fournisseur n'est pas un blocage
    assert any(f.startswith("cloudflare") for f in profil.page.fournisseurs)
    assert profil_de(site, "/profil/texte").page.fournisseurs == ()


def test_sitemap_annonce_est_compte_sans_etre_parcouru(site):
    site.robots = f"User-agent: *\nAllow: /\nSitemap: {site.racine}/sitemap.xml\n"
    profil = profil_de(site, "/profil/texte")
    assert profil.sitemap is not None and profil.sitemap.locs == 4
    assert site.requetes == ["/robots.txt", "/profil/texte", "/sitemap.xml"] and profil.requetes == 3


def profil_borne(site: SiteFactice, chemin: str) -> Profil:
    """Comme la commande : le sitemap est lu en octets bruts (`lire_borne`), compressé ou non."""
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        return profiler(
            f"{site.racine}{chemin}",
            lire_sans_robots(moteur),
            lire_borne=moteur.lire_borne,
            lecteur_robots=lecteur_neuf(),
            respecter_robots=True,
        )
    finally:
        moteur.fermer()


def test_sitemap_simple_dit_la_part_des_adresses_avec_lastmod(site):
    site.sitemaps_annonces = ["/sm/tout.xml"]
    site.lastmods[4] = None
    profil = profil_borne(site, "/profil/texte")
    s = profil.sitemap
    assert s is not None and s.forme == "urlset" and s.fichiers is None
    assert (s.locs, s.adresses, s.avec_lastmod) == (
        15,
        13,
        11,
    )  # 12 fiches + la liste ; un autre hôte et une adresse ftp écartés
    assert "85 % avec lastmod (11 sur 13)" in texte(profil) and profil.requetes == 3


def test_index_de_sitemaps_compte_ses_fichiers_et_lit_le_premier_seulement(site):
    site.sitemaps_annonces = ["/sm/index.xml"]
    profil = profil_borne(site, "/profil/texte")
    s = profil.sitemap
    assert s is not None and s.forme == "sitemapindex" and s.fichiers == 2 and s.requetes == 2
    assert (s.adresses, s.avec_lastmod, s.fichier_lu) == (6, 6, f"{site.racine}/sm/a.xml")
    assert "index de 2 fichier(s)" in texte(profil) and "100 % avec lastmod" in texte(profil)
    assert site.requetes == ["/robots.txt", "/profil/texte", "/sm/index.xml", "/sm/a.xml"]  # pas le second enfant
    assert profil.requetes == 4


def test_sitemap_compresse_et_sitemap_illisible_dans_le_profil(site):
    site.sitemaps_annonces = ["/sm/ce.xml"]
    s = profil_borne(site, "/profil/texte").sitemap
    assert s is not None and s.locs == 12 and s.forme == "urlset"
    site.sitemaps_annonces = ["/sm/casse.xml"]
    s = profil_borne(site, "/profil/texte").sitemap
    assert s is not None and s.locs is None and "illisible" in s.erreur
    site.sitemaps_annonces = ["/sm/bombe.xml.gz"]
    s = profil_borne(site, "/profil/texte").sitemap
    assert s is not None and s.locs is None and "50 Mo" in s.erreur


def test_jamais_plus_de_trois_requetes_sans_navigateur(site):
    site.robots = "User-agent: *\nAllow: /\n" + "".join(f"Sitemap: {site.racine}/sitemap{i}.xml\n" for i in range(5))
    profil = profil_de(site, "/profil/texte")
    assert profil.requetes == 3 and len(site.requetes) == 3


def test_un_sitemap_interdit_par_robots_n_est_pas_demande(site):
    site.sitemaps_annonces = ["/sm/index.xml"]
    site.robots = f"User-agent: *\nDisallow: /sm/\nSitemap: {site.racine}/sm/index.xml\n"
    profil = profil_borne(site, "/profil/texte")
    s = profil.sitemap
    assert s is not None and s.locs is None and "interdit par robots.txt" in s.erreur
    assert site.requetes == ["/robots.txt", "/profil/texte"]
    assert "non lu (interdit par robots.txt)" in texte(profil)


def test_un_enfant_d_index_interdit_par_robots_n_est_pas_demande(site):
    site.sitemaps_annonces = ["/sm/index.xml"]
    site.robots = f"User-agent: *\nDisallow: /sm/a.xml\nSitemap: {site.racine}/sm/index.xml\n"
    s = profil_borne(site, "/profil/texte").sitemap
    assert s is not None and s.forme == "sitemapindex"
    assert "/sm/a.xml" not in site.requetes and "/sm/index.xml" in site.requetes


def test_apres_un_refus_le_sitemap_n_est_pas_demande(site):
    site.robots = f"User-agent: *\nAllow: /\nSitemap: {site.racine}/sitemap.xml\n"
    profil = profil_de(site, "/profil/refus")
    assert profil.sitemap is None and site.requetes == ["/robots.txt", "/profil/refus"]


def test_sitemaps_annonces_gardent_le_meme_hote_seulement():
    robots = (
        "Sitemap: /s1.xml\nsitemap: https://exemple.test/s2.xml # note\nSitemap: https://autre.test/s3.xml\nSitemap:\n"
    )
    assert sitemaps_annonces(robots, "https://exemple.test/robots.txt") == (
        "https://exemple.test/s1.xml",
        "https://exemple.test/s2.xml",
    )


# --- le navigateur ----------------------------------------------------------------------------------------


def test_comparaison_avec_le_navigateur_montre_le_contenu_qui_apparait(site):
    rendu = site.page_json("variable")  # ce que le navigateur verrait : la page remplie
    rempli = rendu.replace(
        "<h1>Citations</h1>", "<h1>Citations</h1>" + "<p>Une citation assez longue pour compter. </p>" * 20
    )
    lectures: list[str] = []

    def navigateur(adresse: str) -> Reponse:
        lectures.append(adresse)
        return Reponse(200, adresse, rempli, 120.0, None, {})

    profil = profil_de(site, "/json/coque", lire_navigateur=navigateur)
    c = profil.comparaison
    assert c is not None and c.contenu_apparait and c.texte_navigateur > c.texte_http
    assert c.blocs_json_navigateur >= 1 and c.verdict_navigateur == "ok"
    assert lectures == [f"{site.racine}/json/coque"]
    assert len(site.requetes) == 2  # le navigateur est injecté : le site n'a vu que robots.txt et la page


def test_comparaison_sans_difference_dit_que_le_contenu_n_apparait_pas(site):
    page = site.page_profil("texte")[1]
    profil = profil_de(site, "/profil/texte", lire_navigateur=lambda a: Reponse(200, a, page, 50.0, None, {}))
    assert profil.comparaison is not None and not profil.comparaison.contenu_apparait


def test_navigateur_non_lance_apres_un_refus_ni_quand_robots_interdit(site):
    def interdit(adresse: str) -> Reponse:
        raise AssertionError("le navigateur ne doit pas être lancé")

    assert profil_de(site, "/profil/refus", lire_navigateur=interdit).comparaison is None
    with SiteFactice(robots="User-agent: *\nDisallow: /\n") as ferme:
        assert profil_de(ferme, "/profil/texte", lire_navigateur=interdit).comparaison is None


def test_echec_du_navigateur_se_dit_sans_casser_le_profil(site):
    def casse(adresse: str) -> Reponse:
        raise RuntimeError("Chrome absent")

    profil = profil_de(site, "/profil/texte", lire_navigateur=casse)
    assert profil.recommandation == "http" and "Chrome absent" in profil.comparaison.erreur


# --- sortie et commande -----------------------------------------------------------------------------------


def test_le_texte_dit_la_recommandation_et_le_bloc(site):
    ecrit = texte(profil_de(site, "/json/variable"))
    assert "Recommandation : JSON" in ecrit and 'json: {bloc: "variable:data"}' in ecrit
    assert "variable:data · tableau de 3 éléments" in ecrit and "(2 requête(s)" in ecrit


def test_commande_json(site, capsys):
    code = cli.main(["profiler", f"{site.racine}/json/variable", "--json", "--robots"])
    sortie = json.loads(capsys.readouterr().out)
    assert code == 0 and sortie["recommandation"] == "json" and sortie["bloc"] == "variable:data"
    assert sortie["requetes"] == 2 and sortie["robots"]["etat"] == "lu"


def test_commande_json_sans_robots_dit_ignore(site, capsys):
    code = cli.main(["profiler", f"{site.racine}/json/variable", "--json"])
    sortie = json.loads(capsys.readouterr().out)
    assert code == 0 and sortie["recommandation"] == "json" and sortie["robots"]["etat"] == "ignoré"
    assert sortie["robots"]["permis"] is True and sortie["robots"]["crawl_delay"] is None


def test_commande_json_n_ecrit_jamais_de_caractere_de_controle_brut(site, capsys):
    """Un texte hostile (C1, direction) venu de la page arrive échappé : la sortie reste ASCII et du JSON valide."""
    code = cli.main(["profiler", f"{site.racine}/profil/hostile", "--json"])
    sortie = capsys.readouterr().out
    assert code == 0 and sortie.isascii()
    assert "\x9b" not in sortie and "‮" not in sortie
    cles = next(b for b in json.loads(sortie)["json"]["blocs"] if b["bloc"] == "variable:data")["cles"]
    assert cles == ["titre\x9b‮", "autre"]  # rien n'est perdu : le JSON redonne le texte exact


def test_commande_texte_sur_un_refus_rend_zero(site, capsys):
    code = cli.main(["profiler", f"{site.racine}/profil/refus"])
    sortie = capsys.readouterr().out
    assert code == 0 and "Recommandation : ARRET" in sortie
    assert len(sortie.splitlines()) > 5 and "?" not in sortie  # une ligne par ligne, rien de remplacé


def test_commande_refuse_une_adresse_qui_n_en_est_pas_une(capsys):
    assert cli.main(["profiler", "pas-une-adresse"]) == cli.USAGE
    assert "Refus" in capsys.readouterr().err


def test_commande_respecte_le_perimetre(site, monkeypatch, capsys):
    monkeypatch.setenv("WISP_HOTES_AUTORISES", "exemple.test")
    code = cli.main(["profiler", f"{site.racine}/profil/texte", "--json"])
    sortie = json.loads(capsys.readouterr().out)
    assert code == 0 and sortie["recommandation"] == "arret" and site.requetes == []
