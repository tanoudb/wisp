"""Les options de connexion de la session à empreinte : ECH en GREASE et hôte résolu une fois (épinglé).

Cause des arrêts de 2 à 10 s de `curl_cffi` : avec l'empreinte de Chrome, libcurl demande l'enregistrement DNS HTTPS
(type 65) de l'hôte à chaque nouvelle connexion pour trouver une configuration ECH ; sur un résolveur qui tarde à y
répondre, chaque fil attend plusieurs secondes. En GREASE, libcurl envoie la même extension ECH (celle que Chrome envoie
sans configuration) sans interroger le DNS : la poignée TLS est la même, la recherche disparaît. La preuve d'identité de
la poignée se lit sur un ClientHello capté en local. Les résolutions simultanées des fils (adresses A et AAAA) attendent
aussi : l'hôte est résolu une fois par le système et épinglé (`CURLOPT_RESOLVE`)."""

from __future__ import annotations

import socket
import threading
from typing import Any

import pytest
from curl_cffi import CurlOpt

from wisp.rapide import MoteurRapide, options_de_connexion

EXTENSION_ECH = 0xFE0D


def test_les_options_de_connexion_mettent_l_ech_en_grease():
    assert options_de_connexion()[CurlOpt.ECH] == b"grease"


def test_chaque_session_du_moteur_porte_les_options(monkeypatch):
    vues: list[dict[str, Any]] = []

    class FausseSession:
        def __init__(self, **options: Any) -> None:
            vues.append(options)
            self.cookies = type("C", (), {"jar": []})()

        def close(self) -> None:
            pass

    monkeypatch.setattr("curl_cffi.requests.Session", FausseSession)
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",))
    moteur.ouvrir()
    fil = threading.Thread(target=moteur._session_du_fil)
    fil.start()
    fil.join()
    assert len(vues) == 2  # la session du fil principal et celle d'un fil de lecture
    assert all(v["curl_options"][CurlOpt.ECH] == b"grease" for v in vues)
    assert all(v["impersonate"] == "chrome" for v in vues)


def _extensions(hello: bytes) -> list[int]:
    corps = hello[5:]
    position = 4 + 2 + 32
    position += 1 + corps[position]
    position += 2 + int.from_bytes(corps[position : position + 2], "big")
    position += 1 + corps[position]
    fin = position + 2 + int.from_bytes(corps[position : position + 2], "big")
    position += 2
    types: list[int] = []
    while position + 4 <= fin:
        types.append(int.from_bytes(corps[position : position + 2], "big"))
        position += 4 + int.from_bytes(corps[position + 2 : position + 4], "big")
    return types


def _hello_de(options_session: dict[str, Any]) -> list[int]:
    """Les extensions réelles (sans GREASE, triées : Chrome mélange leur ordre) du ClientHello d'une session."""
    from curl_cffi import requests

    ecoute = socket.socket()
    ecoute.bind(("127.0.0.1", 0))
    ecoute.listen(1)
    recu: list[bytes] = []

    def servir() -> None:
        connexion, _ = ecoute.accept()
        recu.append(connexion.recv(4096))
        connexion.close()

    fil = threading.Thread(target=servir, daemon=True)
    fil.start()
    try:
        with requests.Session(impersonate="chrome", verify=False, **options_session) as session:
            session.get(f"https://localhost:{ecoute.getsockname()[1]}/", timeout=3)
    except Exception:  # noqa: BLE001 — le serveur ferme sans répondre : l'erreur attendue
        pass
    fil.join(3)
    ecoute.close()
    assert recu, "aucun ClientHello reçu"
    return sorted(t for t in _extensions(recu[0]) if t & 0x0F0F != 0x0A0A)


@pytest.mark.integration
def test_la_poignee_tls_garde_les_memes_extensions_ech_comprise():
    ordinaire = _hello_de({})
    assert EXTENSION_ECH in ordinaire  # le profil Chrome annonce l'extension ECH
    assert _hello_de({"curl_options": options_de_connexion()}) == ordinaire


class SessionEspionne:
    """Une session qui ne sort pas : elle note les options libcurl au moment de chaque lecture."""

    vues: list[dict[Any, Any]] = []

    def __init__(self, **options: Any) -> None:
        self.curl_options: dict[Any, Any] = dict(options.get("curl_options") or {})
        self.cookies = type("C", (), {"jar": []})()

    def get(self, adresse: str, **_options: Any) -> Any:
        SessionEspionne.vues.append(dict(self.curl_options))
        return type("R", (), {"status_code": 200, "headers": {}, "text": "<html></html>"})()

    def close(self) -> None:
        pass


@pytest.fixture
def espion(monkeypatch):
    SessionEspionne.vues = []
    monkeypatch.setattr("curl_cffi.requests.Session", SessionEspionne)
    return SessionEspionne


def moteur_avec(resoudre) -> MoteurRapide:
    moteur = MoteurRapide(("*",), ("hote.test",), resoudre=resoudre)  # périmètre illimité : aucun DNS hors du test
    moteur.ouvrir()
    return moteur


def test_l_hote_est_resolu_une_fois_et_epingle_pour_toutes_les_lectures_de_tous_les_fils(espion):
    appels: list[tuple[str, int]] = []

    def resoudre(hote: str, port: int) -> list[str]:
        appels.append((hote, port))
        return ["203.0.113.7", "2001:db8::7"]

    moteur = moteur_avec(resoudre)
    moteur.lire("http://hote.test:8080/a")
    fil = threading.Thread(target=moteur.lire, args=("http://hote.test:8080/b",))
    fil.start()
    fil.join()
    moteur.lire("http://hote.test:8080/c")
    assert appels == [("hote.test", 8080)]
    assert len(espion.vues) == 3
    assert all(v[CurlOpt.RESOLVE] == [b"hote.test:8080:203.0.113.7,[2001:db8::7]"] for v in espion.vues)
    assert all(v[CurlOpt.ECH] == b"grease" for v in espion.vues)  # les options de connexion restent


def test_la_resolution_est_refaite_apres_la_duree_de_garde(espion, monkeypatch):
    appels: list[str] = []
    horloge = [1000.0]
    monkeypatch.setattr("wisp.rapide.time.monotonic", lambda: horloge[0])
    moteur = moteur_avec(lambda hote, port: appels.append(hote) or ["203.0.113.7"])
    moteur.lire("http://hote.test/a")
    horloge[0] += 10
    moteur.lire("http://hote.test/b")
    assert len(appels) == 1
    horloge[0] += 600
    moteur.lire("http://hote.test/c")
    assert len(appels) == 2


def test_une_resolution_qui_echoue_n_epingle_rien_et_la_lecture_continue(espion):
    def panne(hote: str, port: int) -> list[str]:
        raise OSError("résolveur muet")

    moteur = moteur_avec(panne)
    assert moteur.lire("http://hote.test/a").statut == 200
    assert CurlOpt.RESOLVE not in espion.vues[0]


def test_une_adresse_ip_n_est_pas_resolue(espion):
    appels: list[str] = []
    moteur = moteur_avec(lambda hote, port: appels.append(hote) or ["1.2.3.4"])
    moteur.lire("http://127.0.0.1:9/a")
    assert appels == [] and CurlOpt.RESOLVE not in espion.vues[0]
