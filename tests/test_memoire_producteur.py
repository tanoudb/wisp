"""Les producteurs (moteur `auto`, parcours) notent chaque tentative, sans jamais changer la récolte."""

from __future__ import annotations

import json
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from site_factice import SiteFactice
from test_escalade import BONNE, Cran, auto, parcours

from wisp import cli
from wisp.blocage import Verdict, juger
from wisp.memoire import base
from wisp.memoire.ecrivain import Ecrivain
from wisp.memoire.producteur import Producteur, source_par_defaut, structurel
from wisp.memoire.regles import VERSIONS_POLITIQUE
from wisp.memoire.schema import STRUCTURELS_ENUMERES, defauts_observation, valider
from wisp.parcours import Reponse

MARQUEUR = "MARQUEUR-7f3a"


class Collecteur:
    """Un faux écrivain : garde les épisodes en mémoire."""

    def __init__(self):
        self.episodes = []

    def noter(self, e):
        self.episodes.append(e)


def episodes_de(dossier: Path):
    chemin = dossier / "sites.sqlite3"
    if not chemin.exists():
        return []
    con = base.ouvrir(chemin, lecture_seule=True)
    try:
        return sorted(base.lire_episodes(con), key=lambda e: e.horodatage)
    finally:
        con.close()


def ecrire_recette(tmp_path: Path, site: SiteFactice, extra: str = "") -> Path:
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(site.recette(extra=extra), encoding="utf-8")
    return chemin


def lancer(tmp_path: Path, site: SiteFactice, *options: str, sortie: str = "sortie") -> int:
    recette = ecrire_recette(tmp_path, site)
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / sortie), *options])


def enregistrements(tmp_path: Path, sortie: str = "sortie") -> list[dict]:
    texte = (tmp_path / sortie / "passe-001" / "annonces.jsonl").read_text(encoding="utf-8")
    lignes = [json.loads(ligne) for ligne in texte.splitlines() if ligne.strip()]
    return sorted(({k: v for k, v in x.items() if not k.startswith("_")} for x in lignes), key=lambda r: r["reference"])


def test_auto_ecrit_une_tentative_par_cran(tmp_path, _memoire_isolee):
    rapide, nav = Cran("rapide", [(403, "<html><body>Forbidden</body></html>")]), Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 0
    episodes = episodes_de(_memoire_isolee)
    assert [e.tentative for e in episodes] == [1, 2]
    assert [e.action for e in episodes] == ["rapide", "navigateur"]
    assert [e.issue for e in episodes] == ["bloque", "ok"]
    assert episodes[0].adresse_hachee == episodes[1].adresse_hachee and episodes[0].motif == "statut_4xx"
    assert episodes[0].hote == "exemple.test" and episodes[0].source == "reel"  # hôte non local
    con = base.ouvrir(_memoire_isolee / "sites.sqlite3", lecture_seule=True)
    assert con.execute("SELECT count(*) FROM passes WHERE fin IS NOT NULL").fetchone() == (1,)


def test_auto_journalise_la_decision_de_chaque_cran(tmp_path, _memoire_isolee):
    rapide, nav = Cran("rapide", [(403, "<html><body>Forbidden</body></html>")]), Cran("navigateur", [(200, BONNE)])
    parcours(tmp_path, auto(rapide, nav)).lancer()
    premier, second = episodes_de(_memoire_isolee)
    for e in (premier, second):
        assert (e.politique, e.version_politique) == ("regles-fixes", VERSIONS_POLITIQUE["regles-fixes"])
        assert e.propension == 1.0 and valider(e) == []
    # Les crans disponibles à ce moment : la montée ne redescend jamais.
    assert premier.actions_possibles == ("rapide", "navigateur")
    assert second.actions_possibles == ("navigateur",)
    assert premier.distribution == {"rapide": 1.0, "navigateur": 0.0}
    assert second.distribution == {"navigateur": 1.0}


def test_parcours_sans_auto_journalise_une_seule_action_possible(tmp_path, _memoire_isolee):
    parcours(tmp_path, Cran("rapide", [(200, BONNE)])).lancer()
    [e] = episodes_de(_memoire_isolee)
    assert (e.politique, e.actions_possibles, e.propension, e.distribution) == (
        "regles-fixes", ("rapide",), 1.0, {"rapide": 1.0},
    )  # fmt: skip
    assert valider(e) == []


def test_producteur_sans_precision_est_deterministe_aux_regles_fixes():
    p, c = producteur()
    p.apres(p.avant("http://exemple.test/a", "navigateur"), Verdict("ok", "ok"), ok("http://exemple.test/a"))
    [e] = c.episodes
    assert (e.politique, e.actions_possibles, e.propension) == ("regles-fixes", ("navigateur",), 1.0)
    assert valider(e) == []


def test_producteur_garde_la_politique_et_les_actions_donnees():
    p, c = producteur()
    avant = p.avant(
        "http://exemple.test/a", "navigateur", politique="regles-memoire", possibles=("rapide", "navigateur")
    )
    p.interrompue(avant)  # même une tentative interrompue porte son journal de décision
    [e] = c.episodes
    assert (e.politique, e.version_politique) == ("regles-memoire", VERSIONS_POLITIQUE["regles-memoire"])
    assert e.actions_possibles == ("rapide", "navigateur") and e.distribution == {"rapide": 0.0, "navigateur": 1.0}
    assert valider(e) == []


def producteur(**kwargs) -> tuple[Producteur, Collecteur]:
    collecteur = Collecteur()
    horloge = kwargs.pop("horloge", None) or iter(range(1000, 100000, 2)).__next__
    p = Producteur(collecteur, "essai", "passe-x", None, "abc", "sha256:0", horloge=horloge, **kwargs)  # type: ignore[arg-type]
    return p, collecteur


def ok(adresse: str, html: str = "<html><body><p>x</p></body></html>") -> Reponse:
    return Reponse(200, adresse, html, 12.0, None, {"content-type": "text/html", "set-cookie": "a=1"})


def test_observation_avant_figee_avant_l_action():
    p, c = producteur()
    avant = p.avant("http://exemple.test/a", "rapide")
    assert avant is not None and avant.observation.explicite["pages_hote_passe"] == 0
    figee = dict(avant.observation.explicite)
    p.apres(avant, Verdict("defi", "page de défi (cloudflare)", "cloudflare"), ok("http://exemple.test/a"))
    assert dict(c.episodes[0].observation_avant.explicite) == figee  # rien n'a changé après l'action
    suivante = p.avant("http://exemple.test/b", "rapide")
    assert suivante.observation.explicite["pages_hote_passe"] == 1
    assert suivante.observation.explicite["defis_hote_passe"] == 1
    assert suivante.observation.explicite["fournisseur"] == "cloudflare"


def test_observation_apres_et_ecart_renseignes():
    p, c = producteur()
    for adresse in ("http://exemple.test/a", "http://exemple.test/b"):
        avant = p.avant(adresse, "rapide")
        p.apres(avant, Verdict("ok", "contenu attendu présent"), ok(adresse))
    premier, second = c.episodes
    assert premier.ecart_s is None and second.ecart_s is not None and second.ecart_s > 0
    assert second.observation_apres.structurel["statut"] == 200
    assert second.observation_apres.structurel["cookies_poses"] == 1
    assert second.observation_apres.explicite["pages_hote_passe"] == 2
    assert [e.sequence for e in c.episodes] == [1, 2]


def test_panne_reseau_et_interruption():
    p, c = producteur()
    p.apres(p.avant("http://exemple.test/a", "rapide"), None, None)
    p.interrompue(p.avant("http://exemple.test/a", "rapide"))
    assert [(e.issue, e.motif, e.tentative) for e in c.episodes] == [("erreur_reseau", "reseau", 1), (None, "aucun", 2)]
    assert c.episodes[1].observation_apres is None and c.episodes[1].cout_requetes == 0


def test_bloc_structurel_sans_texte():
    site = SiteFactice()
    reponse = Reponse(200, "http://127.0.0.1/annonces/REF-001", site.page_fiche(1), 8.0, None,
                      {"content-type": "text/html; charset=utf-8", "etag": '"abc"'})  # fmt: skip
    bloc = structurel(reponse)
    for cle, valeur in bloc.items():
        if cle in STRUCTURELS_ENUMERES:
            assert valeur in STRUCTURELS_ENUMERES[cle]
        else:
            assert isinstance(valeur, int | float) and not isinstance(valeur, bool)
    assert bloc["entete_etag"] == 1 and bloc["entete_cf-ray"] == 0 and bloc["type_contenu"] == "html"
    from wisp.memoire.schema import VERSION_OBSERVATION, Observation

    assert defauts_observation(Observation(VERSION_OBSERVATION, {"cran": "rapide"}, bloc), "après") == []


def test_bloc_structurel_moins_de_2_ms():
    morceau = '<div class="a"><a href="/x">lien</a><img src="/i.png"><script>var x = 1;</script><p>texte</p></div>'
    html = "<html><body>" + morceau * (200_000 // len(morceau)) + "</body></html>"
    assert len(html) >= 199_000
    reponse = Reponse(200, "http://exemple.test/", html, 10.0, None, {"content-type": "text/html"})
    durees = []
    for _ in range(50):
        debut = time.perf_counter()
        structurel(reponse)
        durees.append(time.perf_counter() - debut)
    assert statistics.median(durees) < 0.002, statistics.median(durees)


def test_sequence_croissante_par_identite_et_hote():
    p, c = producteur(identite="alice")
    for adresse, cran in [
        ("http://a.test/1", "navigateur-identite"),
        ("http://b.test/1", "navigateur-identite"),
        ("http://a.test/2", "navigateur-identite"),
        ("http://a.test/3", "rapide"),
    ]:
        p.apres(p.avant(adresse, cran), Verdict("ok", "ok"), ok(adresse))
    alias = c.episodes[0].identite
    assert len(alias) == 16 and "alice" not in alias
    assert [(e.hote, e.identite == alias, e.sequence) for e in c.episodes] == [
        ("a.test", True, 1),
        ("b.test", True, 1),
        ("a.test", True, 2),
        ("a.test", False, 1),  # le cran sans identité est une autre trajectoire
    ]


@pytest.fixture
def site():
    with SiteFactice(annonces=6, par_page=3) as s:
        yield s


def test_sans_memoire_aucun_fichier_cree(tmp_path, site, _memoire_isolee):
    assert lancer(tmp_path, site, "--moteur", "http", "--sans-memoire") == 0
    assert list(_memoire_isolee.iterdir()) == []


def test_source_locale_synthetique_par_defaut(tmp_path, site, _memoire_isolee):
    assert lancer(tmp_path, site, "--moteur", "http") == 0
    episodes = episodes_de(_memoire_isolee)
    assert len(episodes) == site.nombre_de_pages_a_lire
    assert {e.source for e in episodes} == {"synthetique"} and {e.hote for e in episodes} == {"127.0.0.1"}
    assert {e.type_page for e in episodes} == {"liste", "fiche"} and {e.issue for e in episodes} == {"ok"}
    con = base.ouvrir(_memoire_isolee / "sites.sqlite3", lecture_seule=True)
    assert con.execute("SELECT count(*) FROM episodes_reel").fetchone() == (0,)
    assert source_par_defaut("exemple.fr") == "reel" and source_par_defaut("LOCALHOST") == "synthetique"
    assert lancer(tmp_path, site, "--moteur", "http", "--source", "labo", sortie="autre") == 0
    assert {e.source for e in episodes_de(_memoire_isolee)} == {"synthetique", "labo"}


class _SiteAMarqueurs(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path.startswith("/liste"):
            corps = (
                f"<html><head><title>{MARQUEUR}</title></head>"
                f'<body><a class="f" href="/fiche/1?q={MARQUEUR}">x</a></body></html>'
            )
        else:
            corps = (
                f'<html><head><title>{MARQUEUR}</title><script type="application/json">{{"{MARQUEUR}": 1}}</script>'
                f'</head><body><div class="annonce"><p class="ref">{MARQUEUR}</p></div></body></html>'
            )
        donnees = corps.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("X-Marqueur", MARQUEUR)
        self.send_header("Set-Cookie", f"jeton={MARQUEUR}")
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        self.wfile.write(donnees)

    def log_message(self, *_):
        pass


def test_marqueurs_absents_de_la_base(tmp_path, _memoire_isolee):
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _SiteAMarqueurs)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        recette = tmp_path / "r.yaml"
        recette.write_text(
            f"""recette: 1
nom: marqueurs
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:{port}/liste?{MARQUEUR}=1', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/liste'
    suivre: [{{liens: "a.f", vers: fiche}}]
  fiche:
    url: '^/fiche/'
    requis: ".annonce"
    enregistrements:
      - collection: fiches
        cle: ref
        champs: {{ref: ".ref"}}
""",
            encoding="utf-8",
        )
        argv = ["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s"), "--ignorer-robots"]
        assert cli.main([*argv, "--moteur", "http"]) == 0
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert len(episodes_de(_memoire_isolee)) == 2
    assert MARQUEUR in (tmp_path / "s" / "passe-001" / "fiches.jsonl").read_text()  # la récolte, elle, l'a lu
    for fichier in _memoire_isolee.rglob("*"):
        if fichier.is_file():
            assert MARQUEUR.encode() not in fichier.read_bytes(), fichier


def _ecrivain_en_panne(monkeypatch, partout: bool) -> None:
    def leve(*_a, **_k):
        raise RuntimeError("mémoire en panne")

    if partout:
        monkeypatch.setattr(Ecrivain, "__init__", leve)
    for nom in ("noter", "fin_passe", "fermer"):
        monkeypatch.setattr(Ecrivain, nom, leve)


@pytest.mark.parametrize("partout", [False, True], ids=["chaque-appel", "a-la-creation"])
def test_panne_memoire_ne_change_pas_la_recolte(tmp_path, site, monkeypatch, partout):
    assert lancer(tmp_path, site, "--moteur", "http", "--sans-cache", sortie="saine") == 0
    requetes_saines = list(site.requetes)
    site.requetes.clear()
    _ecrivain_en_panne(monkeypatch, partout)
    assert lancer(tmp_path, site, "--moteur", "http", "--sans-cache", sortie="panne") == 0
    assert site.requetes == requetes_saines
    assert enregistrements(tmp_path, "panne") == enregistrements(tmp_path, "saine")


def test_juger_et_producteur_meme_verdict_sur_un_refus():
    p, c = producteur()
    reponse = Reponse(403, "http://exemple.test/a", "<html><body>Forbidden</body></html>", 3.0, None, {})
    verdict = juger(reponse.statut, reponse.entetes, reponse.html)
    p.apres(p.avant("http://exemple.test/a", "rapide"), verdict, reponse)
    assert (c.episodes[0].issue, c.episodes[0].motif) == ("bloque", "statut_4xx")


# ── Les lectures POST du moteur `auto` sont notées (relecture, point 7) ─────────────────────────────────────────


class ProducteurEspion:
    """Un faux producteur : garde chaque appel que le moteur lui fait."""

    def __init__(self):
        self.appels: list[tuple[str, object]] = []

    def instant(self):
        return 0.0

    def avant(self, adresse, cran, **reste):
        self.appels.append(("avant", (adresse, cran, tuple(reste.get("possibles", ())))))
        return object()

    def apres(self, avant, verdict, reponse):
        self.appels.append(("apres", None if verdict is None else verdict.etat))

    def interrompue(self, avant):
        self.appels.append(("interrompue", None))


class CranPost(Cran):
    def lire(self, adresse, conditionnel=None, *, corps_post=None):
        self.lectures.append(adresse)
        if isinstance(self.reponses[0], Exception):
            raise self.reponses[0]
        statut, html = self.reponses[0]
        return Reponse(statut, adresse, html, 5.0, None, {})


def test_une_lecture_post_du_moteur_auto_est_notee_dans_la_memoire_des_tentatives():
    espion = ProducteurEspion()
    moteur = auto(CranPost("rapide", [(200, '{"hits": [1]}')]), Cran("navigateur", [(200, BONNE)]))
    moteur.brancher_memoire(espion)
    moteur.ouvrir()
    moteur.lire("http://exemple.test/api", corps_post={"q": "x"})
    assert espion.appels == [("avant", ("http://exemple.test/api", "rapide", ("rapide",))), ("apres", "ok")]


def test_une_lecture_post_en_echec_est_notee_aussi_et_l_erreur_remonte():
    espion = ProducteurEspion()
    moteur = auto(CranPost("rapide", [ConnectionError("réseau coupé")]), Cran("navigateur", [(200, BONNE)]))
    moteur.brancher_memoire(espion)
    moteur.ouvrir()
    with pytest.raises(ConnectionError):
        moteur.lire("http://exemple.test/api", corps_post={"q": "x"})
    assert [a for a, _ in espion.appels] == ["avant", "apres"] and espion.appels[1][1] is None
