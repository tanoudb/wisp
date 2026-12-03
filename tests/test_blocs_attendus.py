"""Blocs attendus : une page « conforme » sans aucun enregistrement fait monter d'un cran.

Un type de page dont les enregistrements se lisent dans des blocs répétés (`similaires`, `lignes`) peut avoir son
conteneur `requis` dans le HTML statique et ses blocs remplis par JavaScript : le cran HTTP le juge `ok`, la page est
lue à 0 enregistrement, sans alerte. Le moteur `auto` regarde donc aussi les blocs : s'il n'y en a aucun et que ce type
n'en a jamais donné dans la passe, c'est un `vide` et le cran monte.

Faux site local (HTTP réel pour le cran rapide ; le cran navigateur est un faux qui lit la page « rendue » du même
site).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp.blocage import juger
from wisp.escalade import MoteurAuto, moteur_auto_de
from wisp.parcours import Reponse
from wisp.recettes import extraire, lire_texte
from wisp.reglages import Reglages

DOSSIER = Path(__file__).parent / "corpus_blocage"
MANIFESTE = json.loads((DOSSIER / "manifeste.json").read_text(encoding="utf-8"))

TEXTE = "Résultats de recherche, filtres et pagination du site. " * 10


def page(cartes: int) -> str:
    blocs = "".join(f"<div class='carte'><h2>Annonce {n}</h2></div>" for n in range(cartes))
    haut, bas = f"<header>{TEXTE}</header>", f"<footer>{TEXTE}</footer>"
    return f"<html><body>{haut}<main id='resultats'>{blocs}</main>{bas}</body></html>"


class Site:
    """`/liste/N` : conteneur statique, cartes absentes du HTML (JavaScript) ; `?rendu=1` : la page avec ses cartes ;
    `/vide/N` : une vraie liste vide (aucune carte, même rendue)."""

    def __init__(self) -> None:
        self.requetes: list[str] = []
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                site.requetes.append(self.path)
                rendu = "rendu=1" in self.path
                cartes = 5 if rendu and self.path.startswith("/liste/") else 0
                corps = page(cartes).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


@pytest.fixture
def site():
    s = Site()
    yield s
    s.fermer()


def recette(port: int, regle: str = 'similaires: "div.carte"'):
    return lire_texte(f"""
recette: 1
nom: essai
autorisation: "essai local"
moteur: auto
hotes: [127.0.0.1]
depart:
  - {{url: 'http://127.0.0.1:{port}/liste/1', type: liste}}
pages:
  liste:
    url: '^/(liste|vide)/\\d+'
    requis: "main#resultats"
    enregistrements:
      - collection: annonces
        {regle}
        cle: titre
        champs:
          titre: "h2"
""")


class FauxNavigateur:
    """Le cran navigateur : relit la même adresse avec `?rendu=1` (ce que JavaScript aurait rempli)."""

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
        sep = "&" if "?" in adresse else "?"
        return self._rapide.lire(f"{adresse}{sep}rendu=1")


def moteur(site: Site, **options) -> tuple[MoteurAuto, FauxNavigateur]:
    r = recette(site.port, **options)
    auto = moteur_auto_de(r, Reglages(hotes_autorises=("*",)))
    rapide = auto.creer("rapide")
    rapide.ouvrir()
    nav = FauxNavigateur(rapide)
    auto._usines = [("rapide", lambda: rapide), ("navigateur", lambda: nav)]
    auto._ouverts.clear()
    auto._niveau = 0
    return auto, nav


def enregistrements(adresse: str, reponse: Reponse, **options) -> int:
    r = recette(int(adresse.split(":")[2].split("/")[0]), **options)
    return len(extraire(r, reponse.html, adresse, "liste").enregistrements)


def test_une_page_conforme_sans_enregistrement_fait_monter_et_donne_des_enregistrements(site):
    auto, nav = moteur(site)
    adresse = f"http://127.0.0.1:{site.port}/liste/1"
    auto.ouvrir()
    reponse = auto.lire(adresse)
    assert enregistrements(adresse, reponse) == 5  # avant la reprise : 0, verdict `ok`
    bilan = auto.bilan_escalade()
    assert bilan["niveau_atteint"] == "navigateur" and nav.lectures == [adresse]
    montee = bilan["montees"][0]
    assert montee["verdict"] == "vide" and "div.carte" in montee["motif"]


def test_un_type_qui_a_deja_donne_des_blocs_ne_fait_plus_monter(site):
    """La dernière page d'une liste, ou une recherche sans résultat, est vide pour de bon : pas de montée."""
    auto, nav = moteur(site)
    auto.ouvrir()
    # le cran rapide ne voit jamais de cartes ici ; on simule un type déjà vu avec des blocs
    auto._types_avec_blocs.add("liste")
    auto.lire(f"http://127.0.0.1:{site.port}/liste/2")
    assert auto.bilan_escalade()["montees"] == [] and not nav.lectures


def test_une_vraie_liste_vide_ne_fait_monter_qu_une_fois(site):
    """Après la montée, si le cran suivant ne voit pas de bloc non plus, la liste est vide : on la garde, et les pages
    suivantes de ce type ne refont pas monter."""
    auto, nav = moteur(site)
    auto.ouvrir()
    reponse = auto.lire(f"http://127.0.0.1:{site.port}/vide/1")
    assert reponse.statut == 200
    assert len(auto.bilan_escalade()["montees"]) == 1
    auto.lire(f"http://127.0.0.1:{site.port}/vide/2")
    assert len(auto.bilan_escalade()["montees"]) == 1


def test_une_regle_sans_blocs_ne_change_rien(site):
    """Un enregistrement par page (ni `similaires` ni `lignes`) : aucune lecture des blocs, aucune montée."""
    auto, nav = moteur(site, regle="")
    auto.ouvrir()
    auto.lire(f"http://127.0.0.1:{site.port}/liste/1")
    assert auto.bilan_escalade()["montees"] == [] and not nav.lectures


def test_les_blocs_declares_par_la_recette():
    r = recette(1)
    auto = moteur_auto_de(r, Reglages(hotes_autorises=("*",)))
    assert auto._blocs_de("http://127.0.0.1:1/liste/1") == ("liste", "div.carte")
    r_lignes = recette(1, regle='lignes: "table tr.annonce"')
    auto = moteur_auto_de(r_lignes, Reglages(hotes_autorises=("*",)))
    assert auto._blocs_de("http://127.0.0.1:1/liste/1") == ("liste", "table tr.annonce")


def test_aucune_montee_en_trop_sur_le_corpus_de_blocage():
    """Les 63 pages du corpus : le contrôle des blocs ne touche que les pages jugées `ok` ; les verdicts ne changent
    pas, et une page normale qui porte son contenu attendu ne devient jamais `vide` (ses blocs sont là)."""
    from wisp.escalade import verdict_des_blocs

    assert len(MANIFESTE) == 63
    en_trop = []
    for nom, m in MANIFESTE.items():
        html = (DOSSIER / nom).read_text(encoding="utf-8")
        verdict = juger(m["statut"], m["entetes"], html, attendu=m.get("attendu"), integrite=m["integrite"])
        attendu = m.get("attendu")
        # sans blocs déclarés : le verdict est rendu tel quel
        assert verdict_des_blocs(verdict, m["statut"], html, None) is verdict
        # avec, pour blocs, le contenu attendu de la page (présent quand elle est `ok`) : jamais de montée de plus
        blocs = ", ".join(attendu) if attendu else None
        apres = verdict_des_blocs(verdict, m["statut"], html, blocs)
        if apres.escalade and not verdict.escalade:
            en_trop.append(nom)
    assert en_trop == []
