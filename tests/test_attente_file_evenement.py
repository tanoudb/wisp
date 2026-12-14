"""Défaut 12 de l'étude réelle : quand rien n'est à prendre (les autres identités tiennent les dernières pages), une
identité n'attend plus 30 s fixes : elle se réveille à l'événement (une page est revenue en file, ou plus personne ne
tient rien) ; sans événement, l'attente est progressive (0,5 s, 1 s, 2 s… 5 s au plus).
Horloge simulée : aucun vrai sommeil."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from wisp import identite as ident
from wisp.gestionnaire import ATTENTE_FILE_MIN_S, ATTENTE_FILE_S, PAS_REVEIL_S, Rythme, vie_d_une_identite

RYTHME = Rythme(pages=5, ecart_min=0.001, plage=(0, 24))


@pytest.fixture(autouse=True)
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    ident.ouvrir("ident-a").liberer()


class Horloge:
    """Un temps simulé : `dormir` l'avance, rien ne dort pour de vrai."""

    def __init__(self) -> None:
        self.maintenant = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
        self.dormi = 0.0

    def __call__(self) -> datetime:
        return self.maintenant

    def dormir(self, secondes: float) -> None:
        self.dormi += secondes
        self.maintenant += timedelta(seconds=secondes)


def bilan(statut: str, pages: int, fini: bool = False):
    return SimpleNamespace(statut=statut, resume={"lancement": {"pages": pages, "relectures": 0}, "travail_fini": fini})


def vivre(horloge: Horloge, reveil, arret=lambda: False):
    """Une première visite qui ne prend rien (`attente`), puis une qui finit tout. Rend (fin, instants des visites)."""
    visites: list[float] = []

    def visiter(_pages, _alea):
        visites.append(horloge.dormi)
        return bilan("attente", 0) if len(visites) == 1 else bilan("finie", 5, fini=True)

    fin = vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME, horloge=horloge, dormir=horloge.dormir, arret=arret,
        seuil_usure=None, reveil=reveil,
    )  # fmt: skip
    return fin, visites


def vivre_a_vide(horloge: Horloge, vides: int, reveil):
    """`vides` visites qui ne prennent rien, puis une qui finit tout. Rend les instants des visites."""
    visites: list[float] = []

    def visiter(_pages, _alea):
        visites.append(horloge.dormi)
        return bilan("attente", 0) if len(visites) <= vides else bilan("finie", 5, fini=True)

    vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME, horloge=horloge, dormir=horloge.dormir, seuil_usure=None, reveil=reveil
    )
    return visites


def test_le_plafond_de_l_attente_de_la_file_est_de_5_secondes():
    assert ATTENTE_FILE_S == 5.0 and ATTENTE_FILE_MIN_S == 0.5  # plus de 30 s qui endorment les autres Chrome


def test_sans_evenement_l_attente_est_progressive_de_0_5_s_a_5_s():
    horloge = Horloge()
    visites = vivre_a_vide(horloge, vides=8, reveil=lambda: False)
    pauses = [apres - avant for avant, apres in zip(visites, visites[1:], strict=False)]
    assert pauses[0] == pytest.approx(0.5, abs=0.01)
    assert pauses[1] == pytest.approx(1.0, abs=0.01) and pauses[2] == pytest.approx(2.0, abs=0.01)
    assert all(a <= b + 0.01 for a, b in zip(pauses, pauses[1:], strict=False))  # jamais décroissante
    assert max(pauses) <= ATTENTE_FILE_S + 0.01  # jamais plus de 5 s
    assert pauses[-1] == pytest.approx(5.0, abs=0.01)


def test_une_visite_qui_prend_des_pages_remet_l_attente_a_0_5_s():
    horloge = Horloge()
    visites: list[float] = []

    def visiter(_pages, _alea):
        visites.append(horloge.dormi)
        n = len(visites)
        if n in (1, 2, 3, 5):
            return bilan("attente", 0)  # à vide
        if n == 4:
            return bilan("attente", 3)  # des pages prises : la série à vide est rompue
        return bilan("finie", 5, fini=True)

    vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME, horloge=horloge, dormir=horloge.dormir, seuil_usure=None, reveil=lambda: False
    )
    pauses = [apres - avant for avant, apres in zip(visites, visites[1:], strict=False)]
    assert pauses[2] > 1.5  # la 3e attente à vide : 2 s
    assert pauses[4] == pytest.approx(0.5, abs=0.05)  # la pause après la visite à vide qui suit les pages prises


def test_un_evenement_reveille_l_identite_bien_avant_le_plafond():
    horloge = Horloge()
    fin, visites = vivre(horloge, reveil=lambda: horloge.dormi >= 2.0)  # l'événement arrive 2 s après le départ
    assert fin == "fini" and len(visites) == 2
    attente = visites[1] - visites[0]
    assert attente < 2.0 + 2 * PAS_REVEIL_S


def test_la_demande_d_arret_coupe_l_attente():
    horloge = Horloge()
    visites: list[float] = []

    def visiter(_pages, _alea):
        visites.append(horloge.dormi)
        return bilan("attente", 0)  # toujours à vide

    fin = vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME, horloge=horloge, dormir=horloge.dormir, seuil_usure=None,
        reveil=lambda: False, arret=lambda: horloge.dormi > 3.0,
    )  # fmt: skip
    assert fin == "interrompue" and horloge.dormi < 3.0 + 2 * ATTENTE_FILE_S


def test_sans_reveil_fourni_l_attente_est_aussi_progressive():
    horloge = Horloge()
    visites = vivre_a_vide(horloge, vides=8, reveil=None)
    pauses = [apres - avant for avant, apres in zip(visites, visites[1:], strict=False)]
    assert pauses[0] == pytest.approx(0.5, abs=0.01) and max(pauses) <= ATTENTE_FILE_S + 0.01


def test_une_identite_verrouillee_par_un_autre_processus_attend_sa_liberation_sans_boucle_a_vide():
    """Relecture, point 6 : la file contient des pages (`reveil` toujours vrai) mais l'identité est tenue ailleurs :
    chaque refus est suivi d'une pause bornée, jamais d'un nouvel essai immédiat."""
    horloge = Horloge()
    essais: list[float] = []

    def visiter(_pages, _alea):
        essais.append(horloge.dormi)
        if len(essais) <= 3:
            raise ident.IdentiteRefusee("identité 'ident-a' utilisée par un autre processus")
        return bilan("finie", 5, fini=True)

    fin = vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME, horloge=horloge, dormir=horloge.dormir, seuil_usure=None, reveil=lambda: True
    )
    assert fin == "fini" and len(essais) == 4
    pauses = [apres - avant for avant, apres in zip(essais, essais[1:], strict=False)]
    assert all(1.0 <= p <= ATTENTE_FILE_S + 1 for p in pauses), pauses  # une vraie pause, bornée


# ── L'événement lu dans l'état partagé ──────────────────────────────────────────────────────────


def _etat_avec(tmp_path, etats: list[str]):
    from wisp.etat import Etat

    etat = Etat(tmp_path / "etat.sqlite3")
    passe = etat.ouvrir_passe("r", "e", "t", "c", {}, {}, "2026-12-03T12:00:00")
    for i, nom in enumerate(etats):
        etat._cx.execute(
            "INSERT INTO pages (passe, adresse, canon, type, etat, seq) VALUES (?, ?, ?, 'p', ?, ?)",
            (passe, f"http://h/{i}", f"http://h/{i}", nom, i),
        )
    etat._cx.commit()
    etat.fermer()


def test_l_evenement_de_la_file_dit_page_revenue_ou_plus_personne_ne_tient_rien(tmp_path):
    from wisp.cli.recolte.partagee import _reveil_de_la_file

    reveil = _reveil_de_la_file(str(tmp_path))
    assert reveil() is False  # aucun état : pas d'événement
    _etat_avec(tmp_path, ["faite", "en_cours"])  # une autre identité tient la dernière page
    assert reveil() is False


def test_une_page_a_faire_reveille(tmp_path):
    from wisp.cli.recolte.partagee import _reveil_de_la_file

    _etat_avec(tmp_path, ["faite", "en_cours", "a_faire"])
    assert _reveil_de_la_file(str(tmp_path))() is True


def test_plus_aucune_page_en_cours_reveille(tmp_path):
    from wisp.cli.recolte.partagee import _reveil_de_la_file

    _etat_avec(tmp_path, ["faite", "faite"])
    assert _reveil_de_la_file(str(tmp_path))() is True
