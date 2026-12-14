"""Le contrat public étendu : la lecture des `robots.txt` et les dossiers du moteur par `wisp.api` (t_e675f382).

Ce que la carte demande : les projets de l'écosystème n'importent que `wisp.api` (le contrat public) et la CLI
`wisp` ; or celui qui lit un `robots.txt` dans ses propres tests prenait `wisp.robots_lecteur`, et celui qui
vérifie que `WISP_RACINE`/`WISP_SEUILS` atteignent le moteur prenait `wisp.reglages` — deux imports hors contrat,
qui marchaient sans être promis. Ces noms sont désormais dans `wisp.api` et dans son `__all__`.

Ce qui est vérifié ici, sans réseau : les noms sont dans `__all__` et le README les documente ; le `robots.txt` de
fixture (`corpus_robots/robots.txt`) se lit par `wisp.api` (statut, règles, cache disque) ; les dossiers suivent
`WISP_RACINE`, `WISP_OUTPUTS` et `WISP_SEUILS` comme `wisp.reglages`, et un paquet installé sans variable écrit
dans l'état de l'utilisateur, jamais dans `site-packages`.
"""

from __future__ import annotations

from pathlib import Path

import httpx

import wisp.api as api
from wisp import reglages, robots_lecteur

RACINE = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).parent / "corpus_robots" / "robots.txt"
ORIGINE = "https://exemple.test"
HOTE = "exemple.test"
# Les noms promis (carte t_e675f382) : la lecture des robots.txt et les dossiers du moteur.
NOMS = ("LectureRobots", "LecteurRobots", "racine", "racine_d_etat", "outputs", "seuils", "est_installe")


def test_les_noms_promis_sont_dans_all():
    assert set(NOMS) <= set(api.__all__)


def test_le_readme_documente_les_noms_promis():
    texte = (RACINE / "README.md").read_text(encoding="utf-8")
    manquants = [nom for nom in NOMS if f"`{nom}" not in texte]  # `racine()` compte comme `racine`
    assert not manquants, f"le README ne documente pas : {', '.join(manquants)}"


def test_les_classes_sont_celles_du_module_une_seule_definition():
    assert api.LecteurRobots is robots_lecteur.LecteurRobots
    assert api.LectureRobots is robots_lecteur.LectureRobots


def test_un_robots_txt_de_fixture_se_lit_par_wisp_api(tmp_path):
    texte = FIXTURE.read_text(encoding="utf-8")
    lues: list[str] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        lues.append(str(requete.url))
        return httpx.Response(200, text=texte)

    transport = httpx.MockTransport(repondre)
    lecteur = api.LecteurRobots([HOTE], dossier=tmp_path / "cache", transport=transport)
    lecture = lecteur.lire(f"{ORIGINE}/catalogue")
    assert lecture.statut == 200 and lecture.source == "réseau"
    assert lues == [f"{ORIGINE}/robots.txt"]
    robots = lecture.robots("wisp")
    assert robots.permis("/catalogue")  # rien ne l'interdit
    assert not robots.permis("/prive/secret")  # « Disallow: /prive »
    assert robots.permis("/prive/public/x")  # « Allow: /prive/public » passe devant
    # Le cache disque : un autre lecteur du même dossier ne sort plus sur le réseau.
    relu = api.LecteurRobots([HOTE], dossier=tmp_path / "cache", transport=transport).lire(f"{ORIGINE}/autre")
    assert relu.source == "cache" and relu.statut == 200 and len(lues) == 1


def test_les_dossiers_du_moteur_suivent_les_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "travail"))
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "ecritures"))
    monkeypatch.setenv("WISP_SEUILS", str(tmp_path / "seuils"))
    assert api.racine() == reglages.racine() == tmp_path / "travail"
    assert api.outputs() == reglages.outputs() == tmp_path / "ecritures"
    assert api.seuils() == reglages.seuils() == tmp_path / "seuils"
    # Lus à chaque appel : une variable posée après coup se voit, comme dans `reglages`.
    monkeypatch.setenv("WISP_SEUILS", str(tmp_path / "autres-seuils"))
    assert api.seuils() == tmp_path / "autres-seuils"


def test_un_paquet_installe_sans_variable_ecrit_dans_l_etat_de_l_utilisateur(tmp_path, monkeypatch):
    monkeypatch.delenv("WISP_RACINE", raising=False)
    monkeypatch.delenv("WISP_OUTPUTS", raising=False)
    monkeypatch.delenv("WISP_SEUILS", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    monkeypatch.setattr(reglages, "PAQUET", tmp_path / "env" / "lib" / "python3.14" / "site-packages" / "wisp")
    assert api.est_installe() is True
    assert api.racine_d_etat() == tmp_path / "etat" / "wisp"
    assert api.racine() == tmp_path / "etat" / "wisp"  # jamais `site-packages`
    assert api.outputs() == tmp_path / "etat" / "wisp" / "outputs"
    assert not (tmp_path / "env").exists()  # rien n'a été créé dans l'environnement
