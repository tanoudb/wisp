"""Étape 6, banc de perturbations : un site qui change ne casse plus la récolte.

Pour chacun des faux sites de M1, M2, M4, M5, M6 et M9, la récolte normale donne la vérité ; le site est perturbé
(classes renommées, champ déplacé, clé JSON changée, liste JSON déplacée, API déplacée, pagination changée, mêmes
changements avec des valeurs jamais vues, champ supprimé) et la commande est relancée avec `--reparer`. Mesures,
affichées avec `-s` :
- champs retrouvés sans intervention : la part des champs touchés dont la complétude est revenue (≥ 90 % de la vérité) ;
- exactitude : la part des valeurs écrites qui sont celles de la vérité (une valeur fausse écrite compte contre) ;
- le témoin : sans perturbation, rien n'est réparé ; un champ supprimé : rien n'est écrit à sa place.
Seuils du critère de l'étape : 80 % de champs retrouvés, 95 % d'exactitude (chiffres réels au rapport de l'essai)."""

from __future__ import annotations

import socket

import pytest
from banc_perturbations import CHAMPS, cas_du_banc, comparer, jouer_site

SEUIL_RETROUVES = 0.80
SEUIL_EXACTITUDE = 0.95


@pytest.fixture(scope="module")
def banc(tmp_path_factory):
    connecter = socket.socket.connect

    def seulement_local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = seulement_local
    try:
        return [jouer_site(f, tmp_path_factory.mktemp("pert")) for f in cas_du_banc()]
    finally:
        socket.socket.connect = connecter


def _scenarios(banc):
    for site in banc:
        for nom, s in site["scenarios"].items():
            if s["perturbation"] is not None:
                yield site, nom, s, s["perturbation"].verite(site["verite"])


def _mesures(banc):
    touches = retrouves = ecrites = justes = 0
    detail = []
    for site, nom, s, verite in _scenarios(banc):
        ref = comparer(verite, verite)
        c = comparer(verite, s["lignes"])
        for champ in s["perturbation"].touches:
            touches += 1
            ok = s["code"] == 0 and c["ecrites"][champ] >= 0.9 * ref["ecrites"][champ] and bool(s["reparations"])
            retrouves += ok
            detail.append((site["site"].nom, nom, champ, ok))
        ecrites += sum(c["ecrites"][ch] for ch in CHAMPS)
        justes += sum(c["justes"][ch] for ch in CHAMPS)
    return touches, retrouves, ecrites, justes, detail


def test_le_banc_couvre_les_perturbations(banc):
    vues = {nom for _site, nom, _s, _v in _scenarios(banc)}
    assert vues == {
        "classes_renommees",
        "champ_deplace",
        "cle_json_changee",
        "liste_json_deplacee",
        "api_deplacee",
        "pagination_changee",
        "classes_et_valeurs_neuves",
        "cles_et_valeurs_neuves",
        "leurre_et_prix_neufs",
        "champ_supprime",
    }


def test_la_verite_est_complete(banc):
    for site in banc:
        assert site["code_base"] == 0, site["site"].nom
        assert site["verite"]
        assert all(ligne.get(c) not in (None, "") for ligne in site["verite"] for c in CHAMPS), site["site"].nom


def test_sans_perturbation_rien_n_est_repare(banc):
    for site in banc:
        t = site["scenarios"]["temoin"]
        assert t["reparations"] == [], site["site"].nom
        assert t["lignes"] == site["verite"], site["site"].nom


def test_un_champ_supprime_reste_vide_jamais_faux(banc):
    vus = arretes = 0
    for site, _nom, s, verite in (x for x in _scenarios(banc) if x[1] == "champ_supprime"):
        vus += 1
        c = comparer(verite, s["lignes"])
        assert c["ecrites"]["ville"] == 0, site["site"].nom  # rien n'est écrit à la place de la ville
        if s["code"] != 0:  # arrêtée : la liste n'a plus de quoi se suivre ; rien n'est récolté, rien n'est faux
            arretes += 1
            assert s["lignes"] == [] and s["versions"] == ["recette.yaml"], site["site"].nom
            continue
        for champ in ("titre", "prix", "lien"):  # les autres champs sont intacts
            assert c["justes"][champ] == len(verite), (site["site"].nom, champ)
        assert s["reparations"] and any("ville" in n for n in s["reparations"][0]["non_retrouves"]), site["site"].nom
    assert vus == len(banc)
    assert arretes <= 1  # seule la liste dont la ville était la seule autre information s'arrête


def test_la_recette_ancienne_est_gardee_apres_reparation(banc):
    for site, nom, s, _verite in _scenarios(banc):
        if s["reparations"]:
            assert "recette.v1.yaml" in s["versions"] and "recette.yaml" in s["versions"], (site["site"].nom, nom)


def test_champs_retrouves_et_exactitude(banc, capsys):
    touches, retrouves, ecrites, justes, detail = _mesures(banc)
    with capsys.disabled():
        taux = f"{retrouves}/{touches} = {retrouves / touches:.0%}"
        print(f"\nBANC DE PERTURBATIONS : champs retrouvés sans intervention {taux}")
        print(f"  exactitude après réparation : {justes}/{ecrites} = {justes / ecrites:.1%}")
        par: dict = {}
        for _site, nom, s, verite in _scenarios(banc):
            c = comparer(verite, s["lignes"])
            p = par.setdefault(nom, [0, 0, 0, 0])
            p[0] += c["lignes"]
            p[1] += c["attendues"]
            p[2] += sum(c["justes"].values())
            p[3] += sum(c["ecrites"].values())
        for nom, (lignes, attendues, j, e) in par.items():
            print(f"  {nom:26s} lignes {lignes}/{attendues}  valeurs justes {j}/{e}")
        for site, nom, champ, ok in detail:
            if not ok:
                print(f"  NON RETROUVÉ : {site} / {nom} / {champ}")
    assert retrouves / touches >= SEUIL_RETROUVES
    assert justes / ecrites >= SEUIL_EXACTITUDE
