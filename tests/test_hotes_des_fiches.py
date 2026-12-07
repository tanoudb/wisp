"""Une fiche sur un autre sous-domaine du même site (`ssl-api.` pour `world.`) : suivie seulement pour cet hôte exact,
après la lecture de son robots.txt ; l'essai juge un lien comme la récolte (`qualite._dans_le_perimetre`), sur les hôtes
que la recette aura. Extraits inventés."""

from wisp.parcours import Reponse
from wisp.plan import comme_la_recolte, lire_les_fiches
from wisp.qualite import SpecChamp

LISTE = "https://world.exemple.test/"
FICHE = "https://ssl-api.exemple.test/product/1/fromage"
ELEMENTS = [{"code": str(i), "url": f"https://ssl-api.exemple.test/product/{i}/fromage"} for i in range(1, 4)]


def page(html="<html></html>", statut=200):
    return Reponse(statut, "", html, 1.0)


def test_le_robots_txt_du_voisin_est_lu_avant_sa_fiche_et_l_hote_exact_est_admis():
    demandees = []

    def lire(adresse):
        demandees.append(adresse)
        return page()

    fiches = lire_les_fiches(lire, "variable:products", ELEMENTS, LISTE, [SpecChamp("marque", "texte")], 2)
    assert demandees[0] == "https://ssl-api.exemple.test/robots.txt"
    assert fiches.hotes == ["ssl-api.exemple.test"]
    assert "ssl-api.exemple.test/robots.txt" not in demandees[1:]  # lu une fois pour l'hôte


def test_un_robots_txt_illisible_n_admet_pas_l_hote_et_le_motif_le_dit():
    def lire(adresse):
        raise PermissionError("robots.txt interdit")

    fiches = lire_les_fiches(lire, "variable:products", ELEMENTS, LISTE, [SpecChamp("marque", "texte")], 2)
    assert fiches.hotes == [] and fiches.objet is None
    assert "robots.txt de ssl-api.exemple.test non lu" in fiches.raison


def test_un_autre_site_au_meme_suffixe_n_est_jamais_suivi():
    elements = [{"url": f"https://b.co.uk/p/{i}"} for i in range(3)]
    demandees = []

    def lire(adresse):
        demandees.append(adresse)
        return page()

    lire_les_fiches(lire, "variable:products", elements, "https://a.co.uk/", [SpecChamp("marque", "texte")], 2)
    assert demandees == []


def test_l_essai_juge_le_lien_comme_la_recolte_sur_les_hotes_de_la_recette():
    champs = [SpecChamp("lien", "lien")]
    ligne = {"lien": FICHE}
    assert comme_la_recolte([ligne], champs, [LISTE]) == [
        {"lien": None}
    ]  # hôte voisin non admis : la récolte le retire
    assert comme_la_recolte([ligne], champs, [LISTE], ("ssl-api.exemple.test",)) == [{"lien": FICHE}]
    assert comme_la_recolte([{"lien": "https://world.exemple.test/p/1"}], champs, [LISTE]) == [
        {"lien": "https://world.exemple.test/p/1"}
    ]
