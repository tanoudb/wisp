"""Durée des pages de défi : garder dispersé le début d'une session protégée (campagne 156, niveau 07).

Défaut mesuré : à la première vraie page, l'Arena n'a reçu que les relevés des trois pages de défi (PoW, Turnstile,
reCAPTCHA) et calcule le coefficient de variation (CV) de leurs durées (`comportement`, `duree_pages_reguliere`,
poids 0,4, sous 0,2). Au niveau 07 (seuil composite 0,3), ce seul signal arrête la session à la page gardée suivante.
Campagne 156 : 2 passages sur 15 arrêtés (scénario `pagination`, CV 0,13 et 0,19). Campagne 154 : 2 sessions sur 15
avec le même signal (CV 0,08 et 0,14), non arrêtées faute de page gardée après. Le défaut n'est pas lié aux
correctifs de furtivité.

Les défis sont servis sur l'adresse demandée (`/lab/catalogue` en 403, défi dans la page) et le PoW finit souvent
pendant l'interaction qui suit le chargement : le moteur prend donc les limites des pages sur les navigations du cadre
principal (`framenavigated`), comme les relevés de l'observateur, pas sur les branches de `_resoudre_defis`.

Le banc (modèle) rejoue les 45 triplets de durées relevés par l'observateur de l'Arena au niveau 07 sans corrélation
(campagnes 152, 154 et 156, trois premières pages de chaque passage, en ms) : tirés indépendamment (45³ débuts de
session), sans correctif puis avec. Aucun navigateur, sauf le dernier test (navigations réelles d'un Chromium).
"""

from __future__ import annotations

import itertools
import math
import random
import statistics
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.defis import duree
from wisp.defis import recaptcha as defi_recaptcha
from wisp.defis import turnstile as defi_turnstile
from wisp.defis.duree import DureesDesDefis, ReglagesDurees, coefficient_de_variation

# (PoW, Turnstile, reCAPTCHA) en ms : `duree_page_ms` des trois premiers relevés `comportement`, niveau 07scorr.
TRIPLETS_07 = [
    (5121, 8551, 5250),
    (1138, 7459, 4570),
    (2712, 7147, 4798),
    (1555, 7105, 4735),
    (2787, 9832, 4680),
    (3014, 9035, 5075),
    (2141, 5991, 4879),
    (3767, 10341, 4647),
    (3323, 11428, 5021),
    (1444, 6080, 4626),
    (1625, 5049, 4770),
    (2816, 10625, 4751),
    (950, 9341, 4590),
    (1224, 6364, 5079),
    (3091, 11473, 4685),
    (5618, 8738, 4486),
    (6076, 6000, 5251),
    (1854, 7365, 5134),
    (9713, 6309, 5728),
    (3688, 5513, 4388),
    (1611, 8460, 4742),
    (8318, 6849, 4931),
    (2143, 9688, 5129),
    (2939, 5152, 5166),
    (6496, 6315, 4977),
    (3427, 7902, 5153),
    (1440, 7153, 5345),
    (4038, 6465, 4835),
    (2607, 5734, 4991),
    (2728, 6635, 5116),
    (4717, 5999, 4904),
    (1963, 6694, 4986),
    (1647, 8164, 5468),
    (1763, 5783, 4594),
    (2395, 7049, 4908),
    (3784, 5019, 5513),
    (1106, 7064, 4921),
    (1332, 6284, 5280),
    (4336, 8977, 4866),
    (2733, 9913, 5001),
    (923, 5947, 4805),
    (1876, 10941, 4523),
    (4278, 9979, 4581),
    (1960, 8415, 4715),
    (1079, 7164, 4884),
]

POW = [t[0] / 1000 for t in TRIPLETS_07]
TURNSTILE = [t[1] / 1000 for t in TRIPLETS_07]
RECAPTCHA = [t[2] / 1000 for t in TRIPLETS_07]
SEUIL_ARENA = 0.2  # `detection.DetecteurComportement`, `duree_pages_reguliere`


def _session_corrigee(p: float, t: float, r: float, alea: random.Random) -> tuple[float, list[float]]:
    """Un début de session avec le correctif : (CV vu par l'Arena, attentes ajoutées).

    Modèle : la page PoW n'est pas réglable. Sur Turnstile et reCAPTCHA, `ecoule` est le temps passé avant l'appel (le
    widget compris) ; après l'appel restent la pause, la souris, le clic et la navigation (`queue`, 0,5 à 1,5 s, non
    vue par le module). Le minuteur du moteur (navigations) et celui de l'observateur diffèrent chacun d'au plus
    0,5 s."""
    d = DureesDesDefis(alea=alea)
    vues = [p]
    moteur = [p + alea.uniform(-0.5, 0.5)]
    attentes = []
    for mesure in (t, r):
        queue = alea.uniform(0.5, 1.5)
        ecoule = max(mesure - queue, 0.3)
        attente = d.attente(moteur, ecoule)
        attentes.append(attente)
        reelle = ecoule + attente + queue
        moteur.append(reelle + alea.uniform(-0.5, 0.5))
        vues.append(reelle + alea.uniform(-0.5, 0.5))
    return coefficient_de_variation(vues), attentes


# ── Banc (modèle) ───────────────────────────────────────────────────────────


def test_le_banc_reproduit_le_defaut_sans_correctif():
    """Sans correctif : 4 débuts réguliers sur 45 dans les campagnes ; tirés indépendamment, 6 987 des 91 125
    combinaisons (7,7 %) ont un CV sous 0,2 (le niveau 07 en arrête une dès qu'une page gardée suit)."""
    combinaisons = list(itertools.product(POW, TURNSTILE, RECAPTCHA))
    reguliers = sum(coefficient_de_variation(c) < SEUIL_ARENA for c in combinaisons)
    observes = sum(coefficient_de_variation(t) < SEUIL_ARENA for t in zip(POW, TURNSTILE, RECAPTCHA, strict=True))
    assert observes == 4
    assert reguliers == 6987


def test_avec_le_correctif_aucun_debut_de_session_regulier():
    alea = random.Random(156)
    cvs, attentes = [], []
    for _ in range(20_000):
        cv, a = _session_corrigee(alea.choice(POW), alea.choice(TURNSTILE), alea.choice(RECAPTCHA), alea)
        cvs.append(cv)
        attentes.extend(a)
    assert min(cvs) >= 0.25, f"CV minimal {min(cvs):.3f} : trop près du seuil de l'Arena (0,2)"
    # Coût : une attente moyenne courte, jamais au-delà de la borne.
    assert statistics.mean(attentes) < 2.5
    assert max(attentes) <= ReglagesDurees().attente_max_s + ReglagesDurees().hesitation_s[2] + 1e-9


def test_le_correctif_ne_cree_pas_une_autre_regularite():
    """La cible est tirée à chaque fois : les CV obtenus restent étalés, les attentes aussi."""
    alea = random.Random(7)
    cvs, attentes = [], []
    for _ in range(2_000):
        cv, a = _session_corrigee(alea.choice(POW), alea.choice(TURNSTILE), alea.choice(RECAPTCHA), alea)
        cvs.append(cv)
        attentes.extend(a)
    assert statistics.stdev(cvs) > 0.08
    assert statistics.stdev(attentes) > 0.3


# ── Règles du module ────────────────────────────────────────────────────────


def test_coefficient_de_variation():
    assert coefficient_de_variation([5.0, 5.0, 5.0]) == 0.0
    assert math.isinf(coefficient_de_variation([5.0]))
    assert coefficient_de_variation([4.717, 5.999, 4.904]) == pytest.approx(0.13, abs=0.005)  # run 37216


def test_avant_trois_durees_seulement_une_hesitation():
    """L'Arena ne juge le rythme qu'à partir de trois relevés : sur les deux premières pages, le module n'ajoute
    qu'une courte hésitation, jamais un allongement calculé."""
    reglages = ReglagesDurees()
    for graine in range(200):
        d = DureesDesDefis(alea=random.Random(graine))
        assert 0 <= d.attente([], 5.0) <= reglages.hesitation_s[2]
        assert 0 <= d.attente([5.0], 5.0) <= reglages.hesitation_s[2]


def test_troisieme_page_allongee_jusqu_a_la_cible():
    """Le cas du run 37216 : PoW 4,7 s, Turnstile 6,0 s, reCAPTCHA prêt à 4,0 s. La page est allongée jusqu'à ce que
    le CV des trois (sortie comprise) atteigne la cible tirée, au moins 0,35."""
    for graine in range(200):
        d = DureesDesDefis(alea=random.Random(graine))
        attente = d.attente([4.717, 5.999], 4.0)
        totale = 4.0 + attente + d.reglages.reste_s
        assert coefficient_de_variation([4.717, 5.999, totale]) >= d.reglages.cible_cv[0] - 1e-9
        assert 0 < attente <= d.reglages.attente_max_s + d.reglages.hesitation_s[2]


def test_pas_d_allongement_quand_le_debut_est_deja_disperse():
    """Le cas du run 37226 (réussi) : PoW 0,9 s, Turnstile 5,9 s, reCAPTCHA 4,8 s : CV 0,68, aucune attente calculée."""
    for graine in range(200):
        d = DureesDesDefis(alea=random.Random(graine))
        assert d.attente([0.923, 5.947], 4.0) <= d.reglages.hesitation_s[2]


def test_cible_hors_d_atteinte_prend_le_meilleur_des_deux_bouts():
    """Si la borne d'attente ne suffit pas et que le CV est bas, la page prend la durée (minimale ou maximale) au
    meilleur CV, sans boucle sans fin."""
    reglages = ReglagesDurees(attente_max_s=1.0)
    d = DureesDesDefis(reglages, alea=random.Random(1))
    attente = d.attente([10.0, 10.0], 9.0)
    assert 0 <= attente <= 1.0 + reglages.hesitation_s[2]


def test_longue_session_deja_dispersee_pas_d_attente_inutile():
    """Défi revenu en pleine récolte : 400 pages au CV de 0,32, sous la cible mais au-dessus du plancher. Une
    page de plus n'y change presque rien : seulement l'hésitation, pas 15 s d'attente pour rien."""
    alea = random.Random(83)
    pages = [max(0.5, alea.gauss(7.0, 2.25)) for _ in range(400)]
    assert 0.3 <= coefficient_de_variation(pages) < 0.35
    for graine in range(50):
        d = DureesDesDefis(alea=random.Random(graine))
        assert d.attente(pages, 5.0) <= d.reglages.hesitation_s[2]


def test_les_durees_nulles_sont_ignorees():
    d = DureesDesDefis(alea=random.Random(3))
    assert d.attente([0.0, -1.0], 5.0) <= d.reglages.hesitation_s[2]


# ── Crochet `avant_envoi` des solveurs ──────────────────────────────────────


class _PageTurnstile:
    """Page factice : le jeton est prêt tout de suite ; après le clic, la page de défi a disparu."""

    def __init__(self, journal: list[str]) -> None:
        self.journal = journal
        self.clique = False

    def evaluate(self, js: str):
        if "turnstile-etat" in js:
            return "Réponse reçue"
        return "" if self.clique else "turnstile"

    def eval_on_selector_all(self, *_):
        return []

    def query_selector(self, _selecteur):
        page = self

        class _Bouton:
            def click(self_inner):
                page.journal.append("clic")
                page.clique = True

        return _Bouton()


def test_turnstile_appelle_avant_envoi_apres_le_jeton_et_avant_le_clic(monkeypatch):
    monkeypatch.setattr(defi_turnstile.time, "sleep", lambda _s: None)
    journal: list[str] = []
    page = _PageTurnstile(journal)
    assert defi_turnstile.resoudre(page, None, avant_envoi=lambda: journal.append("attente")) is True
    assert journal == ["attente", "clic"]


def test_turnstile_sans_crochet_inchange(monkeypatch):
    monkeypatch.setattr(defi_turnstile.time, "sleep", lambda _s: None)
    journal: list[str] = []
    assert defi_turnstile.resoudre(_PageTurnstile(journal), None) is True
    assert journal == ["clic"]


class _PageRecaptcha:
    def __init__(self, journal: list[str]) -> None:
        self.journal = journal
        page = self

        class _Case:
            def bounding_box(self_inner):
                return None

            def click(self_inner):
                page.journal.append("case")

        class _Cadre:
            url = "https://www.google.com/recaptcha/api2/anchor"

            def wait_for_selector(self_inner, *_a, **_k):
                return _Case()

        self.frames = [_Cadre()]

    def wait_for_selector(self, *_a, **_k):
        return True

    def eval_on_selector_all(self, *_):
        return ["jeton"] if "case" in self.journal else []

    def click(self, _selecteur):
        self.journal.append("envoi")

    def wait_for_url(self, *_a, **_k):
        return None


def test_recaptcha_appelle_avant_envoi_apres_le_jeton_et_avant_l_envoi(monkeypatch):
    monkeypatch.setattr(defi_recaptcha.time, "sleep", lambda _s: None)
    journal: list[str] = []
    page = _PageRecaptcha(journal)
    assert defi_recaptcha.resoudre(page, None, avant_envoi=lambda: journal.append("attente")) is True
    assert journal == ["case", "attente", "envoi"]


# ── Câblage dans le moteur ──────────────────────────────────────────────────


def _pilote_factice(monkeypatch, url: str):
    from wisp import moteur as moteur_mod
    from wisp.base import MesuresSession
    from wisp.moteur import DriverWisp

    monkeypatch.delenv("WISP_PROXY", raising=False)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True})
    pilote.mesures = MesuresSession()
    pilote.mesures.details["defis_resolus"] = []
    attentes: list[float] = []  # secondes attendues par `page.wait_for_timeout` (la page reste vivante)
    page = types.SimpleNamespace(
        url=url,
        evaluate=lambda _js: "",
        wait_for_load_state=lambda *_a, **_k: None,
        wait_for_timeout=lambda ms: attentes.append(ms / 1000),
    )
    pilote._page = page
    monkeypatch.setattr(moteur_mod.defi_google_consent, "est_page_consentement", lambda _p: False)
    monkeypatch.setattr(moteur_mod.defi_cloudflare, "est_page_defi", lambda _p: False)
    monkeypatch.setattr(moteur_mod.tempo, "pause_reflexion", lambda *a, **k: None)
    monkeypatch.setattr(
        moteur_mod.time, "sleep", lambda _s: pytest.fail("time.sleep bloquerait les requêtes de la page")
    )
    return pilote, page, attentes, moteur_mod


def test_le_cas_reel_turnstile_vu_en_premier_compte_le_pow_par_les_navigations(monkeypatch):
    """Le PoW a fini pendant l'interaction : `_resoudre_defis` voit d'abord Turnstile (même adresse). Les navigations
    donnent quand même les deux pages déjà quittées (PoW 4,7 s, Turnstile 6,0 s) : sur reCAPTCHA, prêt à 4,0 s, la
    page est allongée jusqu'à la cible."""
    pilote, page, attentes, moteur_mod = _pilote_factice(monkeypatch, "http://127.0.0.1/lab/catalogue")
    maintenant = time.time()
    # Navigations : PoW, Turnstile, puis reCAPTCHA (arrivé il y a 4,0 s), toutes sur /lab/catalogue.
    pilote._debuts_pages = [maintenant - 14.7, maintenant - 10.0, maintenant - 4.0]
    arena = iter(["turnstile", "recaptcha", ""])
    page.evaluate = lambda _js: next(arena, "")

    def faux_turnstile(p, souris=None, avant_envoi=None):
        return True  # l'attente de Turnstile n'est pas regardée ici

    def faux_recaptcha(p, souris=None, avant_envoi=None):
        avant_envoi()
        return True

    monkeypatch.setattr(moteur_mod.defi_turnstile, "resoudre", faux_turnstile)
    monkeypatch.setattr(moteur_mod.defi_recaptcha, "resoudre", faux_recaptcha)
    pilote._resoudre_defis()

    assert pilote.mesures.details["defis_resolus"] == ["turnstile_test", "recaptcha_test"]
    (attente,) = attentes
    totale = 4.0 + attente + pilote._durees_defis.reglages.reste_s
    assert coefficient_de_variation([4.7, 6.0, totale]) >= pilote._durees_defis.reglages.cible_cv[0] - 0.01
    assert pilote.mesures.details["attentes_defis_s"] == [pytest.approx(attente, abs=0.01)]


def test_sans_navigation_notee_seulement_une_hesitation(monkeypatch):
    pilote, page, attentes, moteur_mod = _pilote_factice(monkeypatch, "http://127.0.0.1/lab/recaptcha?retour=/")

    def faux_recaptcha(p, souris=None, avant_envoi=None):
        avant_envoi()
        p.url = "http://127.0.0.1/lab/catalogue"
        return True

    monkeypatch.setattr(moteur_mod.defi_recaptcha, "resoudre", faux_recaptcha)
    pilote._resoudre_defis()
    assert pilote.mesures.details["defis_resolus"] == ["recaptcha_test"]
    (attente,) = attentes
    assert attente <= pilote._durees_defis.reglages.hesitation_s[2]


def _reponse(debut_ms: float, *, navigation=True, cadre_principal=True, redirection=False):
    principal = types.SimpleNamespace(parent_frame=None)
    cadre = principal if cadre_principal else types.SimpleNamespace(parent_frame=principal)
    requete = types.SimpleNamespace(
        is_navigation_request=lambda: navigation,
        redirected_from=object() if redirection else None,
        frame=cadre,
        timing={"startTime": debut_ms},
    )
    return types.SimpleNamespace(request=requete)


def test_seules_les_navigations_du_cadre_principal_comptent(monkeypatch):
    """Une page = une navigation du cadre principal, à l'heure de départ donnée par le navigateur. Ne comptent pas :
    une ressource, la navigation d'un cadre (widget Turnstile ou reCAPTCHA), l'étape suivante d'une redirection (le GET
    après le 303 d'un formulaire)."""
    pilote, *_ = _pilote_factice(monkeypatch, "http://127.0.0.1/")
    pilote._noter_navigation(_reponse(1_000_000.0))
    pilote._noter_navigation(_reponse(1_000_300.0, navigation=False))
    pilote._noter_navigation(_reponse(1_000_500.0, cadre_principal=False))
    pilote._noter_navigation(_reponse(1_004_700.0))
    pilote._noter_navigation(_reponse(1_004_700.0, redirection=True))
    assert pilote._debuts_pages == [1000.0, 1004.7]


def test_une_reponse_illisible_n_est_pas_une_page(monkeypatch):
    pilote, *_ = _pilote_factice(monkeypatch, "http://127.0.0.1/")

    class _Detachee:
        @property
        def request(self):
            raise RuntimeError("cadre détaché")

    pilote._noter_navigation(_Detachee())
    assert pilote._debuts_pages == []


def test_une_nouvelle_visite_oublie_les_pages(monkeypatch):
    pilote, *_ = _pilote_factice(monkeypatch, "http://127.0.0.1/")
    pilote._debuts_pages = [1.0, 2.0]
    pilote._nouvelle_visite()
    assert pilote._debuts_pages == []


def test_configuration_declare_la_duree_des_pages_de_defi(monkeypatch):
    from wisp.moteur import DriverWisp

    monkeypatch.delenv("WISP_PROXY", raising=False)
    assert DriverWisp(("127.0.0.1",), {"headless": True}).configuration()["duree_pages_defi"] == "dispersee"
    sans = DriverWisp(("127.0.0.1",), {"headless": True, "resoudre_defis": False}).configuration()
    assert sans["duree_pages_defi"] is None


def test_le_module_n_importe_aucun_navigateur():
    assert not hasattr(duree, "sync_playwright")


# ── Navigations réelles (Chromium) ─────────────────────────────────────────

# Trois documents sur la même adresse, comme les défis de l'Arena servis sur `/lab/catalogue` : le premier se remplace
# lui-même (`location.replace`, comme le PoW), le deuxième envoie un formulaire (POST, réponse 303 vers la même
# adresse, comme Turnstile et reCAPTCHA), le troisième reste.
PAGES_A = (
    b"<!doctype html><html><body><script>setTimeout(() => location.replace('/a'), 700)</script></body></html>",
    b"<!doctype html><html><body><form method='post' action='/envoi'></form>"
    b"<script>setTimeout(() => document.forms[0].submit(), 700)</script></body></html>",
    b"<!doctype html><html><body>fin</body></html>",
)


class _Site(BaseHTTPRequestHandler):
    passages = 0  # GET /a reçus : le serveur choisit le document

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        if self.path != "/a":
            self.send_error(404)
            return
        corps = PAGES_A[min(type(self).passages, len(PAGES_A) - 1)]
        type(self).passages += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)

    def do_POST(self):  # noqa: N802
        self.send_response(303)
        self.send_header("Location", "/a")
        self.end_headers()


@pytest.mark.integration
def test_chaque_document_sur_la_meme_adresse_est_une_page():
    """Trois documents, 0,7 s chacun, sur la même adresse : trois pages, aux heures de départ données par le
    navigateur (l'événement, lui, n'est traité qu'au prochain appel)."""
    from wisp.moteur import DriverWisp

    _Site.passages = 0
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "resoudre_defis": False, "interaction_post_page": False})
    pilote.hotes_navigation = ("127.0.0.1",)
    try:
        pilote.open()
        pilote.start_session()
        pilote.navigate(f"http://127.0.0.1:{serveur.server_port}/a")
        # Le moteur filtre chaque requête (`route`) : sans appel au navigateur (un `time.sleep`), la navigation attend
        # le script. `wait_for_timeout` la laisse passer, comme les appels fréquents du moteur.
        pilote._page.wait_for_timeout(3000)
        debuts = list(pilote._debuts_pages)
        pilote.close_session()
    finally:
        pilote.close()
        serveur.shutdown()
    assert len(debuts) == 3, f"navigations du cadre principal : {len(debuts)}"
    for debut, fin in itertools.pairwise(debuts):
        assert 0.6 < fin - debut < 1.5, f"écart {fin - debut:.2f} s (attendu environ 0,7 s)"
