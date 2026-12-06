"""Plafond de l'hôte : le nombre de pages lues en même temps qu'un site tient, appris, gelé, retenu.

Sous `concurrence: N`, un 429 ou un 503 divise par deux le nombre de pages lues ensemble ; les refus d'une même rafale
comptent pour un seul ; le plafond ne remonte jamais de lui-même (aucune sonde sans fin) ; la mémoire des sites le
retient, et la passe suivante part de ce niveau : plus de refus, et jamais plus que le `N` de la recette.

Faux site local qui refuse (429) au-delà de `limite` requêtes en cours.
"""

from __future__ import annotations

import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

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
    refus = [rang for rang, _, statut in moteur.appels if statut == 429]
    # La première rafale (8 lectures lancées ensemble) peut s'étaler sur les deux premières fenêtres selon la charge du
    # poste (le compte des lectures de la fenêtre dépend du temps) : les refus restent dans les 16 premières lectures,
    # jamais plus loin (un plafond divisé à chaque refus en referait plus tard).
    assert refus and max(refus) < 16
    apres = [en_vol for rang, en_vol, _ in moteur.appels if rang >= 16]
    assert apres and 3 <= max(apres) <= 4  # 8 divisé par deux, une seule fois : pas 8 → 4 → 2 → 1


def test_le_plafond_est_gele_aucune_sonde_sans_fin(tmp_path):
    """Sous la limite (4 sur 6), le plafond appris ne remonte jamais : une boucle qui sonde atteindrait 7 et se ferait
    refuser encore ; ici, après la première rafale, plus aucun refus et jamais plus de 4 lectures ensemble."""
    moteur = passe_factice(tmp_path, concurrence=8, limite=6, pages=120)
    refus = [rang for rang, _, statut in moteur.appels if statut == 429]
    # La première rafale (8 lectures lancées ensemble) peut s'étaler sur les deux premières fenêtres selon la charge du
    # poste : les refus restent dans les 16 premières lectures, jamais plus loin (une sonde sans fin en referait).
    assert max(refus) < 16
    assert 3 <= max(en_vol for rang, en_vol, _ in moteur.appels if rang >= 16) <= 4


def test_jamais_plus_que_le_plafond_quand_le_site_ne_refuse_rien(tmp_path):
    moteur = passe_factice(tmp_path, concurrence=4, limite=100)
    assert all(statut == 200 for _, _, statut in moteur.appels)
    assert 2 <= max(en_vol for _, en_vol, _ in moteur.appels) <= 4


# ── Le plafond retenu d'une passe à l'autre, sur le faux site à limiteur ────────────────────────────────────────


def test_la_passe_suivante_part_du_plafond_retenu_sans_aucun_refus_et_va_deux_fois_plus_vite(tmp_path, site):
    sequentielle = recolter(tmp_path, site, "concurrence: 1", "seule")
    assert site.reponses_429 == 0 and site.max_en_vol == 1

    site.remettre_a_zero()
    recolter(tmp_path, site, "concurrence: 8", "apprend")  # première passe : le site refuse, le plafond s'apprend
    assert site.reponses_429 >= 1  # (sans plafond retenu, c'est ici que les refus ont lieu)
    con = base.ouvrir(racine() / "sites.sqlite3", lecture_seule=True)
    lignes = con.execute("SELECT hote, plafond FROM plafonds_hote").fetchall()
    con.close()
    assert lignes == [("127.0.0.1", 4)]  # 8 divisé par deux une fois : sous les 6 que le site tient

    site.remettre_a_zero()
    connue = recolter(tmp_path, site, "concurrence: 8", "connue")
    assert site.reponses_429 == 0  # le plafond est connu : plus un seul refus
    assert site.max_en_vol <= 4
    # La preuve est structurelle (aucun refus, jusqu'à 4 lectures ensemble) ; le temps n'en est que le contrôle : 4 en
    # parallèle valent en théorie 4× la séquence, la marge couvre le coût fixe d'une passe sur un poste chargé.
    assert connue * 1.5 <= sequentielle, f"{connue:.2f} s contre {sequentielle:.2f} s en séquence"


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
