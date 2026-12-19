"""Le multi-source branché dans l'essai du plan (`plan.essayer(multi_source=True)`, P5). Sans réseau ni navigateur :
l'accès est un faux qui répond du JSON par adresse."""

from __future__ import annotations

import json

from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, _plan_de_sources, essayer
from wisp.qualite import SpecChamp

CHAMPS = [SpecChamp("titre"), SpecChamp("prix", "nombre")]
BONS = [{"titre": f"t{i}", "prix": i} for i in range(10)]


def etape(rang: int, methode: Methode, adresse: str) -> Etape:
    return Etape(rang, methode, "test", adresse=adresse)


def acces(par_adresse: dict[str, object]) -> tuple[Acces, list[str]]:
    """Un accès qui rend le JSON de chaque adresse (500 si inconnue) et note les adresses lues."""
    lues: list[str] = []

    def http(adresse: str) -> Reponse:
        lues.append(adresse)
        if adresse not in par_adresse:
            return Reponse(500, adresse, "erreur", 1.0)
        return Reponse(200, adresse, json.dumps(par_adresse[adresse]), 1.0)

    return Acces(http=http), lues


A = "http://api.exemple.test/a"
B = "http://sous.exemple.test/b"


def test_deux_sources_qui_marchent_sont_toutes_retenues_dans_l_ordre_du_plan():
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, lues = acces({A: BONS, B: BONS})
    essai = essayer(plan, CHAMPS, faux, multi_source=True)
    assert essai.sources == ["1-M1", "2-M2"]
    assert set(essai.par_source) == {"1-M1", "2-M2"}
    assert essai.retenue == "M1"  # la recette garde la première du plan, comme sans multi-source
    assert [r.statut for r in essai.resultats] == ["retenue", "retenue"]
    assert lues == [A, B]  # les deux sont lues, la seconde n'est pas « inutile »
    assert "Sources retenues (multi-source) : 1-M1, 2-M2" in essai.journal()


def test_une_source_qui_echoue_laisse_retenue_l_autre():
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, _ = acces({B: BONS})  # A répond 500
    essai = essayer(plan, CHAMPS, faux, multi_source=True)
    assert essai.sources == ["2-M2"]
    assert essai.retenue == "M2"
    assert essai.resultats[0].statut != "retenue"
    assert essai.resultats[1].statut == "retenue"
    assert essai.enregistrements == essai.par_source["2-M2"] and len(essai.enregistrements) == 10


def test_aucune_source_ne_passe_rien_n_est_retenu():
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, _ = acces({})
    essai = essayer(plan, CHAMPS, faux, multi_source=True)
    assert essai.sources == [] and essai.retenue is None
    assert "aucune méthode n'a donné" in (essai.avertissement or "")


def test_une_seule_source_suit_le_chemin_habituel():
    plan = [etape(1, Methode.M1, A)]
    avec, _ = acces({A: BONS})
    sans, _ = acces({A: BONS})
    multi = essayer(plan, CHAMPS, avec, multi_source=True)
    simple = essayer(plan, CHAMPS, sans)
    assert multi.sources == [] and multi.par_source == {}  # rien de multi-source : un seul appel
    assert multi.retenue == simple.retenue == "M1"
    assert multi.enregistrements == simple.enregistrements
    methodes_multi, methodes_simple = multi.en_dict()["methodes"], simple.en_dict()["methodes"]
    for ligne in (*methodes_multi, *methodes_simple):
        # `secondes` est le temps mesuré par l'horloge (arrondi au ms) : la seule valeur qui peut différer d'un essai à
        # l'autre (sous charge, les deux essais passent la borne d'une milliseconde). On vérifie qu'il est noté.
        assert isinstance(ligne.pop("secondes"), float)
    assert methodes_multi == methodes_simple
    assert "sources" not in multi.en_dict()


def test_sans_l_option_la_premiere_methode_qui_passe_suffit_comme_avant():
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, lues = acces({A: BONS, B: BONS})
    essai = essayer(plan, CHAMPS, faux)
    assert lues == [A]
    assert essai.sources == [] and essai.retenue == "M1"
    assert [r.statut for r in essai.resultats] == ["retenue", "non essayée"]


def test_deux_sources_de_meme_methode_gardent_chacune_leurs_lignes():
    autres = [{"titre": f"u{i}", "prix": 100 + i} for i in range(10)]
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M1, B)]
    faux, _ = acces({A: BONS, B: autres})
    essai = essayer(plan, CHAMPS, faux, multi_source=True)
    assert essai.sources == ["1-M1", "2-M1"]
    assert essai.par_source["1-M1"][0]["titre"] == "t0"
    assert essai.par_source["2-M1"][0]["titre"] == "u0"


def test_le_recoupement_ne_garde_que_les_valeurs_communes():
    a = [{"lien": f"/{i}", "titre": f"t{i}", "prix": i} for i in range(10)]
    b = [{"lien": f"/{i}", "titre": f"t{i}", "prix": i + 1 if i == 0 else i} for i in range(10)]  # prix de /0 diverge
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, _ = acces({A: a, B: b})
    essai = essayer(plan, [SpecChamp("lien"), *CHAMPS], faux, multi_source=True)
    lignes = {ligne["lien"]: ligne for ligne in essai.convergentes("lien")}
    assert len(lignes) == 10
    assert lignes["/1"] == {"lien": "/1", "titre": "t1", "prix": 1}
    assert lignes["/0"] == {"lien": "/0", "titre": "t0"}  # le prix qui diverge est écarté, pas tranché


def test_sans_multi_source_rien_a_recouper():
    plan = [etape(1, Methode.M1, A), etape(2, Methode.M2, B)]
    faux, _ = acces({A: BONS, B: BONS})
    essai = essayer(plan, CHAMPS, faux)
    assert essai.recouper("titre") == [] and essai.convergentes("titre") == []


def test_le_plan_de_sources_garde_l_ordre_du_plan():
    plan = [
        etape(1, Methode.M4, A),
        etape(2, Methode.M1, A),
        etape(3, Methode.M5, "http://exemple.test/sitemap.xml"),
        etape(4, Methode.M6, "http://exemple.test/"),
        etape(5, Methode.M7, "http://exemple.test/"),
    ]
    sources = _plan_de_sources(plan, CHAMPS).sources
    assert [s.nom for s in sources] == ["1-M4", "2-M1", "3-M5", "4-M6", "5-M7"]
    assert [s.hote for s in sources][:3] == ["api.exemple.test", "api.exemple.test", "exemple.test"]
