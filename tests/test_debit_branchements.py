"""Le débit adaptatif là où le moteur retente : client HTTP rapide (faux serveur local), parcours (faux moteur),
navigation du pilote. Horloge simulée : aucun test n'attend vraiment."""

from __future__ import annotations

import random
import threading
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from wisp.moteur import DriverWisp
from wisp.parcours import ATTENTE_RETRY_MAX_S, Options, Parcours, Reponse
from wisp.rapide import MoteurRapide, recuperer
from wisp.recettes import lire_texte
from wisp.rythme import DebitHote

MURALE0 = 1_800_000_000.0


class Horloge:
    def __init__(self):
        self.t = 1000.0
        self.pauses: list[float] = []

    def __call__(self):
        return self.t

    def murale(self):
        return MURALE0 + (self.t - 1000.0)

    def dormir(self, secondes):
        self.pauses.append(secondes)
        self.t += secondes


@pytest.fixture
def serveur():
    """Faux serveur 127.0.0.1 : une liste de réponses scriptées (statut, en-têtes), puis 200. Il note l'instant (horloge
    simulée) de chaque requête reçue."""
    h = Horloge()
    etat = SimpleNamespace(scenario=[], recues=[], horloge=h)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            etat.recues.append(h())
            if etat.scenario:
                statut, entetes = etat.scenario.pop(0)
                entetes = {k: (v(h) if callable(v) else v) for k, v in entetes.items()}
            else:
                statut, entetes = 200, {}
            corps = b"<html><body><p>bonjour</p></body></html>" if statut == 200 else b"<html><body>non</body></html>"
            self.send_response(statut)
            for cle, valeur in entetes.items():
                self.send_header(cle, valeur)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fil = threading.Thread(target=httpd.serve_forever, daemon=True)
    fil.start()
    etat.url = f"http://127.0.0.1:{httpd.server_address[1]}/a"
    yield etat
    httpd.shutdown()
    httpd.server_close()


def debit(h):
    return DebitHote(horloge=h, horloge_murale=h.murale, alea=random.Random(2))


# --- Client HTTP rapide -------------------------------------------------------------------------


def test_rapide_aucune_requete_avant_l_echeance_retry_after_en_secondes(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {"Retry-After": "30"})]
    analyse = recuperer(serveur.url, hotes=("127.0.0.1",), debit=debit(h), dormir=h.dormir)
    assert len(serveur.recues) == 2
    assert serveur.recues[1] - serveur.recues[0] >= 30  # rien n'est parti avant l'échéance
    assert "bonjour" in analyse.texte() if hasattr(analyse, "texte") else True


def test_rapide_aucune_requete_avant_l_echeance_retry_after_en_date(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {"Retry-After": lambda hor: formatdate(hor.murale() + 30, usegmt=True)})]
    recuperer(serveur.url, hotes=("127.0.0.1",), debit=debit(h), dormir=h.dormir)
    assert len(serveur.recues) == 2
    assert serveur.recues[1] - serveur.recues[0] >= 29.999


def test_rapide_backoff_croissant_sur_des_429_consecutifs(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {})] * 3
    recuperer(serveur.url, hotes=("127.0.0.1",), debit=debit(h), dormir=h.dormir, essais_limite=3)
    ecarts = [b - a for a, b in zip(serveur.recues, serveur.recues[1:], strict=False)]
    assert len(serveur.recues) == 4
    assert ecarts[0] >= 2 and ecarts[1] >= 4 and ecarts[2] >= 8  # base × 2^n


def test_rapide_les_essais_sont_bornes_puis_la_reponse_est_rendue(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {})] * 10
    recuperer(serveur.url, hotes=("127.0.0.1",), debit=debit(h), dormir=h.dormir, essais_limite=2)
    assert len(serveur.recues) == 3


def test_rapide_sans_debit_rien_ne_change(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {"Retry-After": "30"})]
    recuperer(serveur.url, hotes=("127.0.0.1",), dormir=h.dormir)
    assert len(serveur.recues) == 1 and h.pauses == []


def test_rapide_un_retry_after_trop_long_n_est_pas_attendu(serveur):
    h = serveur.horloge
    serveur.scenario = [(429, {"Retry-After": "7200"})]
    recuperer(serveur.url, hotes=("127.0.0.1",), debit=debit(h), dormir=h.dormir)
    assert len(serveur.recues) == 1 and h.pauses == []


def test_le_moteur_rapide_lit_statut_et_en_tetes_sans_suivre_les_redirections(serveur):
    serveur.scenario = [(302, {"Location": "/ailleurs"}), (429, {"Retry-After": "7"})]
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    try:
        r1 = moteur.lire(serveur.url)
        r2 = moteur.lire(serveur.url)
        r3 = moteur.lire(serveur.url)
    finally:
        moteur.fermer()
    assert (r1.statut, r1.location) == (302, "/ailleurs")
    assert r2.statut == 429 and r2.entetes["retry-after"] == "7"
    assert r3.statut == 200 and "bonjour" in r3.html and moteur.description()["nom"] == "rapide"


# --- Parcours -----------------------------------------------------------------------------------

TEXTE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a', type: p}]
pages: {p: {url: '^/a$'}}
"""


class MoteurScenario:
    nom = "scenario"

    def __init__(self, horloge, reponses, identite=None, reessaie=None):
        self.h, self.reponses, self.instants = horloge, list(reponses), []
        self.identite = identite
        if reessaie is not None:
            self.reessaie_les_limites = reessaie

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def relire(self):
        return None

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.instants.append(self.h())
        statut, entetes = self.reponses.pop(0) if self.reponses else (200, {})
        entetes = {k: (v(self.h) if callable(v) else v) for k, v in entetes.items()}
        return Reponse(statut, adresse, "<html><body><p>ok</p></body></html>", 1.0, None, entetes)


def lancer(tmp_path, moteur, h):
    parcours = Parcours(
        lire_texte(TEXTE),
        TEXTE,
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        Options(ignorer_robots=True),
        ecran=lambda _m: None,
        horloge=h,
        dormir=h.dormir,
        alea=random.Random(1),
        murale=h.murale,
    )
    return parcours.lancer()


def test_parcours_un_429_avec_retry_after_attend_l_echeance_puis_relit(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {"Retry-After": "30"})])
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 0 and len(moteur.instants) == 2
    assert moteur.instants[1] - moteur.instants[0] >= 30
    assert bilan.resume["debit"]["exemple.test"]["blocages_total"] == 1


def test_parcours_retry_after_en_date(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(503, {"retry-after": lambda hor: formatdate(hor.murale() + 45, usegmt=True)})])
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 0 and moteur.instants[1] - moteur.instants[0] >= 44.999


def test_parcours_backoff_croissant_sur_des_blocages_consecutifs(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {"Retry-After": "1"}), (429, {"Retry-After": "1"})])
    bilan = lancer(tmp_path, moteur, h)
    ecarts = [b - a for a, b in zip(moteur.instants, moteur.instants[1:], strict=False)]
    assert bilan.code == 0 and len(ecarts) == 2
    assert ecarts[0] >= 2 and ecarts[1] >= 4  # plus que le Retry-After : base × 2^n


def test_parcours_un_retry_after_trop_long_arrete_la_passe_sans_attendre(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {"Retry-After": str(int(ATTENTE_RETRY_MAX_S) + 1000)})])
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 3 and bilan.arret["signe"] == "statut" and len(moteur.instants) == 1
    assert h.pauses == []
    assert bilan.resume["debit"]["exemple.test"]["retry_after_s"] == ATTENTE_RETRY_MAX_S + 1000


def test_parcours_sans_retry_after_un_429_arrete_comme_avant(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {})])
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 3 and len(moteur.instants) == 1 and h.pauses == []


def test_parcours_une_identite_qui_revient_ne_reessaie_jamais(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {"Retry-After": "30"})], identite=SimpleNamespace(marquer=lambda *a, **k: None))
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 3 and len(moteur.instants) == 1


def test_parcours_une_seule_couche_possede_les_429(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(429, {"Retry-After": "30"})], reessaie=True)  # le pilote retente lui-même
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 3 and len(moteur.instants) == 1


def test_parcours_les_erreurs_serveur_gardent_leur_attente_d_avant(tmp_path):
    h = Horloge()
    moteur = MoteurScenario(h, [(502, {}), (502, {})])
    bilan = lancer(tmp_path, moteur, h)
    assert bilan.code == 0 and len(moteur.instants) == 3
    assert [round(p, 1) for p in h.pauses if p] == pytest.approx([0.5, 1.0], abs=0.35)


def test_parcours_sans_blocage_le_compte_rendu_n_a_pas_de_blocage(tmp_path):
    h = Horloge()
    bilan = lancer(tmp_path, MoteurScenario(h, []), h)
    assert bilan.code == 0 and bilan.resume["debit"]["exemple.test"]["blocages_total"] == 0


# --- Navigation du pilote -----------------------------------------------------------------------


def test_backoff_du_pilote_obeit_au_retry_after_et_garde_son_plafond_sinon():
    assert DriverWisp._backoff(0) < 1.0
    assert DriverWisp._backoff(10) <= 8.3
    assert DriverWisp._backoff(0, retry_after=20.0) >= 20.0


class _Reponse:
    def __init__(self, status, entetes=None):
        self.status, self.headers = status, entetes or {}


class _Page:
    def __init__(self, reponses):
        self.reponses, self.appels = list(reponses), 0

    def goto(self, url, wait_until):
        self.appels += 1
        return self.reponses.pop(0)


def _pilote(reponses, essais=3):
    pilote = object.__new__(DriverWisp)
    pilote._nb_essais = essais
    pilote._page = _Page(reponses)
    pilote.mesures = SimpleNamespace(details={"navigations_retentees": 0})
    return pilote


def test_navigation_attend_le_retry_after_avant_de_retenter(monkeypatch):
    pauses = []
    monkeypatch.setattr("wisp.moteur.time.sleep", pauses.append)
    pilote = _pilote([_Reponse(429, {"retry-after": "12"}), _Reponse(200)])
    assert pilote._naviguer_avec_essais("http://x/", "load").status == 200
    assert pilote._page.appels == 2 and pauses and pauses[0] >= 12


def test_navigation_ne_dort_pas_pour_un_retry_after_trop_long(monkeypatch):
    pauses = []
    monkeypatch.setattr("wisp.moteur.time.sleep", pauses.append)
    pilote = _pilote([_Reponse(429, {"retry-after": "7200"}), _Reponse(200)])
    assert pilote._naviguer_avec_essais("http://x/", "load").status == 429
    assert pilote._page.appels == 1 and pauses == []


def test_navigation_sans_retry_after_garde_le_backoff_d_avant(monkeypatch):
    pauses = []
    monkeypatch.setattr("wisp.moteur.time.sleep", pauses.append)
    pilote = _pilote([_Reponse(503), _Reponse(200)])
    assert pilote._naviguer_avec_essais("http://x/", "load").status == 200
    assert 0.5 <= pauses[0] <= 0.9
