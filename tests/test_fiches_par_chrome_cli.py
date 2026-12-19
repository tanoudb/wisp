"""Essais réels du 07/12, tour 6, de bout en bout : la commande `wisp "<demande>" <adresse> --essai` sur un faux site
local dont la recherche répond par un défi à un client sans JavaScript. Le vrai Chrome le passe, lit la liste (bloc JSON
de la page rendue), puis les fiches avec la même session ; l'échantillon ne rouvre rien. Valeurs inventées."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp import DriverWisp, cli

DEMANDE = "titre, prix, description, ville et lien de chaque annonce"
# Le défi se résout seul (cookie puis rechargement) : seul un navigateur avec JavaScript passe ; le marqueur est inline
DEFI = (
    "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'};"
    "document.cookie='passe=ok;path=/';setTimeout(function(){location.reload()},300)</script></body></html>"
)
AUTRE_DEFI = (  # se résout seul : cookie puis rechargement
    "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'};"
    "setTimeout(function(){document.cookie='solu=1;path=/';location.reload()},1000)</script></body></html>"
)
DEFI_FIXE = "<html><body><p>Vérification.</p><script>var dd={'host':'geo.captcha-delivery.com'};</script></body></html>"


def annonce(i: int, corps: bool = False) -> dict:
    return {
        "subject": f"Mini PC {i}",
        "body": f"Description de l'annonce {i}." if corps else "",
        "price": [100 + i],
        "location": {"city": ("Lyon", "Nantes", "Lille")[i % 3]},
        "url": f"/ad/{700 + i}",
    }


def page(bloc: dict) -> str:
    donnees = json.dumps(bloc)
    return (
        '<html><body><div id="__next"></div>'
        f'<script id="__NEXT_DATA__" type="application/json">{donnees}</script></body></html>'
    )


class Site:
    """`defi_a` : la fiche demandée en n-ième répond par un défi (autonome si `passable`, sinon jamais levé)"""

    def __init__(self, defi_a: int | None = None, passable: bool = True) -> None:
        self.vues: list[tuple[str, str]] = []
        self.cible: str | None = None
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                chemin = self.path
                cookie = self.headers.get("Cookie", "")
                site.vues.append((chemin, cookie))
                statut, corps = 200, ""
                if chemin.startswith("/recherche"):
                    if "passe=ok" in cookie:
                        corps = page({"props": {"pageProps": {"searchData": {"ads": [annonce(i) for i in range(8)]}}}})
                    else:
                        statut, corps = 403, DEFI
                elif chemin.startswith("/ad/"):
                    numero = int(chemin.rsplit("/", 1)[-1]) - 700
                    nombre = len([v for v in site.vues if v[0].startswith("/ad/")])
                    if "passe=ok" not in cookie:
                        statut, corps = 403, "<html><body>Accès refusé</body></html>"
                    elif defi_a is not None and (chemin == site.cible or (site.cible is None and nombre == defi_a)):
                        site.cible = chemin
                        if passable and "solu=1" in cookie:
                            corps = page({"props": {"pageProps": {"ad": annonce(numero, corps=True)}}})
                        else:
                            statut, corps = 403, AUTRE_DEFI if passable else DEFI_FIXE
                    else:
                        corps = page({"props": {"pageProps": {"ad": annonce(numero, corps=True)}}})
                else:
                    statut, corps = 404, "<html><body>introuvable</body></html>"
                octets = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(octets)))
                self.end_headers()
                self.wfile.write(octets)

            def log_message(self, *_: object) -> None:
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.racine = f"http://127.0.0.1:{self.serveur.server_address[1]}"
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def chemins(self, debut: str) -> list[str]:
        return [c for c, _ in self.vues if c.startswith(debut)]


@pytest.fixture(autouse=True)
def _chrome_present():
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)


def lancer(tmp_path, site: Site, *options: str) -> int:
    return cli.main([DEMANDE, f"{site.racine}/recherche?text=mini", "--sortie", str(tmp_path), "--essai", *options])


@pytest.mark.integration
def test_les_fiches_se_lisent_avec_la_session_de_la_liste_et_l_echantillon_ne_rouvre_rien(tmp_path, capsys):
    site = Site()
    code = lancer(tmp_path, site)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    journal = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    assert journal["methode"] == "M4" and journal["mode"] == "essai"
    assert "fiches lues par le même Chrome" in sortie
    lignes = [
        json.loads(ligne)
        for ligne in sorted((tmp_path / "essai").glob("passe-*/annonces.jsonl"))[-1]
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert lignes and all(ligne["description"].startswith("Description de l'annonce") for ligne in lignes)
    # chaque fiche ouverte une seule fois, la liste : le profil en HTTP (défi) puis Chrome (défi puis page)
    fiches = site.chemins("/ad/")
    assert len(fiches) == len(set(fiches)) == 6
    assert len(site.chemins("/recherche")) == 3, site.vues
    recette = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "moteur: navigateur" in recette  # le rythme prudent : hôte non local seulement (test de la fabrique)


@pytest.mark.integration
def test_un_defi_sur_une_fiche_se_passe_comme_sur_la_liste_et_l_essai_continue(tmp_path, capsys):
    site = Site(defi_a=3)
    code = lancer(tmp_path, site)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert "non passé" not in sortie
    lignes = [
        json.loads(ligne)
        for ligne in sorted((tmp_path / "essai").glob("passe-*/annonces.jsonl"))[-1]
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(lignes) == 5 and all(ligne["description"].startswith("Description de l'annonce") for ligne in lignes)
    assert set(site.chemins("/ad/")) == {f"/ad/{700 + i}" for i in range(6)}


@pytest.mark.integration
def test_un_defi_non_passe_sur_une_fiche_arrete_net_code_1_et_garde_les_fiches_lues(tmp_path, capsys):
    site = Site(defi_a=3, passable=False)
    code = lancer(tmp_path, site)
    sortie = capsys.readouterr().out
    assert code == 1, sortie
    assert "défi sur la fiche 3 (DataDome) non passé : aucune autre fiche ouverte" in sortie
    assert set(site.chemins("/ad/")) <= {"/ad/700", "/ad/701", "/ad/702"}
    # les deux fiches lues avant le défi gardent leur description, la ligne du défi ce que la liste a donné
    journal = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    methode = journal["essai"]["methodes"][0]
    assert methode["enregistrements"] == 3
    assert methode["par_champ"]["description"] == pytest.approx(2 / 3)
    assert "non passé" in journal["essai"]["avertissement"]


@pytest.mark.integration
def test_defis_non_ne_lit_aucune_fiche(tmp_path, capsys):
    site = Site()
    code = lancer(tmp_path, site, "--defis", "non")
    sortie = capsys.readouterr().out
    assert code == 3, sortie  # sans Chrome du défi la page de départ reste un défi
    assert site.chemins("/ad/") == []


def lancer_la_recolte(tmp_path, site: Site) -> int:
    return cli.main([DEMANDE, f"{site.racine}/recherche?text=mini", "--sortie", str(tmp_path), "--pages-max", "12"])


@pytest.mark.integration
def test_la_recette_ecrite_fait_ce_que_l_essai_a_fait_et_la_recolte_lit_les_descriptions(tmp_path, capsys):
    site = Site()
    code = lancer_la_recolte(tmp_path, site)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    fichiers = sorted(tmp_path.glob("passe-*/annonces.jsonl"))
    lignes = [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]
    assert len(lignes) == 8
    assert all(ligne["description"].startswith("Description de l'annonce") for ligne in lignes)


@pytest.mark.integration
def test_la_sentinelle_arrete_la_recolte_au_premier_defi_sur_une_fiche(tmp_path, capsys):
    """Le défi arrive pendant la récolte (la 9e fiche demandée au site) : la passe s'arrête, aucune fiche de plus."""
    site = Site(defi_a=9, passable=False)
    code = lancer_la_recolte(tmp_path, site)
    sortie = capsys.readouterr().out
    assert code != 0, sortie
    fiches = site.chemins("/ad/")
    assert len(fiches) == 9, fiches
    import time

    time.sleep(2.5)
    assert set(site.chemins("/ad/")[9:]) <= {site.cible}, "aucune autre fiche après le défi"


@pytest.mark.integration
def test_les_fiches_lues_par_chrome_sont_gardees_et_se_rejouent_hors_ligne(tmp_path, capsys):
    pages = tmp_path / "pages"
    site = Site()
    code = lancer(tmp_path / "essai-1", site, "--garder-pages", str(pages))
    assert code == 0, capsys.readouterr().out
    index = [json.loads(ligne) for ligne in (pages / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    fiches = [p for p in index if "/ad/" in p["adresse"]]
    assert len(fiches) == 6 and all(p["moteur"] == "chrome" and p["statut"] == 200 for p in fiches)
    vues_avant = len(site.vues)
    capsys.readouterr()
    # hors ligne : le serveur ne reçoit plus rien, les lignes sont les mêmes
    code = lancer(tmp_path / "essai-2", site, "--rejouer-pages", str(pages))
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert len(site.vues) == vues_avant

    def lues(dossier):
        fichier = sorted((dossier / "essai").glob("passe-*/annonces.jsonl"))[-1]
        lignes = [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines()]
        for ligne in lignes:
            # `_vu_le` est l'heure de lecture, la seule valeur qui change d'une passe à l'autre (deux passes à cheval
            # sur une seconde donneraient deux textes : `banc_recettes.lignes_du_fichier` l'écarte aussi) ; on vérifie
            # qu'elle est là et lisible, puis on compare le reste tel quel, dans l'ordre.
            assert datetime.fromisoformat(ligne.pop("_vu_le"))
        return lignes

    assert lues(tmp_path / "essai-2") == lues(tmp_path / "essai-1")
