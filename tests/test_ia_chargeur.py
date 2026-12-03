"""Le registre des candidats et le chargeur sûr : un modèle illisible ou lent ne casse jamais une récolte."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from test_decision_branchement import HOTE, _episodes, _producteur
from test_escalade import BONNE, Cran, auto

from wisp.encodeurs import registre
from wisp.ia import commandes
from wisp.ia.banc import generer_hotes
from wisp.ia.chargeur import NOM_MODELE, DecideurProtege, charger_decideur, racine_modeles
from wisp.ia.collecte import collecter
from wisp.memoire import racine as racine_memoire

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from collecte_exploration import ecrire  # noqa: E402


@pytest.fixture
def instantane(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    collecte = collecter(generer_hotes(1, 10), range(3), pages=30, epsilon=0.2, graine=1)
    ecrire(collecte, tmp_path, "essai")
    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))
    return "essai"


def _actif(instantane: str) -> str:
    m = commandes.entrainer(instantane)
    registre.activer(racine_modeles(), "modele", NOM_MODELE, m["version"])
    return m["version"]


def test_entrainer_produit_un_candidat_jamais_actif(instantane) -> None:
    m = commandes.entrainer(instantane)
    (v,) = commandes.lister()
    assert (v["version"], v["statut"], v["verdict"]) == (m["version"], "candidat", None)
    assert charger_decideur() is None


def test_le_manifeste_cite_l_encodeur_l_instantane_la_graine_et_le_commit(instantane) -> None:
    m = commandes.entrainer(instantane, graine=4)
    assert m["encodeur"] == {"nom": "classique", "version": "1"}
    assert m["instantane"]["nom"] == instantane and m["instantane"]["empreinte"].startswith("sha256:")
    assert m["graine"] == 4 and m["commit"] and m["architecture"] and m["version_contexte"] == 1
    assert m["empreinte_poids"].startswith("sha256:") and m["nb_parametres"] > 0 and m["cout_par_cran"]
    dossier = registre.dossier_de(racine_modeles(), "modele", NOM_MODELE, m["version"])
    assert json.loads((dossier / "manifeste.json").read_text())["version"] == m["version"]
    assert (dossier / "poids.json").is_file()


def test_le_manifeste_n_est_jamais_ecrase(instantane) -> None:
    commandes.entrainer(instantane)
    with pytest.raises(commandes.ModeleRefuse, match="déjà enregistré"):
        commandes.entrainer(instantane)


def test_entrainer_refuse_un_instantane_absent(instantane) -> None:
    with pytest.raises(commandes.ModeleRefuse, match="introuvable"):
        commandes.entrainer("absent")


def test_entrainer_refuse_un_jeu_trop_pauvre(instantane) -> None:
    with pytest.raises(commandes.ModeleRefuse, match="pas assez"):
        commandes.entrainer(instantane, jour_de_coupure=0)  # aucun jour avant 0


def test_revenir_retablit_la_version_precedente(instantane) -> None:
    v1 = _actif(instantane)
    v2 = commandes.entrainer(instantane, graine=2)["version"]
    registre.activer(racine_modeles(), "modele", NOM_MODELE, v2)
    assert commandes.revenir() == v1
    statuts = {v["version"]: v["statut"] for v in commandes.lister()}
    assert statuts == {v1: "actif", v2: "retire"}


def test_une_seule_version_active_par_nom(instantane) -> None:
    v1 = _actif(instantane)
    v2 = commandes.entrainer(instantane, graine=2)["version"]
    registre.activer(racine_modeles(), "modele", NOM_MODELE, v2)
    assert [v["version"] for v in commandes.lister() if v["active"]] == [v2]
    assert {v["statut"] for v in commandes.lister() if v["version"] == v1} == {"retire"}


def test_lister_montre_statut_et_verdict(instantane) -> None:
    v = _actif(instantane)
    registre.ecrire_rapport(racine_modeles(), "modele", NOM_MODELE, v, {"verdict": "echoue"})
    (m,) = commandes.lister()
    assert (m["statut"], m["verdict"]) == ("actif", "echoue")
    assert registre.lire_rapport(racine_modeles(), "modele", NOM_MODELE, v) == {"verdict": "echoue"}


# ── Cas 5 : illisible ou lent → les règles fixes, mêmes enregistrements que sans modèle ──────────────
def _passe(tmp_path, decideur):
    ecrivain, producteur = _producteur(tmp_path)
    moteur = auto(Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)]))
    moteur.brancher_memoire(producteur)
    if decideur is not None:
        moteur.brancher_decideur(decideur, None)
    moteur.ouvrir()
    moteur.lire(HOTE)
    ecrivain.fermer()
    return [(e.action, e.issue, e.politique, e.propension, e.distribution) for e in _episodes(tmp_path)]


class Dort:
    nom, version = "lent", "1"

    def decider(self, *a, **k):
        time.sleep(0.02)
        return None


@pytest.mark.parametrize("abime", ["poids_corrompus", "architecture_inconnue", "poids_modifies"])
def test_modele_illisible_retombe_sur_les_regles_fixes(instantane, tmp_path, abime) -> None:
    v = _actif(instantane)
    poids = registre.dossier_de(racine_modeles(), "modele", NOM_MODELE, v) / "poids.json"
    if abime == "poids_corrompus":
        poids.write_text("{pas du json", encoding="utf-8")
    elif abime == "architecture_inconnue":
        poids.write_text(json.dumps({**json.loads(poids.read_text()), "architecture": "autre-9"}), encoding="utf-8")
    else:
        poids.write_text(json.dumps({**json.loads(poids.read_text()), "graine": 99}), encoding="utf-8")
    alertes: list[str] = []
    assert charger_decideur(alerte=alertes.append) is None
    assert len(alertes) == 1 and "règles fixes" in alertes[0]
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    avec = _passe(tmp_path / "a", charger_decideur(alerte=lambda _: None))
    sans = _passe(tmp_path / "b", None)
    assert avec == sans and avec[0][2] == "regles-fixes"


def test_modele_lent_retombe_sur_les_regles_fixes_puis_se_coupe(tmp_path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    protege = DecideurProtege(Dort(), budget_ms=5.0)
    assert _passe(tmp_path / "a", protege) == _passe(tmp_path / "b", None)
    assert protege.depassements == 1 and not protege.coupe
    for _ in range(2):
        protege.decider("cran", {}, ("rapide",))
    assert protege.coupe and protege.decider("cran", {}, ("rapide",)) is None
    assert protege.depassements == 3  # coupé : plus aucun appel au modèle


def test_un_depassement_isole_ne_coupe_pas(tmp_path) -> None:
    class Parfois:
        nom, version = "p", "1"
        n = 0

        def decider(self, *a, **k):
            self.n += 1
            if self.n % 3 == 0:
                time.sleep(0.02)

    protege = DecideurProtege(Parfois(), budget_ms=5.0)
    for _ in range(30):
        protege.decider("cran", {}, ("rapide",))
    assert protege.depassements == 10 and not protege.coupe  # jamais 3 d'affilée


def test_un_modele_actif_sain_decide_dans_une_passe(instantane, tmp_path) -> None:
    _actif(instantane)
    decideur = charger_decideur()
    assert decideur is not None and decideur.nom == "bandit-reference"
    assert racine_memoire()  # l'isolation de la mémoire est en place
    resultat = _passe(tmp_path, decideur)
    assert resultat and resultat[0][1] == "ok"


def test_le_parcours_charge_le_modele_actif_sauf_avec_sans_modele(instantane) -> None:
    from types import SimpleNamespace

    from wisp.parcours import Parcours

    _actif(instantane)

    def charger(sans_modele: bool):
        soi = SimpleNamespace(options=SimpleNamespace(sans_modele=sans_modele), _ecran=lambda _: None)
        return Parcours._charger_decideur(soi)

    assert isinstance(charger(False), DecideurProtege)
    assert charger(True) is None
