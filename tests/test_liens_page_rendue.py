"""Essais réels du 07/12 : le lien d'une annonce se lit dans la page de liste rendue quand la page servie est une
coquille (les adresses diffèrent d'une annonce à l'autre : ville, type de bien, requête) ; M4 lue sur la page rendue
est la méthode retenue ; un champ vide dans toute la liste en dit la cause. Extraits inventés."""

from wisp.lien_fiche import liens_exacts
from wisp.parcours import Reponse
from wisp.plan import (
    Essai,
    Etape,
    Methode,
    ResultatMethode,
    _champs_absents_de_la_liste,
    apprendre_le_lien,
    etape_retenue,
)
from wisp.qualite import SpecChamp

DEPART = "https://annonces.exemple.test/recherche/achat/ville-1"
COQUILLE = "<html><body><div id='app'></div></body></html>"
RENDUE = (
    "<html><body>"
    '<a href="/annonce/vente/ville-1/maison/6pieces/id-1001?q=%2Frecherche%2Fachat%2Fville-1">a</a>'
    '<a href="/annonce/vente/ville-1/appartement/2pieces/id-1002?q=%2Frecherche%2Fachat%2Fville-1">b</a>'
    "</body></html>"
)
ELEMENTS = [{"id": "id-1001"}, {"id": "id-1002"}, {"id": "id-1003"}]


def page(html):
    return Reponse(200, DEPART, html, 1.0)


def test_les_adresses_exactes_sont_celles_de_la_page_avec_leur_requete():
    liens = liens_exacts(RENDUE, DEPART, ["id-1001", "id-1002", "id-1003"])
    assert liens == {
        "id-1001": "https://annonces.exemple.test/annonce/vente/ville-1/maison/6pieces/id-1001?q=%2Frecherche%2Fachat%2Fville-1",
        "id-1002": "https://annonces.exemple.test/annonce/vente/ville-1/appartement/2pieces/id-1002?q=%2Frecherche%2Fachat%2Fville-1",
    }


def test_la_page_servie_sans_lien_laisse_lire_la_page_rendue_sans_requete_de_preuve():
    demandees = []

    def lire(adresse):
        demandees.append(adresse)
        return page(COQUILLE)

    appris = apprendre_le_lien(ELEMENTS, DEPART, DEPART, lire, lambda adresse: page(RENDUE), exacts_d_abord=True)
    assert appris.modele is None
    assert set(appris.liens) == {"id-1001", "id-1002"}
    assert demandees == [DEPART]  # aucune adresse raccourcie n'est demandée au site


def test_sans_page_rendue_le_lien_reste_vide_et_la_cause_est_dite():
    appris = apprendre_le_lien(ELEMENTS, DEPART, DEPART, lambda adresse: page(COQUILLE))
    assert appris.modele is None and not appris.liens
    assert "0 fiche(s)" in appris.raison


def test_un_champ_vide_dans_toute_la_liste_dit_sa_cause():
    elements = [{"subject": f"Objet {i}", "body": ""} for i in range(35)]
    champs = [SpecChamp("titre", "texte"), SpecChamp("description", "texte")]
    causes = _champs_absents_de_la_liste(elements, champs, DEPART)
    assert causes == ["description absente de la liste (vide dans 35 annonces sur 35) : elle n'est que sur la fiche"]


def test_m4_lue_sur_la_page_rendue_est_la_methode_retenue_et_l_etape_jouee_est_celle_du_navigateur():
    plan = [Etape(1, Methode.M7, "page rendue", adresse=DEPART), Etape(2, Methode.M8, "identité", adresse=DEPART)]
    resultat = ResultatMethode(1, Methode.M7, "retenue", bloc_rendu="next_data")
    essai = Essai([resultat, ResultatMethode(2, Methode.M8, "non essayée")], Methode.M4, None, 1, 0.1, "")
    etape = etape_retenue(plan, essai)
    assert etape.methode is Methode.M7 and etape.bloc == "next_data"


def test_un_defi_passe_par_chrome_n_est_plus_un_arret_de_defi():
    from wisp.boucle import _a_lu_des_annonces

    lu = ResultatMethode(1, Methode.M7, "retenue", enregistrements=20)
    rien = ResultatMethode(1, Methode.M7, "échec")
    assert _a_lu_des_annonces(Essai([lu], Methode.M4, "x", 1, 0.1, ""))
    assert not _a_lu_des_annonces(Essai([rien], None, "x", 1, 0.1, ""))
