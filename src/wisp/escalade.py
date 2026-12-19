"""Escalade automatique : le moteur `auto` enchaîne les crans `rapide` (HTTP) → `stealthplex` (HTTP de repli, s'il est
installé) → `navigateur` → `navigateur-identite`.

Chaque page est lue au cran atteint, jugée par `blocage.juger`, et le cran monte d'un cran quand le verdict est
`bloque`, `defi` ou `vide` (jamais sur `limite` : un moteur plus lourd ne change pas le débit que le site tolère,
c'est `rythme.DebitHote` qui répond). La page refusée est alors relue, à la même adresse, au cran suivant. Le cran
atteint est gardé pour les pages suivantes de la passe (monter coûte un navigateur ; redescendre rejouerait le refus
à chaque page).

Les défis suivent l'option `resoudre_defis` (vraie par défaut, `reglage_defis.py`) : les crans navigateur la
reçoivent telle quelle, comme le moteur `navigateur`. Vraie, ils cliquent la case du défi (Turnstile) ; fausse, ils ne
cliquent jamais. Un `defi` (ou un `bloque`) au dernier cran n'est pas escaladé : `parcours.py` l'arrête proprement
avec une alerte (« défi non résolu (option désactivée) » quand l'option est fausse). Si la recette déclare une
`porte_entree` (un défi qui se valide seul, attendu sans action), un `defi` rendu par un cran navigateur n'est pas
escaladé non plus : c'est la porte qui l'attend. Il en va de même quand une personne doit prendre le défi
(`attend_l_humain` : option fausse et `intervention_humaine`) : le cran navigateur, dont la fenêtre est visible, reste
en place et le parcours met la récolte en pause.

Un refus explicite d'accès (401, 451, 403 au motif `bannissement` : `gardes.refus_explicite`) ne fait jamais monter,
même quand les règles de mémoire ont conseillé le cran : le parcours arrête l'hôte.

Le compte rendu (`bilan_escalade`, écrit dans `resume.json` sous `escalade`) nomme le cran atteint, les montées
(adresse, cran quitté et gagné, verdict, motif, fournisseur) et le nombre de pages lues à chaque cran. Provenance du
mécanisme : `PROVENANCE.md`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .blocage import Verdict, blocs_absents, juger
from .entetes_locaux import entetes_du_chrome_local
from .gardes import cran_permis, refus_explicite
from .ia.contexte import champs_faits
from .ia.decision import Decideur, Decision, decision_deterministe
from .identite import IdentiteRefusee
from .memoire.producteur import Producteur
from .moteur_stealthplex import MoteurStealthplex
from .navigateur import MoteurNavigateur
from .parcours import Moteur, RefusParcours, Reponse, type_de_page
from .perimetre import DestinationRefusee
from .rapide import MoteurRapide
from .recettes import Recette, contenu_json
from .reglage_defis import ReglageDefis, defis_effectifs
from .reglages import Reglages
from .profils import cookies_waf
from .profils.sante import RegistreSante
from .profils_tls import profil_pour_hote
from .rythme import DebitHote, Penalite

CRAN_RAPIDE = "rapide"
CRAN_STEALTHPLEX = "stealthplex"
CRAN_NAVIGATEUR = "navigateur"
CRAN_IDENTITE = "navigateur-identite"

Usine = tuple[str, Callable[[], Moteur]]
_log = logging.getLogger(__name__)

# Les cookies de clearance d'un WAF (posés quand un défi ou un refus a été servi) : jamais repris par un autre cran.
# Les transmettre au navigateur le ferait démarrer déjà marqué « challengé » (ligne dure : pas de reprise d'un jeton).
_NOMS_CLEARANCE = frozenset({
    "cf_clearance", "datadome", "_abck", "bm_sz", "ak_bmsc", "aws-waf-token",
    "_imp_apg_r_", "rbzid",
})


def _est_cookie_de_clearance(nom: str) -> bool:
    """Vrai pour un cookie de clearance/anti-bot (Cloudflare, DataDome, Akamai, PerimeterX, Imperva, AWS WAF)."""
    n = nom.lower()
    return n in _NOMS_CLEARANCE or n.startswith(("_px", "incap_ses_", "visid_incap_", "__cf", "_kpsdk"))


class MoteurAuto:
    """Un `Moteur` du parcours fait de plusieurs crans, du plus léger au plus lourd (voir le module)."""

    nom = "auto"
    reessaie_les_limites = False  # c'est le parcours qui possède la reprise sur 429 (voir `Parcours._lire_une`)
    accepte_conditionnel = True  # transmis au cran `rapide` seulement
    accepte_post = True  # une API en POST JSON déclarée par la recette : lue par le cran `rapide` seul, sans montée
    accepte_entetes = True  # les en-têtes de recette d'un type de page : envoyés par le cran `rapide` seulement

    def __init__(
        self,
        crans: Sequence[Usine],
        *,
        attendu_de: Callable[[str], list[str] | None] | None = None,
        json_de: Callable[[str], Callable[[str], bool] | None] | None = None,
        blocs_de: Callable[[str], tuple[str, str] | None] | None = None,
        type_de: Callable[[str], str | None] | None = None,
        niveau_par_type: bool = True,
        porte_declaree: bool = False,
        attend_l_humain: bool = False,
        identite: str | None = None,
        parametres_ignores: Sequence[str] = (),
        nom_profil: str | None = None,
        sante: RegistreSante | None = None,
    ) -> None:
        if not crans:
            raise ValueError("au moins un cran")
        self._fins: frozenset[int] = frozenset()  # `statuts_de_fin` des types de la recette (`regler_statuts_de_fin`)
        self._usines = list(crans)
        self._noms = [nom for nom, _ in self._usines]
        self._attendu_de = attendu_de or (lambda adresse: None)
        self._json_de = json_de or (lambda adresse: None)  # le bloc JSON attendu d'une adresse (type lu en JSON)
        # Les blocs répétés d'une adresse : (type de page, sélecteur) quand toutes les règles d'enregistrements du type
        # se lisent dans des blocs (`similaires`, `lignes`), sinon None. Voir `_verdict_avec_blocs`.
        self._blocs_de = blocs_de or (lambda adresse: None)
        self._types_avec_blocs: set[str] = set()  # types qui ont déjà montré leurs blocs dans la passe
        self._types_montes_pour_blocs: set[str] = set()  # types dont une page a fait monter faute de blocs
        self._types_vides_confirmes: set[str] = set()  # types sans bloc même au cran d'après : vides pour de bon
        self._porte_declaree = porte_declaree
        self._attend_l_humain = attend_l_humain
        # Le jeton de session que porte l'adresse : le navigateur de la montée ne le reprend pas (`sans_parametres`).
        self._parametres_ignores = tuple(parametres_ignores)
        self._identite_demandee = identite  # gardée au compte rendu : une reprise doit être le même visiteur
        self._nom_profil = nom_profil
        self._sante = sante
        self._ouverts: dict[str, Moteur] = {}
        # `_niveau` : le cran de la lecture en cours (ou de la dernière). Le plancher vaut pour tous les types ; un type
        # peut avoir son propre niveau au-dessus du cran léger (voir `_fixer_niveau`).
        self._niveau = 0
        self._plancher = 0
        self._niveaux: dict[str, int] = {}
        self._par_type = niveau_par_type
        self._type_de = type_de or (lambda adresse: None)
        self._type_courant: str | None = None
        self._protection_vue = False  # défi, refus, limite ou fournisseur vu sur l'hôte : le verrou global s'applique
        self._legere: bool | None = None
        self._sans_geste: bool | None = None
        self._montees: list[dict[str, Any]] = []
        self._a_noter: list[dict[str, Any]] = []
        self._pages = {nom: 0 for nom in self._noms}  # pages RENDUES par chaque cran
        self._lectures = {nom: 0 for nom in self._noms}  # lectures FAITES par chaque cran, montées comprises
        self._debit: DebitHote | None = None
        self._dormir: Callable[[float], None] = time.sleep
        self.dernier_verdict: Verdict | None = None
        self.derniere_reponse: Reponse | None = None
        self.derniere_penalite: Penalite | None = None
        self._memoire: Producteur | None = None  # la mémoire des sites : une tentative par cran essayé
        # Règles de mémoire actives (`--cerveau`) : le cran conseillé pour une adresse (None : règles fixes).
        self._conseil: Callable[[str], str | None] | None = None
        self._departs: list[dict[str, Any]] = []
        # Partie 2 : un décideur appris et/ou la collecte à exploration (None : le comportement d'avant).
        self._decideur: Decideur | None = None
        self._faits_de: Callable[[str], Any] | None = None
        self._exploration: Any = None
        self._indisponibles: set[str] = (
            set()
        )  # crans qui ne s'ouvrent pas : exclus AVANT tout tirage (propension exacte)

    # ── Interface `Moteur` ──────────────────────────────────────────────
    def ouvrir(self) -> None:
        self._actif()

    def fermer(self) -> None:
        ouverts, self._ouverts = list(self._ouverts.values()), {}
        erreur: BaseException | None = None
        for cran in ouverts:
            try:
                cran.fermer()
            except Exception as e:  # noqa: BLE001 — on ferme tous les crans, la première erreur est relevée
                erreur = erreur or e
        if erreur is not None:
            raise erreur

    def fermer_visite(self) -> None:
        """Chrome chaud (plafond 3) : ferme la visite (session, onglets) de chaque cran ouvert sans fermer le
        navigateur ; le cran reste ouvert et se rouvre par `ouvrir()` à la passe suivante. Le `fermer()` final
        ferme tout."""
        for cran in list(self._ouverts.values()):
            fermer_visite = getattr(cran, "fermer_visite", None)
            if fermer_visite is not None:
                fermer_visite()

    def _lire_post(self, adresse: str, corps_post: Any) -> Reponse:
        """Une API en POST JSON : le cran `rapide` seul la rappelle (un navigateur ne rejoue pas un POST), donc jamais
        de montée ; un refus ou un défi est rendu tel quel au parcours, qui arrête la passe. Débit tenu comme pour une
        page."""
        nom = self._noms[0]
        cran = self._ouvert(nom)
        hote = (urlsplit(adresse).hostname or "").lower()
        if self._debit is not None:
            self._debit.attendre(hote, self._dormir)
        # Le parcours délègue l'enregistrement au moteur (`note_sa_memoire`) : la tentative est notée ici, réussite ou
        # échec, comme pour un sitemap (`lire_borne`). Les appels de la mémoire ne lèvent jamais.
        memoire = self._memoire
        avant = memoire.avant(adresse, nom, possibles=[nom]) if memoire is not None else None
        # `corps_post` n'est pas au protocole `Moteur` (voir `_base.Moteur`) : le cran `rapide` l'a.
        complet: Any = cran
        try:
            reponse = complet.lire(adresse, corps_post=corps_post)
        except (DestinationRefusee, IdentiteRefusee, RefusParcours):
            raise  # aucune requête n'est partie : rien à noter
        except Exception:
            if memoire is not None:
                memoire.apres(avant, None, None)  # panne réseau
            raise
        except BaseException:
            if memoire is not None:
                memoire.interrompue(avant)  # Ctrl-C pendant la requête : tentative sans issue
            raise
        try:
            json_attendu = self._json_de(adresse)
        except Exception:  # noqa: BLE001 — pas de contenu attendu connu : seuls les signes de structure jugent
            json_attendu = None
        verdict = juger(reponse.statut, reponse.entetes, reponse.html, contenu_json=json_attendu)
        if memoire is not None:
            memoire.apres(avant, verdict, reponse)
        if self._debit is not None:
            self.derniere_penalite = self._debit.noter(
                hote, reponse.statut, reponse.entetes, reponse.duree_ms / 1000, verdict.etat
            )
        self._lectures[nom] += 1
        self._pages[nom] += 1
        self.dernier_verdict, self.derniere_reponse = verdict, reponse
        return reponse

    def regler_statuts_de_fin(self, statuts: Iterable[int]) -> None:
        """Les statuts que la recette lit comme « plus de page » (`statuts_de_fin`) : une réponse à l'un d'eux ne fait
        monter ni le transport ni le cran, et n'est pas prise pour une protection."""
        self._fins = frozenset(statuts)
        for cran in self._ouverts.values():
            regler = getattr(cran, "regler_statuts_de_fin", None)
            if regler is not None:
                regler(self._fins)

    def cookies(self) -> list[dict[str, Any]]:
        """Les cookies posés par le cran `rapide` (la source d'un en-tête relevé dans un cookie de la page)."""
        lire = getattr(self._ouverts.get(CRAN_RAPIDE), "cookies", None)
        return list(lire()) if lire is not None else []

    def lire(
        self,
        adresse: str,
        conditionnel: Mapping[str, str] | None = None,
        *,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """`conditionnel` et `entetes` (les en-têtes de recette) ne sont envoyés que par un cran qui les sait (le cran
        `rapide`) ; un cran navigateur lit comme toujours. Un 304 n'est pas un refus : `blocage.juger` le rend `ok`, il
        ne fait jamais monter. `corps_post` : une
        API en POST JSON (`_lire_post`)."""
        if corps_post is not None:
            return self._lire_post(adresse, corps_post)
        morceaux = urlsplit(adresse)
        hote = (morceaux.hostname or "").lower()
        try:
            attendu = self._attendu_de(adresse)
            json_attendu = self._json_de(adresse)
        except Exception:  # noqa: BLE001 — pas de contenu attendu connu : seuls les signes de structure jugent
            attendu = json_attendu = None
        # Journal de décision : la première tentative d'une lecture dont les règles de mémoire ont choisi le cran de
        # départ relève de `regles-memoire` ; les crans possibles sont ceux du niveau d'où elles sont parties (jamais
        # de descente). Toute montée qui suit relève des règles fixes, depuis le niveau atteint.
        try:
            self._type_courant = self._type_de(adresse)
        except Exception:  # noqa: BLE001 — type inconnu : le niveau vaut pour toute la passe, comme avant
            self._type_courant = None
        self._niveau = self._niveau_pour(self._type_courant)
        # Le contexte est figé ICI, avant le choix du modèle : ni l'ouverture d'un cran ni une pause de rythme ne le
        # changent (le modèle a vu ce contexte, l'épisode porte le même) ; l'ouverture reste dans la durée de l'épisode.
        instant = self._memoire.instant() if self._memoire is not None else None
        decision, niveau_du_choix = (None, None)
        if self._decideur is not None or self._exploration is not None:
            decision, niveau_du_choix = self._decision_de_depart(adresse, hote)
        if decision is None:
            niveau_du_choix = self._partir_du_cran_conseille(adresse)
        if decision is not None:
            politique = decision.politique
        else:
            politique = "regles-fixes" if niveau_du_choix is None else "regles-memoire"
        while True:
            cran = self._actif()
            attente = 0.0
            if self._debit is not None:
                avant_pause = self._memoire.instant() if self._memoire is not None else 0.0
                self._debit.attendre(hote, self._dormir)  # même état de débit pour tous les crans
                if self._memoire is not None:
                    attente = max(0.0, self._memoire.instant() - avant_pause)
            memoire = self._memoire
            avant = None
            if memoire is not None:
                depuis = self._niveau if niveau_du_choix is None else niveau_du_choix
                possibles: Sequence[str] = self._noms[depuis:]
                en_plus: dict[str, Any] = {}
                if decision is not None:  # la propension, la distribution et la version du modèle (1ʳᵉ tentative)
                    possibles = tuple(str(a) for a in decision.possibles)  # les possibilités EFFECTIVES du tirage
                    en_plus = {
                        "propension": decision.propension,
                        "distribution": decision.distribution,
                        "version_politique": decision.version_politique,
                        "action": str(decision.action),  # tentée ; le cran qui lit est `self._noms[self._niveau]`
                    }
                avant = memoire.avant(
                    adresse, self._noms[self._niveau], politique=politique, possibles=possibles,
                    instant=instant, attente=attente, **en_plus,
                )  # fmt: skip
                instant = None  # figé pour la première tentative seulement
            if self._sante is not None and self._sur_un_navigateur:
                nom = self._nom_profil_actif()
                if nom:
                    persistees = cookies_waf.charger(nom, hote)
                    if persistees:
                        recevoir = getattr(cran, "recevoir_cookies", None)
                        if recevoir is not None:
                            recevoir([{"name": n, "value": v, "domain": f".{hote}", "path": "/"} for n, v in persistees.items()])
            try:
                a_lire = sans_parametres(adresse, self._parametres_ignores) if self._niveau >= 1 else adresse
                # Les en-têtes de recette et le conditionnel ne sont pas au protocole `Moteur` : un cran les annonce
                # (`accepte_entetes`, `accepte_conditionnel`, le cran `rapide`), et les reçoit alors.
                complet: Any = cran
                if entetes and getattr(cran, "accepte_entetes", False):
                    reponse = complet.lire(a_lire, conditionnel, entetes=entetes)
                elif conditionnel and getattr(cran, "accepte_conditionnel", False):
                    reponse = complet.lire(a_lire, conditionnel)
                else:
                    reponse = cran.lire(a_lire)
            except (DestinationRefusee, IdentiteRefusee, RefusParcours):
                raise  # aucune requête n'est partie : rien à noter
            except Exception:
                if memoire is not None:
                    memoire.apres(avant, None, None)  # panne réseau
                raise
            except BaseException:
                if memoire is not None:
                    memoire.interrompue(avant)  # Ctrl-C pendant la requête : tentative sans issue
                raise
            self._lectures[self._noms[self._niveau]] += 1
            verdict = juger(reponse.statut, reponse.entetes, reponse.html, attendu=attendu, contenu_json=json_attendu)
            verdict = self._verdict_avec_blocs(adresse, reponse, verdict)
            if memoire is not None:
                memoire.apres(avant, verdict, reponse)
            if self._debit is not None:
                self.derniere_penalite = self._debit.noter(
                    hote, reponse.statut, reponse.entetes, reponse.duree_ms / 1000, verdict.etat
                )
            trop_longue = self.derniere_penalite is not None and self.derniere_penalite.trop_longue
            # Un refus explicite d'accès (`gardes`) n'est jamais contourné : le parcours arrête l'hôte.
            refus = refus_explicite(reponse.statut, reponse.entetes, reponse.html)
            if refus is None and reponse.statut in self._fins:
                # `statuts_de_fin` : la recette dit que ce statut veut dire « plus de page » : ni protection, ni montée.
                self.dernier_verdict, self.derniere_reponse = verdict, reponse
                self._pages[self._noms[self._niveau]] += 1
                return reponse
            if refus is not None or verdict.fournisseur or verdict.etat not in ("ok", "vide"):
                self._voir_une_protection()  # avant la montée éventuelle : elle se fait alors pour tous les types
            if refus is not None and self._exploration is not None:
                self._exploration.hote_arrete(hote)  # avant toute autre décision : plus aucune exploration ici
            if self._sante is not None and verdict.etat in ("defi", "bloque"):
                nom = self._nom_profil_actif()
                if nom:
                    if self._sante.noter(nom):
                        _log.warning("profil %s grillé (trop d'incidents WAF)", nom)
                        cookies_waf.purger(nom)
            if refus is None and self._doit_monter(verdict) and not trop_longue:  # attente > max : pas de montée
                self._monter(adresse, reponse, verdict, par_type=verdict.etat == "vide" and not verdict.fournisseur)
                politique, niveau_du_choix, decision = "regles-fixes", None, None
                continue
            if self._sante is not None and verdict.etat == "ok" and self._sur_un_navigateur:
                nom = self._nom_profil_actif()
                if nom:
                    pilote = getattr(cran, "driver", None)
                    lire_ctx = getattr(pilote, "cookies_du_contexte", None)
                    if lire_ctx is not None:
                        tous = lire_ctx()
                        cookies_waf.sauver(nom, hote, {c["name"]: c["value"] for c in tous if "name" in c and "value" in c})
            self.dernier_verdict, self.derniere_reponse = verdict, reponse
            self._pages[self._noms[self._niveau]] += 1
            return reponse

    def lire_borne(self, adresse: str, octets: int) -> Reponse:
        """Un fichier qui n'est pas une page (sitemap) : lu tel quel, borné, par le seul cran `rapide`. Jamais de
        montée : un navigateur affiche un fichier XML dans sa propre page au lieu de le rendre. Un refus ou un défi sur
        ce fichier arrête la passe (`Parcours._lire_fichier_sitemap`) ; le débit et la mémoire sont tenus comme pour
        une page."""
        nom = self._noms[0]
        cran = self._ouvert(nom)
        borne = getattr(cran, "lire_borne", None)
        if borne is None:
            raise RefusParcours(f"le cran « {nom} » ne sait pas lire un fichier borné (sitemap) : `--moteur http`")
        hote = (urlsplit(adresse).hostname or "").lower()
        if self._debit is not None:
            self._debit.attendre(hote, self._dormir)
        memoire = self._memoire
        avant = memoire.avant(adresse, nom, possibles=[nom]) if memoire is not None else None
        try:
            reponse = borne(adresse, octets)
        except (DestinationRefusee, IdentiteRefusee, RefusParcours):
            raise
        except Exception:
            if memoire is not None:
                memoire.apres(avant, None, None)  # panne réseau
            raise
        except BaseException:
            if memoire is not None:
                memoire.interrompue(avant)
            raise
        self._lectures[nom] += 1
        verdict = juger(reponse.statut, reponse.entetes, reponse.html)
        if memoire is not None:
            memoire.apres(avant, verdict, reponse)
        if self._debit is not None:
            self.derniere_penalite = self._debit.noter(
                hote, reponse.statut, reponse.entetes, reponse.duree_ms / 1000, verdict.etat
            )
        return reponse

    def relire(self) -> Reponse | None:
        cran = self._ouverts.get(self._noms[self._niveau])
        return None if cran is None else cran.relire()

    def regler_lecture(self, legere: bool) -> None:
        self._legere = legere
        for cran in self._ouverts.values():
            regler = getattr(cran, "regler_lecture", None)
            if regler is not None:
                regler(legere)

    def regler_sans_geste(self, sans: bool) -> None:
        """Aucun geste de visiteur pour la prochaine page des crans qui savent (`lecture_sans_geste`) : un site
        local (`Parcours._preparer`), comme `verifier_tls` faux pour un hôte local."""
        self._sans_geste = sans
        for cran in self._ouverts.values():
            regler = getattr(cran, "regler_sans_geste", None)
            if regler is not None:
                regler(sans)

    def refus_ressources(self) -> list[tuple]:
        cran = self._ouverts.get(self._noms[self._niveau])
        relever = getattr(cran, "refus_ressources", None)
        return list(relever()) if relever is not None else []

    @property
    def identite(self):
        """L'identité persistante du cran actif (seul le cran `navigateur-identite` en a une), ou None."""
        return getattr(self._ouverts.get(self._noms[self._niveau]), "identite", None)

    def _nom_profil_actif(self) -> str | None:
        """Le nom du profil navigateur actif (extrait du driver ouvert), ou le nom passé à la construction."""
        for nom in (CRAN_IDENTITE, CRAN_NAVIGATEUR):
            cran = self._ouverts.get(nom)
            if cran is None:
                continue
            pilote = getattr(cran, "driver", None)
            profil = getattr(pilote, "_profil", None)
            if profil is not None:
                return profil.nom
        return self._nom_profil

    @property
    def profil_grille(self) -> bool:
        """Vrai si le profil courant est grillé (trop d'incidents WAF dans la fenêtre glissante)."""
        if self._sante is None:
            return False
        nom = self._nom_profil_actif()
        return nom is not None and self._sante.est_grille(nom)

    @property
    def fenetre_visible(self) -> bool:
        """Le cran actif a-t-il une fenêtre qu'une personne peut voir ? (faux tant que le cran HTTP est actif)"""
        return bool(getattr(self._ouverts.get(self._noms[self._niveau]), "fenetre_visible", False))

    def description(self) -> dict[str, Any]:
        actif = self._ouverts.get(self._noms[self._niveau])
        description: dict[str, Any] = {"nom": self.nom, "crans": list(self._noms), "niveau": self._noms[self._niveau]}
        if self._identite_demandee is not None:
            description["identite_demandee"] = self._identite_demandee
        if actif is not None:
            description["cran_actif"] = actif.description()
        if self.profil_grille:
            description["profil_grille"] = True
        return description

    # ── Débit partagé ───────────────────────────────────────────────────
    def brancher_debit(self, debit: DebitHote, dormir: Callable[[float], None]) -> None:
        """Le parcours donne son état de débit : chaque requête, montées comprises, l'attend et le met à jour."""
        self._debit, self._dormir = debit, dormir

    @property
    def note_son_debit(self) -> bool:
        return self._debit is not None

    # ── Mémoire des sites ───────────────────────────────────────────────
    def brancher_memoire(
        self, producteur: Producteur | None, conseil: Callable[[str], str | None] | None = None
    ) -> None:
        """Le parcours donne son producteur d'épisodes (chaque cran essayé est une tentative notée) et, règles de
        mémoire actives, le cran conseillé pour une adresse (`memoire.regles.cran_de_depart`)."""
        self._memoire = producteur
        self._conseil = conseil

    @property
    def crans(self) -> list[str]:
        return list(self._noms)

    def brancher_decideur(
        self, decideur: Decideur | None, faits_de: Callable[[str], Any] | None, exploration: Any = None
    ) -> None:
        """Partie 2 : un décideur appris (`wisp.ia`) et/ou la collecte à exploration. Ordre fixe au départ d'une page :
        (1) les gardes fixent les crans permis (au moins le niveau atteint) ; (2) le décideur propose ;
        (3) l'exploration, si l'hôte est d'expérience ; (4) `gardes.cran_permis` filtre ; refusé, ou aucune décision :
        les règles de mémoire puis les règles fixes, comme avant. Sans décideur ni exploration, rien ne change."""
        self._decideur, self._faits_de, self._exploration = decideur, faits_de, exploration

    def _crans_ouvrables(self, niveau: int) -> tuple[str, ...]:
        """Les crans du niveau atteint et au-dessus qui peuvent s'ouvrir : le cran atteint reste toujours, un cran
        connu fermé (sonde sans effet `indisponible()`, ou ouverture déjà refusée) est exclu **avant** le tirage, pour
        que la propension journalisée soit celle de la politique réellement appliquée."""
        ouvrables = [self._noms[niveau]]
        for nom in self._noms[niveau + 1 :]:
            if nom not in self._indisponibles:
                sonde = getattr(self.creer(nom), "indisponible", None)
                if sonde is not None and sonde():
                    self._indisponibles.add(nom)
            if nom not in self._indisponibles:
                ouvrables.append(nom)
        return tuple(ouvrables)

    def _decision_de_depart(self, adresse: str, hote: str) -> tuple[Decision | None, int | None]:
        """Voir `_une_decision_de_depart`. Action journalisée : « **tenter** tel cran ». Un cran tiré qui ne s'ouvre
        pas (panne que la sonde n'a pas vue) est exclu des tirages suivants ; **ce** tirage n'est ni refait (la
        distribution d'un second tirage n'est pas celle du modèle) ni effacé : sa page est lue par le cran atteint,
        et l'épisode garde l'action tirée, sa propension, sa distribution et sa politique. L'issue de cette page est
        celle de l'action « tenter ce cran », repli compris : les estimateurs hors politique restent sans biais."""
        decision, niveau, refuse = self._une_decision_de_depart(adresse, hote)
        if refuse is not None:
            self._indisponibles.add(refuse)
        return decision, niveau

    def _une_decision_de_depart(self, adresse: str, hote: str) -> tuple[Decision | None, int | None, str | None]:
        niveau = self._niveau
        possibles = self._crans_ouvrables(niveau)  # (1) les gardes : jamais un cran sous le niveau atteint
        exploration = self._exploration
        permise = exploration is not None and exploration.permise(hote)  # avant tout tirage, du modèle compris
        contexte = self._memoire.contexte(adresse) if self._memoire is not None else {}
        faits = None
        if self._faits_de is not None:
            try:
                faits = self._faits_de(adresse)
            except Exception:  # noqa: BLE001 — des faits illisibles : le décideur s'en passe
                faits = None
        contexte = {**contexte, **champs_faits(faits)}  # le même vocabulaire qu'à l'entraînement (`ia.contexte`)
        d: Decision | None = None
        if self._decideur is not None:
            try:
                d = self._decideur.decider("cran", contexte, possibles, faits, exploration_permise=permise)
            except Exception:  # noqa: BLE001 — un modèle qui plante : règles fixes, sans erreur pour la récolte
                d = None
        if permise and exploration is not None:
            if d is None:  # la base de la collecte : le cran que les règles auraient pris
                conseil = None
                if self._conseil is not None:
                    try:
                        conseil = self._conseil(adresse)
                    except Exception:  # noqa: BLE001
                        conseil = None
                base = conseil if conseil in possibles else possibles[0]
                d = decision_deterministe(
                    "cran", base, possibles, contexte, politique="regles-fixes", version_politique="1"
                )
            try:
                d = exploration.choisir("cran", hote, d, possibles)  # `permise` dit qu'il y en a un
            except Exception:  # noqa: BLE001
                pass
        if d is None or d.point != "cran" or not cran_permis(str(d.action), possibles, self._noms, niveau):
            return None, None, None  # (4) refusé par les gardes : règles fixes
        voulu = str(d.action)
        if self._noms.index(voulu) > niveau and self._partir_du_cran(voulu, adresse) is None:
            return d, niveau, voulu  # ne s'ouvre pas : repli sur le cran atteint, le tirage reste journalisé
        return d, niveau, None

    def _partir_du_cran_conseille(self, adresse: str) -> int | None:
        """Règles de mémoire : partir directement du cran qui a suffi pour ce type de page, s'il est plus haut que le
        cran atteint. Jamais de descente (aucun retour vers un cran refusé dans la passe), et ce n'est pas une montée
        (aucune tentative n'a échoué). Un cran qui ne s'ouvre pas laisse les règles fixes faire.
        Rend le niveau quitté si le départ a bougé (le choix relève alors des règles de mémoire), sinon None."""
        if self._conseil is None:
            return None
        try:
            voulu = self._conseil(adresse)
        except Exception:  # noqa: BLE001 — un conseil illisible : règles fixes
            return None
        if voulu not in self._noms or self._noms.index(voulu) <= self._niveau:
            return None
        return self._partir_du_cran(voulu, adresse)

    def _partir_du_cran(self, voulu: str, adresse: str) -> int | None:
        """Part directement du cran `voulu` (plus haut que le niveau atteint) ; rend le niveau quitté, ou None si le
        cran ne s'ouvre pas (le niveau ne bouge pas : la montée normale le dira)."""
        quitte = self._noms[self._niveau]
        niveau_quitte = self._niveau
        try:
            self._ouvrir_a_la_place(quitte, voulu)
        except Exception:  # noqa: BLE001 — identité refusée, navigateur absent : la montée normale le dira
            return None  # le cran quitté se rouvre à la lecture (`_actif`)
        self._fixer_niveau(self._noms.index(voulu), depuis=niveau_quitte, par_type=True)
        self._departs.append({"adresse": adresse, "de": quitte, "vers": voulu})
        return niveau_quitte

    def _fermer_le_cran(self, nom: str) -> None:
        """Ferme le cran `nom` AVANT d'en ouvrir un autre : deux navigateurs pilotés par Playwright en mode synchrone
        ne cohabitent pas dans un même fil (le second refuse de démarrer). Si l'ouverture suivante échoue, le niveau
        ne bouge pas et ce cran se rouvre à la prochaine lecture (`_actif`)."""
        ancien = self._ouverts.pop(nom, None)
        if ancien is not None:
            ancien.fermer()

    def _ouvrir_a_la_place(self, quitte: str, voulu: str, *, garder_le_leger: bool = False) -> None:
        """Ferme le cran `quitte` puis ouvre `voulu`. Les cookies que le cran HTTP a reçus passent au cran
        `navigateur` (même visiteur : sans eux, le site voit un second visiteur qui ignore ses cookies) ; ils sont lus
        AVANT la fermeture. Le cran à identité garde son propre profil : on n'y verse rien. `garder_le_leger` : le cran
        HTTP reste ouvert (un type de page y reste lu : niveau par type)."""
        lire_cookies = getattr(self._ouverts.get(quitte), "cookies", None)
        if lire_cookies is None:  # `stealthplex` ne rend pas ses cookies : ceux du cran `rapide`, resté ouvert
            lire_cookies = getattr(self._ouverts.get(CRAN_RAPIDE), "cookies", None)
        cookies = list(lire_cookies()) if lire_cookies is not None else []
        # Les cookies de clearance (posés sur un refus) ne passent jamais au navigateur : il démarrerait marqué.
        cookies = [c for c in cookies if not _est_cookie_de_clearance(str(c.get("name", "")))]
        # Vers `stealthplex`, le cran `rapide` reste ouvert : ses cookies passeront au navigateur de la montée suivante.
        if not garder_le_leger and voulu != CRAN_STEALTHPLEX:
            self._fermer_le_cran(quitte)  # avant d'ouvrir l'autre (voir `_fermer_le_cran`)
        nouveau = self._ouvert(voulu)
        recevoir = getattr(nouveau, "recevoir_cookies", None)
        if cookies and voulu == CRAN_NAVIGATEUR and recevoir is not None:
            recevoir(cookies)

    @property
    def note_sa_memoire(self) -> bool:
        return self._memoire is not None

    # ── Escalade ────────────────────────────────────────────────────────
    @property
    def au_dernier_cran(self) -> bool:
        return self._niveau == len(self._noms) - 1

    def creer(self, nom: str) -> Moteur:
        """Une instance neuve du cran `nom` (aucun navigateur lancé tant qu'on ne l'ouvre pas)."""
        return dict(self._usines)[nom]()

    def _actif(self) -> Moteur:
        return self._ouvert(self._noms[self._niveau])

    def _ouvert(self, nom: str) -> Moteur:
        if nom not in self._ouverts:
            cran = self.creer(nom)
            cran.ouvrir()
            self._ouverts[nom] = cran
            regler = getattr(cran, "regler_lecture", None)
            if self._legere is not None and regler is not None:
                regler(self._legere)
            regler_gestes = getattr(cran, "regler_sans_geste", None)
            if self._sans_geste is not None and regler_gestes is not None:
                regler_gestes(self._sans_geste)
            fins = getattr(cran, "regler_statuts_de_fin", None)
            if self._fins and fins is not None:
                fins(self._fins)
        return self._ouverts[nom]

    def _verdict_avec_blocs(self, adresse: str, reponse: Reponse, verdict: Verdict) -> Verdict:
        """Une page `ok` dont aucun bloc d'enregistrement n'est là est un `vide` (conteneur statique, blocs écrits par
        JavaScript) : le cran monte. Garde-fous : seulement si ce type n'a jamais montré de bloc dans la passe (la
        dernière page d'une liste, une recherche sans résultat sont vides pour de bon) ; une seule montée par type :
        sans bloc non plus au cran d'après, le type est tenu pour vide et ne fait plus monter ; jamais au dernier
        cran."""
        if verdict.etat != "ok":
            return verdict
        try:
            blocs = self._blocs_de(adresse)
        except Exception:  # noqa: BLE001 — pas de blocs connus : le verdict reste celui du détecteur
            return verdict
        if blocs is None or blocs[0] in self._types_avec_blocs or blocs[0] in self._types_vides_confirmes:
            return verdict
        type_page, selecteur = blocs
        apres = verdict_des_blocs(verdict, reponse.statut, reponse.html, selecteur)
        if apres is verdict:
            if reponse.statut is not None and 200 <= reponse.statut < 300:
                self._types_avec_blocs.add(type_page)
            return verdict
        if self.au_dernier_cran or type_page in self._types_montes_pour_blocs:
            self._types_vides_confirmes.add(type_page)
            return verdict
        self._types_montes_pour_blocs.add(type_page)
        return apres

    def _doit_monter(self, verdict: Verdict) -> bool:
        if not verdict.escalade or self.au_dernier_cran:
            return False
        # La porte d'entrée attend sans action un défi qui se valide seul, et une personne prend celui qu'on ne clique
        # pas : sur un cran navigateur, les laisser faire.
        laisse = self._porte_declaree or self._attend_l_humain
        return not (laisse and verdict.etat == "defi" and self._sur_un_navigateur)

    @property
    def _sur_un_navigateur(self) -> bool:
        """Vrai si le cran atteint est un cran navigateur (`navigateur`, `navigateur-identite`)."""
        return self._noms[self._niveau].startswith(CRAN_NAVIGATEUR)

    def _premier_navigateur(self) -> int:
        """Le rang du premier cran navigateur (le dernier cran s'il n'y en a pas)."""
        return next((i for i, nom in enumerate(self._noms) if nom.startswith(CRAN_NAVIGATEUR)), len(self._noms) - 1)

    def _niveau_pour(self, type_page: str | None) -> int:
        """Le cran où commence la lecture d'une page de ce type : le plancher de la passe, ou plus haut si ce type a
        monté seul (jamais plus bas que ce que la passe a atteint pour tous)."""
        return max(self._plancher, self._niveaux.get(type_page, 0)) if type_page is not None else self._plancher

    def _par_type_permis(self, depuis: int, vers: int, par_type: bool) -> bool:
        """Un niveau propre au type n'existe qu'entre le cran léger et le premier cran navigateur, pour un contenu
        vide, tant qu'aucune protection n'a été vue : les autres montées (défi, refus, identité) verrouillent la passe,
        car mélanger HTTP et Chrome sur un hôte protégé fait reconnaître le visiteur."""
        return (
            self._par_type
            and par_type
            and self._type_courant is not None
            and not self._protection_vue
            and 0 <= depuis < vers <= self._premier_navigateur()
        )

    def _fixer_niveau(self, vers: int, *, depuis: int, par_type: bool) -> None:
        """Retient le niveau `vers` pour la lecture en cours : pour le seul type de la page (`_par_type_permis`), sinon
        pour toute la passe, types déjà montés compris (le verrou d'avant)."""
        self._niveau = vers
        if self._par_type_permis(depuis, vers, par_type):
            self._niveaux[str(self._type_courant)] = vers
        else:
            self._plancher = max([self._plancher, vers, *self._niveaux.values()])

    def _voir_une_protection(self) -> None:
        """Un défi, un refus, une limite ou un fournisseur : le niveau par type s'arrête, tous les types montent au plus
        haut niveau déjà atteint (le comportement d'avant)."""
        self._protection_vue = True
        self._plancher = max([self._plancher, *self._niveaux.values()])

    def _cran_de_montee(self, verdict: Verdict) -> str:
        """Le cran vers lequel monter : le cran d'après, sauf pour un verdict qui exige d'exécuter JavaScript
        (`defi` : un défi interactif ; `vide` : des blocs que seul JavaScript écrit) rendu depuis un cran HTTP —
        on saute alors les crans HTTP intermédiaires (`stealthplex`) et on va droit au premier navigateur. Un client
        HTTP ne résout pas un défi et ne rend pas de blocs JavaScript : le relayer y gaspillerait 1 à 2 requêtes sur
        un hôte déjà méfiant (détection avant l'escalade, idée ghostchrome ; audit anti-blocage du 09/12, F4)."""
        depuis = self._niveau
        if verdict.etat in ("defi", "vide") and not self._sur_un_navigateur:
            premier = self._premier_navigateur()
            if premier > depuis:
                return self._noms[premier]
        return self._noms[depuis + 1]

    def _monter(self, adresse: str, reponse: Reponse, verdict: Verdict, *, par_type: bool = False) -> None:
        quitte = self._noms[self._niveau]
        depuis = self._niveau
        voulu = self._cran_de_montee(verdict)
        vers = self._noms.index(voulu)
        garder = self._par_type_permis(depuis, vers, par_type)
        # Un refus (identité, navigateur absent) laisse le niveau en place.
        self._ouvrir_a_la_place(quitte, voulu, garder_le_leger=garder)
        self._fixer_niveau(vers, depuis=depuis, par_type=par_type)
        montee = {
            "adresse": adresse,
            "de": quitte,
            "vers": voulu,
            "statut": reponse.statut,
            "verdict": verdict.etat,
            "motif": verdict.motif,
            "fournisseur": verdict.fournisseur,
        }
        self._montees.append(montee)
        self._a_noter.append(montee)

    def montees_a_noter(self) -> list[dict[str, Any]]:
        """Les montées faites depuis le dernier appel (le parcours les écrit dans l'état de la passe)."""
        notees, self._a_noter = self._a_noter, []
        return notees

    def bilan_escalade(self) -> dict[str, Any]:
        verdict = self.dernier_verdict
        return {
            "crans": list(self._noms),
            "niveau_atteint": self._noms[max([self._niveau, self._plancher, *self._niveaux.values()])],
            "montees": list(self._montees),
            # Deux comptes par cran, sur ce lancement : `pages_par_niveau` = les pages que le cran a rendues (une
            # page qui fait monter est comptée au cran qui l'a finalement rendue) ; `lectures_par_niveau` = chaque
            # lecture faite par le cran, y compris celle qui a déclenché une montée. (robots.txt ne passe plus par
            # les crans : le lecteur à part, `robots_lecteur.py`, le lit.)
            "pages_par_niveau": dict(self._pages),
            "lectures_par_niveau": dict(self._lectures),
            # Règles de mémoire actives : les pages lues d'emblée à un cran plus haut (pas des montées).
            "departs_conseilles": list(self._departs),
            "dernier_verdict": None
            if verdict is None
            else {"etat": verdict.etat, "motif": verdict.motif, "fournisseur": verdict.fournisseur},
        }


def verdict_des_blocs(verdict: Verdict, statut: int | None, html: str | None, selecteur: str | None) -> Verdict:
    """Le verdict d'une page `ok` sans le moindre bloc attendu : `vide` (la page fait monter). Tout autre cas : le
    verdict reçu, le même objet."""
    if verdict.etat == "ok" and blocs_absents(statut, html, selecteur):
        return Verdict("vide", f"blocs attendus absents : {selecteur}")
    return verdict


def sans_parametres(adresse: str, noms: Sequence[str]) -> str:
    """L'adresse sans les paramètres `noms` (les autres, le chemin et l'ancre restent).

    Pourquoi : un site peut lier le jeton de session porté par l'adresse à la connexion du premier client qui l'a
    présenté (le cran HTTP) et rejeter le défi résolu avec ce même jeton par le Chrome de la montée. Les paramètres que
    la recette déclare ignorés (`parametres_ignores`) n'identifient pas la page : le navigateur repart sans eux."""
    if not noms:
        return adresse
    morceaux = urlsplit(adresse)
    gardes = [p for p in morceaux.query.split("&") if p and p.split("=", 1)[0] not in set(noms)]
    return urlunsplit(morceaux._replace(query="&".join(gardes)))


def moteur_auto_de(
    recette: Recette,
    reglages: Reglages,
    identite: str | None = None,
    *,
    defis: ReglageDefis | None = None,
    rapide_prete: Any | None = None,
) -> MoteurAuto:
    """Le moteur `auto` d'une recette : `rapide`, `stealthplex` s'il est installé, `navigateur`, puis
    `navigateur-identite` si une identité est donnée.
    Les crans navigateur suivent l'option des défis (`defis`, sinon celle de la recette : vraie par défaut).
    `rapide_prete` : le moteur rapide de la commande (connexion et pages lues partagées), pris pour le cran rapide."""
    defis = defis or defis_effectifs(recette)

    def attendu(adresse: str) -> list[str] | None:
        try:
            requis = recette.pages[type_de_page(recette, adresse)].requis
        except RefusParcours:
            return None
        return [requis] if requis else None

    def json_attendu(adresse: str) -> Callable[[str], bool] | None:
        try:
            return contenu_json(recette.pages[type_de_page(recette, adresse)])
        except RefusParcours:
            return None

    def type_page(adresse: str) -> str | None:
        try:
            return type_de_page(recette, adresse)
        except RefusParcours:
            return None

    def blocs(adresse: str) -> tuple[str, str] | None:
        try:
            nom = type_de_page(recette, adresse)
        except RefusParcours:
            return None
        page = recette.pages[nom]
        regles = page.enregistrements
        if page.reponse != "html" or not regles or any(not (r.similaires or r.lignes) for r in regles):
            return None
        return nom, ", ".join(str(r.similaires or r.lignes) for r in regles)

    # Profil TLS adapté au WAF de l'hôte principal (le WAF exact n'est pas
    # encore connu ; le sélecteur apprend au fil des requêtes).
    _hote_principal = recette.hotes[0] if recette.hotes else ""
    _profil_tls = profil_pour_hote(_hote_principal)

    def rapide() -> MoteurRapide:
        if rapide_prete is not None:
            rapide_prete.regler_transport(recette.transport)
            return rapide_prete
        # Le même visiteur que le Chrome de la montée : même identité HTTP (lue sans lancer Chrome).
        return MoteurRapide(
            reglages.hotes_autorises,
            tuple(recette.hotes),
            cafile=reglages.cafile or recette.cafile,
            entetes=entetes_du_chrome_local(),
            transport=recette.transport,
            impersonate=_profil_tls,
        )

    def stealthplex() -> MoteurStealthplex:
        return MoteurStealthplex(
            reglages.hotes_autorises,
            tuple(recette.hotes),
            cafile=reglages.cafile or recette.cafile,
            entetes=entetes_du_chrome_local(),
        )

    crans: list[Usine] = [(CRAN_RAPIDE, rapide)]
    if MoteurStealthplex.manque() is None:  # sans le paquet `stealthplex`, la chaîne reste celle d'avant
        crans.append((CRAN_STEALTHPLEX, stealthplex))
    crans += [
        (CRAN_NAVIGATEUR, lambda: MoteurNavigateur.depuis(recette, reglages, resoudre_defis=defis.resoudre)),
    ]
    if identite is not None:
        crans.append(
            (
                CRAN_IDENTITE,
                lambda: MoteurNavigateur.depuis(recette, reglages, identite=identite, resoudre_defis=defis.resoudre),
            )
        )
    return MoteurAuto(
        crans,
        attendu_de=attendu,
        json_de=json_attendu,
        blocs_de=blocs,
        type_de=type_page,
        niveau_par_type=recette.niveau_par_type,
        porte_declaree=recette.porte_entree is not None,
        attend_l_humain=defis.attend_l_humain,
        identite=identite,
        parametres_ignores=recette.parametres_ignores,
        sante=RegistreSante(),
    )
