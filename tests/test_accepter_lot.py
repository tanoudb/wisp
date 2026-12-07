"""L'outil d'acceptation d'un lot : il juge les valeurs lues, pas seulement les taux (`scripts/accepter_lot.py`)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("accepter_lot", RACINE / "scripts" / "accepter_lot.py")
accepter_lot = importlib.util.module_from_spec(_SPEC)
sys.modules["accepter_lot"] = accepter_lot
_SPEC.loader.exec_module(accepter_lot)

LIEN = "https://e.test/annonce/1"


def _rejeu(code=0, essai=None, lignes=None):
    return accepter_lot.Rejeu(code, Path("."), "", essai or {}, lignes or [])


def test_une_valeur_juste_est_tenue():
    voulu = [{"lien": LIEN, "prix": 84000, "ville": ["ANTIBES", "ANTIBES (06160)"]}]
    lue = [{"lien": LIEN, "prix": 84000.0, "ville": "ANTIBES (06160)"}]
    assert accepter_lot.comparer_lignes("ligne", lue, voulu) == []


def test_un_champ_plein_mais_faux_est_dit_avec_l_ecart_exact():
    ecarts = accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "surface": 2700}], [{"lien": LIEN, "surface": 234}])
    assert ecarts == ["ligne 1 : surface 2700 au lieu de 234"]


def test_un_champ_vide_attendu_vide_est_tenu_et_plein_ne_l_est_pas():
    assert (
        accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "marque": None}], [{"lien": LIEN, "marque": None}]) == []
    )
    (ecart,) = accepter_lot.comparer_lignes(
        "ligne", [{"lien": LIEN, "marque": "sidi ali"}], [{"lien": LIEN, "marque": None}]
    )
    assert "marque 'sidi ali' au lieu de vide" in ecart


def test_une_ligne_attendue_absente_est_dite():
    (ecart,) = accepter_lot.comparer_lignes("liste", [{"lien": "https://e.test/autre"}], [{"lien": LIEN}])
    assert LIEN in ecart and "n'est pas lue" in ecart


def test_sans_ligne_lue_rien_n_est_tenu():
    assert accepter_lot.comparer_lignes("ligne", [], [{"lien": LIEN}]) == ["ligne : aucune ligne lue"]


def test_le_code_et_la_methode_sont_juges():
    attendu = {"code": 0, "methode": "M5"}
    assert accepter_lot.juger(attendu, _rejeu(0, {"essai": {"retenue": "M5"}}), Path(".")) == []
    ecarts = accepter_lot.juger(attendu, _rejeu(1, {"essai": {"retenue": "M6"}}), Path("."))
    assert ecarts == ["code 1 au lieu de 0", "méthode M6 au lieu de M5"]


def test_l_arret_sur_une_fiche_absente_se_lit_dans_les_motifs():
    essai = {"essai": {"methodes": [{"motif": f"échec PageAbsente : rejeu hors ligne « {LIEN} »"}]}}
    assert accepter_lot.juger({"fiche_demandee": [LIEN]}, _rejeu(1, essai), Path(".")) == []
    assert accepter_lot.juger({"fiche_demandee": ["https://e.test/ailleurs"]}, _rejeu(1, essai), Path("."))


def test_la_liste_lue_avant_l_arret_est_comparee():
    essai = {"essai": {"methodes": [{"motif": "", "liste_lue": [{"lien": LIEN, "prix": 5}]}]}}
    assert accepter_lot.juger({"liste": [{"lien": LIEN, "prix": 5}]}, _rejeu(1, essai), Path(".")) == []
    assert accepter_lot.juger({"liste": [{"lien": LIEN, "prix": 6}]}, _rejeu(1, essai), Path("."))


def test_identique_au_lot_ignore_les_durees_et_le_transport(tmp_path):
    (tmp_path / "essai.json").write_text('{"essai": {"retenue": "M5", "secondes": 1.5}, "reseau": {"total": 24}}')
    lu = {"essai": {"retenue": "M5", "secondes": 0.2}, "reseau": {"total": 0}}
    assert accepter_lot.juger({"identique_au_lot": True}, _rejeu(0, lu), tmp_path) == []
    autre = {"essai": {"retenue": "M6", "secondes": 0.2}}
    assert accepter_lot.juger({"identique_au_lot": True}, _rejeu(0, autre), tmp_path)


def _methodes(*entrees):
    return {"essai": {"retenue": "M6", "methodes": list(entrees)}}


RETENUE_40 = {"methode": "M6", "statut": "retenue", "enregistrements": 40}


def test_le_nombre_d_enregistrements_de_la_methode_retenue_est_juge():
    essai = _methodes({"methode": "M4", "statut": "rejetée", "enregistrements": 5}, RETENUE_40)
    assert accepter_lot.juger({"enregistrements": 40}, _rejeu(0, essai), Path(".")) == []
    # un découpage qui lit 138 blocs pour 40 cartes ne passe plus
    lu = _methodes({**RETENUE_40, "enregistrements": 138})
    assert accepter_lot.juger({"enregistrements": 40}, _rejeu(0, lu), Path(".")) == [
        "enregistrements 138 au lieu de 40"
    ]


def test_sans_methode_retenue_le_compte_est_dit_absent():
    ecarts = accepter_lot.juger({"enregistrements": 40}, _rejeu(1, _methodes()), Path("."))
    assert ecarts == ["enregistrements : aucune méthode retenue dans essai.json"]


def test_un_lien_en_double_dans_la_liste_ou_l_echantillon_est_dit():
    double = [{"lien": LIEN}, {"lien": LIEN}, {"lien": "https://e.test/annonce/2"}]
    (ecart,) = accepter_lot.juger({"liens_distincts": True}, _rejeu(1, _methodes({"liste_lue": double})), Path("."))
    assert "liste" in ecart and LIEN in ecart
    (ecart,) = accepter_lot.juger({"liens_distincts": True}, _rejeu(0, lignes=double), Path("."))
    assert "ligne" in ecart and LIEN in ecart


def test_des_liens_tous_distincts_sont_tenus_et_sans_ligne_ce_n_est_pas_tenu():
    distincts = [{"lien": LIEN}, {"lien": "https://e.test/annonce/2"}]
    assert accepter_lot.juger({"liens_distincts": True}, _rejeu(0, lignes=distincts), Path(".")) == []
    assert accepter_lot.juger({"liens_distincts": True}, _rejeu(0), Path(".")) == [
        "liens_distincts : aucune ligne ni liste lue"
    ]


def test_le_fichier_d_attendus_du_07_12_est_lisible_et_sans_nom_de_personne():
    attendus = yaml.safe_load((RACINE / "scripts" / "essais_attendus" / "2026-12-07.yaml").read_text(encoding="utf-8"))
    noms = {
        e.nom for e in accepter_lot.rejouer_essais.charger_liste(accepter_lot.rejouer_essais.LISTE_PAR_DEFAUT).essais
    }
    assert set(attendus) == noms
    for attendu in attendus.values():
        for ligne in [*attendu.get("lignes", []), *attendu.get("liste", [])]:
            assert "lien" in ligne


def test_un_debut_de_valeur_attendu_est_juge():
    voulu = [{"lien": LIEN, "description": {"commence_par": "Je propose des capots"}}]
    assert (
        accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "description": "Je propose des capots, très"}], voulu)
        == []
    )
    (ecart,) = accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "description": "Autre texte"}], voulu)
    assert "description 'Autre texte' ne commence pas par 'Je propose des capots'" in ecart
    (ecart,) = accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "description": None}], voulu)
    assert "description vide ne commence pas par" in ecart


def test_aucun_champ_ne_doit_contenir_un_morceau_de_texte():
    attendu = {"aucun_champ_contient": {"ville": "à vendre"}}
    bonne = _rejeu(lignes=[{"lien": LIEN, "ville": "SAVIGNY"}])
    assert accepter_lot.juger(attendu, bonne, Path(".")) == []
    fausse = _rejeu(lignes=[{"lien": LIEN, "ville": "Maison à vendre Ancy (69490)"}])
    (ecart,) = accepter_lot.juger(attendu, fausse, Path("."))
    assert "ville" in ecart and "à vendre" in ecart and LIEN in ecart


def test_aucun_champ_contient_ne_tient_pas_sans_ligne_lue():
    (ecart,) = accepter_lot.juger({"aucun_champ_contient": {"ville": "à vendre"}}, _rejeu(), Path("."))
    assert "aucune ligne" in ecart


def test_les_trois_fichiers_d_attendus_ont_les_sept_essais_et_pas_de_nom_de_personne():
    for fichier in ("2026-12-07.yaml", "2026-12-07-2.yaml", "2026-12-07-3.yaml"):
        attendus = yaml.safe_load((RACINE / "scripts" / "essais_attendus" / fichier).read_text(encoding="utf-8"))
        noms = {
            e.nom
            for e in accepter_lot.rejouer_essais.charger_liste(accepter_lot.rejouer_essais.LISTE_PAR_DEFAUT).essais
        }
        assert set(attendus) == noms, fichier


def test_un_dossier_de_lot_inconnu_est_une_erreur_d_usage(tmp_path, capsys):
    attendus = RACINE / "scripts" / "essais_attendus" / "2026-12-07.yaml"
    assert accepter_lot.main([str(tmp_path / "absent"), "--attendus", str(attendus)]) == 2
    assert "Usage" in capsys.readouterr().err


@pytest.mark.parametrize("nom", ["inconnu"])
def test_un_essai_inconnu_est_une_erreur_d_usage(tmp_path, capsys, nom):
    attendus = RACINE / "scripts" / "essais_attendus" / "2026-12-07.yaml"
    assert accepter_lot.main([str(tmp_path), "--attendus", str(attendus), nom]) == 2


# ── Tour 5 : la marque « vide dans la source » et le jugement de `rejouer_essais` ──────────────────────────────


def test_la_marque_vide_dans_la_source_se_compare_a_un_morceau_de_liste():
    voulu = [{"lien": LIEN, "_vide_dans_la_source": {"contient": "titre"}}]
    assert accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "_vide_dans_la_source": ["titre"]}], voulu) == []
    (ecart,) = accepter_lot.comparer_lignes("ligne", [{"lien": LIEN}], voulu)
    assert "_vide_dans_la_source vide ne contient pas 'titre'" in ecart
    (ecart,) = accepter_lot.comparer_lignes("ligne", [{"lien": LIEN, "_vide_dans_la_source": ["prix"]}], voulu)
    assert "ne contient pas 'titre'" in ecart


def _essai_avec(champs):
    re = accepter_lot.rejouer_essais
    return re.Essai("e", "d", "http://a", [], re.Attendu(code=0, champs_a_100=champs))


def test_le_jugement_de_rejouer_essais_dit_tenu_avec_des_vides_marques():
    lignes = [
        {"lien": f"{LIEN}/{i}", "titre": "" if i < 4 else "T", "_vide_dans_la_source": ["titre"] if i < 4 else None}
        for i in range(100)
    ]
    attendu = {"rejouer_essais": "tenu"}
    rejeu = accepter_lot.Rejeu(0, Path("."), "", {"methode": "M1"}, lignes)
    assert accepter_lot.juger(attendu, rejeu, Path("."), _essai_avec(["titre", "lien"])) == []


def test_le_jugement_de_rejouer_essais_dit_non_tenu_sans_la_marque():
    lignes = [{"lien": f"{LIEN}/{i}", "titre": "" if i < 4 else "T"} for i in range(100)]
    rejeu = accepter_lot.Rejeu(0, Path("."), "", {"methode": "M1"}, lignes)
    (ecart,) = accepter_lot.juger({"rejouer_essais": "tenu"}, rejeu, Path("."), _essai_avec(["titre"]))
    assert "rejouer_essais" in ecart and "champ titre à 96%" in ecart
