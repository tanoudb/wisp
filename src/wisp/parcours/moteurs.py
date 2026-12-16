"""`MoteurDriver` : un `engines.base.Driver` (Chrome compris) vu comme un `Moteur` du parcours, périmètre
vérifié avant chaque requête.
"""

from __future__ import annotations

from typing import Any

from .. import pages_gardees
from ..base import Driver
from ._base import Reponse


class MoteurDriver:
    """Un `engines.base.Driver` vu comme un `Moteur`. `verifier` (périmètre) est appelé avant chaque requête."""

    def __init__(self, driver: Driver, nom: str) -> None:
        self.driver = driver
        self.nom = nom
        self._session = False

    def ouvrir(self) -> None:
        self.driver.open()
        self.driver.start_session()  # une seule session : les cookies passent d'une page à l'autre
        self._session = True

    def fermer(self) -> None:
        try:
            if self._session:
                self.driver.close_session()
        finally:
            self._session = False
            self.driver.close()

    def fermer_visite(self) -> None:
        """Ferme la session (onglets, contexte) sans fermer le navigateur : Chrome chaud (plafond 3), la fenêtre
        reste ouverte pour la passe suivante de la même commande. Le navigateur se ferme par `fermer()`."""
        if self._session:
            self.driver.close_session()
            self._session = False

    def lire(self, adresse: str) -> Reponse:
        self.driver.verifier(adresse)
        navigation = self.driver.navigate(adresse)
        self._apres_navigation(adresse, navigation)
        etat_page = getattr(self.driver, "etat_page", None)
        entetes = dict(etat_page()[2]) if etat_page is not None else {}
        html = self._corps_de_page(entetes)
        # Après la lecture du DOM : l'API synchrone de Playwright ne livre ses événements que pendant un appel.
        relever = getattr(self.driver, "ressources_de_la_page", None)
        demandees, refusees = relever() if relever is not None else (0, 0)
        # Le HTML rendu par Chrome est gardé tel que lu (`--garder-pages`) : c'est lui que l'extraction a vu.
        pages_gardees.noter(
            adresse,
            moteur=pages_gardees.CHROME,
            statut=navigation.status,
            type_contenu=entetes.get("content-type", "text/html"),
            corps=html,
            location=getattr(self.driver, "location", None),
        )
        return Reponse(
            navigation.status,
            navigation.url,
            html,
            navigation.duration_ms,
            getattr(self.driver, "location", None),
            entetes,
            ressources_demandees=demandees,
            ressources_refusees=refusees,
            etapes_ms=dict(getattr(navigation, "etapes_ms", {}) or {}),
        )

    def _apres_navigation(self, adresse: str, navigation: Any) -> None:
        """Crochet : ce que le moteur fait de la page chargée avant de la lire (rien ici ; le moteur `navigateur` y joue
        le `chargement` de la recette)."""

    def _corps_de_page(self, entetes: dict[str, str]) -> str:
        """Le texte de la page : son DOM rendu, sauf pour une réponse JSON, que le navigateur enveloppe dans du HTML
        (`<pre>`) et échappe : le corps brut de la réponse de navigation est alors rendu (`Driver.content`)."""
        if "json" in entetes.get("content-type", "").lower():
            return self.driver.content()
        return self.driver.dom()

    def relire(self) -> Reponse | None:
        etat_page = getattr(self.driver, "etat_page", None)
        if etat_page is None or not self.driver.executes_javascript:
            return None
        statut, adresse, entetes = etat_page()
        return Reponse(statut, adresse, self._corps_de_page(dict(entetes)), 0.0, None, dict(entetes))

    def regler_lecture(self, legere: bool) -> None:
        """Dit au pilote comment lire la prochaine page : vite (interaction légère) ou en entier. Sans effet pour un
        pilote qui n'a pas ce réglage (`lecture_legere`)."""
        if hasattr(self.driver, "lecture_legere"):
            pilote: Any = self.driver  # le réglage est propre au pilote (`moteur.DriverWisp`)
            pilote.lecture_legere = legere

    def regler_sans_geste(self, sans: bool) -> None:
        """Dit au pilote de ne jouer aucun geste de visiteur (souris, défilement, pauses) pour la page qu'il lit :
        la lecture d'un profil sur un site sans protection. Sans effet pour un pilote qui n'a pas ce réglage."""
        if hasattr(self.driver, "lecture_sans_geste"):
            pilote: Any = self.driver
            pilote.lecture_sans_geste = sans

    def lire_fiche(self, adresse: str, *, legere: bool = True) -> Reponse:
        """Lit une page avec le même pilote (mêmes cookies, même contexte) : la fiche d'une liste lue derrière un
        défi. Un défi sur la fiche se passe comme sur la liste (le passage existant du pilote). L'interaction est la
        légère par défaut (celle d'une page parcourue vite, 2,8 s au lieu de 7,2 s) ; `legere=False` : l'interaction
        complète, quand le plan de lecture des fiches (`pages_lues`) le veut. Six fiches tiennent dans l'essai."""
        ancienne = getattr(self.driver, "lecture_legere", None)
        self.regler_lecture(legere)
        try:
            return self.lire(adresse)
        finally:
            if ancienne is not None:
                self.regler_lecture(ancienne)

    def refus_ressources(self) -> list[tuple]:
        """Les 403 reçus pour des ressources de la page depuis le dernier appel (rien si le pilote ne les relève) :
        (adresse, statut, nature du défi ou None) pour le moteur `wisp`."""
        relever = getattr(self.driver, "refus_ressources", None)
        return list(relever()) if relever is not None else []

    @property
    def reessaie_les_limites(self) -> bool:
        """Le pilote retente-t-il lui-même un 429 ou 503 (`nb_essais` > 1) ? Alors le parcours ne le refait pas."""
        return getattr(self.driver, "_nb_essais", 1) > 1

    @property
    def fenetre_visible(self) -> bool:
        """Une personne peut-elle voir la page et agir dessus ? Faux pour un client HTTP ou sans fenêtre."""
        return False

    @property
    def identite(self):
        """L'identité persistante du pilote (moteur `wisp` en mode `identite`), ou None."""
        return getattr(self.driver, "identite_courante", None)

    def description(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "pilote": self.driver.name,
            "configuration": self.driver.configuration(),
            "versions": self.driver.versions(),
        }
