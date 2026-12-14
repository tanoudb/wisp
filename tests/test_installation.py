"""Les scripts `scripts/verifier_installation.sh`, `scripts/verifier_embarquement.sh` et `scripts/verifier_demarrage.sh`
disent les mêmes commandes que le README : les sections « Installation », « Le paquet (roue et archive source) » et
« Démarrer en 2 minutes ».

Les scripts ne sont pas lancés ici (ils clonent, construisent, installent, ouvrent le réseau) : la coordination les
lance. Ce test garde le README et les trois scripts d'accord, et vérifie leurs garde-fous (outils jamais ceux du poste,
rien hors du dossier temporaire, code de sortie).

Convention : chaque commande du README est reprise dans le script sur une ligne `#README: <commande>`, juste avant
la commande réelle (qui, elle, a ses chemins temporaires). Les deux listes doivent être identiques, dans l'ordre."""

from __future__ import annotations

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SCRIPT = RACINE / "scripts" / "verifier_installation.sh"
SCRIPT_EMBARQUEMENT = RACINE / "scripts" / "verifier_embarquement.sh"
SCRIPT_DEMARRAGE = RACINE / "scripts" / "verifier_demarrage.sh"
README = RACINE / "README.md"

SECTION_INSTALLATION = "\n## Installation"
SECTION_EMBARQUEMENT = "\n## Le paquet (roue et archive source)"
SECTION_DEMARRAGE = "\n## Démarrer en 2 minutes"


def _section(titre: str) -> str:
    texte = README.read_text(encoding="utf-8")
    debut = texte.index(titre)
    suite = texte.find("\n## ", debut + 1)
    return texte[debut:suite]


def _section_installation() -> str:
    return _section(SECTION_INSTALLATION)


def _commandes_du_readme(titre: str = SECTION_INSTALLATION) -> list[str]:
    """Les lignes du premier bloc `bash` de la section, sans commentaire de fin de ligne ni ligne vide."""
    bloc = re.search(r"```bash\n(.*?)```", _section(titre), re.S)
    assert bloc, f"la section {titre.strip()!r} du README n'a pas de bloc bash"
    lignes = []
    for ligne in bloc.group(1).splitlines():
        ligne = re.sub(r"\s+#\s.*$", "", ligne).strip()
        if ligne and not ligne.startswith("#"):
            lignes.append(ligne)
    return lignes


def _commandes_du_script(script: Path = SCRIPT) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^#README: (.+)$", script.read_text(encoding="utf-8"), re.M)]


def test_le_script_existe_et_se_lance_avec_bash():
    # Lancé par `bash scripts/verifier_installation.sh` : le bit exécutable n'est pas exigé.
    assert SCRIPT.is_file()
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n")


def test_readme_et_script_disent_les_memes_commandes_dans_le_meme_ordre():
    assert _commandes_du_readme() == _commandes_du_script()


def test_les_commandes_attendues_y_sont():
    commandes = _commandes_du_readme()
    assert any(c.startswith("git clone ") for c in commandes)
    assert "uv tool install --editable ." in commandes
    assert "uv tool run --from . patchright install chromium" in commandes
    assert "wisp --version" in commandes
    assert "wisp --help" in commandes
    assert any(c.startswith('wisp "titre et prix de chaque livre" https://books.toscrape.com/') for c in commandes)


def test_le_premier_essai_du_script_est_celui_du_readme():
    script = SCRIPT.read_text(encoding="utf-8")
    ligne = next(c for c in _commandes_du_readme() if c.startswith('wisp "'))
    demande_et_adresse = re.match(r'(wisp "[^"]+" \S+)', ligne)
    assert demande_et_adresse and demande_et_adresse.group(1) in script
    for option in ("--oui", "--autorisation", "--pages-max"):
        assert option in ligne


def test_le_script_n_utilise_jamais_les_outils_du_poste():
    script = SCRIPT.read_text(encoding="utf-8")
    assert "UV_TOOL_DIR=" in script and "UV_TOOL_BIN_DIR=" in script
    assert "mktemp -d" in script
    assert "git clone" in script
    assert "uv tool uninstall" not in script
    assert "sudo" not in script


def test_le_script_ne_rend_zero_qu_a_la_fin_et_dit_chaque_etape_ratee():
    script = SCRIPT.read_text(encoding="utf-8")
    assert "set -e" not in script.replace("set -euo", "").replace("set -eu", "")  # chaque étape a son message
    assert re.search(r"^echec\(\)", script, re.M)
    assert script.count("etape ") >= 6  # prérequis, clone, installation, version, aide, navigateur, extraction
    assert script.rstrip().endswith("exit 0")


def test_le_readme_dit_le_dossier_clone_doit_rester():
    # Sans `--editable`, les seuils de qualité et le dossier outputs/ seraient cherchés dans l'outil installé.
    assert "dossier cloné" in _section_installation()


def test_le_script_d_embarquement_existe_et_se_lance_avec_bash():
    assert SCRIPT_EMBARQUEMENT.is_file()
    assert SCRIPT_EMBARQUEMENT.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n")


def test_readme_et_script_d_embarquement_disent_les_memes_commandes():
    assert _commandes_du_readme(SECTION_EMBARQUEMENT) == _commandes_du_script(SCRIPT_EMBARQUEMENT)


def test_les_commandes_du_paquet_y_sont():
    commandes = _commandes_du_readme(SECTION_EMBARQUEMENT)
    assert any(c.startswith("uv build ") for c in commandes)
    assert any(c.startswith("uv venv ") and "--python 3.12" in c for c in commandes)
    assert any(c.startswith("uv pip install --python ") and c.endswith(".whl") for c in commandes)
    assert any(c.endswith("/wisp --version") for c in commandes)


def test_le_script_d_embarquement_construit_la_roue_hors_du_depot_et_ne_touche_rien():
    script = SCRIPT_EMBARQUEMENT.read_text(encoding="utf-8")
    assert "mktemp -d" in script
    assert "--out-dir" in script  # la roue et l'archive hors du dépôt
    assert "uv venv" in script and "--python 3.12" in script
    assert "$TMP" in script
    assert "sudo" not in script
    assert "uv tool install" not in script  # rien dans les outils du poste
    assert "git push" not in script and "git clone" not in script


def test_le_script_d_embarquement_lit_les_seuils_de_la_roue_sans_dependance():
    script = SCRIPT_EMBARQUEMENT.read_text(encoding="utf-8")
    assert "--no-deps" in script  # `reglages` et ses seuils se lisent sans aucun paquet tiers
    assert "wisp/seuils" in script  # la roue inspectée : les seuils livrés y sont
    assert "from wisp import reglages" in script
    assert "est_installe()" in script
    assert "WISP_RACINE=" in script and "WISP_SEUILS=" in script


def test_le_script_d_embarquement_ne_rend_zero_qu_a_la_fin_et_dit_chaque_etape_ratee():
    script = SCRIPT_EMBARQUEMENT.read_text(encoding="utf-8")
    assert "set -e" not in script.replace("set -euo", "").replace("set -eu", "")
    assert re.search(r"^echec\(\)", script, re.M)
    # prérequis, roue, environnement, archive, roue inspectée, sans dépendance, dépendances, version, dossiers
    assert script.count("etape ") >= 7
    assert script.rstrip().endswith("exit 0")


# ── « Démarrer en 2 minutes » : le paquet du registre privé, sans clone du dépôt, et les trois exemples ───────────────


def test_le_readme_a_une_section_demarrer_en_2_minutes():
    section = _section(SECTION_DEMARRAGE)
    assert "http://pypi.internal/simple/" in section  # le registre privé, pas PyPI
    assert "uv add wisp" in section  # l'installation depuis le registre
    assert "pip install --index-url http://pypi.internal/simple/ wisp" in section  # le même geste avec pip
    assert "WISP_RACINE" in section  # où vont les fichiers écrits


def test_readme_et_script_de_demarrage_disent_les_memes_commandes():
    assert _commandes_du_readme(SECTION_DEMARRAGE) == _commandes_du_script(SCRIPT_DEMARRAGE)


def test_les_commandes_du_demarrage_y_sont():
    commandes = _commandes_du_readme(SECTION_DEMARRAGE)
    assert "uv init mon-projet && cd mon-projet" in commandes
    assert any(c.startswith("uv add wisp ") and "pypi.internal" in c for c in commandes)
    assert any(c.startswith("uv run python -c ") for c in commandes)
    assert any(c.startswith('uv run wisp "') and "books.toscrape.com" in c for c in commandes)


def test_les_trois_exemples_du_demarrage_sont_dans_le_script():
    # Deux exemples sont du Python (`lire_page_detail`, `lire_pages`), le troisième est la commande (`uv run wisp`).
    bloc = re.search(r"```python\n(.*?)```", _section(SECTION_DEMARRAGE), re.S)
    assert bloc, "la section « Démarrer en 2 minutes » n'a pas de bloc python"
    assert "lire_page_detail(" in bloc.group(1) and "lire_pages(" in bloc.group(1)
    script = SCRIPT_DEMARRAGE.read_text(encoding="utf-8")
    for nom in ("lire_page_detail(", "lire_pages("):
        assert nom in script
    assert any(c.startswith('uv run wisp "') for c in _commandes_du_script(SCRIPT_DEMARRAGE))


def test_le_script_de_demarrage_ne_touche_pas_aux_outils_du_poste_et_ne_rend_zero_qu_a_la_fin():
    script = SCRIPT_DEMARRAGE.read_text(encoding="utf-8")
    assert "mktemp -d" in script  # le projet d'essai hors du dépôt
    assert "uv init " in script  # un projet neuf, sans clone
    assert "uv add wisp " in script and "pypi.internal" in script  # le paquet du registre privé
    assert "sudo" not in script
    assert "git clone" not in script and "git push" not in script
    assert "uv tool install" not in script  # rien dans les outils du poste
    assert "WISP_METHODES" in script  # la mémoire des méthodes reste dans le dossier temporaire
    assert re.search(r"^echec\(\)", script, re.M)
    assert script.count("etape ") >= 5
    assert script.rstrip().endswith("exit 0")
