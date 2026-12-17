"""Une liste lue dans le JSON embarqué de sa page, et des fiches qui portent ce que la liste n'a pas : la règle `suivre`
qui lit l'adresse des fiches dans le bloc de la page (`json` + `bloc`), l'objet de la fiche trouvé parmi des leurres, la
clé qui rassemble la liste et la fiche, l'essai et la recette à deux types. Valeurs inventées, aucun réseau."""

from __future__ import annotations

import json

import pytest

from wisp import qualite
from wisp.fabrique import fabriquer
from wisp.parcours import RefusParcours, Reponse, type_de_page
from wisp.plan import Acces, Etape, FicheLue, Methode, essayer, objet_des_fiches
from wisp.qualite import SpecChamp
from wisp.recettes import RecetteInvalide, extraire, lire_texte

BASE = "https://exemple.test"
LISTE = f"{BASE}/recherche?text=mini"
TITRE = SpecChamp("titre", "texte", True)
PRIX = SpecChamp("prix", "nombre", True)
DESCRIPTION = SpecChamp("description", "texte", True)
LIEN = SpecChamp("lien", "lien", True)
CHAMPS = [TITRE, PRIX, DESCRIPTION, LIEN]


def _annonce(i: int, corps: bool = True, url: str | None = None) -> dict:
    return {
        "list_id": 500 + i,
        "subject": f"Mini PC {i}",
        "body": f"Description complète de l'annonce {i}." if corps else "",
        "price": [100 + i],
        "url": url if url is not None else f"{BASE}/annonce/{500 + i}",
    }


def _html(valeur: dict) -> str:
    return f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(valeur)}</script></head></html>'


def _bloc_liste(nb: int = 6, corps: bool = False) -> dict:
    return {"props": {"pageProps": {"searchData": {"ads": [_annonce(i, corps) for i in range(nb)]}}}}


def _bloc_fiche(i: int, *, avec_url: bool = True) -> dict:
    annonce = _annonce(i)
    if not avec_url:
        del annonce["url"]
    return {
        "props": {
            "pageProps": {
                "similar": [{k: v for k, v in _annonce(i + 50).items() if k != "body"}],
                "vues_recemment": [_annonce(i + 60)],
                "seo": {"title": "Mini PC", "description": "Toutes les annonces de mini PC de la région."},
                "ad": annonce,
            }
        }
    }


# ── la règle `suivre` : l'adresse lue dans le bloc d'une page HTML ─────────────────────────────────────────────


RECETTE = """recette: 1
nom: essai
hotes: [localhost]
depart: [{url: 'http://localhost/recherche', type: liste}]
pages:
  liste:
    url: '^/recherche'
    enregistrements:
      - {collection: annonces, cle: lien, fusion: true, json: {bloc: next_data, elements: "props.pageProps.ads[*]"},
         champs: {lien: {json: url, lien: true}, titre: {json: subject}}}
    suivre:
      - SUIVRE
  fiche:
    url: '^/annonce/\\d+$'
    enregistrements:
      - {collection: annonces, cle: lien, fusion: true, json: {bloc: next_data, elements: props.pageProps.ad},
         champs: {lien: {json: url, lien: true}, description: {json: body}}}
"""
REGLE = '{json: "props.pageProps.ads[*].url", bloc: next_data, vers: fiche}'


def _recette(regle: str = REGLE):
    return lire_texte(RECETTE.replace("SUIVRE", regle))


def test_json_avec_bloc_est_accepte_sur_une_page_html():
    regle = _recette().pages["liste"].suivre[0]
    assert regle.chemin_json == "props.pageProps.ads[*].url" and regle.bloc == "next_data"


def test_json_sans_bloc_reste_refuse_sur_une_page_html():
    with pytest.raises(RecetteInvalide, match="bloc"):
        _recette('{json: "props.pageProps.ads[*].url", vers: fiche}')


def test_bloc_est_refuse_sur_un_type_reponse_json():
    texte = """recette: 1
nom: essai
hotes: [localhost]
depart: [{url: 'http://localhost/api', type: api}]
pages:
  api:
    url: '^/api'
    reponse: json
    enregistrements:
      - {collection: a, cle: id, json: {bloc: reponse, elements: "ads[*]"}, champs: {id: {json: id}}}
    suivre:
      - {json: "ads[*].url", bloc: next_data, vers: api}
"""
    with pytest.raises(RecetteInvalide, match="bloc"):
        lire_texte(texte)


@pytest.mark.parametrize(
    "regle",
    [
        "{liens: 'a.annonce', bloc: next_data, vers: fiche}",  # bloc ne sert qu'à json
        '{json: "props.pageProps.ads[*].url", bloc: reponse, vers: fiche}',  # le corps d\'une réponse, pas un bloc
        '{json: "props.pageProps.ads[*].url", bloc: "n\'importe quoi", vers: fiche}',
    ],
)
def test_un_bloc_mal_place_ou_mal_nomme_est_refuse(regle):
    with pytest.raises(RecetteInvalide):
        _recette(regle)


def _liens(valeur: dict, adresse: str = "http://localhost/recherche"):
    return extraire(_recette(), _html(valeur), adresse, "liste")


def test_les_liens_du_bloc_relatifs_absolus_hors_site_nuls_et_non_textes():
    annonces = [
        {"url": "http://localhost/annonce/1", "subject": "a"},
        {"url": "/annonce/2#photos", "subject": "b"},  # relative, le fragment retiré
        {"url": "https://ailleurs.test/annonce/3", "subject": "c"},  # un autre hôte : compté, jamais suivi
        {"url": None, "subject": "d"},  # nul : rien à suivre, sans alerte
        {"url": "", "subject": "e"},
        {"url": 42, "subject": "f"},  # pas un texte : une alerte
        {"url": "/annonce/2", "subject": "g"},  # doublon
        {"url": "javascript:alert(1)", "subject": "h"},  # ni http ni https
    ]
    resultat = _liens({"props": {"pageProps": {"ads": annonces}}})
    assert [lien.adresse for lien in resultat.liens] == ["http://localhost/annonce/1", "http://localhost/annonce/2"]
    assert all(lien.type == "fiche" for lien in resultat.liens)
    assert resultat.hors_site == 1
    assert any("pas un texte" in a for a in resultat.alertes)
    assert not any("nul" in a for a in resultat.alertes)


def test_une_page_sans_le_bloc_n_a_pas_de_lien():
    resultat = extraire(_recette(), "<html><body>rien</body></html>", "http://localhost/recherche", "liste")
    assert resultat.liens == []


def test_la_liste_et_la_fiche_ont_la_meme_cle():
    liste = _liens({"props": {"pageProps": {"ads": [{"url": "/annonce/7", "subject": "Mini PC"}]}}})
    fiche = extraire(
        _recette(),
        _html({"props": {"pageProps": {"ad": {"url": "http://localhost/annonce/7", "body": "Tout neuf."}}}}),
        "http://localhost/annonce/7",
        "fiche",
    )
    (de_la_liste,) = liste.enregistrements
    (de_la_fiche,) = fiche.enregistrements
    assert de_la_liste.cle == de_la_fiche.cle == ("http://localhost/annonce/7",)
    assert de_la_liste.fusion and de_la_fiche.fusion
    assert de_la_fiche.donnees["description"] == "Tout neuf."


# ── l'objet de la fiche, parmi des leurres ─────────────────────────────────────────────────────────────────────


def _fiche(i: int, bloc: dict, adresse: str | None = None) -> FicheLue:
    lien = f"{BASE}/annonce/{500 + i}"
    return FicheLue(lien, adresse or lien, bloc, _annonce(i, corps=False))


def test_l_objet_qui_redit_le_lien_gagne_sur_les_leurres():
    trouve = objet_des_fiches([_fiche(i, _bloc_fiche(i)) for i in range(3)], [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.pageProps.ad"
    assert trouve.champs == {"description": ("body", False)}
    assert trouve.lien == "url"


def test_sans_lien_dans_l_objet_l_adresse_de_la_fiche_sert_de_cle():
    trouve = objet_des_fiches([_fiche(i, _bloc_fiche(i, avec_url=False)) for i in range(3)], [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.pageProps.ad"  # le `list_id` de l'annonce : c'est elle
    assert trouve.lien is None


def test_une_fiche_redirigee_sans_lien_dans_son_json_ne_se_rassemble_pas():
    fiches = [_fiche(i, _bloc_fiche(i, avec_url=False), adresse=f"{BASE}/a/{i}-mini-pc") for i in range(3)]
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert isinstance(trouve, str) and "rassembl" in trouve


def test_deux_objets_sans_lien_ni_identifiant_ne_sont_pas_departages():
    bloc = {"props": {"a": {"body": "Un texte."}, "b": {"description": "Un autre texte."}}}
    trouve = objet_des_fiches([_fiche(0, bloc)], [DESCRIPTION])
    assert isinstance(trouve, str) and "deux" in trouve


def test_deux_evenements_sans_identite_ne_sont_pas_departages():
    # Eventbrite (pages gardées le 17/12/2026) : la fiche d'une page de ville (`/d/france--paris/events/`) porte des
    # buckets d'événements. Deux événements d'un même bucket portent la date et le lieu à des valeurs différentes,
    # même profondeur, même longueur ; aucun ne redit le lien de la fiche ni un identifiant de l'élément de la liste
    # (`pk`) : rien n'est deviné (le premier n'est pas « celui de la fiche »).
    date, lieu = SpecChamp("date", "texte", True), SpecChamp("lieu", "texte", True)
    fiches = []
    for i in range(3):
        bloc = {
            "buckets": [
                {
                    "name": f"Après 20 h {i}",
                    "events": [
                        {
                            "id": f"1{i}",
                            "start_date": f"2026-12-1{i + 7}",
                            "primary_venue_id": "297424707",
                            "primary_venue": {"name": f"Reflet Médicis {i}"},
                        },
                        {
                            "id": f"2{i}",
                            "start_date": f"2026-12-2{i}",
                            "primary_venue_id": "295624942",
                            "primary_venue": {"name": f"Chez Prince Saint-Germain {i}"},
                        },
                    ],
                }
            ]
        }
        fiches.append(_fiche(i, bloc, adresse=f"{BASE}/d/france--paris/events/"))
    trouve = objet_des_fiches(fiches, [date, lieu])
    assert isinstance(trouve, str) and "à égalité" in trouve
    assert "buckets[0].events[0]" in trouve and "buckets[0].events[1]" in trouve


def test_la_meme_annonce_a_deux_chemins_du_bloc_prend_le_chemin_le_plus_stable():
    fiches = []
    for i in range(3):
        bloc = _bloc_fiche(i)
        bloc["props"]["pageProps"]["queries"] = [{"state": {"data": _annonce(i)}}]  # la copie d'une requête en cache
        fiches.append(_fiche(i, bloc))
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.pageProps.ad"  # sans indice de liste
    assert trouve.lien == "url"


def test_deux_chemins_aux_textes_differents_ne_sont_toujours_pas_departages():
    fiches = []
    for i in range(3):
        bloc = _bloc_fiche(i)
        copie = {**_annonce(i), "body": f"Une autre description de l'annonce {i}."}
        bloc["props"]["pageProps"]["queries"] = [{"state": {"data": copie}}]
        fiches.append(_fiche(i, bloc))
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert isinstance(trouve, str) and "à égalité" in trouve


def test_l_objet_qui_redit_l_identifiant_gagne_sur_un_autre_qui_ne_le_redit_pas():
    fiches = []
    for i in range(3):
        bloc = _bloc_fiche(i, avec_url=False)  # `ad` porte le `list_id` de l'élément, pas le lien
        bloc["props"]["pageProps"]["resume"] = {"body": f"Description complète de l'annonce {i}."}
        fiches.append(_fiche(i, bloc))
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.pageProps.ad"


def _libelles(n: int) -> dict:
    """Des libellés d'interface (une page réelle en porte des milliers, avant l'annonce), avec des clés
    « description » dont la valeur est la même sur chaque fiche."""
    return {f"ecran-{k}": {"description": {"title": "Description"}, "titre": {"text": f"Écran {k}"}} for k in range(n)}


def test_l_annonce_est_trouvee_meme_apres_des_milliers_d_objets_de_libelles():
    fiches = []
    for i in range(3):
        bloc = _bloc_fiche(i)
        bloc["props"]["pageProps"] = {"messages": _libelles(2_500), **bloc["props"]["pageProps"]}
        fiches.append(_fiche(i, bloc))
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.pageProps.ad"


def test_un_libelle_identique_sur_toutes_les_fiches_n_est_pas_une_valeur_de_l_annonce():
    fiches = []
    for i in range(3):
        bloc = {"props": {"interface": {"description": "Description"}, "contenu": {"body": f"Texte de l'annonce {i}."}}}
        fiches.append(_fiche(i, bloc, adresse=f"{BASE}/annonce/{500 + i}"))
    trouve = objet_des_fiches(fiches, [DESCRIPTION])
    assert not isinstance(trouve, str), trouve
    assert trouve.chemin == "props.contenu"


def test_un_champ_vide_partout_n_est_pas_pris_dans_la_fiche():
    bloc = {"props": {"pageProps": {"ad": {**_annonce(0), "body": ""}}}}
    trouve = objet_des_fiches([_fiche(0, bloc)], [DESCRIPTION])
    assert isinstance(trouve, str) and "description" in trouve


# ── l'essai : M4 lit quelques fiches quand la liste ne suffit pas ──────────────────────────────────────────────


def _site(*, corps_dans_la_liste: bool = False, fiches: bool = True, lus: list[str] | None = None):
    def http(adresse: str) -> Reponse:
        if lus is not None:
            lus.append(adresse)
        if adresse.startswith(f"{BASE}/recherche"):
            return Reponse(200, adresse, _html(_bloc_liste(corps=corps_dans_la_liste)), 1.0)
        if fiches and adresse.startswith(f"{BASE}/annonce/"):
            i = int(adresse.rsplit("/", 1)[1]) - 500
            return Reponse(200, adresse, _html(_bloc_fiche(i)), 1.0)
        return Reponse(404, adresse, "<html><body>introuvable</body></html>", 1.0)

    return http


def _etape() -> Etape:
    return Etape(1, Methode.M4, "bloc next_data", adresse=LISTE, bloc="next_data")


def test_l_essai_complete_la_liste_par_les_fiches_et_le_dit():
    lus: list[str] = []
    essai = essayer([_etape()], CHAMPS, Acces(http=_site(lus=lus)))
    (m4,) = essai.resultats
    assert m4.statut == "retenue" and essai.avertissement is None, essai.journal()
    assert m4.de_la_fiche == ["description"]
    assert m4.par_champ["description"] == 1.0
    assert "fiche" in m4.motif
    assert essai.enregistrements[0]["description"] == "Description complète de l'annonce 0."
    assert essai.enregistrements[0]["lien"] == f"{BASE}/annonce/500"
    fiches = [a for a in lus if "/annonce/" in a]
    assert 3 <= len(fiches) <= 6 and len(set(fiches)) == len(fiches), lus
    assert any("description" in ligne and "fiche" in ligne for ligne in essai.journal())


def test_une_liste_complete_ne_lit_aucune_fiche():
    lus: list[str] = []
    essai = essayer([_etape()], CHAMPS, Acces(http=_site(corps_dans_la_liste=True, lus=lus)))
    assert essai.resultats[0].statut == "retenue"
    assert essai.resultats[0].de_la_fiche == []
    assert not [a for a in lus if "/annonce/" in a]


def test_des_fiches_illisibles_laissent_m4_juge_sur_sa_liste():
    essai = essayer([_etape()], CHAMPS, Acces(http=_site(fiches=False)))
    (m4,) = essai.resultats
    assert m4.statut == "retenue" and essai.avertissement, essai.journal()  # la meilleure, sous le seuil
    assert m4.enregistrements == 6 and m4.par_champ["description"] == 0.0
    assert m4.de_la_fiche == []
    assert "fiche" in m4.motif


def test_une_fiche_illisible_compte_dans_l_echantillon_sans_les_champs_de_la_fiche():
    """La récolte laisserait ces lignes sans description : l'essai les juge ainsi, il ne les écarte pas."""

    def http(adresse: str) -> Reponse:
        if adresse.endswith(("/annonce/501", "/annonce/503")):
            return Reponse(404, adresse, "<html><body>annonce retirée</body></html>", 1.0)
        return _site()(adresse)

    essai = essayer([_etape()], CHAMPS, Acces(http=http))
    (m4,) = essai.resultats
    assert m4.enregistrements == 6 and m4.de_la_fiche == ["description"], m4
    assert m4.par_champ["description"] == pytest.approx(4 / 6)
    assert "2 illisibles" in m4.motif


def test_une_fiche_interdite_par_robots_txt_n_est_pas_un_echec():
    def http(adresse: str) -> Reponse:
        if "/annonce/" in adresse:
            raise PermissionError(f"robots.txt interdit {adresse}")
        return _site()(adresse)

    (m4,) = essayer([_etape()], CHAMPS, Acces(http=http)).resultats
    assert m4.statut != "échec" and m4.enregistrements == 6, m4


# ── la recette : deux types, la fiche complète la liste ────────────────────────────────────────────────────────


def test_la_recette_lit_la_liste_puis_chaque_fiche():
    lus: list[str] = []
    fab = fabriquer(
        _etape(), CHAMPS, adresse=LISTE, nom="annonces", collection="annonces", autorisation="test",
        lire=_site(lus=lus),
    )  # fmt: skip
    pages = fab.recette.pages
    assert set(pages) == {"liste", "fiche"}
    (liste,) = pages["liste"].enregistrements
    (fiche,) = pages["fiche"].enregistrements
    assert liste.fusion and fiche.fusion and liste.cle == fiche.cle == ["lien"]
    assert "description" not in liste.champs
    assert fiche.source_json is not None and fiche.source_json.elements == "props.pageProps.ad"
    assert fiche.champs["description"].chemin_json == "body"
    assert fiche.champs["lien"].chemin_json == "url" and fiche.champs["lien"].lien
    (regle,) = [r for r in pages["liste"].suivre if r.vers == "fiche"]
    assert regle.chemin_json == "props.pageProps.searchData.ads[*].url" and regle.bloc == "next_data"
    assert fab.par_champ["description"] == 1.0
    assert any("fiche" in a and "description" in a for a in fab.avertissements)
    assert len([a for a in lus if "/annonce/" in a]) == 3  # les pages modèles de la fiche


def test_un_champ_sans_cle_dans_la_liste_et_trouve_dans_la_fiche_n_est_pas_dit_non_lu():
    def http(adresse: str) -> Reponse:
        if adresse.startswith(f"{BASE}/recherche"):
            bloc = _bloc_liste()
            for annonce in bloc["props"]["pageProps"]["searchData"]["ads"]:
                del annonce["body"]  # la liste ne nomme même pas la description
            return Reponse(200, adresse, _html(bloc), 1.0)
        return _site()(adresse)

    fab = fabriquer(
        _etape(), CHAMPS, adresse=LISTE, nom="annonces", collection="annonces", autorisation="test", lire=http
    )
    assert fab.recette.pages["fiche"].enregistrements[0].champs["description"].chemin_json == "body"
    assert not [a for a in fab.avertissements if a.startswith("champ « description »")], fab.avertissements


def test_une_fiche_d_une_categorie_jamais_vue_reste_une_fiche():
    """L'essai ne voit que la rubrique « informatique » (liste et fiches modèles) ; la récolte, plus loin, rencontre
    une annonce rangée ailleurs. Son adresse doit rester une fiche : hors du motif, la passe s'arrêterait sur
    `hors_motif` à la première. La forme est gardée (premier segment, nombre de segments, identifiant)."""

    def url(i: int) -> str:
        return f"{BASE}/annonce/informatique/{500 + i}"

    def http(adresse: str) -> Reponse:
        if adresse.startswith(f"{BASE}/recherche"):
            annonces = [_annonce(i, corps=False, url=url(i)) for i in range(6)]
            return Reponse(200, adresse, _html({"props": {"pageProps": {"searchData": {"ads": annonces}}}}), 1.0)
        if adresse.startswith(f"{BASE}/annonce/informatique/"):
            i = int(adresse.rsplit("/", 1)[1]) - 500
            bloc = _bloc_fiche(i)
            bloc["props"]["pageProps"]["ad"]["url"] = url(i)
            return Reponse(200, adresse, _html(bloc), 1.0)
        return Reponse(404, adresse, "<html><body>introuvable</body></html>", 1.0)

    fab = fabriquer(
        _etape(), CHAMPS, adresse=LISTE, nom="annonces", collection="annonces", autorisation="test", lire=http
    )
    recette = fab.recette
    assert set(recette.pages) == {"liste", "fiche"}
    assert type_de_page(recette, f"{BASE}/annonce/accessoires/999") == "fiche"
    assert type_de_page(recette, f"{BASE}/annonce/informatique/123456") == "fiche"
    assert type_de_page(recette, LISTE) == "liste"
    for ailleurs in (f"{BASE}/", f"{BASE}/connexion", f"{BASE}/annonce/999", f"{BASE}/compte/informatique/1/avis"):
        with pytest.raises(RefusParcours):
            type_de_page(recette, ailleurs)
    assert any(a.startswith("adresse des fiches") for a in fab.avertissements), fab.avertissements


# ── une adresse donnée par la liste est lue hors du motif ; le motif garde tout autre lien ─────────────────────


def test_hors_motif_est_accepte_sur_un_lien_json_et_refuse_avec_une_suite():
    regle = _recette(REGLE[:-1] + ", hors_motif: true}").pages["liste"].suivre[0]
    assert regle.hors_motif is True
    assert _recette().pages["liste"].suivre[0].hors_motif is False
    with pytest.raises(RecetteInvalide):
        _recette("{suite: {parametre: page}, vers: liste, hors_motif: true}")


def test_une_page_hors_du_motif_n_est_lue_que_si_la_liste_la_donne():
    page = _html(_bloc_fiche(7))
    ailleurs = f"{BASE}/vente/mini-pc/507"
    recette = _recette()
    refusee = extraire(recette, page, ailleurs, "fiche")
    assert not refusee.conforme and "hors du motif" in refusee.alertes[0]
    lue = extraire(recette, page, ailleurs, "fiche", hors_motif_permis=True)
    assert lue.conforme and lue.enregistrements
    assert any("hors du motif" in a and "la liste la donne" in a for a in lue.alertes), lue.alertes


# ── le prix exact : le champ en centimes du même objet ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("objet", "attendu"),
    [
        ({"price": [287], "price_cents": 28646}, "price_cents"),
        ({"price": 287, "priceInCents": 28646}, "priceInCents"),
        ({"amount": 12.5, "amount_minor": 1250}, "amount_minor"),
        ({"price": [287]}, "price[0]"),  # pas de champ en centimes : le prix arrondi, comme avant
        ({"price": [287], "price_cents": 99900}, "price[0]"),  # ne redit pas le même prix : ce n'est pas lui
        (
            {"price": [287], "price_cents": 28646, "price_net_cents": 23871},
            "price[0]",
        ),  # deux candidats : rien n'est pris
        ({"price": [287], "price_cents": True}, "price[0]"),
    ],
)
def test_le_prix_vient_du_champ_en_centimes_quand_il_redit_le_meme_prix(objet, attendu):
    from wisp.plan import chemin_json

    assert chemin_json(PRIX, objet) == (attendu, False)


def test_un_chemin_en_centimes_est_reconnu_pour_le_diviseur():
    from wisp.plan import en_centimes

    assert all(en_centimes(c) for c in ("price_cents", "offers.priceInCents", "amount_minor", "price_cents[0]"))
    assert not any(en_centimes(c) for c in ("price", "price[0]", "descents", "subject"))


# ── le contrôle de qualité juge chaque champ là où la recette le prend ─────────────────────────────────────────


def test_le_controle_juge_les_champs_de_la_liste_et_ceux_de_la_fiche():
    specs = qualite.specs_de_recette(_recette())
    assert {c.nom for c in specs["annonces"].champs} == {"lien", "titre", "description"}
    assert specs["annonces"].cle == ("lien",)


def test_un_champ_de_la_liste_vide_partout_bloque_meme_avec_des_fiches_pleines():
    specs = qualite.specs_de_recette(_recette())
    lignes = [
        {"lien": f"{BASE}/annonce/{i}", "titre": "", "description": f"Texte {i} assez long"} for i in range(1, 40)
    ]
    controle = qualite.controler({"annonces": lignes}, specs, hotes=("exemple.test",))
    assert controle.verdict == qualite.BLOQUE, controle.resume()
    assert any("titre" in b for b in controle.bloquants), controle.bloquants
