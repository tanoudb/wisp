"""Le départ par sitemap, de bout en bout : la commande `wisp`, le vrai moteur HTTP, le faux site local."""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.rapide import MoteurRapide
from wisp.recettes import RecetteInvalide, lire_texte


@pytest.fixture
def site():
    with SiteFactice(annonces=12, par_page=5) as s:
        yield s


FILTRE = r"filtre: '^/annonces/REF-\d+$'"


def depart(site: SiteFactice, chemin: str, *plus: str) -> str:
    return ", ".join([f"sitemap: '{site.racine}{chemin}'", "type: fiche", *plus])


def lancer(tmp_path: Path, site: SiteFactice, texte_depart: str, *options: str, commande: str = "lancer") -> int:
    sortie = ["--sortie", str(tmp_path / "sortie")]
    if commande == "reprendre":
        return cli.main(["recolte", "reprendre", "annonces-sitemap", *sortie, *options])
    recette = tmp_path / "recette.yaml"
    recette.write_text(site.recette_sitemap("{" + texte_depart + "}"), encoding="utf-8")
    return cli.main(["recolte", "lancer", str(recette), *sortie, "--robots", *options])


def resume(tmp_path: Path, passe: int = 1) -> dict:
    return json.loads((tmp_path / "sortie" / f"passe-{passe:03d}" / "resume.json").read_text(encoding="utf-8"))


def references(tmp_path: Path, passe: int = 1) -> list[str]:
    chemin = tmp_path / "sortie" / f"passe-{passe:03d}" / "annonces.jsonl"
    return sorted(json.loads(ligne)["reference"] for ligne in chemin.read_text(encoding="utf-8").splitlines())


TOUTES = [f"REF-{i:03d}" for i in range(1, 13)]


def test_le_depart_par_sitemap_recolte_les_fiches_filtrees(tmp_path, site, capsys):
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml", FILTRE)) == 0
    assert references(tmp_path) == TOUTES
    r = resume(tmp_path)
    s = r["sitemaps"]["departs"][0]
    assert r["sitemaps"]["requetes"] == 1 and r["pages"]["faites"] == 12  # le fichier n'est pas une page de récolte
    assert (s["adresses_lues"], s["avec_lastmod"], s["ecartees_par_filtre"], s["mises_en_file"]) == (13, 12, 1, 12)
    assert s["hors_hotes"] == 1 and s["invalides"] == 1  # l'adresse d'un autre hôte et « pas une adresse »
    assert "Sitemap" in capsys.readouterr().out
    # aucune page de liste demandée : on est parti du sitemap, on n'a parcouru aucune liste
    assert not [r for r in site.requetes if r.startswith("/annonces?")]


def test_index_imbrique_et_gzip_par_les_deux_formes(tmp_path, site):
    assert lancer(tmp_path, site, depart(site, "/sm/index.xml", FILTRE)) == 0
    assert references(tmp_path) == TOUTES
    fichiers = resume(tmp_path)["sitemaps"]["departs"][0]["fichiers"]
    assert [f["forme"] for f in fichiers] == ["sitemapindex", "urlset", "sitemapindex", "urlset"]
    assert resume(tmp_path)["sitemaps"]["requetes"] == 4


def test_gzip_par_content_encoding(tmp_path, site):
    assert lancer(tmp_path, site, depart(site, "/sm/ce.xml", FILTRE)) == 0
    assert references(tmp_path) == TOUTES


def test_sitemap_robots_lit_les_lignes_sitemap_du_robots_txt(tmp_path, site):
    site.sitemaps_annonces = ["/sm/index.xml"]
    texte = f"sitemap: robots, site: '{site.racine}', type: fiche, {FILTRE}"
    assert lancer(tmp_path, site, texte) == 0
    assert references(tmp_path) == TOUTES
    assert "/robots.txt" in resume(tmp_path)["sitemaps"]["departs"][0]["sitemap"]


def test_robots_sans_ligne_sitemap_arrete_avec_un_motif(tmp_path, site, capsys):
    texte = f"sitemap: robots, site: '{site.racine}', type: fiche"
    assert lancer(tmp_path, site, texte) == 1
    assert "n'annonce aucun sitemap" in capsys.readouterr().out
    assert not site.fiches_demandees()


def test_sitemap_illisible_ou_refuse_arrete_sans_page(tmp_path, site, capsys):
    assert lancer(tmp_path, site, depart(site, "/sm/casse.xml")) == 1
    assert "illisible" in capsys.readouterr().out
    assert not site.fiches_demandees()


def test_un_refus_du_site_sur_le_sitemap_est_une_alerte(tmp_path, site, capsys):
    assert lancer(tmp_path, site, depart(site, "/sm/refus.xml")) == 1
    assert "statut 403" in capsys.readouterr().out
    assert not site.fiches_demandees()


def test_robots_txt_interdit_le_sitemap(tmp_path):
    with SiteFactice(annonces=12, robots="User-agent: *\nDisallow: /sm/interdit.xml\n") as s:
        assert lancer(tmp_path, s, depart(s, "/sm/interdit.xml")) == 2  # refusé avant toute requête
        assert [r for r in s.requetes if r.startswith("/sm/")] == []
    with SiteFactice(annonces=12, robots="User-agent: *\nDisallow: /sm/niveau2.xml\n") as s:
        assert lancer(tmp_path, s, depart(s, "/sm/index.xml", FILTRE)) == 0  # un fichier enfant interdit : un motif
        assert "/sm/niveau2.xml" not in s.requetes
        assert any(
            "interdit par robots.txt" in str(f["motif"]) for f in resume(tmp_path)["sitemaps"]["departs"][0]["fichiers"]
        )
        assert references(tmp_path) == TOUTES[:6]


def test_bombe_gzip_servie_par_le_site_est_bornee(tmp_path, site, capsys):
    assert lancer(tmp_path, site, depart(site, "/sm/bombe.xml.gz")) == 1  # aucune adresse lisible : alerte, sans page
    assert "50 Mo décompressés" in capsys.readouterr().out
    assert not site.fiches_demandees()


def test_sitemap_enorme_borne_a_50000_adresses_et_plafonne_par_type(tmp_path, site):
    extra = "bornes: {par_type: {fiche: 12}}"
    recette = tmp_path / "recette.yaml"
    recette.write_text(site.recette_sitemap("{" + depart(site, "/sm/enorme.xml") + "}", extra=extra), encoding="utf-8")
    assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")]) == 0
    s = resume(tmp_path)["sitemaps"]["departs"][0]
    assert s["adresses_lues"] == 50_000 and "plus de 50000 adresses" in s["fichiers"][0]["motif"]
    assert s["mises_en_file"] == 12 and s["exclues_par_plafond"] == 49_988
    assert references(tmp_path) == TOUTES


def test_sans_lastmod_ni_option_la_regle_revisiter_decide(tmp_path, site):
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml", FILTRE)) == 0
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml", FILTRE)) == 0
    incr = resume(tmp_path, 2)["incrementale"]
    assert incr["active"] and incr["pages_evitees"] == 12 and incr["pages_inchangees"] == 0  # `revisiter: jamais`


def test_depuis_lastmod_ne_relit_que_les_adresses_au_lastmod_change(tmp_path, site):
    texte = depart(site, "/sm/tout.xml", FILTRE, "depuis_lastmod: true")
    assert lancer(tmp_path, site, texte) == 0
    assert len(site.fiches_demandees()) == 12

    site.lastmods[3] = "2026-12-01"
    site.lastmods[7] = "2026-12-02T08:00:00+01:00"
    avant = len(site.fiches_demandees())
    assert lancer(tmp_path, site, texte) == 0
    relues = site.fiches_demandees()[avant:]
    assert sorted(relues) == ["/annonces/REF-003", "/annonces/REF-007"]  # seules les deux adresses au lastmod changé
    r = resume(tmp_path, 2)
    assert r["incrementale"]["pages_inchangees"] == 10 and r["incrementale"]["pages_relues"] == 2
    assert r["pages"]["faites"] == 2 and r["pages"]["evitees"] == 10

    # troisième passe, rien ne change : plus aucune fiche relue
    avant = len(site.fiches_demandees())
    assert lancer(tmp_path, site, texte) == 0
    assert len(site.fiches_demandees()) == avant
    assert resume(tmp_path, 3)["incrementale"]["pages_inchangees"] == 12

    # une adresse sans lastmod suit `revisiter` (jamais, pour ce type) : elle n'est pas relue
    site.lastmods[5] = None
    assert lancer(tmp_path, site, texte) == 0
    assert site.fiches_demandees()[avant:] == []


def test_un_lastmod_qui_revient_a_la_date_d_avant_n_est_pas_relu_deux_fois(tmp_path, site):
    texte = depart(site, "/sm/tout.xml", FILTRE, "depuis_lastmod: true")
    assert lancer(tmp_path, site, texte) == 0
    site.lastmods[2] = "2026-12-01"
    assert lancer(tmp_path, site, texte) == 0  # relue (changée)
    avant = len(site.fiches_demandees())
    assert lancer(tmp_path, site, texte) == 0  # même date que la lecture précédente : inchangée
    assert len(site.fiches_demandees()) == avant


def test_une_reprise_ne_relit_que_les_sitemaps_pas_encore_lus(tmp_path, site):
    # passe coupée après la lecture du sitemap : la reprise ne le relit pas
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml", FILTRE), "--pages-max", "3") == 0
    assert resume(tmp_path)["pages"]["a_faire"] == 9
    demandes = len([r for r in site.requetes if r.startswith("/sm/")])
    assert lancer(tmp_path, site, "", commande="reprendre") == 0
    assert len([r for r in site.requetes if r.startswith("/sm/")]) == demandes
    assert references(tmp_path) == TOUTES


def test_le_moteur_auto_lit_le_sitemap_par_le_cran_http_sans_monter(tmp_path, site):
    # Le fichier est lu tel quel, borné, par le cran HTTP seul ; les fiches suivent par `auto`, sans montée.
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml", FILTRE), "--moteur", "auto") == 0
    assert references(tmp_path) == TOUTES
    r = resume(tmp_path)
    assert r["sitemaps"]["requetes"] == 1 and r["pages"]["faites"] == 12
    assert r["escalade"]["niveau_atteint"] == "rapide" and not r["escalade"]["montees"]
    assert r["escalade"]["lectures_par_niveau"]["navigateur"] == 0


def test_le_moteur_auto_lit_un_index_et_un_gzip(tmp_path, site):
    assert lancer(tmp_path, site, depart(site, "/sm/index.xml", FILTRE), "--moteur", "auto") == 0
    assert references(tmp_path) == TOUTES
    assert resume(tmp_path)["sitemaps"]["requetes"] == 4


def test_le_moteur_auto_ne_monte_pas_sur_un_sitemap_refuse(tmp_path, site, capsys):
    # un refus du fichier arrête la passe sur une alerte : jamais de montée au navigateur pour un fichier XML
    assert lancer(tmp_path, site, depart(site, "/sm/refus.xml"), "--moteur", "auto") == 1
    assert "statut 403" in capsys.readouterr().out
    assert not resume(tmp_path)["escalade"]["montees"]


def test_un_sitemap_refuse_le_moteur_navigateur_et_les_identites(tmp_path, site, capsys):
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml"), "--moteur", "navigateur") == 2
    assert "moteur http" in capsys.readouterr().err
    assert lancer(tmp_path, site, depart(site, "/sm/tout.xml"), "--identites", "a,b") == 2
    assert not [r for r in site.requetes if r.startswith("/sm/")]


# --- La recette -----------------------------------------------------------------------------------------------------


def _recette(depart_texte: str) -> str:
    return f"""recette: 1
nom: essai
hotes: [exemple.test]
autorisation: accord
depart: [{depart_texte}]
pages: {{fiche: {{url: '^/p/\\d+$'}}}}
"""


@pytest.mark.parametrize(
    ("depart_texte", "message"),
    [
        ("{type: fiche}", "url (une adresse) OU sitemap"),
        ("{url: 'https://exemple.test/p/1', sitemap: 'https://exemple.test/s.xml', type: fiche}", "pas les deux"),
        ("{url: 'https://exemple.test/p/1', type: fiche, filtre: 'p'}", "filtre n'a de sens qu'avec sitemap"),
        ("{url: 'https://exemple.test/p/1', type: fiche, depuis_lastmod: true}", "depuis_lastmod n'a de sens"),
        ("{sitemap: 'https://autre.test/s.xml', type: fiche}", "n'est pas dans hotes"),
        ("{sitemap: 'pas-une-adresse', type: fiche}", "adresse http(s) complète attendue"),
        ("{sitemap: robots, type: fiche}", "site (l'origine du site)"),
        ("{sitemap: 'https://exemple.test/s.xml', site: 'https://exemple.test', type: fiche}", "site (l'origine"),
        ("{sitemap: 'https://exemple.test/s.xml', type: fiche, filtre: '(a+)+$'}", "filtre"),
        ("{sitemap: 'https://exemple.test/s.xml', type: fiche, fichiers_max: 0}", "fichiers_max"),
        ("{sitemap: 'https://exemple.test/s.xml', type: inconnu}", "absent de pages"),
    ],
)
def test_la_recette_refuse_un_depart_sitemap_fautif(depart_texte, message):
    with pytest.raises(RecetteInvalide) as erreur:
        lire_texte(_recette(depart_texte))
    assert message in str(erreur.value)


def test_la_recette_accepte_un_depart_sitemap():
    recette = lire_texte(
        _recette("{sitemap: 'https://exemple.test/s.xml', type: fiche, filtre: '^/p/\\d+$', depuis_lastmod: true}")
    )
    d = recette.depart[0]
    assert (d.sitemap, d.url, d.depuis_lastmod, d.fichiers_max) == ("https://exemple.test/s.xml", None, True, 50)


@pytest.mark.budget
def test_bombe_annoncee_par_content_encoding_est_coupee_a_la_borne_par_le_moteur(site):
    """Le client décompresse seul un `Content-Encoding` : la lecture bornée du moteur coupe à la borne, au vol, sans
    lire les 2 Go de zéros que la bombe contient."""
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        avant = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        debut = time.perf_counter()
        reponse = moteur.lire_borne(f"{site.racine}/sm/bombe-ce.xml", 5 * 1024 * 1024)
        duree = time.perf_counter() - debut
        apres = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    finally:
        moteur.fermer()
    assert reponse.tronque and len(reponse.corps) == 5 * 1024 * 1024
    assert duree < 10
    octets = 1 if sys.platform == "darwin" else 1024  # ru_maxrss : octets sous macOS, Kio sous Linux
    assert (apres - avant) * octets < 400 * 1024 * 1024  # loin des 2 Go de la bombe


def test_le_budget_d_adresses_est_partage_par_tous_les_sitemaps_annonces(tmp_path, site, monkeypatch):
    from wisp.parcours import sitemaps

    monkeypatch.setattr(sitemaps, "ADRESSES_TOTAL_MAX", 8)
    site.sitemaps_annonces = ["/sm/a.xml", "/sm/tout.xml", "/sm/ce.xml"]  # 6 + 13 + 13 adresses
    texte = f"sitemap: robots, site: '{site.racine}', type: fiche, {FILTRE}"
    assert lancer(tmp_path, site, texte) == 0
    depart_resume = resume(tmp_path)["sitemaps"]["departs"][0]
    assert depart_resume["adresses_lues"] == 8
    assert len(references(tmp_path)) <= 8
    assert any("adresses en tout" in f["motif"] for f in depart_resume["fichiers"] if f["motif"])
    assert "/sm/ce.xml" not in site.requetes  # le budget est épuisé : le troisième fichier n'est pas demandé
