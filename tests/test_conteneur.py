"""L'image Docker, son `.dockerignore`, le guide serveur et le banc du conteneur sont écrits d'accord.

Aucun `docker` n'est lancé ici (la coordination construit l'image et lance le banc) : ce test lit les fichiers et garde
ce qui, ailleurs, se casserait en silence (un cas du banc qui change de nom, un dossier lu à l'exécution que
`.dockerignore` écarterait)."""

from __future__ import annotations

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOCKERFILE = (RACINE / "Dockerfile").read_text(encoding="utf-8")
IGNORE = (RACINE / ".dockerignore").read_text(encoding="utf-8").splitlines()
BANC = RACINE / "scripts" / "banc_conteneur.sh"
GUIDE = RACINE / "docs" / "serveur.md"


def _instructions(nom: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(rf"^{nom}\s+(.+)$", DOCKERFILE, re.M)]


def test_python_312_et_uv():
    assert _instructions("FROM")[0].startswith("python:3.12")
    assert "ghcr.io/astral-sh/uv" in DOCKERFILE


def test_wisp_est_installe_depuis_le_depot_en_mode_editable():
    # Wisp lit ses seuils (`docs/essais/`) et écrit `outputs/` à côté de `src/` : le dépôt reste dans l'image.
    assert "uv sync" in DOCKERFILE and "--frozen" in DOCKERFILE
    assert "COPY . /opt/wisp" in DOCKERFILE or "COPY . ." in DOCKERFILE


def test_chromium_de_patchright_et_ecran_virtuel():
    assert "patchright install" in DOCKERFILE and "chromium" in DOCKERFILE
    assert "xvfb" in DOCKERFILE.lower() and "xauth" in DOCKERFILE.lower()
    assert "xvfb-run" in " ".join(_instructions("ENTRYPOINT"))


def test_le_point_d_entree_est_wisp():
    entree = " ".join(_instructions("ENTRYPOINT"))
    assert entree.rstrip('"]').endswith('"wisp')


def test_utilisateur_non_root():
    utilisateurs = _instructions("USER")
    assert utilisateurs and utilisateurs[-1] not in ("root", "0")


def test_le_dossier_de_sortie_est_un_volume():
    assert any(v.strip('[]" ') == "/opt/wisp/outputs" for v in _instructions("VOLUME"))


def test_le_navigateur_est_dans_un_dossier_lisible_par_l_utilisateur_non_root():
    assert "PLAYWRIGHT_BROWSERS_PATH" in DOCKERFILE


def test_la_taille_visee_est_dite():
    assert re.search(r"taille visée", DOCKERFILE, re.I)


def test_dockerignore_garde_les_dossiers_lus_a_l_execution():
    # Lus à l'exécution : seuils (`docs/essais`), recettes de référence (`exemples`), banc (`scripts`).
    ecartes = {ligne.strip() for ligne in IGNORE if ligne.strip() and not ligne.startswith("#")}
    for dossier in ("src", "scripts", "exemples", "experiences", "pyproject.toml", "uv.lock", "README.md"):
        assert dossier not in ecartes, f"{dossier} est lu à la construction ou à l'exécution"
    for inutile in (".git", "outputs", ".venv", "tests", "notes"):
        assert inutile in ecartes
    assert "docs/*" in ecartes and "!docs/essais" in ecartes


def test_le_banc_du_conteneur_vise_des_cas_qui_existent():
    texte = BANC.read_text(encoding="utf-8")
    banc = (RACINE / "scripts" / "banc_sites_reels.py").read_text(encoding="utf-8")
    noms_du_banc = set(re.findall(r'^\s+Site\(\n\s+"([^"]+)"', banc, re.M))
    cas = re.findall(r"^#CAS (\S+)$", texte, re.M)
    assert cas, "le banc doit nommer ses cas par des lignes `#CAS <nom>`"
    for nom in cas:
        assert nom in noms_du_banc, f"{nom} n'est plus un cas de scripts/banc_sites_reels.py"
    assert "web-scraping-dev-temoignages" in cas  # le cas des témoignages
    assert (
        "docker run" in texte and "profiler" in texte and "--navigateur" in texte
    )  # le Chromium est lancé pour de bon
    assert texte.rstrip().endswith("exit $RESULTAT")


def test_le_guide_dit_comment_construire_et_lancer():
    guide = GUIDE.read_text(encoding="utf-8")
    for morceau in (
        "docker build",
        "docker run",
        "/opt/wisp/outputs",
        "--shm-size",
        "banc_conteneur.sh",
        "arm64",
        "Chromium",
    ):
        assert morceau in guide, f"docs/serveur.md ne dit pas : {morceau}"


def test_tini_est_en_tete_du_point_d_entree():
    # Sans processus d'amorçage, `xvfb-run` (processus 1) ne reçoit jamais le signal d'Xvfb : le conteneur se bloque.
    entree = " ".join(_instructions("ENTRYPOINT"))
    assert entree.startswith('["tini", "--", "xvfb-run"')
    assert "tini" in DOCKERFILE.split("ENTRYPOINT")[0]  # installé par apt


def test_le_banc_lance_chaque_conteneur_avec_init_ou_tini():
    texte = BANC.read_text(encoding="utf-8")
    lancements = [ligne for ligne in texte.splitlines() if "docker run" in ligne and not ligne.lstrip().startswith("#")]
    assert lancements
    for ligne in lancements:
        assert "--init" in ligne or "tini" in ligne, ligne
