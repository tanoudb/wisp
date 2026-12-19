"""Le budget de volume par hôte entre deux cycles de `wisp recolte veiller` : `--budget` et `--plafond HOTE=N`.

`sources.BudgetVolume.attente_pour` / `plafonds`, `veille.attente_du_budget`, `ConfigurationVeille.budget`,
`BilanVeille.attentes_budget`, ligne `budget` au journal (`attente_s`, `reprise`, `hote`), `--budget FICHIER.json`
et `--plafond HOTE=N` sur `wisp recolte veiller` (relu avant toute page, écrit dans un `finally`, même sur un
code non nul ; fichier illisible ou plafond invalide : code 2, avant toute page, jamais remplacé ; `--plafond` sans
`--budget`, `--budget` sans plafond applicable : code 2 ; sans `--budget`, rien ne change). Aucun réseau : faux
site local (`tests/site_factice.py`) et horloges factices.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from site_factice import SiteFactice

from wisp import cli, veille
from wisp.multisource import PlanSources
from wisp.sources import BUDGET_VERSION, BudgetVolume

HOTE = "127.0.0.1"


def _passe(recette: str = "test", passe: int = 1, code: int = 0) -> veille.ResultatPasse:
    return veille.ResultatPasse(
        recette=recette, code=code, statut="terminee" if code == 0 else "arretee", passe=passe, dossier_passe=None
    )


def _lignes_journal(chemin: Path) -> list[dict[str, Any]]:
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


class _Horloge:
    """Horloge factice commune : datetime (veille) et secondes (budget de volume) avancent ensemble."""

    def __init__(self, debut: datetime) -> None:
        self.maintenant = debut
        self.secondes = debut.timestamp()
        self.dormis: list[float] = []

    def lire_datetime(self) -> datetime:
        return self.maintenant

    def lire_float(self) -> float:
        return self.secondes

    def dormir(self, delai: float) -> None:
        self.dormis.append(delai)
        self.maintenant += timedelta(seconds=delai)
        self.secondes += delai


@contextlib.contextmanager
def _horloge_factice(monkeypatch: pytest.MonkeyPatch, horloge: _Horloge):
    monkeypatch.setattr(veille, "_horodatage_defaut", horloge.lire_datetime)
    monkeypatch.setattr(veille.time, "sleep", horloge.dormir)
    monkeypatch.setattr(veille, "_horloge_murale", horloge.lire_float)
    yield horloge


# ═══ BudgetVolume : attente jusqu'à la fenêtre ═══════════════════════════════════════════════════════


def test_attente_pour_donne_les_secondes_jusqu_a_la_fenetre():
    assert veille.FENETRE_BUDGET_S == PlanSources(sources=()).fenetre_s
    assert veille.MARGE_BUDGET == PlanSources(sources=()).marge

    t = [1000.0]

    def horloge() -> float:
        return t[0]

    budget = BudgetVolume({"127.0.0.1": 3}, 3600, 0.8, horloge=horloge)
    assert budget.plafonds == {"127.0.0.1": 3}
    copies = budget.plafonds
    copies["127.0.0.1"] = 99
    assert budget.plafonds == {"127.0.0.1": 3}  # une copie : le budget ne change pas par elle

    budget.enregistrer("127.0.0.1")
    budget.enregistrer("127.0.0.1")
    # Plafond 3, marge 0,8 : 2 pages permises (2 + 1 > 2,4) ; la 1re mesure doit sortir de la fenêtre.
    assert budget.decision("127.0.0.1") == "basculer"
    assert budget.attente_pour("127.0.0.1") == 3600.0
    t[0] += 100.0
    assert budget.attente_pour("127.0.0.1") == 3500.0
    t[0] = 4600.0  # la mesure de 1000 est sortie de la fenêtre (instant <= 4600 - 3600)
    assert budget.decision("127.0.0.1") == "continuer"
    assert budget.attente_pour("127.0.0.1") == 0.0


def test_attente_pour_refuse_un_plafond_qui_ne_laisse_aucune_page():
    budget = BudgetVolume({"127.0.0.1": 1}, 3600, 0.8, horloge=lambda: 0.0)
    with pytest.raises(ValueError, match="attendre n'y suffit pas"):
        budget.attente_pour("127.0.0.1")
    with pytest.raises(ValueError, match="positive"):
        BudgetVolume({"127.0.0.1": 3}, 3600, 0.8).attente_pour("127.0.0.1", demande=0)


def test_attente_pour_par_adresse_et_hote_sans_plafond():
    t = [0.0]
    budget = BudgetVolume({"127.0.0.1": 50}, 3600, 0.8, plafond_par_ip=2, horloge=lambda: t[0])
    budget.enregistrer("127.0.0.1", ip="10.0.0.1")
    assert budget.decision("127.0.0.1", ip="10.0.0.1") == "basculer"
    assert budget.attente_pour("127.0.0.1", ip="10.0.0.1") == 3600.0
    assert budget.attente_pour("127.0.0.1", ip="10.0.0.2") == 0.0
    assert budget.attente_pour("127.0.0.1") == 0.0  # hôte ouvert (plafond 50), adresse à son seuil
    assert budget.attente_pour("autre.localhost") == 0.0  # aucun plafond : aucune attente


def test_attente_du_budget_prend_l_hote_le_plus_serre():
    t = [0.0]
    budget = BudgetVolume({"a.localhost": 2, "b.localhost": 2}, 3600, 0.8, horloge=lambda: t[0])
    assert veille.attente_du_budget(budget) is None
    budget.enregistrer("b.localhost")
    t[0] = 500.0
    budget.enregistrer("a.localhost")
    # b expire à 3600, a à 4100 : a fait attendre le plus longtemps.
    assert veille.attente_du_budget(budget) == ("a.localhost", 3600.0)
    t[0] = 3600.0  # la mesure de b est sortie de la fenêtre (0 <= 3600 - 3600) ; a expire à 4100
    assert veille.attente_du_budget(budget) == ("a.localhost", 500.0)
    t[0] = 4100.0
    assert veille.attente_du_budget(budget) is None


# ═══ Boucle `veiller` avec budget : attente avant le cycle ══════════════════════════════════════════


def test_veiller_attend_la_fenetre_du_budget_avant_le_cycle(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    horloge = _Horloge(datetime(2026, 12, 19, 12, 0, tzinfo=UTC))
    compteur = BudgetVolume({HOTE: 2}, 3600, 0.8, horloge=horloge.lire_float)
    passes_vues: list[datetime] = []

    def passe(_chemin: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire_datetime())
        compteur.enregistrer(HOTE)
        return _passe(passe=len(passes_vues))

    config = veille.ConfigurationVeille(intervalle_s=0.0, cycles_max=3, jitter=0.0, journal=journal, budget=compteur)
    bilan = veille.veiller(
        [recette], passe, config, horloge=horloge.lire_datetime, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )

    assert bilan == veille.BilanVeille(cycles=3, passes=3, alertes=0, arret="cycles", attentes_budget=2)
    assert passes_vues == [
        datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 19, 13, 0, tzinfo=UTC),
        datetime(2026, 12, 19, 14, 0, tzinfo=UTC),
    ]
    assert horloge.dormis == [3600.0, 3600.0]
    lignes = _lignes_journal(journal)
    assert len(lignes) == 5
    assert [(bool(ligne.get("budget")), ligne["cycle"]) for ligne in lignes] == [
        (False, 1),
        (True, 1),
        (False, 2),
        (True, 2),
        (False, 3),
    ]
    attentes = [ligne for ligne in lignes if ligne.get("budget")]
    assert attentes[0] == {
        "cycle": 1,
        "horodatage": "2026-12-19T12:00:00+00:00",
        "budget": True,
        "hote": HOTE,
        "attente_s": 3600.0,
        "reprise": "2026-12-19T13:00:00+00:00",
    }
    assert attentes[1]["reprise"] == "2026-12-19T14:00:00+00:00"


def test_veiller_sans_budget_rien_ne_change(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    horloge = _Horloge(datetime(2026, 12, 19, 12, 0, tzinfo=UTC))
    passes_vues: list[datetime] = []

    def passe(_chemin: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire_datetime())
        return _passe(passe=len(passes_vues))

    config = veille.ConfigurationVeille(intervalle_s=0.0, cycles_max=2, jitter=0.0, journal=journal)
    bilan = veille.veiller([recette], passe, config, horloge=horloge.lire_datetime, dormir=horloge.dormir)

    assert bilan == veille.BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles")
    assert bilan.attentes_budget == 0
    assert passes_vues == [
        datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
    ]
    assert horloge.dormis == []
    lignes = _lignes_journal(journal)
    assert len(lignes) == 2 and all("budget" not in ligne for ligne in lignes)


def test_sigterm_reveille_l_attente_du_budget(tmp_path: Path):
    maintenant = datetime.now().astimezone()
    compteur = BudgetVolume({HOTE: 2}, veille.FENETRE_BUDGET_S, veille.MARGE_BUDGET, horloge=time.time)
    compteur.enregistrer(HOTE)  # à son seuil : la veille doit attendre la fenêtre (3600 s)
    journal = tmp_path / "veille.jsonl"
    geste_avant = signal.getsignal(signal.SIGTERM)
    passes: list[int] = []

    def passe(_chemin: Path) -> veille.ResultatPasse:
        passes.append(1)
        return _passe()

    def envoyer() -> None:
        time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=envoyer, daemon=True).start()
    debut_mesure = time.monotonic()
    config = veille.ConfigurationVeille(intervalle_s=30.0, journal=journal, budget=compteur)
    bilan = veille.veiller([Path("r.yaml")], passe, config, horloge=lambda: maintenant)
    ecoule = time.monotonic() - debut_mesure

    assert bilan.arret == "interrompue"
    assert bilan.attentes_budget == 1 and passes == []
    assert ecoule < 10, f"l'attente du budget n'a pas été réveillée ({ecoule:.1f} s)"
    assert signal.getsignal(signal.SIGTERM) is geste_avant
    lignes = _lignes_journal(journal)
    assert len(lignes) == 1
    assert lignes[0]["budget"] is True and lignes[0]["hote"] == HOTE
    assert lignes[0]["attente_s"] > 3000 and lignes[0]["reprise"]


# ═══ Commande : `--budget` et `--plafond HOTE=N` ═══════════════════════════════════════════════════


def _recette(dossier: Path, texte: str, nom: str = "catalogue") -> Path:
    chemin = dossier / f"{nom}.yaml"
    chemin.write_text(texte, encoding="utf-8")
    return chemin


def _cli(recette: Path, sortie: Path, *options: str) -> int:
    return cli.main(["recolte", "veiller", str(recette), *options, "--sans-notif", "--sortie", str(sortie)])


def test_cli_sans_budget_la_veille_relit_ses_recettes_a_chaque_cycle(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        sortie = tmp_path / "sortie"
        code = _cli(recette, sortie, "--cycles", "3", "--intervalle", "0")
    flux = capsys.readouterr()
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "3 cycle(s)" in flux.out and "3 passe(s)" in flux.out and "attente(s) au budget" not in flux.out
    assert len(site.requetes) == 14  # 1re passe 10 pages (2 listes + 8 fiches), puis 2 listes (fiches évitées)
    pages = [
        json.loads(p.read_text(encoding="utf-8"))["pages"]["faites"] for p in sorted(sortie.glob("passe-*/resume.json"))
    ]
    assert pages == [10, 2, 2]
    lignes = _lignes_journal(sortie / "veille.jsonl")
    assert len(lignes) == 3 and all(ligne["code"] == 0 and ligne["statut"] == "terminee" for ligne in lignes)
    assert not list(tmp_path.glob("*.json"))  # aucun fichier de budget sans --budget


def test_cli_budget_garde_le_budget_entre_deux_commandes(tmp_path: Path, capsys, monkeypatch):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        # Plafond 2 (marge 0,8) : 1 page permise par fenêtre de 3600 s ; la passe s'arrête à son seuil.
        horloge = _Horloge(datetime(2026, 12, 19, 12, 0, tzinfo=UTC))
        with _horloge_factice(monkeypatch, horloge):
            code_1 = _cli(
                recette, tmp_path / "sortie-1", "--budget", str(budget), "--plafond", f"{HOTE}=2",
                "--cycles", "3", "--intervalle", "0",
            )  # fmt: skip
        flux_1 = capsys.readouterr()
        assert code_1 == 0, f"out={flux_1.out}\nerr={flux_1.err}"
        assert "Budget relu" not in flux_1.out
        assert "3 cycle(s)" in flux_1.out and "3 passe(s)" in flux_1.out
        assert "2 attente(s) au budget" in flux_1.out
        assert len(site.requetes) == 3  # une page par cycle, la passe s'arrête à son seuil
        assert horloge.dormis == [3600.0, 3600.0]
        lignes_1 = _lignes_journal(tmp_path / "sortie-1" / "veille.jsonl")
        assert len(lignes_1) == 5
        assert [ligne["statut"] for ligne in lignes_1 if "recette" in ligne] == ["budget", "budget", "budget"]
        attentes = [ligne for ligne in lignes_1 if ligne.get("budget")]
        assert [ligne["attente_s"] for ligne in attentes] == [3600.0, 3600.0]
        assert all(ligne["hote"] == HOTE for ligne in attentes)
        assert [ligne["reprise"] for ligne in attentes] == [
            "2026-12-19T13:00:00+00:00",
            "2026-12-19T14:00:00+00:00",
        ]
        etat = json.loads(budget.read_text(encoding="utf-8"))
        assert etat["version"] == BUDGET_VERSION
        assert etat["plafonds"] == {HOTE: 2}
        assert etat["fenetre_s"] == 3600.0 and etat["marge"] == 0.8
        assert len(etat["evenements"]) == 1
        assert etat["evenements"][0][0] == datetime(2026, 12, 19, 14, 0, tzinfo=UTC).timestamp()

        # 2e commande, même fichier : la mesure relue met l'hôte à son seuil, la veille attend la fenêtre.
        horloge = _Horloge(datetime(2026, 12, 19, 14, 0, tzinfo=UTC))
        with _horloge_factice(monkeypatch, horloge):
            code_2 = _cli(
                recette, tmp_path / "sortie-2", "--budget", str(budget), "--plafond", f"{HOTE}=2",
                "--cycles", "1", "--intervalle", "0",
            )  # fmt: skip
        flux_2 = capsys.readouterr()
        assert code_2 == 0, f"out={flux_2.out}\nerr={flux_2.err}"
        assert "Budget relu : 1 événement(s) encore dans la fenêtre." in flux_2.out
        assert "1 cycle(s)" in flux_2.out and "1 passe(s)" in flux_2.out
        assert "1 attente(s) au budget" in flux_2.out
        assert len(site.requetes) == 4  # une page de plus seulement
        assert horloge.dormis == [3600.0]
        etat = json.loads(budget.read_text(encoding="utf-8"))
        assert len(etat["evenements"]) == 1
        assert etat["evenements"][0][0] == datetime(2026, 12, 19, 15, 0, tzinfo=UTC).timestamp()


def test_cli_budget_partage_entre_deux_recettes(tmp_path: Path, capsys, monkeypatch):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette_a = _recette(tmp_path, site.recette(nom="catalogue-a"), "catalogue-a")
        recette_b = _recette(tmp_path, site.recette(nom="catalogue-b"), "catalogue-b")
        budget = tmp_path / "budget.json"
        # Plafond 3 (marge 0,8) : 2 pages permises par fenêtre, partagées par les deux recettes.
        horloge = _Horloge(datetime(2026, 12, 19, 12, 0, tzinfo=UTC))
        with _horloge_factice(monkeypatch, horloge):
            code = cli.main(
                [
                    "recolte", "veiller", str(recette_a), str(recette_b), "--budget", str(budget),
                    "--plafond", f"{HOTE}=3", "--cycles", "2", "--intervalle", "0", "--sans-notif",
                    "--sortie", str(tmp_path / "sortie"),
                ]
            )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "2 cycle(s)" in flux.out and "4 passe(s)" in flux.out
    assert "1 attente(s) au budget" in flux.out
    assert len(site.requetes) == 4  # 2 pages par cycle, prises par la 1re recette ; la 2e s'arrête à son seuil
    lignes = _lignes_journal(tmp_path / "sortie" / "veille.jsonl")
    assert [ligne["recette"] for ligne in lignes if not ligne.get("budget")] == [
        "catalogue-a",
        "catalogue-b",
        "catalogue-a",
        "catalogue-b",
    ]
    assert all(ligne["statut"] == "budget" for ligne in lignes if not ligne.get("budget"))
    assert horloge.dormis == [3600.0]
    etat = json.loads(budget.read_text(encoding="utf-8"))
    assert etat["plafonds"] == {HOTE: 3}
    assert len(etat["evenements"]) == 2


def test_cli_budget_ecrit_meme_quand_la_passe_s_arrete_en_alerte(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4, defi_apres=0) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        code = _cli(
            recette, tmp_path / "sortie", "--budget", str(budget), "--plafond", f"{HOTE}=50",
            "--cycles", "1", "--intervalle", "0",
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 1, f"out={flux.out}\nerr={flux.err}"
    assert "Veille terminée (alerte_site)" in flux.out
    assert "attente(s) au budget" not in flux.out
    etat = json.loads(budget.read_text(encoding="utf-8"))
    assert etat["plafonds"] == {HOTE: 50}
    assert len(etat["evenements"]) == 2  # la liste puis la fiche (page de défi, comptée avant la lecture)
    assert not list(tmp_path.rglob("budget.json.tmp"))  # écriture atomique : aucun temporaire laissé


def test_cli_budget_illisible_refuse_avant_toute_page(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        budget.write_text("{pas du json", encoding="utf-8")
        sortie = tmp_path / "sortie"
        code = _cli(
            recette, sortie, "--budget", str(budget), "--plafond", f"{HOTE}=2", "--cycles", "1", "--intervalle", "0"
        )
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : budget illisible" in flux.err and "JSON invalide" in flux.err
    assert site.requetes == []  # aucune page
    assert not sortie.exists()  # aucun dossier de sortie
    assert budget.read_text(encoding="utf-8") == "{pas du json"  # jamais remplacé


def test_cli_budget_sans_plafond_est_refuse_avant_toute_page(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        sortie = tmp_path / "sortie"
        code = _cli(recette, sortie, "--budget", str(budget), "--cycles", "1", "--intervalle", "0")
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --budget : au moins un plafond par hôte attendu" in flux.err
    assert site.requetes == []
    assert not budget.exists() and not sortie.exists()


def test_cli_plafond_sans_budget_est_refuse_avant_toute_page(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        sortie = tmp_path / "sortie"
        code = _cli(recette, sortie, "--plafond", f"{HOTE}=2", "--cycles", "1", "--intervalle", "0")
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --plafond ne va qu'avec --budget" in flux.err
    assert site.requetes == []
    assert not sortie.exists()


def test_cli_budget_sans_plafond_applicable_est_refuse_avant_toute_page(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        sortie = tmp_path / "sortie"
        code = _cli(
            recette, sortie, "--budget", str(budget), "--plafond", "autre.localhost=5",
            "--cycles", "1", "--intervalle", "0",
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --budget : annonces : aucun plafond applicable" in flux.err
    assert site.requetes == []
    assert not budget.exists() and not sortie.exists()


@pytest.mark.parametrize(
    ("plafond", "motif"),
    [
        ("127.0.0.1=1", "ne laisse aucune page"),
        ("127.0.0.1", "HOTE=N attendu"),
        ("=2", "HOTE=N attendu"),
        ("127.0.0.1=abc", "entier positif"),
        ("127.0.0.1=0", "entier positif"),
        ("127.0.0.1=-2", "entier positif"),
        ("*.localhost=5", "hôte exact"),
        ("http://127.0.0.1=5", "hôte exact"),
    ],
)
def test_cli_plafond_invalide_est_refuse_avant_toute_page(tmp_path: Path, capsys, plafond: str, motif: str):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        sortie = tmp_path / "sortie"
        code = _cli(
            recette, sortie, "--budget", str(budget), "--plafond", plafond, "--cycles", "1", "--intervalle", "0"
        )
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --plafond" in flux.err and motif in flux.err, flux.err
    assert site.requetes == []
    assert not budget.exists() and not sortie.exists()


def test_cli_plafond_en_double_est_refuse_avant_toute_page(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        sortie = tmp_path / "sortie"
        code = _cli(
            recette, sortie, "--budget", str(budget), "--plafond", f"{HOTE}=3", "--plafond", f"{HOTE}=4",
            "--cycles", "1", "--intervalle", "0",
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --plafond : 127.0.0.1 déjà donné" in flux.err
    assert site.requetes == []
    assert not budget.exists() and not sortie.exists()


def test_cli_essai_n_existe_pas_sur_recolte_veiller_et_ne_touche_pas_au_budget(tmp_path: Path, capsys):
    with SiteFactice(annonces=8, par_page=4) as site:
        recette = _recette(tmp_path, site.recette())
        budget = tmp_path / "budget.json"
        sortie = tmp_path / "sortie"
        with pytest.raises(SystemExit) as arret:
            cli.main(
                [
                    "recolte", "veiller", str(recette), "--budget", str(budget), "--plafond", f"{HOTE}=2",
                    "--essai", "--cycles", "1", "--intervalle", "0", "--sans-notif", "--sortie", str(sortie),
                ]
            )  # fmt: skip
    flux = capsys.readouterr()
    assert arret.value.code == 2  # option inconnue de `recolte veiller` : rien n'est lu ni écrit, aucune page
    assert "--essai" in flux.err
    assert site.requetes == []
    assert not budget.exists() and not sortie.exists()
