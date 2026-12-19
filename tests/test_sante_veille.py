"""La santé de la veille (`sante.json`) : dernier cycle, dernier succès, dernier arrêt, compteurs et `depuis`.

`veille.SanteVeille` / `charger_sante` / `ecrire_sante` / `SanteIllisible` ; `ConfigurationVeille.sante` ; écrite à
chaque passe et à chaque attente en heures calmes, atomiquement, continuée après un redémarrage ; `wisp recolte etat
<nom> --sante [FICHIER.json]` la relit sans la modifier. Aucun réseau : faux site local (`127.0.0.1`) ou passes
factices.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from wisp import cli, veille

CHEMIN = "2026-12-19T10:00:00+00:00"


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


def _lignes_journal(chemin: Path) -> list[dict[str, Any]]:
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def _sante_attendue(**modifs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "dernier_cycle": None,
        "dernier_succes": None,
        "dernier_arret": None,
        "cycles": 0,
        "passes": 0,
        "alertes": 0,
        "calmes": 0,
        "depuis": CHEMIN,
    }
    base.update(modifs)
    return base


# ═══ SanteVeille : écriture atomique et relecture ═══════════════════════════════════════════════


def test_ecrire_sante_atomique_et_relire(tmp_path: Path):
    chemin = tmp_path / "sous" / "sante.json"
    sante = veille.SanteVeille(
        dernier_cycle={"cycle": 2, "horodatage": CHEMIN, "recette": "catalogue", "code": 0, "statut": "terminee"},
        dernier_succes={"cycle": 2, "horodatage": CHEMIN, "recette": "catalogue", "code": 0, "statut": "terminee"},
        dernier_arret=None,
        cycles=2,
        passes=3,
        alertes=1,
        calmes=0,
        depuis=CHEMIN,
    )
    veille.ecrire_sante(chemin, sante)

    assert chemin.is_file() and not chemin.with_name("sante.json.tmp").exists()
    lu = json.loads(chemin.read_text(encoding="utf-8"))
    assert list(lu) == [
        "dernier_cycle",
        "dernier_succes",
        "dernier_arret",
        "cycles",
        "passes",
        "alertes",
        "calmes",
        "depuis",
    ]
    assert lu == sante.en_dict()
    assert veille.charger_sante(chemin) == sante


def test_ecrire_sante_n_ecrase_pas_l_ancien_si_le_remplacement_echoue(tmp_path: Path, monkeypatch):
    chemin = tmp_path / "sante.json"
    ancienne = veille.SanteVeille(None, None, None, 1, 1, 0, 0, CHEMIN)
    veille.ecrire_sante(chemin, ancienne)
    avant = chemin.read_bytes()

    def refuser(_soi: Path, _cible: Path) -> None:
        raise OSError("remplacement refusé")

    monkeypatch.setattr(Path, "replace", refuser)
    with pytest.raises(OSError):
        veille.ecrire_sante(chemin, veille.SanteVeille(None, None, None, 2, 2, 0, 0, CHEMIN))

    assert chemin.read_bytes() == avant  # l'ancien fichier reste entier : jamais à moitié écrit


def test_charger_sante_absent_rend_none(tmp_path: Path):
    assert veille.charger_sante(tmp_path / "sante.json") is None


@pytest.mark.parametrize(
    ("contenu", "motif"),
    [
        ("{pas du json", "JSON invalide"),
        ("[]", "un objet JSON attendu"),
        ("{}", "dernier_cycle"),
        (
            '{"dernier_cycle": null, "dernier_succes": null, "dernier_arret": null, "cycles": "2", '
            '"passes": 0, "alertes": 0, "calmes": 0, "depuis": "2026-12-19T10:00:00+00:00"}',
            "cycles",
        ),
        (
            '{"dernier_cycle": null, "dernier_succes": null, "dernier_arret": null, "cycles": true, '
            '"passes": 0, "alertes": 0, "calmes": 0, "depuis": "2026-12-19T10:00:00+00:00"}',
            "cycles",
        ),
        (
            '{"dernier_cycle": {"cycle": 0, "horodatage": "x", "recette": "c", "code": 0, "statut": "terminee"}, '
            '"dernier_succes": null, "dernier_arret": null, "cycles": 0, "passes": 0, "alertes": 0, "calmes": 0, '
            '"depuis": "2026-12-19T10:00:00+00:00"}',
            "dernier_cycle.cycle",
        ),
        (
            '{"dernier_cycle": null, "dernier_succes": null, "dernier_arret": {"cycle": 1, "horodatage": "x", '
            '"recette": "c", "code": 1, "statut": "arretee"}, "cycles": 1, "passes": 1, "alertes": 0, "calmes": 0, '
            '"depuis": "2026-12-19T10:00:00+00:00"}',
            "dernier_arret.arret",
        ),
        (
            '{"dernier_cycle": null, "dernier_succes": null, "dernier_arret": null, "cycles": 0, "passes": 0, '
            '"alertes": 0, "calmes": 0, "depuis": ""}',
            "depuis",
        ),
    ],
)
def test_charger_sante_refuse_illisible(tmp_path: Path, contenu: str, motif: str):
    chemin = tmp_path / "sante.json"
    chemin.write_text(contenu, encoding="utf-8")
    with pytest.raises(veille.SanteIllisible) as erreur:
        veille.charger_sante(chemin)
    assert motif in str(erreur.value)
    assert "sante.json" in str(erreur.value)


# ═══ Boucle de veille : santé écrite à chaque passe ══════════════════════════════════════════════


def test_veiller_sante_deux_cycles_dont_une_passe_en_alerte(tmp_path: Path):
    bon = tmp_path / "bon.yaml"
    bon.write_text("nom: bon\n", encoding="utf-8")
    mauvais = tmp_path / "mauvais.yaml"
    mauvais.write_text("nom: mauvais\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    chemin = tmp_path / "sante.json"
    horloge = _Horloge(datetime(2026, 12, 19, 10, 0, tzinfo=UTC))
    vus: list[dict[str, Any] | None] = []
    passes_vues: list[str] = []

    def passe(chemin_recette: Path) -> veille.ResultatPasse:
        vus.append(json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else None)
        nom = chemin_recette.stem
        n = sum(1 for p in passes_vues if p == nom) + 1
        passes_vues.append(nom)
        dossier = tmp_path / f"passe-{nom}-{n}"
        dossier.mkdir()
        if nom == "bon":
            (dossier / "nouveautes.jsonl").write_text(
                json.dumps({"titre": "Paire Alpha", "prix": 10}) + "\n", encoding="utf-8"
            )
            return veille.ResultatPasse("bon", 0, "terminee", n, dossier)
        return veille.ResultatPasse(
            "mauvais",
            1,
            "arretee",
            n,
            dossier,
            arret={
                "signe": "defi",
                "detail": "défi",
                "adresse": "http://127.0.0.1/defi",
                "statut": 403,
                "quand": CHEMIN,
            },
        )

    config = veille.ConfigurationVeille(
        intervalle_s=60.0,
        cycles_max=2,
        jitter=0.0,
        journal=journal,
        filtres=(veille.analyser_filtre("prix<50"),),
        arreter_sur_alerte_site=False,
        sante=chemin,
    )
    bilan = veille.veiller(
        [bon, mauvais], passe, config, horloge=horloge.lire, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )

    assert bilan == veille.BilanVeille(cycles=2, passes=4, alertes=1, arret="cycles")
    # À la première passe, le fichier n'existe pas encore ; ensuite, chaque passe trouve la santé de la précédente.
    assert vus[0] is None
    assert vus[1] == _sante_attendue(
        dernier_cycle={"cycle": 1, "horodatage": CHEMIN, "recette": "bon", "code": 0, "statut": "terminee"},
        dernier_succes={"cycle": 1, "horodatage": CHEMIN, "recette": "bon", "code": 0, "statut": "terminee"},
        cycles=1,
        passes=1,
    )
    assert vus[2] == _sante_attendue(
        dernier_cycle={"cycle": 1, "horodatage": CHEMIN, "recette": "mauvais", "code": 1, "statut": "arretee"},
        dernier_succes={"cycle": 1, "horodatage": CHEMIN, "recette": "bon", "code": 0, "statut": "terminee"},
        dernier_arret={
            "cycle": 1,
            "horodatage": CHEMIN,
            "recette": "mauvais",
            "code": 1,
            "statut": "arretee",
            "arret": {
                "signe": "defi",
                "detail": "défi",
                "adresse": "http://127.0.0.1/defi",
                "statut": 403,
                "quand": CHEMIN,
            },
        },
        cycles=1,
        passes=2,
    )
    assert vus[3] == _sante_attendue(
        dernier_cycle={
            "cycle": 2,
            "horodatage": "2026-12-19T10:02:00+00:00",
            "recette": "bon",
            "code": 0,
            "statut": "terminee",
        },
        dernier_succes={
            "cycle": 2,
            "horodatage": "2026-12-19T10:02:00+00:00",
            "recette": "bon",
            "code": 0,
            "statut": "terminee",
        },
        dernier_arret={
            "cycle": 1,
            "horodatage": CHEMIN,
            "recette": "mauvais",
            "code": 1,
            "statut": "arretee",
            "arret": {
                "signe": "defi",
                "detail": "défi",
                "adresse": "http://127.0.0.1/defi",
                "statut": 403,
                "quand": CHEMIN,
            },
        },
        cycles=2,
        passes=3,
        alertes=1,
    )
    # Dernier arrêt : la passe du cycle 2 (mauvais) ; dernier succès : la passe code 0 du cycle 2 (bon).
    assert json.loads(chemin.read_text(encoding="utf-8")) == _sante_attendue(
        dernier_cycle={
            "cycle": 2,
            "horodatage": "2026-12-19T10:02:00+00:00",
            "recette": "mauvais",
            "code": 1,
            "statut": "arretee",
        },
        dernier_succes={
            "cycle": 2,
            "horodatage": "2026-12-19T10:02:00+00:00",
            "recette": "bon",
            "code": 0,
            "statut": "terminee",
        },
        dernier_arret={
            "cycle": 2,
            "horodatage": "2026-12-19T10:02:00+00:00",
            "recette": "mauvais",
            "code": 1,
            "statut": "arretee",
            "arret": {
                "signe": "defi",
                "detail": "défi",
                "adresse": "http://127.0.0.1/defi",
                "statut": 403,
                "quand": CHEMIN,
            },
        },
        cycles=2,
        passes=4,
        alertes=1,
    )
    assert not (tmp_path / "sante.json.tmp").exists()
    assert [ligne["cycle"] for ligne in _lignes_journal(journal)] == [1, 1, 2, 2]
    assert [ligne["alertes"] for ligne in _lignes_journal(journal)] == [0, 0, 1, 0]


def test_veiller_sante_sans_succes_dernier_succes_null(tmp_path: Path):
    mauvais = tmp_path / "mauvais.yaml"
    mauvais.write_text("nom: mauvais\n", encoding="utf-8")
    chemin = tmp_path / "sante.json"
    horloge = _Horloge(datetime(2026, 12, 19, 10, 0, tzinfo=UTC))

    def passe(_chemin: Path) -> veille.ResultatPasse:
        return veille.ResultatPasse(
            "mauvais",
            1,
            "arretee",
            1,
            None,
            arret={
                "signe": "defi",
                "detail": "défi",
                "adresse": "http://127.0.0.1/defi",
                "statut": 403,
                "quand": CHEMIN,
            },
        )

    config = veille.ConfigurationVeille(
        intervalle_s=0.0,
        cycles_max=1,
        jitter=0.0,
        journal=tmp_path / "veille.jsonl",
        arreter_sur_alerte_site=False,
        sante=chemin,
    )
    bilan = veille.veiller(
        [mauvais], passe, config, horloge=horloge.lire, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )

    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles")
    lu = json.loads(chemin.read_text(encoding="utf-8"))
    assert lu["dernier_succes"] is None  # aucune passe code 0 : jamais une valeur devinée
    assert lu["dernier_cycle"] == {
        "cycle": 1,
        "horodatage": CHEMIN,
        "recette": "mauvais",
        "code": 1,
        "statut": "arretee",
    }
    assert lu["cycles"] == 1 and lu["passes"] == 1 and lu["alertes"] == 0 and lu["calmes"] == 0


def test_veiller_sante_continue_apres_redemarrage(tmp_path: Path):
    recette = tmp_path / "bon.yaml"
    recette.write_text("nom: bon\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    chemin = tmp_path / "sante.json"
    horloge = _Horloge(datetime(2026, 12, 19, 10, 0, tzinfo=UTC))
    compte = {"n": 0}

    def passe(_chemin: Path) -> veille.ResultatPasse:
        compte["n"] += 1
        return veille.ResultatPasse("bon", 0, "terminee", compte["n"], None)

    def config(cycles_max: int) -> veille.ConfigurationVeille:
        return veille.ConfigurationVeille(
            intervalle_s=60.0, cycles_max=cycles_max, jitter=0.0, journal=journal, sante=chemin
        )

    premier = veille.veiller(
        [recette], passe, config(2), horloge=horloge.lire, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )
    assert premier == veille.BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles")
    health_avant = json.loads(chemin.read_text(encoding="utf-8"))
    assert health_avant["depuis"] == CHEMIN and health_avant["cycles"] == 2

    # Redémarrage : la même sortie, la même santé ; un cycle de plus, numéroté 3 (jamais 1 de nouveau).
    horloge.maintenant = datetime(2026, 12, 19, 10, 5, tzinfo=UTC)
    second = veille.veiller(
        [recette], passe, config(1), horloge=horloge.lire, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )

    assert second == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles")
    assert [ligne["cycle"] for ligne in _lignes_journal(journal)] == [1, 2, 3]
    lu = json.loads(chemin.read_text(encoding="utf-8"))
    assert lu["depuis"] == CHEMIN  # depuis la première écriture, jamais la date du redémarrage
    assert (lu["cycles"], lu["passes"], lu["alertes"], lu["calmes"]) == (3, 3, 0, 0)
    assert lu["dernier_cycle"] == {
        "cycle": 3,
        "horodatage": "2026-12-19T10:05:00+00:00",
        "recette": "bon",
        "code": 0,
        "statut": "terminee",
    }
    assert lu["dernier_succes"] == lu["dernier_cycle"]


def test_veiller_sante_illisible_avant_toute_passe(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    chemin = tmp_path / "sante.json"
    chemin.write_text("{pas du json", encoding="utf-8")
    appelee: list[Path] = []

    def passe(chemin_recette: Path) -> veille.ResultatPasse:
        appelee.append(chemin_recette)
        return veille.ResultatPasse("test", 0, "terminee", 1, None)

    config = veille.ConfigurationVeille(
        intervalle_s=60.0, cycles_max=1, journal=tmp_path / "veille.jsonl", sante=chemin
    )
    with pytest.raises(veille.SanteIllisible) as erreur:
        veille.veiller([recette], passe, config, alea=lambda _a, _b: 0.0)

    assert appelee == []  # aucune passe, aucune requête
    assert "JSON invalide" in str(erreur.value)
    assert chemin.read_text(encoding="utf-8") == "{pas du json"  # le fichier n'est pas modifié
    assert not (tmp_path / "veille.jsonl").exists()


def test_veiller_sans_sante_rien_ne_change(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    horloge = _Horloge(datetime(2026, 12, 19, 10, 0, tzinfo=UTC))
    passe = lambda _c: veille.ResultatPasse("test", 0, "terminee", 1, None)  # noqa: E731

    config = veille.ConfigurationVeille(intervalle_s=60.0, cycles_max=2, jitter=0.0, journal=journal)
    bilan = veille.veiller(
        [recette], passe, config, horloge=horloge.lire, dormir=horloge.dormir, alea=lambda _a, _b: 0.0
    )

    assert bilan == veille.BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles")
    assert list(tmp_path.glob("sante.json*")) == []  # sans santé, aucun fichier écrit
    lignes = _lignes_journal(journal)
    assert [ligne["cycle"] for ligne in lignes] == [1, 2]
    assert all(
        set(ligne) == {"cycle", "horodatage", "recette", "code", "statut", "passe", "nouveautes", "alertes"}
        for ligne in lignes
    )
    assert horloge.dormis == [60.0]


def test_veiller_sante_avec_heures_calmes(tmp_path: Path):
    recette = tmp_path / "r.yaml"
    recette.write_text("nom: test\n", encoding="utf-8")
    journal = tmp_path / "veille.jsonl"
    chemin = tmp_path / "sante.json"
    horloge = _Horloge(datetime(2026, 12, 19, 22, 30, tzinfo=UTC))
    pendant_attente: list[dict[str, Any]] = []
    passes_vues: list[datetime] = []

    def dormir(delai: float) -> None:
        if not pendant_attente and chemin.is_file():
            pendant_attente.append(json.loads(chemin.read_text(encoding="utf-8")))
        horloge.dormir(delai)

    def passe(_c: Path) -> veille.ResultatPasse:
        passes_vues.append(horloge.lire())
        return veille.ResultatPasse("test", 0, "terminee", len(passes_vues), None)

    config = veille.ConfigurationVeille(
        intervalle_s=60.0,
        cycles_max=1,
        jitter=0.0,
        journal=journal,
        heures_calmes=veille.analyser_heures_calmes("22:00-07:00"),
        sante=chemin,
    )
    bilan = veille.veiller([recette], passe, config, horloge=horloge.lire, dormir=dormir, alea=lambda _a, _b: 0.0)

    assert bilan == veille.BilanVeille(cycles=1, passes=1, alertes=0, arret="cycles", calmes=1)
    assert passes_vues == [datetime(2026, 12, 20, 7, 0, tzinfo=UTC)]
    # L'attente en heures calmes écrit déjà la santé : `depuis` est l'heure de la plage, aucun cycle encore.
    assert pendant_attente == [
        _sante_attendue(depuis="2026-12-19T22:30:00+00:00", calmes=1),
    ]
    assert json.loads(chemin.read_text(encoding="utf-8")) == _sante_attendue(
        dernier_cycle={
            "cycle": 1,
            "horodatage": "2026-12-20T07:00:00+00:00",
            "recette": "test",
            "code": 0,
            "statut": "terminee",
        },
        dernier_succes={
            "cycle": 1,
            "horodatage": "2026-12-20T07:00:00+00:00",
            "recette": "test",
            "code": 0,
            "statut": "terminee",
        },
        cycles=1,
        passes=1,
        calmes=1,
        depuis="2026-12-19T22:30:00+00:00",
    )


# ═══ CLI : veiller écrit la santé, etat la relit ════════════════════════════════════════════════


class _SitePrix:
    """Faux site local : un catalogue dont le prix descend de 10 à chaque visite (nouveauté au cycle 2)."""

    def __init__(self) -> None:
        self.requetes: list[str] = []
        self.prix = [200]
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                site.requetes.append(self.path)
                if self.path.startswith("/liste"):
                    site.prix[0] = max(100, site.prix[0] - 10)
                    html = (
                        "<html><body>"
                        '<div class="item"><span class="ref">A1</span><span class="titre">Paire Alpha</span>'
                        f'<span class="prix">{site.prix[0]}</span><a class="lien" href="/p/A1">voir</a></div>'
                        "</body></html>"
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                    return
                corps = b"<html>absent</html>"
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._fil = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _SitePrix:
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


def _veiller_cli(recette: Path, sortie: Path, *autres: str) -> int:
    return cli.main(
        [
            "recolte", "veiller", str(recette), "--cycles", "2", "--intervalle", "0",
            "--sans-notif", "--filtre", "prix<200", "--sortie", str(sortie), *autres,
        ]
    )  # fmt: skip


def test_cli_veiller_sante_bout_en_bout(tmp_path: Path, capsys):
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        code = _veiller_cli(recette, sortie)
    flux = capsys.readouterr()

    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    # La sortie écran ne change pas (même bilan, aucune ligne « santé »).
    assert flux.out.rstrip().endswith(
        f"Veille terminée (cycles) : 2 cycle(s), 2 passe(s), 1 alerte(s). Journal : {sortie / 'veille.jsonl'}"
    )
    assert "santé" not in flux.out
    lignes = _lignes_journal(sortie / "veille.jsonl")
    assert [(ligne["cycle"], ligne["code"], ligne["alertes"]) for ligne in lignes] == [(1, 0, 0), (2, 0, 1)]
    assert all(
        set(ligne) == {"cycle", "horodatage", "recette", "code", "statut", "passe", "nouveautes", "alertes"}
        for ligne in lignes
    )
    sante = json.loads((sortie / "sante.json").read_text(encoding="utf-8"))
    assert sante["dernier_cycle"] == {
        "cycle": 2,
        "horodatage": lignes[-1]["horodatage"],
        "recette": "catalogue",
        "code": 0,
        "statut": "terminee",
    }
    assert sante["dernier_succes"] == sante["dernier_cycle"]
    assert sante["dernier_arret"] is None
    assert (sante["cycles"], sante["passes"], sante["alertes"], sante["calmes"]) == (2, 2, 1, 0)
    assert sante["depuis"] == lignes[0]["horodatage"]
    assert not (sortie / "sante.json.tmp").exists()


def test_cli_etat_sante_relit_sans_modifier(tmp_path: Path, capsys):
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        assert _veiller_cli(recette, sortie) == 0
    capsys.readouterr()
    chemin = sortie / "sante.json"
    octets = chemin.read_bytes()

    # Sans --sante : rien ne change (aucune clé « sante », aucune ligne « santé »).
    code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie), "--json"])
    flux = capsys.readouterr()
    assert code == 0 and "sante" not in json.loads(flux.out)
    code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie)])
    flux = capsys.readouterr()
    assert code == 0 and "Récolte catalogue" in flux.out and "santé" not in flux.out

    # --sante sans valeur : sante.json du dossier ; dit le dernier cycle, le dernier succès, les compteurs.
    code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie), "--sante"])
    flux = capsys.readouterr()
    assert code == 0, f"out={flux.out}\nerr={flux.err}"
    assert "santé : dernier cycle : cycle 2 (" in flux.out and "catalogue, code 0, terminee)" in flux.out
    assert "santé : dernier succès : cycle 2 (" in flux.out
    assert "santé : dernier arrêt : aucun" in flux.out
    assert "santé : 2 cycle(s), 2 passe(s), 1 alerte(s), 0 attente(s) en heures calmes depuis " in flux.out
    assert flux.out.rstrip().splitlines()[-1].startswith("  santé : 2 cycle(s)")
    assert chemin.read_bytes() == octets  # --sante sans valeur ne modifie rien non plus

    # --sante FICHIER.json : le fichier donné (ici une mise en forme à part) ; --json ajoute la clé « sante ».
    autre = tmp_path / "autre-sante.json"
    autre.write_text(json.dumps(json.loads(octets), indent=4) + "\n", encoding="utf-8")
    autre_octets = autre.read_bytes()
    code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie), "--sante", str(autre), "--json"])
    flux = capsys.readouterr()
    assert code == 0
    donnees = json.loads(flux.out)
    assert donnees["sante"] == json.loads(octets) and donnees["passe"] == 2
    assert autre.read_bytes() == autre_octets  # relue, jamais réécrite


def test_cli_veiller_sante_illisible_refus_avant_toute_page(tmp_path: Path, capsys):
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        sortie.mkdir()
        (sortie / "sante.json").write_text("{pas du json", encoding="utf-8")
        code = _veiller_cli(recette, sortie)
    flux = capsys.readouterr()

    assert code == 2
    assert "Refus : santé illisible" in flux.err and "JSON invalide" in flux.err
    assert site.requetes == []  # refusée avant toute page
    assert not (sortie / "veille.jsonl").exists()
    assert (sortie / "sante.json").read_text(encoding="utf-8") == "{pas du json"


def test_cli_etat_sante_fichier_absent_refus(tmp_path: Path, capsys):
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        assert _veiller_cli(recette, sortie) == 0
        capsys.readouterr()
        (sortie / "sante.json").unlink()
        code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie), "--sante"])
    flux = capsys.readouterr()

    assert code == 2
    assert "Refus : aucune santé de veille" in flux.err and "sante.json" in flux.err
    assert flux.out == ""  # rien n'est dit avant le refus


def test_cli_etat_sante_illisible_refus(tmp_path: Path, capsys):
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        sortie = tmp_path / "sortie"
        assert _veiller_cli(recette, sortie) == 0
        capsys.readouterr()
        (sortie / "sante.json").write_text("{}", encoding="utf-8")
        code = cli.main(["recolte", "etat", "catalogue", "--sortie", str(sortie), "--sante"])
    flux = capsys.readouterr()

    assert code == 2
    assert "Refus : santé illisible" in flux.err and "dernier_cycle" in flux.err
    assert flux.out == ""


def test_cli_essayer_n_ecrit_pas_de_sante(tmp_path: Path, capsys, monkeypatch):
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "outputs"))
    with _SitePrix() as site:
        recette = _recette(tmp_path, site.port)
        code = cli.main(["recolte", "essayer", str(recette), f"http://127.0.0.1:{site.port}/liste"])
    capsys.readouterr()

    assert code == 0
    assert list(tmp_path.rglob("sante.json*")) == []  # un essai d'une page n'écrit aucune santé
