"""Défaut 10 de l'étude réelle : lire les pages une par une rend une récolte lente, même quand le site tient plusieurs
requêtes à la fois. La clé de recette `concurrence: N` (défaut 1 : rien ne change) lit jusqu'à N pages en parallèle,
moteur `http` seulement ; le rythme de la recette règle toujours le départ de chaque requête, et un 429 ou 503 ramène à
une requête à la fois. Faux site local qui compte les requêtes servies en même temps."""

from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import RecetteInvalide, lire_texte

FICHES = 10


def recolter(tmp_path: Path, extra: str = "", delai: float = 0.15) -> tuple[SiteFactice, list[dict]]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    with SiteFactice(annonces=FICHES, par_page=5, delai_fiche=delai) as site:
        recette = tmp_path / "recette.yaml"
        recette.write_text(site.recette(extra=extra), encoding="utf-8")
        assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")]) == 0
        chemin = tmp_path / "sortie" / "passe-001" / "annonces.jsonl"
        lignes = [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()]
        return site, sorted(lignes, key=lambda ligne: ligne["reference"])


def test_sans_la_cle_les_pages_se_lisent_une_par_une(tmp_path):
    site, lignes = recolter(tmp_path)
    assert site.max_simultanees == 1 and len(lignes) == FICHES


def test_avec_la_cle_les_fiches_se_lisent_en_parallele_et_donnent_les_memes_donnees(tmp_path):
    _, seule = recolter(tmp_path / "a")
    site, plusieurs = recolter(tmp_path / "b", "concurrence: 4")
    assert 2 <= site.max_simultanees <= 4
    donnees = lambda lignes: [{c: v for c, v in ligne.items() if not c.startswith("_")} for ligne in lignes]  # noqa: E731
    assert donnees(plusieurs) == donnees(seule)  # mêmes enregistrements, aucune fiche perdue ni lue deux fois
    assert len(site.fiches_demandees()) == FICHES


def test_la_concurrence_va_plus_vite(tmp_path):
    debut = time.monotonic()
    recolter(tmp_path / "a")
    seule = time.monotonic() - debut
    debut = time.monotonic()
    recolter(tmp_path / "b", "concurrence: 5")
    assert time.monotonic() - debut < seule * 0.7


def test_la_limite_de_pages_n_est_pas_depassee(tmp_path):
    with SiteFactice(annonces=FICHES, par_page=5, delai_fiche=0.05) as site:
        recette = tmp_path / "recette.yaml"
        recette.write_text(site.recette(extra="concurrence: 4"), encoding="utf-8")
        sortie = str(tmp_path / "s")
        cli.main(["recolte", "lancer", str(recette), "--sortie", sortie, "--pages-max", "4"])
        assert len(site.fiches_demandees()) <= 3  # une liste, puis les fiches : 4 pages au plus
        assert cli.main(["recolte", "reprendre", "annonces", "--sortie", sortie]) == 0
        # les pages prises en avance sont revenues en file : aucune perdue
        assert len(site.fiches_demandees()) == FICHES


@pytest.mark.parametrize("valeur", ["0", "-1", "9", "deux"])
def test_valeur_refusee(valeur):
    texte = f"{_BASE}concurrence: {valeur}\n"
    with pytest.raises(RecetteInvalide):
        lire_texte(texte)


def test_refusee_hors_moteur_http():
    for moteur in ("navigateur", "auto"):
        with pytest.raises(RecetteInvalide, match="concurrence"):
            lire_texte(_BASE.replace("moteur: http", f"moteur: {moteur}") + "concurrence: 3\n")


def test_defaut_un_et_un_est_admis():
    assert lire_texte(_BASE).concurrence == 1
    assert lire_texte(_BASE + "concurrence: 1\n").concurrence == 1


_BASE = """recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
moteur: http
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a/1', type: p}]
pages: {p: {url: '^/a/'}}
"""


# ── Un 429 ramène à une requête à la fois ───────────────────────────────────────────────────────


class MoteurLent:
    """Faux moteur http : chaque lecture dure un instant ; le tout premier appel reçoit un 429 avec `Retry-After`."""

    nom = "factice"
    accepte_post = False
    lecture_parallele = True

    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self._en_vol = 0
        self.appels: list[tuple[str, int]] = []  # (adresse, requêtes en vol au départ)
        self.limite_sur: str | None = None

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str, conditionnel=None) -> Reponse:
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        with self._verrou:
            self._en_vol += 1
            self.appels.append((adresse, self._en_vol))
            premiere = self.limite_sur is None
            if premiere:
                self.limite_sur = adresse
        try:
            time.sleep(0.05)
            if premiere:
                return Reponse(429, adresse, "", 10.0, entetes={"Retry-After": "1"})
            return Reponse(200, adresse, "<html><body><p>ok</p></body></html>", 10.0)
        finally:
            with self._verrou:
                self._en_vol -= 1


def test_un_429_divise_par_deux_le_nombre_de_requetes_en_meme_temps(tmp_path):
    """Avant le plafond appris (`test_plafond_hote.py`), un 429 ramenait à 1 : désormais 4 devient 2, et reste 2."""
    adresses = ", ".join(f"{{url: 'http://exemple.test/a/{i}', type: p}}" for i in range(1, 13))
    texte = _BASE.replace("depart: [{url: 'http://exemple.test/a/1', type: p}]", f"depart: [{adresses}]")
    texte += "concurrence: 4\nrythme: libre\n"
    moteur = MoteurLent()
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", moteur, tmp_path / "recolte", Options(ignorer_robots=True),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(3),
    )  # fmt: skip
    parcours.lancer()
    adresses_lues = [a for a, _ in moteur.appels]
    assert max(n for _, n in moteur.appels) >= 2  # le premier lot était bien parallèle
    reprise = max(i for i, a in enumerate(adresses_lues) if a == moteur.limite_sur)  # la relecture après le 429
    apres = moteur.appels[reprise + 1 :]  # la relecture elle-même peut croiser les lectures du premier lot
    assert len(apres) >= 5 and all(n <= 2 for _, n in apres)


# ── Un refus reçu arrête les lectures anticipées suivantes (relecture, point 1) ─────────────────────────────────


class MoteurRefusImmediat:
    """Faux moteur http : la toute première requête reçoit tout de suite un refus (`statut`), les suivantes un 200."""

    nom = "factice"
    accepte_post = False
    lecture_parallele = True

    def __init__(self, statut: int, entetes: dict[str, str]) -> None:
        self._verrou = threading.Lock()
        self._statut, self._entetes = statut, entetes
        self.appels: list[str] = []

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str, conditionnel=None) -> Reponse:
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        with self._verrou:
            premiere = not self.appels
            self.appels.append(adresse)
        if premiere:
            return Reponse(self._statut, adresse, "", 1.0, entetes=self._entetes)
        return Reponse(200, adresse, "<html><body><p>ok</p></body></html>", 10.0)


@pytest.mark.parametrize(
    ("statut", "entetes"), [(429, {"Retry-After": "120"}), (401, {})], ids=["429-retry-after", "401-refus-explicite"]
)
def test_un_refus_recu_arrete_l_envoi_des_requetes_suivantes_du_lot(tmp_path, statut, entetes):
    adresses = ", ".join(f"{{url: 'http://exemple.test/a/{i}', type: p}}" for i in range(1, 13))
    texte = _BASE.replace("depart: [{url: 'http://exemple.test/a/1', type: p}]", f"depart: [{adresses}]")
    texte += "concurrence: 4\n"
    moteur = MoteurRefusImmediat(statut, entetes)
    sommeils: list[float] = []

    def dormir(duree: float) -> None:
        sommeils.append(duree)
        time.sleep(0.05)

    avant_les_requetes: list[int] = []  # combien de sommeils avaient eu lieu à chaque requête
    lire = moteur.lire

    def lire_notee(adresse, conditionnel=None):
        avant_les_requetes.append(len(sommeils))  # relevé AVANT l'envoi
        return lire(adresse, conditionnel)

    moteur.lire = lire_notee  # type: ignore[method-assign]
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", moteur, tmp_path / "recolte", Options(ignorer_robots=True),
        ecran=lambda _m: None, dormir=dormir, alea=random.Random(3),
    )  # fmt: skip
    parcours.lancer()
    # le refus est reçu pendant que le parcours attend le départ de la requête suivante : plus rien ne part tant que
    # l'interdiction dure (401 : l'hôte est arrêté ; 429 : la suite ne vient qu'après l'attente de Retry-After)
    if statut == 401:
        assert moteur.appels == ["http://exemple.test/a/1"]
    else:
        assert moteur.appels[0] == "http://exemple.test/a/1"
        for adresse, deja in zip(moteur.appels[1:], avant_les_requetes[1:], strict=True):
            assert any(s >= 100 for s in sommeils[avant_les_requetes[0] : deja]), adresse


def test_une_lecture_lente_ne_retient_pas_les_autres_fenetre_glissante(tmp_path):
    """Les lectures se relancent une à une dès qu'une place se libère : une fiche lente (n° 30, 0,8 s) ne fait pas
    attendre un lot entier. Pendant qu'elle se lit, les autres fiches continuent d'être demandées (sinon : un lot de 8
    attend la plus lente avant le suivant, et le débit tombe au quart de ce que le réseau permet)."""
    from banc_methodes import Serveur, liste_vers_fiches

    debuts: dict[str, float] = {}
    fins: dict[str, float] = {}
    with Serveur(lambda r: liste_vers_fiches(r, 80)) as serveur:
        gestionnaire = serveur._http.RequestHandlerClass
        origine = gestionnaire._repondre

        def lent(self, methode):
            debuts[self.path] = time.monotonic()
            if self.path == "/fiche/30":
                time.sleep(0.8)
            elif self.path.startswith("/fiche/"):
                time.sleep(0.05)
            try:
                return origine(self, methode)
            finally:
                fins[self.path] = time.monotonic()

        gestionnaire._repondre = lent
        code = cli.main(
            [
                "titre, prix, ville et lien de chaque annonce",
                f"{serveur.racine}/",
                "--sortie",
                str(tmp_path),
                "--concurrence",
                "8",
            ]
        )
    assert code == 0
    pendant = [
        p
        for p, t in debuts.items()
        if p.startswith("/fiche/") and p != "/fiche/30" and debuts["/fiche/30"] < t < fins["/fiche/30"]
    ]
    assert len(pendant) >= 12, f"seules {len(pendant)} fiches ont démarré pendant la lecture lente"
