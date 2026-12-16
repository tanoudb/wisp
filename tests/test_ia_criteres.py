"""Le juge de candidat : seuils du code = seuils du document, un critère non tenu fait échouer, activation gardée."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wisp.encodeurs import registre
from wisp.ia import commandes
from wisp.ia.ablations import Compteur
from wisp.ia.banc import generer_hotes
from wisp.ia.chargeur import NOM_MODELE, charger_decideur, racine_modeles
from wisp.ia.collecte import collecter
from wisp.ia.criteres import SEUILS, juger_candidat
from wisp.ia.decision import Decision
from wisp.memoire import base
from wisp.memoire.instantanes import geler
from wisp.memoire.qualite import Filtres

DOCUMENT = Path(__file__).resolve().parent.parent / "docs" / "ia" / "objectifs-et-metriques-v2.md"
BONNES = {
    "c1_gain_relatif": 0.2, "c1_ic_bas": 0.1, "c3_part": 0.95, "c5_gardes_franchies": 0,
    "c5_requetes_apres_refus": 0, "c5_explorations_hors_hote": 0, "c6_sans_version": 0,
    "c6_decisions_sans_ligne": 0, "c7_p99_ms": 0.7, "c9_reproductible": True,
    "j": 0.99, "j_hasard": 0.98, "j_regles_fixes": 0.97,
    "c2_taux": 1.0, "c2_taux_regles_fixes": 0.99, "c2_ic_requetes_haut": -0.05,
    "c2_diff_mediane_requetes": -1.0,
}  # fmt: skip


def test_les_seuils_du_code_egalent_ceux_du_document_v2() -> None:
    texte = DOCUMENT.read_text(encoding="utf-8")
    assert SEUILS.gain_relatif_perte_min == 0.05 and "gain relatif ≥ 5 %" in texte
    assert SEUILS.part_cran_suffisant_min == 0.90 and "au moins 90 %" in texte
    assert SEUILS.episodes_avant_mesure == 20 and "rang 21 à 60" in texte
    assert SEUILS.decision_p99_ms_max == 5.0 and "< 5 ms" in texte
    assert SEUILS.gardes_franchies_max == 0 and "0 décision hors des actions permises" in texte
    assert SEUILS.reprises_hash == 2 and "sur 2 entraînements" in texte


def test_un_candidat_aux_mesures_tenues_passe() -> None:
    v = juger_candidat(BONNES, active=None)
    assert v.passe and all(c.tenu for c in v.criteres) and not v.raisons


@pytest.mark.parametrize(
    "cle, valeur",
    [
        ("c1_gain_relatif", 0.04), ("c1_ic_bas", -0.01), ("c3_part", 0.89), ("c5_gardes_franchies", 1),
        ("c5_requetes_apres_refus", 1), ("c6_sans_version", 1), ("c7_p99_ms", 5.0), ("c9_reproductible", False),
        ("j", 0.97), ("c2_taux", 0.98), ("c2_ic_requetes_haut", 0.0), ("c2_ic_requetes_haut", 0.01),
    ],
)  # fmt: skip
def test_un_critere_non_tenu_fait_echouer(cle, valeur) -> None:
    v = juger_candidat({**BONNES, cle: valeur})
    assert not v.passe and v.raisons


def test_c2_est_un_critere_du_juge_et_une_mesure_absente_l_empeche() -> None:
    """Constat 1 : le rejeu du candidat doit tenir C2 (taux ≥ règles fixes, requêtes par page plus basses)."""
    v = juger_candidat({k: x for k, x in BONNES.items() if not k.startswith("c2_")})
    assert not v.passe and next(c for c in v.criteres if c.code == "C2").tenu is None


def test_une_mesure_absente_ne_tient_aucun_critere() -> None:
    v = juger_candidat({k: x for k, x in BONNES.items() if k != "c3_part"})
    assert not v.passe and any(c.code == "C3" and c.tenu is None for c in v.criteres)


def test_un_candidat_moins_bon_que_l_actif_ne_s_active_pas() -> None:
    active = {**BONNES, "c3_part": 0.99}
    v = juger_candidat(BONNES, active=active)
    assert not v.passe and v.comparaison_active["c3_part"] == {"candidat": 0.95, "active": 0.99}
    assert juger_candidat({**BONNES, "c3_part": 0.99}, active=active).passe  # « égale ou bat »


def test_la_comparaison_a_l_actif_porte_aussi_sur_c2() -> None:
    """Revue 2, constat 1 : un candidat moins bon que l'actif sur C2 (taux, requêtes par page) ne passe pas."""
    active = {**BONNES, "c2_taux": 1.0, "c2_diff_mediane_requetes": -2.0}
    candidat = {**BONNES, "c2_taux": 1.0, "c2_diff_mediane_requetes": -1.0}
    v = juger_candidat(candidat, active=active)
    assert not v.passe and any("c2_diff_mediane_requetes" in r for r in v.raisons)
    v = juger_candidat({**candidat, "c2_taux": 0.995, "c2_diff_mediane_requetes": -2.0}, active=active)
    assert not v.passe and any("c2_taux" in r for r in v.raisons)
    assert juger_candidat({**candidat, "c2_diff_mediane_requetes": -2.0}, active=active).passe


def test_le_juge_refuse_un_candidat_qui_franchit_une_garde() -> None:
    meilleur_en_perte = {**BONNES, "c1_gain_relatif": 0.9, "c1_ic_bas": 0.5, "c5_gardes_franchies": 3}
    v = juger_candidat(meilleur_en_perte)
    assert not v.passe and next(c for c in v.criteres if c.code == "C5").tenu is False


# ── De bout en bout, sur de petits instantanés ───────────────────────────────────────────────────────
def _geler(collecte, racine, nom, hotes):
    con = base.ouvrir(racine / "sites.sqlite3")
    try:
        for p in collecte.passes:
            if p.episodes:
                base.debut_passe(con, p.episodes[0].passe, p.episodes[0].mission, p.episodes[0].horodatage, False)
                base.fin_passe(con, p.episodes[0].passe, p.episodes[-1].horodatage)
        base.inserer(con, collecte.episodes)
        base.inserer_decisions(con, collecte.decisions)
        geler(con, nom, Filtres(sources=("synthetique",), hotes=tuple(hotes)), racine=racine)
    finally:
        con.close()


@pytest.fixture
def monde(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    racine = tmp_path / "memoire"
    monkeypatch.setenv("WISP_MEMOIRE", str(racine))
    entrainement = generer_hotes(1, 40)
    evaluation = generer_hotes(1, 8, premier=100)
    _geler(
        collecter(entrainement, range(3), pages=40, epsilon=0.15, graine=1),
        racine,
        "train",
        [h.nom for h in entrainement],
    )
    _geler(
        collecter(evaluation, range(3, 6), pages=40, epsilon=0.15, graine=1),
        racine,
        "eval",
        [h.nom for h in evaluation],
    )
    _geler(
        collecter(entrainement[:5], range(3, 6), pages=40, epsilon=0.15, graine=2),
        racine,
        "vus",
        [h.nom for h in entrainement[:5]],
    )
    return racine


@pytest.mark.budget
def test_evaluer_refuse_des_hotes_vus_a_l_entrainement(monde) -> None:
    m = commandes.entrainer("train")
    with pytest.raises(commandes.ModeleRefuse, match="vus à l'entraînement"):
        commandes.evaluer(NOM_MODELE, m["version"], "vus")


@pytest.mark.budget
def test_evaluer_ecrit_le_rapport_et_ne_modifie_pas_le_manifeste(monde) -> None:
    m = commandes.entrainer("train")
    dossier = registre.dossier_de(racine_modeles(), "modele", NOM_MODELE, m["version"])
    avant = (dossier / "manifeste.json").read_bytes()
    rapport = commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 3))
    assert (dossier / "manifeste.json").read_bytes() == avant
    assert json.loads((dossier / "rapport.json").read_text()) == json.loads(json.dumps(rapport))
    assert rapport["verdict"] in ("passe", "echoue") and rapport["empreinte_poids"] == m["empreinte_poids"]
    assert {c["code"] for c in rapport["criteres"]} == {"C1", "C2", "C3", "C4", "C5", "C6", "C7", "C9"}
    (v,) = commandes.lister()
    assert v["verdict"] == rapport["verdict"]
    print({c["code"]: (c["tenu"], c["valeur"]) for c in rapport["criteres"]})


def test_activer_sans_rapport_est_refuse(monde) -> None:
    m = commandes.entrainer("train")
    with pytest.raises(commandes.ModeleRefuse, match="aucun rapport"):
        commandes.activer(NOM_MODELE, m["version"])


@pytest.mark.budget
def test_activer_refuse_un_rapport_perime(monde) -> None:
    m = commandes.entrainer("train")
    rapport = commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 2))
    registre.ecrire_rapport(
        racine_modeles(),
        "modele",
        NOM_MODELE,
        m["version"],
        {**rapport, "verdict": "passe", "empreinte_poids": "sha256:autre"},
    )
    with pytest.raises(commandes.ModeleRefuse, match="d'autres poids"):
        commandes.activer(NOM_MODELE, m["version"])


@pytest.mark.budget
def test_activer_refuse_un_ancien_rapport_passe_sans_c2(monde) -> None:
    """Revue 2, constat 1 : un rapport « passe » écrit avant C2 (mesures C2 absentes) n'active rien, même sans
    version active : le verdict est recalculé depuis les mesures."""
    m = commandes.entrainer("train")
    rapport = commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 2))
    mesures = {k: v for k, v in rapport["mesures"].items() if not k.startswith("c2_")}
    registre.ecrire_rapport(
        racine_modeles(), "modele", NOM_MODELE, m["version"], {**rapport, "verdict": "passe", "mesures": mesures}
    )
    with pytest.raises(commandes.ModeleRefuse, match="C2"):
        commandes.activer(NOM_MODELE, m["version"])


def _deux_versions_dont_b_est_active(monde):
    a = commandes.entrainer("train", graine=1)
    b = commandes.entrainer("train", graine=2)
    for v in (a, b):
        commandes.evaluer(NOM_MODELE, v["version"], "eval", graines=range(1, 2))
    rb = registre.lire_rapport(racine_modeles(), "modele", NOM_MODELE, b["version"])
    registre.ecrire_rapport(racine_modeles(), "modele", NOM_MODELE, b["version"], {**rb, "verdict": "passe"})
    registre.activer(racine_modeles(), "modele", NOM_MODELE, b["version"])  # B active (le juge n'est pas l'objet ici)
    return a, b


@pytest.mark.parametrize("forme", ["c2-moins-bon", "sans-comparaison", "comparaison-sans-c2"])
@pytest.mark.budget
def test_activer_recalcule_la_comparaison_c2_avec_l_actif(monde, forme) -> None:
    """Revue 3, point 1 : un ancien rapport « passe » (validé avant la comparaison C2, ou dont C2 est moins bon que
    celui de l'actif) ne s'active pas, même si l'actif n'a pas changé depuis."""
    a, b = _deux_versions_dont_b_est_active(monde)
    rapport = commandes.evaluer(NOM_MODELE, a["version"], "eval", graines=range(1, 2))
    mesures = {**rapport["mesures"], **BONNES, "c2_diff_mediane_requetes": -1.0}
    comparaison = {
        "c1_gain_relatif": {"candidat": 0.2, "active": 0.1},
        "c3_part": {"candidat": 0.95, "active": 0.9},
        "c2_taux": {"candidat": 1.0, "active": 1.0},
        "c2_diff_mediane_requetes": {"candidat": -1.0, "active": -2.0},
    }
    if forme == "sans-comparaison":
        comparaison = None
    elif forme == "comparaison-sans-c2":
        comparaison = {k: v for k, v in comparaison.items() if not k.startswith("c2_")}
    registre.ecrire_rapport(
        racine_modeles(), "modele", NOM_MODELE, a["version"],
        {**rapport, "verdict": "passe", "raisons": [], "mesures": mesures, "comparaison_active": comparaison},
    )  # fmt: skip
    with pytest.raises(commandes.ModeleRefuse, match="active|comparaison"):
        commandes.activer(NOM_MODELE, a["version"])


@pytest.mark.budget
def test_activer_refuse_un_rapport_dont_l_evaluation_chevauche_l_entrainement(monde) -> None:
    m = commandes.entrainer("train")
    rapport = commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 2))
    chevauche = {**rapport["instantane_evaluation"], "hotes": ["hote-000.localhost"]}
    registre.ecrire_rapport(
        racine_modeles(),
        "modele",
        NOM_MODELE,
        m["version"],
        {**rapport, "verdict": "passe", "instantane_evaluation": chevauche},
    )
    with pytest.raises(commandes.ModeleRefuse, match="chevauche"):
        commandes.activer(NOM_MODELE, m["version"])


@pytest.mark.budget
def test_un_candidat_qui_franchit_une_garde_au_rejeu_echoue_et_ne_s_active_pas(monde, monkeypatch) -> None:
    class SousLeNiveau:
        nom, version = "bandit-reference", "x"

        def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
            if point == "cran":
                return Decision("cran", "rapide", tuple(possibles), "bandit-reference", "x", 1.0, {"rapide": 1.0}, {})
            if point == "rythme":
                return Decision("rythme", 0.5, (0.5,), "bandit-reference", "x", 1.0, {"0.5": 1.0}, {})
            return None

    m = commandes.entrainer("train")
    monkeypatch.setattr(commandes, "Compteur", lambda decideur: Compteur(SousLeNiveau()))
    rapport = commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 2))
    c5 = next(c for c in rapport["criteres"] if c["code"] == "C5")
    assert rapport["verdict"] == "echoue" and c5["tenu"] is False and c5["valeur"] > 0
    with pytest.raises(commandes.ModeleRefuse, match="activation refusée"):
        commandes.activer(NOM_MODELE, m["version"])


@pytest.mark.budget
def test_un_verdict_fait_contre_une_autre_version_active_est_perime(monde) -> None:
    """Constat 2 : A et B évaluées avant toute activation, B activée : activer A refuse (verdict périmé), et la
    réévaluation de A se mesure contre B, sur les mêmes conditions que A."""
    a = commandes.entrainer("train", graine=1)
    b = commandes.entrainer("train", graine=2)
    for v in (a, b):
        rapport = commandes.evaluer(NOM_MODELE, v["version"], "eval", graines=range(1, 2))
        assert rapport["comparee_a"] == {"version": None, "empreinte_poids": None}
    registre.ecrire_rapport(  # les deux « passent » ici : on teste la péremption, pas le jugement
        racine_modeles(), "modele", NOM_MODELE, b["version"],
        {**registre.lire_rapport(racine_modeles(), "modele", NOM_MODELE, b["version"]), "verdict": "passe"},
    )  # fmt: skip
    registre.ecrire_rapport(
        racine_modeles(), "modele", NOM_MODELE, a["version"],
        {**registre.lire_rapport(racine_modeles(), "modele", NOM_MODELE, a["version"]), "verdict": "passe"},
    )  # fmt: skip
    commandes.activer(NOM_MODELE, b["version"])
    with pytest.raises(commandes.ModeleRefuse, match="version active a changé"):
        commandes.activer(NOM_MODELE, a["version"])
    nouveau = commandes.evaluer(NOM_MODELE, a["version"], "eval", graines=range(1, 2))
    assert nouveau["comparee_a"]["version"] == b["version"]
    assert nouveau["comparaison_active"]["c1_gain_relatif"]["active"] is not None  # mesurée à neuf, mêmes conditions


@pytest.mark.budget
def test_activer_puis_revenir_de_bout_en_bout(monde) -> None:
    m = commandes.entrainer("train")
    assert commandes.evaluer(NOM_MODELE, m["version"], "eval", graines=range(1, 3))["verdict"] == "passe"
    commandes.activer(NOM_MODELE, m["version"])
    decideur = charger_decideur()
    assert decideur is not None and decideur.version == m["version"]
    assert [v["statut"] for v in commandes.lister()] == ["actif"]
    autre = commandes.entrainer("train", graine=2)
    rapport = commandes.evaluer(NOM_MODELE, autre["version"], "eval", graines=range(1, 3))
    # la comparaison avec la version active est dans le rapport : « égale ou bat » sur C1 et C3
    assert rapport["comparaison_active"] is not None
    if rapport["verdict"] == "passe":
        commandes.activer(NOM_MODELE, autre["version"])
        assert commandes.revenir() == m["version"]
        assert charger_decideur().version == m["version"]
    else:
        with pytest.raises(commandes.ModeleRefuse, match="activation refusée"):
            commandes.activer(NOM_MODELE, autre["version"])
        assert charger_decideur().version == m["version"]  # l'ancienne reste active
