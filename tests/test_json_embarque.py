"""Lecture du JSON déjà fourni par une page (`wisp.json_embarque`) : pur, sans réseau, sans exécuter de JavaScript."""

import time

import pytest

from wisp.json_embarque import ErreurChemin, analyser_chemin, evaluer, lire_bloc, valider_bloc


def page(*scripts: str) -> str:
    return "<html><head><title>t</title></head><body><p>x</p>" + "".join(scripts) + "</body></html>"


# --- les quatre formes ---------------------------------------------------------------------------


def test_ld_json_un_bloc_par_script_et_un_tableau_est_aplati():
    html = page(
        '<script type="application/ld+json">{"@type": "Product", "name": "A"}</script>',
        '<script type="application/ld+json">[{"@type": "Offer"}, {"@type": "Review"}]</script>',
    )
    lecture = lire_bloc(html, "ld+json")
    assert lecture.trouve
    assert lecture.valeur == [{"@type": "Product", "name": "A"}, {"@type": "Offer"}, {"@type": "Review"}]
    assert lecture.ecartes == ()


def test_ld_json_admet_un_saut_de_ligne_dans_une_chaine():
    html = page('<script type="application/ld+json">{"d": "a\nb"}</script>')
    assert lire_bloc(html, "ld+json").valeur == [{"d": "a\nb"}]


def test_next_data():
    html = page('<script id="__NEXT_DATA__" type="application/json">{"props": {"n": 3}}</script>')
    lecture = lire_bloc(html, "next_data")
    assert lecture.valeur == {"props": {"n": 3}}


def test_next_data_ignore_les_autres_scripts_json():
    html = page('<script id="autre" type="application/json">{"a": 1}</script>')
    assert not lire_bloc(html, "next_data").trouve


def test_etat_window():
    html = page('<script>window.__INITIAL_STATE__ = {"liste": [1, 2, 3], "ok": true};</script>')
    assert lire_bloc(html, "etat:__INITIAL_STATE__").valeur == {"liste": [1, 2, 3], "ok": True}


def test_variable_var_let_const():
    for mot in ("var", "let", "const"):
        html = page(f"<script>{mot} data = [1, 2];\nconsole.log(data);</script>")
        assert lire_bloc(html, "variable:data").valeur == [1, 2], mot


def test_variable_n_est_pas_prise_dans_un_autre_nom():
    html = page("<script>var mydata = [1]; var data2 = [2];</script>")
    assert not lire_bloc(html, "variable:data").trouve


def test_bloc_absent():
    lecture = lire_bloc(page("<script>var a = 1;</script>"), "variable:data")
    assert not lecture.trouve
    assert lecture.valeur is None
    assert lecture.ecartes == ()


# --- chaînes contenant des crochets, littéraux JavaScript ----------------------------------------


def test_crochets_et_accolades_dans_les_chaines_ne_comptent_pas():
    html = page(
        '<script>var data = [{"t": "un ] et un } et un \\" guillemet [", "n": 1}, {"t": \'a\\\'b ]\', "n": 2}];'
        " var apres = [9];</script>"
    )
    assert lire_bloc(html, "variable:data").valeur == [
        {"t": 'un ] et un } et un " guillemet [', "n": 1},
        {"t": "a'b ]", "n": 2},
    ]


def test_litteral_javascript_normalise_sans_ambiguite():
    html = page("<script>var data = [{auteur: 'Jean', n: 1, tags: ['a', \"b\"],}, {auteur: 'Zoé', n: 2},];</script>")
    lecture = lire_bloc(html, "variable:data")
    assert lecture.valeur == [{"auteur": "Jean", "n": 1, "tags": ["a", "b"]}, {"auteur": "Zoé", "n": 2}]
    assert lecture.ecartes == ()


def test_chaine_a_apostrophes_contenant_des_guillemets_et_echappements():
    html = page(r"<script>var data = ['dit \"oui\"', 'ligne\nsuite', 'A\x41é'];</script>")
    assert lire_bloc(html, "variable:data").valeur == ['dit "oui"', "ligne\nsuite", "AAé"]


def test_litteral_ambigu_ecarte_avec_motif():
    for source in ("[undefined]", "[NaN]", "[a + b]", "[new Date()]", "[1, /* c */ 2]", "[function () {}]"):
        lecture = lire_bloc(page(f"<script>var data = {source};</script>"), "variable:data")
        assert not lecture.trouve, source
        assert len(lecture.ecartes) == 1, source
        assert "variable:data" in lecture.ecartes[0], source


def test_json_casse_ecarte_avec_motif_et_les_autres_blocs_sont_gardes():
    html = page(
        '<script type="application/ld+json">{"a": </script>',
        '<script type="application/ld+json">{"b": 2}</script>',
    )
    lecture = lire_bloc(html, "ld+json")
    assert lecture.valeur == [{"b": 2}]
    assert len(lecture.ecartes) == 1
    assert "ld+json" in lecture.ecartes[0]


def test_json_casse_seul():
    lecture = lire_bloc(page('<script id="__NEXT_DATA__" type="application/json">{oups</script>'), "next_data")
    assert not lecture.trouve
    assert len(lecture.ecartes) == 1


def test_bloc_jamais_ferme_ecarte():
    lecture = lire_bloc(page("<script>var data = [1, 2, 3"), "variable:data")
    assert not lecture.trouve
    assert len(lecture.ecartes) == 1


def test_apres_une_affectation_non_decodable_la_suivante_est_essayee():
    html = page("<script>var data = [undefined]; var data = [1];</script>")
    lecture = lire_bloc(html, "variable:data")
    assert lecture.valeur == [1]
    assert len(lecture.ecartes) == 1


def test_variable_qui_n_est_pas_un_tableau_ou_un_objet_est_ecartee():
    lecture = lire_bloc(page("<script>var data = 'texte';</script>"), "variable:data")
    assert not lecture.trouve
    assert len(lecture.ecartes) == 1


def test_imbrication_trop_profonde_ecartee():
    html = page("<script>var data = " + "[" * 5000 + "]" * 5000 + ";</script>")
    lecture = lire_bloc(html, "variable:data")
    assert not lecture.trouve
    assert len(lecture.ecartes) == 1


# --- pages hostiles : temps borné ----------------------------------------------------------------


@pytest.mark.budget
def test_page_hostile_de_plusieurs_mo_en_temps_borne():
    taille = 6_000_000
    cas = {
        "scripts_non_fermes": "<script " * (taille // 8),
        "crochets": "<script>var data = " + "[" * taille,
        "guillemets": "<script>var data = [" + '"' * taille,
        "affectations": "<script>" + "var data = [undefined];" * (taille // 24) + "</script>",
        "balises": "<script>" * (taille // 8),
        "apostrophes": "<script>var data = ['" + "\\'" * (taille // 2) + "</script>",
    }
    for nom, corps in cas.items():
        debut = time.perf_counter()
        for bloc in ("ld+json", "next_data", "etat:X", "variable:data"):
            lire_bloc(corps, bloc)
        duree = time.perf_counter() - debut
        assert duree < 5, f"{nom} : {duree:.1f} s"
        print(f"hostile {nom} ({len(corps) // 1_000_000} Mo, 4 blocs) : {duree:.2f} s")


def test_grande_page_legitime_lue_en_entier_sous_le_plafond():
    donnees = ", ".join(f'{{"i": {i}}}' for i in range(100_000))  # environ 1,3 Mo
    html = page(f"<script>var data = [{donnees}];</script>")
    assert len(lire_bloc(html, "variable:data").valeur) == 100_000


def test_au_dela_du_plafond_la_page_n_est_pas_lue_et_le_motif_le_dit():
    html = page("<p>" + "x" * 6_000_000 + "</p>", "<script>var data = [1];</script>")
    lecture = lire_bloc(html, "variable:data")
    assert not lecture.trouve
    assert any("plafond" in m for m in lecture.ecartes)


# --- désignation du bloc ---------------------------------------------------------------------------


@pytest.mark.parametrize("bloc", ["ld+json", "next_data", "etat:__INITIAL_STATE__", "variable:data", "variable:$x"])
def test_blocs_admis(bloc):
    assert valider_bloc(bloc) == bloc


@pytest.mark.parametrize("bloc", ["", "json", "variable:", "variable:1a", "etat:a b", "ld+json:x", "VARIABLE:data"])
def test_blocs_refuses(bloc):
    with pytest.raises(ValueError, match="bloc"):
        valider_bloc(bloc)


# --- chemins ---------------------------------------------------------------------------------------

DONNEES = {
    "text": "Bonjour",
    "author": {"name": "Jean"},
    "tags": ["a", "b"],
    "n": 0,
    "vide": None,
    "@graph": [{"x": 1}, {"x": 2}],
    "liste": [{"k": [1, 2]}, {"k": [3]}],
}


@pytest.mark.parametrize(
    ("chemin", "attendu"),
    [
        ("text", ["Bonjour"]),
        ("author.name", ["Jean"]),
        ("tags[0]", ["a"]),
        ("tags[1]", ["b"]),
        ("tags[2]", []),
        ("tags[*]", ["a", "b"]),
        ("@graph[*].x", [1, 2]),
        ("liste[*].k[*]", [1, 2, 3]),
        ("liste[1].k[0]", [3]),
        ("n", [0]),
        ("vide", []),
        ("absent.x", []),
        ("text.x", []),
        ("tags.x", []),
    ],
)
def test_evaluer(chemin, attendu):
    assert evaluer(DONNEES, chemin) == attendu


def test_evaluer_sur_un_tableau_racine():
    assert evaluer([{"a": 1}, {"a": 2}], "[*].a") == [1, 2]
    assert evaluer([{"a": 1}, {"a": 2}], "[*]") == [{"a": 1}, {"a": 2}]
    assert evaluer([5, 6], "[1]") == [6]


def test_evaluer_ne_rend_pas_un_booleen_pour_un_entier():
    assert evaluer({"a": True}, "a") == [True]


@pytest.mark.parametrize("chemin", ["", ".a", "a.", "a..b", "a[", "a[x]", "a[-1]", "a[]", "a[*", "[*]x", "a b"])
def test_chemins_refuses(chemin):
    with pytest.raises(ErreurChemin):
        analyser_chemin(chemin)


# --- _normaliser : mémoire et taille ----------------------------------------------------------------------


def test_un_bloc_non_json_de_plus_d_un_mo_n_est_pas_normalise_et_le_motif_le_dit():
    html = page("<script>window.X = [" + "1," * 600_000 + "x];</script>")
    lecture = lire_bloc(html, "etat:X")
    assert not lecture.trouve
    assert any("bloc trop gros pour un littéral JavaScript" in m for m in lecture.ecartes)


def test_la_normalisation_ne_garde_pas_tous_les_jetons_en_memoire():
    import tracemalloc

    html = page("<script>window.X = [" + "1," * 400_000 + "x];</script>")  # environ 0,8 Mo, sous le plafond
    tracemalloc.start()
    try:
        lecture = lire_bloc(html, "etat:X")
        _, pic = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert any("identifiant JavaScript" in m for m in lecture.ecartes)
    assert pic < 25_000_000, f"pic {pic / 1e6:.0f} Mo"


# --- lire_reponse : mémoire ------------------------------------------------------------------------------


def test_lire_reponse_ne_garde_pas_les_gros_corps():
    import gc
    import tracemalloc

    from wisp.json_embarque import MEMOIRE_REPONSE_MAX, lire_reponse

    tracemalloc.start()
    try:
        for _ in range(3):
            corps = (
                "[" + ",".join(["{}"] * (MEMOIRE_REPONSE_MAX // 2)) + "]"
            )  # plusieurs fois la limite de mémorisation
            assert lire_reponse(corps).trouve
            del corps
        gc.collect()
        tenu, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert tenu < 5_000_000, f"encore tenu : {tenu / 1e6:.0f} Mo"


def test_lire_reponse_decode_une_fois_un_petit_corps():
    from wisp.json_embarque import lire_reponse

    corps = '{"a": [1, 2, 3]}'
    assert lire_reponse(corps) is lire_reponse(corps)
