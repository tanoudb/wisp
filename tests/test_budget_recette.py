"""Le budget de volume par hôte gardé entre deux commandes : `wisp recolte lancer <recette> --budget FICHIER.json`.

Une recette qui déclare `sources:` est jouée en une seule commande multi-source ; `--budget` relit le budget
au début (les mesures encore dans la fenêtre, à l'horloge murale) et l'écrit à la fin (écriture atomique,
même si aucune source ne rend de données). Une source à son seuil dès le début de la deuxième commande
n'est pas réessayée ; un fichier illisible est refusé avant toute page (code 2), jamais remplacé ; `--budget`
sans `sources:` ou avec `--identites` est refusé avant toute page. Deux faux sites locaux (`a.localhost` et
`b.localhost`, `tests/site_factice.py`) : aucun réseau.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from site_factice import SiteFactice
from test_multisource_recolte import (
    pages_annonces,
    preparer,
    source_a,
    source_b,
    texte_recette,
)

from wisp import cli
from wisp.sources import BUDGET_VERSION


def lancer(multi: Path, sortie: Path, *options: str) -> int:
    return cli.main(["recolte", "lancer", str(multi), "--sortie", str(sortie), *options])


def evenements(budget: Path) -> list[list[object]]:
    return json.loads(budget.read_text(encoding="utf-8"))["evenements"]


# --- Le budget se garde d'une commande à l'autre -----------------------------------------------


def test_le_budget_se_garde_d_une_commande_a_l_autre(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        # a : plafond 3 (marge 0,8 : 2 pages permises, puis son seuil) ; b : plafond 50 (ouvert)
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        budget = tmp_path / "budget.json"
        # 1re commande : le fichier n'existe pas encore (budget neuf), a s'arrête à son seuil, b va au bout
        code_1 = lancer(multi, tmp_path / "sortie-1", "--budget", str(budget))
        sortie_1 = capsys.readouterr().out
        assert code_1 == 0
        assert "Budget relu" not in sortie_1
        assert "a : code 1 (à son seuil, laissée (2 pages))" in sortie_1
        assert "b : code 0 (réussi)" in sortie_1
        assert "source(s) retenue(s) : b" in sortie_1
        assert "Une seule source retenue (b) : rien à recouper." in sortie_1
        assert pages_annonces(site_a) == 2 and pages_annonces(site_b) == 6
        etat = json.loads(budget.read_text(encoding="utf-8"))
        assert etat["version"] == BUDGET_VERSION
        assert etat["plafonds"] == {"a.localhost": 3, "b.localhost": 50}
        assert etat["fenetre_s"] == 3600.0 and etat["marge"] == 0.8
        assert [e[1] for e in etat["evenements"]] == ["a.localhost"] * 2 + ["b.localhost"] * 6
        # 2e commande : a est à son seuil dès le début (2 mesures relues, jamais réessayée), b continue
        code_2 = lancer(multi, tmp_path / "sortie-2", "--budget", str(budget))
        sortie_2 = capsys.readouterr().out
        assert code_2 == 0
        assert "Budget relu : 8 événement(s) encore dans la fenêtre." in sortie_2
        assert "a : code 0 (à son seuil, laissée)" in sortie_2
        assert "b : code 0 (réussi)" in sortie_2
        assert "source(s) retenue(s) : b" in sortie_2
        assert pages_annonces(site_a) == 2  # aucune page de a dans la 2e commande
        assert pages_annonces(site_b) == 12  # 6 pages plus 6
        assert [e[1] for e in evenements(budget)] == ["a.localhost"] * 2 + ["b.localhost"] * 12


def test_sans_budget_la_deuxieme_commande_reessaie_la_source_a_son_seuil(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        assert lancer(multi, tmp_path / "sortie-1") == 0
        capsys.readouterr()
        assert lancer(multi, tmp_path / "sortie-2") == 0
        sortie_2 = capsys.readouterr().out
        assert "Budget relu" not in sortie_2
        assert "a : code 1 (à son seuil, laissée (2 pages))" in sortie_2
        assert "b : code 0 (réussi)" in sortie_2
        assert pages_annonces(site_a) == 4  # 2 pages à chaque commande
        assert pages_annonces(site_b) == 12
        assert not any(tmp_path.glob("*.json"))  # aucun fichier de budget sans --budget


# --- Le fichier du budget : illisible, hors fenêtre, ou aucune source retenue --------------------


def test_un_budget_illisible_est_refuse_avant_toute_page(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(), source_b()])
        budget = tmp_path / "budget.json"
        budget.write_text("{pas du json", encoding="utf-8")
        code = lancer(multi, tmp_path / "sortie", "--budget", str(budget))
        sortie = capsys.readouterr()
        assert code == 2
        assert "Refus : budget illisible" in sortie.err and "JSON invalide" in sortie.err
        assert pages_annonces(site_a) == 0 and pages_annonces(site_b) == 0
        assert not (tmp_path / "sortie").exists()
        assert budget.read_text(encoding="utf-8") == "{pas du json"  # jamais remplacé


def test_les_mesures_hors_fenetre_ne_comptent_plus(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        budget = tmp_path / "budget.json"
        vieux = time.time() - 7200  # il y a deux heures : hors de la fenêtre de 3600 s
        budget.write_text(
            json.dumps(
                {
                    "version": BUDGET_VERSION,
                    "fenetre_s": 3600.0,
                    "marge": 0.8,
                    "plafonds": {"a.localhost": 3, "b.localhost": 50},
                    "plafond_par_ip": None,
                    "evenements": [[vieux, "a.localhost", 2], [vieux, "b.localhost", 6]],
                    "evenements_par_ip": [],
                }
            ),
            encoding="utf-8",
        )
        code = lancer(multi, tmp_path / "sortie", "--budget", str(budget))
        sortie = capsys.readouterr().out
        assert code == 0
        assert "Budget relu" not in sortie  # les deux vieilles mesures sont écartées
        assert "a : code 1 (à son seuil, laissée (2 pages))" in sortie
        assert "b : code 0 (réussi)" in sortie
        assert pages_annonces(site_a) == 2
        assert [e[1] for e in evenements(budget)] == ["a.localhost"] * 2 + ["b.localhost"] * 6


def test_le_budget_est_ecrit_meme_si_aucune_source_ne_rend_rien(tmp_path: Path, capsys) -> None:
    with (
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_a,
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_b,
    ):
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=50), source_b(plafond=50)])
        budget = tmp_path / "budget.json"
        code = lancer(multi, tmp_path / "sortie", "--budget", str(budget))
        sortie = capsys.readouterr().out
        assert code == 1
        assert "aucune source n'a rendu de données" in sortie
        assert pages_annonces(site_a) == 2 and pages_annonces(site_b) == 2
        assert [e[1] for e in evenements(budget)] == ["a.localhost"] * 2 + ["b.localhost"] * 2


def test_le_budget_est_cree_meme_sans_son_dossier(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        budget = tmp_path / "neuf" / "sous" / "budget.json"
        assert lancer(multi, tmp_path / "sortie", "--budget", str(budget)) == 0
        capsys.readouterr()
        assert budget.is_file() and budget.parent.is_dir()
        assert not (tmp_path / "neuf" / "sous" / "budget.json.tmp").exists()


# --- Les refus avant toute page : sans `sources:`, ou avec `--identites` -------------------------


def test_budget_refuse_pour_une_recette_sans_sources(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        simple = tmp_path / "simple.yaml"
        simple.write_text(texte_recette("a.localhost", site_a.port, "simple"), encoding="utf-8")
        budget = tmp_path / "budget.json"
        code = lancer(simple, tmp_path / "sortie", "--budget", str(budget))
        sortie = capsys.readouterr()
        assert code == 2
        assert "Refus : --budget : la recette doit déclarer `sources:`" in sortie.err
        assert pages_annonces(site_a) == 0 and pages_annonces(site_b) == 0
        assert not budget.exists() and not (tmp_path / "sortie").exists()


def test_budget_refuse_avec_les_identites(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        simple = tmp_path / "simple.yaml"
        simple.write_text(texte_recette("a.localhost", site_a.port, "simple"), encoding="utf-8")
        budget = tmp_path / "budget.json"
        code = lancer(simple, tmp_path / "sortie", "--identites", "a,b", "--budget", str(budget))
        sortie = capsys.readouterr()
        assert code == 2
        assert "Refus : --budget ne va pas avec `--identites`" in sortie.err
        assert pages_annonces(site_a) == 0 and pages_annonces(site_b) == 0
        assert not budget.exists() and not (tmp_path / "sortie").exists()
