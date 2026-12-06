"""Essais réels du 06/12, partie 2.d : des lignes lues et aucune gardée est BLOQUÉ (jamais ACCEPTÉ, même pour peu de
lignes), avec la cause en une ligne. Sans réseau : des listes d'enregistrements."""

from __future__ import annotations

from wisp import qualite
from wisp.qualite import SpecChamp, SpecCollection

HOTES = ("exemple.test",)
SPEC = SpecCollection(
    champs=[SpecChamp("titre"), SpecChamp("prix", "nombre"), SpecChamp("lien", "lien")],
    cle=("lien",),
)


def controle(lignes):
    return qualite.controler({"annonces": lignes}, {"annonces": SPEC}, hotes=HOTES)


def test_quatre_lignes_toutes_hors_perimetre_sont_bloquees_avec_la_cause():
    lignes = [
        {"titre": f"Bien {i}", "prix": 100_000 + i, "lien": f"https://honoraires.autre.net/frais/{i}.pdf"}
        for i in range(4)
    ]
    c = controle(lignes)
    assert c.verdict == qualite.BLOQUE
    (message,) = c.bloquants
    assert "4 ligne(s) lue(s), aucune gardée" in message
    assert "4 adresse hors périmètre" in message
    assert "\n" not in message


def test_des_lignes_en_double_sont_bloquees_quand_aucune_ne_reste():
    """Une seule raison de retrait, nommée : ici les doublons (le message ne dit pas « toutes mises de côté »)."""
    lignes = [{"titre": "Bien", "prix": 100_000, "lien": "https://honoraires.autre.net/f.pdf"}] * 2
    c = controle(lignes)
    assert c.verdict == qualite.BLOQUE
    assert "adresse hors périmètre" in c.bloquants[-1]


def test_une_liste_vide_n_est_pas_bloquee_par_cette_regle():
    assert controle([]).bloquants == []


def test_une_ligne_gardee_ne_declenche_pas_la_regle():
    lignes = [{"titre": "Bien", "prix": 100_000, "lien": "https://exemple.test/annonce/1"}]
    assert not any("aucune gardée" in b for b in controle(lignes).bloquants)
