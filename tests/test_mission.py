"""La mission : objectif durable, champs typés, persistance, état, commande (aucune requête)."""

from __future__ import annotations

import sys

import pytest
import yaml

from wisp import mission

DEMANDE = "titre, prix, ville et lien de chaque annonce"


def _creer(**champs):
    base = {
        "objectif": DEMANDE,
        "adresse": "https://exemple.test/annonces",
        "autorisation": "site de test, lecture publique",
        "nom": "essai",
    }
    base.update(champs)
    return mission.creer(**base)


def test_une_mission_garde_l_objectif_les_champs_et_le_droit():
    m = _creer()
    assert m.nom == "essai" and m.etat == "planifiee"
    assert [c.nom for c in m.champs] == ["titre", "prix", "ville", "lien"]
    assert {c.nom: c.type for c in m.champs}["prix"] == "nombre"
    assert m.collection == "annonces"
    assert m.autorisation == "site de test, lecture publique"


def test_une_mission_se_relit_a_l_identique():
    m = _creer(pages_max=3, robots=False, repli="API officielle")
    relue = mission.charger("essai")
    assert relue == m
    assert (mission.dossier() / "essai.yaml").is_file()
    assert yaml.safe_load((mission.dossier() / "essai.yaml").read_text(encoding="utf-8"))["nom"] == "essai"


def test_un_nom_deja_pris_n_est_pas_ecrase():
    _creer()
    with pytest.raises(mission.MissionExistante):
        _creer(objectif="prix et lien de chaque annonce")


def test_une_cible_sans_autorisation_est_refusee():
    with pytest.raises(mission.MissionInvalide, match="autorisation"):
        _creer(autorisation="  ")


@pytest.mark.parametrize("adresse", ["exemple.test/annonces", "ftp://exemple.test/a", "https:///a", ""])
def test_une_adresse_invalide_est_refusee(adresse):
    with pytest.raises(mission.MissionInvalide, match="adresse"):
        _creer(adresse=adresse)


def test_un_intervalle_ou_un_plafond_invalide_est_refuse():
    with pytest.raises(mission.MissionInvalide, match="intervalle"):
        _creer(intervalle_s=0)
    with pytest.raises(mission.MissionInvalide, match="pages_max"):
        _creer(pages_max=0)


def test_lister_trie_et_nomme_un_fichier_illisible():
    _creer(nom="b")
    _creer(nom="a", adresse="https://autre.test/a")
    assert [m.nom for m in mission.lister()] == ["a", "b"]
    (mission.dossier() / "casse.yaml").write_text("pas: [du yaml", encoding="utf-8")
    with pytest.raises(mission.MissionIllisible, match="casse"):
        mission.lister()


def test_marquer_change_l_etat_et_garde_l_heure():
    _creer()
    m = mission.marquer("essai", "en_cours", quand="2026-12-09T20:00:00+01:00")
    assert m.etat == "en_cours" and m.derniere_execution == "2026-12-09T20:00:00+01:00"
    assert mission.charger("essai").etat == "en_cours"
    with pytest.raises(mission.MissionInvalide, match="état"):
        mission.marquer("essai", "fini")


def test_la_commande_est_celle_de_wisp_et_porte_l_autorisation():
    m = _creer(pages_max=3, robots=True)
    commande = mission.commande(m)
    assert commande[1:4] == ["-m", "wisp.cli", DEMANDE]
    assert "https://exemple.test/annonces" in commande
    assert commande[commande.index("--autorisation") + 1] == "site de test, lecture publique"
    assert commande[commande.index("--pages-max") + 1] == "3"
    assert "--robots" in commande


def test_une_mission_a_sources_passe_par_le_lanceur_multi_source(tmp_path):
    plan = tmp_path / "sources.yaml"
    plan.write_text("sources: []\n", encoding="utf-8")
    m = _creer(sources=plan)
    commande = mission.commande(m)
    assert commande[1].endswith("recolter_sources.py")
    assert str(plan) in commande


def test_lancer_marque_terminee_ou_bloquee_selon_le_code():
    _creer()
    assert mission.lancer(mission.charger("essai"), commande_lancee=[sys.executable, "-c", "raise SystemExit(0)"]) == 0
    assert mission.charger("essai").etat == "terminee"
    assert mission.lancer(mission.charger("essai"), commande_lancee=[sys.executable, "-c", "raise SystemExit(3)"]) == 3
    assert mission.charger("essai").etat == "bloquee"


def test_a_blanc_n_execute_rien_et_ne_change_pas_l_etat(capsys):
    _creer()
    assert mission.lancer(mission.charger("essai"), a_blanc=True) == 0
    assert "wisp.cli" in capsys.readouterr().out
    assert mission.charger("essai").etat == "planifiee"


def test_le_resume_dit_l_objectif_la_cible_et_le_rythme():
    texte = mission.resume(_creer())
    assert "Mission     essai [planifiee]" in texte
    assert DEMANDE in texte and "https://exemple.test/annonces" in texte
    assert "toutes les 3600 s" in texte and "robots.txt respecté" in texte
