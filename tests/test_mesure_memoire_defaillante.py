"""La fabrication des faits faux de `scripts/mesure_memoire_defaillante.py` : chaque scénario abîme la copie de la
mémoire de la façon dite, et le reste reste valide (le script constate ce que Wisp fait de faits faux, il ne doit pas
en fabriquer d'invalides)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from outils_memoire import episode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import mesure_memoire_defaillante as mesure  # noqa: E402

from wisp.memoire import base, chemins, schema  # noqa: E402

VERITE = {"fiche": "navigateur", "liste": "rapide", "dur": "navigateur-identite"}
T0 = 1_800_000_000.0


def _reels() -> list:
    return [
        episode(type_page=t, action=VERITE[t], horodatage=T0 + i, adresse_hachee=f"a{i}") for i, t in enumerate(VERITE)
    ]


def _memoire(dossier: Path) -> Path:
    partagee = dossier / "sites.sqlite3"
    con = base.ouvrir(partagee)
    try:
        base.inserer(con, _reels())
    finally:
        con.close()
    return partagee


def test_fabriquer_rend_un_episode_valide_du_meme_type():
    modele = _reels()[0]
    faux = mesure.fabriquer(modele, "rapide", "vide", T0)
    schema.valider(faux)
    assert (faux.hote, faux.type_page, faux.action, faux.issue) == (modele.hote, modele.type_page, "rapide", "vide")
    assert faux.id != modele.id


def test_trop_bas_donne_le_cran_du_dessous_et_rien_ou_il_n_y_en_a_pas():
    faux = mesure.faits_trop_bas(_reels(), VERITE, T0)
    assert set(faux) == {"fiche", "dur"}  # « liste » est déjà au plus bas
    assert faux["fiche"][0].action == "rapide" and faux["fiche"][0].issue == "ok"
    assert faux["dur"][0].action == "navigateur"


def test_trop_haut_echoue_jusqu_au_cran_dessus_qui_suffit():
    faux = mesure.faits_trop_hauts(_reels(), VERITE, T0)
    assert set(faux) == {"fiche", "liste"}  # « dur » est déjà au plus haut
    assert [(e.action, e.issue) for e in faux["liste"]] == [("rapide", "vide"), ("navigateur", "ok")]
    assert [e.action for e in faux["fiche"]] == ["rapide", "navigateur", "navigateur-identite"]
    assert faux["fiche"][-1].issue == "ok"


@pytest.mark.parametrize(("scenario", "jours"), [("obsolete_29j", 29), ("obsolete_31j", 31)])
def test_obsolete_recule_tous_les_faits(tmp_path, scenario, jours):
    partagee = _memoire(tmp_path)
    fait = mesure.abimer(scenario, tmp_path, _reels(), VERITE, None)
    assert fait["age_jours"] == jours
    attendus = sorted(r.horodatage - jours * mesure.JOUR for r in _reels())
    assert [e.horodatage for e in mesure.episodes_de(partagee)] == attendus


def test_opposes_ajoute_un_fait_rapide_ok_sur_les_types_qui_demandent_plus(tmp_path):
    partagee = _memoire(tmp_path)
    fait = mesure.abimer("opposes_recents", tmp_path, _reels(), VERITE, None)
    assert fait["types_alteres"] == ["dur", "fiche"]
    ajoutes = [e for e in mesure.episodes_de(partagee) if e.passe.startswith("fabrique-")]
    assert {e.type_page for e in ajoutes} == {"dur", "fiche"}
    assert all(e.action == "rapide" and e.issue == "ok" for e in ajoutes)
    vrai = {r.type_page: r.horodatage for r in _reels()}
    assert all(e.horodatage > vrai[e.type_page] for e in ajoutes)  # le faux est le plus récent


def test_opposes_anciens_met_le_faux_avant_le_vrai(tmp_path):
    partagee = _memoire(tmp_path)
    mesure.abimer("opposes_anciens", tmp_path, _reels(), VERITE, None)
    ajoutes = [e for e in mesure.episodes_de(partagee) if e.passe.startswith("fabrique-")]
    assert ajoutes
    vrai = {r.type_page: r.horodatage for r in _reels()}
    assert all(e.horodatage < vrai[e.type_page] for e in ajoutes)


def test_illisible_remplace_le_fichier_par_autre_chose_qu_une_base(tmp_path):
    partagee = _memoire(tmp_path)
    mesure.abimer("illisible", tmp_path, _reels(), VERITE, None)
    assert not partagee.read_bytes().startswith(b"SQLite format 3")


def test_privee_basse_met_le_cran_trop_bas_dans_la_privee_et_laisse_la_partagee(tmp_path):
    partagee = _memoire(tmp_path)
    mesure.abimer("privee_basse", tmp_path, _reels(), VERITE, "m1")
    privee = chemins("m1", tmp_path).privee
    assert {e.type_page for e in mesure.episodes_de(privee)} == {"fiche", "dur"}
    assert len(mesure.episodes_de(partagee)) == 3  # la partagée garde le vrai


def test_privee_vraie_copie_le_vrai_et_rend_la_partagee_trop_haute(tmp_path):
    partagee = _memoire(tmp_path)
    fait = mesure.abimer("privee_vraie", tmp_path, _reels(), VERITE, "m1")
    privee = chemins("m1", tmp_path).privee
    actions = {e.type_page: e.action for e in mesure.episodes_de(privee)}
    assert actions == VERITE
    assert fait["partagee_alteree"] == "trop_haut"
    assert any(e.issue == "vide" for e in mesure.episodes_de(partagee))


def test_privee_vide_cree_le_fichier_et_rend_la_partagee_trop_haute(tmp_path):
    partagee = _memoire(tmp_path)
    mesure.abimer("privee_vide", tmp_path, _reels(), VERITE, "m1")
    assert mesure.episodes_de(chemins("m1", tmp_path).privee) == []
    assert any(e.issue == "vide" for e in mesure.episodes_de(partagee))


def test_les_lectures_au_dessus_de_la_verite_et_les_echecs_sont_comptes(tmp_path):
    partagee = _memoire(tmp_path)
    liste = _reels()[1]
    mesure.ajouter(
        partagee,
        [
            mesure.fabriquer(liste, "navigateur", "vide", T0 + 100),  # au-dessus de « rapide », échouée
            mesure.fabriquer(liste, "rapide", "ok", T0 + 101),
        ],
    )
    sortie = mesure.lectures_de_la_passe([partagee, tmp_path / "absent.sqlite3"], T0 + 50, VERITE)
    assert sortie == {"tentatives_ecrites": 2, "au_dessus_de_la_verite": 1, "echouees": 1}
