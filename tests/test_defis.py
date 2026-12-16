"""Option `resoudre_defis` : vraie par défaut, réglable dans la recette et par `Options.defis`, suivie par le moteur
`auto`. Désactivée, un défi ne reçoit aucun clic : pause humaine (fenêtre visible et `intervention_humaine`) ou arrêt
propre. Faux moteurs, aucun réseau, aucun navigateur."""

from __future__ import annotations

import json
import random
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from wisp.blocage import juger
from wisp.escalade import MoteurAuto, moteur_auto_de
from wisp.moteur import DriverWisp
from wisp.navigateur import MoteurNavigateur, options_navigateur
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import RecetteInvalide, lire_texte
from wisp.reglage_defis import ATTENTE_HUMAIN_DEFAUT_S, ReglageDefis, defis_effectifs
from wisp.reglages import Reglages
from wisp.sentinelle import detecter_defi

TEXTE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a', type: p}]
{extra}
pages: {p: {url: '^/a$', requis: '.annonce'}}
"""
BONNE = '<html><body><ul><li class="annonce">T2 Lyon</li></ul><p>Une annonce ordinaire.</p></body></html>'
DEFI = (
    '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
    'action="/a?__cf_chl_f_tk=zz"></form></body></html>'
)
REGLAGES = Reglages(hotes_autorises=("*",))


def recette(extra=""):
    return lire_texte(TEXTE.replace("{extra}", extra))


class MoteurDefi:
    """Rend un défi à la lecture, puis ce que `apres` (une liste, puis la dernière valeur en boucle) lui fait rendre
    quand le parcours regarde la page (`relire`). `clics` ne bouge jamais : un moteur qui clique le dirait."""

    nom = "factice"

    def __init__(self, apres, *, visible=True, statut=200, html=DEFI, entetes=None):
        self.apres, self.visible, self.statut = list(apres), visible, statut
        self.html, self.entetes = html, entetes or {}
        self.clics = 0
        self.relectures = 0
        self.lectures: list[str] = []
        self.fenetre_visible = visible

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.lectures.append(adresse)
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        return Reponse(self.statut, adresse, self.html, 5.0, None, dict(self.entetes))

    def relire(self):
        self.relectures += 1
        html = self.apres.pop(0) if len(self.apres) > 1 else self.apres[0]
        return Reponse(200, "http://exemple.test/a", html, 0.0)


def parcours(tmp_path, moteur, defis=None, extra=""):
    ecran: list[str] = []
    pauses: list[float] = []
    p = Parcours(
        recette(extra),
        TEXTE.replace("{extra}", extra),
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        Options(defis=defis),
        ecran=ecran.append,
        dormir=pauses.append,
        alea=random.Random(1),
    )
    return p, ecran, pauses


# --- Défaut vrai, recette, interface ----------------------------------------------------------------------------


def test_l_option_est_vraie_par_defaut_partout():
    r = recette()
    assert r.resoudre_defis is True and r.intervention_humaine is False and r.attente_humain_s == 300
    assert defis_effectifs(r) == ReglageDefis(True, False, ATTENTE_HUMAIN_DEFAUT_S)
    assert options_navigateur(r)["resoudre_defis"] is True
    assert MoteurNavigateur.depuis(r, REGLAGES).driver.options["resoudre_defis"] is True
    assert DriverWisp(("*",), {}).configuration()["resoudre_defis"] is True
    assert ReglageDefis().resoudre is True


def test_la_recette_regle_l_option_et_la_ligne_de_commande_la_surcharge():
    r = recette("resoudre_defis: false\nintervention_humaine: true\nattente_humain_s: 90")
    assert defis_effectifs(r) == ReglageDefis(False, True, 90.0)
    assert defis_effectifs(r, resoudre=True) == ReglageDefis(True, True, 90.0)
    assert defis_effectifs(r, humain=False, attente_s=12) == ReglageDefis(False, False, 12.0)


@pytest.mark.parametrize(
    "ligne",
    [
        "attente_humain_s: 0",
        "attente_humain_s: -5",
        "attente_humain_s: .nan",
        "attente_humain_s: .inf",
        "attente_humain_s: 3601",
        "resoudre_defis: peut-etre",
    ],
)
def test_une_recette_fautive_sur_les_defis_est_refusee(ligne):
    with pytest.raises(RecetteInvalide):
        recette(ligne)


def test_une_attente_humaine_d_une_heure_est_admise():
    assert recette("attente_humain_s: 3600").attente_humain_s == 3600


@pytest.mark.parametrize("valeur", [float("nan"), float("inf"), 0.0, -1.0, 3601.0])
def test_l_etat_d_une_passe_a_l_attente_humaine_fautive_est_refuse(valeur):
    with pytest.raises(ValueError, match="attente_humain_s"):
        ReglageDefis.depuis_dict({"attente_humain_s": valeur})


def test_le_pilote_enregistre_la_valeur_dans_sa_configuration():
    for valeur in (True, False):
        assert DriverWisp(("*",), {"resoudre_defis": valeur}).configuration()["resoudre_defis"] is valeur


def test_le_navigateur_suit_l_option_de_la_recette_et_celle_qu_on_lui_donne():
    r = recette("resoudre_defis: false")
    assert MoteurNavigateur.depuis(r, REGLAGES).driver.options["resoudre_defis"] is False
    assert MoteurNavigateur.depuis(r, REGLAGES, resoudre_defis=True).driver.options["resoudre_defis"] is True


# --- Désactivée : aucun clic ------------------------------------------------------------------------------------


def _pilote_sans_navigateur(journal, options):
    m = DriverWisp(("127.0.0.1",), {"eviter_pieges": False, "interaction_post_page": False, **options})
    m._page = SimpleNamespace(url="http://127.0.0.1:1/x")
    m.mesures.details["defis_resolus"] = []
    m._naviguer_avec_essais = lambda url, attente: SimpleNamespace(status=200)
    m._resoudre_defis = lambda: journal.append("defis")
    return m


def test_option_vraie_le_pilote_traite_les_defis_option_fausse_il_n_y_touche_pas():
    journal: list[str] = []
    _pilote_sans_navigateur(journal, {"resoudre_defis": True}).navigate("http://127.0.0.1:1/x")
    assert journal == ["defis"]
    journal.clear()
    _pilote_sans_navigateur(journal, {"resoudre_defis": False}).navigate("http://127.0.0.1:1/x")
    assert journal == []


class _PageDouble:
    url = "http://127.0.0.1:1/x"

    def eval_on_selector(self, selecteur, script):
        return True

    @contextmanager
    def expect_navigation(self, wait_until="load"):
        yield

    def click(self, selecteur):
        pass


def test_option_vraie_ou_fausse_un_clic_vers_une_page_protegee_ne_resout_un_defi_que_si_elle_est_vraie():
    for valeur, attendu in ((True, ["defis"]), (False, [])):
        journal: list[str] = []
        m = _pilote_sans_navigateur(journal, {"resoudre_defis": valeur})
        m._page = _PageDouble()
        m.click("a.suite")
        assert journal == attendu


def test_option_fausse_sans_humain_un_defi_arrete_proprement_sans_rien_cliquer(tmp_path):
    moteur = MoteurDefi([BONNE])
    p, ecran, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False))
    bilan = p.lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "défi non résolu (option désactivée)" in bilan.arret["detail"]
    assert moteur.clics == 0 and moteur.relectures == 0 and pauses == []  # ni pause, ni regard sur la page
    assert bilan.resume["defis"]["resoudre"] is False and bilan.resume["defis"]["pauses_humaines"] == []


def test_un_defi_servi_en_403_est_aussi_un_defi_non_resolu(tmp_path):
    moteur = MoteurDefi([BONNE], statut=403)
    p, _, _ = parcours(tmp_path, moteur, ReglageDefis(resoudre=False))
    bilan = p.lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "défi non résolu (option désactivée)" in bilan.arret["detail"]


CORPUS = Path(__file__).parent / "corpus_blocage"


def _defi_de_fournisseur():
    """Un défi AWS WAF servi en 202 : `blocage.juger` le reconnaît, la sentinelle (`detecter_defi`) non."""
    manifeste = json.loads((CORPUS / "manifeste.json").read_text(encoding="utf-8"))
    nom = "awswaf_challenge_202.html"
    html = (CORPUS / nom).read_text(encoding="utf-8")
    assert detecter_defi(html, manifeste[nom]["entetes"]) is None  # la sentinelle n'y voit rien
    assert juger(202, manifeste[nom]["entetes"], html, integrite=False).etat == "defi"
    return {"statut": 202, "html": html, "entetes": manifeste[nom]["entetes"]}


def test_un_defi_que_seul_le_detecteur_de_blocage_reconnait_est_un_defi_non_resolu(tmp_path):
    moteur = MoteurDefi([BONNE], **_defi_de_fournisseur())
    p, _, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False))
    bilan = p.lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "défi non résolu (option désactivée)" in bilan.arret["detail"] and "awswaf" in bilan.arret["detail"]
    assert pauses == [] and bilan.resume["pages"]["faites"] == 0  # rien n'a été extrait de la page de défi


def test_option_vraie_le_defi_du_detecteur_n_est_pas_juge_par_le_parcours(tmp_path):
    moteur = MoteurDefi([BONNE], **_defi_de_fournisseur())
    p, _, _ = parcours(tmp_path, moteur, ReglageDefis(resoudre=True))
    bilan = p.lancer()
    assert bilan.arret is None or "option désactivée" not in bilan.arret["detail"]  # comportement d'avant, inchangé


def test_pause_humaine_sur_un_defi_que_seul_le_detecteur_de_blocage_reconnait(tmp_path):
    defi = _defi_de_fournisseur()
    moteur = MoteurDefi([defi["html"], BONNE], **defi)
    p, _, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False, humain=True, attente_humain_s=60))
    bilan = p.lancer()
    assert bilan.code == 0 and len(pauses) == 1 and bilan.resume["pages"]["faites"] == 1


def test_option_vraie_le_message_d_arret_ne_change_pas(tmp_path):
    p, _, _ = parcours(tmp_path, MoteurDefi([BONNE]), ReglageDefis(resoudre=True))
    bilan = p.lancer()
    assert bilan.arret["signe"] == "defi" and "option désactivée" not in bilan.arret["detail"]
    assert bilan.resume["defis"]["resoudre"] is True


def test_l_option_vient_de_la_recette_quand_options_n_en_dit_rien(tmp_path):
    p, _, _ = parcours(tmp_path, MoteurDefi([BONNE]), None, extra="resoudre_defis: false")
    assert "option désactivée" in p.lancer().arret["detail"]


# --- Pause humaine -----------------------------------------------------------------------------------------------


def test_pause_humaine_le_defi_se_leve_la_recolte_reprend_sans_aucun_clic(tmp_path):
    moteur = MoteurDefi([DEFI, DEFI, BONNE])
    p, ecran, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False, humain=True, attente_humain_s=60))
    bilan = p.lancer()
    assert bilan.code == 0 and bilan.arret is None
    assert moteur.clics == 0 and moteur.relectures == 3 and len(pauses) == 2
    assert any("PAUSE" in m and "défi" in m for m in ecran)
    assert any("reprend" in m.lower() for m in ecran)
    [pause] = bilan.resume["defis"]["pauses_humaines"]
    assert pause["levee"] is True and pause["attente_s"] == sum(pauses)
    assert bilan.resume["pages"]["faites"] == 1


def test_pause_humaine_attente_epuisee_arret_propre_avec_alerte(tmp_path):
    moteur = MoteurDefi([DEFI])
    p, ecran, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False, humain=True, attente_humain_s=30))
    bilan = p.lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "30 s" in bilan.arret["detail"] and "intervention humaine" in bilan.arret["detail"]
    assert sum(pauses) == pytest.approx(30) and moteur.clics == 0
    assert bilan.resume["defis"]["pauses_humaines"][0]["levee"] is False
    assert any("PAUSE" in m for m in ecran)


def test_pas_de_pause_si_la_fenetre_est_invisible_ni_si_l_intervention_est_coupee(tmp_path):
    for moteur, defis in (
        (MoteurDefi([BONNE], visible=False), ReglageDefis(resoudre=False, humain=True)),
        (MoteurDefi([BONNE], visible=True), ReglageDefis(resoudre=False, humain=False)),
    ):
        p, _, pauses = parcours(tmp_path / str(id(moteur)), moteur, defis)
        bilan = p.lancer()
        assert bilan.code == 3 and "option désactivée" in bilan.arret["detail"]
        assert pauses == [] and moteur.relectures == 0


def test_pas_de_pause_quand_l_option_est_vraie(tmp_path):
    moteur = MoteurDefi([BONNE])
    p, _, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=True, humain=True))
    assert p.lancer().code == 3 and pauses == [] and moteur.relectures == 0


def test_pause_humaine_un_moteur_qui_ne_sait_pas_relire_arrete_tout_de_suite(tmp_path):
    moteur = MoteurDefi([BONNE])
    moteur.relire = lambda: None
    p, _, pauses = parcours(tmp_path, moteur, ReglageDefis(resoudre=False, humain=True))
    bilan = p.lancer()
    assert bilan.code == 3 and "option désactivée" in bilan.arret["detail"] and pauses == []


def test_la_pause_garde_la_valeur_apres_une_coupure_et_une_reprise(tmp_path):
    moteur = MoteurDefi([DEFI])
    p, _, _ = parcours(tmp_path, moteur, ReglageDefis(resoudre=False, humain=True, attente_humain_s=10))
    p.lancer()
    suite = MoteurDefi([BONNE])
    reprise = Parcours(
        recette(),
        TEXTE.replace("{extra}", ""),
        "essai.yaml",
        suite,
        tmp_path / "recolte",
        Options(),
        ecran=lambda _m: None,
        dormir=lambda _s: None,
        alea=random.Random(1),
    )
    bilan = reprise.reprendre(maintenant=True)
    # la reprise garde le réglage de la passe (clic coupé, attente de 10 s), pas celui de la recette (clic vrai) :
    # le défi est de nouveau laissé à une personne, qui le lève
    assert bilan.code == 0
    assert bilan.resume["defis"]["resoudre"] is False and bilan.resume["defis"]["attente_humain_s"] == 10.0
    assert bilan.resume["defis"]["intervention_humaine"] is True
    assert [pause["levee"] for pause in bilan.resume["defis"]["pauses_humaines"]] == [True]


# --- `auto` -------------------------------------------------------------------------------------------------------


def test_auto_suit_l_option_de_la_recette_et_celle_qu_on_lui_donne():
    for extra, attendu in (("", True), ("resoudre_defis: false", False), ("resoudre_defis: true", True)):
        moteur = moteur_auto_de(recette(extra), REGLAGES, identite="ident-a")
        for nom in ("navigateur", "navigateur-identite"):
            assert moteur.creer(nom).driver.options["resoudre_defis"] is attendu
    force = moteur_auto_de(recette("resoudre_defis: false"), REGLAGES, defis=ReglageDefis(resoudre=True))
    assert force.creer("navigateur").driver.options["resoudre_defis"] is True


class Cran:
    def __init__(self, nom, html, visible=True):
        self.nom, self.html, self.lectures, self.fenetre_visible = nom, html, [], visible

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def description(self):
        return {"nom": self.nom}

    def relire(self):
        return None

    def lire(self, adresse):
        self.lectures.append(adresse)
        return Reponse(200, adresse, self.html, 1.0)


def test_auto_avec_l_humain_garde_le_cran_navigateur_au_lieu_de_monter_sur_un_defi():
    rapide, nav, identite = Cran("rapide", DEFI), Cran("navigateur", DEFI), Cran("navigateur-identite", BONNE)
    usines = [(c.nom, (lambda c=c: c)) for c in (rapide, nav, identite)]
    moteur = MoteurAuto(usines, attendu_de=lambda a: [".annonce"], attend_l_humain=True)
    moteur.ouvrir()
    moteur.lire("http://exemple.test/a")
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur" and not identite.lectures
    sans = MoteurAuto(usines, attendu_de=lambda a: [".annonce"])
    sans.ouvrir()
    sans.lire("http://exemple.test/a")
    assert sans.bilan_escalade()["niveau_atteint"] == "navigateur-identite"


def test_auto_option_fausse_arret_propre_au_dernier_cran_avec_le_motif_de_l_option(tmp_path):
    rapide, nav = Cran("rapide", DEFI), Cran("navigateur", DEFI)
    usines = [(c.nom, (lambda c=c: c)) for c in (rapide, nav)]
    moteur = MoteurAuto(usines, attendu_de=lambda a: [".annonce"])
    p, _, _ = parcours(tmp_path, moteur, ReglageDefis(resoudre=False))
    bilan = p.lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "défi non résolu (option désactivée)" in bilan.arret["detail"]
    assert bilan.resume["escalade"]["niveau_atteint"] == "navigateur"


# --- Blocage ou vérification (`sentinelle.detecter_blocage`) --------------------------------------------------------

BLOCAGE_1020 = (
    '<!DOCTYPE html><html lang="en-US"><head><title>Attention Required! | Cloudflare</title></head>'
    '<body><div id="cf-wrapper"><h1><span class="cf-error-type" data-translate="error">Error</span> '
    '<span class="cf-error-code">1020</span></h1><h2>Access denied</h2></div></body></html>'
)
BLOCAGE_1015 = (
    "<!DOCTYPE html><html><head><title>Access denied | exemple.test used Cloudflare to restrict access</title>"
    '</head><body><h1><span class="cf-error-type">Error</span> '
    '<span class="cf-error-code">1015</span></h1><h2>You are being rate limited</h2></body></html>'
)
BLOCAGE_429 = (
    "<html><head><title>Accueil</title></head><body><h1>Sorry, you have been blocked</h1>"
    "<p>You are unable to access exemple.test.</p></body></html>"
)


def test_detecter_blocage_distingue_un_blocage_d_une_verification():
    from wisp.sentinelle import detecter_blocage

    motif = detecter_blocage(BLOCAGE_1020, statut=403)
    assert motif is not None and "statut 403" in motif and "Attention Required! | Cloudflare" in motif
    assert "1020" in motif
    motif = detecter_blocage(BLOCAGE_1015, statut=403)
    assert motif is not None and "statut 403" in motif and "1015" in motif
    motif = detecter_blocage(BLOCAGE_429, statut=429)
    assert motif is not None and "statut 429" in motif
    # Le titre seul suffit sans le HTML (une page simulée ne relit pas son corps), un statut inconnu juge sur lui.
    motif = detecter_blocage("", titre="Attention Required! | Cloudflare", statut=403)
    assert motif is not None and "Attention Required" in motif
    motif = detecter_blocage("", titre="You have been blocked", statut=403)
    assert motif is not None and "You have been blocked" in motif
    # Une vérification (« Just a moment… ») ou une page ordinaire n'est jamais un blocage.
    assert detecter_blocage(DEFI, statut=403) is None
    assert detecter_blocage(DEFI, statut=200) is None
    assert detecter_blocage(BONNE, statut=200) is None
    assert detecter_blocage(BLOCAGE_1020, statut=200) is None  # un 2xx n'est pas un blocage
    # L'en-tête `cf-mitigated: challenge` dit une vérification, même si le corps nomme un blocage.
    assert detecter_blocage(BLOCAGE_1020, statut=403, entetes={"cf-mitigated": "challenge"}) is None
    # La page 1015 de la limite de débit reste un blocage : elle ne cesse pas de l'être non plus.
    assert detecter_defi(BLOCAGE_1020) is None and detecter_defi(BLOCAGE_1015) is None
