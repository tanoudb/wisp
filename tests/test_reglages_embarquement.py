"""Wisp embarqué par un autre projet : le dossier de travail (`WISP_RACINE`), celui des écritures (`WISP_OUTPUTS`)
et celui des seuils (`WISP_SEUILS`). Les trois se lisent à **chaque appel**, jamais à l'import : un projet peut les
changer entre deux commandes. Sans variable : la racine du dépôt, donc rien ne change pour Wisp seul.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wisp import autorisations, identite, reglages, robots_lecteur
from wisp.ia import chargeur, exploration
from wisp.memoire import racine as memoire_racine

VARIABLES = (
    "WISP_RACINE",
    "WISP_OUTPUTS",
    "WISP_SEUILS",
    "WISP_MEMOIRE",
    "WISP_MODELES",
    "WISP_IDENTITES",
    "WISP_CACHE_ROBOTS",
    "WISP_AUTORISATIONS",
    "WISP_EXPERIENCES",
)


@pytest.fixture(autouse=True)
def _aucune_variable(monkeypatch):
    """Chaque test part sans aucune variable de dossier : la fixture commune des tests en pose deux."""
    for variable in VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_sans_variable_tout_reste_dans_le_depot() -> None:
    racine = reglages.RACINE
    assert reglages.racine() == racine
    assert reglages.outputs() == racine / "outputs"
    assert reglages.seuils() == racine / "docs" / "essais"


def test_la_racine_de_travail_ne_deplace_pas_les_seuils_livres(monkeypatch, tmp_path: Path) -> None:
    """`WISP_RACINE` déplace les écritures, pas les seuils : ceux du code restent lus (le dossier de travail ne sert
    qu'à défaut, voir les tests d'embarquement)."""
    monkeypatch.setenv("WISP_RACINE", str(tmp_path))
    assert reglages.racine() == tmp_path.resolve()
    assert reglages.outputs() == tmp_path.resolve() / "outputs"
    assert reglages.seuils() == reglages.RACINE / "docs" / "essais"
    assert reglages.origine_seuils() == "les seuils livrés avec le code"


def test_chaque_dossier_se_deplace_seul(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "racine"))
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "ecritures"))
    monkeypatch.setenv("WISP_SEUILS", str(tmp_path / "seuils"))
    assert reglages.racine() == (tmp_path / "racine").resolve()
    assert reglages.outputs() == (tmp_path / "ecritures").resolve()
    assert reglages.seuils() == (tmp_path / "seuils").resolve()


def test_les_dossiers_sont_lus_a_chaque_appel(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "un"))
    assert reglages.outputs() == (tmp_path / "un").resolve() / "outputs"
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "deux"))
    assert reglages.outputs() == (tmp_path / "deux").resolve() / "outputs"  # jamais gardé depuis l'import


def test_un_espace_dans_le_chemin_ou_un_tilde_ne_casse_rien(monkeypatch, tmp_path: Path) -> None:
    dossier = tmp_path / "ssd 1 to" / "ecosysteme-hermes"  # le SSD a un espace dans son nom
    dossier.mkdir(parents=True)
    monkeypatch.setenv("WISP_RACINE", f"  {dossier}  ")
    assert reglages.racine() == dossier.resolve()
    monkeypatch.setenv("WISP_RACINE", "~/atelier-de-test-wisp")
    assert reglages.racine() == (Path.home() / "atelier-de-test-wisp").resolve()


def test_une_variable_vide_ou_blanche_rend_le_defaut(monkeypatch) -> None:
    racine = reglages.RACINE
    for valeur in ("", "   ", "\n"):
        for variable in ("WISP_RACINE", "WISP_OUTPUTS", "WISP_SEUILS"):
            monkeypatch.setenv(variable, valeur)
        assert reglages.racine() == racine
        assert reglages.outputs() == racine / "outputs"
        assert reglages.seuils() == racine / "docs" / "essais"


def test_les_modules_suivent_la_racine_de_travail(monkeypatch, tmp_path: Path) -> None:
    """Le moteur embarqué écrit tout sous la racine de travail : mémoire, modèles, identités, robots, listes."""
    monkeypatch.setenv("WISP_RACINE", str(tmp_path))
    monkeypatch.setattr(robots_lecteur, "DOSSIER_CACHE", None)
    base = tmp_path.resolve()
    assert memoire_racine() == base / "outputs" / "memoire"
    assert chargeur.racine_modeles() == base / "outputs" / "modeles"
    assert identite.racine_identites() == base / "outputs" / "identites"
    assert autorisations.chemin_par_defaut() == base / "autorisations.yaml"
    assert exploration.chemin_par_defaut() == base / "experiences" / "sites-autorises.yaml"
    assert robots_lecteur.LecteurRobots(hotes=("exemple.fr",)).dossier == base / "outputs" / "robots"


def test_une_variable_propre_gagne_sur_la_racine(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "racine"))
    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))
    monkeypatch.setenv("WISP_MODELES", str(tmp_path / "modeles"))
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setenv("WISP_CACHE_ROBOTS", str(tmp_path / "robots"))
    monkeypatch.setattr(robots_lecteur, "DOSSIER_CACHE", None)
    assert memoire_racine() == (tmp_path / "memoire").resolve()
    assert chargeur.racine_modeles() == (tmp_path / "modeles").resolve()
    assert identite.racine_identites() == (tmp_path / "identites").resolve()
    assert robots_lecteur.LecteurRobots(hotes=("exemple.fr",)).dossier == (tmp_path / "robots").resolve()


def test_un_paquet_installe_ecrit_dans_l_etat_de_l_utilisateur(monkeypatch, tmp_path: Path) -> None:
    """Sans `WISP_RACINE`, un Wisp installé écrit dans l'état de l'utilisateur, jamais dans `site-packages`."""
    faux = tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "wisp"
    monkeypatch.setattr(reglages, "PAQUET", faux)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    assert reglages.est_installe()
    assert reglages.racine() == (tmp_path / "etat").resolve() / "wisp"
    assert reglages.outputs() == (tmp_path / "etat").resolve() / "wisp" / "outputs"
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert reglages.racine() == (tmp_path / "projet").resolve()  # la variable gagne toujours


def test_sans_xdg_l_etat_est_dans_le_dossier_personnel(monkeypatch, tmp_path: Path) -> None:
    """`XDG_STATE_HOME` absent : `~/.local/state/wisp` (`HOME` du test, jamais le vrai)."""
    monkeypatch.setattr(reglages, "PAQUET", tmp_path / "site-packages" / "wisp")
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "maison"))
    assert reglages.racine_d_etat() == (tmp_path / "maison").resolve() / ".local" / "state" / "wisp"


def test_un_depot_n_est_pas_un_paquet_installe() -> None:
    """Dans le dépôt (`src/wisp`), la racine de travail reste la racine du dépôt : rien ne change pour Wisp seul."""
    assert not reglages.est_installe()
    assert reglages.racine() == reglages.RACINE


def test_le_moteur_n_ecrit_rien_dans_son_paquet(monkeypatch, tmp_path: Path, recwarn) -> None:
    """`import wisp` ne crée aucun dossier : les écritures attendent le premier usage et la racine de travail."""
    import wisp

    paquet = Path(wisp.__file__).resolve().parent
    monkeypatch.setenv("WISP_RACINE", str(tmp_path))
    assert reglages.outputs() == tmp_path.resolve() / "outputs"
    assert not (tmp_path.resolve() / "outputs").exists()  # rien n'est créé par la lecture
    assert not (paquet.parent / "outputs").exists() or reglages.RACINE == paquet.parent


def test_la_commande_ecrit_dans_le_dossier_de_travail(monkeypatch, tmp_path: Path) -> None:
    """`wisp recolte lancer` sans `--sortie` écrit sous `WISP_OUTPUTS`, jamais sous le paquet installé."""
    from argparse import Namespace

    from wisp.cli.commun import _dossier

    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert _dossier(Namespace(sortie=None), "annonces") == (
        (tmp_path / "projet").resolve() / "outputs" / "recoltes" / "annonces"
    )
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "ecritures"))
    assert _dossier(Namespace(sortie=None), "annonces") == (
        (tmp_path / "ecritures").resolve() / "recoltes" / "annonces"
    )
    donne = tmp_path / "donne"
    assert _dossier(Namespace(sortie=str(donne)), "annonces") == donne  # `--sortie` gagne


def test_le_journal_d_essai_va_dans_le_dossier_de_travail(monkeypatch, tmp_path: Path) -> None:
    """Le journal de l'essai du plan (`outputs/plan/<hôte>/essai.json`) suit `WISP_OUTPUTS`."""
    from wisp.cli.profiler import _ecrire_journal_essai

    class Essai:
        def en_dict(self) -> dict[str, object]:
            return {"methode": "M7"}

    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path))
    chemin = _ecrire_journal_essai(Essai(), "exemple.fr")
    assert chemin == tmp_path.resolve() / "plan" / "exemple.fr" / "essai.json"
    assert chemin.read_text(encoding="utf-8").startswith("{")


def _paquet_avec_seuils(tmp_path: Path) -> Path:
    """Un paquet installé qui emporte ses seuils (`site-packages/wisp/seuils/`, les données de la roue)."""
    paquet = tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "wisp"
    (paquet / "seuils").mkdir(parents=True)
    (paquet / "seuils" / "seuils-plan-2026-12-04.json").write_text('{"version": "2026-12-04"}', encoding="utf-8")
    return paquet


def test_les_seuils_livres_dans_le_paquet_gagnent_sur_la_racine(monkeypatch, tmp_path: Path) -> None:
    """Un Wisp installé lit les seuils de sa roue (`<paquet>/seuils`), pas ceux de l'application qui l'embarque : la
    roue emporte `docs/essais/*.json` sous `wisp/seuils/`, et `WISP_RACINE` ne les déplace pas (`WISP_SEUILS`, si)."""
    paquet = _paquet_avec_seuils(tmp_path)
    monkeypatch.setattr(reglages, "PAQUET", paquet)
    assert reglages.seuils() == paquet / "seuils"
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert reglages.seuils() == paquet / "seuils"  # les seuils de la roue, jamais `<projet>/docs/essais`
    monkeypatch.setenv("WISP_SEUILS", str(tmp_path / "seuils"))
    assert reglages.seuils() == (tmp_path / "seuils").resolve()  # la variable gagne toujours


def test_un_paquet_sans_seuils_lit_ceux_du_code(monkeypatch, tmp_path: Path) -> None:
    """Une installation qui n'a pas emporté ses seuils (paquet éditable, vieille roue) lit ceux du **code** : le
    `docs/essais` de la racine du dépôt (ou du sous-module `vendor/wisp`), pas le dossier de travail."""
    monkeypatch.setattr(reglages, "PAQUET", tmp_path / "site-packages" / "wisp")
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert reglages.seuils() == reglages.RACINE / "docs" / "essais"
    assert reglages.origine_seuils() == "les seuils livrés avec le code"


def test_un_moteur_embarque_lit_les_seuils_de_son_code(monkeypatch, tmp_path: Path) -> None:
    """Un projet qui embarque le moteur (`vendor/wisp` : sous-module local ou dépendance de chemin) donne `WISP_RACINE`
    seul : le moteur lit les seuils livrés **avec son code** (`<projet>/vendor/wisp/docs/essais`), pas
    `<projet>/var/wisp/docs/essais`, qui n'existe pas."""
    projet = tmp_path / "projet"
    moteur = projet / "vendor" / "wisp"
    (moteur / "docs" / "essais").mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", moteur / "src" / "wisp")
    monkeypatch.setattr(reglages, "RACINE", moteur)
    monkeypatch.setenv("WISP_RACINE", str(projet / "var" / "wisp"))
    assert reglages.seuils() == moteur / "docs" / "essais"
    assert reglages.origine_seuils() == "les seuils livrés avec le code"
    assert not (projet / "var" / "wisp" / "docs").exists()  # rien n'est créé par la lecture


def test_un_embarquement_sans_seuils_lit_le_dossier_de_travail(monkeypatch, tmp_path: Path) -> None:
    """Embarcation sans seuils livrés (copie sans `docs/essais`) : le dossier de travail, le dernier de l'ordre."""
    moteur = tmp_path / "wisp"
    (moteur / "src" / "wisp").mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", moteur / "src" / "wisp")
    monkeypatch.setattr(reglages, "RACINE", moteur)
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert reglages.seuils() == (tmp_path / "projet").resolve() / "docs" / "essais"
    assert reglages.origine_seuils() == "le dossier de travail"


def test_la_variable_des_seuils_gagne_sur_ceux_du_code(monkeypatch, tmp_path: Path) -> None:
    """`WISP_SEUILS` gagne toujours, même quand le code livre ses seuils."""
    moteur = tmp_path / "vendor" / "wisp"
    (moteur / "docs" / "essais").mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", moteur / "src" / "wisp")
    monkeypatch.setattr(reglages, "RACINE", moteur)
    monkeypatch.setenv("WISP_SEUILS", str(tmp_path / "seuils"))
    assert reglages.seuils() == (tmp_path / "seuils").resolve()
    assert reglages.origine_seuils() == "WISP_SEUILS"


def test_le_message_dit_quel_dossier_a_ete_lu(monkeypatch, tmp_path: Path) -> None:
    """Le message d'un fichier absent dit le dossier lu, son origine, et les trois dossiers cherchés dans l'ordre."""
    moteur = tmp_path / "wisp"
    (moteur / "src" / "wisp").mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", moteur / "src" / "wisp")
    monkeypatch.setattr(reglages, "RACINE", moteur)
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    message = reglages.message_sans_seuils("seuils-qualite-<date>.json")
    assert message.startswith(
        f"aucun fichier seuils-qualite-<date>.json dans {(tmp_path / 'projet').resolve() / 'docs' / 'essais'} "
        "(le dossier de travail)"
    )
    assert "WISP_SEUILS (non posée)" in message
    assert f"{moteur / 'docs' / 'essais'}, absent" in message
    assert "dossier de travail" in message


def test_les_chargeurs_disent_le_dossier_lu(monkeypatch, tmp_path: Path) -> None:
    """Les seuils de la qualité et du plan lèvent le même message : le dossier lu et l'ordre cherché."""
    from wisp import plan, qualite

    moteur = tmp_path / "wisp"
    (moteur / "src" / "wisp").mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", moteur / "src" / "wisp")
    monkeypatch.setattr(reglages, "RACINE", moteur)
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    for charger, motif in (
        (qualite.charger_seuils, "seuils-qualite-<date>.json"),
        (plan.charger_seuils, "seuils-plan-<date>.json"),
    ):
        with pytest.raises(FileNotFoundError) as erreur:
            charger()
        assert f"aucun fichier {motif} dans" in str(erreur.value)
        assert "(le dossier de travail)" in str(erreur.value)
        assert "seuils livrés avec le code" in str(erreur.value)


def test_le_paquet_embarque_ne_cree_aucun_dossier_de_seuils(monkeypatch, tmp_path: Path) -> None:
    """Lire les seuils d'une roue ne crée rien : ni `seuils/` dans le paquet, ni `docs/essais` dans la racine."""
    paquet = tmp_path / "site-packages" / "wisp"
    paquet.mkdir(parents=True)
    monkeypatch.setattr(reglages, "PAQUET", paquet)
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet"))
    assert reglages.seuils() == reglages.RACINE / "docs" / "essais"
    assert not (paquet / "seuils").exists()
    assert not (tmp_path / "projet" / "docs").exists()
