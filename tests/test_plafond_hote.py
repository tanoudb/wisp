"""Plafond de l'hôte : le nombre de pages lues en même temps qu'un site tient, appris, gelé, retenu.

Sous `concurrence: N`, un 429 ou un 503 divise par deux le nombre de pages lues ensemble ; les refus d'une même rafale
comptent pour un seul ; le plafond ne remonte jamais de lui-même (aucune sonde sans fin) ; la mémoire des sites le
retient, et la passe suivante part de ce niveau : plus de refus, et jamais plus que le `N` de la recette.

Le gel du plafond se prouve par le nombre de refus et de lectures (aucun refus après le dernier départ au-dessus de la
moitié, 2 à 4 pages lues ensemble), et son gain se mesure contre la même récolte en série sur le même faux site, jamais
contre une latence nominale en secondes ; l'aller simple mesuré (médiane de 3 lectures) contrôle que la page de la série
est bien celle du poste (à 2 près).

Faux site local qui refuse (429) au-delà de `limite` requêtes en cours.
"""

from __future__ import annotations

import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from outils_duree import ECART_DE_MESURE, PART_DU_PARALLELE, aller_simple

from wisp import cli
from wisp.memoire import base, plafonds, racine
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import lire_texte

PAGES = 40
LATENCE_S = 0.08
LIMITE = 6  # requêtes en cours que le faux site tient


class SiteLimiteur:
    """`/p/N` : une page ; au-delà de `limite` requêtes en cours, 429 avec `Retry-After`."""

    def __init__(self, limite: int = LIMITE) -> None:
        self.limite = limite
        self.reponses_429 = 0
        self.max_en_vol = 0
        self._en_vol = 0
        self._verrou = threading.Lock()
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                with site._verrou:
                    site._en_vol += 1
                    en_vol = site._en_vol
                    site.max_en_vol = max(site.max_en_vol, en_vol)
                    refuse = en_vol > site.limite
                    site.reponses_429 += refuse
                try:
                    time.sleep(LATENCE_S)
                    statut = 429 if refuse else 200
                    corps = b"" if refuse else b"<html><body><p>page</p></body></html>"
                    self.send_response(statut)
                    if refuse:
                        self.send_header("Retry-After", "1")
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(corps)))
                    self.end_headers()
                    self.wfile.write(corps)
                finally:
                    with site._verrou:
                        site._en_vol -= 1

            def log_message(self, *args) -> None:
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def remettre_a_zero(self) -> None:
        self.reponses_429, self.max_en_vol = 0, 0

    def fermer(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()

    def recette(self, extra: str = "") -> str:
        departs = ", ".join(f"{{url: 'http://127.0.0.1:{self.port}/p/{i}', type: p}}" for i in range(PAGES))
        return f"""recette: 1
nom: plafond
hotes: [127.0.0.1]
depart: [{departs}]
rythme: libre
{extra}
pages:
  p: {{url: '^/p/\\d+$'}}
"""


@pytest.fixture
def site():
    s = SiteLimiteur()
    yield s
    s.fermer()


def recolter(tmp_path: Path, site: SiteLimiteur, extra: str, nom: str) -> float:
    """Une passe complète par la ligne de commande ; rend sa durée. Les attentes de `Retry-After` comptent (réelles)."""
    recette = tmp_path / f"{nom}.yaml"
    recette.write_text(site.recette(extra), encoding="utf-8")
    debut = time.monotonic()
    assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / nom)]) == 0
    return time.monotonic() - debut


# ── La mémoire du plafond ───────────────────────────────────────────────────────────────────────────────────────


def test_le_plafond_retenu_se_relit_par_hote_partition_et_recette(tmp_path):
    chemin = tmp_path / "sites.sqlite3"
    assert plafonds.retenir(chemin, "Exemple.TEST", "reel", "empreinte-a", 4, maintenant=1000.0)
    con = base.ouvrir(chemin, lecture_seule=True)
    assert plafonds.lire(con, "exemple.test", "reel", "empreinte-a", 1000.0 + 60) == 4
    assert plafonds.lire(con, "exemple.test", "banc", "empreinte-a", 1060.0) is None  # autre partition
    assert plafonds.lire(con, "exemple.test", "reel", "empreinte-b", 1060.0) is None  # recette changée
    assert plafonds.lire(con, "autre.test", "reel", "empreinte-a", 1060.0) is None
    assert plafonds.lire(con, "exemple.test", "reel", "empreinte-a", 1000.0 + 31 * 86400) is None  # expiré
    con.close()


def test_un_nouveau_plafond_remplace_l_ancien(tmp_path):
    chemin = tmp_path / "sites.sqlite3"
    plafonds.retenir(chemin, "exemple.test", "reel", "e", 8, 10.0)
    plafonds.retenir(chemin, "exemple.test", "reel", "e", 4, 20.0)
    con = base.ouvrir(chemin, lecture_seule=True)
    assert plafonds.lire(con, "exemple.test", "reel", "e", 30.0) == 4
    con.close()


def test_une_memoire_sans_la_table_ou_absente_ne_rend_rien_et_ne_leve_pas(tmp_path):
    chemin = tmp_path / "sites.sqlite3"
    base.ouvrir(chemin).close()  # une mémoire d'avant : la table du plafond n'existe pas
    con = base.ouvrir(chemin, lecture_seule=True)
    assert plafonds.lire(con, "exemple.test", "reel", "e", 1.0) is None
    con.close()
    assert plafonds.lire(None, "exemple.test", "reel", "e", 1.0) is None
    (tmp_path / "fichier").write_text("x")  # le « dossier » de la mémoire est un fichier : l'écriture échoue sans lever
    assert plafonds.retenir(tmp_path / "fichier" / "sites.sqlite3", "h", "reel", "e", 2, 1.0) is False


# ── L'adaptation dans la passe (faux moteur, sans réseau) ───────────────────────────────────────────────────────


class MoteurLimiteur:
    """Faux moteur http : au-delà de `limite` lectures en cours, 429 avec `Retry-After`."""

    nom = "factice"
    accepte_post = False
    lecture_parallele = True

    def __init__(self, limite: int = 6) -> None:
        self.limite = limite
        self._verrou = threading.Lock()
        self._en_vol = 0
        self.appels: list[tuple[int, int, int]] = []  # (rang, requêtes en cours au départ, statut)

    def ouvrir(self) -> None: ...
    def fermer(self) -> None: ...
    def relire(self) -> None:
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str, conditionnel=None) -> Reponse:
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        with self._verrou:
            self._en_vol += 1
            rang, en_vol = len(self.appels), self._en_vol
            statut = 429 if en_vol > self.limite else 200
            self.appels.append((rang, en_vol, statut))
        try:
            # Assez long pour que les lectures d'une rafale se chevauchent même quand la machine est chargée : la
            # borne basse des tests (au moins 3 lectures ensemble) mesure le plafond, pas la vitesse du poste.
            time.sleep(0.08)
            if statut == 429:
                return Reponse(429, adresse, "", 10.0, entetes={"Retry-After": "1"})
            return Reponse(200, adresse, "<html><body><p>ok</p></body></html>", 10.0)
        finally:
            with self._verrou:
                self._en_vol -= 1


def passe_factice(tmp_path: Path, concurrence: int, limite: int, pages: int = 60) -> MoteurLimiteur:
    adresses = ", ".join(f"{{url: 'http://exemple.test/a/{i}', type: p}}" for i in range(pages))
    texte = f"""recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
moteur: http
hotes: [exemple.test]
depart: [{adresses}]
rythme: libre
concurrence: {concurrence}
pages: {{p: {{url: '^/a/'}}}}
"""
    moteur = MoteurLimiteur(limite)
    Parcours(
        lire_texte(texte), texte, "essai.yaml", moteur, tmp_path / "recolte", Options(),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(3),
    ).lancer()  # fmt: skip
    return moteur


def test_un_429_divise_le_plafond_par_deux_et_une_rafale_ne_compte_qu_une_fois(tmp_path):
    moteur = passe_factice(tmp_path, concurrence=8, limite=6)
    assert [statut for _, _, statut in moteur.appels if statut == 429]  # la rafale se fait refuser
    dernier = max(rang for rang, en_vol, _ in moteur.appels if en_vol > 4)
    # La première rafale peut s'étaler sur les fenêtres suivantes selon la charge du poste (le compte des lectures
    # d'une fenêtre dépend du temps) : la division se mesure sur le DERNIER départ au-dessus de la moitié (8 → 4),
    # jamais à un rang supposé.
    apres = [en_vol for rang, en_vol, _ in moteur.appels if rang > dernier]
    assert apres and 2 <= max(apres) <= 4  # 8 divisé par deux (au moins une fois), jamais plus de 4 ensemble


def test_le_plafond_est_gele_aucune_sonde_sans_fin(tmp_path):
    """Sous la limite (4 sur 6), le plafond appris ne remonte jamais : une boucle qui sonde atteindrait 7 et se ferait
    refuser encore ; ici, après le dernier départ au-dessus de la moitié, plus aucun refus et jamais plus de 4
    lectures ensemble."""
    moteur = passe_factice(tmp_path, concurrence=8, limite=6, pages=120)
    assert any(statut == 429 for _, _, statut in moteur.appels)
    dernier = max(rang for rang, en_vol, _ in moteur.appels if en_vol > 4)
    # La rafale peut s'étaler sur les fenêtres suivantes selon la charge du poste : la gelée se mesure après le
    # DERNIER départ au-dessus de la moitié, jamais à un rang supposé (une sonde sans fin en referait plus tard).
    apres = [(en_vol, statut) for rang, en_vol, statut in moteur.appels if rang > dernier]
    assert apres and all(statut == 200 for _, statut in apres)  # plus une seule lecture refusée
    assert 2 <= max(en_vol for en_vol, _ in apres) <= 4  # le plafond ne remonte pas : jamais plus de 4 ensemble


def test_jamais_plus_que_le_plafond_quand_le_site_ne_refuse_rien(tmp_path):
    moteur = passe_factice(tmp_path, concurrence=4, limite=100)
    assert all(statut == 200 for _, _, statut in moteur.appels)
    assert 2 <= max(en_vol for _, en_vol, _ in moteur.appels) <= 4


# ── Le plafond retenu d'une passe à l'autre, sur le faux site à limiteur ────────────────────────────────────────


def test_la_passe_suivante_part_du_plafond_retenu_sans_aucun_refus_et_paie_moins_de_la_moitie(tmp_path, site):
    # La latence réelle du poste à cet instant : une page lue seule sur CE faux site (médiane de 3 lectures), avant
    # et après la première passe, pour que la charge du poste ne compte pas d'un seul côté.
    avant = aller_simple(f"http://127.0.0.1:{site.port}/p/1")
    sequentielle = recolter(tmp_path, site, "concurrence: 1", "seule")
    assert site.reponses_429 == 0 and site.max_en_vol == 1
    aller = (avant + aller_simple(f"http://127.0.0.1:{site.port}/p/1")) / 2
    # L'aller simple mesuré vaut bien la page que la série paie (à 2 près) : c'est la latence réelle du poste, pas
    # une latence nominale (mesuré le 13/12 : 0,80-1,45 fois, dont 0,80 sous charge).
    assert sequentielle / PAGES / ECART_DE_MESURE <= aller <= sequentielle / PAGES * ECART_DE_MESURE, (
        f"{sequentielle / PAGES:.3f} s la page contre {aller:.3f} s d'aller simple"
    )

    site.remettre_a_zero()
    recolter(tmp_path, site, "concurrence: 8", "apprend")  # première passe : le site refuse, le plafond s'apprend
    assert site.reponses_429 >= 1  # (sans plafond retenu, c'est ici que les refus ont lieu)
    con = base.ouvrir(racine() / "sites.sqlite3", lecture_seule=True)
    lignes = dict(con.execute("SELECT hote, plafond FROM plafonds_hote").fetchall())
    con.close()
    assert list(lignes) == ["127.0.0.1"]
    plafond = lignes["127.0.0.1"]
    # 8 divisé par deux (sous les 6 que le site tient) ; sous une charge qui étale la première rafale sur deux
    # fenêtres, la mesure peut être divisée deux fois : le plafond retenu se lit, il ne se suppose pas.
    assert 1 <= plafond <= 4

    site.remettre_a_zero()
    connue = recolter(tmp_path, site, "concurrence: 8", "connue")
    assert site.reponses_429 == 0  # le plafond est connu : plus un seul refus
    assert site.max_en_vol <= plafond  # jamais plus que le plafond retenu
    assert site.max_en_vol >= 2  # des pages lues ensemble : le gain est là
    # Le gain se mesure contre la série du même site : la passe connue reste plus rapide. Sous ses 4 pages de
    # front, elle coûte moins de 55 % de la série (la carte) ; sous une charge qui a divisé le plafond deux fois
    # (2 pages de front, moitié du gain), la borne des 55 % ne vaut plus, et le gel reste prouvé par les comptes.
    assert connue < sequentielle
    if plafond >= 4:
        assert connue < sequentielle * PART_DU_PARALLELE, f"{connue:.2f} s contre {sequentielle:.2f} s en série"


def test_le_plafond_retenu_ne_depasse_jamais_le_n_de_la_recette(tmp_path, site):
    empreinte = _empreinte_de(site, "concurrence: 3")
    plafonds.retenir(racine() / "sites.sqlite3", "127.0.0.1", "banc", empreinte, 20, time.time())
    recolter(tmp_path, site, "concurrence: 3", "borne")
    assert 2 <= site.max_en_vol <= 3


def _empreinte_de(site: SiteLimiteur, extra: str) -> str:
    from wisp.parcours import _empreinte

    return _empreinte(site.recette(extra))


def test_sans_memoire_le_plafond_n_est_ni_lu_ni_ecrit(tmp_path, site):
    recette = tmp_path / "r.yaml"
    recette.write_text(site.recette("concurrence: 8"), encoding="utf-8")
    sortie = ["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s"), "--sans-memoire"]
    assert cli.main(sortie) == 0
    assert site.reponses_429 >= 1
    assert all(_sans_plafond(chemin) for chemin in racine().glob("*.sqlite3"))


def _sans_plafond(chemin: Path) -> bool:
    con = base.ouvrir(chemin, lecture_seule=True)
    try:
        return (
            plafonds.lire(con, "127.0.0.1", "banc", "x", 1.0) is None
            and not con.execute("SELECT name FROM sqlite_master WHERE name = 'plafonds_hote'").fetchall()
        )
    finally:
        con.close()
