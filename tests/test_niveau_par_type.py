"""Niveau par type de page : le cran atteint ne verrouille plus toute la passe quand la montée vient d'un contenu vide.

Un site dont seule la liste a besoin de JavaScript : lire « 1 liste puis 20 fiches » faisait monter au navigateur dès la
liste, puis lire les 20 fiches au navigateur aussi (21 lectures), alors que lire les fiches d'abord n'en coûtait qu'une.
Désormais une montée due à un `vide`, sans protection vue sur l'hôte (ni défi, ni refus, ni limite, ni fournisseur),
ne vaut que pour le type de page qui l'a causée. Dès qu'une protection est vue, le verrou global d'avant revient.

Faux site local (HTTP réel pour le cran rapide ; le cran navigateur est un faux qui lit la page « rendue »).
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_escalade import BONNE, DEFI_CLOUDFLARE, Cran, lire

from wisp.escalade import MoteurAuto, moteur_auto_de
from wisp.parcours import Reponse
from wisp.recettes import lire_texte
from wisp.reglages import Reglages

TEXTE = "Résultats, filtres et pagination du site. " * 12
COQUILLE = "<html><head><title>x</title></head><body><div id='app'></div><script src='/a.js'></script></body></html>"
FICHES = 20


def _liste(rendue: bool) -> str:
    cartes = "".join(f"<div class='carte'>{TEXTE}</div>" for _ in range(3))
    return f"<html><body><main>{cartes}</main></body></html>" if rendue else COQUILLE


def _fiche() -> str:
    return f"<html><body><article class='fiche'><h1>Fiche</h1><p>{TEXTE}</p></article></body></html>"


class Site:
    """`/liste/N` : coquille vide, les cartes viennent de JavaScript (`?rendu=1`) ; `/fiche/N` : complète dès le HTTP.
    `defi_sur_fiches` : les fiches répondent un défi au cran HTTP (une protection)."""

    def __init__(self) -> None:
        self.requetes: list[str] = []
        self.defi_sur_fiches = False
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                site.requetes.append(self.path)
                statut, corps = 200, ""
                if self.path.startswith("/liste/"):
                    corps = _liste("rendu=1" in self.path)
                elif site.defi_sur_fiches and "rendu=1" not in self.path:
                    statut, corps = 403, DEFI_CLOUDFLARE
                else:
                    corps = _fiche()
                brut = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(brut)))
                self.end_headers()
                self.wfile.write(brut)

            def log_message(self, *args) -> None:
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()

    def adresses(self, ordre: str) -> list[str]:
        base = f"http://127.0.0.1:{self.port}"
        liste, fiches = [f"{base}/liste/1"], [f"{base}/fiche/{n}" for n in range(FICHES)]
        return liste + fiches if ordre == "liste-d-abord" else fiches + liste


@pytest.fixture
def site():
    s = Site()
    yield s
    s.fermer()


class FauxNavigateur:
    nom = "navigateur"
    identite = None

    def __init__(self, rapide) -> None:
        self._rapide = rapide
        self.lectures: list[str] = []

    def ouvrir(self) -> None: ...
    def fermer(self) -> None: ...
    def relire(self) -> None:
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str, conditionnel=None) -> Reponse:
        self.lectures.append(adresse)
        return self._rapide.lire(f"{adresse}{'&' if '?' in adresse else '?'}rendu=1")


def recette(port: int, extra: str = ""):
    return lire_texte(f"""
recette: 1
nom: essai
autorisation: "essai local"
moteur: auto
hotes: [127.0.0.1]
{extra}
depart:
  - {{url: 'http://127.0.0.1:{port}/liste/1', type: liste}}
pages:
  liste: {{url: '^/liste/\\d+$', requis: ".carte"}}
  fiche: {{url: '^/fiche/\\d+$', requis: ".fiche"}}
""")


def moteur(site: Site, extra: str = "") -> tuple[MoteurAuto, FauxNavigateur]:
    auto = moteur_auto_de(recette(site.port, extra), Reglages(hotes_autorises=("*",)))
    rapide = auto.creer("rapide")
    nav = FauxNavigateur(rapide)
    auto._usines = [("rapide", lambda: rapide), ("navigateur", lambda: nav)]
    return auto, nav


@pytest.mark.parametrize("ordre", ["liste-d-abord", "fiches-d-abord"])
def test_une_liste_js_et_vingt_fiches_se_lisent_avec_une_seule_lecture_navigateur(site, ordre):
    auto, nav = moteur(site)
    auto.ouvrir()
    for adresse in site.adresses(ordre):
        auto.lire(adresse)
    bilan = auto.bilan_escalade()
    assert len(nav.lectures) == 1 and nav.lectures[0].endswith("/liste/1")  # avant : 21 (liste d'abord)
    assert bilan["lectures_par_niveau"]["navigateur"] == 1
    assert bilan["pages_par_niveau"] == {"rapide": FICHES, "navigateur": 1}
    assert bilan["niveau_atteint"] == "navigateur" and len(bilan["montees"]) == 1
    auto.fermer()


def test_la_page_de_la_liste_est_bien_rendue_par_le_navigateur(site):
    auto, _ = moteur(site)
    auto.ouvrir()
    reponse = auto.lire(site.adresses("liste-d-abord")[0])
    assert "carte" in reponse.html


def test_sans_la_cle_le_verrou_global_d_avant_reste_la_regle(site):
    auto, nav = moteur(site, "niveau_par_type: false")
    auto.ouvrir()
    for adresse in site.adresses("liste-d-abord"):
        auto.lire(adresse)
    assert len(nav.lectures) == FICHES + 1


def test_une_protection_vue_garde_le_verrou_global(site):
    """Un défi sur les fiches au cran HTTP : la montée n'est pas un simple contenu vide, tout l'hôte reste au navigateur
    (mélanger HTTP et Chrome sur un hôte protégé est ce qui fait échouer `auto`)."""
    site.defi_sur_fiches = True
    auto, nav = moteur(site)
    auto.ouvrir()
    adresses = site.adresses("liste-d-abord")
    for adresse in adresses:
        auto.lire(adresse)
    bilan = auto.bilan_escalade()
    assert len(nav.lectures) == len(adresses)  # liste (vide) puis fiches (défi, puis verrou) : tout au navigateur
    rapide_apres_defi = [r for r in site.requetes if "rendu=1" not in r and "/fiche/" in r]
    assert len(rapide_apres_defi) == 1  # une seule fiche tentée au cran HTTP : le défi a verrouillé la passe
    assert bilan["niveau_atteint"] == "navigateur"


def test_une_protection_vue_apres_une_montee_par_type_verrouille_aussi(site):
    """La liste monte seule (vide) ; une fiche reçoit ensuite un défi : le verrou revient, le reste va au navigateur."""
    auto, nav = moteur(site)
    auto.ouvrir()
    base = f"http://127.0.0.1:{site.port}"
    auto.lire(f"{base}/liste/1")
    auto.lire(f"{base}/fiche/0")
    assert len(nav.lectures) == 1
    site.defi_sur_fiches = True
    auto.lire(f"{base}/fiche/1")  # défi au cran HTTP, monte
    avant = len(nav.lectures)
    auto.lire(f"{base}/fiche/2")
    assert len(nav.lectures) == avant + 1  # verrou : plus de HTTP


def test_les_crans_a_faux_moteurs_un_defi_au_premier_cran_verrouille_toujours():
    """Même contrat qu'avant avec de faux crans : un défi fait monter, le cran atteint est gardé pour tous les types."""
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    usines = [(c.nom, (lambda c=c: c)) for c in (rapide, nav)]
    moteur_faux = MoteurAuto(usines, attendu_de=lambda a: [".annonce"], type_de=lambda a: "p" if "/a" in a else "q")
    lire(moteur_faux, "http://exemple.test/a", "http://exemple.test/b", "http://exemple.test/a")
    assert len(rapide.lectures) == 1 and len(nav.lectures) == 3


def test_la_cle_se_lit_dans_la_recette():
    assert recette(1).niveau_par_type is True
    assert recette(1, "niveau_par_type: false").niveau_par_type is False
