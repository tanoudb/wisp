"""La recette qui déclare `sources:` : une seule commande multi-source (`wisp recolte lancer <recette>`).

Deux faux sites locaux (`a.localhost` et `b.localhost`, `tests/site_factice.py`) : l'un bloqué (défi servi sur
les fiches), l'autre ouvert. La commande joue chaque source en une passe, dans l'ordre de `selectionner`, avec un
seul budget de volume par hôte (chaque page demandée comptée) : une source à son seuil arrête sa passe et la
suivante est essayée ; les sources retenues sont recoupées (`fusion.jsonl`, `divergences.md`, aucune valeur
inventée). Aucun réseau.
"""

from __future__ import annotations

import json
from pathlib import Path

from site_factice import SiteFactice

from wisp import cli
from wisp.boucle import (
    budget_des_sources,
    lancer_sources,
    ordre_des_sources,
    plan_des_sources,
)
from wisp.multisource import PlanInvalide, PlanSources, ResultatSource, SourceDecl, charger
from wisp.sources import BudgetVolume, Protection


def texte_recette(hote: str, port: int, nom: str, extra: str = "") -> str:
    return f"""recette: 1
nom: {nom}
hotes: [{hote}]
depart: [{{url: 'http://{hote}:{port}/annonces?page=1', type: liste}}]
rythme: libre
{extra}
pages:
  liste:
    url: '^/annonces\\?page=\\d+$'
    requis: ".fiche"
    suivre:
      - {{liens: "a.fiche", vers: fiche}}
      - {{liens: "a.suivante", vers: liste}}
  fiche:
    url: '^/annonces/REF-\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          titre: ".titre"
          ville: ".ville"
          prix: {{css: ".prix", format: entier}}
          surface_m2: {{css: ".surface", format: entier}}
          lien: ".ref"  # au banc : la référence, la même sur les deux faux sites (clé du recoupement)
"""


def declaration(sources: list[dict[str, object]]) -> str:
    lignes = ["sources:"]
    for source in sources:
        premier = True
        for cle, valeur in source.items():
            if cle == "champs":
                valeur = "[" + ", ".join(str(c) for c in valeur) + "]"  # type: ignore[union-attr]
            lignes.append(f"{'  - ' if premier else '    '}{cle}: {valeur}")
            premier = False
    return "\n".join(lignes) + "\n"


def source_b(**champs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "nom": "b",
        "recette": "b.yaml",
        "hote": "b.localhost",
        "protection": "moderee",
        "cout": 2,
        "champs": [],
        "plafond": 50,
    }
    base.update(champs)
    return base


def source_a(**champs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "nom": "a",
        "recette": "a.yaml",
        "hote": "a.localhost",
        "protection": "ouverte",
        "cout": 1,
        "champs": [],
        "plafond": 50,
    }
    base.update(champs)
    return base


def preparer(
    dossier: Path, site_a: SiteFactice, site_b: SiteFactice, sources: list[dict[str, object]] | None = None
) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "a.yaml").write_text(texte_recette("a.localhost", site_a.port, "a"), encoding="utf-8")
    (dossier / "b.yaml").write_text(texte_recette("b.localhost", site_b.port, "b"), encoding="utf-8")
    multi = dossier / "multi.yaml"
    multi.write_text(
        texte_recette("a.localhost", site_a.port, "multi", declaration(sources or [source_a(), source_b()])),
        encoding="utf-8",
    )
    return multi


def lancer(multi: Path, sortie: Path) -> int:
    return cli.main(["recolte", "lancer", str(multi), "--sortie", str(sortie)])


def pages_annonces(site: SiteFactice) -> int:
    return sum(1 for chemin in site.requetes if chemin.startswith("/annonces"))


def lignes_de_sortie(texte: str) -> list[str]:
    return [
        ligne for ligne in texte.splitlines() if ligne.startswith(("a :", "b :", "source(s)", "Sources", "Une seule"))
    ]


# --- Une source bloquée, l'autre ouverte : la commande bascule --------------------------------


def test_une_seule_commande_joue_les_sources_et_bascule_sur_l_autre(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b)
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 0
        lignes = lignes_de_sortie(sortie)
        assert any(ligne.startswith("a : code 1") for ligne in lignes)
        assert "b : code 0 (réussi)" in lignes
        assert "source(s) retenue(s) : b" in lignes
        # a : la liste, puis une fiche qui répond par un défi ; b : 2 listes et 4 fiches
        assert pages_annonces(site_a) == 2
        assert pages_annonces(site_b) == 6
        assert (tmp_path / "sortie" / "a" / "passe-001" / "resume.json").is_file()
        assert (tmp_path / "sortie" / "b" / "passe-001" / "resume.json").is_file()
        assert not (tmp_path / "sortie" / "fusion").exists()  # une seule retenue : rien à recouper


def test_sans_source_qui_rend_des_donnees_le_code_est_1(tmp_path: Path, capsys) -> None:
    with (
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_a,
        SiteFactice(annonces=4, par_page=2, defi_apres=0) as site_b,
    ):
        multi = preparer(tmp_path, site_a, site_b)
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 1
        assert "aucune source n'a rendu de données" in sortie
        assert not (tmp_path / "sortie" / "fusion").exists()


# --- Deux sources ouvertes : recoupées, la divergence est dite, jamais une valeur inventée -----


def test_deux_sources_ouvertes_sont_recoupees_et_la_divergence_est_dite(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        site_b.modifier_fiche(1, 999_999)  # le prix de REF-001 diffère sur b
        multi = preparer(tmp_path, site_a, site_b)
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 0
        lignes = lignes_de_sortie(sortie)
        assert "a : code 0 (réussi)" in lignes and "b : code 0 (réussi)" in lignes
        assert "source(s) retenue(s) : a, b" in lignes
        fusion = tmp_path / "sortie" / "fusion"
        lignes_fusion = [
            json.loads(ligne)
            for ligne in (fusion / "fusion.jsonl").read_text(encoding="utf-8").splitlines()
            if ligne.strip()
        ]
        assert len(lignes_fusion) == 4
        ref1 = next(ligne for ligne in lignes_fusion if ligne["lien"] == "REF-001")
        assert ref1["_statuts"]["prix"] == "divergence"
        assert ref1["prix"] is None  # une divergence ne remplit jamais la valeur
        assert ref1["_statuts"]["titre"] == "accord"
        assert ref1["titre"] == "T3 lumineux, quartier 1"
        assert ref1["_sources"] == ["a", "b"]
        ref2 = next(ligne for ligne in lignes_fusion if ligne["lien"] == "REF-002")
        assert ref2["_statuts"]["prix"] == "accord" and ref2["prix"] == 100_000 + 7_500 * 2
        rapport = (fusion / "divergences.md").read_text(encoding="utf-8")
        assert "REF-001" in rapport and "**prix**" in rapport
        assert "a = 107500" in rapport and "b = 999999" in rapport  # les valeurs des deux sources, dites
        assert (
            "avec au moins une divergence" in rapport
        )  # les autres écarts (l'heure de lecture `_vu_le`) sont dits aussi
        assert "avec divergence(s)" in sortie


# --- Le budget de volume par hôte : la source à son seuil s'arrête, la suivante est essayée ----


def test_le_budget_arrete_la_source_a_son_seuil_et_la_suivante_est_essayee(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        # a : plafond 3 (marge 0,8 : 2 pages, puis son seuil) ; b : plafond 50
        multi = preparer(tmp_path, site_a, site_b, [source_a(plafond=3), source_b()])
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 0
        lignes = lignes_de_sortie(sortie)
        assert "a : code 1 (à son seuil, laissée (2 pages))" in lignes
        assert "b : code 0 (réussi)" in lignes
        assert "source(s) retenue(s) : b" in lignes
        assert pages_annonces(site_a) == 2  # la liste et la première fiche, puis la bascule
        assert pages_annonces(site_b) == 6
        assert not (tmp_path / "sortie" / "fusion").exists()


# --- Les refus d'une source : l'hôte, une source qui déclare elle-même `sources:` --------------


def test_un_hote_declare_hors_de_sa_recette_est_refuse_sans_aucune_page(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b, [source_a(hote="autre.localhost"), source_b()])
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 0
        assert "a : code 1 (hôte déclaré autre.localhost hors des hôtes de sa recette)" in lignes_de_sortie(sortie)
        assert pages_annonces(site_a) == 0
        assert "source(s) retenue(s) : b" in lignes_de_sortie(sortie)


def test_une_source_qui_declare_elle_meme_sources_est_refusee(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b)
        # b.yaml déclare elle-même `sources:` : aucune commande dans la commande
        (tmp_path / "b.yaml").write_text(
            texte_recette("b.localhost", site_b.port, "b", declaration([source_a(), source_b()])), encoding="utf-8"
        )
        code = lancer(multi, tmp_path / "sortie")
        sortie = capsys.readouterr().out
        assert code == 0
        assert "b : code 1 (sa recette déclare elle-même `sources:` : refusée)" in lignes_de_sortie(sortie)
        assert pages_annonces(site_b) == 0
        assert "source(s) retenue(s) : a" in lignes_de_sortie(sortie)


def test_identites_ne_va_pas_avec_une_recette_qui_declare_sources(tmp_path: Path, capsys) -> None:
    with SiteFactice(annonces=4, par_page=2) as site_a, SiteFactice(annonces=4, par_page=2) as site_b:
        multi = preparer(tmp_path, site_a, site_b)
        code = cli.main(["recolte", "lancer", str(multi), "--sortie", str(tmp_path / "sortie"), "--identites", "a,b"])
        capture = capsys.readouterr()
        sortie = capture.out + capture.err
        assert code == 2
        assert "--identites ne va pas avec une recette qui déclare `sources:`" in sortie
        assert pages_annonces(site_a) == 0 and pages_annonces(site_b) == 0


# --- Le plan de sources de la recette (`plan_des_sources`, `boucle`) ---------------------------


def test_le_plan_de_sources_de_la_recette_se_construit_depuis_la_declaration(tmp_path: Path) -> None:
    from wisp.recettes import lire_texte

    for nom in ("api", "html"):
        (tmp_path / f"{nom}.yaml").write_text("recette: 1\n", encoding="utf-8")
    texte = texte_recette(
        "127.0.0.1",
        8765,
        "multi",
        declaration(
            [
                {
                    "nom": "api",
                    "recette": "api.yaml",
                    "hote": "API.Exemple.test",
                    "protection": "legere",
                    "cout": 0.5,
                    "champs": ["titre", "prix"],
                    "plafond": 20,
                },
                {**source_b(), "recette": "html.yaml"},
            ]
        ),
    )
    chemin = tmp_path / "multi.yaml"
    chemin.write_text(texte, encoding="utf-8")
    plan = plan_des_sources(lire_texte(texte), chemin)
    api, html = plan.sources
    assert api.recette == tmp_path / "api.yaml"
    assert api.hote == "api.exemple.test"  # normalisé comme les hôtes d'une recette
    assert api.protection is Protection.LEGERE and api.cout == 0.5
    assert api.champs == frozenset({"titre", "prix"}) and api.plafond == 20
    assert html.protection is Protection.MODEREE
    assert plan.cle == "lien" and plan.champs == frozenset() and plan.fenetre_s == 3600.0 and plan.marge == 0.8
    # Le même fichier se lit comme un plan par `multisource.charger` (mêmes sources, mêmes hôtes)
    assert [(s.nom, s.hote) for s in charger(chemin).sources] == [("api", "api.exemple.test"), ("b", "b.localhost")]


def test_une_recette_de_source_introuvable_leve_plan_invalide(tmp_path: Path) -> None:
    from wisp.recettes import lire_texte

    texte = texte_recette("127.0.0.1", 8765, "multi", declaration([source_a(), source_b()]))
    chemin = tmp_path / "multi.yaml"
    chemin.write_text(texte, encoding="utf-8")
    try:
        plan_des_sources(lire_texte(texte), chemin)
    except PlanInvalide as erreur:
        assert "recette introuvable" in str(erreur)
    else:
        raise AssertionError("PlanInvalide attendu")


def test_budget_et_ordre_des_sources() -> None:
    plan = PlanSources(
        sources=(
            SourceDecl("fort", Path("f.yaml"), "fort.test", Protection.FORTERESSE, cout=1.0, plafond=5),
            SourceDecl("cher", Path("c.yaml"), "cher.test", Protection.OUVERTE, cout=5.0),
            SourceDecl("pas-cher", Path("p.yaml"), "pas.test", Protection.OUVERTE, cout=1.0, plafond=2),
        )
    )
    assert [c.nom for c in ordre_des_sources(plan)] == ["pas-cher", "cher", "fort"]
    budget = budget_des_sources(plan)
    assert budget.restant("pas.test") == 2 and budget.restant("fort.test") == 5
    assert budget.restant("cher.test") is None  # aucun plafond déclaré
    budget.enregistrer("pas.test")
    assert budget.restant("pas.test") == 1  # l'horloge murale : la mesure compte tout de suite


# --- `boucle.lancer_sources` seul : ordre, un seul budget, recoupement, aucune double pesée -----


def test_lancer_sources_avec_un_faux_lanceur_compte_le_budget_une_fois(tmp_path: Path) -> None:
    plan = PlanSources(
        sources=(
            SourceDecl("a", Path("a.yaml"), "a.test", Protection.OUVERTE, cout=1.0, plafond=10),
            SourceDecl("b", Path("b.yaml"), "b.test", Protection.OUVERTE, cout=2.0, plafond=10),
        )
    )
    budget = BudgetVolume({"a.test": 10, "b.test": 10}, 3600, 0.8)
    lignes_ecrites: list[str] = []

    def lancer(source: SourceDecl) -> ResultatSource:
        budget.enregistrer(source.hote, 3)  # le parcours compte ses pages une à une
        if source.nom == "a":
            return ResultatSource("a", 0, 0, [{"lien": "1", "prix": 10}, {"lien": "2", "prix": 20}], "")
        return ResultatSource("b", 0, 0, [{"lien": "1", "prix": 10}, {"lien": "2", "prix": 30}], "")

    code = lancer_sources(plan, lancer, tmp_path, budget=budget, ecrire=lignes_ecrites.append)
    assert code == 0
    assert lignes_ecrites[0] == "a : code 0 (réussi)" and lignes_ecrites[1] == "b : code 0 (réussi)"
    assert "Sources retenues : a, b" in lignes_ecrites
    assert budget.restant("a.test") == 7 and budget.restant("b.test") == 7  # 3 comptés, jamais 3 + 1
    lignes = (tmp_path / "fusion" / "fusion.jsonl").read_text(encoding="utf-8").splitlines()
    fusion = [json.loads(ligne) for ligne in lignes if ligne.strip()]
    assert fusion[1]["lien"] == "2" and fusion[1]["prix"] is None and fusion[1]["_statuts"]["prix"] == "divergence"
    assert "- `2` · **prix** : a = 20 · b = 30" in (tmp_path / "fusion" / "divergences.md").read_text(encoding="utf-8")


def test_lancer_sources_sans_source_retenue_rend_1_et_une_seule_retenue_rien_a_recouper(tmp_path: Path) -> None:
    plan = PlanSources(
        sources=(
            SourceDecl("a", Path("a.yaml"), "a.test", Protection.OUVERTE, cout=1.0),
            SourceDecl("b", Path("b.yaml"), "b.test", Protection.OUVERTE, cout=2.0),
        )
    )
    lignes: list[str] = []
    code = lancer_sources(
        plan, lambda source: ResultatSource(source.nom, 1, 1, None, "bloquée"), tmp_path, ecrire=lignes.append
    )
    assert code == 1 and "aucune source n'a rendu de données" in lignes
    assert not (tmp_path / "fusion").exists()

    lignes = []
    code = lancer_sources(
        plan,
        lambda source: (
            ResultatSource(source.nom, 0, 1, [{"lien": "1", "prix": 10}], "")
            if source.nom == "b"
            else ResultatSource(source.nom, 1, 1, None, "échec")
        ),
        tmp_path,
        ecrire=lignes.append,
    )
    assert code == 0 and "Une seule source retenue (b) : rien à recouper." in lignes
    assert not (tmp_path / "fusion").exists()
