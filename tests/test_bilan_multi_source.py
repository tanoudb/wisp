"""Le bilan de qualité de la commande multi-source (`<sortie>/resume.json`) : une ligne par source dans
l'ordre de `selectionner` (`nom`, `hote`, `code`, `retenue`, `raison`, `pages` demandées, `enregistrements`
et `qualite` relus dans le `resume.json` de la dernière passe de la source, sinon `null`, jamais inventés) et
le recoupement (`fusion` `{entites, divergences}` ou `null`). Deux faux sites locaux (`a.localhost` et
`b.localhost`, `tests/site_factice.py`) : aucun réseau.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from site_factice import SiteFactice
from test_multisource_recolte import (
    lancer,
    pages_annonces,
    preparer,
    source_a,
    source_b,
)

from wisp import cli, qualite
from wisp.boucle import _derniere_passe_de_source, lancer_sources
from wisp.multisource import PlanSources, ResultatSource, SourceDecl
from wisp.sources import Protection


def resume_de(sortie: Path) -> dict:
    return json.loads((sortie / "resume.json").read_text(encoding="utf-8"))


def passe(sortie: Path, nom: str) -> dict:
    return json.loads((sortie / nom / "passe-001" / "resume.json").read_text(encoding="utf-8"))


def ligne_par_nom(resume: dict, nom: str) -> dict:
    return next(ligne for ligne in resume["sources"] if ligne["nom"] == nom)


def _cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def lancer_avec(multi: Path, sortie: Path, *options: str) -> int:
    return cli.main(["recolte", "lancer", str(multi), "--sortie", str(sortie), *options])


# --- Deux sources retenues : une ligne par source, puis le recoupement --------------------------


def test_deux_sources_retenues_une_ligne_par_source_et_le_recoupement(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        site_b.modifier_fiche(1, 999_999)  # le prix de REF-001 diffère sur b : une divergence de plus
        multi = preparer(tmp_path, site_a, site_b)
        sortie = tmp_path / "sortie"
        assert lancer(multi, sortie) == 0
        capsys.readouterr()
        assert sorted(p.name for p in sortie.iterdir()) == ["a", "b", "fusion", "resume.json"]
        resume = resume_de(sortie)
        assert sorted(resume) == ["fusion", "sources"]
        assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]  # ordre de `selectionner`
        for nom, site in (("a", site_a), ("b", site_b)):
            ligne = ligne_par_nom(resume, nom)
            p = passe(sortie, nom)
            assert sorted(ligne) == ["code", "enregistrements", "hote", "nom", "pages", "qualite", "raison", "retenue"]
            assert ligne["hote"] == f"{nom}.localhost"
            assert ligne["code"] == 0 and ligne["retenue"] is True and ligne["raison"] == "réussi"
            assert ligne["pages"] == p["pages"]["faites"] == pages_annonces(site) == 6
            assert ligne["enregistrements"] == p["enregistrements"] == {"annonces": 4}
            assert ligne["qualite"] == p["qualite"]  # relu dans le resume.json de la passe, jamais recopié
            assert ligne["qualite"]["verdict"] == "ACCEPTÉ"
        # Recoupement : entités et champs en divergence, relus dans fusion.jsonl
        lignes_fusion = [
            json.loads(ligne)
            for ligne in (sortie / "fusion" / "fusion.jsonl").read_text(encoding="utf-8").splitlines()
            if ligne.strip()
        ]
        attendu = {
            "entites": len(lignes_fusion),
            "divergences": sum(
                1 for ligne in lignes_fusion for statut in ligne["_statuts"].values() if statut == "divergence"
            ),
        }
        assert resume["fusion"] == attendu
        assert resume["fusion"]["entites"] == 4 and resume["fusion"]["divergences"] >= 1
        ref1 = next(ligne for ligne in lignes_fusion if ligne["lien"] == "REF-001")
        assert ref1["_statuts"]["prix"] == "divergence"  # la divergence est dite aussi dans le bilan (comptée)


# --- Source arrêtée sur son seuil : la ligne dit sa raison, la qualité est relue de sa passe ------


def test_source_arretee_sur_son_seuil_qualite_relue_du_resume_json(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        sortie = tmp_path / "sortie"
        assert lancer(multi, sortie) == 0
        capsys.readouterr()
        resume = resume_de(sortie)
        assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]
        a = ligne_par_nom(resume, "a")
        assert a["code"] == 1 and a["retenue"] is False
        assert a["raison"] == "à son seuil, laissée (2 pages)"
        assert a["pages"] == 2 and a["enregistrements"] == {"annonces": 1}
        assert passe(sortie, "a")["statut"] == "budget"
        assert a["qualite"] == passe(sortie, "a")["qualite"]
        assert a["qualite"]["verdict"] == "ACCEPTÉ"
        b = ligne_par_nom(resume, "b")
        assert b["code"] == 0 and b["retenue"] is True and b["pages"] == 6
        assert b["enregistrements"] == {"annonces": 4} and b["qualite"] == passe(sortie, "b")["qualite"]
        assert resume["fusion"] is None  # une seule source retenue : rien à recouper
        assert not (sortie / "fusion").exists()


# --- Aucune source retenue : code 1 et le bilan est écrit quand même ----------------------------


def test_aucune_source_retenue_code_1_et_le_bilan_est_ecrit(tmp_path: Path, capsys) -> None:
    with (
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_a,
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_b,
    ):
        multi = preparer(tmp_path, site_a, site_b)
        sortie = tmp_path / "sortie"
        assert lancer(multi, sortie) == 1
        capsys.readouterr()
        resume = resume_de(sortie)
        assert resume["fusion"] is None
        assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]
        for nom in ("a", "b"):
            ligne = ligne_par_nom(resume, nom)
            assert ligne["code"] == 1 and ligne["retenue"] is False
            assert ligne["raison"] == "page de défi (cloudflare)"
            assert ligne["pages"] == 1
            assert ligne["enregistrements"] == {}
            assert ligne["qualite"] == passe(sortie, nom)["qualite"]  # relue de la passe, même sans donnée
            assert ligne["qualite"]["verdict"] == "ACCEPTÉ"


# --- Source au seuil dès le début (2e commande avec `--budget`) : aucune passe écrite ----------------


def test_source_au_seuil_des_le_depart_aucune_passe_et_rien_d_invente(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        budget = tmp_path / "budget.json"
        assert lancer_avec(multi, tmp_path / "sortie-1", "--budget", str(budget)) == 0
        capsys.readouterr()
        sortie = tmp_path / "sortie-2"
        assert lancer_avec(multi, sortie, "--budget", str(budget)) == 0
        capsys.readouterr()
        assert sorted(p.name for p in sortie.iterdir()) == ["b", "resume.json"]  # aucune passe de a
        resume = resume_de(sortie)
        assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]
        assert ligne_par_nom(resume, "a") == {
            "nom": "a",
            "hote": "a.localhost",
            "code": 0,
            "retenue": False,
            "raison": "à son seuil, laissée",
            "pages": 0,
            "enregistrements": None,  # aucune passe écrite : jamais une valeur inventée
            "qualite": None,
        }
        b = ligne_par_nom(resume, "b")
        assert b["code"] == 0 and b["retenue"] is True and b["pages"] == 6
        assert b["qualite"] == passe(sortie, "b")["qualite"]
        assert resume["fusion"] is None


# --- Source refusée avant le site : une entrée, sans passe écrite ---------------------------------


def test_source_refusee_avant_le_site_entree_sans_passe(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(hote="autre.localhost"), source_b()])
        sortie = tmp_path / "sortie"
        assert lancer(multi, sortie) == 0
        capsys.readouterr()
        resume = resume_de(sortie)
        assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]
        assert ligne_par_nom(resume, "a") == {
            "nom": "a",
            "hote": "autre.localhost",
            "code": 1,
            "retenue": False,
            "raison": "hôte déclaré autre.localhost hors des hôtes de sa recette",
            "pages": 0,
            "enregistrements": None,
            "qualite": None,
        }
        assert pages_annonces(site_a) == 0 and not (sortie / "a").exists()
        assert ligne_par_nom(resume, "b")["retenue"] is True
        assert resume["fusion"] is None


# --- Sans `sources:` : rien ne change ; les lecteurs existants lisent toujours pareil ------------


def test_recette_sans_sources_rien_ne_change(tmp_path: Path, capsys) -> None:
    from test_multisource_recolte import texte_recette

    with SiteFactice(annonces=4, par_page=2) as site_a:
        simple = tmp_path / "simple.yaml"
        simple.write_text(texte_recette("a.localhost", site_a.port, "simple"), encoding="utf-8")
        sortie = tmp_path / "sortie"
        assert cli.main(["recolte", "lancer", str(simple), "--sortie", str(sortie)]) == 0
        capsys.readouterr()
        assert sorted(p.name for p in sortie.iterdir()) == ["etat.sqlite3", "passe-001", "verrou"]
        assert not (sortie / "resume.json").exists()  # aucun bilan de commande sans `sources:`
        assert (sortie / "passe-001" / "resume.json").is_file()


def test_le_bilan_ne_casse_pas_les_lecteurs_existants(tmp_path: Path) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b)
        sortie = tmp_path / "sortie"
        assert lancer(multi, sortie) == 0
        assert (sortie / "resume.json").is_file()
        # `wisp recolte etat <nom> --sortie <sortie>/<nom>` lit toujours la passe de la source
        code, out, _ = _cli(["recolte", "etat", "b", "--sortie", str(sortie / "b"), "--json"])
        assert code == 0
        etat = json.loads(out)
        assert etat["statut"] == "terminee" and etat["enregistrements"] == {"annonces": 4}
        # `qualite.volumes_precedents` lit toujours `passe-NNN/resume.json` sous le dossier de la source
        assert qualite.volumes_precedents(sortie / "b", 2) == {"annonces": 4}
        assert qualite.volumes_precedents(sortie / "a", 2) == {"annonces": 4}


# --- `lancer_sources` seul : un faux lanceur sans passe, aucun champ couvert ----------------------


def test_lancer_sources_avec_un_faux_lanceur_bilan_sans_passe(tmp_path: Path) -> None:
    plan = PlanSources(
        sources=(
            SourceDecl("a", Path("a.yaml"), "a.test", Protection.OUVERTE, cout=1.0, plafond=10),
            SourceDecl("b", Path("b.yaml"), "b.test", Protection.OUVERTE, cout=2.0, plafond=10),
        )
    )

    def lancer(source: SourceDecl) -> ResultatSource:
        if source.nom == "a":
            return ResultatSource("a", 0, 3, [{"lien": "1", "prix": 10}], "")
        return ResultatSource("b", 0, 2, [{"lien": "1", "prix": 20}], "")

    lignes: list[str] = []
    code = lancer_sources(plan, lancer, tmp_path, ecrire=lignes.append)
    assert code == 0
    resume = resume_de(tmp_path)
    assert [ligne["nom"] for ligne in resume["sources"]] == ["a", "b"]
    assert [ligne["pages"] for ligne in resume["sources"]] == [3, 2]  # pages demandées rendues par le lanceur
    assert [ligne["hote"] for ligne in resume["sources"]] == ["a.test", "b.test"]
    for ligne in resume["sources"]:
        assert ligne["code"] == 0 and ligne["retenue"] is True and ligne["raison"] == "réussi"
        assert ligne["enregistrements"] is None and ligne["qualite"] is None  # aucune passe écrite : rien d'inventé
    assert resume["fusion"] == {"entites": 1, "divergences": 1}


def test_lancer_sources_sans_source_qui_couvre_les_champs_ecrit_un_bilan_vide(tmp_path: Path) -> None:
    plan = PlanSources(
        sources=(SourceDecl("a", Path("a.yaml"), "a.test", Protection.OUVERTE, champs=frozenset({"titre"})),),
        champs=frozenset({"prix"}),
    )
    lignes: list[str] = []
    code = lancer_sources(
        plan, lambda source: ResultatSource(source.nom, 0, 1, [{"x": 1}], ""), tmp_path, ecrire=lignes.append
    )
    assert code == 1 and "Aucune source ne couvre les champs demandés." in lignes
    assert resume_de(tmp_path) == {"sources": [], "fusion": None}


# --- La dernière passe de la source : lue par son numéro, jamais une valeur devinée ----------------


def test_la_derniere_passe_est_lue_par_son_numero_et_jamais_une_valeur_inventee(tmp_path: Path) -> None:
    assert _derniere_passe_de_source(tmp_path / "absente") is None
    dossier = tmp_path / "a"
    for numero, faites in ((9, 9), (10, 10), (2, 2)):
        (dossier / f"passe-{numero:03d}").mkdir(parents=True)
        (dossier / f"passe-{numero:03d}" / "resume.json").write_text(
            json.dumps({"pages": {"faites": faites}}), encoding="utf-8"
        )
    assert _derniere_passe_de_source(dossier) == {"pages": {"faites": 10}}  # 10 > 9 : pas l'ordre du texte
    (dossier / "passe-010" / "resume.json").write_text("{pas du json", encoding="utf-8")
    assert _derniere_passe_de_source(dossier) is None  # illisible : jamais une valeur devinée
    (dossier / "passe-010" / "resume.json").write_text(json.dumps({"pages": {"faites": 10}}), encoding="utf-8")
    (dossier / "passe-011").mkdir()  # la dernière passe n'a pas de resume.json : rien
    assert _derniere_passe_de_source(dossier) is None
