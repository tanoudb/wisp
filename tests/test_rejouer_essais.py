"""`scripts/rejouer_essais.py` : la liste des essais réels, le mode à blanc, un rejeu de bout en bout sur le faux site.

Aucun site réel : la vraie liste n'est jamais lancée ici (seulement `--a-blanc`, qui ne lance rien), et le rejeu de bout
en bout ne vise que le faux site local servi par le test."""

from __future__ import annotations

import importlib.util
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from banc_methodes import Serveur, html_ssr

RACINE = Path(__file__).resolve().parent.parent
LISTE_REELLE = RACINE / "scripts" / "essais_reels.yaml"


def _charger_module():
    spec = importlib.util.spec_from_file_location("rejouer_essais", RACINE / "scripts" / "rejouer_essais.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["rejouer_essais"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def re():
    return _charger_module()


# ── La vraie liste ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_la_vraie_liste_reprend_les_essais_du_05_12_et_leboncoin(re):
    liste = re.charger_liste(LISTE_REELLE)
    noms = [e.nom for e in liste.essais]
    assert noms == ["bienici", "laforet", "foncia", "iad", "openfoodfacts", "ewrc", "leboncoin"]
    for essai in liste.essais:
        assert essai.demande and essai.adresse.startswith("https://")
        assert essai.attendu.code in (0, 1, 2)
        assert essai.attendu.secondes_max and essai.attendu.secondes_max > 0
        assert essai.attendu.champs_a_100, f"{essai.nom} : quels champs à 100 % ?"
    assert "--navigateur" in next(e for e in liste.essais if e.nom == "bienici").options
    assert "--essai" in liste.options_communes and "--oui" in liste.options_communes


def test_a_blanc_sur_la_vraie_liste_affiche_les_commandes_sans_rien_lancer(re, monkeypatch, capsys, tmp_path):
    def interdit(*_a, **_k):
        raise AssertionError("--a-blanc ne lance rien")

    monkeypatch.setattr(subprocess, "run", interdit)
    monkeypatch.setattr(subprocess, "Popen", interdit)
    code = re.main(["--a-blanc", "--date", "2099-01-02", "--racine-sortie", str(tmp_path)])
    sortie = capsys.readouterr().out
    assert code == 0
    for nom in ("bienici", "laforet", "foncia", "iad", "openfoodfacts", "ewrc", "leboncoin"):
        assert f"--nom {nom} " in sortie
    assert sum(1 for ligne in sortie.splitlines() if ligne.startswith("wisp ")) == 7
    assert "https://www.bienici.com/recherche/achat/bordeaux-33000" in sortie
    assert "--autorisation" in sortie and "--sortie" in sortie
    assert "essais-2099-01-02" in sortie
    assert list(tmp_path.iterdir()) == [], "--a-blanc n'écrit rien"


def test_a_blanc_d_un_seul_essai_et_nom_inconnu(re, capsys, tmp_path):
    assert re.main(["--a-blanc", "laforet", "--racine-sortie", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert sum(1 for ligne in sortie.splitlines() if ligne.startswith("wisp ")) == 1 and "--nom laforet " in sortie
    assert re.main(["--a-blanc", "inconnu", "--racine-sortie", str(tmp_path)]) == 2
    assert "inconnu" in capsys.readouterr().err


# ── La liste : erreurs claires ────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "texte, morceau",
    [
        ("essais: []\n", "autorisation"),
        ("autorisation: x\nessais: []\n", "aucun essai"),
        ("autorisation: x\nessais:\n  - {nom: a, demande: d}\n", "adresse"),
        (
            "autorisation: x\nessais:\n  - {nom: a, demande: d, adresse: 'http://a', attendu: {code: 0}}\n"
            "  - {nom: a, demande: d, adresse: 'http://b', attendu: {code: 0}}\n",
            "deux fois",
        ),
        ("autorisation: x\nessais:\n  - {nom: 'A b', demande: d, adresse: 'http://a', attendu: {code: 0}}\n", "nom"),
    ],
)
def test_une_liste_invalide_dit_pourquoi(re, tmp_path, texte, morceau):
    fichier = tmp_path / "liste.yaml"
    fichier.write_text(texte, encoding="utf-8")
    with pytest.raises(re.ListeInvalide) as erreur:
        re.charger_liste(fichier)
    assert morceau in str(erreur.value)


# ── Le bilan : tenu ou non ────────────────────────────────────────────────────────────────────────────────────────────


def test_juger_un_essai_tenu_et_un_essai_manque(re):
    attendu = re.Attendu(code=0, methode=["M4"], champs_a_100=["titre", "prix"], secondes_max=60)
    tenu = re.Obtenu(code=0, secondes=12.0, methode="M4", lignes=5, champs={"titre": 1.0, "prix": 1.0})
    assert re.juger(attendu, tenu) == []
    manque = re.Obtenu(code=1, secondes=90.0, methode="M6", lignes=5, champs={"titre": 1.0, "prix": 0.6})
    echecs = re.juger(attendu, manque)
    assert len(echecs) == 4
    texte = " ".join(echecs)
    assert "code" in texte and "méthode" in texte and "prix" in texte and "temps" in texte
    sans_ligne = re.Obtenu(code=0, secondes=1.0, methode="M4", lignes=0, champs={})
    assert any("titre" in e for e in re.juger(attendu, sans_ligne))


# ── Un vide qui vient de la source ne fait pas manquer l'essai (tour 5) ─────────────────────────────────────
# Raison (décidée par la coordination) : « champ à 100 % » mesurait le site, pas Wisp.


def _ecrire_lignes(dossier, lignes):
    passe = dossier / "essai" / "passe-001"
    passe.mkdir(parents=True)
    (passe / "annonces.jsonl").write_text("\n".join(json.dumps(x) for x in lignes), encoding="utf-8")


def _cent_lignes(vides_marques=4, vides_sans_marque=0):
    lignes = []
    for i in range(100):
        ligne = {"lien": f"http://h/{i}", "titre": f"T{i}", "prix": 1.0}
        if i < vides_marques:
            ligne |= {"titre": "", "_vide_dans_la_source": ["titre"]}
        elif i < vides_marques + vides_sans_marque:
            ligne["titre"] = ""
        lignes.append(ligne)
    return lignes


def test_un_vide_marque_dans_la_source_ne_fait_pas_manquer_le_champ(re, tmp_path):
    _ecrire_lignes(tmp_path, _cent_lignes(vides_marques=4))
    obtenu = re.lire_obtenu(tmp_path, 0, 5.0, ["titre", "prix", "lien"], delai=False)
    assert obtenu.champs["titre"] == pytest.approx(0.96) and obtenu.vides_source == {"titre": 4}
    attendu = re.Attendu(code=0, champs_a_100=["titre", "prix", "lien"])
    assert re.juger(attendu, obtenu) == []
    texte = obtenu.en_texte(attendu)
    assert "titre 100% des lignes où la source le donne" in texte and "4 vides dans la source" in texte


def test_un_vide_sans_marque_reste_un_echec(re, tmp_path):
    _ecrire_lignes(tmp_path, _cent_lignes(vides_marques=0, vides_sans_marque=4))
    obtenu = re.lire_obtenu(tmp_path, 0, 5.0, ["titre", "prix", "lien"], delai=False)
    assert obtenu.vides_source == {}
    assert re.juger(re.Attendu(code=0, champs_a_100=["titre"]), obtenu) == ["champ titre à 96%"]


def test_des_vides_marques_et_d_autres_non_marques_restent_un_echec_pour_les_seconds(re, tmp_path):
    _ecrire_lignes(tmp_path, _cent_lignes(vides_marques=4, vides_sans_marque=2))
    obtenu = re.lire_obtenu(tmp_path, 0, 5.0, ["titre"], delai=False)
    manques = re.juger(re.Attendu(code=0, champs_a_100=["titre"]), obtenu)
    assert manques == ["champ titre à 98% des lignes où la source le donne (2 vides non marqués)"]


def test_une_ligne_marquee_mais_remplie_n_est_pas_un_vide_de_la_source(re, tmp_path):
    lignes = _cent_lignes(vides_marques=0)
    lignes[0] |= {"_vide_dans_la_source": ["titre"]}  # marque périmée : le champ est pourtant rempli
    _ecrire_lignes(tmp_path, lignes)
    obtenu = re.lire_obtenu(tmp_path, 0, 5.0, ["titre"], delai=False)
    assert obtenu.vides_source == {}


def test_un_champ_vide_dans_toutes_les_lignes_ne_passe_pas(re):
    obtenu = re.Obtenu(code=0, secondes=1.0, methode="M1", lignes=4, champs={"titre": 0.0}, vides_source={"titre": 4})
    assert re.juger(re.Attendu(code=0, champs_a_100=["titre"]), obtenu) == [
        "champ titre à 0% : vide dans toutes les lignes"
    ]


# ── De bout en bout, sur le faux site local ───────────────────────────────────────────────────────────────────────────


def _liste_locale(tmp_path, adresse, *, attendu_code=0, champs="[titre, prix, ville, lien]"):
    fichier = tmp_path / "liste-locale.yaml"
    fichier.write_text(
        f"""autorisation: "essai du faux site local"
delai_s: 120
options_communes: [--essai, --oui]
essais:
  - nom: faux-site
    demande: "titre, prix, ville et lien de chaque annonce"
    adresse: "{adresse}"
    attendu: {{code: {attendu_code}, methode: [M6], champs_a_100: {champs}, secondes_max: 100}}
""",
        encoding="utf-8",
    )
    return fichier


def test_rejeu_de_bout_en_bout_sur_le_faux_site(re, tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        liste = _liste_locale(tmp_path, f"{serveur.racine}/")
        code = re.main(["--liste", str(liste), "--date", "2099-03-04", "--racine-sortie", str(tmp_path / "out")])
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    dossier = tmp_path / "out" / "essais-2099-03-04" / "faux-site"
    assert (dossier / "essai.json").is_file(), sorted(p.name for p in dossier.iterdir())
    assert (dossier / "journal.txt").read_text(encoding="utf-8").strip()
    execution = json.loads((dossier / "execution.json").read_text(encoding="utf-8"))
    assert execution["code"] == 0 and execution["secondes"] > 0
    assert execution["commande"][0] == "wisp" and "--nom" in execution["commande"]
    assert execution["tenu"] is True and execution["methode"] == "M6"
    assert execution["champs"] == {"titre": 1.0, "prix": 1.0, "ville": 1.0, "lien": 1.0}
    bilan = (tmp_path / "out" / "essais-2099-03-04" / "bilan.md").read_text(encoding="utf-8")
    ligne = next(ln for ln in bilan.splitlines() if ln.startswith("| faux-site"))
    assert ligne.rstrip().endswith("| tenu |"), bilan
    assert "1 essai sur 1 tenu" in bilan


def test_chaque_essai_garde_ses_pages_et_a_sa_propre_memoire_de_methodes(re, tmp_path, capsys, monkeypatch):
    """Les pages lues vont dans `<essai>/pages/` ; la mémoire des méthodes du lot est `<lot>/methodes` (jamais celle de
    l'utilisateur) : transmise au processus de la commande par `WISP_METHODES`."""
    monkeypatch.delenv("WISP_METHODES", raising=False)
    vus = {}
    vrai_run = subprocess.run

    def espion(commande, *a, **k):
        vus["env"] = k.get("env")
        return vrai_run(commande, *a, **k)

    monkeypatch.setattr(subprocess, "run", espion)
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        liste = _liste_locale(tmp_path, f"{serveur.racine}/")
        assert re.main(["--liste", str(liste), "--date", "2099-04-01", "--racine-sortie", str(tmp_path / "out")]) == 0
    lot = tmp_path / "out" / "essais-2099-04-01"
    assert (lot / "faux-site" / "pages" / "index.jsonl").is_file()
    assert vus["env"]["WISP_METHODES"] == str(lot / "methodes")
    execution = json.loads((lot / "faux-site" / "execution.json").read_text(encoding="utf-8"))
    assert "--garder-pages" in execution["commande"]
    assert execution["commande"][execution["commande"].index("--garder-pages") + 1] == str(lot / "faux-site" / "pages")


def test_a_blanc_montre_l_option_des_pages_gardees(re, capsys, tmp_path):
    assert re.main(["--a-blanc", "--date", "2099-01-02", "--racine-sortie", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert sortie.count("--garder-pages") == 7 and "essais-2099-01-02/bienici/pages" in sortie
    assert "WISP_METHODES" in sortie


def test_un_essai_manque_rend_1_et_le_dit_dans_le_bilan(re, tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        liste = _liste_locale(tmp_path, f"{serveur.racine}/", champs="[titre, prix, ville, lien, introuvable]")
        code = re.main(["--liste", str(liste), "--date", "2099-03-05", "--racine-sortie", str(tmp_path / "out")])
    assert code == 1, capsys.readouterr().out
    bilan = (tmp_path / "out" / "essais-2099-03-05" / "bilan.md").read_text(encoding="utf-8")
    ligne = next(ln for ln in bilan.splitlines() if ln.startswith("| faux-site"))
    assert "non tenu" in ligne and "introuvable" in ligne
    assert "0 essai sur 1 tenu" in bilan


def test_un_second_lancement_le_meme_jour_a_son_propre_dossier(re, tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        liste = _liste_locale(tmp_path, f"{serveur.racine}/")
        argv = ["--liste", str(liste), "--date", "2099-03-06", "--racine-sortie", str(tmp_path / "out")]
        assert re.main(argv) == 0
        assert re.main(argv) == 0
    assert (tmp_path / "out" / "essais-2099-03-06" / "bilan.md").is_file()
    assert (tmp_path / "out" / "essais-2099-03-06-2" / "bilan.md").is_file()


def test_un_essai_qui_depasse_le_delai_est_arrete_et_note(re, tmp_path, capsys):
    liste = tmp_path / "liste-lente.yaml"
    liste.write_text(
        """autorisation: "x"
delai_s: 1
options_communes: [--oui]
essais:
  - nom: lent
    demande: "titre de chaque annonce"
    adresse: "http://127.0.0.1:9/"
    attendu: {code: 0, champs_a_100: [titre], secondes_max: 5}
""",
        encoding="utf-8",
    )
    # La commande est remplacée par un programme qui dort : seul le délai est ici sous test. Elle est citée
    # (`shlex.quote`) : un interpréteur dont le chemin contient une espace est décomposé correctement (`--commande`).
    code = re.main(
        [
            "--liste",
            str(liste),
            "--date",
            "2099-03-07",
            "--racine-sortie",
            str(tmp_path / "out"),
            "--commande",
            f"{shlex.quote(sys.executable)} -c 'import time; time.sleep(30)'",
        ]
    )
    assert code == 1
    execution = json.loads(
        (tmp_path / "out" / "essais-2099-03-07" / "lent" / "execution.json").read_text(encoding="utf-8")
    )
    assert execution["delai_depasse"] is True and execution["tenu"] is False
