"""Le plan de méthodes et l'essai (`wisp.plan`) : l'ordre et les raisons, les bornes, les seuils lus dans le fichier
daté, le POST jamais inventé, le repli sur la meilleure méthode. Sans réseau : l'accès est un faux."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wisp import plan as plan_mod
from wisp.api_json import ReponseJson, decrire
from wisp.json_embarque import BlocTrouve
from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, dresser_plan, essayer, lire_champs
from wisp.profil import (
    Comparaison,
    Profil,
    ProfilApi,
    ProfilJson,
    ProfilPage,
    ProfilRobots,
    ProfilSitemap,
    SignesJs,
)
from wisp.qualite import SpecChamp
from wisp.reglages import seuils as dossier_des_seuils

ROBOTS = ProfilRobots("lu", 200, True)
CHAMPS = [SpecChamp("titre"), SpecChamp("prix", "nombre")]


def page(verdict="ok") -> ProfilPage:
    return ProfilPage(200, "http://exemple.test/", 5000, 10.0, (), verdict, "")


def js(probable=False, racine_vide=None) -> SignesJs:
    return SignesJs(2000, 3, racine_vide, (), probable)


def profil(**reste) -> Profil:
    base = dict(
        adresse="http://exemple.test/",
        robots=ROBOTS,
        page=page(),
        json=ProfilJson(),
        js=js(),
        sitemap=None,
        recommandation="http",
        raison="contenu lisible en HTTP",
    )
    base.update(reste)
    return Profil(**base)


def api(methode="GET", corps=None, sous_domaine=False, adresse="http://exemple.test/api/a") -> ReponseJson:
    r = decrire(
        adresse,
        methode,
        200,
        "application/json",
        json.dumps([{"titre": f"t{i}", "prix": i} for i in range(30)]),
        corps_requete=corps,
    )
    return ReponseJson(**{**r.__dict__, "sous_domaine": sous_domaine})


# ── Le plan : ordre et raisons ───────────────────────────────────────────────────────────────────────


def test_plan_vide_quand_le_profil_dit_d_arreter():
    assert dresser_plan(profil(recommandation="arret", raison="robots.txt interdit")) == []


def test_plan_du_moins_cher_au_plus_cher_avec_une_raison_par_rang():
    bloc = BlocTrouve("next_data", 4000, "objet")
    sitemap = ProfilSitemap("http://exemple.test/sitemap.xml", 200, 50, adresses=50)
    p = profil(
        json=ProfilJson((bloc,)),
        sitemap=sitemap,
        api=ProfilApi(
            au_chargement=(
                api(adresse="http://exemple.test/api/a"),
                api(sous_domaine=True, adresse="http://api.exemple.test/b"),
                api("POST", '{"q":1}', adresse="http://exemple.test/api/r"),
            )
        ),
    )
    plan = dresser_plan(p, ("titre", "prix"))
    assert [e.methode for e in plan] == ["M4", "M1", "M2", "M3", "M5", "M6", "M9"]
    assert [e.rang for e in plan] == list(range(1, 8))
    assert all(len(e.raison) > 20 for e in plan)
    assert plan[3].corps == '{"q":1}'


@pytest.mark.parametrize(
    "adresse",
    [
        "http://exemple.test/recherche?text=mini+pc",
        "http://exemple.test/annonces?q=mini+pc&page=2",
        "http://exemple.test/liste?category=informatique",
        "http://exemple.test/s?query=tiny",
        "http://exemple.test/search/mini-pc",
        "http://exemple.test/resultats",
    ],
)
def test_m5_n_est_jamais_propose_pour_une_page_de_recherche(adresse):
    """Les fiches d'un sitemap n'ont aucun rapport avec une recherche ou une liste filtrée."""
    sitemap = ProfilSitemap("http://exemple.test/sitemap.xml", 200, 50, adresses=50)
    methodes = [e.methode for e in dresser_plan(profil(adresse=adresse, sitemap=sitemap))]
    assert Methode.M5 not in methodes, methodes
    assert Methode.M6 in methodes  # le reste du plan ne change pas


@pytest.mark.parametrize(
    "adresse",
    ["http://exemple.test/", "http://exemple.test/catalogue/page-2.html", "http://exemple.test/pays?page=2"],
)
def test_m5_reste_permis_pour_le_site_entier(adresse):
    sitemap = ProfilSitemap("http://exemple.test/sitemap.xml", 200, 50, adresses=50)
    assert Methode.M5 in [e.methode for e in dresser_plan(profil(adresse=adresse, sitemap=sitemap))]


def test_une_page_ecrite_par_javascript_saute_http_et_va_au_navigateur():
    p = profil(js=js(probable=True, racine_vide="root"), recommandation="navigateur", raison="conteneur #root vide")
    assert [e.methode for e in dresser_plan(p)] == ["M7"]


def test_un_defi_donne_navigateur_puis_identite_meme_vu_au_rendu_du_profil():
    """M7 passe le défi par Chrome (clic de la case), M8 avec identité suit ; le profil ne clique pas."""
    http_seul = profil(page=page("defi"), js=None, recommandation="navigateur", raison="page de défi")
    assert [e.methode for e in dresser_plan(http_seul)] == ["M7", "M8"]
    comparaison = Comparaison(200, 1, 1, 1, 1, 0, 0, False, "defi", "défi", 1.0, 0)
    rendu = profil(page=page("defi"), js=None, recommandation="navigateur", comparaison=comparaison)
    assert [e.methode for e in dresser_plan(rendu)] == ["M7", "M8"]


def test_un_post_sans_corps_releve_n_entre_pas_dans_le_plan():
    """M3 : le corps est rejoué tel que relevé ; sans lui, jamais de corps inventé."""
    p = profil(js=js(probable=True), api=ProfilApi(au_chargement=(api("POST", None),)))
    assert Methode.M3 not in [e.methode for e in dresser_plan(p)]


def test_un_post_sans_corps_envoye_entre_dans_le_plan_sans_corps():
    """M3 : un POST dont le navigateur n'a vu aucun corps (`corps_requete` vide, Viagogo 18/12) entre dans le plan ; le
    corps écrit est vide (`""`, aucun corps envoyé), jamais l'objet vide `{}` (mesuré : `{}` rend la page HTML)."""
    p = profil(js=js(probable=True), api=ProfilApi(au_chargement=(api("POST", ""),)))
    etapes = [e for e in dresser_plan(p, ("titre", "prix")) if e.methode is Methode.M3]
    assert len(etapes) == 1
    assert etapes[0].corps == ""
    assert "sans corps" in etapes[0].raison and "jamais un corps inventé" in etapes[0].raison


def test_la_pertinence_range_les_api_par_champs_demandes():
    pauvre = decrire(
        "http://exemple.test/api/pauvre",
        "GET",
        200,
        "application/json",
        json.dumps([{"x": i, "y": 1} for i in range(40)]),
    )
    riche = api(adresse="http://exemple.test/api/riche")
    p = profil(js=js(probable=True), api=ProfilApi(au_chargement=(pauvre, riche)))
    assert dresser_plan(p, ("titre", "prix"))[0].adresse == "http://exemple.test/api/riche"


# ── L'essai : bornes, seuils, repli ──────────────────────────────────────────────────────────────────


def reponse(html: str, statut=200, adresse="http://exemple.test/") -> Reponse:
    return Reponse(statut, adresse, html, 1.0)


def api_en_dur(elements) -> Acces:
    return Acces(http=lambda url: reponse(json.dumps(elements), adresse=url))


def etape(methode=Methode.M1, **reste) -> Etape:
    return Etape(1, methode, "test", adresse="http://exemple.test/api", **reste)


def test_les_seuils_sont_lus_dans_le_fichier_date_et_ne_sont_pas_dans_le_code():
    seuils = plan_mod.charger_seuils()
    assert seuils["completude"] == {"globale_min": 0.9, "obligatoire_min": 0.7, "obligatoire_rejet": 0.5}
    assert Path(dossier_des_seuils() / "seuils-plan-2026-12-04.json").exists()
    source = Path(plan_mod.__file__).read_text(encoding="utf-8")
    assert "0.9" not in source and "0.7" not in source and "0.50" not in source


def test_la_methode_qui_atteint_le_seuil_est_gardee_sans_essayer_les_suivantes():
    bons = [{"titre": f"t{i}", "prix": i} for i in range(10)]
    plan = [etape(Methode.M1), etape(Methode.M6)]
    essai = essayer(plan, CHAMPS, api_en_dur(bons))
    assert essai.retenue == "M1" and essai.avertissement is None
    assert [r.statut for r in essai.resultats] == ["retenue", "non essayée"]


def test_aucune_methode_ne_passe_la_meilleure_est_gardee_avec_un_avertissement():
    # prix rempli à 60 % : sous le seuil global (90 %), au-dessus du rejet (50 %), sous 70 %.
    elements = [{"titre": f"t{i}", "prix": i if i % 5 < 3 else None} for i in range(10)]
    essai = essayer([etape(Methode.M1)], CHAMPS, api_en_dur(elements))
    assert essai.retenue == "M1"
    assert essai.avertissement and "aucune méthode n'atteint le seuil" in essai.avertissement
    assert essai.resultats[0].completude == pytest.approx(0.8)


def test_un_champ_obligatoire_sous_50_pour_cent_rejette_a_lui_seul():
    elements = [{"titre": f"t{i}", "prix": i if i < 4 else None} for i in range(10)]
    essai = essayer([etape(Methode.M1)], CHAMPS, api_en_dur(elements))
    assert "champ trop vide" in essai.resultats[0].motif


def test_rien_a_retenir_quand_aucun_enregistrement_n_est_lu():
    essai = essayer([etape(Methode.M1)], CHAMPS, api_en_dur([]))
    assert essai.retenue is None and "aucune méthode n'a donné" in (essai.avertissement or "")


def test_une_methode_qui_leve_une_erreur_ne_casse_pas_l_essai():
    def casse(url):
        raise ConnectionError("réseau coupé")

    bons = [{"titre": f"t{i}", "prix": i} for i in range(10)]
    appels = iter([None])

    def http(url):
        if next(appels, "suite") is None:
            return casse(url)
        return reponse(json.dumps(bons), adresse=url)

    essai = essayer([etape(Methode.M1), etape(Methode.M2)], CHAMPS, Acces(http=http))
    assert essai.resultats[0].statut == "échec" and "ConnectionError" in essai.resultats[0].motif
    assert essai.retenue == "M2"


def test_le_post_est_rejoue_tel_que_releve_et_jamais_invente():
    recus = []

    def post(url, corps):
        recus.append(corps)
        return reponse(json.dumps([{"titre": "a", "prix": 1}] * 6), adresse=url)

    acces = Acces(http=lambda u: reponse("[]"), post=post)
    essayer([etape(Methode.M3, corps='{"q": "x", "n": 20}')], CHAMPS, acces)
    assert recus == ['{"q": "x", "n": 20}']


def test_post_sans_acces_post_est_dit_impossible():
    essai = essayer([etape(Methode.M3, corps="{}")], CHAMPS, Acces(http=lambda u: reponse("[]")))
    assert essai.resultats[0].statut == "impossible" and "POST" in essai.resultats[0].motif


def test_borne_de_pages_par_methode_arrete_la_methode_et_se_dit():
    seuils = plan_mod.charger_seuils()
    seuils["bornes"]["pages_par_methode"] = 2
    lus: list[str] = []

    def http(url):
        lus.append(url)
        return reponse(
            "<html><body><main>"
            + "".join(f'<div><span class="titre">T{j}</span><span class="prix">{j} €</span></div>' for j in range(2))
            + f'</main><a rel="next" href="/p{len(lus) + 1}">suivante</a></body></html>',
            adresse=url,
        )

    essai = essayer(
        [Etape(1, Methode.M6, "t", adresse="http://exemple.test/p1")], CHAMPS, Acces(http=http), seuils=seuils
    )
    assert len(lus) == 2 and essai.resultats[0].pages == 2
    assert "borne de la méthode" in essai.resultats[0].motif


def test_borne_de_secondes_avec_une_horloge_fausse():
    seuils = plan_mod.charger_seuils()
    seuils["bornes"]["secondes_par_methode"] = 5
    temps = [0.0]

    def horloge():
        return temps[0]

    def http(url):
        temps[0] += 3.0  # chaque page « prend » 3 s
        return reponse(
            "<html><body>"
            + "".join('<p class="titre">T</p><p class="prix">1</p>' for _ in range(1))
            + f'<a rel="next" href="/s{temps[0]}">suivante</a></body></html>',
            adresse=url,
        )

    essai = essayer(
        [Etape(1, Methode.M6, "t", adresse="http://exemple.test/")],
        CHAMPS,
        Acces(http=http),
        seuils=seuils,
        horloge=horloge,
    )
    assert essai.resultats[0].pages == 2 and essai.resultats[0].secondes == pytest.approx(6.0)
    assert "borne de la méthode" in essai.resultats[0].motif


def test_borne_totale_arrete_l_essai_et_les_suivantes_sont_non_essayees():
    seuils = plan_mod.charger_seuils()
    seuils["bornes"]["pages_total"] = 1
    plan = [etape(Methode.M1), Etape(2, Methode.M2, "t", adresse="http://exemple.test/api2")]
    essai = essayer(plan, CHAMPS, api_en_dur([{"titre": "a", "prix": None}] * 3), seuils=seuils)
    assert [r.statut for r in essai.resultats] == ["retenue", "non essayée"]  # la première, faute de mieux
    assert "borne" in essai.resultats[1].motif and essai.avertissement
    assert essai.pages == 1


def test_un_echantillon_trop_petit_est_elargi_de_trois_pages_avant_de_juger():
    lus: list[str] = []

    def http(url):
        lus.append(url)
        n = len(lus)
        carte = '<div><span class="titre">T</span><span class="prix">1 €</span></div>'
        return reponse(
            f'<html><body><main>{carte}</main><a rel="next" href="/p{n + 1}">suivante</a></body></html>', adresse=url
        )

    essai = essayer([Etape(1, Methode.M6, "t", adresse="http://exemple.test/p0")], CHAMPS, Acces(http=http))
    assert (
        len(lus) == 6
    )  # 3 pages d'abord (3 enregistrements < 5), puis 6 au total (les 3 premières ne sont pas relues)
    assert essai.resultats[0].enregistrements == 6


def test_le_journal_dit_pages_et_secondes_pour_chaque_methode():
    essai = essayer([etape(Methode.M1)], CHAMPS, api_en_dur([{"titre": "a", "prix": 1}] * 6))
    ligne = essai.journal()[0]
    assert "1 page," in ligne and " s" in ligne and "titre 100%" in ligne
    assert essai.en_dict()["methodes"][0]["pages"] == 1


def test_lire_champs():
    champs = lire_champs("prix:nombre, ville ,lien:lien,note:nombre?")
    assert [(c.nom, c.type, c.obligatoire) for c in champs] == [
        ("prix", "nombre", True),
        ("ville", "texte", True),
        ("lien", "lien", True),
        ("note", "nombre", False),
    ]
    for mauvais in ("", "prix:couleur", "pri x"):
        with pytest.raises(ValueError):
            lire_champs(mauvais)


def test_lecture_des_nombres_en_convention_francaise():
    lire = plan_mod._lire_nombre
    assert lire("12 500 €", "nombre") == 12500
    assert lire("1 234,5 m²", "nombre") == 1234.5
    assert lire("1.234", "nombre") == 1234
    assert lire("Sur demande", "nombre") is None
