"""Tests de la veille et des alertes (`wisp.veille` et `wisp recolte veiller`)."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from wisp import cli, veille


def _horloge(debut: datetime, pas_s: float = 1.0):
    courant = [debut]

    def lire() -> datetime:
        val = courant[0]
        courant[0] = val + timedelta(seconds=pas_s)
        return val

    return lire


def _passe_vide(recette: str = "test", passe: int = 1, code: int = 0) -> veille.ResultatPasse:
    return veille.ResultatPasse(
        recette=recette,
        code=code,
        statut="terminee" if code == 0 else "arretee",
        passe=passe,
        dossier_passe=None,
    )


def _ecrire_nouveautes(dossier: Path, lignes: list[dict[str, Any]]) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    contenu = "\n".join(json.dumps(ligne, ensure_ascii=False) for ligne in lignes) + ("\n" if lignes else "")
    (dossier / "nouveautes.jsonl").write_text(contenu, encoding="utf-8")
    return dossier


# ═══ Filtres ════════════════════════════════════════════════════════════════════════════════════


def test_analyser_et_evaluer_filtres():
    f_eq = veille.analyser_filtre("taille = 42")
    f_ne = veille.analyser_filtre("statut != epuise")
    f_in = veille.analyser_filtre("titre ~= Einaudi")
    f_le = veille.analyser_filtre("prix <= 95,5")
    f_ge = veille.analyser_filtre("stock >= 1")
    f_lt = veille.analyser_filtre("prix < 100")
    f_gt = veille.analyser_filtre("stock > 0")

    enr = {
        "titre": "Concert Ludovico Einaudi Paris",
        "taille": " 42 ",
        "statut": "DISPONIBLE",
        "prix": "89,00",
        "stock": 2,
    }
    assert veille.correspond(enr, [f_eq, f_ne, f_in, f_le, f_ge, f_lt, f_gt])

    # Casse ignorée sur =, !=, ~=
    assert veille.correspond({"titre": "einaudi", "statut": "EPUISE"}, [f_in])
    assert not veille.correspond({"statut": "EPUISE"}, [f_ne])

    # != est vrai si absent ; les comparaisons numériques ignorent absent et booléens
    assert veille.correspond({}, [f_ne])
    assert not veille.correspond({}, [f_lt])
    assert not veille.correspond({"stock": True}, [f_gt])
    assert not veille.correspond({"prix": "gratuit"}, [f_le])


@pytest.mark.parametrize("texte", ["", "prix", "=10", "prix=", "prix < abc", "prix <= nan", "prix >= inf"])
def test_analyser_filtre_invalide(texte: str):
    with pytest.raises(ValueError):
        veille.analyser_filtre(texte)


# ═══ Fenêtre de pic ═════════════════════════════════════════════════════════════════════════════


def test_prochain_delai_selon_fenetre_de_pic():
    tz = timezone(timedelta(hours=1))
    debut_pic = datetime(2026, 12, 10, 10, 0, 0, tzinfo=tz)
    pic = veille.FenetrePic(debut=debut_pic, duree_s=900.0, intervalle_s=15.0)
    alea_zero = lambda _a, _b: 0.0  # noqa: E731

    # Loin avant le pic : intervalle normal
    t_loin = debut_pic - timedelta(minutes=10)
    assert veille.prochain_delai_s(t_loin, 60.0, pic=pic, jitter=0.15, alea=alea_zero) == 60.0

    # Juste avant le pic : recalage exact sans jitter pour tomber à l'heure H
    t_proche = debut_pic - timedelta(seconds=22)
    assert veille.prochain_delai_s(t_proche, 60.0, pic=pic, jitter=0.15, alea=lambda _a, _b: 0.15) == 22.0

    # Pendant le pic : intervalle resserré
    t_pendant = debut_pic + timedelta(minutes=5)
    assert veille.prochain_delai_s(t_pendant, 60.0, pic=pic, jitter=0.15, alea=alea_zero) == 15.0

    # Après le pic : retour à l'intervalle normal
    t_apres = debut_pic + timedelta(minutes=20)
    assert veille.prochain_delai_s(t_apres, 60.0, pic=pic, jitter=0.15, alea=alea_zero) == 60.0


# ═══ Boucle de veille hors ligne ════════════════════════════════════════════════════════════════


def test_veiller_reference_au_cycle1_puis_alerte_au_cycle2(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")

    p1 = _ecrire_nouveautes(tmp_path / "p1", [{"_changement": "nouveau", "titre": "Initial", "prix": 50}])
    p2 = _ecrire_nouveautes(
        tmp_path / "p2",
        [
            {"_changement": "nouveau", "titre": "Trop cher", "prix": 200},
            {"_changement": "nouveau", "titre": "Bonne affaire", "prix": 90, "lien": "https://exemple.test/a"},
        ],
    )
    passes = [
        veille.ResultatPasse("test", 0, "terminee", 1, p1),
        veille.ResultatPasse("test", 0, "terminee", 2, p2),
    ]
    alertes: list[veille.Alerte] = []
    attentes: list[float] = []
    journal = tmp_path / "veille.jsonl"

    config = veille.ConfigurationVeille(
        intervalle_s=30.0,
        filtres=(veille.analyser_filtre("prix<=100"),),
        cycles_max=2,
        jitter=0.0,
        journal=journal,
    )
    bilan = veille.veiller(
        [recette],
        lambda _c: passes.pop(0),
        config,
        sur_alerte=alertes.append,
        horloge=_horloge(datetime(2026, 12, 9, 12, 0, tzinfo=UTC)),
        dormir=attentes.append,
        alea=lambda _a, _b: 0.0,
    )

    assert bilan == veille.BilanVeille(cycles=2, passes=2, alertes=1, arret="cycles")
    assert len(alertes) == 1
    assert alertes[0].enregistrement["titre"] == "Bonne affaire"
    assert attentes == [30.0]

    lignes_journal = [json.loads(ligne) for ligne in journal.read_text(encoding="utf-8").splitlines()]
    assert len(lignes_journal) == 2
    assert lignes_journal[0]["nouveautes"] == 1 and lignes_journal[0]["alertes"] == 0
    assert lignes_journal[1]["nouveautes"] == 2 and lignes_journal[1]["alertes"] == 1


def test_veiller_alerter_au_depart_et_arreter_au_trouve(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    p1 = _ecrire_nouveautes(tmp_path / "p1", [{"_changement": "nouveau", "titre": "Place cat 1", "prix": 85}])

    alertes: list[veille.Alerte] = []
    attentes: list[float] = []
    config = veille.ConfigurationVeille(
        intervalle_s=30.0,
        cycles_max=5,
        alerter_au_depart=True,
        arreter_au_trouve=True,
    )
    bilan = veille.veiller(
        [recette],
        lambda _c: veille.ResultatPasse("test", 0, "terminee", 1, p1),
        config,
        sur_alerte=alertes.append,
        horloge=_horloge(datetime(2026, 12, 9, 12, 0, tzinfo=UTC)),
        dormir=attentes.append,
    )
    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=1, arret="trouve")
    assert len(alertes) == 1
    assert attentes == []


def test_veiller_arret_et_backoff_sur_alerte_site(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")

    # Arrêt immédiat par défaut si code != 0
    bilan_stop = veille.veiller(
        [recette],
        lambda _c: _passe_vide(code=1),
        veille.ConfigurationVeille(cycles_max=3, arreter_sur_alerte_site=True),
        dormir=lambda _s: None,
    )
    assert bilan_stop == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="alerte_site")

    # Sinon backoff appliqué entre cycles
    attentes: list[float] = []
    passes = [_passe_vide(passe=1, code=1), _passe_vide(passe=2, code=0)]
    bilan_cont = veille.veiller(
        [recette],
        lambda _c: passes.pop(0),
        veille.ConfigurationVeille(
            intervalle_s=10.0,
            cycles_max=2,
            arreter_sur_alerte_site=False,
            backoff_erreur_s=120.0,
            jitter=0.0,
        ),
        dormir=attentes.append,
        alea=lambda _a, _b: 0.0,
    )
    assert bilan_cont == veille.BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles")
    assert attentes == [120.0]


# ═══ Webhooks ═══════════════════════════════════════════════════════════════════════════════════


def test_notifier_webhook_discord_et_generique():
    appels: list[tuple[str, dict[str, Any]]] = []

    class _Rep:
        status_code = 204

    def faux_post(url: str, *, json: dict[str, Any], timeout: float):
        assert timeout == 10.0
        appels.append((url, json))
        return _Rep()

    alerte = veille.Alerte(
        recette="billets",
        passe=2,
        enregistrement={"_changement": "nouveau", "titre": "Einaudi", "prix": 75, "lien": "https://exemple.test/b"},
        horodatage="2026-12-09T12:00:00+01:00",
    )

    assert veille.notifier_webhook(alerte, "https://discord.com/api/webhooks/123/abc", client_post=faux_post)
    assert appels[0][1].keys() == {"content"}
    assert "Einaudi" in appels[0][1]["content"]

    assert veille.notifier_webhook(alerte, "https://hooks.exemple.test/alerte", client_post=faux_post)
    assert appels[1][1]["recette"] == "billets"
    assert appels[1][1]["enregistrement"]["prix"] == 75
    assert "Einaudi" in appels[1][1]["texte"]


# ═══ CLI de bout en bout (serveur local) et refus d'usage ═══════════════════════════════════════


class _ServeurCatalogue:
    """Petit serveur HTTP local dont le catalogue change au fil des cycles."""

    def __init__(self) -> None:
        self.phase = 1
        serveur = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                items = [
                    '<div class="item"><span class="ref">A1</span><span class="titre">Paire Alpha</span>'
                    '<span class="prix">190</span><a class="lien" href="/p/A1">voir</a></div>'
                ]
                if serveur.phase >= 2:
                    items.append(
                        '<div class="item"><span class="ref">A2</span><span class="titre">Paire Beta</span>'
                        '<span class="prix">110</span><a class="lien" href="/p/A2">voir</a></div>'
                    )
                html = f"<html><body>{''.join(items)}</body></html>".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.racine = f"http://127.0.0.1:{self.port}"
        self._fil = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _ServeurCatalogue:
        self._fil.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_cli_recolte_veiller_bout_en_bout(tmp_path: Path, capsys, monkeypatch):
    with _ServeurCatalogue() as serveur:
        recette = tmp_path / "catalogue.yaml"
        recette.write_text(
            f"""recette: 1
nom: catalogue
hotes: [127.0.0.1]
depart: [{{url: '{serveur.racine}/liste', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/liste$'
    requis: ".item"
    enregistrements:
      - collection: produits
        cle: ref
        similaires: ".item"
        champs:
          ref: ".ref"
          titre: ".titre"
          prix: {{css: ".prix", format: entier}}
          lien: {{css: ".lien", attribut: href, lien: true}}
""",
            encoding="utf-8",
        )
        sortie = tmp_path / "sortie"

        def avancer(_sec: float) -> None:
            serveur.phase = 2

        monkeypatch.setattr(veille.time, "sleep", avancer)
        code = cli.main(
            [
                "recolte",
                "veiller",
                str(recette),
                "--intervalle",
                "0.1",
                "--cycles",
                "2",
                "--sans-notif",
                "--filtre",
                "prix<=120",
                "--sortie",
                str(sortie),
            ]
        )

    flux = capsys.readouterr()
    texte_sortie = flux.out
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "ALERTE :" in texte_sortie
    assert "Paire Beta" in texte_sortie
    assert "Paire Alpha" not in texte_sortie
    assert "1 alerte(s)" in texte_sortie
    assert (sortie / "veille.jsonl").is_file()


# ═══ Plafond 3 : Chrome chaud, un seul moteur entre deux cycles de la même commande ═══════════════════

PAGE_LISTE_CHAUDE = (
    '<html><body><div class="item"><span class="ref">A1</span><span class="titre">Paire Alpha</span>'
    '<span class="prix">190</span></div></body></html>'
)
RECETTE_CHAUDE = """recette: 1
nom: catalogue
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:9/liste', type: liste}]
rythme: libre
pages:
  liste:
    url: '^/liste$'
    requis: ".item"
    enregistrements:
      - collection: produits
        cle: ref
        similaires: ".item"
        champs:
          ref: ".ref"
          titre: ".titre"
          prix: {css: ".prix", format: entier}
"""


class _MoteurChaud:
    """Un faux moteur `navigateur` : compte les ouvertures, les visites fermées et la fermeture finale."""

    nom = "navigateur"

    def __init__(self, journal: list[str]) -> None:
        self.journal = journal

    def ouvrir(self) -> None:
        self.journal.append("ouvert")

    def fermer(self) -> None:
        self.journal.append("fermé")

    def fermer_visite(self) -> None:
        self.journal.append("visite")

    def relire(self):
        return None

    def description(self) -> dict[str, str]:
        return {"nom": self.nom}

    def lire(self, adresse: str):
        from wisp.parcours import Reponse

        return Reponse(200, adresse, PAGE_LISTE_CHAUDE, 1.0)

    def lire_borne(self, adresse: str, octets: int):
        return self.lire(adresse)


def test_chrome_chaud_garde_un_seul_moteur_pour_les_deux_cycles(tmp_path: Path, capsys, monkeypatch):
    """`CHROME_CHAUD` : un moteur par commande, la visite se ferme entre deux cycles, la fenêtre à la fin."""
    from wisp.cli import moteurs as cli_moteurs

    journal: list[str] = []
    construits: list[str] = []

    def construire(nom: str, recette: Any, reglages: Any) -> _MoteurChaud:
        construits.append(nom)
        return _MoteurChaud(journal)

    monkeypatch.setattr(cli_moteurs, "construire_moteur", construire)
    recette = tmp_path / "catalogue.yaml"
    recette.write_text(RECETTE_CHAUDE, encoding="utf-8")
    code = cli.main(
        [
            "recolte",
            "veiller",
            str(recette),
            "--intervalle",
            "0",
            "--cycles",
            "2",
            "--moteur",
            "navigateur",
            "--pages-max",
            "1",
            "--sans-notif",
            "--sortie",
            str(tmp_path / "sortie"),
        ]
    )
    assert code == 0, capsys.readouterr().out
    # Un moteur pour la vérification de la recette, puis UN moteur pour les deux cycles.
    assert construits == ["navigateur", "navigateur"]
    assert journal == ["ouvert", "visite", "ouvert", "visite", "fermé"]


def test_cli_veiller_refus_avant_requete(tmp_path: Path, capsys):
    recette = tmp_path / "r.yaml"
    recette.write_text(
        """recette: 1
nom: r
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:9/x', type: liste}]
pages:
  liste:
    url: '^/x$'
    enregistrements:
      - collection: items
        cle: id
        champs:
          id: ".id"
""",
        encoding="utf-8",
    )

    assert cli.main(["recolte", "veiller", str(recette), "--filtre", "sans_operateur"]) == 2
    assert cli.main(["recolte", "veiller", str(recette), "--cycles", "0"]) == 2
    assert cli.main(["recolte", "veiller", str(recette), "--webhook", "ftp://exemple.test/hook"]) == 2
    capsys.readouterr()


# ═══ Arrêt propre (SIGTERM, le signal d'un service systemd) ═══════════════════════════════════════


def test_sigterm_pendant_une_passe_arrete_apres_elle_sans_en_commencer_une_autre():
    import signal

    appels: list[int] = []
    geste_avant = signal.getsignal(signal.SIGTERM)

    def passe(_chemin: Path) -> veille.ResultatPasse:
        appels.append(1)
        os.kill(os.getpid(), signal.SIGTERM)  # le service demande l'arrêt pendant la passe
        return _passe_vide()

    bilan = veille.veiller([Path("r.yaml")], passe, veille.ConfigurationVeille(intervalle_s=1.0))

    assert bilan.arret == "interrompue"
    assert len(appels) == 1
    assert signal.getsignal(signal.SIGTERM) is geste_avant  # le geste d'avant est rendu


def test_sigterm_reveille_l_attente_au_lieu_d_attendre_l_intervalle():
    import signal

    def passe(_chemin: Path) -> veille.ResultatPasse:
        return _passe_vide()

    def envoyer() -> None:
        time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=envoyer, daemon=True).start()
    debut = time.monotonic()
    bilan = veille.veiller([Path("r.yaml")], passe, veille.ConfigurationVeille(intervalle_s=30.0))
    ecoule = time.monotonic() - debut

    assert bilan.arret == "interrompue"
    assert ecoule < 10, f"l'attente de 30 s n'a pas été réveillée ({ecoule:.1f} s)"
