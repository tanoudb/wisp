"""Le renouvellement avec un VRAI Chrome (le seul test de ce genre) : le site bannit un visiteur au bout de K pages, le
visiteur est reconnu à son cookie, gardé par le profil Chrome de l'identité. Une identité bannie est remplacée par une
neuve : un profil Chrome neuf, donc un autre visiteur pour le site. Chaque identité vit dans son processus (`spawn`),
comme en production. Faux site local, aucun réseau hors de la machine ; une fenêtre Chrome s'ouvre à chaque visite."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from site_factice import ANONYME, SiteFactice

from wisp import DriverWisp, cli
from wisp.cli.recolte import partagee
from wisp.lecture import LectureHumaine

CHROME_MAC = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _chrome_installe() -> bool:
    if sys.platform == "darwin":
        return CHROME_MAC.exists()
    return any(shutil.which(nom) for nom in ("google-chrome", "google-chrome-stable", "chrome"))


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(DriverWisp.manque() is not None, reason="patchright non installé"),
    pytest.mark.skipif(not _chrome_installe(), reason="Google Chrome non installé (identité native)"),
]


def test_une_identite_bannie_est_remplacee_par_une_identite_neuve_dans_un_vrai_chrome(tmp_path, monkeypatch):
    racine = tmp_path / "identites"
    monkeypatch.setenv("WISP_IDENTITES", str(racine))
    monkeypatch.setattr(partagee, "ATTENTE_FILE_S", 0.1)
    monkeypatch.setattr(
        partagee, "PLAFOND_VISITE_S", 120.0
    )  # une visite bloquée est coupée avec un message, pas une heure
    # pas d'attente de lecture de 1,5 à 30 s par page, ni de retours aléatoires à la liste : le nombre de requêtes d'une
    # visite est celui du test ; le Chrome, lui, est le vrai (interaction légère comprise)
    monkeypatch.setattr(
        partagee, "LECTURE_PARTAGEE", LectureHumaine(duree_s=(0.0, 0.0, 0.0), p_retour=0.0, p_revoir=0.0)
    )
    with SiteFactice(annonces=2, par_page=5, bannir_apres=2) as site:
        (tmp_path / "recette.yaml").write_text(site.recette(extra="rythme: libre"), encoding="utf-8")
        code = cli.main(
            [
                "recolte", "lancer", str(tmp_path / "recette.yaml"), "--sortie", str(tmp_path / "sortie"),
                "--moteur", "navigateur", "--identites", "ident-a", "--renouveler", "4",
                "--pages-visite", "1", "--ecart", "0.001", "--plage", "0-24",
            ]
        )  # fmt: skip
        resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
        assert code == 0 and resume["statut"] == "terminee"
        assert resume["pages"]["faites"] == 3 and resume["enregistrements"] == {"annonces": 2}  # liste + 2 fiches
        renouvellement = resume["renouvellement"]
        assert renouvellement["utilise"] == len(renouvellement["creees"]) >= 1
        assert len(resume["identites"]) == 1 + renouvellement["utilise"]
        # chaque identité a SON profil Chrome, donc son visiteur ; chaque visiteur banni est une identité bannie
        visiteurs = {v for v, _chemin, statut in site.journal_visiteurs if statut == 200} - {ANONYME}
        assert len(visiteurs) == len(resume["identites"])
        assert len(site.visiteurs_bannis) == len(renouvellement["bannies"]) >= 1
        # un banni ne redemande aucune page (le favicon est demandé par Chrome lui-même, pas par la récolte)
        for visiteur in site.visiteurs_bannis:
            apres = [r for r in site.requetes_apres_bannissement(visiteur) if r != "/favicon.ico"]
            assert apres == [], visiteur
        for nom in renouvellement["creees"]:
            assert (racine / nom / "chrome").is_dir() and (racine / nom).resolve() != (racine / "ident-a").resolve()
        assert json.loads((racine / "ident-a" / "identite.json").read_text())["etat"] == "banni"


@pytest.mark.budget
def test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes(tmp_path, monkeypatch):
    """Audit du 05/12/2026, lot 4 : 15 pages locales, 3 Chrome (`nav-1,nav-2,nav-3`) : 113,9 s avant, car une identité
    sans page à prendre dormait 30 s fixes. L'attente est progressive (0,5 s à 5 s) : la récolte reste complète et sa
    durée est mesurée. Mesuré le 16/12 (carte `t_ce2651ab`, `docs/essais/interaction-locale-2026-12-16.md`) : 68–102 s
    (14/12) et 75,4 s (16/12), tout en interaction du moteur (3,5–15,6 s par lecture, 26 lectures pour 15 pages) ;
    sur un hôte local, le moteur lit sans geste de visiteur et n'attend que le calme du réseau : 11,7 à 18,8 s (6
    passes). La borne, 30 s depuis cette mesure (60 s avant), laisse 1,6 fois la passe la plus lente et dit encore
    une attente ou une fermeture de 30 s (11,7 + 30 = 41,7 s).
    """
    import time

    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setattr(
        partagee, "LECTURE_PARTAGEE", LectureHumaine(duree_s=(0.0, 0.0, 0.0), p_retour=0.0, p_revoir=0.0)
    )
    with SiteFactice(annonces=12, par_page=5) as site:
        (tmp_path / "recette.yaml").write_text(site.recette(extra="rythme: libre"), encoding="utf-8")
        debut = time.perf_counter()
        code = cli.main(
            [
                "recolte", "lancer", str(tmp_path / "recette.yaml"), "--sortie", str(tmp_path / "sortie"),
                "--moteur", "navigateur", "--identites", "nav-1,nav-2,nav-3",
                "--pages-visite", "5", "--ecart", "0.001", "--plage", "0-24",
            ]
        )  # fmt: skip
        secondes = time.perf_counter() - debut
    print(f"\n15 pages, 3 Chrome : {secondes:.1f} s")
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert code == 0 and resume["pages"]["faites"] == 15 and resume["enregistrements"] == {"annonces": 12}
    assert secondes < 30.0, f"{secondes:.1f} s (113,9 s avant le correctif ; 11,7–18,8 s sans geste de visiteur)"
