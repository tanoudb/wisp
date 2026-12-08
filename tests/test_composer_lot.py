"""`scripts/composer_lot.py` : un lot composé hors de git, à partir de la liste lue par Chrome d'un lot et des fiches
lues en HTTP par un autre. L'index composé dit « chrome » pour ces fiches ; la règle du rejeu
(`pages_gardees.Rejeu.trouver`) ne change pas. Lots synthétiques, adresses et pages inventées."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from wisp import pages_gardees

RACINE = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location("composer_lot", RACINE / "scripts" / "composer_lot.py")
composer_lot = importlib.util.module_from_spec(_SPEC)
sys.modules["composer_lot"] = composer_lot
_SPEC.loader.exec_module(composer_lot)

LISTE = "https://exemple.invalid/recherche?text=mini"
PAGE_2 = "https://exemple.invalid/recherche?text=mini&page=2"
FICHES = [f"https://exemple.invalid/ad/{700 + i}" for i in range(3)]


def entree(n: int, adresse: str, moteur: str, etape: str, statut: int = 200, fichier: str | None = None) -> dict:
    return {
        "adresse": adresse, "methode": "GET", "etape": etape, "moteur": moteur, "statut": statut,
        "type": "text/html; charset=utf-8", "octets": 10, "defi": statut == 403, "tronquee": False, "n": n,
        "fichier": fichier or f"{n:03d}-{etape.replace(' ', '-')}-exemple.invalid.html", "octets_ecrits": 10,
    }  # fmt: skip


def ecrire_lot(racine: Path, nom: str, entrees: list[dict], corps: dict[str, str]) -> Path:
    pages = racine / nom / "pages"
    pages.mkdir(parents=True)
    for e in entrees:
        (pages / e["fichier"]).write_text(corps[e["fichier"]], encoding="utf-8")
    (pages / "index.jsonl").write_text("\n".join(json.dumps(e) for e in entrees) + "\n", encoding="utf-8")
    return racine / nom


@pytest.fixture
def lots(tmp_path):
    liste = [
        entree(1, "https://exemple.invalid/robots.txt", "robots", "profil", fichier="001-profil.txt"),
        entree(2, LISTE, "http", "profil", 403, "002-profil.html"),
        entree(3, LISTE, "chrome", "essai M7", 200, "003-essai-M7.html"),
    ]
    http = [
        entree(1, "https://exemple.invalid/robots.txt", "robots", "profil", fichier="001-profil.txt"),
        entree(2, LISTE, "http", "profil", 200, "002-profil.html"),
        *[entree(3 + i, a, "http", "essai M4", 200, f"00{3 + i}-essai-M4.html") for i, a in enumerate(FICHES)],
        entree(6, PAGE_2, "http", "essai M4", 200, "006-essai-M4.html"),
    ]
    corps_liste = {"001-profil.txt": "robots", "002-profil.html": "défi", "003-essai-M7.html": "liste rendue"}
    corps_http = {
        "001-profil.txt": "robots", "002-profil.html": "liste http",
        **{f"00{3 + i}-essai-M4.html": f"fiche {i}" for i in range(3)}, "006-essai-M4.html": "page 2",
    }  # fmt: skip
    return (
        ecrire_lot(tmp_path / "liste", "site", liste, corps_liste),
        ecrire_lot(tmp_path / "fiches", "site", http, corps_http),
        tmp_path,
    )


def composer(lots, *adresses: str, sortie: str = "compose"):
    dossier_liste, dossier_fiches, tmp = lots
    arguments = [
        "--liste", str(dossier_liste.parent), "--fiches", str(dossier_fiches.parent), "--essai", "site",
        "--sortie", str(tmp / sortie), *[a for adresse in adresses for a in ("--fiche", adresse)],
    ]  # fmt: skip
    return composer_lot.main(arguments)


def empreinte(dossier: Path) -> dict[str, str]:
    return {
        str(p.relative_to(dossier)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(dossier.rglob("*"))
        if p.is_file()
    }


def test_les_fiches_du_lot_http_deviennent_des_reponses_servies_au_navigateur(lots):
    assert composer(lots, *FICHES) == 0
    pages = lots[2] / "compose" / "site" / "pages"
    rejeu = pages_gardees.Rejeu(pages)
    for numero, adresse in enumerate(FICHES):
        page = rejeu.trouver(adresse, moteur=pages_gardees.CHROME)
        assert page.moteur == "chrome" and page.statut == 200 and page.corps.decode() == f"fiche {numero}"
    liste = rejeu.trouver(LISTE, moteur=pages_gardees.CHROME)
    assert liste.corps.decode() == "liste rendue"  # la liste de ce lot, pas celle du lot des fiches


def test_la_page_2_et_les_autres_pages_du_lot_http_ne_sont_pas_reprises(lots):
    assert composer(lots, *FICHES) == 0
    rejeu = pages_gardees.Rejeu(lots[2] / "compose" / "site" / "pages")
    with pytest.raises(pages_gardees.PageAbsente):
        rejeu.trouver(PAGE_2, moteur=pages_gardees.CHROME)
    with pytest.raises(pages_gardees.PageAbsente):
        rejeu.trouver(PAGE_2)


def test_la_regle_du_rejeu_ne_se_relache_pas_le_lot_http_seul_refuse_ces_fiches_au_navigateur(lots):
    """Le même lot, non composé : les fiches y sont indexées `http`, un navigateur ne les reçoit pas."""
    rejeu = pages_gardees.Rejeu(lots[1] / "pages")
    with pytest.raises(pages_gardees.PageAbsente):
        rejeu.trouver(FICHES[0], moteur=pages_gardees.CHROME)


def test_les_deux_lots_d_origine_ne_sont_pas_touches(lots):
    avant = (empreinte(lots[0]), empreinte(lots[1]))
    assert composer(lots, *FICHES) == 0
    assert (empreinte(lots[0]), empreinte(lots[1])) == avant


def test_une_fiche_absente_du_lot_des_fiches_refuse_et_n_ecrit_rien(lots, capsys):
    assert composer(lots, FICHES[0], "https://exemple.invalid/ad/999") == 2
    assert "999" in capsys.readouterr().err
    assert not (lots[2] / "compose").exists()


def test_une_fiche_qui_n_a_pas_repondu_en_2xx_est_refusee(tmp_path, capsys):
    liste = ecrire_lot(
        tmp_path / "l", "site", [entree(1, LISTE, "chrome", "essai M7")], {"001-essai-M7-exemple.invalid.html": "x"}
    )
    refus = ecrire_lot(
        tmp_path / "f",
        "site",
        [entree(1, FICHES[0], "http", "essai M4", 403)],
        {"001-essai-M4-exemple.invalid.html": "refus"},
    )
    code = composer_lot.main(
        [
            "--liste",
            str(liste.parent),
            "--fiches",
            str(refus.parent),
            "--essai",
            "site",
            "--sortie",
            str(tmp_path / "c"),
            "--fiche",
            FICHES[0],
        ]
    )
    assert code == 2 and "403" in capsys.readouterr().err


def test_un_dossier_de_sortie_existant_n_est_jamais_ecrase(lots):
    (lots[2] / "compose").mkdir()
    assert composer(lots, *FICHES) == 2


def test_le_lot_compose_ne_va_jamais_dans_le_depot(lots, capsys):
    dedans = RACINE / "outputs-test-composer"
    code = composer_lot.main(
        [
            "--liste",
            str(lots[0].parent),
            "--fiches",
            str(lots[1].parent),
            "--essai",
            "site",
            "--sortie",
            str(dedans),
            "--fiche",
            FICHES[0],
        ]
    )
    assert code == 2 and not dedans.exists() and "dépôt" in capsys.readouterr().err


def test_l_index_compose_garde_les_champs_et_numerote_la_suite(lots):
    assert composer(lots, *FICHES) == 0
    index = [
        json.loads(ligne) for ligne in (lots[2] / "compose" / "site" / "pages" / "index.jsonl").read_text().splitlines()
    ]
    assert [e["n"] for e in index] == list(range(1, len(index) + 1))
    nouvelles = index[3:]
    assert [e["adresse"] for e in nouvelles] == FICHES
    assert all(
        e["moteur"] == "chrome"
        and e["etape"] == "essai M7"
        and (lots[2] / "compose" / "site" / "pages" / e["fichier"]).is_file()
        for e in nouvelles
    )
