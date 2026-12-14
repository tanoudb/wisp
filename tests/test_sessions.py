"""Tests des sessions persistantes (`wisp.sessions`, `wisp.api`) : chemins, droits, verrou, site, proxy.

Aucun navigateur : `_lancer_contexte` est remplacé par un faux contexte.
"""

from __future__ import annotations

import json
import stat

import pytest

from wisp import api, sessions
from wisp.sessions import SessionRefusee


class FauxPage:
    def __init__(self, titre: str = "Accueil") -> None:
        self.titre = titre
        self.urls: list[str] = []
        self.fermee = False

    def goto(self, url: str, timeout: int = 0) -> None:
        self.urls.append(url)

    def title(self) -> str:
        return self.titre

    def wait_for_timeout(self, _ms: int) -> None:
        pass

    def wait_for_load_state(self, *_a, **_k) -> None:
        pass

    def content(self) -> str:
        return "<html>ok</html>"

    def inner_text(self, _sel: str) -> str:
        return "ok"

    def close(self) -> None:
        self.fermee = True


class FauxContexte:
    def __init__(self) -> None:
        self.pages: list[FauxPage] = []
        self.ferme = False

    def new_page(self) -> FauxPage:
        page = FauxPage()
        self.pages.append(page)
        return page

    def close(self) -> None:
        self.ferme = True


class FauxPilote:
    def __init__(self) -> None:
        self.arrete = False

    def stop(self) -> None:
        self.arrete = True


@pytest.fixture(autouse=True)
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_SESSIONS", str(tmp_path / "sessions"))
    monkeypatch.delenv("WISP_PROXY", raising=False)
    lances: list[tuple] = []

    def faux_lanceur(profil, proxy, channel):
        pilote, contexte = FauxPilote(), FauxContexte()
        lances.append((profil, proxy, channel, pilote, contexte))
        return pilote, contexte

    monkeypatch.setattr(sessions, "_lancer_contexte", faux_lanceur)
    yield lances
    for nom in list(sessions._OUVERTES):
        sessions.fermer_session(nom)


# ── Chemins et droits ───────────────────────────────────────────────────────


def test_nom_invalide_refuse() -> None:
    for mauvais in ("", "Majuscule", "../evasion", "a/b", "-tiret", "x" * 41):
        with pytest.raises(ValueError):
            sessions.verifier_nom(mauvais)


def test_racine_suit_wisp_sessions(tmp_path) -> None:
    assert sessions.racine_sessions() == tmp_path / "sessions"
    assert sessions.dossier_profil("compte-1") == tmp_path / "sessions" / "compte-1" / "chrome"


def test_racine_suit_le_dossier_de_travail_sans_wisp_sessions(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("WISP_SESSIONS", raising=False)
    monkeypatch.delenv("WISP_OUTPUTS", raising=False)
    travail = tmp_path / "projet" / "var" / "wisp"
    monkeypatch.setenv("WISP_RACINE", str(travail))
    monkeypatch.setenv("HOME", str(tmp_path / "maison"))
    assert sessions.racine_sessions() == travail / "outputs" / "sessions"
    dossier = sessions.dossier_session("s", creer=True)  # le profil s'écrit dans le projet
    assert dossier == travail / "outputs" / "sessions" / "s"
    assert dossier.is_dir() and not (tmp_path / "maison" / ".wisp").exists()  # rien dans le HOME


def test_racine_suit_wisp_outputs(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("WISP_SESSIONS", raising=False)
    monkeypatch.setenv("WISP_RACINE", str(tmp_path / "projet" / "var" / "wisp"))
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "ecritures"))
    assert sessions.racine_sessions() == tmp_path / "ecritures" / "sessions"


def test_installe_sans_variable_ecrit_dans_l_etat_de_l_utilisateur(tmp_path, monkeypatch) -> None:
    from wisp import reglages  # noqa: PLC0415 — le faux paquet installé se pose ensuite

    monkeypatch.delenv("WISP_SESSIONS", raising=False)
    monkeypatch.delenv("WISP_RACINE", raising=False)
    monkeypatch.delenv("WISP_OUTPUTS", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    monkeypatch.setenv("HOME", str(tmp_path / "maison"))
    monkeypatch.setattr(reglages, "PAQUET", tmp_path / "env" / "lib" / "python3.14" / "site-packages" / "wisp")
    assert reglages.est_installe()
    assert sessions.racine_sessions() == tmp_path / "etat" / "wisp" / "outputs" / "sessions"
    assert not (tmp_path / "maison" / ".wisp").exists()  # jamais ~/.wisp/sessions


def test_dossier_cree_en_0700_et_resserre(tmp_path) -> None:
    ancien = tmp_path / "sessions" / "s1"
    ancien.mkdir(parents=True, mode=0o755)
    ancien.chmod(0o755)
    dossier = sessions.dossier_session("s1", creer=True)
    assert stat.S_IMODE(dossier.stat().st_mode) == 0o700
    assert stat.S_IMODE((dossier / "chrome").stat().st_mode) == 0o700
    assert stat.S_IMODE(dossier.parent.stat().st_mode) in (0o700, 0o755)  # la racine existait déjà


def test_sans_creer_rien_n_est_cree(tmp_path) -> None:
    sessions.dossier_session("absente")
    assert not (tmp_path / "sessions").exists()


def test_lien_symbolique_refuse(tmp_path) -> None:
    (tmp_path / "sessions").mkdir()
    (tmp_path / "ailleurs").mkdir()
    (tmp_path / "sessions" / "piege").symlink_to(tmp_path / "ailleurs")
    with pytest.raises(SessionRefusee):
        sessions.dossier_session("piege", creer=True)


# ── Verrou ──────────────────────────────────────────────────────────────────


def test_verrou_exclusif_puis_libere() -> None:
    dossier = sessions.dossier_session("v", creer=True)
    premier = sessions.prendre_verrou(dossier)
    with pytest.raises(SessionRefusee):
        sessions.prendre_verrou(dossier)
    sessions.liberer_verrou(premier)
    sessions.liberer_verrou(sessions.prendre_verrou(dossier))


# ── Site et proxy ───────────────────────────────────────────────────────────


def test_hote_de_et_meme_site() -> None:
    assert sessions.hote_de("https://WWW.Exemple.fr/a?b=1") == "www.exemple.fr"
    with pytest.raises(ValueError):
        sessions.hote_de("ftp://exemple.fr")
    assert sessions.meme_site("www.exemple.fr", "exemple.fr")
    assert not sessions.meme_site("pasexemple.fr", "exemple.fr")
    assert not sessions.meme_site("exemple.fr.evil.com", "exemple.fr")


def test_proxy_avec_identifiants_refuse_et_non_note() -> None:
    with pytest.raises(ValueError) as erreur:
        sessions.ouvrir_session("p", proxy="http://moi:secret@h:8080")
    assert "secret" not in str(erreur.value)
    assert not (sessions.dossier_session("p") / "session.json").exists()


def test_proxy_note_a_l_ouverture_et_repris(racine) -> None:
    sessions.ouvrir_session("p", proxy="http://127.0.0.1:8888")
    sessions.fermer_session("p")
    reprise = sessions.ouvrir_session("p")  # sans proxy : reprend celui de la session
    assert reprise.proxy == "http://127.0.0.1:8888"
    assert racine[-1][1] == "http://127.0.0.1:8888"


def test_autre_proxy_refuse_a_la_reouverture() -> None:
    sessions.ouvrir_session("p", proxy="http://127.0.0.1:8888")
    sessions.fermer_session("p")
    with pytest.raises(SessionRefusee):
        sessions.ouvrir_session("p", proxy="http://127.0.0.1:9999")


def test_wisp_proxy_pris_a_la_premiere_ouverture_seulement(monkeypatch) -> None:
    monkeypatch.setenv("WISP_PROXY", "http://127.0.0.1:8888")
    sessions.ouvrir_session("p")
    sessions.fermer_session("p")
    monkeypatch.setenv("WISP_PROXY", "http://127.0.0.1:1111")
    assert sessions.ouvrir_session("p").proxy == "http://127.0.0.1:8888"


def test_une_session_un_site() -> None:
    sessions.ouvrir_session("s", url="https://www.exemple.fr/login")
    notes = json.loads((sessions.dossier_session("s") / "session.json").read_text())
    assert notes["site"] == "www.exemple.fr"
    dossier = sessions.dossier_session("s")
    sessions.verifier_ou_noter_site(dossier, "www.exemple.fr")
    with pytest.raises(SessionRefusee):
        sessions.verifier_ou_noter_site(dossier, "autre.com")


def test_notes_sans_mot_de_passe_et_en_0600() -> None:
    sessions.ouvrir_session("s", proxy="http://127.0.0.1:8888", url="https://exemple.fr")
    fichier = sessions.dossier_session("s") / "session.json"
    assert stat.S_IMODE(fichier.stat().st_mode) == 0o600
    assert set(json.loads(fichier.read_text())) == {"nom", "creee_le", "site", "proxy"}


# ── Ouverture / fermeture ───────────────────────────────────────────────────


def test_ouvrir_laisse_ouvert_fermer_garde_le_profil(racine) -> None:
    session = sessions.ouvrir_session("s", url="https://exemple.fr/login")
    profil, _proxy, channel, pilote, contexte = racine[-1]
    assert profil == sessions.dossier_profil("s") and channel == "chrome"
    assert not contexte.ferme and sessions.session_ouverte("s") is session
    assert contexte.pages[0].urls == ["https://exemple.fr/login"]
    assert sessions.fermer_session("s") is True
    assert contexte.ferme and pilote.arrete and sessions.session_ouverte("s") is None
    assert profil.is_dir()  # le profil reste
    assert sessions.fermer_session("s") is False


def test_session_deja_ouverte_refusee_et_verrou_rendu_a_la_fermeture() -> None:
    sessions.ouvrir_session("s")
    with pytest.raises(SessionRefusee):
        sessions.ouvrir_session("s")
    sessions.fermer_session("s")
    sessions.ouvrir_session("s")  # le verrou a été rendu


def test_verrou_pris_ailleurs_refuse_l_ouverture() -> None:
    dossier = sessions.dossier_session("s", creer=True)
    verrou = sessions.prendre_verrou(dossier)
    with pytest.raises(SessionRefusee):
        sessions.ouvrir_session("s")
    sessions.liberer_verrou(verrou)


def test_echec_du_lancement_rend_le_verrou(monkeypatch) -> None:
    def casse(*_a):
        raise OSError("Chrome absent")

    monkeypatch.setattr(sessions, "_lancer_contexte", casse)
    with pytest.raises(OSError):
        sessions.ouvrir_session("s")
    sessions.liberer_verrou(sessions.prendre_verrou(sessions.dossier_session("s")))


# ── lire_page(session=...) ──────────────────────────────────────────────────


def test_lire_page_session_inconnue_refusee() -> None:
    with pytest.raises(SessionRefusee):
        api.lire_page("https://exemple.fr", session="jamais-ouverte")


def test_lire_page_session_ouverte_ici_utilise_le_meme_profil(racine) -> None:
    session = sessions.ouvrir_session("s", url="https://exemple.fr")
    assert api.lire_page("https://exemple.fr/espace", session="s") == "<html>ok</html>"
    assert api.lire_page("https://exemple.fr/espace", session="s", rendu=True) == "ok"
    assert len(racine) == 1  # aucun second lancement : le contexte ouvert est réutilisé
    assert session.contexte.pages[-1].fermee


def test_lire_page_session_fermee_relance_le_profil_persistant(racine) -> None:
    sessions.ouvrir_session("s", proxy="http://127.0.0.1:8888", url="https://exemple.fr")
    sessions.fermer_session("s")
    assert api.lire_page("https://exemple.fr/espace", session="s") == "<html>ok</html>"
    profil, proxy, _canal, pilote, contexte = racine[-1]
    assert profil == sessions.dossier_profil("s") and proxy == "http://127.0.0.1:8888"
    assert contexte.ferme and pilote.arrete
    sessions.liberer_verrou(sessions.prendre_verrou(sessions.dossier_session("s")))  # verrou rendu


def test_lire_page_session_autre_site_ou_autre_proxy_refuse() -> None:
    sessions.ouvrir_session("s", proxy="http://127.0.0.1:8888", url="https://exemple.fr")
    sessions.fermer_session("s")
    with pytest.raises(SessionRefusee):
        api.lire_page("https://autre.com", session="s")
    with pytest.raises(SessionRefusee):
        api.lire_page("https://exemple.fr", session="s", proxy="http://127.0.0.1:9999")


def test_lire_page_session_prise_par_un_autre_processus_refusee() -> None:
    sessions.ouvrir_session("s", url="https://exemple.fr")
    sessions.fermer_session("s")
    verrou = sessions.prendre_verrou(sessions.dossier_session("s"))
    with pytest.raises(SessionRefusee):
        api.lire_page("https://exemple.fr", session="s")
    sessions.liberer_verrou(verrou)


def test_facade_expose_les_trois_fonctions() -> None:
    assert {"lire_page", "ouvrir_session", "fermer_session"} <= set(api.__all__)
