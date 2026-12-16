"""Analyseur HTML fetcher-agnostique (façon Scrapling), avec extraction adaptative SANS navigateur.

Se tient sur `parsel` (le sélecteur de Scrapy, basé sur lxml) pour le css/xpath ergonomique, et
ajoute notre différenciateur : relocaliser un élément par ressemblance quand le sélecteur a cassé,
calculé en Python pur sur le HTML parsé — donc utilisable par n'importe quel moteur (y compris le
HTTP brut, ultra-rapide), pas seulement le navigateur.
"""

from __future__ import annotations

import re
from typing import Any

from parsel import Selector

from . import extraction

_RE_ATTRIBUT = re.compile(r"\[[^\]]+\]")


def _attributs_du_selecteur(selecteur: str) -> str:
    """Les conditions d'attribut d'un sélecteur (`[data-testid^="product-item-id-"]`), jointes : elles disent la
    section de la page que les blocs désignent (elles sont plus précises que la classe, partagée avec une autre
    section — le carrousel « closet » de Vinted, mesuré le 16/12/2026)."""
    return "".join(_RE_ATTRIBUT.findall(selecteur))


def _porte_les_attributs(element: Any, tag: str, attributs: str) -> bool:
    """Vrai si `element` porte les attributs du sélecteur (la balise et les attributs, pas la classe : les sœurs
    de même forme sans la classe restent prises par `similaires`)."""
    return any(s.root is element for s in Selector(root=element).css(tag + attributs))


def _texte_de(element: Any) -> str:
    """Texte d'un élément lxml, selon la règle d'`Element.texte` : chaque morceau nettoyé, joints par une espace."""
    return " ".join(t.strip() for t in element.xpath("descendant-or-self::text()") if t.strip())


def _features(element: Any) -> dict[str, Any]:
    """Caractéristiques d'un élément lxml, même format que la capture JS du navigateur.

    Le texte n'est coupé à 200 caractères que pour la comparaison de ressemblance ; le texte rendu à
    l'appelant par `extraire_adaptatif` est celui de l'élément entier.
    """
    classes = (element.get("class") or "").split()
    texte = _texte_de(element)
    profondeur = sum(1 for _ in element.iterancestors())
    tag = element.tag if isinstance(element.tag, str) else ""
    return {
        "tag": tag,
        "classes": classes,
        "id": element.get("id") or "",
        "texte": texte[:200],
        "profondeur": profondeur,
    }


class Element:
    """Vue légère sur un élément : lire son texte, ses attributs, naviguer dans le DOM."""

    def __init__(self, selecteur: Selector) -> None:
        self._sel = selecteur

    # ── Contenu ────────────────────────────────────────────────────────
    @property
    def texte(self) -> str:
        return " ".join(t.strip() for t in self._sel.css("::text").getall() if t.strip())

    @property
    def tag(self) -> str:
        root = self._sel.root
        return root.tag if isinstance(root.tag, str) else ""

    def attribut(self, nom: str) -> str | None:
        return self._sel.attrib.get(nom)

    @property
    def attributs(self) -> dict[str, str]:
        return dict(self._sel.root.attrib)

    # ── Sélection descendante ──────────────────────────────────────────
    def css(self, selecteur: str) -> list[str]:
        return [t.strip() for t in self._sel.css(f"{selecteur} ::text").getall() if t.strip()]

    def css_un(self, selecteur: str) -> str | None:
        valeurs = self.css(selecteur)
        return valeurs[0] if valeurs else None

    def elements(self, selecteur: str) -> list[Element]:
        """Sous-éléments correspondant au sélecteur CSS, en tant qu'`Element`."""
        return [Element(s) for s in self._sel.css(selecteur)]

    # ── Navigation DOM ─────────────────────────────────────────────────
    @property
    def parent(self) -> Element | None:
        root = self._sel.root
        p = root.getparent()
        if p is None:
            return None
        return Element(Selector(root=p))

    @property
    def enfants(self) -> list[Element]:
        return [Element(Selector(root=e)) for e in self._sel.root if isinstance(e.tag, str)]

    @property
    def freres(self) -> list[Element]:
        """Frères du même parent (même tag seulement), sans soi-même."""
        root = self._sel.root
        p = root.getparent()
        if p is None:
            return []
        return [Element(Selector(root=e)) for e in p if isinstance(e.tag, str) and e is not root]


class Analyseur:
    """Enveloppe un document HTML : sélection css/xpath ergonomique + extraction adaptative."""

    def __init__(self, html: str, url: str = "", signatures: extraction.Signatures | None = None) -> None:
        self._sel = Selector(text=html or "")
        self._url = url
        self._signatures = signatures
        # Meilleur score de la dernière relocalisation tentée et ratée (sous le seuil) ; `None` : pas ratée.
        self.score_relocalisation_rate: float | None = None

    # ── Sélection ergonomique ───────────────────────────────────────────
    def css(self, selecteur: str) -> list[str]:
        """textContent des éléments correspondant au sélecteur CSS."""
        return [t.strip() for t in self._sel.css(f"{selecteur} ::text").getall() if t.strip()]

    def css_un(self, selecteur: str) -> str | None:
        valeurs = self.css(selecteur)
        return valeurs[0] if valeurs else None

    def xpath(self, chemin: str) -> list[str]:
        return [t.strip() for t in self._sel.xpath(chemin).getall() if isinstance(t, str) and t.strip()]

    def attribut(self, selecteur: str, nom: str) -> str | None:
        el = self._sel.css(selecteur)
        return el[0].attrib.get(nom) if el else None

    def tout_le_texte(self) -> str:
        return " ".join(t.strip() for t in self._sel.css("::text").getall() if t.strip())

    def elements(self, selecteur: str) -> list[Element]:
        """Éléments correspondant au sélecteur CSS, en tant qu'`Element` (navigation DOM, attributs)."""
        return [Element(s) for s in self._sel.css(selecteur)]

    # ── Auto-match de liste (façon Scrapling) ───────────────────────────
    def similaires(self, selecteur: str, seuil: float = 0.5) -> list[Element]:
        """À partir d'UN exemple, retrouve tous les éléments qui lui ressemblent.

        Utile pour les listes : on pointe une carte produit, un `<li>`, une ligne de tableau, et on
        récupère toutes les sœurs de même structure — même quand elles n'ont pas de classe commune
        exploitable par un sélecteur. Rend des `Element` dans l'ordre du document (l'exemple inclus).
        Les attributs du sélecteur (`[data-testid^="product-item-id-"]`) sont une condition : seul un
        candidat qui les porte est retenu — la classe, elle, reste souple (une autre section de la page
        porte parfois la même classe, comme le carrousel « closet » de Vinted).
        """
        exemples = self._sel.css(selecteur)
        if not exemples:
            return []
        modele = _features(exemples[0].root)
        attributs = _attributs_du_selecteur(selecteur)
        retenus: list[Element] = []
        for cand in self._sel.css(modele["tag"]):
            if attributs and not _porte_les_attributs(cand.root, modele["tag"], attributs):
                continue
            if extraction.score(modele, _features(cand.root)) >= seuil:
                retenus.append(Element(cand))
        return retenus

    # ── Extraction adaptative (relocalisation sans navigateur) ───────────
    def extraire_adaptatif(self, selecteur: str, cle: str) -> str | None:
        """Texte de l'élément ciblé ; si le sélecteur a cassé, relocalise par ressemblance.

        Mémorise une signature à chaque extraction réussie (si un store est fourni), et s'en sert
        pour retrouver l'élément quand le site a changé. Fonctionne sur le HTML parsé, sans navigateur.
        Une relocalisation tentée et ratée rend `None` et laisse son meilleur score dans `score_relocalisation_rate`.
        """
        self.score_relocalisation_rate = None
        domaine = extraction.domaine_de(self._url)
        trouves = self._sel.css(selecteur)
        if trouves:
            noeud = trouves[0].root
            if self._signatures is not None:
                self._signatures.enregistrer(domaine, cle, _features(noeud))
            return _texte_de(noeud)
        if self._signatures is None:
            return None
        sig = self._signatures.charger(domaine, cle)
        if not sig:
            return None
        noeuds = [s.root for s in self._sel.css(sig["tag"])]
        candidats = [_features(n) for n in noeuds]
        meilleur, score = extraction.meilleur_candidat(sig, candidats)
        if meilleur and score >= extraction.SEUIL_RELOCALISATION:
            return _texte_de(next(n for n, c in zip(noeuds, candidats, strict=True) if c is meilleur))
        self.score_relocalisation_rate = score
        return None
