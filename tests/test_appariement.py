"""Appariement des entités sans clé commune : règles, score, seuil, avance, blocage, doutes."""

from __future__ import annotations

import pytest

from wisp.appariement import AppariementInvalide, Regle, apparier, lire_config


# ── score et comparaison des champs ─────────────────────────────────────────────────────────────
def test_une_paire_identique_est_retrouvee_avec_ses_champs():
    gauche = {"a-1": {"adresse": "12 rue de la Paix", "surface": 45, "pieces": 2}}
    droite = {"b-1": {"adresse": "12 rue de la Paix", "surface": 45, "pieces": 2}}
    regles = [
        Regle("adresse", "adresse", poids=2.0, obligatoire=True),
        Regle("surface", "nombre", poids=1.0, tolerance=0.5),
        Regle("pieces", "nombre", poids=0.5),
    ]
    res = apparier(gauche, droite, regles, seuil=0.7)
    assert len(res.paires) == 1
    p = res.paires[0]
    assert (p.gauche, p.droite) == ("a-1", "b-1")
    assert p.score == pytest.approx(1.0)
    assert p.identiques == ("adresse", "surface", "pieces")
    assert p.differents == ()
    assert res.doutes == ()
    assert res.gauche_sans_paire == ()
    assert res.droite_sans_paire == ()
    assert res.compares == 1


def test_la_casse_les_accents_et_les_espaces_ne_changent_pas_le_texte():
    gauche = {"a": {"ville": "Saint-Étienne  du  Rouvray"}}
    droite = {"b": {"ville": "  saint-etienne du rouvray "}}
    regles = [Regle("ville", "texte")]
    res = apparier(gauche, droite, regles, seuil=1.0)
    assert len(res.paires) == 1
    assert res.paires[0].score == pytest.approx(1.0)


def test_l_adresse_est_un_jaccard_de_ses_jetons():
    gauche = {"a": {"adresse": "12 rue de la Paix 75002"}}
    droite = {"b": {"adresse": "12, RUE DE LA PAIX"}}
    regles = [Regle("adresse", "adresse")]
    # 5 jetons communs sur 6 (union) = 5/6 ; la ponctuation et la casse sont ignorées
    res = apparier(gauche, droite, regles, seuil=0.7)
    assert len(res.paires) == 1
    p = res.paires[0]
    assert p.score == pytest.approx(5 / 6)
    assert p.identiques == ()
    assert p.differents == ("adresse",)
    assert apparier(gauche, droite, regles, seuil=0.9).paires == ()


def test_le_nombre_se_compare_avec_la_tolerance_declaree():
    regles = [Regle("surface", "nombre", tolerance=1.0)]
    assert len(apparier({"a": {"surface": 45}}, {"b": {"surface": 46}}, regles, seuil=1.0).paires) == 1
    assert apparier({"a": {"surface": 45}}, {"b": {"surface": 46.5}}, regles, seuil=1.0).paires == ()
    # un texte numérique se lit comme un nombre (virgule ou point)
    assert len(apparier({"a": {"surface": "45,5"}}, {"b": {"surface": 45.5}}, regles, seuil=1.0).paires) == 1
    # booléen : jamais un nombre
    with pytest.raises(AppariementInvalide):
        apparier({"a": {"surface": True}}, {"b": {"surface": 1}}, regles, seuil=0.5)


def test_le_score_est_la_moyenne_ponderee_des_champs_compares():
    regles = [Regle("adresse", "adresse", poids=3.0), Regle("surface", "nombre", poids=1.0)]
    gauche: dict[str, dict[str, object]] = {"a": {"adresse": "12 rue de la Paix 75002"}}
    droite = {"b": {"adresse": "12 rue de la Paix", "surface": 45}}
    # adresse 5/6 (poids 3) et surface absente à gauche : seule l'adresse compte -> 5/6
    res = apparier(gauche, droite, regles, seuil=0.5)
    assert res.paires[0].score == pytest.approx(5 / 6)
    # surface présente des deux côtés : (5/6 × 3 + 0 × 1) / 4 = 0,625
    gauche["a"]["surface"] = 45
    droite["b"]["surface"] = 60
    res = apparier(gauche, droite, regles, seuil=0.5)
    assert res.paires[0].score == pytest.approx(0.625)
    assert res.paires[0].differents == ("adresse", "surface")


# ── champ vide ─────────────────────────────────────────────────────────────────────────────────
def test_un_champ_vide_n_est_jamais_une_concordance_et_ne_pese_pas():
    regles = [Regle("ville", "texte"), Regle("surface", "nombre")]
    gauche = {"a": {"ville": "Paris", "surface": ""}}
    droite = {"b": {"ville": "Paris", "surface": ""}}
    res = apparier(gauche, droite, regles, seuil=1.0)
    assert len(res.paires) == 1
    assert res.paires[0].score == pytest.approx(1.0)
    assert res.paires[0].identiques == ("ville",)  # surface vide : ni identique ni différente


def test_un_champ_obligatoire_vide_ecarte_la_paire_sans_doute():
    regles = [Regle("adresse", "adresse", obligatoire=True), Regle("ville", "texte")]
    gauche = {"a": {"adresse": None, "ville": "Paris"}}
    droite = {"b": {"adresse": "12 rue de la Paix", "ville": "Paris"}}
    res = apparier(gauche, droite, regles, seuil=0.1)
    assert res.paires == ()
    assert res.doutes == ()
    assert res.gauche_sans_paire == ("a",)
    assert res.droite_sans_paire == ("b",)
    assert res.compares == 1


def test_sans_aucun_champ_comparable_la_paire_est_ecartee():
    regles = [Regle("surface", "nombre")]
    res = apparier({"a": {"prix": 100}}, {"b": {"prix": 100}}, regles, seuil=0.1)
    assert res.paires == ()
    assert res.gauche_sans_paire == ("a",)
    assert res.droite_sans_paire == ("b",)


# ── seuil, avance, égalité ─────────────────────────────────────────────────────────────────────
def test_sous_le_seuil_rien_n_est_apparie_ni_un_doute():
    regles = [Regle("ville", "texte")]
    res = apparier({"a": {"ville": "Paris"}}, {"b": {"ville": "Lyon"}}, regles, seuil=0.5)
    assert res.paires == ()
    assert res.doutes == ()
    assert res.gauche_sans_paire == ("a",)
    assert res.droite_sans_paire == ("b",)


def test_une_egalite_de_score_fait_un_doute_jamais_un_choix_au_hasard():
    regles = [Regle("ville", "texte")]
    gauche = {"g1": {"ville": "Paris"}, "g2": {"ville": "Paris"}}
    droite = {"d1": {"ville": "Paris"}}
    res = apparier(gauche, droite, regles, seuil=0.5, avance=0.1)
    assert res.paires == ()
    assert len(res.doutes) == 1
    doute = res.doutes[0]
    assert doute.gauche == "g1"
    assert "à égalité" in doute.raison and "g2" in doute.raison
    # les trois entités restent sans paire : jamais appariées par défaut plus bas
    assert res.gauche_sans_paire == ("g1", "g2")
    assert res.droite_sans_paire == ("d1",)


def test_une_avance_insuffisante_fait_un_doute_et_nomme_le_rival():
    regles = [Regle("ville", "texte"), Regle("surface", "nombre")]
    # g1 : ville Paris (poids 1) ; d1 : Paris + surface 45 -> 1,0 ; d2 : Paris + surface 60 -> 0,5.
    # avance 0,5 : une avance juste égale suffit (d2 est à 0,5) -> apparié ; avance 0,6 : d2 est trop proche -> doute.
    gauche = {"g1": {"ville": "Paris", "surface": 45}}
    droite = {"d1": {"ville": "Paris", "surface": 45}, "d2": {"ville": "Paris", "surface": 60}}
    res = apparier(gauche, droite, regles, seuil=0.4, avance=0.5)
    assert [p.droite for p in res.paires] == ["d1"]
    assert res.doutes == ()
    res = apparier(gauche, droite, regles, seuil=0.4, avance=0.6)
    assert res.paires == ()
    assert len(res.doutes) == 1
    assert "avance insuffisante" in res.doutes[0].raison
    assert "d2" in res.doutes[0].raison
    assert res.droite_sans_paire == ("d1", "d2")


def test_une_entite_n_est_appariee_qu_une_fois():
    regles = [Regle("ville", "texte")]
    gauche = {"g1": {"ville": "Paris"}, "g2": {"ville": "Lyon"}}
    droite = {"d1": {"ville": "Paris"}, "d2": {"ville": "Paris"}}
    res = apparier(gauche, droite, regles, seuil=0.5, avance=0.0)
    # g1 ne peut pas prendre d1 et d2 : d2 reste sans paire ; l'égalité d1/d2 fait un doute
    assert res.paires == ()
    assert len(res.doutes) == 1
    res = apparier(gauche, {"d1": {"ville": "Paris"}}, regles, seuil=0.5)
    assert [(p.gauche, p.droite) for p in res.paires] == [("g1", "d1")]
    assert res.gauche_sans_paire == ("g2",)


def test_l_ordre_de_l_entree_ne_change_pas_le_resultat():
    regles = [Regle("ville", "texte"), Regle("surface", "nombre")]
    gauche = {"g1": {"ville": "Paris", "surface": 45}, "g2": {"ville": "Lyon", "surface": 60}}
    droite = {"d1": {"ville": "Paris", "surface": 45}, "d2": {"ville": "Lyon", "surface": 60}}
    a = apparier(gauche, droite, regles, seuil=1.0)
    b = apparier(dict(reversed(list(gauche.items()))), dict(reversed(list(droite.items()))), regles, seuil=1.0)
    assert a == b
    assert [(p.gauche, p.droite) for p in a.paires] == [("g1", "d1"), ("g2", "d2")]


# ── blocage ────────────────────────────────────────────────────────────────────────────────────
def test_le_blocage_borne_les_comparaisons_et_epargne_des_paires_evaluees():
    regles = [Regle("ville", "texte"), Regle("surface", "nombre")]
    gauche = {f"g{i}": {"code_postal": "69001" if i < 6 else "69002", "ville": "Lyon", "surface": i} for i in range(12)}
    droite = {f"d{i}": {"code_postal": 69001 if i < 6 else 69002, "ville": "Lyon", "surface": i} for i in range(12)}
    sans = apparier(gauche, droite, regles, seuil=0.9)
    avec = apparier(gauche, droite, regles, seuil=0.9, blocage="code_postal")
    assert sans.compares == 144
    assert avec.compares == 72  # 2 blocs de 6 × 6
    attendues = sorted((f"g{i}", f"d{i}") for i in range(12))
    assert sorted((p.gauche, p.droite) for p in avec.paires) == attendues
    assert sorted((p.gauche, p.droite) for p in sans.paires) == attendues
    # un nombre et son texte sont le même bloc
    assert (
        apparier(
            {"g": {"code_postal": 75002, "ville": "Paris"}},
            {"d": {"code_postal": "75002", "ville": "Paris"}},
            regles,
            seuil=0.5,
            blocage="code_postal",
        ).compares
        == 1
    )


def test_une_ligne_sans_valeur_de_blocage_n_est_jamais_appariee():
    regles = [Regle("ville", "texte")]
    gauche = {"g1": {"ville": "Paris", "code_postal": ""}, "g2": {"ville": "Paris", "code_postal": "75001"}}
    droite = {"d1": {"ville": "Paris", "code_postal": "75001"}, "d2": {"ville": "Paris", "code_postal": None}}
    res = apparier(gauche, droite, regles, seuil=0.5, blocage="code_postal")
    assert res.compares == 1
    assert [(p.gauche, p.droite) for p in res.paires] == [("g2", "d1")]
    assert res.gauche_sans_paire == ("g1",)
    assert res.droite_sans_paire == ("d2",)


# ── refus explicites ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("champ", "genre", "poids", "tolerance"),
    [
        ("", "texte", 1.0, 0.0),
        ("x", "inconnu", 1.0, 0.0),
        ("x", "texte", 0.0, 0.0),
        ("x", "texte", -1.0, 0.0),
        ("x", "texte", float("nan"), 0.0),
        ("x", "texte", True, 0.0),
        ("x", "nombre", 1.0, -0.1),
    ],
)
def test_une_regle_absurde_est_refusee(champ, genre, poids, tolerance):
    with pytest.raises(AppariementInvalide):
        Regle(champ, genre, poids, tolerance)


def test_un_champ_compare_deux_fois_est_refuse():
    regles = [Regle("ville", "texte"), Regle("ville", "adresse")]
    with pytest.raises(AppariementInvalide, match="ville"):
        apparier({}, {}, regles, seuil=0.5)


def test_les_parametres_absurdes_sont_refuses_et_dits():
    regles = [Regle("ville", "texte")]
    for seuil in (0, -0.1, 1.1, float("nan")):
        with pytest.raises(AppariementInvalide):
            apparier({}, {}, regles, seuil=seuil)
    with pytest.raises(AppariementInvalide):
        apparier({}, {}, regles, seuil=0.5, avance=-0.1)
    with pytest.raises(AppariementInvalide):
        apparier({}, {}, regles, seuil=0.5, blocage="  ")
    with pytest.raises(AppariementInvalide):
        apparier({}, {}, [], seuil=0.5)


def test_une_valeur_non_numerique_est_refusee_et_le_message_dit_ou():
    regles = [Regle("surface", "nombre", tolerance=1.0)]
    with pytest.raises(AppariementInvalide, match="NC"):
        apparier({"g1": {"surface": "NC"}}, {"d1": {"surface": 45}}, regles, seuil=0.5)


# ── lecture du YAML de l'opérateur (partagée par les deux outils) ────────────────────────────────
def test_lire_config_lit_le_yaml_et_ses_defauts(tmp_path):
    chemin = tmp_path / "regles.yaml"
    chemin.write_text(
        "seuil: 0.75\nblocage: ' code_postal '\nregles:\n  - champ: surface\n    genre: nombre\n    tolerance: 1\n",
        encoding="utf-8",
    )
    config = lire_config(chemin)
    assert config.seuil == 0.75
    assert config.avance == 0.0
    assert config.blocage == "code_postal"
    assert config.regles == (Regle("surface", "nombre", poids=1.0, tolerance=1.0),)


def test_lire_config_refuse_un_nombre_mal_type_avec_son_lieu(tmp_path):
    chemin = tmp_path / "regles.yaml"
    chemin.write_text("seuil: true\nregles:\n  - champ: surface\n", encoding="utf-8")
    with pytest.raises(AppariementInvalide, match="seuil : un nombre attendu"):
        lire_config(chemin)
    chemin.write_text("seuil: 0.75\nregles:\n  - champ: surface\n    poids: '1'\n", encoding="utf-8")
    with pytest.raises(AppariementInvalide, match="poids : un nombre attendu"):
        lire_config(chemin)


def test_lire_config_absent_est_refuse_et_dit(tmp_path):
    with pytest.raises(AppariementInvalide, match="illisible"):
        lire_config(tmp_path / "absent.yaml")
