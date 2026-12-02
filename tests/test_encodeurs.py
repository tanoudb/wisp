"""Encodeurs : contrat, encodeur classique de référence et registre versionné (aucun encodeur neuronal ici)."""

from __future__ import annotations

import math

import pytest
from outils_memoire import observation, structurel

from wisp.encodeurs import Encodeur, VersionInconnue
from wisp.encodeurs.classique import EncodeurClassique
from wisp.encodeurs.registre import RegistreRefuse, activer, enregistrer, lister, revenir
from wisp.memoire.schema import CRANS, FOURNISSEURS, TYPES_CONTENU, VERSION_OBSERVATION, Observation


def avec_structure(**valeurs):
    return Observation(VERSION_OBSERVATION, observation().explicite, structurel(**valeurs))


def test_classique_respecte_le_contrat():
    e = EncodeurClassique()
    assert isinstance(e, Encodeur)
    assert (e.nom, e.version, e.type, e.version_observation) == ("classique", "1", "classique", VERSION_OBSERVATION)


def test_classique_deterministe():
    e = EncodeurClassique()
    o = avec_structure(statut=403, octets_corps=5000)
    assert e.encoder(o) == e.encoder(o) == EncodeurClassique().encoder(o)
    assert e.encoder_lot([o, observation()]) == [e.encoder(o), e.encoder(observation())]


def test_noms_alignes_sur_la_dimension():
    e = EncodeurClassique()
    assert e.noms is not None and len(e.noms) == e.dimension == len(set(e.noms))
    for o in (observation(), avec_structure()):
        assert len(e.encoder(o)) == e.dimension
    vecteur = dict(zip(e.noms, e.encoder(avec_structure(octets_corps=1000)), strict=True))
    assert vecteur["structurel.octets_corps"] == pytest.approx(math.log1p(1000))
    assert vecteur["explicite.cran=rapide"] == 1.0 and vecteur["explicite.cran=navigateur"] == 0.0
    assert vecteur["structurel.type_contenu=html"] == 1.0


def test_enumerations_en_un_parmi_n_avec_inconnu():
    e = EncodeurClassique()
    noms = e.noms
    for valeur in CRANS:
        assert f"explicite.cran={valeur}" in noms
    assert "explicite.cran=inconnu" in noms
    assert all(f"explicite.fournisseur={f}" in noms for f in FOURNISSEURS)
    assert all(f"structurel.type_contenu={t}" in noms for t in TYPES_CONTENU)
    sans_cran = Observation(VERSION_OBSERVATION, {"numero_tentative": 1}, None)
    vecteur = dict(zip(noms, e.encoder(sans_cran), strict=True))
    assert vecteur["explicite.cran=inconnu"] == 1.0
    assert sum(v for n, v in vecteur.items() if n.startswith("explicite.cran=")) == 1.0


def test_nombres_bornes_et_drapeaux():
    e = EncodeurClassique()
    o = Observation(VERSION_OBSERVATION, {"cran": "rapide", "json_vu": 5, "pages_hote_passe": -3}, None)
    vecteur = dict(zip(e.noms, e.encoder(o), strict=True))
    assert vecteur["explicite.json_vu"] == 1.0  # un drapeau vaut 0 ou 1
    assert vecteur["explicite.pages_hote_passe"] == 0.0  # borné à 0 en dessous


def test_structurel_absent_marque():
    e = EncodeurClassique()
    sans = dict(zip(e.noms, e.encoder(observation()), strict=True))
    avec = dict(zip(e.noms, e.encoder(avec_structure()), strict=True))
    assert sans["structurel_absent"] == 1.0 and avec["structurel_absent"] == 0.0
    assert all(v == 0.0 for n, v in sans.items() if n.startswith("structurel."))


def test_refuse_une_version_d_observation_inconnue():
    with pytest.raises(VersionInconnue):
        EncodeurClassique().encoder(Observation(VERSION_OBSERVATION + 1, {}, None))


def manifeste(version, nom="classique"):
    return {"nom": nom, "version": version, "type": "classique", "instantane": "jeu-1"}


def test_registre_refuse_d_ecraser(tmp_path):
    chemin = enregistrer(tmp_path, "encodeur", manifeste("1"))
    assert chemin == tmp_path / "encodeur" / "classique" / "1" / "manifeste.json" and chemin.is_file()
    with pytest.raises(RegistreRefuse):
        enregistrer(tmp_path, "encodeur", manifeste("1"))
    with pytest.raises(RegistreRefuse):
        enregistrer(tmp_path, "inconnu", manifeste("2"))
    with pytest.raises(RegistreRefuse):
        enregistrer(tmp_path, "encodeur", manifeste("../2"))


def test_registre_une_seule_version_active(tmp_path):
    for v in ("1", "2", "3"):
        enregistrer(tmp_path, "encodeur", manifeste(v))
    activer(tmp_path, "encodeur", "classique", "1")
    activer(tmp_path, "encodeur", "classique", "3")
    actives = [m["version"] for m in lister(tmp_path, "encodeur", "classique") if m["active"]]
    assert actives == ["3"] and [m["version"] for m in lister(tmp_path, "encodeur", "classique")] == ["1", "2", "3"]
    with pytest.raises(RegistreRefuse):
        activer(tmp_path, "encodeur", "classique", "9")


def test_registre_revenir_retablit_la_precedente(tmp_path):
    for v in ("1", "2"):
        enregistrer(tmp_path, "modele", manifeste(v, nom="m"))
    with pytest.raises(RegistreRefuse):
        revenir(tmp_path, "modele", "m")  # rien d'actif : rien à rétablir
    activer(tmp_path, "modele", "m", "1")
    activer(tmp_path, "modele", "m", "2")
    assert revenir(tmp_path, "modele", "m") == "1"
    assert [m["version"] for m in lister(tmp_path, "modele", "m") if m["active"]] == ["1"]
    with pytest.raises(RegistreRefuse):
        revenir(tmp_path, "modele", "m")  # plus de version précédente
