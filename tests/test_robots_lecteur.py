"""Le lecteur de robots.txt à part : client simple, périmètre, redirections, taille, cache disque, proxy robots."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from site_factice import DEFI, SiteFactice

from wisp.perimetre import DestinationRefusee
from wisp.proxy_identite import ProxyInvalide
from wisp.recettes import Robots as ReglageRobots
from wisp.robots import TAILLE_MAX_OCTETS
from wisp.robots_lecteur import LecteurRobots, controler_proxy, refuser_proxy_d_identite

ORIGINE = "http://exemple.test"


class Horloge:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


class Serveur:
    """Un faux serveur (transport httpx) : ce qu'il a reçu (URL, en-têtes) et ce qu'il répond par chemin."""

    def __init__(self, reponses: dict[str, tuple[int, str] | tuple[int, str, dict]] | None = None) -> None:
        self.reponses = reponses or {"http://exemple.test/robots.txt": (200, "User-agent: *\nDisallow: /prive\n")}
        self.recues: list[httpx.Request] = []

    def __call__(self, requete: httpx.Request) -> httpx.Response:
        self.recues.append(requete)
        statut, texte, *reste = self.reponses.get(str(requete.url), (404, ""))
        return httpx.Response(statut, text=texte, headers=reste[0] if reste else None)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def lecteur(tmp_path, serveur: Serveur | None = None, **options) -> tuple[LecteurRobots, Serveur]:
    serveur = serveur or Serveur()
    options.setdefault("hotes", ["exemple.test"])
    return LecteurRobots(dossier=tmp_path / "cache", transport=serveur.transport, **options), serveur


# ── le client : simple, sans rien d'une identité ─────────────────────────────────────────────────


def test_lecture_simple_sans_cookie_ni_en_tete_d_identite(tmp_path):
    lec, serveur = lecteur(tmp_path)
    lu = lec.lire(f"{ORIGINE}/une/page?x=1")
    assert lu.statut == 200 and "Disallow: /prive" in lu.texte
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]
    en_tetes = {k.lower() for k in serveur.recues[0].headers}
    assert en_tetes <= {"host", "user-agent", "accept", "accept-encoding", "connection"}  # ni cookie, ni referer
    assert serveur.recues[0].headers["user-agent"].startswith("python-httpx/")
    assert lu.robots("wisp").permis("/public") and not lu.robots("wisp").permis("/prive")


def test_aucun_wisp_dans_les_en_tetes_envoyes_par_defaut(tmp_path):
    lec, serveur = lecteur(tmp_path, agent="wisp")  # le nom des règles ne part jamais dans un en-tête
    lec.lire(ORIGINE)
    for nom, valeur in serveur.recues[0].headers.items():
        assert "wisp" not in nom.lower() and "wisp" not in valeur.lower()


def test_user_agent_robots_reglable(tmp_path):
    lec, serveur = lecteur(tmp_path, user_agent="Mozilla/5.0 (X11; Linux x86_64)")
    lec.lire(ORIGINE)
    assert serveur.recues[0].headers["user-agent"] == "Mozilla/5.0 (X11; Linux x86_64)"


def test_reglage_robots_user_agent_de_la_recette():
    assert ReglageRobots().user_agent is None
    assert ReglageRobots(user_agent="x/1").user_agent == "x/1"
    with pytest.raises(ValueError):
        ReglageRobots(user_agent="  ")


def test_le_proxy_de_l_environnement_n_est_jamais_utilise(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    with SiteFactice(annonces=1) as site:
        lec = LecteurRobots(["127.0.0.1"], dossier=tmp_path / "c")
        assert lec.lire(site.racine).statut == 200


def test_statuts_rendus_comme_avant(tmp_path):
    for statut, etat in (
        (404, "absent"),
        (403, "absent"),
        (500, "inaccessible"),
        (503, "inaccessible"),
        (429, "inaccessible"),
    ):
        lec, _ = lecteur(tmp_path / str(statut), Serveur({f"{ORIGINE}/robots.txt": (statut, "")}))
        assert lec.lire(ORIGINE).robots("wisp").etat == etat


def test_une_page_de_defi_rendue_pour_robots_txt_rien_n_est_permis(tmp_path):
    """Le site rend 403 et la page du défi (Cloudflare) : le fichier n'est pas lu, donc rien n'est permis."""
    lec, serveur = lecteur(tmp_path, Serveur({f"{ORIGINE}/robots.txt": (403, DEFI)}))
    lu = lec.lire(ORIGINE)
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]
    assert lu.statut == 403
    assert (lu.robots("wisp").etat, lu.robots("wisp").permis("/")) == ("non lu", False)


def test_une_page_de_defi_servie_en_200_rien_n_est_permis(tmp_path):
    """Le même défi servi en 200 (un CDN peut le rendre en 200) : le fichier n'est pas lu, rien n'est permis."""
    lec, serveur = lecteur(tmp_path, Serveur({f"{ORIGINE}/robots.txt": (200, DEFI)}))
    lu = lec.lire(ORIGINE)
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]
    assert lu.statut == 200
    assert (lu.robots("wisp").etat, lu.robots("wisp").permis("/")) == ("non lu", False)


def test_un_404_au_corps_vide_reste_un_fichier_absent(tmp_path):
    lec, _ = lecteur(tmp_path, Serveur({f"{ORIGINE}/robots.txt": (404, "")}))
    lu = lec.lire(ORIGINE)
    assert (lu.robots("wisp").etat, lu.robots("wisp").permis("/")) == ("absent", True)


def test_origine_hors_perimetre_refusee_sans_requete(tmp_path):
    lec, serveur = lecteur(tmp_path)
    with pytest.raises(DestinationRefusee):
        lec.lire("http://autre.test/page")
    assert serveur.recues == []


def test_perimetre_global_refuse(tmp_path):
    lec, serveur = lecteur(tmp_path, hotes_autorises=("seulement.test",))
    with pytest.raises(DestinationRefusee):
        lec.lire(ORIGINE)
    assert serveur.recues == []


def test_hote_joker_de_la_recette(tmp_path):
    serveur = Serveur({"http://a.exemple.test/robots.txt": (200, "User-agent: *\nDisallow: /x\n")})
    lec, _ = lecteur(tmp_path, serveur, hotes=["*.exemple.test"])
    assert not lec.lire("http://a.exemple.test/").robots("wisp").permis("/x")


# ── redirections ────────────────────────────────────────────────────────────────────────────────


def test_redirection_suivie_et_controlee(tmp_path):
    serveur = Serveur(
        {
            f"{ORIGINE}/robots.txt": (301, "", {"location": "https://exemple.test/robots.txt"}),
            "https://exemple.test/robots.txt": (200, "User-agent: *\nDisallow: /z\n"),
        }
    )
    lec, _ = lecteur(tmp_path, serveur)
    lu = lec.lire(ORIGINE)
    assert lu.statut == 200 and not lu.robots("wisp").permis("/z")
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt", "https://exemple.test/robots.txt"]


def test_redirection_vers_un_autre_hote_refusee_rien_n_est_permis(tmp_path):
    serveur = Serveur({f"{ORIGINE}/robots.txt": (302, "", {"location": "http://pirate.test/robots.txt"})})
    lec, _ = lecteur(tmp_path, serveur)
    lu = lec.lire(ORIGINE)
    assert lu.statut is None and lu.robots("wisp").etat == "inaccessible"
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]  # l'autre hôte n'a jamais été demandé


def test_redirection_vers_un_sous_domaine_du_meme_site_suivie(tmp_path):
    """Un site redirige son robots.txt vers un sous-domaine du même site : lu, règles appliquées."""
    serveur = Serveur(
        {
            f"{ORIGINE}/robots.txt": (301, "", {"location": "http://api.exemple.test/robots.txt"}),
            "http://api.exemple.test/robots.txt": (200, "User-agent: *\nDisallow: /z\n"),
        }
    )
    lec, _ = lecteur(tmp_path, serveur, hotes=["exemple.test", "*.exemple.test"])
    lu = lec.lire(ORIGINE)
    assert lu.statut == 200 and not lu.robots("wisp").permis("/z")
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt", "http://api.exemple.test/robots.txt"]


def test_redirection_vers_un_sous_domaine_du_meme_site_hors_du_perimetre_refusee(tmp_path, monkeypatch):
    """Le contrôle de périmètre reste entier : un sous-domaine du même site que le périmètre refuse est refusé."""
    serveur = Serveur(
        {
            f"{ORIGINE}/robots.txt": (301, "", {"location": "http://api.exemple.test/robots.txt"}),
            "http://api.exemple.test/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        }
    )

    def verifier(url, hotes):
        if "api." in url:
            raise DestinationRefusee("hôte hors périmètre : api.exemple.test")

    monkeypatch.setattr("wisp.robots_lecteur.verifier_url", verifier)
    lec, _ = lecteur(tmp_path, serveur)
    lu = lec.lire(ORIGINE)
    assert lu.statut is None and lu.robots("wisp").etat == "inaccessible"
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]  # le sous-domaine n'a jamais été demandé


def test_redirection_vers_un_domaine_tiers_refusee_meme_dans_le_perimetre(tmp_path):
    serveur = Serveur(
        {
            f"{ORIGINE}/robots.txt": (301, "", {"location": "http://exemple.test.pirate.test/robots.txt"}),
            "http://exemple.test.pirate.test/robots.txt": (200, "User-agent: *\nAllow: /\n"),
        }
    )
    lec, _ = lecteur(tmp_path, serveur)
    lu = lec.lire(ORIGINE)
    assert lu.statut is None and "autre hôte" in (lu.erreur or "")
    assert [str(r.url) for r in serveur.recues] == [f"{ORIGINE}/robots.txt"]


def test_trop_de_redirections(tmp_path):
    serveur = Serveur({f"{ORIGINE}/robots.txt": (302, "", {"location": f"{ORIGINE}/robots.txt"})})
    lec, _ = lecteur(tmp_path, serveur)
    assert lec.lire(ORIGINE).statut is None


def test_fichier_enorme_borne(tmp_path):
    gros = "User-agent: *\nDisallow: /a\n" + "# " + "x" * (3 * TAILLE_MAX_OCTETS)
    lec, _ = lecteur(tmp_path, Serveur({f"{ORIGINE}/robots.txt": (200, gros)}))
    lu = lec.lire(ORIGINE)
    assert len(lu.texte) <= TAILLE_MAX_OCTETS + 65_536 and lu.robots("wisp").ignore.fichier_tronque


def test_panne_reseau_rien_n_est_permis_et_rien_n_est_garde(tmp_path):
    def panne(requete):
        raise httpx.ConnectError("coupé")

    lec = LecteurRobots(["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(panne))
    lu = lec.lire(ORIGINE)
    assert lu.statut is None and lu.robots("wisp").etat == "inaccessible"
    assert not list((tmp_path / "c").glob("*.json"))


# ── cache ───────────────────────────────────────────────────────────────────────────────────────


def test_cache_0_lecture_dans_les_24_h_1_apres(tmp_path):
    horloge = Horloge()
    serveur = Serveur()
    for _ in range(3):  # trois « passes » : trois lecteurs, un seul disque
        lec, _ = lecteur(tmp_path, serveur, horloge=horloge)
        lec.lire(ORIGINE)
        horloge.t += 3600
    assert len(serveur.recues) == 1
    horloge.t += 24 * 3600  # le cache a plus de 24 h
    lec, _ = lecteur(tmp_path, serveur, horloge=horloge)
    lu = lec.lire(ORIGINE)
    assert len(serveur.recues) == 2 and lu.source == "réseau"


def test_cache_age_et_source_dans_la_lecture(tmp_path):
    horloge = Horloge()
    lecteur(tmp_path, horloge=horloge)[0].lire(ORIGINE)
    horloge.t += 7200
    lu = lecteur(tmp_path, horloge=horloge)[0].lire(ORIGINE)
    assert lu.source == "cache" and lu.age_s == 7200 and lu.resume()["lecture"] == "cache"
    assert lu.resume()["sortie"] == "direct"


def test_cache_h_regle(tmp_path):
    horloge = Horloge()
    serveur = Serveur()
    lecteur(tmp_path, serveur, horloge=horloge, cache_h=2)[0].lire(ORIGINE)
    horloge.t += 3 * 3600
    lecteur(tmp_path, serveur, horloge=horloge, cache_h=2)[0].lire(ORIGINE)
    assert len(serveur.recues) == 2


def test_sans_cache_relit_et_remplace(tmp_path):
    serveur = Serveur()
    lecteur(tmp_path, serveur)[0].lire(ORIGINE)
    lecteur(tmp_path, serveur, sans_cache=True)[0].lire(ORIGINE)
    lecteur(tmp_path, serveur)[0].lire(ORIGINE)  # puis le cache neuf sert de nouveau
    assert len(serveur.recues) == 2


def test_un_meme_lecteur_ne_relit_pas_une_origine(tmp_path):
    lec, serveur = lecteur(tmp_path, sans_cache=True)
    lec.lire(ORIGINE)
    lec.lire(f"{ORIGINE}/autre")
    assert len(serveur.recues) == 1


def test_une_origine_a_son_propre_cache_par_schema_hote_et_port(tmp_path):
    reponses = {
        f"{o}/robots.txt": (200, "User-agent: *\n")
        for o in ("http://exemple.test", "https://exemple.test", "http://exemple.test:8080", "http://www.exemple.test")
    }
    serveur = Serveur(reponses)
    lec, _ = lecteur(tmp_path, serveur, hotes=["exemple.test", "www.exemple.test"])
    for o in ("http://exemple.test", "https://exemple.test", "http://exemple.test:8080", "http://www.exemple.test"):
        lec.lire(o)
    assert len(serveur.recues) == 4 and len(list((tmp_path / "cache").glob("*.json"))) == 4


def test_cache_illisible_ignore_avec_alerte(tmp_path):
    alertes: list[str] = []
    lec, serveur = lecteur(tmp_path, alerte=alertes.append)
    lec.lire(ORIGINE)
    [fichier] = (tmp_path / "cache").glob("*.json")
    fichier.write_text("{pas du json", encoding="utf-8")
    lec2, _ = lecteur(tmp_path, serveur, alerte=alertes.append)
    assert lec2.lire(ORIGINE).statut == 200
    assert len(serveur.recues) == 2 and len(alertes) == 1 and "illisible" in alertes[0]
    json.loads(fichier.read_text(encoding="utf-8"))  # le cache est réécrit sain


def test_cache_d_une_autre_origine_ignore(tmp_path):
    lec, serveur = lecteur(tmp_path)
    lec.lire(ORIGINE)
    [fichier] = (tmp_path / "cache").glob("*.json")
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    donnees["origine"] = "http://autre.test"
    fichier.write_text(json.dumps(donnees), encoding="utf-8")
    alertes: list[str] = []
    lecteur(tmp_path, serveur, alerte=alertes.append)[0].lire(ORIGINE)
    assert len(serveur.recues) == 2 and alertes


def test_une_erreur_serveur_n_est_pas_gardee(tmp_path):
    serveur = Serveur({f"{ORIGINE}/robots.txt": (503, "")})
    lecteur(tmp_path, serveur)[0].lire(ORIGINE)
    lecteur(tmp_path, serveur)[0].lire(ORIGINE)
    assert len(serveur.recues) == 2  # un 503 ne bloque pas 24 h


def test_un_404_est_garde(tmp_path):
    serveur = Serveur({f"{ORIGINE}/robots.txt": (404, "")})
    lecteur(tmp_path, serveur)[0].lire(ORIGINE)
    assert lecteur(tmp_path, serveur)[0].lire(ORIGINE).robots("wisp").etat == "absent"
    assert len(serveur.recues) == 1


def test_une_page_de_verification_n_est_pas_gardee(tmp_path):
    """Une page rendue à la place du fichier n'est pas gardée 24 h : le fichier sera relu à la passe suivante."""
    serveur = Serveur({f"{ORIGINE}/robots.txt": (403, DEFI)})
    assert lecteur(tmp_path, serveur)[0].lire(ORIGINE).robots("wisp").etat == "non lu"
    assert lecteur(tmp_path, serveur)[0].lire(ORIGINE).robots("wisp").etat == "non lu"
    assert len(serveur.recues) == 2  # une page ne bloque pas 24 h


def test_une_page_servie_en_200_n_est_pas_gardee(tmp_path):
    """Une page en 200 non plus n'est jamais gardée : le fichier sera relu à la passe suivante, pas cru 24 h."""
    serveur = Serveur({f"{ORIGINE}/robots.txt": (200, DEFI)})
    assert lecteur(tmp_path, serveur)[0].lire(ORIGINE).robots("wisp").etat == "non lu"
    assert lecteur(tmp_path, serveur)[0].lire(ORIGINE).robots("wisp").etat == "non lu"
    assert len(serveur.recues) == 2  # une page ne bloque pas 24 h, quel que soit son statut


def test_deux_processus_a_la_fois_une_seule_lecture(tmp_path):
    """Le verrou par origine : N lecteurs (les identités) qui arrivent ensemble ne lisent qu'une fois."""
    serveur = Serveur()
    lecteurs = [lecteur(tmp_path, serveur)[0] for _ in range(6)]
    fils = [threading.Thread(target=lec.lire, args=(ORIGINE,)) for lec in lecteurs]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert len(serveur.recues) == 1


# ── proxy « robots » ────────────────────────────────────────────────────────────────────────────


class _Proxy(BaseHTTPRequestHandler):
    vus: list[str] = []

    def do_GET(self):  # noqa: N802
        type(self).vus.append(self.path)
        corps = b"User-agent: *\nDisallow: /via-proxy\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_):
        pass


def test_la_lecture_passe_par_le_proxy_robots_et_le_dit(tmp_path):
    class Mien(_Proxy):
        vus: list[str] = []

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Mien)
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        lec = LecteurRobots(["exemple.test"], dossier=tmp_path / "c", proxy=f"http://127.0.0.1:{serveur.server_port}")
        lu = lec.lire(ORIGINE)
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert Mien.vus == [f"{ORIGINE}/robots.txt"]
    assert not lu.robots("wisp").permis("/via-proxy") and lu.sortie == "proxy robots"
    assert lu.resume()["sortie"] == "proxy robots"


def test_sans_proxy_la_sortie_est_directe(tmp_path):
    assert lecteur(tmp_path)[0].lire(ORIGINE).sortie == "direct"


def test_reglage_de_la_recette():
    assert ReglageRobots().cache_h == 24 and ReglageRobots().proxy is None
    for faux in (0, 169, -3):
        with pytest.raises(ValueError):
            ReglageRobots(cache_h=faux)
    assert ReglageRobots(cache_h=1).cache_h == 1 and ReglageRobots(cache_h=168).cache_h == 168
    assert ReglageRobots(proxy="http://127.0.0.1:3128").proxy == "http://127.0.0.1:3128"


@pytest.mark.parametrize(
    "faux", ["socks5://127.0.0.1:1080", "http://u:p@127.0.0.1:3128", "127.0.0.1:3128", "http://hote", "ftp://h:1"]
)
def test_proxy_robots_invalide(faux):
    with pytest.raises(ValueError):
        controler_proxy(faux)


def test_proxy_robots_refuse_s_il_est_celui_d_une_identite():
    refuser_proxy_d_identite("http://127.0.0.1:3128", [None, "http://127.0.0.1:3129", "socks5://***:***@10.0.0.1:1"])
    refuser_proxy_d_identite(None, ["http://127.0.0.1:3128"])
    with pytest.raises(ProxyInvalide, match="déjà le proxy d'une identité"):
        refuser_proxy_d_identite("http://127.0.0.1:3128", ["http://***:***@127.0.0.1:3128"])
    with pytest.raises(ProxyInvalide):  # même serveur, schéma différent : même adresse de sortie
        refuser_proxy_d_identite("http://Proxy.Test:3128", ["socks5://proxy.test:3128"])
