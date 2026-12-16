"""La commande `wisp`, de bout en bout, contre le faux site local de `site_factice.py` (127.0.0.1, aucun réseau)."""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.cli import moteurs
from wisp.reglage_defis import ReglageDefis
from wisp.reglages import Reglages


@pytest.fixture
def site():
    with SiteFactice(annonces=12, par_page=5) as s:
        yield s


@pytest.fixture
def identites(tmp_path, monkeypatch):
    """Les identités d'un test restent dans le dossier du test (jamais dans `outputs/` du dépôt)."""
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))


def ecrire_recette(tmp_path: Path, site: SiteFactice, extra: str = "") -> Path:
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(site.recette(extra=extra), encoding="utf-8")
    return chemin


def lancer(tmp_path: Path, site: SiteFactice, *options: str, extra: str = "") -> int:
    return cli.main(
        [
            "recolte",
            "lancer",
            str(ecrire_recette(tmp_path, site, extra)),
            "--sortie",
            str(tmp_path / "sortie"),
            *options,
        ]
    )


def lire_jsonl(chemin: Path) -> list[dict]:
    lignes = [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]
    return sorted(
        ({k: v for k, v in ligne.items() if not k.startswith("_")} for ligne in lignes), key=lambda r: r["reference"]
    )


def attendu(site: SiteFactice) -> list[dict]:
    return [{k: v for k, v in ligne.items() if k != "collection"} for ligne in site.verite()]


def resume(tmp_path: Path, passe: int = 1) -> dict:
    return json.loads((tmp_path / "sortie" / f"passe-{passe:03d}" / "resume.json").read_text(encoding="utf-8"))


# --- Lancer, état, export -----------------------------------------------------------------------------------------


def test_lancer_http_exporte_exactement_le_contenu_attendu(tmp_path, site, capsys):
    assert lancer(tmp_path, site, "--moteur", "http") == 0
    assert lire_jsonl(tmp_path / "sortie" / "passe-001" / "annonces.jsonl") == attendu(site)
    assert "Terminée" in capsys.readouterr().out
    r = resume(tmp_path)
    assert r["pages"]["faites"] == site.nombre_de_pages_a_lire and r["enregistrements"] == {"annonces": 12}
    assert r["defis"]["resoudre"] is True  # le défaut, enregistré au compte rendu
    assert (tmp_path / "sortie" / "passe-001" / "annonces.csv").is_file()


def test_etat_decrit_la_recolte_en_texte_et_en_json(tmp_path, site, capsys):
    assert lancer(tmp_path, site, "--moteur", "http") == 0
    capsys.readouterr()
    assert cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "sortie")]) == 0
    texte = capsys.readouterr().out
    assert "Récolte annonces" in texte and "terminee" in texte and "12 annonces" in texte
    assert "clic automatique oui" in texte
    assert cli.main(["recolte", "etat", "annonces", "--json", "--sortie", str(tmp_path / "sortie")]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["statut"] == "terminee" and donnees["moteur"] == "rapide" and donnees["tourne"] is False
    assert donnees["pages"]["faites"] == site.nombre_de_pages_a_lire
    assert donnees["pages_par_type"] == {"liste": 3, "fiche": 12}
    assert donnees["enregistrements"] == {"annonces": 12} and donnees["arret"] is None
    assert donnees["defis"]["resoudre"] is True


@pytest.mark.budget
def test_reprendre_apres_une_coupure_va_au_bout(tmp_path):
    recette = tmp_path / "recette.yaml"
    with SiteFactice(annonces=12, par_page=5, delai_fiche=0.4) as lent:
        recette.write_text(lent.recette(), encoding="utf-8")
        sortie = tmp_path / "sortie"
        processus = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "wisp",
                "recolte",
                "lancer",
                str(recette),
                "--moteur",
                "http",
                "--sortie",
                str(sortie),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "WISP_HOTES_AUTORISES": "*"},
        )
        try:
            debut = time.monotonic()
            while len(lent.fiches_demandees()) < 4:
                assert time.monotonic() - debut < 60, "la récolte n'a pas démarré"
                time.sleep(0.05)
            processus.send_signal(signal.SIGKILL)  # une vraie coupure : aucun arrêt propre
            processus.wait(timeout=30)
        finally:
            if processus.poll() is None:
                processus.kill()
        assert not (sortie / "passe-001" / "resume.json").exists()  # la passe n'a pas été close
        lent.delai_fiche = 0.0
        assert cli.main(["recolte", "reprendre", "annonces", "--sortie", str(sortie)]) == 0
        deja = set(lent.fiches_demandees())
    assert len(deja) == 12  # chaque fiche a été demandée au moins une fois
    assert lire_jsonl(sortie / "passe-001" / "annonces.jsonl") == attendu(lent)
    assert resume(tmp_path)["pages"]["faites"] == lent.nombre_de_pages_a_lire
    assert cli.main(["recolte", "etat", "annonces", "--sortie", str(sortie)]) == 0


def test_le_message_de_reprise_est_une_vraie_commande(tmp_path, site, capsys):
    assert lancer(tmp_path, site, "--moteur", "http", "--pages-max", "4") == 0  # limite atteinte : code 0
    sortie = capsys.readouterr().out
    trouve = re.search(r"`(uv run wisp recolte reprendre [^`]+)` \(sans limite\)", sortie)
    assert trouve, sortie
    argv = shlex.split(trouve.group(1))[3:]  # sans « uv run wisp »
    assert argv[:3] == ["recolte", "reprendre", "annonces"]
    assert cli.main(argv) == 0
    assert lire_jsonl(tmp_path / "sortie" / "passe-001" / "annonces.jsonl") == attendu(site)


def test_auto_reste_au_cran_rapide_sur_un_site_sans_protection(tmp_path, site):
    assert lancer(tmp_path, site, "--moteur", "auto") == 0
    escalade = resume(tmp_path)["escalade"]
    assert escalade["niveau_atteint"] == "rapide" and escalade["montees"] == []
    assert escalade["pages_par_niveau"] == {"rapide": site.nombre_de_pages_a_lire, "navigateur": 0}
    assert lire_jsonl(tmp_path / "sortie" / "passe-001" / "annonces.jsonl") == attendu(site)


def test_reprendre_une_passe_auto_garde_le_moteur_auto(tmp_path, site):
    assert lancer(tmp_path, site, "--moteur", "auto", "--pages-max", "3") == 0
    assert cli.main(["recolte", "reprendre", "annonces", "--sortie", str(tmp_path / "sortie")]) == 0
    assert resume(tmp_path)["moteur"]["nom"] == "auto" and resume(tmp_path)["escalade"]["niveau_atteint"] == "rapide"


# --- Défis en ligne de commande -------------------------------------------------------------------------------------


def test_sans_defis_est_enregistre_au_compte_rendu_et_garde_a_la_reprise(tmp_path, site):
    assert lancer(tmp_path, site, "--moteur", "http", "--sans-defis", "--pages-max", "3") == 0
    assert resume(tmp_path)["defis"]["resoudre"] is False
    assert cli.main(["recolte", "reprendre", "annonces", "--sortie", str(tmp_path / "sortie")]) == 0
    assert resume(tmp_path)["defis"]["resoudre"] is False


def test_defis_non_arrete_proprement_sur_un_defi_avec_le_motif_de_l_option(tmp_path, capsys):
    with SiteFactice(annonces=12, par_page=5, defi_apres=3) as defi:
        assert lancer(tmp_path, defi, "--moteur", "http", "--defis", "non") == 1
        sortie = capsys.readouterr().out
        assert "défi non résolu (option désactivée)" in sortie
        assert resume(tmp_path)["arret"]["signe"] == "defi"
        etat = tmp_path / "sortie"
        assert cli.main(["recolte", "etat", "annonces", "--json", "--sortie", str(etat)]) == 0
        assert json.loads(capsys.readouterr().out)["statut"] == "arretee"


def test_la_recette_regle_l_option_et_la_ligne_de_commande_la_surcharge(tmp_path, site):
    assert lancer(tmp_path, site, "--moteur", "http", "--pages-max", "2", extra="resoudre_defis: false") == 0
    assert resume(tmp_path)["defis"]["resoudre"] is False
    autre = tmp_path / "autre"
    argv = ["recolte", "lancer", str(tmp_path / "recette.yaml"), "--moteur", "http", "--pages-max", "2"]
    assert cli.main([*argv, "--defis", "oui", "--sortie", str(autre)]) == 0
    assert json.loads((autre / "passe-001" / "resume.json").read_text())["defis"]["resoudre"] is True


def test_le_moteur_navigateur_recoit_l_option_choisie_sans_rien_lancer(tmp_path, site):
    from wisp.recettes import lire_texte

    recette = lire_texte(site.recette())
    reglages = Reglages(hotes_autorises=("*",))
    assert moteurs.construire_moteur("navigateur", recette, reglages).driver.options["resoudre_defis"] is True
    faux = ReglageDefis(resoudre=False)
    assert (
        moteurs.construire_moteur("navigateur", recette, reglages, defis=faux).driver.options["resoudre_defis"] is False
    )
    auto = moteurs.construire_moteur("auto", recette, reglages, defis=faux)
    assert auto.creer("navigateur").driver.options["resoudre_defis"] is False


# --- Codes de sortie : 2 pour un usage refusé ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "options",
    [
        ["--moteur", "http", "--identite", "ident-a"],
        ["--defis", "oui", "--sans-defis"],
        ["--attente-humain", "0"],
        ["--attente-humain", "nan"],
        ["--attente-humain", "inf"],
        ["--attente-humain", "3601"],
        ["--pages-max", "0"],
        ["--pages-visite", "3"],
        ["--moteur", "http", "--identites", "a,b"],
        ["--moteur", "navigateur", "--identite", "x", "--identites", "a,b"],
        ["--tranche", "sansegal"],
        ["--sans", "inconnu"],
    ],
)
def test_un_usage_refuse_rend_2_avant_toute_requete(tmp_path, site, capsys, options):
    assert lancer(tmp_path, site, *options) == 2
    assert [r for r in site.requetes if r != "/robots.txt"] == []
    assert capsys.readouterr().err


def test_une_option_inconnue_ou_une_valeur_hors_choix_rend_2():
    for argv in (
        ["recolte", "lancer", "x.yaml", "--moteur", "magique"],
        ["recolte", "lancer", "x.yaml", "--defis", "peut"],
    ):
        with pytest.raises(SystemExit) as sortie:
            cli.main(argv)
        assert sortie.value.code == 2


def test_recette_absente_ou_invalide_et_recolte_inconnue_rendent_2(tmp_path, capsys):
    assert cli.main(["recolte", "lancer", str(tmp_path / "absente.yaml")]) == 2
    invalide = tmp_path / "invalide.yaml"
    invalide.write_text("recette: 1\nnom: x\n", encoding="utf-8")
    assert cli.main(["recolte", "lancer", str(invalide)]) == 2
    for action in ("etat", "reprendre"):
        assert cli.main(["recolte", action, "inconnue", "--sortie", str(tmp_path / "rien")]) == 2
    assert "aucune récolte" in capsys.readouterr().err


def test_un_site_distant_sans_autorisation_est_refuse(tmp_path, capsys):
    recette = tmp_path / "distante.yaml"
    recette.write_text(
        "recette: 1\nnom: distant\nhotes: [exemple.test.invalid]\n"
        "depart: [{url: 'http://exemple.test.invalid/a', type: p}]\npages: {p: {url: '^/a$'}}\n",
        encoding="utf-8",
    )
    assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s")]) == 2
    assert "autorisation obligatoire" in capsys.readouterr().err


def test_robots_txt_est_respecte_avec_robots_et_le_refus_rend_2(tmp_path, capsys):
    with SiteFactice(robots="User-agent: *\nDisallow: /\n") as ferme:
        assert lancer(tmp_path, ferme, "--moteur", "http", "--robots") == 2
        assert "robots.txt" in capsys.readouterr().err
        assert [r for r in ferme.requetes if r != "/robots.txt"] == []


# --- Essayer, noter ---------------------------------------------------------------------------------------------------


def test_essayer_montre_les_enregistrements_d_une_page_sans_rien_ecrire(tmp_path, site, capsys):
    recette = ecrire_recette(tmp_path, site)
    assert cli.main(["recolte", "essayer", str(recette), f"{site.racine}/annonces/REF-003", "--moteur", "http"]) == 0
    sortie = capsys.readouterr().out
    assert "annonces ['REF-003']" in sortie and "prix: 122500" in sortie
    assert not (tmp_path / "sortie").exists()


def test_essayer_une_page_non_conforme_rend_1(tmp_path, site):
    recette = ecrire_recette(tmp_path, site)
    code = cli.main(
        ["recolte", "essayer", str(recette), f"{site.racine}/annonces?page=1", "--type", "fiche", "--moteur", "http"]
    )
    assert code == 1


def test_noter_contre_la_verite_du_faux_site(tmp_path, site, capsys):
    assert lancer(tmp_path, site, "--moteur", "http") == 0
    verite = tmp_path / "verite.jsonl"
    verite.write_text("\n".join(json.dumps(v, ensure_ascii=False) for v in site.verite()) + "\n", encoding="utf-8")
    sortie = str(tmp_path / "sortie")
    capsys.readouterr()
    assert cli.main(["recolte", "noter", "annonces", "--verite", str(verite), "--sortie", sortie]) == 0
    assert "enregistrements 12/12 (100,0 %)" in capsys.readouterr().out
    fausse = [dict(v) for v in site.verite()]
    fausse[0]["prix"] += 1
    fausse.append({"collection": "annonces", "reference": "REF-999", "prix": 1})
    verite.write_text("\n".join(json.dumps(v) for v in fausse), encoding="utf-8")
    assert cli.main(["recolte", "noter", "annonces", "--verite", str(verite), "--sortie", sortie]) == 1
    texte = capsys.readouterr().out
    assert "enregistrements 12/13" in texte and "'prix': 1" in texte
    assert (
        cli.main(["recolte", "noter", "annonces", "--verite", str(verite), "--seuil", "0.9", "--sortie", sortie]) == 0
    )
    verite.write_text('{"collection": "inconnue", "reference": "x"}\n', encoding="utf-8")
    assert cli.main(["recolte", "noter", "annonces", "--verite", str(verite), "--sortie", sortie]) == 2


# --- Aide -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("argv", [["--help"], ["recolte", "--help"], ["recolte", "lancer", "--help"], ["--version"]])
def test_l_aide_marche_et_rend_0(argv, capsys):
    with pytest.raises(SystemExit) as sortie:
        cli.main(argv)
    assert sortie.value.code == 0
    assert "wisp" in capsys.readouterr().out


def test_l_aide_de_lancer_nomme_les_options_des_defis(capsys):
    with pytest.raises(SystemExit):
        cli.main(["recolte", "lancer", "--help"])
    aide = capsys.readouterr().out
    for option in ("--defis", "--sans-defis", "--humain", "--attente-humain", "--identite", "--identites", "--moteur"):
        assert option in aide
    assert "codes de sortie" in aide


# --- L'exemple fourni ---------------------------------------------------------------------------------------------


def test_l_exemple_de_recette_est_valide_et_recolte_le_site_de_demonstration(tmp_path):
    from wisp.recettes import lire

    exemple = Path(__file__).parent.parent / "exemples" / "annonces.yaml"
    assert lire(exemple).nom == "annonces"  # valide tel quel
    with SiteFactice() as demo:
        recette = tmp_path / "annonces.yaml"
        recette.write_text(exemple.read_text(encoding="utf-8").replace("8765", str(demo.port)), encoding="utf-8")
        sortie = tmp_path / "sortie"
        assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(sortie)]) == 0
        assert lire_jsonl(sortie / "passe-001" / "annonces.jsonl") == attendu(demo)
