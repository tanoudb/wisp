"""Le magasin de CA du client HTTP : nommé (`--cafile`, `cafile:` de la recette, `WISP_CAFILE`), jamais coupé.

Mesuré le 13/12/2026 (`/Volumes/ssd 1 to /ecosysteme-hermes/rapports/droits-defi-interencheres-2026-12-13.md`) :
`robots.txt` d'Interenchères sert une chaîne complète (feuille ← intermédiaire ← `Certum Trusted Root CA`), et
pourtant le client HTTP de Wisp levait `CertificateVerifyError` : le magasin de `curl_cffi` n'est pas celui du venv
(la racine manquait), et `verify=certifi.where()` lisait (on tombait sur le défi). Ici : un serveur HTTPS local signé
par une CA de test **présente seulement dans un cafile** ; la lecture passe quand le magasin est nommé (ou celui du
venv), et échoue nettement, avec un message qui nomme le magasin, sinon. Aucune vérification n'est jamais coupée.
"""

from __future__ import annotations

import http.server
import json
import shutil
import ssl
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import certifi
import pytest
from curl_cffi.requests.exceptions import CertificateVerifyError

from wisp import cli
from wisp.magasins import controler_cafile, magasin
from wisp.profil import explication_certificat
from wisp.rapide import MoteurRapide, recuperer
from wisp.robots_lecteur import LecteurRobots

OPENSSL = shutil.which("openssl")
sans_openssl = pytest.mark.skipif(OPENSSL is None, reason="openssl absent : la CA de test ne peut pas être écrite")
CA_CNF = """[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no
[dn]
CN = Wisp test root CA
[v3_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
"""
SRV_CNF = """[req]
distinguished_name = dn
prompt = no
[dn]
CN = 127.0.0.1
[v3_srv]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1
"""


def _openssl(*arguments: str) -> None:
    assert OPENSSL is not None
    subprocess.run([OPENSSL, *arguments], check=True, capture_output=True)


@pytest.fixture(scope="module")
def magasins(tmp_path_factory) -> tuple[Path, Path, Path]:
    """La CA de test (`ca.pem`, la seule à porter la racine) et le certificat du serveur signé par elle."""
    dossier = tmp_path_factory.mktemp("tls")
    (dossier / "ca.cnf").write_text(CA_CNF, encoding="utf-8")
    (dossier / "srv.cnf").write_text(SRV_CNF, encoding="utf-8")
    ca, srv, cle = dossier / "ca.pem", dossier / "srv.pem", dossier / "srv.key"
    _openssl(
        "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(dossier / "ca.key"), "-out", str(ca),
        "-days", "2", "-config", str(dossier / "ca.cnf"),
    )  # fmt: skip
    _openssl(
        "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(cle), "-out", str(dossier / "srv.csr"),
        "-config", str(dossier / "srv.cnf"),
    )  # fmt: skip
    _openssl(
        "x509", "-req", "-in", str(dossier / "srv.csr"), "-CA", str(ca), "-CAkey", str(dossier / "ca.key"),
        "-CAcreateserial", "-out", str(srv), "-days", "2", "-extfile", str(dossier / "srv.cnf"),
        "-extensions", "v3_srv",
    )  # fmt: skip
    return ca, srv, cle


pytestmark = sans_openssl


class _Gestionnaire(http.server.BaseHTTPRequestHandler):
    """`/robots.txt` (autorise tout), `/page` (une page à lire), le reste 404."""

    def do_GET(self):  # noqa: N802 — le nom est celui de `http.server`
        if self.path.startswith("/robots.txt"):
            corps, type_contenu = b"User-agent: *\nAllow: /\n", "text/plain"
        elif self.path.startswith("/page"):
            corps, type_contenu = b"<html><body>ok</body></html>", "text/html"
        else:
            corps, type_contenu = b"introuvable", "text/plain"
        self.send_response(200 if self.path.startswith(("/robots.txt", "/page")) else 404)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — la signature de `http.server`
        pass


@pytest.fixture
def site(magasins) -> Iterator[str]:
    """Un serveur HTTPS local dont la chaîne est signée par la CA de test : rend sa racine `https://…`."""
    ca, srv, cle = magasins
    serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Gestionnaire)
    contexte = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexte.load_cert_chain(str(srv), str(cle))
    serveur.socket = contexte.wrap_socket(serveur.socket, server_side=True)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{serveur.server_port}"
    finally:
        serveur.shutdown()
        serveur.server_close()


@pytest.fixture(autouse=True)
def sans_cafile_regle(monkeypatch):
    """`WISP_CAFILE` du poste ne change pas ce que ces tests mesurent (sauf le test qui le pose exprès)."""
    monkeypatch.delenv("WISP_CAFILE", raising=False)


# ── Le magasin nommé ────────────────────────────────────────────────────────────────────────────────
def test_sans_magasin_nomme_le_magasin_est_celui_du_venv():
    assert magasin() == certifi.where()  # le `certifi` du venv, jamais celui de `curl_cffi`
    assert magasin(None) == magasin()


def test_un_magasin_nomme_est_le_fichier_donne(magasins):
    ca, _, _ = magasins
    assert magasin(ca) == str(ca.resolve())
    assert magasin(str(ca)) == str(ca.resolve())  # un chemin en texte ou en `Path` : le même magasin


def test_wisp_cafile_nomme_le_magasin_sans_option(magasins, monkeypatch):
    ca, _, _ = magasins
    monkeypatch.setenv("WISP_CAFILE", str(ca))
    assert magasin() == str(ca.resolve())


@pytest.mark.parametrize(
    "valeur, motif",
    [
        ("/chemin/qui/n/existe/pas/ca.pem", "n'existe pas"),
        ("{dossier}", "n'est pas un fichier"),
        ("{sans_pem}", "aucun certificat PEM"),
    ],
)
def test_un_magasin_nomme_qui_ne_porte_rien_est_refuse(tmp_path, valeur, motif):
    sans_pem = tmp_path / "sans-pem.pem"
    sans_pem.write_text("pas un certificat\n", encoding="utf-8")
    valeur = valeur.format(dossier=tmp_path, sans_pem=sans_pem)
    with pytest.raises(ValueError, match=motif):
        controler_cafile(valeur)
    assert controler_cafile(None) is None and controler_cafile("") is None


# ── Le cas local : une CA de test présente seulement dans un cafile ────────────────────────────────
def test_le_site_signe_par_la_ca_du_cafile_se_lit_avec_le_magasin_nomme(site, magasins):
    ca, _, _ = magasins
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), cafile=ca)
    try:
        reponse = moteur.lire(f"{site}/page")
    finally:
        moteur.fermer()
    assert reponse.statut == 200
    assert "ok" in reponse.html


def test_le_venv_ne_porte_pas_la_racine_du_site_et_le_refus_dit_le_magasin(site, magasins):
    ca, _, _ = magasins
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), cafile=certifi.where())
    try:
        with pytest.raises(CertificateVerifyError) as refus:
            moteur.lire(f"{site}/page")
    finally:
        moteur.fermer()
    assert str(ca.resolve()) not in str(refus.value)  # le magasin n'est pas dans l'erreur brute du client
    explication = explication_certificat(str(refus.value))
    assert "magasin" in explication and "racine" in explication
    assert "Wisp ne désactive jamais cette vérification" in explication


def test_recuperer_nomme_aussi_le_magasin_du_site_local(site, magasins):
    ca, _, _ = magasins
    analyseur = recuperer(f"{site}/page", hotes=("127.0.0.1",), cafile=ca)
    assert "ok" in analyseur.tout_le_texte()  # la lecture passe avec la chaîne nommée


def test_le_lecteur_de_robots_nomme_son_magasin(site, magasins, tmp_path):
    ca, _, _ = magasins
    lecteur = LecteurRobots(["127.0.0.1"], cafile=ca, sans_cache=True, dossier=tmp_path / "c")
    lecture = lecteur.lire(site)
    assert lecture.statut == 200 and "Allow: /" in lecture.texte
    # sans ce magasin (celui du venv), la lecture échoue nettement, et le message dit la cause, jamais un
    # intermédiaire non envoyé à tort
    autre = LecteurRobots(["127.0.0.1"], cafile=certifi.where(), sans_cache=True, dossier=tmp_path / "d")
    refus = autre.lire(site)
    assert refus.statut is None
    assert refus.erreur is not None and "CertificateVerifyError" in refus.erreur
    assert "racine" in explication_certificat(refus.erreur)


# ── Aucun moyen de couper la vérification ─────────────────────────────────────────────────────────
def test_le_moteur_ne_prend_pas_de_booléen_de_vérification():
    with pytest.raises(TypeError):
        MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)  # type: ignore[unknown-argument]
    with pytest.raises(TypeError):
        LecteurRobots(["127.0.0.1"], verifier_tls=False)  # type: ignore[unknown-argument]


# ── La commande : `--cafile`, puis `cafile:` de la recette ────────────────────────────────────────
def _recette(site: str, cafile: str | None = None) -> str:
    magasin_ligne = f"cafile: {json.dumps(cafile)}\n" if cafile is not None else ""
    return f"""recette: 1
nom: tls
hotes: [127.0.0.1]
{magasin_ligne}depart: [{{url: '{site}/page', type: page}}]
rythme: libre
pages:
  page:
    url: '^/page$'
    requis: "body"
    enregistrements:
      - collection: pages
        cle: titre
        champs:
          titre: {{css: "body"}}
"""


def test_la_commande_lit_avec_le_cafile_donne(tmp_path, site, magasins, capsys):
    ca, _, _ = magasins
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(_recette(site), encoding="utf-8")
    code = cli.main(
        ["recolte", "essayer", str(chemin), f"{site}/page", "--moteur", "http", "--cafile", str(ca)]
    )
    assert code == 0, capsys.readouterr().out
    assert "ok" in capsys.readouterr().out


def test_la_commande_refuse_le_site_sans_ce_magasin(tmp_path, site, magasins, capsys):
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(_recette(site), encoding="utf-8")
    code = cli.main(
        ["recolte", "essayer", str(chemin), f"{site}/page", "--moteur", "http", "--cafile", certifi.where()]
    )
    assert code != 0
    sortie = capsys.readouterr()
    assert "certificat" in sortie.err and "magasin" in sortie.err


def test_la_recette_nomme_aussi_le_magasin(tmp_path, site, magasins):
    ca, _, _ = magasins
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(_recette(site, cafile=str(ca)), encoding="utf-8")
    assert cli.main(["recolte", "essayer", str(chemin), f"{site}/page", "--moteur", "http"]) == 0


def test_la_commande_refuse_un_cafile_absent(tmp_path):
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(_recette("https://127.0.0.1:1"), encoding="utf-8")
    code = cli.main(
        ["recolte", "essayer", str(chemin), "https://127.0.0.1:1/page", "--cafile", str(tmp_path / "absent.pem")]
    )
    assert code == 2  # refusé avant toute requête
