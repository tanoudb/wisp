"""La mesure avec le vrai moteur : le découpage, l'agrégation et le rapport (sans Chrome)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from outils_memoire import episode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from mesure_decision import MODES, a_faire, agreger, decouper, defauts_de_passe, nom_unite, rendre_section  # noqa: E402

from wisp.memoire.schema import LigneDecision  # noqa: E402


def _passe(taux: float, rpp: float, **defauts) -> dict:
    return {
        "code": 0, "taux": taux, "faites": round(taux * 10), "lues": 10, "requetes": round(rpp * 10),
        "requetes_par_page": rpp, "M1": 1, "secondes": 5.0, "ressources": {"cpu_s": 2.0, "pic_rss_mo": 300.0},
        "defauts": {"episodes_bandit": 10, "episodes_sans_version": 0, "decisions_invalides": 0,
                    "multiplicateurs_sous_un": 0, "gardes_franchies": 0, **defauts},
        "cout_ms_par_cran": {"rapide": [50, 60], "navigateur": [1200]},
    }  # fmt: skip


def _unite(nom: str, fixes: tuple, bandit: tuple) -> dict:
    return {"nom": nom, "regles_fixes": _passe(*fixes), "regles_memoire": _passe(1.0, 1.2), "bandit": _passe(*bandit)}


def test_decoupage_en_unites_et_reprise(tmp_path) -> None:
    unites = decouper(3, 5)
    assert unites == [(0, 5), (1, 6), (2, 7)]
    assert a_faire(unites, tmp_path) == unites
    fait = tmp_path / nom_unite(0, 5)
    fait.mkdir()
    (fait / "mesure.json").write_text("{}")
    assert a_faire(unites, tmp_path) == unites[1:]
    (tmp_path / nom_unite(1, 6)).mkdir()  # un lancement coupé : dossier sans mesure
    with pytest.raises(ValueError, match="incomplet"):
        a_faire(unites, tmp_path)


def test_agregation_c2_taux_et_requetes_par_page() -> None:
    mieux = [_unite(f"u{i}", (1.0, 1.5), (1.0, 1.2)) for i in range(5)]
    agr = agreger(mieux)
    assert agr["c2_chrome"]["tenu"] and agr["modes"]["bandit"]["requetes_par_page_mediane"] == pytest.approx(1.2)
    assert agr["c2_chrome"]["differences_par_unite"][0]["requetes_par_page"] == pytest.approx(-0.3)
    moins_de_pages = [_unite(f"u{i}", (1.0, 1.5), (0.8, 1.2)) for i in range(5)]
    assert not agreger(moins_de_pages)["c2_chrome"]["tenu"]  # le taux baisse : non tenu
    pas_plus_bas = [_unite(f"u{i}", (1.0, 1.2), (1.0, 1.2)) for i in range(5)]
    assert not agreger(pas_plus_bas)["c2_chrome"]["tenu"]  # « strictement plus basses »
    assert set(agr["calibration_s_par_cran"]) == {"rapide", "navigateur"}


def test_la_section_reel_est_ecrite_sans_retouche_manuelle(tmp_path) -> None:
    from _sections_decision import ecrire_section, lire_sections

    unites = [_unite(f"u{i}", (1.0, 1.5), (1.0, 1.2)) for i in range(5)]
    agr = agreger(unites)
    resultats = {
        "date": "2026-12-03T10:00:00", "commit": "abc123456789", "plan": {"repetitions": 5, "graine": 1},
        "lancements": 3, "python": "3.12", "systeme": "Darwin", "arbre_modifie": False,
        "candidat": {"version": "v1", "empreinte_poids": "sha256:" + "a" * 64, "instantane": "chrome-entrainement",
                     "empreinte_instantane": "sha256:" + "b" * 64, "episodes": 100, "episodes_reels": 20, "graine": 1},
    }  # fmt: skip
    texte = rendre_section(resultats, unites, agr)
    document = tmp_path / "rapport.md"
    ecrire_section(document, "chrome", texte, "2026-12-03")
    ecrire_section(document, "chrome", texte, "2026-12-03")  # une seconde fois : la même section, remplacée
    sections = lire_sections(document)
    assert list(sections) == ["chrome"] and "C2 (partie Chrome réel) : tenu" in sections["chrome"]
    assert "commit" not in sections["chrome"].lower() or "abc123456789" in sections["chrome"]
    assert all(m in sections["chrome"] for m, _ in MODES)
    json.dumps(agr)  # sérialisable tel quel


def test_une_passe_bandit_sans_version_est_comptee_comme_defaut() -> None:
    e_ok = episode(politique="bandit-reference", version_politique="bandit-reference@abc")
    e_sans = episode(politique="bandit-reference", version_politique="")
    autre = episode(politique="regles-fixes")
    d = defauts_de_passe([e_ok, e_sans, autre], [])
    assert (d["episodes_bandit"], d["episodes_sans_version"]) == (2, 1)
    mauvais = LigneDecision(
        id="pas-un-uuid", passe="p", mission="m", source="synthetique", hote="h", point="rythme", horodatage=1.0,
        action="0.5", actions_possibles=("1.0", "2.0"), propension=1.0, distribution={"0.5": 1.0},
        politique="bandit-reference", version_politique="v", contexte={}, identite="", id_episode="", jour=0,
    )  # fmt: skip
    d = defauts_de_passe([], [mauvais])
    assert d["multiplicateurs_sous_un"] == 1 and d["decisions_invalides"] == 1 and d["gardes_franchies"] == 2
