"""Moteur `navigateur` de la récolte : `DriverWisp` en identité native, derrière l'interface `Moteur` du parcours.

Ce que ce moteur est : le vrai Google Chrome, avec interface (`headless: false`, `channel: chrome`), sans aucun réglage
d'empreinte (`identite_native: true`), avec le comportement humain de WISP (souris, défilement, pauses après chaque
page). Mesuré le 12/11 (campagne 100) : 179 passages sur 180 sur notre Arena dans cette configuration ; en identité
réécrite, le moteur fuit. Aucune autre configuration n'est proposée ici.

Ce qui est contrôlé, ce qui ne l'est pas (à lire avant de viser un site) :
- Chaque page demandée par le parcours passe par `Driver.verifier` (périmètre du labo) ET par la liste `hotes` de la
  recette : aucune adresse hors de ces hôtes n'est jamais demandée comme PAGE.
- Une redirection, elle, est suivie par Chrome lui-même (pas saut par saut comme en HTTP). Garde : le cadre principal
  ne peut demander que les hôtes de la recette (`DriverWisp.hotes_navigation`), pour autant que `route` de Playwright
  intercepte ce saut (il n'intercepte pas toujours les redirections). Dans tous les cas l'adresse d'arrivée
  est contrôlée ensuite par la sentinelle (hôte et motif), et la passe s'arrête. Un premier saut vers un hôte étranger a
  donc pu partir si le périmètre est illimité (`WISP_HOTES_AUTORISES=*`) ; en périmètre strict, le verrou réseau le
  coupe.
- Les sous-ressources (images, feuilles de style, scripts, polices, CDN, mesures, widgets) sont chargées par Chrome
  comme pour n'importe quelle page : la règle « hôte de la recette » ne les couvre pas, et le périmètre non plus
  s'il est illimité (défaut de la phase interne). Les bloquer changerait la page et l'empreinte (document § 3).
- `resoudre_defis` est une option, vraie par défaut et sur toute cible (recette `resoudre_defis`, ligne de commande
  `--defis`) : le moteur clique la case du défi (Turnstile) si elle se présente, comme le font les outils du marché,
  sans solveur tiers ni jeton fabriqué ; la vérification dépend du navigateur. Fausse : aucun clic, jamais ; un défi
  met alors la récolte en pause pour une personne (fenêtre visible et `intervention_humaine`) ou l'arrête avec une
  alerte (`reglage_defis.py`, `Parcours._defi_non_resolu`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from typing import Any, cast
from urllib.parse import urlsplit

from . import pages_gardees
from .api_json import Releve, decrire, meme_site
from .chargement import charger_la_suite
from .hotes import correspond
from .moteur import DriverWisp
from .parcours import MoteurDriver, RefusParcours, Reponse, type_de_page
from .perimetre import verifier_url
from .recettes import Chargement, Recette, _est_local
from .reglages import Reglages

NOM = "navigateur"
ATTENTE_ELEMENT_S = 8.0  # `attendre` d'un type de page : le sélecteur est attendu au plus 8 s, jamais bloquant
CHARGE_DE_LUI_MEME = (
    "sous-ressources de n'importe quel hôte (images, scripts, polices, CDN, widgets) : chargées par Chrome, "
    "hors de la règle « hôte de la recette » ; redirections : suivies par Chrome, garde du cadre principal "
    "sur les hôtes de la recette, adresse d'arrivée contrôlée par la sentinelle"
)


def options_navigateur(recette: Recette, identite: str | None = None, *, resoudre_defis: bool = True) -> dict[str, Any]:
    """Les options du moteur : identité native, comportement humain gardé, TLS selon que le site est local.
    `identite` : le nom d'une identité persistante : le même profil Chrome, donc le même visiteur, d'une passe à
    l'autre. `resoudre_defis` : l'option des défis (vraie par défaut) ; fausse, le pilote ne clique jamais sur un défi.
    Les moteurs `navigateur` et `auto` la reçoivent de la même façon."""
    local = all(_est_local(h) for h in recette.hotes)
    options = {
        "headless": False,
        "channel": "chrome",
        "identite_native": True,
        "interaction_post_page": True,
        "verifier_tls": not local,  # un site qui n'est pas à nous : le certificat est vérifié
        "resoudre_defis": resoudre_defis,
    }
    if identite is not None:
        options["identite"] = identite
    if os.environ.get("WISP_LECTURE_HUMAINE") == "1":  # option `--lecture-humaine` : séjour humain dans chaque page
        options["lecture_humaine"] = True
    return options


class DriverRejeu:
    """Le pilote du rejeu hors ligne (`pages_gardees`) : aucun Chrome. `navigate` rend le HTML **rendu** que Chrome
    avait lu et que `--garder-pages` a gardé ; une adresse absente est refusée (`PageAbsente`). Il ne joue aucun
    geste (pas de défilement ni de clic : le HTML gardé est déjà celui d'après). Il rend, une seule fois, les appels
    d'API que Chrome avait observés (`Rejeu.appels_observes`) : le profil recommande alors l'API comme en ligne."""

    executes_javascript = False
    name = "rejeu"

    def __init__(self, hotes_autorises: tuple[str, ...], options: dict[str, Any]) -> None:
        self.hotes_autorises = tuple(hotes_autorises)
        self.options = dict(options)
        self.hotes_navigation: tuple[str, ...] = ()
        self.location: str | None = None
        self._page: Any = None
        self._releve_rendu = False

    def configuration(self) -> dict[str, Any]:
        """Ce qui a lu la page : aucun navigateur, le HTML rendu gardé (`rejeu`) et les options reçues."""
        return {"rejeu": True, "options": dict(self.options)}

    def versions(self) -> dict[str, str]:
        """Aucun navigateur n'a été lancé : aucune version à dire."""
        return {}

    def open(self) -> None: ...
    def close(self) -> None: ...
    def start_session(self) -> None: ...
    def close_session(self) -> None: ...

    def verifier(self, url: str) -> None:
        verifier_url(url, self.hotes_autorises)

    def navigate(self, url: str) -> Any:
        from .base import ResultatNavigation

        rejeu = pages_gardees.rejeu()
        if rejeu is None:
            raise pages_gardees.PageAbsente("rejeu hors ligne : aucun dossier de pages gardées actif")
        self._page = rejeu.trouver(url, moteur=pages_gardees.CHROME)
        self.location = self._page.location
        return ResultatNavigation(self._page.statut, url, 0.0)

    def etat_page(self) -> tuple[int | None, str, dict[str, str]]:
        page = self._page
        return page.statut, page.adresse, ({"content-type": page.type_contenu} if page.type_contenu else {})

    def dom(self) -> str:
        return self._page.corps.decode("utf-8", errors="replace")

    content = dom

    def compter(self, _selecteur: str) -> int:
        return 0

    def releve_json(self, hote: str) -> Releve:
        rejeu = pages_gardees.rejeu()
        if rejeu is None or self._releve_rendu:
            return Releve()
        self._releve_rendu = True
        decrites = []
        for appel in rejeu.appels_observes():
            hote_appel = (urlsplit(appel.adresse).hostname or "").lower()
            sous_domaine = hote_appel != hote.lower()
            if sous_domaine and not (meme_site(hote, hote_appel) and correspond(hote_appel, self.hotes_navigation)):
                continue  # l'appel d'un autre site : compté en ligne, jamais décrit
            decrites.append(
                replace(
                    decrire(appel.adresse, "GET", appel.statut, appel.type_contenu, appel.corps),
                    sous_domaine=sous_domaine,
                )
            )
        return Releve(tuple(decrites))

    def cliquer_une_fois(self, _selecteur: str) -> None:
        raise ValueError("rejeu hors ligne : aucun clic n'est joué")


class MoteurNavigateur(MoteurDriver):
    def __init__(
        self,
        driver: DriverWisp,
        hotes_recette: tuple[str, ...],
        *,
        empecher_veille: bool = True,
        recette: Recette | None = None,
    ) -> None:
        super().__init__(driver, NOM)
        self.recette = recette  # ses `chargement` (défilement, bouton « voir plus ») sont joués après chaque navigation
        self.chargements: list[dict[str, Any]] = []  # ce que chacun a fait, pour le compte rendu
        self.attentes: list[dict[str, Any]] = []  # le `attendre` du type de page : présent ou non, secondes
        self._chargement_demande: Chargement | None = None  # celui d'un essai de la fabrique (`lire_charge`)
        self._attente_demandee: str | None = None  # le `attendre` de l'essai de la fabrique (`lire_charge`)
        self.hotes_recette = tuple(hotes_recette)
        self._empecher_veille = empecher_veille
        self._veille: subprocess.Popen[bytes] | None = None
        driver.hotes_navigation = tuple(h.lower() for h in hotes_recette)

    @property
    def _pilote(self) -> DriverWisp:
        """Le pilote du navigateur : `DriverWisp` (Chrome), ou le `DriverRejeu` du rejeu hors ligne, qui a la même
        surface (`compter`, `releve_json`, `cliquer_une_fois`, `navigate`, `dom`…)."""
        return cast("DriverWisp", self.driver)

    @classmethod
    def depuis(
        cls,
        recette: Recette,
        reglages: Reglages,
        *,
        empecher_veille: bool = True,
        identite: str | None = None,
        resoudre_defis: bool | None = None,
    ) -> MoteurNavigateur:
        """Construit le moteur (aucun navigateur lancé) avec le périmètre `WISP_HOTES_AUTORISES`. `resoudre_defis` :
        l'option des défis ; sans valeur, celle de la recette (vraie par défaut)."""
        if resoudre_defis is None:
            resoudre_defis = recette.resoudre_defis
        options = options_navigateur(recette, identite, resoudre_defis=resoudre_defis)
        if pages_gardees.rejeu() is not None:  # rejeu hors ligne : aucun Chrome, le HTML rendu gardé tient lieu de page
            # Le rejeu hors ligne n'a pas de Chrome : `DriverRejeu` a la même surface (`navigate`, `compter`,
            # `releve_json`, `cliquer_une_fois`…).
            rejeu = cast("DriverWisp", DriverRejeu(reglages.hotes_autorises, options))
            return cls(rejeu, tuple(recette.hotes), empecher_veille=False, recette=recette)
        pilote = DriverWisp(reglages.hotes_autorises, options)
        return cls(pilote, tuple(recette.hotes), empecher_veille=empecher_veille, recette=recette)

    @property
    def fenetre_visible(self) -> bool:
        """Une personne peut-elle voir la page et agir dessus ? Vrai si le navigateur a une fenêtre (pas `headless`)."""
        return not self.driver.options.get("headless", True)

    def recevoir_cookies(self, cookies: list[dict[str, Any]]) -> None:
        """Les cookies du cran HTTP qui a précédé (moteur `auto`) : le navigateur arrive avec, même visiteur."""
        ajouter = getattr(self.driver, "ajouter_cookies", None)
        if ajouter is not None:
            ajouter(cookies)

    def indisponible(self) -> str | None:
        """Pourquoi ce cran ne s'ouvrirait pas (None : il s'ouvre) ; sans effet : exclut le cran avant le tirage."""
        return DriverWisp.manque() or None

    def ouvrir(self) -> None:
        manque = None if isinstance(self.driver, DriverRejeu) else DriverWisp.manque()
        if manque:
            raise RefusParcours(f"moteur navigateur indisponible : {manque}")
        self._garder_le_mac_eveille()
        try:
            super().ouvrir()
        except BaseException:
            self._laisser_dormir()
            raise

    def fermer(self) -> None:
        try:
            super().fermer()
        finally:
            self._laisser_dormir()

    def _garder_le_mac_eveille(self) -> None:
        """Le Mac s'endort après 1 minute sans activité : `caffeinate` le tient éveillé tant que cette passe vit
        (il s'arrête seul avec le processus : `-w`). S'il manque, on continue (le document § 6 demande de le dire).
        Sous Linux (serveur, conteneur) la question ne se pose pas : rien n'est lancé ni dit."""
        if not self._empecher_veille or sys.platform != "darwin":
            return
        if shutil.which("caffeinate") is None:
            print("ATTENTION : `caffeinate` introuvable, le Mac peut s'endormir pendant la passe.", flush=True)
            return
        self._veille = subprocess.Popen(  # noqa: S603 — commande fixe, aucun texte du site
            ["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def _laisser_dormir(self) -> None:
        if self._veille is not None:
            self._veille.terminate()
            self._veille = None

    def lire_charge(self, adresse: str, chargement: dict[str, Any]) -> Reponse:
        """La page rendue après le chargement demandé (`{defiler: true}` ou `{cliquer: "…"}`, avec `element` et
        `lots_max`) : l'essai de la fabrique prouve ainsi qu'un défilement ou un bouton apporte des éléments, avant
        d'écrire la recette. `{attendre: "sélecteur"}` : l'essai de `attendre` — la page est relue sans geste de
        visiteur (lecture rapide, comme la récolte sur un hôte local), le navigateur attend le sélecteur au plus
        `ATTENTE_ELEMENT_S` s'il n'est pas là (`attentes`), puis la page est lue."""
        if "attendre" in chargement:
            self._attente_demandee = str(chargement["attendre"])
            pilote: Any = self.driver
            sans_geste = getattr(pilote, "lecture_sans_geste", False)
            try:
                pilote.lecture_sans_geste = True  # une lecture rapide : l'attente de l'essai est ce qui fait venir
                return self.lire(adresse)
            finally:
                pilote.lecture_sans_geste = sans_geste
                self._attente_demandee = None
        self._chargement_demande = Chargement(**chargement)
        try:
            return self.lire(adresse)
        finally:
            self._chargement_demande = None

    def _apres_navigation(self, adresse: str, navigation: Any) -> None:
        """Ce que le moteur fait de la page chargée avant de la lire : le `attendre` du type de page (le sélecteur est
        attendu dans la page rendue, au plus `ATTENTE_ELEMENT_S`), puis `chargement` (défilement ou clic) : la liste se
        complète avant d'être lue. Jamais sur une page refusée (statut hors 2xx) ; le `chargement` jamais sans aucun
        élément (page vide, défi) : rien n'est alors défilé ni cliqué."""
        if not (navigation.status and 200 <= navigation.status < 300):
            return
        nom, regle = "essai", self._chargement_demande
        element = regle.element if regle is not None else None
        page = None
        if regle is None and self.recette is not None:
            try:
                nom = type_de_page(self.recette, adresse)
            except RefusParcours:
                pass  # adresse d'aucun type de page : seul l'essai de `attendre` (s'il est demandé) l'attend
            else:
                page = self.recette.pages[nom]
                regle = page.chargement
                element = (regle.element or page.requis) if regle is not None else None
        attendre = page.attendre if page is not None else None
        if attendre is None:
            attendre = self._attente_demandee
        if attendre and not isinstance(self.driver, DriverRejeu):
            self._attendre_le_selecteur(adresse, nom, attendre)
        if regle is None or element is None:
            return
        if self._pilote.compter(element) == 0:
            return
        bilan = charger_la_suite(self._pilote, regle, element)
        self.chargements.append(
            {
                "adresse": adresse,
                "type": nom,
                "lots": bilan.lots,
                "avant": bilan.avant,
                "elements": bilan.elements,
                "arret": bilan.raison,
                "secondes": round(bilan.secondes, 1),
            }
        )

    def _attendre_le_selecteur(self, adresse: str, nom: str, selecteur: str) -> None:
        """Le `attendre` du type de page : si la page rendue ne porte pas encore l'élément (`compter` 0), le navigateur
        l'attend au plus `ATTENTE_ELEMENT_S` secondes (`wait_for_element`) avant la lecture. Un sélecteur déjà là
        n'attend pas et n'écrit rien. S'il n'apparaît pas, la page est lue quand même et l'attente le dit
        (`present: false`) : aucune valeur n'est devinée. Rien en rejeu hors ligne (le HTML gardé est celui d'alors)."""
        if self._pilote.compter(selecteur) > 0:
            return
        debut = time.monotonic()
        texte = self._pilote.wait_for_element(selecteur, timeout_ms=int(ATTENTE_ELEMENT_S * 1000))
        self.attentes.append(
            {
                "adresse": adresse,
                "type": nom,
                "selecteur": selecteur,
                "present": texte is not None,
                "secondes": round(time.monotonic() - debut, 1),
            }
        )

    # ── Pour le profil d'un site (`profil.Observateur`) ────────────────
    def releve_json(self, hote: str) -> Releve:
        """Les réponses JSON que la page a reçues depuis le dernier relevé (voir `DriverWisp.releve_json`)."""
        return self._pilote.releve_json(hote)

    def cliquer_une_fois(self, selecteur: str) -> None:
        """UN clic sur un élément de la page elle-même (voir `DriverWisp.cliquer_une_fois`) ; `ValueError` si refusé."""
        self._pilote.cliquer_une_fois(selecteur)

    def description(self) -> dict[str, Any]:
        description = super().description()
        description.update(
            {
                "options": dict(self.driver.options),
                "perimetre": list(self.driver.hotes_autorises),
                "hotes_recette": list(self.hotes_recette),
                "charge_de_lui_meme": CHARGE_DE_LUI_MEME,
                "chargements": list(self.chargements),
                "attentes": list(self.attentes),
            }
        )
        return description
