"""Les heures calmes de `wisp recolte veiller` : aucune passe pendant la plage, la veille attend la fin.

`veille.HeuresCalmes` / `analyser_heures_calmes` / `est_en_heures_calmes` / `fin_des_heures_calmes` et
`ConfigurationVeille.heures_calmes` ; ligne `calme` au journal (`veille.jsonl`) ; `BilanVeille.calmes` ;
`--heures-calmes HH:MM-HH:MM` sur la commande. Aucun réseau : faux site local (`127.0.0.1`) ou horloge factice.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from datetime import time as Heure
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from wisp import cli, veille


class _Horloge:
    """Horloge factice : `dormir` avance l'instant du délai demandé (aucune vraie attente)."""

    def __init__(self, debut: datetime) -> None:
        self.maintenant = debut
        self.dormis: list[float] = []

    def lire(self) -> datetime:
        return self.maintenant

    def dormir(self, delai: float) -> None:
        self.dormis.append(delai)
        self.maintenant += timedelta(seconds=delai)


def _passe(recette: str = "test", passe: int = 1) -> veille.ResultatPasse:
    return veille.ResultatPasse(recette=recette, code=0, statut="terminee", passe=passe, dossier_passe=None)


def _lignes_journal(chemin: Path) -> list[dict[str, Any]]:
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


# ═══ Plage : analyse et appartenance ════════════════════════════════════════════════════════════


def test_analyser_heures_calmes():
    nuit = veille.analyser_heures_calmes("22:00-07:00")
    assert nuit == veille.HeuresCalmes(debut=Heure(22, 0), fin=Heure(7, 0))
    jour = veille.analyser_heures_calmes(" 09:00-17:30 ")
    assert jour == veille.HeuresCalmes(debut=Heure(9, 0), fin=Heure(17, 30))
    # Une heure sans zéro de tête se lit quand même (`7:00` = `07:00`).
    assert veille.analyser_heures_calmes("22:00-7:00") == nuit


@pytest.mark.parametrize(
    ("texte", "motif"),
    [
        ("25:00-07:00", "hors de 00:00 à 23:59"),
        ("22:00-07:60", "hors de 00:00 à 23:59"),
        ("07:00-07:00", "début et fin égaux"),
        ("22:00", "heures calmes attendues en HH:MM-HH:MM"),
        ("22:00-07:00-08:00", "heures calmes attendues en HH:MM-HH:MM"),
        ("", "heures calmes attendues en HH:MM-HH:MM"),
        ("22:00-", "heure attendue en HH:MM"),
        ("-07:00", "heure attendue en HH:MM"),
        ("22h-07h", "heure attendue en HH:MM"),
        ("2a:00-07:00", "heure attendue en HH:MM"),
    ],
)
def test_analyser_heures_calmes_refuse(texte: str, motif: str):
    with pytest.raises(ValueError, match=motif):
        veille.analyser_heures_calmes(texte)


@pytest.mark.parametrize("heure", [22, 23, 0, 3, 6])
def test_est_en_heures_calmes_plage_de_nuit(heure: int):
    plage = veille.analyser_heures_calmes("22:00-07:00")
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, heure, 0, tzinfo=UTC), plage) is True


def test_est_en_heures_calmes_bornes_de_la_nuit():
    plage = veille.analyser_heures_calmes("22:00-07:00")
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 21, 59, 59, tzinfo=UTC), plage) is False
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 22, 0, tzinfo=UTC), plage) is True  # début inclus
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 6, 59, 59, tzinfo=UTC), plage) is True
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 7, 0, tzinfo=UTC), plage) is False  # fin exclue


def test_est_en_heures_calmes_plage_du_jour():
    plage = veille.analyser_heures_calmes("09:00-17:00")
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 8, 59, tzinfo=UTC), plage) is False
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 9, 0, tzinfo=UTC), plage) is True
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 16, 59, tzinfo=UTC), plage) is True
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 17, 0, tzinfo=UTC), plage) is False
    assert veille.est_en_heures_calmes(datetime(2026, 12, 19, 23, 0, tzinfo=UTC), plage) is False


def test_fin_des_heures_calmes():
    nuit = veille.analyser_heures_calmes("22:00-07:00")
    # Avant minuit : la plage finit le lendemain à 07:00, secondes et microsecondes à zéro.
    assert veille.fin_des_heures_calmes(datetime(2026, 12, 19, 23, 30, 12, tzinfo=UTC), nuit) == datetime(
        2026, 12, 20, 7, 0, tzinfo=UTC
    )
    # Après minuit : la plage finit le même jour à 07:00.
    assert veille.fin_des_heures_calmes(datetime(2026, 12, 19, 3, 0, tzinfo=UTC), nuit) == datetime(
        2026, 12, 19, 7, 0, tzinfo=UTC
    )
    # Plage du jour : le même jour si `fin` vient après l'instant.
    jour = veille.analyser_heures_calmes("09:00-17:00")
    assert veille.fin_des_heures_calmes(datetime(2026, 12, 19, 9, 30, tzinfo=UTC), jour) == datetime(
        2026, 12, 19, 17, 0, tzinfo=UTC
    )


# ═══ Boucle de veille : aucune passe pendant la plage ══════════════════════════════════════════


def test_veiller_heures_calmes_aucune_passe_pendant_la_plage(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    horloge = _Horloge(datetime(2026, 12, 19, 22, 30, tzinfo=UTC))
    passes_vues: list[datetime] = []

    def passe(_c: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire())
        return _passe(passe=len(passes_vues))

    config = veille.ConfigurationVeille(
        intervalle_s=60.0,
        cycles_max=2,
        jitter=0.0,
        journal=journal,
        heures_calmes=veille.analyser_heures_calmes("22:00-07:00"),
    )
    bilan = veille.veiller(
        [recette],
        passe,
        config,
        horloge=horloge.lire,
        dormir=horloge.dormir,
        alea=lambda _a, _b: 0.0,
    )

    assert bilan == veille.BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles", calmes=1)
    assert passes_vues == [
        datetime(2026, 12, 20, 7, 0, tzinfo=UTC),
        datetime(2026, 12, 20, 7, 1, tzinfo=UTC),
    ]
    assert horloge.dormis == [8.5 * 3600.0, 60.0]

    lignes = _lignes_journal(journal)
    assert len(lignes) == 3
    assert lignes[0] == {
        "cycle": 0,
        "horodatage": "2026-12-19T22:30:00+00:00",
        "calme": True,
        "attente_s": 8.5 * 3600.0,
        "reprise": "2026-12-20T07:00:00+00:00",
    }
    assert [ligne["cycle"] for ligne in lignes[1:]] == [1, 2]
    assert all(ligne["nouveautes"] == 0 and ligne["alertes"] == 0 for ligne in lignes[1:])


def test_veiller_heures_calmes_plage_du_jour_attend_la_fin_le_meme_jour(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    horloge = _Horloge(datetime(2026, 12, 19, 9, 30, tzinfo=UTC))
    passes_vues: list[datetime] = []

    def passe(_c: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire())
        return _passe(passe=len(passes_vues))

    config = veille.ConfigurationVeille(
        intervalle_s=60.0,
        cycles_max=1,
        jitter=0.0,
        heures_calmes=veille.analyser_heures_calmes("09:00-17:00"),
    )
    bilan = veille.veiller([recette], passe, config, horloge=horloge.lire, dormir=horloge.dormir)

    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles", calmes=1)
    assert passes_vues == [datetime(2026, 12, 19, 17, 0, tzinfo=UTC)]
    assert horloge.dormis == [7.5 * 3600.0]


def test_veiller_heures_calmes_hors_plage_rien_ne_change(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    horloge = _Horloge(datetime(2026, 12, 19, 12, 0, tzinfo=UTC))
    passes_vues: list[datetime] = []

    def passe(_c: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire())
        return _passe()

    config = veille.ConfigurationVeille(
        intervalle_s=60.0,
        cycles_max=1,
        jitter=0.0,
        journal=journal,
        heures_calmes=veille.analyser_heures_calmes("22:00-07:00"),
    )
    bilan = veille.veiller([recette], passe, config, horloge=horloge.lire, dormir=horloge.dormir)

    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles", calmes=0)
    assert passes_vues == [datetime(2026, 12, 19, 12, 0, tzinfo=UTC)]
    assert horloge.dormis == []
    lignes = _lignes_journal(journal)
    assert len(lignes) == 1 and "calme" not in lignes[0]


def test_veiller_sans_heures_calmes_passe_immediatement(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    horloge = _Horloge(datetime(2026, 12, 19, 23, 0, tzinfo=UTC))
    passes_vues: list[datetime] = []

    def passe(_c: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire())
        return _passe()

    bilan = veille.veiller(
        [recette], passe, veille.ConfigurationVeille(intervalle_s=60.0, cycles_max=1, jitter=0.0),
        horloge=horloge.lire, dormir=horloge.dormir,
    )  # fmt: skip

    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles")
    assert passes_vues == [datetime(2026, 12, 19, 23, 0, tzinfo=UTC)]
    assert horloge.dormis == []


def test_sigterm_reveille_l_attente_en_heures_calmes(tmp_path: Path):
    import signal

    maintenant = datetime.now().astimezone()
    debut = (maintenant - timedelta(minutes=30)).strftime("%H:%M")
    fin = (maintenant + timedelta(minutes=30)).strftime("%H:%M")
    journal = tmp_path / "veille.jsonl"
    geste_avant = signal.getsignal(signal.SIGTERM)
    passes: list[int] = []

    def passe(_chemin: Path) -> veille.ResultatPasse:
        passes.append(1)
        return _passe()

    def envoyer() -> None:
        time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=envoyer, daemon=True).start()
    debut_mesure = time.monotonic()
    config = veille.ConfigurationVeille(
        intervalle_s=30.0,
        journal=journal,
        heures_calmes=veille.analyser_heures_calmes(f"{debut}-{fin}"),
    )
    bilan = veille.veiller([Path("r.yaml")], passe, config)
    ecoule = time.monotonic() - debut_mesure

    assert bilan.arret == "interrompue"
    assert bilan.calmes == 1 and passes == []
    assert ecoule < 10, f"l'attente de la plage calme n'a pas été réveillée ({ecoule:.1f} s)"
    assert signal.getsignal(signal.SIGTERM) is geste_avant
    lignes = _lignes_journal(journal)
    assert len(lignes) == 1 and lignes[0]["calme"] is True and lignes[0]["reprise"]


# ═══ Commande : `--heures-calmes` ══════════════════════════════════════════════════════════════


class _SiteCatalogue:
    """Un catalogue local d'une page : la veille fait ses passes sans réseau."""

    def __init__(self) -> None:
        html = (
            b"<html><body>"
            b'<div class="item"><span class="ref">A1</span><span class="titre">Paire Alpha</span>'
            b'<span class="prix">190</span><a class="lien" href="/p/A1">voir</a></div>'
            b"</body></html>"
        )

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, *_args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._fil = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _SiteCatalogue:
        self._fil.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def _recette(dossier: Path, port: int) -> Path:
    chemin = dossier / "catalogue.yaml"
    chemin.write_text(
        f"""recette: 1
nom: catalogue
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:{port}/liste', type: liste}}]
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
    return chemin


@pytest.mark.parametrize("texte", ["25:00-07:00", "07:00-07:00", "22:00", "nuit", "22h-07h"])
def test_cli_veiller_heures_calmes_refus_avant_toute_page(tmp_path: Path, capsys, texte: str):
    with _SiteCatalogue() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        code = cli.main(
            [
                "recolte", "veiller", str(recette), "--heures-calmes", texte,
                "--cycles", "1", "--intervalle", "0", "--sans-notif", "--sortie", str(sortie),
            ]
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 2
    assert "Refus : --heures-calmes" in flux.err
    assert not sortie.exists()  # aucune page, aucun dossier écrit


def test_cli_veiller_heures_calmes_bout_en_bout(tmp_path: Path, capsys, monkeypatch):
    with _SiteCatalogue() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        courant = {"t": datetime(2026, 12, 19, 22, 30, tzinfo=UTC)}

        def lire() -> datetime:
            return courant["t"]

        def avancer(secondes: float) -> None:
            courant["t"] = courant["t"] + timedelta(seconds=secondes)

        monkeypatch.setattr(veille, "_horodatage_defaut", lire)
        monkeypatch.setattr(veille.time, "sleep", avancer)
        code = cli.main(
            [
                "recolte", "veiller", str(recette), "--heures-calmes", "22:00-07:00",
                "--intervalle", "0.1", "--cycles", "2", "--sans-notif", "--sortie", str(sortie),
            ]
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "1 attente(s) en heures calmes" in flux.out
    assert "2 cycle(s)" in flux.out and "2 passe(s)" in flux.out
    lignes = _lignes_journal(sortie / "veille.jsonl")
    assert len(lignes) == 3
    assert lignes[0]["calme"] is True and lignes[0]["reprise"] == "2026-12-20T07:00:00+00:00"
    assert [ligne["cycle"] for ligne in lignes[1:]] == [1, 2]
    assert [ligne["code"] for ligne in lignes[1:]] == [0, 0]


def test_cli_veiller_heures_calmes_hors_plage_sans_attente(tmp_path: Path, capsys):
    maintenant = datetime.now().astimezone()
    debut = (maintenant.hour + 3) % 24
    fin = (maintenant.hour + 4) % 24
    plage_loin = f"{debut:02d}:00-{fin:02d}:00"
    with _SiteCatalogue() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        code = cli.main(
            [
                "recolte", "veiller", str(recette), "--heures-calmes", plage_loin,
                "--cycles", "1", "--intervalle", "0", "--sans-notif", "--sortie", str(sortie),
            ]
        )  # fmt: skip
    flux = capsys.readouterr()
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "heures calmes" not in flux.out
    assert "1 cycle(s)" in flux.out and "1 passe(s)" in flux.out
    lignes = _lignes_journal(sortie / "veille.jsonl")
    assert len(lignes) == 1 and "calme" not in lignes[0]
