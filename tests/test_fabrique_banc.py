"""Étape 3, partie 2 : la recette fabriquée donne la même sortie que la recette écrite à la main.

Pour chaque site factice des méthodes M1, M2, M4, M5 et M6 : profil, plan, essai (étape 2), recette fabriquée, puis les
DEUX recettes (fabriquée, de référence) sont récoltées par le vrai moteur sur le même site, et leurs lignes comparées
valeur par valeur. Aucun réseau hors de la machine."""

from __future__ import annotations

import socket

import pytest
from banc_methodes import CHAMPS, Reseau, Serveur
from banc_recettes import cas_fabriques, recette_de_reference, recolter

from wisp.fabrique import FABRIQUEES, Infabricable, fabriquer
from wisp.parcours import Reponse
from wisp.plan import Methode, dresser_plan, essayer
from wisp.profil import profiler
from wisp.qualite import SpecChamp
from wisp.recettes import lire_texte
from wisp.robots_lecteur import LecteurRobots

NOMS_CHAMPS = tuple(c.nom for c in CHAMPS)


def jouer(fabrique, dossier, champs=CHAMPS):
    with Serveur(fabrique) as serveur:
        cas = serveur.cas
        reseau = Reseau(serveur)
        try:
            noms = tuple(c.nom for c in champs)
            profil = profiler(
                f"{serveur.racine}{cas.depart}",
                reseau.http,
                reseau.rendu if cas.avec_navigateur else None,
                observateur=reseau.observateur() if cas.avec_navigateur else None,
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
                champs=noms,
            )
            plan = dresser_plan(profil, noms)
            essai = essayer(plan, list(champs), reseau.acces())
            etape = next(e for e in plan if e.methode == essai.retenue)
            fabrication = fabriquer(
                etape,
                list(champs),
                adresse=f"{serveur.racine}{cas.depart}",
                nom="fabriquee",
                collection="annonces",
                autorisation="banc local",
                lire=reseau.http,
                rendu=reseau.rendu if cas.avec_navigateur else None,
            )
            fabriquee = dossier / "fabriquee.yaml"
            fabriquee.write_text(fabrication.texte, encoding="utf-8")
            reference = dossier / "reference.yaml"
            reference.write_text(recette_de_reference(cas, serveur.racine), encoding="utf-8")
            return {
                "cas": cas,
                "essai": essai,
                "fabrication": fabrication,
                "fabriquee": recolter(fabriquee, dossier / "sortie-fabriquee"),
                "reference": recolter(reference, dossier / "sortie-reference"),
            }
        finally:
            reseau.fermer()


@pytest.fixture(scope="module")
def banc(tmp_path_factory):
    connecter = socket.socket.connect

    def seulement_local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = seulement_local
    try:
        resultats = {}
        for fabrique in cas_fabriques():
            dossier = tmp_path_factory.mktemp("banc")
            resultat = jouer(fabrique, dossier)
            resultats[resultat["cas"].nom] = resultat
        return resultats
    finally:
        socket.socket.connect = connecter


def test_le_banc_couvre_m1_m2_m4_m5_m6_m9(banc):
    assert {r["cas"].attendue for r in banc.values()} == {"M1", "M2", "M4", "M5", "M6", "M9"}
    assert len(banc) == 13


def test_la_recette_fabriquee_a_la_sortie_de_la_recette_humaine(banc, capsys):
    identiques = 0
    ecarts = []
    for nom, r in banc.items():
        if r["fabriquee"] == r["reference"] and r["fabriquee"]:
            identiques += 1
        else:
            ecarts.append(
                f"{nom} : fabriquée {r['fabriquee'][:2]}… ({len(r['fabriquee'])} lignes) "
                f"≠ référence {r['reference'][:2]}… ({len(r['reference'])} lignes)"
            )
    with capsys.disabled():
        print(
            f"\nBANC DE LA RECETTE FABRIQUÉE : sortie identique à la recette écrite à la main {identiques}/{len(banc)}"
        )
        for nom, r in banc.items():
            lues = r["fabrication"].pages_lues
            print(f"  {nom:30s} {r['cas'].attendue}  {len(r['fabriquee']):3d} lignes  {lues} pages lues pour écrire")
    assert not ecarts, "\n".join(ecarts)


def test_chaque_methode_retenue_est_la_methode_attendue(banc):
    for nom, r in banc.items():
        assert r["essai"].retenue == r["cas"].attendue, nom
        assert r["fabrication"].methode == r["cas"].attendue, nom


def test_la_recette_est_au_format_de_recette_et_relisible(banc):
    for nom, r in banc.items():
        texte = r["fabrication"].texte
        assert texte.startswith("# Recette fabriquée par Wisp"), nom
        recette = lire_texte(texte, nom)
        assert recette.nom == "fabriquee" and recette.autorisation == "banc local", nom
        assert set(recette.pages) and "annonces" in texte, nom


def test_la_completude_de_la_recette_passe_le_seuil(banc):
    for nom, r in banc.items():
        assert r["fabrication"].completude >= 0.9, nom
        assert set(r["fabrication"].par_champ) == set(NOMS_CHAMPS), nom


def test_m8_est_fabriquee_avec_le_navigateur_a_identite():
    """D-137 : M7 et M8 sont fabriquées ; M8 lit par le Chrome à identité, la recette est celle d'un navigateur."""
    from banc_methodes import page_cartes

    from wisp.plan import Etape

    assert Methode.M8 in FABRIQUEES
    page = page_cartes(range(1, 13))
    fabrication = fabriquer(
        Etape(1, Methode.M8, "défi", adresse="http://127.0.0.1:1/"),
        list(CHAMPS),
        adresse="http://127.0.0.1:1/",
        nom="x",
        collection="annonces",
        autorisation="banc local",
        lire=lambda _: None,  # type: ignore[arg-type, return-value]
        rendu_identite=lambda adresse: Reponse(200, adresse, page, 1.0),
    )
    assert fabrication.methode is Methode.M8
    assert lire_texte(fabrication.texte, "x").moteur == "navigateur"
    assert fabrication.completude >= 0.9


def test_m8_sans_navigateur_a_identite_dit_l_option():
    from wisp.plan import Etape

    with pytest.raises(Infabricable, match="--identite"):
        fabriquer(
            Etape(1, Methode.M8, "défi", adresse="http://127.0.0.1:1/"),
            list(CHAMPS),
            adresse="http://127.0.0.1:1/",
            nom="x",
            collection="annonces",
            autorisation="banc local",
            lire=lambda _: None,  # type: ignore[arg-type, return-value]
        )


def test_resoudre_defis_faux_s_ecrit_dans_la_recette():
    from banc_methodes import page_cartes

    from wisp.plan import Etape

    page = page_cartes(range(1, 13))
    fabrication = fabriquer(
        Etape(1, Methode.M6, "x", adresse="http://127.0.0.1:1/"),
        list(CHAMPS),
        adresse="http://127.0.0.1:1/",
        nom="x",
        collection="annonces",
        autorisation="banc local",
        lire=lambda adresse: Reponse(200, adresse, page, 1.0),
        resoudre_defis=False,
    )
    assert lire_texte(fabrication.texte, "x").resoudre_defis is False


def test_un_champ_introuvable_n_est_jamais_invente(tmp_path):
    """Un champ facultatif sans source dans le site n'est pas écrit dans la recette, et l'avertissement le dit."""
    champs = [*CHAMPS, SpecChamp("orientation", "texte", False)]
    fabrique = next(f for f in cas_fabriques() if f("http://127.0.0.1:1").nom == "html_ssr_1p")
    r = jouer(fabrique, tmp_path, champs)
    recette = lire_texte(r["fabrication"].texte, "x")
    assert all("orientation" not in e.champs for p in recette.pages.values() for e in p.enregistrements)
    assert "# Repérage : « orientation » non lu" in r["fabrication"].texte  # dit en commentaire, pas écrit comme champ
    assert any("orientation" in a for a in r["fabrication"].avertissements)
    assert all("orientation" not in ligne for ligne in r["fabriquee"])


def test_la_pagination_d_une_api_sans_signe_n_est_pas_devinee(banc):
    r = banc["api_meme_hote_tableau"]
    assert "suivre" not in r["fabrication"].texte
    assert any("aucun signe de suite" in a for a in r["fabrication"].avertissements)


def test_les_pages_suivantes_d_une_liste_html_sont_suivies(banc):
    r = banc["html_ssr_3p"]
    assert "rel~=" in r["fabrication"].texte or "next" in r["fabrication"].texte
    assert len(r["fabriquee"]) == 18  # 3 pages de 6 annonces : toutes lues, pas seulement la première


def test_un_sitemap_est_le_depart_d_une_recette_de_fiches(banc):
    texte = banc["sitemap_urlset"]["fabrication"].texte
    assert "sitemap:" in texte and "type: fiche" in texte


def test_m7_sans_navigateur_est_dit_et_rien_n_est_ecrit():
    from wisp.plan import Etape

    assert Methode.M7 in FABRIQUEES
    with pytest.raises(Infabricable, match="navigateur"):
        fabriquer(
            Etape(1, Methode.M7, "x", adresse="http://127.0.0.1:1/"),
            list(CHAMPS),
            adresse="http://127.0.0.1:1/",
            nom="x",
            collection="annonces",
            autorisation="banc local",
            lire=lambda _: None,  # type: ignore[arg-type, return-value]
        )


def test_m9_ecrit_deux_niveaux_la_liste_donne_les_liens_et_la_page_suivante(banc):
    r = banc["liste_fiches_paginee"]
    recette = lire_texte(r["fabrication"].texte, "x")
    assert set(recette.pages) == {"liste", "fiche"}
    liste = recette.pages["liste"]
    assert {s.vers for s in liste.suivre} == {"fiche", "liste"}
    assert len(r["fabriquee"]) == 10  # les deux pages de liste : les 10 fiches, pas seulement celles de la première


def test_m9_chaque_champ_est_pris_la_ou_il_est_le_plus_sur(banc):
    """La ville n'est que dans la liste, le prix que dans la fiche : les deux sont rassemblés par le lien."""
    r = banc["liste_fiches_paginee"]
    recette = lire_texte(r["fabrication"].texte, "x")
    liste, fiche = recette.pages["liste"].enregistrements[0], recette.pages["fiche"].enregistrements[0]
    assert "ville" in liste.champs and "prix" not in liste.champs
    assert "prix" in fiche.champs and "ville" not in fiche.champs
    assert liste.fusion and fiche.fusion and liste.cle == fiche.cle == ["lien"]
    assert "[lu dans la liste]" in r["fabrication"].texte and "[lu dans la fiche]" in r["fabrication"].texte
    assert all(ligne["ville"] and ligne["prix"] for ligne in r["fabriquee"])


def test_m9_quand_la_fiche_a_tout_la_liste_ne_porte_que_les_liens(banc):
    texte = banc["liste_vers_fiches_8"]["fabrication"].texte
    recette = lire_texte(texte, "x")
    assert not recette.pages["liste"].enregistrements and recette.pages["fiche"].enregistrements[0].fusion is False
