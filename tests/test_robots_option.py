"""`robots.txt` est ignoré par défaut (comme Scrapling et Crawl4AI) et respecté sur option (`--robots`, ou
`robots: {respecter: true}` dans la recette). Ignoré : ni `Disallow`, ni `Crawl-delay`. Respecté : les pages interdites
et le `Crawl-delay` strict. Dans les deux cas, le ralentissement sur 429 et `Retry-After` reste actif."""

from __future__ import annotations

import dataclasses
import json
import random

import pytest
from banc_methodes import Serveur, html_ssr
from site_factice import SiteFactice

from wisp import cli
from wisp.parcours import Options, Parcours, RefusParcours
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte
from wisp.rythme import DebitHote

DEMANDE = "titre, prix, ville et lien de chaque annonce"
TOUT_INTERDIT = "User-agent: *\nDisallow: /\n"
DELAI = "User-agent: *\nCrawl-delay: 1\nAllow: /\n"


def avec_robots(texte: str):
    return lambda racine: dataclasses.replace(html_ssr(racine, 2), robots=texte)


def ecarts(serveur: Serveur) -> list[float]:
    instants = [t for (_, chemin), t in zip(serveur.requetes, serveur.instants, strict=True) if chemin != "/robots.txt"]
    return [b - a for a, b in zip(instants, instants[1:], strict=False)]


# ── La commande ────────────────────────────────────────────────────────────
def test_par_defaut_la_commande_ignore_disallow(tmp_path):
    with Serveur(avec_robots(TOUT_INTERDIT)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
    assert code == 0
    assert any(chemin != "/robots.txt" for _, chemin in serveur.requetes)


def test_avec_robots_la_commande_refuse_une_page_interdite(tmp_path):
    with Serveur(avec_robots(TOUT_INTERDIT)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--robots"])
    assert code != 0
    assert all(chemin == "/robots.txt" for _, chemin in serveur.requetes), serveur.requetes


@pytest.mark.budget
def test_par_defaut_la_commande_ignore_le_crawl_delay(tmp_path):
    with Serveur(avec_robots(DELAI)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
        mesures = ecarts(serveur)
    assert code == 0 and mesures
    assert min(mesures) < 0.9, [round(m, 3) for m in mesures]


def test_avec_robots_la_commande_applique_le_crawl_delay_strict(tmp_path):
    with Serveur(avec_robots(DELAI)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--robots"])
        mesures = ecarts(serveur)
    assert code == 0 and len(mesures) >= 2
    assert min(mesures) >= 1.0, [round(m, 3) for m in mesures]


def test_le_rapport_dit_que_robots_est_ignore_par_defaut(tmp_path, capsys):
    with Serveur(avec_robots(DELAI)) as serveur:
        assert cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)]) == 0
    assert "robots.txt ignoré" in capsys.readouterr().out


def test_le_rapport_dit_les_regles_appliquees_avec_robots(tmp_path, capsys):
    texte = "User-agent: *\nCrawl-delay: 1\nDisallow: /prive\n"
    with Serveur(avec_robots(texte)) as serveur:
        assert cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--robots"]) == 0
    sortie = capsys.readouterr().out
    assert "robots.txt respecté" in sortie and "Crawl-delay 1 s" in sortie and "1 règle(s)" in sortie


# ── La récolte (recette) ───────────────────────────────────────────────────
def parcourir(tmp_path, site: SiteFactice, suite_recette: str = "", **options):
    texte = site.recette() + suite_recette
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", MoteurRapide(("127.0.0.1",), ("127.0.0.1",)),
        tmp_path, Options(pages_max=3, **options),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip
    return parcours.lancer()


def test_la_recolte_ignore_robots_par_defaut(tmp_path):
    with SiteFactice(annonces=6, par_page=3, robots=TOUT_INTERDIT) as site:
        assert parcourir(tmp_path, site).code == 0
        assert "/robots.txt" not in site.requetes  # pas lu : ni Disallow ni Crawl-delay


def test_la_recolte_respecte_robots_sur_option(tmp_path):
    with SiteFactice(annonces=6, par_page=3, robots=TOUT_INTERDIT) as site:
        with pytest.raises(RefusParcours, match="robots.txt interdit"):
            parcourir(tmp_path, site, respecter_robots=True)
        assert "/robots.txt" in site.requetes


def test_la_recette_peut_demander_de_respecter_robots(tmp_path):
    with SiteFactice(annonces=6, par_page=3, robots=TOUT_INTERDIT) as site:
        with pytest.raises(RefusParcours, match="robots.txt interdit"):
            parcourir(tmp_path, site, "\nrobots:\n  respecter: true\n")


def test_une_page_de_defi_a_la_place_du_fichier_rien_n_est_permis(tmp_path):
    """Le site rend 403 et la page du défi pour `/robots.txt` : le fichier n'est pas lu, donc rien n'est permis."""
    with SiteFactice(annonces=6, par_page=3, robots_defi=True) as site:
        with pytest.raises(RefusParcours, match="robots.txt non lu"):
            parcourir(tmp_path, site, respecter_robots=True)
        assert site.requetes == ["/robots.txt"]  # aucune page demandée


def test_une_page_de_defi_servie_en_200_rien_n_est_permis(tmp_path):
    """Le site rend 200 et la page du défi (un CDN peut la rendre en 200) : même refus, avant toute page."""
    with SiteFactice(annonces=6, par_page=3, robots_defi="200") as site:
        with pytest.raises(RefusParcours, match=r"robots\.txt non lu \(page de vérification, statut 200\)"):
            parcourir(tmp_path, site, respecter_robots=True)
        assert site.requetes == ["/robots.txt"]  # aucune page demandée


def test_le_resume_dit_que_robots_est_ignore_par_defaut(tmp_path):
    with SiteFactice(annonces=6, par_page=3) as site:
        bilan = parcourir(tmp_path, site)
    assert "ignor" in json.dumps(bilan.resume, ensure_ascii=False)


def test_le_resume_dit_les_regles_appliquees_avec_robots(tmp_path):
    with SiteFactice(annonces=6, par_page=3, robots="User-agent: *\nDisallow: /prive\n") as site:
        bilan = parcourir(tmp_path, site, respecter_robots=True)
    assert "/prive" in json.dumps(bilan.resume, ensure_ascii=False)


# ── Le ralentissement ne se coupe pas ──────────────────────────────────────
def test_le_debit_adaptatif_note_chaque_reponse_meme_quand_robots_est_ignore(tmp_path, monkeypatch):
    notes: list[int | None] = []
    noter = DebitHote.noter

    def noter_et_compter(self, hote, statut, *args, **kwargs):
        notes.append(statut)
        return noter(self, hote, statut, *args, **kwargs)

    monkeypatch.setattr(DebitHote, "noter", noter_et_compter)
    with SiteFactice(annonces=6, par_page=3) as site:
        assert parcourir(tmp_path, site).code == 0
    assert 200 in notes


def test_un_retry_after_interdit_toute_requete_avant_l_echeance_sans_robots():
    debit = DebitHote()
    assert debit.noter("a.test", 429, {"retry-after": "7"}, 0.1).attente_s >= 7
