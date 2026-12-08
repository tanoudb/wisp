"""Essais réels du 07/12, tour 6 : les fiches lues par le même Chrome, devant un vrai Chrome et un faux site local.
La liste ne se lit qu'avec Chrome (son bloc JSON est construit par un script), pose un cookie, et les fiches l'exigent ;
une fiche peut répondre par un défi qui se résout seul (passé comme sur la liste) ou qui ne se passe pas (arrêt net).
Valeurs inventées."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from wisp import DriverWisp
from wisp.navigateur import MoteurNavigateur
from wisp.pages_lues import LecteurDeFiches, PagesLues
from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, charger_seuils, essayer
from wisp.qualite import SpecChamp

CHAMPS = [
    SpecChamp("titre", "texte", True),
    SpecChamp("prix", "nombre", True),
    SpecChamp("description", "texte", True),
    SpecChamp("lien", "lien", True),
]
DEFI = (
    "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'};"
    "setTimeout(function(){document.cookie='solu=1';location.reload()},1000)</script></body></html>"
)
DEFI_FIXE = "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'};</script></body></html>"


def annonce(i: int, corps: bool = False) -> dict:
    return {
        "subject": f"Mini PC {i}",
        "body": f"Description de l'annonce {i}." if corps else "",
        "price": [100 + i],
        "url": f"/ad/{700 + i}",
    }


def page(bloc: dict) -> str:
    return (
        '<html><body><div id="__next"></div>'
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(bloc)}</script></body></html>'
    )


class Site:
    """La liste (un squelette dont un script construit le bloc JSON, et un cookie posé à la réponse), des fiches qui
    exigent ce cookie, et un défi à la fiche `defi_a` (1, 2…) : autonome (`passable`, il pose `solu=1` et recharge) ou
    jamais levé. `vues` : (chemin, cookie reçu) dans l'ordre."""

    def __init__(self, defi_a: int | None = None, passable: bool = True) -> None:
        self.vues: list[tuple[str, str]] = []
        site = self
        donnees = {"props": {"pageProps": {"searchData": {"ads": [annonce(i) for i in range(8)]}}}}
        squelette = (
            '<html><body><div id="__next"></div><script>'
            "var s=document.createElement('script');s.id='__NEXT_DATA__';s.type='application/json';"
            f"s.textContent={json.dumps(json.dumps(donnees))};document.body.appendChild(s);"
            "</script></body></html>"
        )

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                chemin = self.path
                cookie = self.headers.get("Cookie", "")
                site.vues.append((chemin, cookie))
                entetes: dict[str, str] = {}
                statut, corps = 200, ""
                if chemin.startswith("/recherche"):
                    corps = squelette
                    entetes["Set-Cookie"] = "passe=ok; Path=/"
                elif chemin.startswith("/ad/"):
                    numero = int(chemin.rsplit("/", 1)[-1]) - 700
                    if "passe=ok" not in cookie:
                        statut, corps = 403, "<html><body>Accès refusé</body></html>"
                    elif defi_a is not None and numero == defi_a - 1 and not (passable and "solu=1" in cookie):
                        statut, corps = 403, DEFI if passable else DEFI_FIXE
                    else:
                        corps = page({"props": {"pageProps": {"ad": annonce(numero, corps=True)}}})
                else:
                    statut, corps = 404, "<html><body>introuvable</body></html>"
                octets = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(octets)))
                for nom, valeur in entetes.items():
                    self.send_header(nom, valeur)
                self.end_headers()
                self.wfile.write(octets)

            def log_message(self, *_: object) -> None:
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.racine = f"http://127.0.0.1:{self.serveur.server_address[1]}"
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def fiches_vues(self) -> list[str]:
        return [chemin for chemin, _ in self.vues if chemin.startswith("/ad/")]


def jouer(site: Site):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": True})
    moteur = MoteurNavigateur(pilote, ("127.0.0.1",), empecher_veille=False)
    pages = PagesLues()
    lecteur = LecteurDeFiches(moteur.lire_fiche, pages, avec_pause=False)
    client = httpx.Client(timeout=10.0)

    def http(adresse: str) -> Reponse:
        r = client.get(adresse)
        return Reponse(r.status_code, adresse, r.text, 5.0, entetes=dict(r.headers))

    acces = Acces(http=http, rendu=pages.garder(moteur.lire), rendu_fiche=lecteur)
    etape = Etape(1, Methode.M7, "page rendue", adresse=f"{site.racine}/recherche", depart=f"{site.racine}/recherche")
    try:
        moteur.ouvrir()
        essai = essayer([etape], CHAMPS, acces, seuils=charger_seuils())
    finally:
        moteur.fermer()
        client.close()
    return essai


@pytest.mark.integration
def test_les_fiches_recoivent_le_cookie_pose_par_la_liste_dans_le_meme_chrome():
    site = Site()
    essai = jouer(site)
    resultat = essai.resultats[0]
    assert essai.retenue is Methode.M4 and resultat.par_champ["description"] == 1.0, resultat.motif
    assert [e["description"] for e in essai.enregistrements][:2] == [
        "Description de l'annonce 0.",
        "Description de l'annonce 1.",
    ]
    fiches = [(c, cookie) for c, cookie in site.vues if c.startswith("/ad/")]
    assert len(fiches) == 6 and all("passe=ok" in cookie for _, cookie in fiches)
    assert [c for c, _ in site.vues if c.startswith("/recherche")] == ["/recherche"]  # la liste : une seule fois


@pytest.mark.integration
def test_un_defi_qui_se_resout_seul_sur_une_fiche_est_passe_et_la_lecture_continue():
    site = Site(defi_a=3)
    essai = jouer(site)
    resultat = essai.resultats[0]
    assert essai.retenue is Methode.M4 and resultat.par_champ["description"] == 1.0, resultat.motif
    assert essai.avertissement is None or "non passé" not in essai.avertissement
    assert sorted(set(site.fiches_vues())) == [f"/ad/{700 + i}" for i in range(6)]
    assert [e["description"] for e in essai.enregistrements][2] == "Description de l'annonce 2."


@pytest.mark.integration
def test_un_defi_impassable_sur_une_fiche_arrete_net_et_garde_les_fiches_lues_avant():
    site = Site(defi_a=3, passable=False)
    essai = jouer(site)
    resultat = essai.resultats[0]
    assert "défi sur la fiche 3 (DataDome) non passé : aucune autre fiche ouverte" in resultat.motif
    assert set(site.fiches_vues()) <= {"/ad/700", "/ad/701", "/ad/702"}, "aucune fiche après le défi"
    time.sleep(1.5)
    assert set(site.fiches_vues()) <= {"/ad/700", "/ad/701", "/ad/702"}
    descriptions = [e.get("description") for e in essai.enregistrements]
    assert descriptions[:2] == ["Description de l'annonce 0.", "Description de l'annonce 1."]
    assert not descriptions[2], "la fiche du défi garde ce que la liste a donné"
    assert essai.avertissement is not None and "non passé" in essai.avertissement
