"""Course dans la file de la récolte partagée (audit du 05/12/2026 : un test avec un vrai Chrome échouait par moments,
une page comptée en échec, et une fois il a bloqué une heure). Ces tests n'ont besoin d'aucun Chrome : faux moteur,
délais forcés, état réel (SQLite, fichiers d'identité).

Trois garanties :
1. une page lue par une identité qui tombe ne devient jamais un échec : elle revient en file ;
2. la fin de la récolte attend que plus aucune identité ne tienne de page (une autre identité ne conclut pas « file
   vide » tant qu'une page est tenue, ni avant qu'une page rendue soit revenue) ;
3. une visite qui ne finit pas a un plafond et un message (le processus s'arrête, sa page revient en file)."""

from __future__ import annotations

import json
import threading
import time

import pytest
from site_factice import SiteFactice

from wisp import cli, gestionnaire
from wisp import identite as ident
from wisp.cli import moteurs
from wisp.cli.recolte import partagee
from wisp.lecture import LectureHumaine
from wisp.rapide import MoteurRapide


class MoteurQuiPlante(MoteurRapide):
    """Le moteur d'une identité dont le navigateur meurt (Chrome fermé sous ses pieds, délai dépassé…) pendant la
    lecture d'une page, au moment où le site la bannit : l'identité est marquée bannie, la lecture lève."""

    plantes: dict[str, str] = {}  # identité → morceau d'adresse de la page où son navigateur meurt
    vues: dict[str, str] = {}  # identités déjà plantées
    apres_la_chute: list[tuple[str, str]] = []

    def __init__(self, nom, hotes_autorises, hotes_recette):
        super().__init__(hotes_autorises, hotes_recette)
        self._nom = nom
        self.identite = None
        self._pages = 0

    def ouvrir(self):
        self.identite = ident.ouvrir(self._nom)
        self.identite.verifier_etat()
        self.identite.debut_visite()
        super().ouvrir()
        self._session.headers.update({"Cookie": f"visiteur={self._nom}"})

    def lire(self, adresse, conditionnel=None):
        if adresse.endswith("/robots.txt"):
            return super().lire(adresse, conditionnel)
        self._pages += 1
        if self._nom in self.vues:
            self.apres_la_chute.append((self._nom, adresse))  # un banni ne redemande rien, pas même en nouvel essai
        if self.plantes.get(self._nom, "\0") in adresse and self._nom not in self.vues:
            self.vues[self._nom] = (
                adresse  # une seule fois : la page voulue, l'identité est bannie, son navigateur meurt
            )
            self.identite.marquer("banni", "statut 403 (motif bannissement)")
            raise RuntimeError("Target page, context or browser has been closed")
        return super().lire(adresse, conditionnel)

    def fermer(self):
        try:
            super().fermer()
        finally:
            if self.identite is not None:
                try:
                    self.identite.fin_visite(pages=self._pages)
                finally:
                    self.identite.liberer()
                    self.identite = None


@pytest.fixture(autouse=True)
def navigateur_factice(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setattr(partagee, "EN_FILS", True)
    monkeypatch.setattr(partagee, "ATTENTE_FILE_S", 0.02)
    monkeypatch.setattr(
        partagee, "LECTURE_PARTAGEE", LectureHumaine(duree_s=(0.0, 0.0, 0.0), p_retour=0.0, p_revoir=0.0)
    )
    monkeypatch.setattr(MoteurQuiPlante, "plantes", {"ident-a": "REF-002"})
    monkeypatch.setattr(MoteurQuiPlante, "vues", {})
    monkeypatch.setattr(MoteurQuiPlante, "apres_la_chute", [])

    def construire(nom, recette, reglages, identite=None, defis=None):
        return MoteurQuiPlante(identite, reglages.hotes_autorises, tuple(recette.hotes))

    monkeypatch.setattr(moteurs, "construire_moteur", construire)


def test_une_page_lue_par_une_identite_qui_tombe_n_est_jamais_un_echec(tmp_path):
    """Le navigateur de l'identité meurt au moment du bannissement : la page revient en file, l'identité neuve la lit.
    Avant le correctif : « 1 échec(s) », la page perdue."""
    with SiteFactice(annonces=2, par_page=5) as site:
        (tmp_path / "recette.yaml").write_text(site.recette(extra="rythme: libre"), encoding="utf-8")
        code = cli.main(
            [
                "recolte", "lancer", str(tmp_path / "recette.yaml"), "--sortie", str(tmp_path / "sortie"),
                "--moteur", "navigateur", "--identites", "ident-a", "--renouveler", "3",
                "--pages-visite", "1", "--ecart", "0.001", "--plage", "0-24",
            ]
        )  # fmt: skip
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert code == 0 and resume["statut"] == "terminee"
    assert resume["pages"]["faites"] == 3 and resume["pages"].get("echecs", 0) == 0
    assert resume["enregistrements"] == {"annonces": 2}
    assert len(resume["renouvellement"]["creees"]) >= 1
    assert MoteurQuiPlante.apres_la_chute == []


def test_un_echec_reel_d_une_identite_en_bonne_sante_reste_un_echec(tmp_path, monkeypatch):
    """Le correctif ne cache pas les vraies pannes : l'identité n'est pas tombée, la page reste un échec noté."""
    monkeypatch.setattr(MoteurQuiPlante, "plantes", {})

    class SansBannir(MoteurQuiPlante):
        def lire(self, adresse, conditionnel=None):
            if adresse.endswith("/robots.txt") or "REF-002" not in adresse:
                return super().lire(adresse, conditionnel)
            raise RuntimeError("panne réseau")

    monkeypatch.setattr(
        moteurs,
        "construire_moteur",
        lambda nom, recette, reglages, identite=None, defis=None: SansBannir(
            identite, reglages.hotes_autorises, tuple(recette.hotes)
        ),
    )
    with SiteFactice(annonces=2, par_page=5) as site:
        (tmp_path / "recette.yaml").write_text(site.recette(extra="rythme: libre"), encoding="utf-8")
        cli.main(
            [
                "recolte", "lancer", str(tmp_path / "recette.yaml"), "--sortie", str(tmp_path / "sortie"),
                "--moteur", "navigateur", "--identites", "ident-a",
                "--pages-visite", "1", "--ecart", "0.001", "--plage", "0-24",
            ]
        )  # fmt: skip
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["pages"]["faites"] == 2 and resume["pages"]["echecs"] == 1


def test_une_visite_qui_ne_finit_pas_a_un_plafond_et_un_message():
    """Une visite bloquée (Chrome qui ne répond plus) est coupée au plafond, avec un message qui dit quoi et pourquoi.
    Avant : aucune borne, une heure de blocage observée."""
    messages: list[str] = []
    sorties: list[int] = []
    coupee = threading.Event()

    def sortir(code: int) -> None:
        sorties.append(code)
        coupee.set()

    with gestionnaire.garde_de_visite("ident-a", 0.05, messages.append, sortir=sortir):
        assert coupee.wait(timeout=5.0), "le plafond n'a pas coupé la visite"
    assert sorties == [gestionnaire.FINS["bloquee"]]
    assert "ident-a" in messages[0] and "plafond" in messages[0]


def test_une_visite_qui_finit_a_temps_n_est_jamais_coupee():
    sorties: list[int] = []
    with gestionnaire.garde_de_visite("ident-a", 0.2, lambda _m: None, sortir=sorties.append):
        pass
    time.sleep(0.4)
    assert sorties == []


def test_sans_plafond_aucune_coupure():
    sorties: list[int] = []
    with gestionnaire.garde_de_visite("ident-a", None, lambda _m: None, sortir=sorties.append):
        time.sleep(0.1)
    assert sorties == []


def test_le_superviseur_nomme_l_identite_dont_il_attend_la_fin():
    """Le superviseur n'attend plus en silence : toutes les `PAS_SUPERVISION_S` il dit qui il attend et depuis quand."""
    messages: list[str] = []
    liberer = threading.Event()

    def tache():
        liberer.wait(timeout=10)
        return "fini"

    def libere_plus_tard():
        time.sleep(0.5)
        liberer.set()

    threading.Thread(target=libere_plus_tard).start()
    fins = gestionnaire.superviser({"ident-a": tache}, en_fils=True, pas_s=0.1, ecran=messages.append)
    assert fins == {"ident-a": "fini"}
    assert any("ident-a" in m and "attend" in m for m in messages)
