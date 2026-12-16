"""Escalade automatique (moteur `auto`) : rapide → navigateur → navigateur avec identité, avec de faux moteurs.

Aucun réseau, aucun navigateur. Le contrat : monter d'un cran sur un `bloque` signé, un `defi` ou un `vide`
(jamais sur `limite` ni sur un 403 muet, plafond 6 — sauf vers le cran de l'identité persistante, quand la chaîne
en a un : son profil peut être un visiteur connu),
rester au cran atteint, nommer niveau et motif au compte rendu, suivre l'option des défis, s'arrêter proprement sur
un défi au dernier cran.
"""

from __future__ import annotations

import json
import random
from types import SimpleNamespace

import pytest

from wisp import cli
from wisp.escalade import MoteurAuto, moteur_auto_de
from wisp.identite import IdentiteRefusee
from wisp.navigateur import MoteurNavigateur, options_navigateur
from wisp.parcours import Options, Parcours, RefusParcours, Reponse
from wisp.recettes import RecetteInvalide, lire_texte
from wisp.reglages import Reglages
from wisp.rythme import DebitHote

TEXTE = """
recette: 1
nom: essai
moteur: auto
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a', type: p}]
{porte}
pages: {p: {url: '^/a$', requis: '.annonce'}}
"""
BONNE = '<html><body><ul><li class="annonce">T2 Lyon</li></ul><p>Une annonce ordinaire.</p></body></html>'
DEFI_CLOUDFLARE = (
    '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
    'action="/a?__cf_chl_f_tk=zz"></form></body></html>'
)
BLOCAGE_CLOUDFLARE = (
    "<html><head><title>Attention Required! | Cloudflare</title></head><body>Sorry, you have been blocked</body></html>"
)
COQUILLE = '<html><head><script src="/app.js"></script></head><body><div id="root"></div></body></html>'


def recette(porte=""):
    return lire_texte(TEXTE.replace("{porte}", porte))


class Cran:
    """Un faux moteur : rend ce que `reponses` (une liste, puis la dernière en boucle) lui fait rendre."""

    def __init__(self, nom, reponses, identite=None):
        self.nom, self.reponses, self.lectures = nom, list(reponses), []
        self.ouvert = self.ferme = False
        self.identite = identite
        self.legere = None
        self.refus = []

    def ouvrir(self):
        self.ouvert = True

    def fermer(self):
        self.ferme = True

    def regler_lecture(self, legere):
        self.legere = legere

    def refus_ressources(self):
        return list(self.refus)

    def relire(self):
        return Reponse(200, "http://exemple.test/a", "<html></html>", 0.0) if self.nom != "rapide" else None

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.lectures.append(adresse)
        statut, html, *reste = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        entetes = reste[0] if reste else {}
        return Reponse(statut, adresse, html, 5.0, None, entetes)


def auto(*crans, porte=False, attendu=True):
    usines = [(c.nom, (lambda c=c: c)) for c in crans]
    return MoteurAuto(
        usines, attendu_de=(lambda a: [".annonce"]) if attendu else (lambda a: None), porte_declaree=porte
    )


def lire(moteur, *adresses):
    moteur.ouvrir()
    return [moteur.lire(a) for a in adresses]


def test_une_page_normale_reste_au_premier_cran_et_n_ouvre_rien_d_autre():
    rapide, nav = Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    lire(moteur, "http://exemple.test/a", "http://exemple.test/b")
    assert rapide.lectures and not nav.lectures and not nav.ouvert
    bilan = moteur.bilan_escalade()
    assert bilan["niveau_atteint"] == "rapide" and bilan["montees"] == []


@pytest.mark.parametrize(
    ("statut", "html", "verdict", "fournisseur"),
    [
        (403, DEFI_CLOUDFLARE, "defi", "cloudflare"),
        (403, BLOCAGE_CLOUDFLARE, "bloque", "cloudflare"),
        (200, COQUILLE, "vide", None),
        (200, "<html><body><p>Une page remplie de texte mais sans le contenu attendu.</p></body></html>", "vide", None),
    ],
)  # fmt: skip
def test_on_monte_d_un_cran_sur_bloque_defi_ou_vide_et_le_compte_rendu_le_dit(statut, html, verdict, fournisseur):
    rapide, nav = Cran("rapide", [(statut, html)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and nav.ouvert and nav.lectures == ["http://exemple.test/a"]
    bilan = moteur.bilan_escalade()
    assert bilan["niveau_atteint"] == "navigateur"
    montee = bilan["montees"][0]
    assert montee["de"] == "rapide" and montee["vers"] == "navigateur" and montee["verdict"] == verdict
    assert montee["adresse"] == "http://exemple.test/a" and montee["motif"] and montee["fournisseur"] == fournisseur


def test_une_limite_ne_fait_pas_monter():
    rapide, nav = (
        Cran("rapide", [(429, "<html><body>Slow down</body></html>", {"retry-after": "5"})]),
        Cran("navigateur", [(200, BONNE)]),
    )
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.statut == 429 and not nav.ouvert and moteur.bilan_escalade()["montees"] == []  # fmt: skip


def test_un_403_muet_ne_monte_plus_et_le_refus_est_dit_tel_quel():
    """Plafond 6 : un 403 sans signe de protection ne monte plus (`sans_montee`) ; le refus reste dit."""
    rapide, nav = Cran("rapide", [(403, "<html><body>Forbidden</body></html>")]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.statut == 403 and not nav.ouvert and nav.lectures == []
    bilan = moteur.bilan_escalade()
    assert bilan["niveau_atteint"] == "rapide" and bilan["montees"] == []  # fmt: skip
    assert moteur.dernier_verdict.etat == "bloque" and moteur.dernier_verdict.sans_montee is True


def test_un_403_muet_monte_au_cran_de_l_identite_sans_ouvrir_un_chrome_neuf():
    """Plafond 6, sauf vers le cran de l'identité persistante : son profil garde les cookies d'une session
    précédente (un « visiteur pas connu » peut être reconnu là), alors qu'un Chrome neuf serait un second visiteur.
    On saute `navigateur` : une seule ouverture, celle de l'identité."""
    rapide = Cran("rapide", [(403, "<html><body>Forbidden</body></html>")])
    nav = Cran("navigateur", [(200, BONNE)])
    ident = Cran("navigateur-identite", [(200, BONNE)], identite=SimpleNamespace(nom="a"))
    moteur = auto(rapide, nav, ident)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and ident.lectures == ["http://exemple.test/a"]
    assert not nav.ouvert and nav.lectures == []
    assert rapide.lectures == ["http://exemple.test/a"]  # lu une seule fois, en HTTP
    assert [m["vers"] for m in moteur.bilan_escalade()["montees"]] == ["navigateur-identite"]
    moteur.fermer()
    assert ident.ferme


def test_un_403_muet_au_cran_navigateur_monte_encore_au_cran_de_l_identite():
    """Un Chrome neuf déjà ouvert (contenu vide au cran HTTP) ne reçoit pas la page : le 403 muet monte quand
    même au cran de l'identité, le seul dont le visiteur peut être connu du site."""
    rapide = Cran("rapide", [(200, COQUILLE)])
    nav = Cran("navigateur", [(403, "<html><body>Forbidden</body></html>")])
    ident = Cran("navigateur-identite", [(200, BONNE)], identite=SimpleNamespace(nom="a"))
    moteur = auto(rapide, nav, ident)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and ident.lectures == ["http://exemple.test/a"]
    assert nav.lectures == ["http://exemple.test/a"] and nav.ferme
    assert [(m["de"], m["vers"]) for m in moteur.bilan_escalade()["montees"]] == [
        ("rapide", "navigateur"),
        ("navigateur", "navigateur-identite"),
    ]
    moteur.fermer()


def test_un_403_signe_d_un_fournisseur_monte_toujours():
    """Un 403 qui porte un signe de protection (corps ou en-tête) monte comme avant (plafond 6) : la page suffit."""
    rapide = Cran("rapide", [(403, BLOCAGE_CLOUDFLARE)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and nav.ouvert
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur"
    assert moteur.dernier_verdict.etat == "ok"


def test_le_cran_atteint_est_gardé_pour_les_pages_suivantes():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    lire(moteur, "http://exemple.test/a", "http://exemple.test/b", "http://exemple.test/c")
    assert len(rapide.lectures) == 1 and len(nav.lectures) == 3
    bilan = moteur.bilan_escalade()
    assert bilan["pages_par_niveau"] == {"rapide": 0, "navigateur": 3} and len(bilan["montees"]) == 1


def test_trois_crans_et_le_cran_quitte_est_ferme():
    rapide = Cran("rapide", [(403, DEFI_CLOUDFLARE)])
    nav = Cran("navigateur", [(403, BLOCAGE_CLOUDFLARE)])
    ident = Cran("navigateur-identite", [(200, BONNE)], identite=SimpleNamespace())
    moteur = auto(rapide, nav, ident)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and moteur.bilan_escalade()["niveau_atteint"] == "navigateur-identite"
    assert [m["vers"] for m in moteur.bilan_escalade()["montees"]] == ["navigateur", "navigateur-identite"]
    assert rapide.ferme and nav.ferme and not ident.ferme
    moteur.fermer()
    assert ident.ferme


def test_le_cran_quitte_est_ferme_avant_que_le_suivant_ne_s_ouvre():
    """Deux Chrome pilotés en mode synchrone ne cohabitent pas dans un même fil (Playwright refuse le second) : le
    navigateur quitté est fermé AVANT que celui de l'identité ne s'ouvre, à la montée comme au départ conseillé."""
    journal = []

    class Suivi(Cran):
        def ouvrir(self):
            journal.append(("ouvre", self.nom))

        def fermer(self):
            journal.append(("ferme", self.nom))

    interdit = (403, BLOCAGE_CLOUDFLARE)
    crans = (Suivi("rapide", [interdit]), Suivi("navigateur", [interdit]), Suivi("navigateur-identite", [(200, BONNE)]))
    moteur = auto(*crans)
    lire(moteur, "http://exemple.test/a")
    assert journal == [
        ("ouvre", "rapide"), ("ferme", "rapide"), ("ouvre", "navigateur"),
        ("ferme", "navigateur"), ("ouvre", "navigateur-identite"),
    ]  # fmt: skip
    journal.clear()
    conseille = auto(*crans)
    conseille.brancher_memoire(None, conseil=lambda _a: "navigateur-identite")
    lire(conseille, "http://exemple.test/a")
    assert journal == [("ouvre", "rapide"), ("ferme", "rapide"), ("ouvre", "navigateur-identite")]


def test_un_defi_au_dernier_cran_n_est_pas_escalade_et_se_signale():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(403, DEFI_CLOUDFLARE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.statut == 403 and moteur.au_dernier_cran is True
    assert moteur.dernier_verdict.etat == "defi" and moteur.dernier_verdict.fournisseur == "cloudflare"
    assert len(nav.lectures) == 1  # aucune seconde tentative, aucun clic


def test_avec_une_porte_d_entree_declaree_un_defi_au_cran_navigateur_n_est_pas_escalade():
    rapide = Cran("rapide", [(403, DEFI_CLOUDFLARE)])
    nav = Cran("navigateur", [(200, DEFI_CLOUDFLARE)])
    ident = Cran("navigateur-identite", [(200, BONNE)])
    moteur = auto(rapide, nav, ident, porte=True)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == DEFI_CLOUDFLARE and not ident.ouvert  # la porte attend, sans action, sur ce cran
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur"


def test_les_methodes_facultatives_vont_au_cran_actif():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    nav.identite = SimpleNamespace(nom="a")
    moteur = auto(rapide, nav)
    moteur.ouvrir()
    assert moteur.identite is None and moteur.relire() is None  # cran rapide : pas d'identité, pas de JavaScript
    moteur.regler_lecture(True)
    moteur.lire("http://exemple.test/a")
    assert moteur.identite is nav.identite and moteur.relire() is not None
    assert nav.legere is True  # le réglage fait avant la montée a suivi le moteur
    nav.refus = [("http://exemple.test/p.jpg", 403)]
    assert moteur.refus_ressources() == nav.refus
    assert moteur.description()["nom"] == "auto" and moteur.description()["crans"] == ["rapide", "navigateur"]


def test_une_montee_passe_par_le_meme_etat_de_debit_et_attend_ce_qu_il_impose():
    horloge = SimpleNamespace(t=1000.0, pauses=[])
    debit = DebitHote(horloge=lambda: horloge.t, alea=random.Random(1))

    def dormir(s):
        horloge.pauses.append(s)
        horloge.t += s

    rapide = Cran("rapide", [(403, DEFI_CLOUDFLARE)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    moteur.brancher_debit(debit, dormir)
    debit.noter("exemple.test", 429, {"retry-after": "20"}, 0.1)  # un blocage récent sur cet hôte
    moteur.ouvrir()
    moteur.lire("http://exemple.test/a")
    assert sum(horloge.pauses) >= 20  # la première requête a attendu l'échéance
    etat = debit.etat("exemple.test")
    assert moteur.note_son_debit is True and etat.blocages_total == 1 and etat.latence_s is not None


# --- Dans un parcours ---------------------------------------------------------------------------


def parcours(tmp_path, moteur, **kwargs):
    r = recette(kwargs.pop("porte", ""))
    return Parcours(
        r, TEXTE, "essai.yaml", moteur, tmp_path / "recolte", Options(),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip


def test_parcours_une_recolte_monte_seule_et_le_resume_nomme_le_niveau_et_le_motif(tmp_path):
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 0 and bilan.resume["pages"]["faites"] == 1
    esc = bilan.resume["escalade"]
    assert esc["niveau_atteint"] == "navigateur" and esc["montees"][0]["verdict"] == "defi"
    assert esc["montees"][0]["fournisseur"] == "cloudflare" and esc["pages_par_niveau"]["navigateur"] == 1
    assert bilan.resume["moteur"]["nom"] == "auto"


def test_parcours_un_defi_au_dernier_cran_arrete_proprement_avec_une_alerte(tmp_path):
    rapide, nav = Cran("rapide", [(200, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, DEFI_CLOUDFLARE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"
    assert "cloudflare" in bilan.arret["detail"]
    assert len(rapide.lectures) == 1 and len(nav.lectures) == 1  # rien après l'alerte, aucun nouvel essai


def test_parcours_un_blocage_au_dernier_cran_arrete_aussi(tmp_path):
    sucuri = "<html><head><title>Sucuri WebSite Firewall</title></head><body><p>Blocked</p></body></html>"
    rapide, nav = Cran("rapide", [(200, sucuri)]), Cran("navigateur", [(200, sucuri)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "blocage" and "sucuri" in bilan.arret["detail"]


def test_parcours_les_montees_sont_notees_dans_l_etat(tmp_path):
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    p = parcours(tmp_path, auto(rapide, nav))
    bilan = p.lancer()
    from wisp.etat import Etat

    etat = Etat(tmp_path / "recolte" / "etat.sqlite3")
    try:
        genres = [e["genre"] for e in etat.evenements(bilan.passe)]
    finally:
        etat.fermer()
    assert "escalade" in genres


def test_parcours_un_moteur_sans_escalade_n_a_pas_de_cle_escalade(tmp_path):
    bilan = parcours(tmp_path, Cran("rapide", [(200, BONNE)])).lancer()
    assert "escalade" not in bilan.resume and bilan.code == 0


# --- Recette, options, jamais de clic -------------------------------------------------------------


def test_les_valeurs_de_moteur_de_la_recette():
    for valeur in ("http", "navigateur", "auto"):
        assert lire_texte(TEXTE.replace("{porte}", "").replace("moteur: auto", f"moteur: {valeur}")).moteur == valeur
    with pytest.raises(RecetteInvalide):
        lire_texte(TEXTE.replace("{porte}", "").replace("moteur: auto", "moteur: magique"))


def test_options_navigateur_suit_l_option_des_defis_vraie_par_defaut():
    r = recette()
    assert options_navigateur(r)["resoudre_defis"] is True
    assert options_navigateur(r, resoudre_defis=False)["resoudre_defis"] is False


def test_les_crans_navigateur_de_auto_suivent_l_option_des_defis():
    moteur = moteur_auto_de(recette(), Reglages(hotes_autorises=("*",)), identite="ident-a")
    assert moteur.description()["crans"] == ["rapide", "navigateur", "navigateur-identite"]
    for nom in ("navigateur", "navigateur-identite"):
        cran = moteur.creer(nom)
        assert isinstance(cran, MoteurNavigateur)
        assert cran.driver.options["resoudre_defis"] is True  # vrai par défaut : le moteur `auto` suit l'option
    assert moteur.creer("navigateur-identite").driver.options["identite"] == "ident-a"
    assert "identite" not in moteur.creer("navigateur").driver.options
    sans_identite = moteur_auto_de(recette(), Reglages(hotes_autorises=("*",)))
    assert sans_identite.description()["crans"] == ["rapide", "navigateur"]


@pytest.mark.parametrize("retry_after", ["3600", "86400"])
def test_un_retry_after_trop_long_ne_fait_ni_monter_ni_dormir(retry_after):
    horloge, dormi = [1000.0], []

    def dormir(secondes):
        dormi.append(secondes)
        horloge[0] += secondes

    rapide = Cran("rapide", [(403, BLOCAGE_CLOUDFLARE, {"retry-after": retry_after})])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    moteur.brancher_debit(DebitHote(horloge=lambda: horloge[0]), dormir)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.statut == 403 and not nav.ouvert and moteur.bilan_escalade()["montees"] == []  # fmt: skip
    assert dormi == [] and moteur.derniere_penalite.trop_longue  # fmt: skip


WIDGETS = {
    "recaptcha": '<div class="g-recaptcha" data-sitekey="x"></div><script src="https://www.google.com/recaptcha/api.js"></script>',
    "hcaptcha": '<div class="h-captcha" data-sitekey="x"></div><script src="https://js.hcaptcha.com/1/api.js"></script>',
    "turnstile": '<div class="cf-turnstile" data-sitekey="x"></div>',
}  # fmt: skip


@pytest.mark.parametrize("widget", WIDGETS)
def test_le_widget_d_un_formulaire_devant_le_contenu_attendu_n_arrete_pas_la_passe(tmp_path, widget):
    fiche = '<ul><li class="annonce">T2 Lyon</li></ul><p>Une annonce.</p>'
    page = f"<html><body>{fiche}<form>{WIDGETS[widget]}</form></body></html>"
    moteur = auto(Cran("rapide", [(200, page)]), Cran("navigateur", [(200, page)]))
    bilan = parcours(tmp_path, moteur).lancer()
    assert bilan.code == 0 and bilan.arret is None and bilan.resume["pages"]["faites"] == 1  # fmt: skip


@pytest.mark.parametrize("widget", WIDGETS)
def test_une_vraie_page_de_defi_sans_le_contenu_attendu_arrete_toujours_la_passe(tmp_path, widget):
    page = f"<html><body><p>Vérification en cours.</p><form>{WIDGETS[widget]}</form></body></html>"
    moteur = auto(Cran("rapide", [(200, page)]), Cran("navigateur", [(200, page)]))
    bilan = parcours(tmp_path, moteur).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "defi"  # fmt: skip


REFUS_A_LA_MONTEE = [
    IdentiteRefusee("identité 'x' bannie : elle ne sert plus jamais"),
    RefusParcours("moteur navigateur indisponible"),
]


@pytest.mark.parametrize("refus", REFUS_A_LA_MONTEE, ids=["identite-bannie", "navigateur-indisponible"])
def test_un_refus_a_l_ouverture_d_un_cran_remonte_au_lieu_d_etre_pris_pour_une_panne(tmp_path, refus):
    ouvertures = []

    class Refuse(Cran):
        def ouvrir(self):
            ouvertures.append(self.nom)
            raise refus

    interdit = (403, BLOCAGE_CLOUDFLARE)
    rapide, nav = Cran("rapide", [interdit]), Cran("navigateur", [interdit])
    ident = Refuse("navigateur-identite", [(200, BONNE)])
    usines = [(c.nom, (lambda c=c: c)) for c in (rapide, nav, ident)]
    moteur = MoteurAuto(usines, attendu_de=lambda _a: [".annonce"], identite="x")
    with pytest.raises(type(refus)):
        parcours(tmp_path, moteur).lancer()
    assert ouvertures == ["navigateur-identite"]  # une seule ouverture, pas trois essais
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur"  # le niveau n'avance que cran ouvert
    assert [m["vers"] for m in moteur.bilan_escalade()["montees"]] == ["navigateur"]  # pas de montée vers l'identité


# --- Compte par cran : pages rendues et lectures --------------------------------------------------


def test_lectures_par_niveau_compte_aussi_la_lecture_qui_a_declenche_la_montee():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    lire(moteur, "http://exemple.test/a", "http://exemple.test/b", "http://exemple.test/c")
    bilan = moteur.bilan_escalade()
    assert bilan["pages_par_niveau"] == {"rapide": 0, "navigateur": 3}  # le cran qui a RENDU la page
    assert bilan["lectures_par_niveau"] == {"rapide": 1, "navigateur": 3}  # chaque lecture, montée comprise
    assert sum(bilan["lectures_par_niveau"].values()) == len(rapide.lectures) + len(nav.lectures)


def test_lectures_par_niveau_sans_montee_egale_pages_par_niveau():
    moteur = auto(Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)]))
    lire(moteur, "http://exemple.test/a", "http://exemple.test/b")
    bilan = moteur.bilan_escalade()
    assert bilan["lectures_par_niveau"] == bilan["pages_par_niveau"] == {"rapide": 2, "navigateur": 0}


def test_etat_montre_lectures_par_niveau_a_cote_de_pages_par_niveau(tmp_path, capsys):
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    parcours(tmp_path, auto(rapide, nav)).lancer()
    capsys.readouterr()
    argv = ["recolte", "etat", "essai", "--sortie", str(tmp_path / "recolte")]
    assert cli.main(argv) == 0
    sortie = capsys.readouterr().out
    assert "pages rendues par cran : rapide 0, navigateur 1" in sortie
    assert "lectures par cran : rapide 1, navigateur 1" in sortie
    assert cli.main([*argv, "--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["pages_par_niveau"] == {"rapide": 0, "navigateur": 1}
    assert donnees["lectures_par_niveau"] == {"rapide": 1, "navigateur": 1}
