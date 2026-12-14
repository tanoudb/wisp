"""Frontières d'import, par analyse statique des `import` de `src/wisp` (transitive à l'intérieur de `wisp`).

Les encodeurs et l'IA ne dépendent jamais du moteur ; les gardes ne dépendent ni des encodeurs ni de l'IA. Le paquet
racine `wisp/__init__.py` (qui expose le pilote du navigateur) n'est pas suivi : il est chargé par tout import de
`wisp.*` à l'exécution, quel que soit le module ; seules les dépendances écrites dans les modules comptent.
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

SOURCES = Path(__file__).resolve().parent.parent / "src" / "wisp"


def _modules() -> dict[str, Path]:
    modules = {}
    for chemin in SOURCES.rglob("*.py"):
        parties = list(chemin.relative_to(SOURCES.parent).with_suffix("").parts)
        if parties[-1] == "__init__":
            parties.pop()
        modules[".".join(parties)] = chemin
    return modules


MODULES = _modules()

# La commande est un paquet (`wisp/cli/`, un module par groupe) : chacun est un module du moteur.
MOTEUR = (
    "wisp.escalade",
    "wisp.parcours",
    "wisp.navigateur",
    "wisp.moteur",
    "wisp.rapide",
    "wisp.gestionnaire",
    *sorted(nom for nom in MODULES if nom == "wisp.cli" or nom.startswith("wisp.cli.")),
)


def _parents(nom: str) -> list[str]:
    """Les sous-paquets qu'un import charge aussi (`wisp.a.b` → `wisp.a`), sans le paquet racine `wisp`."""
    parties = nom.split(".")
    return [".".join(parties[:i]) for i in range(2, len(parties))]


@cache
def directs(nom: str) -> frozenset[str]:
    chemin = MODULES[nom]
    paquet = nom if chemin.name == "__init__.py" else nom.rpartition(".")[0]
    vus: set[str] = set()
    for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
        if isinstance(noeud, ast.Import):
            vus.update(a.name for a in noeud.names)
        elif isinstance(noeud, ast.ImportFrom):
            if noeud.level:
                base = paquet.split(".")
                base = base[: len(base) - (noeud.level - 1)]
                origine = ".".join(base + ([noeud.module] if noeud.module else []))
            else:
                origine = noeud.module or ""
            vus.add(origine)
            vus.update(f"{origine}.{a.name}" for a in noeud.names if f"{origine}.{a.name}" in MODULES)
    internes = {v for v in vus if v in MODULES and v != "wisp"}
    for v in list(internes):
        internes.update(p for p in _parents(v) if p in MODULES)
    internes.discard(nom)
    return frozenset(internes)


def transitifs(nom: str) -> set[str]:
    vus: set[str] = set()
    a_voir = [nom, *(p for p in _parents(nom) if p in MODULES)]
    while a_voir:
        courant = a_voir.pop()
        for suivant in directs(courant):
            if suivant not in vus:
                vus.add(suivant)
                a_voir.append(suivant)
    return vus


def _du_paquet(prefixe: str) -> list[str]:
    noms = sorted(n for n in MODULES if n == prefixe or n.startswith(prefixe + "."))
    assert noms, f"aucun module {prefixe}"
    return noms


def test_l_analyse_voit_les_imports_relatifs():
    assert "wisp.parcours" in transitifs("wisp.escalade")
    assert "wisp.memoire.schema" in directs("wisp.memoire.base")


def test_encodeurs_n_importent_pas_le_moteur():
    for nom in _du_paquet("wisp.encodeurs"):
        assert not transitifs(nom) & set(MOTEUR), (nom, sorted(transitifs(nom) & set(MOTEUR)))


def test_ia_n_importe_pas_le_moteur():
    for nom in _du_paquet("wisp.ia"):
        assert not transitifs(nom) & set(MOTEUR), (nom, sorted(transitifs(nom) & set(MOTEUR)))


def test_ni_l_exploration_ni_la_decision_n_importent_le_moteur_ni_les_gardes_les_lisent():
    for nom in ("wisp.ia.exploration", "wisp.ia.decision"):
        assert not transitifs(nom) & set(MOTEUR), (nom, sorted(transitifs(nom) & set(MOTEUR)))
    assert not {n for n in transitifs("wisp.gardes") if n.startswith("wisp.ia")}


def test_gardes_n_importent_ni_encodeurs_ni_ia():
    interdits = {n for n in MODULES if n.startswith(("wisp.encodeurs", "wisp.ia"))}
    assert not transitifs("wisp.gardes") & interdits, sorted(transitifs("wisp.gardes") & interdits)
