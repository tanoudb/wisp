"""`scripts/c3_datadome.py` : le kit de mesure C3 (rang du défi, grille de relevé, A/B base et levier).

Aucun réseau hors de la machine : les lectures de `resume.json` viennent de fichiers fabriqués ici, et la série de
bout en bout ne vise que le faux site local (`SiteFactice`, 127.0.0.1) avec le moteur `http`. Le vrai hôte n'est
jamais joint, l'IP n'est jamais détectée (`--ip` donné)."""

from __future__ import annotations

import csv
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import recettes

RACINE = Path(__file__).resolve().parent.parent
RECETTE = RACINE / "exemples" / "c3-datadome-bounty.yaml"


def _charger():
    spec = importlib.util.spec_from_file_location("c3_datadome", RACINE / "scripts" / "c3_datadome.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["c3_datadome"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def c3():
    return _charger()


def _ecrire_run(dossier: Path, *, arret, faites=0, echecs=0, par_type=None, pages=(), passe=1) -> Path:
    """Un run fabriqué : `passe-001/resume.json` (comme `parcours._resume`) et, si `pages`, l'état SQLite minimal."""
    (dossier / f"passe-{passe:03d}").mkdir(parents=True)
    resume = {
        "passe": passe,
        "statut": "arretee" if arret else "limitee",
        "pages": {"faites": faites, "echecs": echecs, "par_type": par_type or {}},
        "arret": arret,
    }
    (dossier / f"passe-{passe:03d}" / "resume.json").write_text(json.dumps(resume), encoding="utf-8")
    if pages:
        cx = sqlite3.connect(dossier / "etat.sqlite3")
        cx.execute("CREATE TABLE pages (id INTEGER PRIMARY KEY, passe INTEGER, adresse TEXT, type TEXT)")
        cx.executemany("INSERT INTO pages (passe, adresse, type) VALUES (?, ?, ?)", [(passe, a, t) for a, t in pages])
        cx.commit()
        cx.close()
    return dossier


# ── La recette ────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_la_recette_parse_et_ne_vise_que_la_cible(c3):
    recette = recettes.lire(RECETTE)
    assert list(recette.hotes) == ["bounty-nodejs.datashield.co"]
    assert recette.moteur == "navigateur"
    assert (
        recette.autorisation and "Bot Bounty" in recette.autorisation
    )  # règle : une recette hors de chez nous porte une ligne `autorisation`
    assert recette.robots.respecter is True
    assert recette.bornes.pages_max == 150
    assert recette.bornes.profondeur == 4  # garde le parcours dans les pages valides (pas de 404 profonds)
    assert set(recette.pages) == {"liste", "fiche"}
    assert c3.verifier_cible(RECETTE) == ["bounty-nodejs.datashield.co"]


def test_la_recette_ne_clique_jamais_un_defi(c3):
    # `resoudre_defis` : faux dans la recette ET `--defis non` dans la commande des deux bras
    # (double garde ; règle : aucun solveur de CAPTCHA ni forge de jeton).
    from wisp.recettes import lire

    assert lire(RECETTE).resoudre_defis is False
    for bras in c3.BRAS:
        commande = c3.commande_run(RECETTE, Path("s"), bras, pages_max=5, moteur=None)
        assert commande[commande.index("--defis") + 1] == "non"


def test_un_hote_hors_cible_est_refuse_avant_tout(c3, tmp_path):
    ailleurs = tmp_path / "r.yaml"
    ailleurs.write_text(
        RECETTE.read_text().replace("bounty-nodejs.datashield.co", "www.leboncoin.fr"), encoding="utf-8"
    )
    with pytest.raises(c3.Refus, match="hors de la cible C3"):
        c3.verifier_cible(ailleurs)
    with pytest.raises(c3.Refus):
        c3.executer_serie(recette=ailleurs, dossier=tmp_path / "s", lanceur=lambda *a: pytest.fail("lancé"))


def test_depart_remplace_la_page_de_depart_dans_une_copie(c3, tmp_path):
    copie = c3.recette_avec_depart(RECETTE, "https://bounty-nodejs.datashield.co/catalogue?page=1", tmp_path)
    assert recettes.lire(copie).depart[0].url == "https://bounty-nodejs.datashield.co/catalogue?page=1"
    # l'original n'est pas touché :
    assert recettes.lire(RECETTE).depart[0].url == "https://bounty-nodejs.datashield.co/"
    with pytest.raises(c3.Refus, match="n'est pas un hôte de la recette"):
        c3.recette_avec_depart(RECETTE, "https://www.example.com/", tmp_path)


# ── Un seul levier ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_les_deux_bras_ne_different_que_par_le_levier(c3):
    base = c3.commande_run(RECETTE, Path("s/base-01"), "base", pages_max=12, moteur=None)
    levier = c3.commande_run(RECETTE, Path("s/levier-01"), "levier", pages_max=12, moteur=None)
    assert "--lecture-humaine" not in base
    assert levier[-1] == "--lecture-humaine"
    assert [x for x in levier if x != "--lecture-humaine"] == [x.replace("base", "levier") for x in base]
    for drapeau in ("--sans-memoire", "--sans-modele", "--robots", "--defis"):
        assert drapeau in base and drapeau in levier


def test_l_ordre_par_defaut_est_alterne(c3):
    assert c3.construire_parser().parse_args(["lancer"]).ordre == "alterne"
    assert c3.executer_serie.__kwdefaults__["ordre"] == "alterne"


def test_le_plan_des_runs(c3):
    assert c3.plan_des_runs(("base", "levier"), 2, "base-puis-levier") == [
        ("base", 1), ("base", 2), ("levier", 1), ("levier", 2),
    ]  # fmt: skip
    assert c3.plan_des_runs(("base", "levier"), 2, "alterne") == [
        ("base", 1), ("levier", 1), ("base", 2), ("levier", 2),
    ]  # fmt: skip


# ── Le rang du défi dans un resume.json ───────────────────────────────────────────────────────────────────────────────


def test_defi_a_la_fiche_4_rang_page_et_rang_fiche(c3, tmp_path):
    # 1 liste + 3 fiches lues, puis la 4e fiche est la page de défi (l'alerte ne compte pas comme lue).
    pages = [("https://h/liste", "liste")] + [(f"https://h/f{i}", "fiche") for i in range(1, 5)]
    _ecrire_run(
        tmp_path,
        arret={
            "signe": "defi", "detail": "défi non résolu (option désactivée) : statut 403",
            "adresse": "https://h/f4", "statut": 403,
        },
        faites=4, par_type={"liste": 1, "fiche": 3}, pages=pages,
    )  # fmt: skip
    r = c3.lire_run(tmp_path)
    assert (r["issue"], r["rang_page"], r["rang_fiche"], r["pages_lues"]) == ("defi_affiche", 5, 4, 4)
    assert r["type_defi"] == "defi_a_classer"
    assert r["statut_http"] == 403 and r["adresse_alerte"] == "https://h/f4"


def test_defi_sur_la_premiere_page_est_au_rang_1(c3, tmp_path):
    _ecrire_run(
        tmp_path, arret={"signe": "defi", "detail": "page de défi (datadome)", "adresse": "https://h/", "statut": 200}
    )
    r = c3.lire_run(tmp_path)
    assert (r["issue"], r["rang_page"], r["rang_fiche"]) == ("defi_affiche", 1, None)


def test_un_403_sans_defi_est_un_blocage_dur(c3, tmp_path):
    _ecrire_run(
        tmp_path, arret={"signe": "statut", "detail": "statut 403", "adresse": "https://h/f", "statut": 403}, faites=7
    )
    r = c3.lire_run(tmp_path)
    assert (r["issue"], r["type_defi"], r["rang_page"]) == ("bloque", "blocage_dur", 8)


def test_une_passe_sans_alerte_est_passee_sans_defi_et_sans_rang(c3, tmp_path):
    _ecrire_run(tmp_path, arret=None, faites=30)
    r = c3.lire_run(tmp_path)
    assert (r["issue"], r["type_defi"], r["rang_page"], r["pages_lues"]) == ("passe_sans_defi", "aucun", None, 30)


@pytest.mark.parametrize(
    ("detail", "attendu"),
    [
        ("défi non résolu (option désactivée) : page de défi (datadome) Device Check", "device_check"),
        ("page de défi interstitial (datadome)", "interstitiel"),
        ("défi non résolu (option désactivée) : statut 403", "defi_a_classer"),
    ],
)
def test_type_de_defi_d_apres_les_mots_de_l_alerte(c3, detail, attendu):
    assert c3.classer_type_defi({"arret": {"signe": "defi", "detail": detail}}) == attendu


def test_sans_resume_le_run_est_une_erreur(c3, tmp_path):
    r = c3.lire_run(tmp_path)
    assert r["issue"] == "erreur" and r["rang_page"] is None


# ── Le relevé CSV / JSONL ─────────────────────────────────────────────────────────────────────────────────────────────


def _faux_lanceur(rangs):
    """Un lanceur sans réseau : écrit un resume.json comme si Wisp s'arrêtait au défi du rang donné."""
    suite = iter(rangs)

    def lancer(commande, sortie, delai):
        rang = next(suite)
        sortie.mkdir(parents=True, exist_ok=True)
        arret = (
            None
            if rang is None
            else {"signe": "defi", "detail": "défi non résolu : statut 403", "adresse": "https://h/x", "statut": 403}
        )
        _ecrire_run(sortie, arret=arret, faites=(30 if rang is None else rang - 1))
        return 3 if arret else 0

    return lancer


def test_le_releve_a_une_ligne_par_run_au_format_csv_et_jsonl(c3, tmp_path):
    lignes = c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "serie", n=2, ip="203.0.113.7", pause_s=0, pages_max=30,
        lanceur=_faux_lanceur([4, 6, 9, None]), ecran=lambda _: None, meme_ip_ok=True,
    )  # fmt: skip
    assert [(x["bras"], x["repetition"], x["rang_page"], x["issue"]) for x in lignes] == [
        ("base", 1, 4, "defi_affiche"), ("levier", 1, 6, "defi_affiche"),
        ("base", 2, 9, "defi_affiche"), ("levier", 2, None, "passe_sans_defi"),
    ]  # fmt: skip
    with (tmp_path / "serie" / "releve.csv").open(encoding="utf-8", newline="") as f:
        lus = list(csv.DictReader(f))
    assert list(lus[0].keys()) == list(c3.COLONNES)
    assert [x["run"] for x in lus] == ["1", "2", "3", "4"]
    assert {x["ip"] for x in lus} == {"203.0.113.7"}
    assert [x["lecture_humaine"] for x in lus] == ["False", "True", "False", "True"]
    jsonl = [json.loads(x) for x in (tmp_path / "serie" / "releve.jsonl").read_text().splitlines()]
    assert len(jsonl) == 4 and jsonl[1]["bras"] == "levier"
    serie = json.loads((tmp_path / "serie" / "serie.json").read_text())
    assert serie["cible"] == "bounty-nodejs.datashield.co"
    assert serie["ordre"] == "alterne" and serie["ordre_reel"] == ["base-01", "levier-01", "base-02", "levier-02"]


def test_relancer_la_meme_serie_reprend_sans_rejouer_les_runs_faits(c3, tmp_path):
    kw = dict(recette=RECETTE, dossier=tmp_path / "s", n=2, ip="x", pause_s=0, ecran=lambda _: None, meme_ip_ok=True)
    c3.executer_serie(bras=("base",), lanceur=_faux_lanceur([5, 6]), **kw)
    suite = c3.executer_serie(bras=("base", "levier"), lanceur=_faux_lanceur([7, 8]), **kw)
    assert [(x["bras"], x["repetition"]) for x in suite] == [("levier", 1), ("levier", 2)]
    assert [x["run"] for x in c3.Releve(tmp_path / "s").lignes()] == [1, 2, 3, 4]


def test_a_blanc_n_ecrit_ni_ne_lance_rien(c3, tmp_path):
    vu = []
    c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", n=1, a_blanc=True, ecran=vu.append,
        lanceur=lambda *a: pytest.fail("lancé"), detecteur_ip=lambda: pytest.fail("IP détectée"),
    )  # fmt: skip
    assert not (tmp_path / "s").exists()
    assert any("--lecture-humaine" in x for x in vu) and any("[à blanc] base 01" in x for x in vu)


def test_l_ip_est_detectee_avant_chaque_run_avec_auto_et_jamais_sinon(c3, tmp_path):
    adresses = iter(["10.0.0.1", "10.0.0.2"])
    lignes = c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", n=1, ip="auto", pause_s=0, ecran=lambda _: None,
        lanceur=_faux_lanceur([3, 4]), detecteur_ip=lambda: next(adresses),
    )  # fmt: skip
    assert [x["ip"] for x in lignes] == ["10.0.0.1", "10.0.0.2"]


def test_une_pause_separe_les_runs(c3, tmp_path):
    pauses = []
    c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", n=2, ip="x", pause_s=42, ecran=lambda _: None,
        lanceur=_faux_lanceur([3, 3, 3, 3]), dormir=pauses.append, meme_ip_ok=True,
    )  # fmt: skip
    assert pauses == [42, 42, 42]  # entre 4 runs : 3 pauses, jamais avant le premier


def test_un_delai_depasse_est_une_erreur_notee(c3, tmp_path):
    lignes = c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", bras=("base",), n=1, ip="x", pause_s=0, ecran=lambda _: None,
        lanceur=lambda commande, sortie, delai: -1,
    )  # fmt: skip
    assert lignes[0]["issue"] == "erreur" and "délai" in lignes[0]["detail"]


def test_demander_type_note_ce_qu_equipe_a_vu(c3, tmp_path):
    lignes = c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", bras=("base",), n=1, ip="x", pause_s=0, demander_type=True,
        ecran=lambda _: None, lanceur=_faux_lanceur([5]), questionner=lambda _: "s",
    )  # fmt: skip
    assert lignes[0]["type_defi_confirme"] == "surimpression" and lignes[0]["type_defi"] == "defi_a_classer"


# ── Le bilan ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def _ligne(bras, rang, issue="defi_affiche", lues=None):
    return {
        "bras": bras,
        "issue": issue,
        "rang_page": rang,
        "pages_lues": lues if lues is not None else (rang or 1) - 1,
    }


def test_bilan_distributions_separees_et_test_de_permutation(c3):
    lignes = [_ligne("base", r) for r in (3, 4, 4, 5, 3, 4)] + [_ligne("levier", r) for r in (9, 10, 8, 11, 9, 10)]
    texte = c3.resumer(lignes)
    assert "NON (séparées)" in texte and "médiane" in texte
    t = c3.test_de_permutation([3, 4, 4, 5, 3, 4], [9, 10, 8, 11, 9, 10])
    assert t["difference_moyennes"] > 5 and t["p_levier_superieur"] < 0.01


def test_bilan_distributions_qui_se_recouvrent_pas_de_gain(c3):
    t = c3.test_de_permutation([4, 6, 5, 7, 5, 6], [5, 6, 4, 7, 6, 5])
    assert t["p_levier_superieur"] > 0.2
    assert "oui" in c3.resumer([_ligne("base", r) for r in (4, 6, 5)] + [_ligne("levier", r) for r in (5, 6, 4)])


def test_bilan_un_run_sans_blocage_est_censure_a_ses_pages_lues_et_pas_exclu(c3):
    par = c3.pages_par_bras(
        [_ligne("base", 4), _ligne("levier", None, "passe_sans_defi", lues=30), _ligne("levier", None, "erreur")]
    )
    assert par["base"] == {"pages": [3], "censures": 0, "erreurs": 0}  # pages tenues = rang du défi − 1
    assert par["levier"] == {"pages": [30], "censures": 1, "erreurs": 1}


def test_bilan_dit_combien_de_runs_sont_censures_par_bras(c3):
    lignes = [_ligne("base", r) for r in (5, 6)] + [_ligne("base", None, "passe_sans_defi", lues=40)]
    lignes += [_ligne("levier", None, "passe_sans_defi", lues=40)] * 2 + [_ligne("levier", 20)]
    texte = c3.resumer(lignes)
    assert "censurés (sans blocage) : 1 sur 3" in texte and "censurés (sans blocage) : 2 sur 3" in texte
    assert "3 run(s) censuré(s)" in texte and "pages [4, 5, 40]" in texte


def test_le_bilan_en_ligne_de_commande(c3, tmp_path, capsys):
    releve = c3.Releve(tmp_path)
    for x in [_ligne("base", 4), _ligne("levier", 9)]:
        releve.ajouter({**x, "serie": "s", "run": 1, "repetition": 1})
    assert c3.main(["bilan", str(tmp_path)]) == 0
    assert "levier" in capsys.readouterr().out
    assert c3.main(["bilan", str(tmp_path / "vide")]) == 2


# ── Bout en bout contre un serveur LOCAL qui injecte un défi au rang N ────────────────────────────────────────────────


def test_serie_de_bout_en_bout_contre_le_faux_site_local(c3, tmp_path):
    """Le vrai `wisp recolte lancer` (moteur http), base puis levier dans la même série, sur 127.0.0.1 : le site sert
    une page de défi à partir de la 3e fiche demandée ; le relevé en donne le rang, sans clic ni hôte réel. Un site
    neuf par bras (son compteur de fiches est celui du site, pas celui du run)."""
    lignes = []
    for bras in c3.BRAS:
        with SiteFactice(annonces=12, par_page=5, defi_apres=3) as site:
            recette = tmp_path / "recette-locale.yaml"
            recette.write_text(site.recette(nom="c3-local"), encoding="utf-8")
            lignes += c3.executer_serie(
                recette=recette, dossier=tmp_path / "serie", bras=(bras,), n=1, moteur="http", ip="203.0.113.7",
                pause_s=0, pages_max=20, delai_run_s=120, ecran=lambda _: None, meme_ip_ok=True,
            )  # fmt: skip
    assert [x["bras"] for x in lignes] == ["base", "levier"]
    for x in lignes:
        assert x["issue"] == "defi_affiche", x
        assert x["signe"] == "defi" and x["code_sortie"] == 1
        assert x["pages_lues"] == 3 and x["rang_page"] == 4  # une liste, deux fiches lues, puis le défi
        assert x["rang_fiche"] == 3  # le défi tombe sur la 3e fiche
    assert [x["run"] for x in c3.Releve(tmp_path / "serie").lignes()] == [1, 2]
    journal = (tmp_path / "serie" / "levier-01" / "journal.txt").read_text(encoding="utf-8")
    assert "défi non résolu (option désactivée)" in journal


# ── --godmode  : la passerelle du lanceur ─────────────────────────────────────────────────────────────────────


def test_godmode_retire_robots_et_ajoute_godmode_aux_deux_bras(c3):
    for bras in c3.BRAS:
        normale = c3.commande_run(RECETTE, Path("s"), bras, pages_max=5, moteur=None)
        godmode = c3.commande_run(RECETTE, Path("s"), bras, pages_max=5, moteur=None, godmode=True)
        assert "--robots" in normale and "--godmode" not in normale  # éteint par défaut
        assert "--robots" not in godmode and "--godmode" in godmode
        # rien d'autre ne change, et les défis restent coupés (règle : aucun solveur de CAPTCHA ni forge de jeton)
        assert [x for x in godmode if x != "--godmode"] == [x for x in normale if x != "--robots"]
        assert godmode[godmode.index("--defis") + 1] == "non"
        assert "oui" not in godmode and "--humain" not in godmode


def test_godmode_garde_le_levier_en_dernier(c3):
    levier = c3.commande_run(RECETTE, Path("s"), "levier", pages_max=5, moteur="navigateur", godmode=True)
    assert levier[-1] == "--lecture-humaine" and "--godmode" in levier


def test_godmode_est_note_dans_serie_json_et_dans_les_commandes(c3, tmp_path):
    lancees: list[list[str]] = []

    def lanceur(commande, sortie, delai):
        lancees.append(list(commande))
        return _faux_lanceur([4])(commande, sortie, delai)

    c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", n=1, ip="x", pause_s=0, ecran=lambda _: None,
        lanceur=lanceur, godmode=True, meme_ip_ok=True,
    )  # fmt: skip
    serie = json.loads((tmp_path / "s" / "serie.json").read_text())
    assert serie["godmode"] is True and "--godmode" in serie["constantes"] and "--robots" not in serie["constantes"]
    assert len(lancees) == 2 and all("--godmode" in c and "--robots" not in c for c in lancees)


def test_sans_godmode_serie_json_le_dit_aussi(c3, tmp_path):
    c3.executer_serie(
        recette=RECETTE, dossier=tmp_path / "s", n=1, ip="x", pause_s=0, ecran=lambda _: None,
        lanceur=_faux_lanceur([4, 5]), meme_ip_ok=True,
    )  # fmt: skip
    serie = json.loads((tmp_path / "s" / "serie.json").read_text())
    assert serie["godmode"] is False and "--robots" in serie["constantes"]


def test_une_serie_ne_se_reprend_pas_avec_l_autre_protocole(c3, tmp_path):
    kw = dict(recette=RECETTE, dossier=tmp_path / "s", n=1, ip="x", pause_s=0, ecran=lambda _: None)
    c3.executer_serie(bras=("base",), lanceur=_faux_lanceur([5]), **kw)
    with pytest.raises(c3.Refus, match="mélangerait deux protocoles"):
        c3.executer_serie(bras=("levier",), lanceur=lambda *a: pytest.fail("lancé"), godmode=True, **kw)


def test_le_parser_a_godmode_eteint_par_defaut(c3):
    assert c3.construire_parser().parse_args(["lancer"]).godmode is False
    assert c3.construire_parser().parse_args(["lancer", "--godmode"]).godmode is True


# ── Indépendance des runs : IP fraîche obligatoire ───────────────────────────────────────────────────────────────


def _serie_ip(c3, tmp_path, adresses, **kw):
    suite = iter(adresses)
    vu = []
    lancements = []

    def lanceur(commande, sortie, delai):
        lancements.append(sortie.name)
        return _faux_lanceur([4] * 10)(commande, sortie, delai)

    parametres = dict(recette=RECETTE, dossier=tmp_path / "s", n=2, ip="auto", pause_s=0, ecran=vu.append)
    parametres.update(kw)
    lignes = c3.executer_serie(lanceur=lanceur, detecteur_ip=lambda: next(suite), **parametres)
    return lignes, lancements, vu


def test_une_meme_ip_que_le_run_precedent_est_refusee_avant_de_lancer(c3, tmp_path):
    with pytest.raises(c3.Refus, match="Même IP que le run précédent : bascule ton 4G"):
        _serie_ip(c3, tmp_path, ["10.0.0.1", "10.0.0.1", "10.0.0.2"])
    # le premier run est fait et relevé ; le second n'a jamais été lancé
    assert [x["bras"] for x in c3.Releve(tmp_path / "s").lignes()] == ["base"]
    assert not (tmp_path / "s" / "levier-01").exists()


def test_apres_la_bascule_4g_la_meme_commande_reprend_la_serie(c3, tmp_path):
    with pytest.raises(c3.Refus):
        _serie_ip(c3, tmp_path, ["10.0.0.1", "10.0.0.1"])
    # l'IP a changé : la même commande reprend au run suivant ; le précédent est lu dans le relevé
    lignes, lancements, _ = _serie_ip(c3, tmp_path, ["10.0.0.2"], bras=("base", "levier"), n=1)
    assert lancements == ["levier-01"] and lignes[0]["ip"] == "10.0.0.2"
    # une IP revenue à celle d'avant-hier est acceptée : seul le run précédent compte
    lignes, _, _ = _serie_ip(c3, tmp_path, ["10.0.0.1"], n=2, bras=("base",))
    assert lignes[0]["bras"] == "base" and lignes[0]["repetition"] == 2


def test_le_premier_run_d_une_serie_n_est_jamais_refuse(c3, tmp_path):
    lignes, lancements, _ = _serie_ip(c3, tmp_path, ["10.0.0.1"], n=1, bras=("base",))
    assert lancements == ["base-01"] and lignes[0]["ip"] == "10.0.0.1"


def test_le_refus_a_lieu_avant_la_pause_et_avant_toute_requete(c3, tmp_path):
    pauses = []
    with pytest.raises(c3.Refus):
        _serie_ip(c3, tmp_path, ["10.0.0.1", "10.0.0.1"], pause_s=300, dormir=pauses.append)
    assert pauses == []


def test_meme_ip_ok_outrepasse_le_refus(c3, tmp_path):
    lignes, lancements, _ = _serie_ip(c3, tmp_path, ["10.0.0.1"] * 4, meme_ip_ok=True)
    assert lancements == ["base-01", "levier-01", "base-02", "levier-02"]


def test_une_ip_illisible_n_est_pas_verifiable_donc_refusee(c3, tmp_path):
    with pytest.raises(c3.Refus, match="IP illisible"):
        _serie_ip(c3, tmp_path, ["inconnue", "inconnue"])
    lignes, _, _ = _serie_ip(c3, tmp_path / "autre", ["inconnue"] * 4, meme_ip_ok=True)
    assert len(lignes) == 4


def test_le_lanceur_en_ligne_de_commande_refuse_avec_le_code_2(c3, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(c3, "SORTIES", tmp_path)
    monkeypatch.setattr(c3, "detecter_ip", lambda: "10.0.0.1")
    monkeypatch.setattr(c3, "lancer_run", _faux_lanceur([4] * 5))
    monkeypatch.setattr(
        c3, "time", type("T", (), {"sleep": staticmethod(lambda s: None), "monotonic": c3.time.monotonic})
    )
    assert c3.main(["lancer", "--serie", "v2", "-n", "1", "--pause", "0", "--recette", str(RECETTE)]) == 2
    assert "Même IP que le run précédent" in capsys.readouterr().err
    assert c3.construire_parser().parse_args(["lancer", "--meme-ip-ok"]).meme_ip_ok is True
