"""Essais réels du 07/12, tour 6 : la liste d'une recherche derrière un défi est lue par Chrome (M7, puis M4 sur la page
rendue) et un champ vide dans toute la liste (la description) se lit sur les fiches, par **le même Chrome**. L'essai
s'arrête net au premier défi sur une fiche, saute une fiche sans réponse comme en HTTP, ne lit pas la page 2. Valeurs
inventées, lectures factices, aucun navigateur ni réseau."""

from __future__ import annotations

import json

import pytest

from wisp import pages_lues, plan, rythme
from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, charger_seuils, essayer, etape_retenue, sous_garde
from wisp.qualite import SpecChamp

BASE = "https://exemple.invalid"
LISTE = f"{BASE}/recherche?text=mini"
CHAMPS = [
    SpecChamp("titre", "texte", True),
    SpecChamp("prix", "nombre", True),
    SpecChamp("description", "texte", True),
    SpecChamp("ville", "texte", True),
    SpecChamp("lien", "lien", True),
]
DATADOME = "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'}</script></body></html>"


def annonce(i: int, corps: bool = False) -> dict:
    return {
        "list_id": 700 + i,
        "subject": f"Mini PC {i}",
        "body": f"Description de l'annonce {i}." if corps else "",
        "price": [100 + i],
        "location": {"city": ("Lyon", "Nantes", "Lille")[i % 3]},
        "url": f"{BASE}/ad/ordinateurs/{700 + i}",
    }


def page(bloc: dict) -> str:
    donnees = json.dumps(bloc)
    return (
        '<html><body><div id="__next"></div>'
        f'<script id="__NEXT_DATA__" type="application/json">{donnees}</script></body></html>'
    )


def liste(nb: int = 8) -> str:
    return page({"props": {"pageProps": {"searchData": {"ads": [annonce(i) for i in range(nb)], "max_pages": 4}}}})


def fiche(i: int) -> str:
    return page({"props": {"pageProps": {"ad": annonce(i, corps=True), "seo": {"title": "Mini PC"}}}})


class Chrome:
    """Le Chrome factice d'une commande : la liste, des fiches (ou un défi ou rien), et la trace de chaque lecture."""

    def __init__(self, nb: int = 8, defi_a: int | None = None, absentes: bool = False) -> None:
        self.nb, self.defi_a, self.absentes = nb, defi_a, absentes
        self.liste: list[str] = []
        self.fiches: list[str] = []

    def lire_liste(self, adresse: str) -> Reponse:
        self.liste.append(adresse)
        return Reponse(200, adresse, liste(self.nb), 5.0)

    def lire_fiche(self, adresse: str) -> Reponse:
        self.fiches.append(adresse)
        if self.absentes:
            raise RuntimeError("aucune réponse (rejeu hors ligne : page absente)")
        if self.defi_a is not None and len(self.fiches) == self.defi_a:
            return Reponse(403, adresse, DATADOME, 5.0, entetes={"content-type": "text/html"})
        numero = int(adresse.rsplit("/", 1)[-1]) - 700
        return Reponse(200, adresse, fiche(numero), 5.0)

    def acces(self, **en_plus) -> Acces:
        def http(adresse: str) -> Reponse:  # jamais appelé : la liste vient de Chrome
            raise AssertionError(f"lecture HTTP inattendue : {adresse}")

        return Acces(
            http=http,
            rendu=self.lire_liste,
            rendu_fiche=self.lire_fiche,
            pause_fiches_s=pages_lues.PAUSE_ENTRE_FICHES_S,
            **en_plus,
        )


def jouer(chrome: Chrome, **en_plus):
    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE)
    essai = essayer([etape], CHAMPS, chrome.acces(**en_plus), seuils=charger_seuils())
    return essai, etape


def adresses(debut: int, fin: int) -> list[str]:
    return [f"{BASE}/ad/ordinateurs/{700 + i}" for i in range(debut, fin)]


def test_la_description_vide_dans_toute_la_liste_se_lit_sur_les_fiches_par_le_meme_chrome():
    chrome = Chrome()
    essai, etape = jouer(chrome)
    resultat = essai.resultats[0]
    assert essai.retenue is Methode.M4 and resultat.statut == "retenue", resultat.motif
    assert resultat.bloc_rendu == "next_data" and etape_retenue([etape], essai).bloc == "next_data"
    assert resultat.par_champ["description"] == 1.0 and resultat.enregistrements == 6
    assert resultat.de_la_fiche == ["description"]
    assert [e["description"] for e in essai.enregistrements][:2] == [
        "Description de l'annonce 0.",
        "Description de l'annonce 1.",
    ]
    # le même nombre de fiches que le chemin HTTP (6), dans l'ordre de la liste ; la liste n'est lue qu'une fois
    assert chrome.fiches == adresses(0, 6)
    assert chrome.liste == [LISTE]


def test_le_journal_dit_les_fiches_lues_par_chrome_et_la_pause():
    essai, _ = jouer(Chrome())
    motif = essai.resultats[0].motif
    minimum, mediane = rythme.PRUDENT.delai_s[:2]
    assert "fiches lues par le même Chrome" in motif
    assert f"pause de {minimum:g} à {mediane:g} s entre deux fiches" in motif
    assert "description absente de la liste (vide dans 8 annonces sur 8)" in motif  # la cause d'avant reste dite


def test_la_page_2_de_la_recherche_n_est_jamais_ouverte():
    """Même quand la page rendue porte un lien « page suivante » : derrière un défi, la liste seule."""
    chrome = Chrome()
    ancien = chrome.lire_liste

    def avec_suivante(adresse: str) -> Reponse:
        reponse = ancien(adresse)
        corps = reponse.html.replace(
            '<div id="__next"></div>',
            '<div id="__next"><a rel="next" href="/recherche?text=mini&page=2">Suivant</a></div>',
        )
        return Reponse(200, adresse, corps, 5.0)

    chrome.lire_liste = avec_suivante  # type: ignore[method-assign]
    essai, _ = jouer(chrome)
    assert essai.resultats[0].statut == "retenue"
    assert chrome.liste == [LISTE]


def test_un_defi_sur_une_fiche_arrete_net_aucune_autre_fiche_n_est_ouverte():
    chrome = Chrome(defi_a=3)
    essai, _ = jouer(chrome)
    resultat = essai.resultats[0]
    assert chrome.fiches == adresses(0, 3), "aucune fiche après le défi"
    assert "défi sur la fiche 3 (DataDome) non passé : aucune autre fiche ouverte" in resultat.motif
    # les deux fiches lues avant le défi gardent leur description, la ligne du défi ce que la liste a donné (3 lignes)
    assert 0.0 < resultat.par_champ["description"] < 1.0 and resultat.enregistrements == 3
    assert [e["description"] for e in essai.enregistrements][:2] == [
        "Description de l'annonce 0.",
        "Description de l'annonce 1.",
    ]
    assert essai.avertissement is not None and "défi sur la fiche 3 (DataDome) non passé" in essai.avertissement
    assert essai.retenue is Methode.M4  # la liste lue par Chrome reste la meilleure : code 1 avec la cause, pas 3


def test_un_refus_sans_defi_sur_une_fiche_arrete_aussi():
    chrome = Chrome()
    ancien = chrome.lire_fiche

    def refus(adresse: str) -> Reponse:
        chrome.fiches.append(adresse)
        return Reponse(403, adresse, "<html><body>Accès refusé</body></html>", 5.0)

    chrome.lire_fiche = refus  # type: ignore[method-assign]
    essai, _ = jouer(chrome)
    assert chrome.fiches == adresses(0, 1)
    assert "défi sur la fiche 1" in essai.resultats[0].motif or "refus sur la fiche 1" in essai.resultats[0].motif
    assert ancien is not None


def test_une_fiche_sans_reponse_n_est_pas_un_defi_elle_est_sautee_comme_en_http():
    chrome = Chrome(absentes=True)
    essai, _ = jouer(chrome)
    resultat = essai.resultats[0]
    assert chrome.fiches == adresses(0, 6), "chaque fiche est essayée : l'absence n'arrête rien"
    assert resultat.statut == "retenue" and resultat.par_champ["description"] == 0.0
    assert "description absente de la liste (vide dans 8 annonces sur 8)" in resultat.motif
    assert (
        "6 fiches sur 6 sans réponse (RuntimeError: aucune réponse (rejeu hors ligne : page absente))" in resultat.motif
    )
    assert "défi" not in resultat.motif.split("fiches lues par le même Chrome")[-1]  # jamais prise pour un défi


def test_sans_chrome_pour_les_fiches_la_cause_est_dite_et_aucune_fiche_n_est_ouverte():
    chrome = Chrome()
    acces = Acces(
        http=lambda a: (_ for _ in ()).throw(AssertionError(a)),
        rendu=chrome.lire_liste,
        pourquoi_sans_fiche="--defis non : Wisp ne passe pas le défi, aucune fiche n'est lue par Chrome",
    )
    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE)
    essai = essayer([etape], CHAMPS, acces, seuils=charger_seuils())
    assert chrome.fiches == []
    assert "--defis non" in essai.resultats[0].motif and "aucune fiche n'est lue par Chrome" in essai.resultats[0].motif


def test_un_champ_present_dans_la_liste_ne_fait_ouvrir_aucune_fiche():
    chrome = Chrome()
    ancien = chrome.lire_liste

    def avec_description(adresse: str) -> Reponse:
        chrome.liste.append(adresse)
        donnees = {"props": {"pageProps": {"searchData": {"ads": [annonce(i, corps=True) for i in range(8)]}}}}
        return Reponse(200, adresse, page(donnees), 5.0)

    chrome.lire_liste = avec_description  # type: ignore[method-assign]
    essai, _ = jouer(chrome)
    assert essai.resultats[0].statut == "retenue" and chrome.fiches == []
    assert ancien is not None


def test_les_fiches_passent_par_la_garde_de_robots_txt_comme_les_autres_pages():
    chrome = Chrome()
    demandees: list[str] = []

    def permis(adresse: str) -> bool:
        demandees.append(adresse)
        return "/ordinateurs/702" not in adresse

    garde = sous_garde(chrome.acces(), permis)
    with pytest.raises(PermissionError):
        assert garde.rendu_fiche is not None
        garde.rendu_fiche(adresses(2, 3)[0])
    assert chrome.fiches == []


def test_la_recherche_lue_en_http_garde_son_chemin_http():
    """Sans Chrome pour les fiches (`rendu_fiche` absent, aucune cause) : rien ne change, aucune fiche par Chrome."""
    chrome = Chrome()
    acces = Acces(http=lambda a: (_ for _ in ()).throw(AssertionError(a)), rendu=chrome.lire_liste)
    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE)
    essai = essayer([etape], CHAMPS, acces, seuils=charger_seuils())
    assert chrome.fiches == []
    assert "fiches lues par le même Chrome" not in essai.resultats[0].motif
    assert plan.Acces.__dataclass_fields__["rendu_fiche"].default is None


@pytest.mark.budget
def test_sans_pause_le_journal_le_dit_et_le_temps_des_fiches_ne_compte_pas_dans_la_methode():
    """Hôte local ou rejeu : aucune pause, dite. Et six fiches de 20 s ne dépassent pas les 30 s de la méthode : leur
    temps (lecture et pause) ne compte que dans les 120 s de l'essai."""
    chrome = Chrome()
    instant = [0.0]
    ancien = chrome.lire_fiche

    def lente(adresse: str) -> Reponse:
        instant[0] += 20.0
        return ancien(adresse)

    chrome.lire_fiche = lente  # type: ignore[method-assign]
    acces = Acces(
        http=lambda a: (_ for _ in ()).throw(AssertionError(a)), rendu=chrome.lire_liste, rendu_fiche=chrome.lire_fiche
    )
    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE)
    seuils = charger_seuils()
    seuils["bornes"] = {**seuils["bornes"], "secondes_total": 1000}
    essai = essayer([etape], CHAMPS, acces, seuils=seuils, horloge=lambda: instant[0])
    resultat = essai.resultats[0]
    assert "aucune pause : hôte local ou rejeu hors ligne" in resultat.motif
    assert resultat.par_champ["description"] == 1.0 and len(chrome.fiches) == 6
    assert resultat.secondes < 1.0 and essai.secondes == 120.0
