"""Le branchement d'un lancement : `_executer`, identité et cran du moteur, mémoire des sites (épisodes,
règles `--cerveau`, décideur du rythme) et décision du délai.
"""

from __future__ import annotations

import uuid
import zlib
from typing import Any

from ..etat import Etat
from ..gardes import multiplicateur_permis
from ..memoire.producteur import Producteur
from ._base import RefusParcours
from .essai import type_de_page
from .options import Bilan, _hote
from .socle import Socle


class _Lancement(Socle):
    # ── Boucle ──────────────────────────────────────────────────────────
    def _executer(self, etat: Etat, passe: int, reprise: bool) -> Bilan:
        self._ouvrir_memoire()
        try:
            self._preparer(etat, passe, reprise)
            self._annoncer(etat, passe, reprise)
            try:
                alerte = self._empiler_sitemaps(etat, passe)
            except KeyboardInterrupt:  # rien n'est perdu : les départs déjà lus sont notés, les autres se relisent
                self._ecran("INTERROMPU : état gardé, la passe peut être reprise.")
                statut, arret = "interrompue", None
            else:
                if alerte is not None:
                    statut, arret = "arretee", self._arret(alerte)
                else:
                    statut, arret = self._boucle_gardee()
        finally:
            self._fermer_memoire()
        etat.terminer_passe(passe, statut, arret, self._horodatage())
        if arret:
            self._evenement(etat, passe, "arret", arret)
        return self._conclure(etat, passe, statut, arret)

    # ── Mémoire des sites (`wisp.memoire`) ──────────────────────────────
    def _identite_du_moteur(self) -> str | None:
        """Le nom de l'identité persistante de ce lancement (récolte partagée, ou `--identite`), ou None."""
        if self._identite_partage is not None:
            return self._identite_partage
        try:
            d = self.moteur.description()
        except Exception:  # noqa: BLE001
            return None
        return (
            (d.get("options") or {}).get("identite")
            or (d.get("configuration") or {}).get("identite")
            or d.get("identite_demandee")
        )

    def _cran_du_moteur(self) -> str:
        """Le cran d'un moteur qui n'est pas `auto` : `rapide` (http), `navigateur`, `navigateur-identite`."""
        try:
            nom = str(self.moteur.description().get("nom", ""))
        except Exception:  # noqa: BLE001
            return "rapide"
        if nom.startswith("navigateur"):
            return "navigateur-identite" if self._identite_du_moteur() is not None else "navigateur"
        return "rapide"

    def _ecrivain_memoire(self, passe: str) -> Any:
        """L'écrivain de la mémoire de ce lancement : la mémoire partagée, ou la mémoire privée d'une mission sensible
        (`outputs/memoire/sensible/<identifiant>.sqlite3` ; la partagée n'est alors jamais écrite)."""
        from .. import memoire as memoire_des_sites
        from ..memoire.ecrivain import Ecrivain

        chemins = memoire_des_sites.chemins(self.options.sensible)
        ecrivain = Ecrivain(chemins.privee or chemins.partagee)
        ecrivain.debut_passe(passe, self.recette.nom, sensible=chemins.privee is not None)
        return ecrivain

    def _memoires_lues(self) -> tuple[Any, Any]:
        """Les mémoires à LIRE (faits) : la partagée, TOUJOURS en lecture seule, et la privée d'une mission sensible
        (lecture seule aussi). Une mémoire absente ou illisible : None."""
        from .. import memoire as memoire_des_sites
        from ..memoire import base as base_memoire

        chemins = memoire_des_sites.chemins(self.options.sensible)
        lues: list[Any] = []
        for chemin in (chemins.partagee, chemins.privee):
            con = None
            if chemin is not None and chemin.exists():
                try:
                    con = base_memoire.ouvrir(chemin, lecture_seule=True)
                except Exception:  # noqa: BLE001
                    con = None
            lues.append(con)
        return lues[0], lues[1]

    def _marquer_identite_sensible(self) -> None:
        """Mission sensible : l'identité utilisée est marquée dans son dossier (`identite.json`, clé `sensible`)."""
        nom = self._identite_du_moteur()
        if self.options.sensible is None or nom is None:
            return
        try:
            from ..identite import marquer_sensible

            marquer_sensible(nom, self.options.sensible)
        except Exception:  # noqa: BLE001 — une marque impossible ne casse pas la récolte (elle est retentée à la fin)
            pass

    def _identite_taire(self) -> bool:
        """Hors mission sensible, une identité déjà marquée sensible ne verse rien à la mémoire partagée."""
        nom = self._identite_du_moteur()
        if self.options.sensible is not None or nom is None:
            return False
        try:
            from ..identite import lire_etat

            return bool((lire_etat(nom) or {}).get("sensible"))
        except Exception:  # noqa: BLE001
            return True  # dans le doute, rien de cette identité n'est versé

    def _ouvrir_memoire(self) -> None:
        """Le producteur d'épisodes de ce lancement (une passe de la mémoire par lancement). Rien si la mémoire est
        coupée ; une panne à l'ouverture laisse la récolte sans mémoire, jamais arrêtée."""
        self._memoire = None
        if not self.options.memoire:
            return
        self._marquer_identite_sensible()
        try:
            from ..memoire.producteur import commit_de_wisp

            recette = self.recette

            def type_de(adresse: str) -> str:
                try:
                    return type_de_page(recette, adresse)
                except RefusParcours:
                    return "autre"

            passe = str(uuid.uuid4())
            self._memoire = Producteur(
                self._ecrivain_memoire(passe), recette.nom, passe, self.options.source, commit_de_wisp(),
                self.empreinte, identite=self._identite_du_moteur(), type_de=type_de,
                taire_identite=self._identite_taire(),
            )  # fmt: skip
            self._cran_memoire = self._cran_du_moteur()
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            self._memoire = None
            self._ecran("Mémoire des sites indisponible : la récolte continue sans elle.")
        if self.regles_actives:
            self._lues = self._memoires_lues()
            self._faits_cache = {}
        self._exploration = self._creer_exploration()
        self._decideur = self._charger_decideur()

    def _charger_decideur(self) -> Any:
        """Le modèle actif du registre (`wisp modele activer`), ou None : `--sans-modele`, aucun modèle actif, ou un
        modèle illisible (alerte écrite, règles fixes). Jamais d'exception."""
        if self.options.sans_modele:
            return None
        try:
            from ..ia.chargeur import charger_decideur

            return charger_decideur(alerte=self._ecran)
        except Exception:  # noqa: BLE001
            return None

    def _creer_exploration(self) -> Any:
        """La collecte à exploration de ce lancement (`--exploration ε`), ou None. Les hôtes d'expérience sont
        revérifiés à chaque décision : hors faux site, laboratoire local et sites listés, rien n'est jamais tiré."""
        epsilon = self.options.exploration
        if epsilon is None or self._memoire is None:
            return None
        try:
            from ..ia.exploration import Exploration, charger_sites_autorises

            return Exploration(epsilon, zlib.crc32(self._memoire.passe.encode()), charger_sites_autorises())
        except Exception:  # noqa: BLE001 — sans exploration, la récolte garde ses règles
            return None

    # ── Règles de mémoire (`--cerveau`) ─────────────────────────────────
    @property
    def regles_actives(self) -> bool:
        """Les règles de mémoire : `--cerveau` / `--sans-cerveau`, sinon `cerveau` de la recette, sinon éteintes ;
        jamais sans mémoire (`--sans-memoire` coupe aussi la lecture)."""
        voulu = self.options.cerveau if self.options.cerveau is not None else self.recette.cerveau
        return bool(voulu) and self.options.memoire

    def _faits_de(self, adresse: str) -> Any:
        """Les faits de la clé (hôte, type de page, recette) de l'adresse, lus une fois par lancement."""
        from ..memoire.faits import faits

        try:
            type_page = type_de_page(self.recette, adresse)
        except RefusParcours:
            return None
        cle = (_hote(adresse), type_page)
        if cle not in self._faits_cache:
            partagee, privee = self._lues
            self._faits_cache[cle] = faits(partagee, privee, cle[0], type_page, self.empreinte, self._murale())
        return self._faits_cache[cle]

    def _cran_conseille(self, adresse: str) -> str | None:
        from ..memoire.regles import cran_de_depart

        crans = getattr(self.moteur, "crans", None) or []
        return cran_de_depart(self._faits_de(adresse), crans)

    def _ralentir_selon_les_faits(self, adresse: str) -> None:
        """Règles actives : le multiplicateur (≥ 1) du délai de la prochaine page ; sinon il reste 1. Avec un décideur
        appris ou une exploration (partie 2), le point `rythme` choisit, derrière `gardes.multiplicateur_permis`."""
        if not self.regles_actives and self._decideur is None and self._exploration is None:
            return
        from ..memoire.regles import multiplicateur_rythme

        regle = 1.0
        if self.regles_actives:
            try:
                regle = multiplicateur_rythme(self._faits_de(adresse))
            except Exception:  # noqa: BLE001 — un fait illisible : le rythme de la recette, tel quel
                regle = 1.0
        self._cadence.multiplicateur = self._decider_le_rythme(adresse, regle)
        self._multiplicateur_max = max(self._multiplicateur_max, self._cadence.multiplicateur)

    def _decider_le_rythme(self, adresse: str, regle: float) -> float:
        """Le multiplicateur de délai : celui des règles, ou celui du point `rythme` (jamais sous 1, jamais sur plus que
        `gardes.MULTIPLICATEUR_MAX`). La décision est journalisée."""
        if self._decideur is None and self._exploration is None:
            return regle
        from ..ia.contexte import champs_faits
        from ..ia.decision import ACTIONS_RYTHME, decision_deterministe

        hote = _hote(adresse)
        exploration = self._exploration
        permise = exploration is not None and exploration.permise(hote)  # avant tout tirage
        contexte = self._memoire.contexte(adresse) if self._memoire is not None else {}
        faits = None
        if self.regles_actives:
            try:
                faits = self._faits_de(adresse)
            except Exception:  # noqa: BLE001
                faits = None
        contexte = {**contexte, **champs_faits(faits)}  # le même vocabulaire qu'à l'entraînement et au point `cran`
        d = None
        if self._decideur is not None:
            try:
                d = self._decideur.decider("rythme", contexte, ACTIONS_RYTHME, faits, exploration_permise=permise)
            except Exception:  # noqa: BLE001 — un modèle qui plante : les règles
                d = None
        if permise and exploration is not None:
            if d is None:
                base = next((a for a in ACTIONS_RYTHME if a >= regle), ACTIONS_RYTHME[-1])
                d = decision_deterministe(
                    "rythme", base, ACTIONS_RYTHME, contexte, politique="regles-fixes", version_politique="1"
                )
            try:
                d = exploration.choisir("rythme", hote, d, ACTIONS_RYTHME)
            except Exception:  # noqa: BLE001
                pass
        if d is None or d.point != "rythme":
            return regle
        if self._memoire is not None:
            self._memoire.decision(d, hote)
        return multiplicateur_permis(d.action)

    def _brancher_memoire(self) -> None:
        """Moteur `auto` : il note lui-même une tentative par cran essayé et, règles actives, part du cran conseillé."""
        brancher = getattr(self.moteur, "brancher_memoire", None)
        if brancher is not None:
            brancher(self._memoire, self._cran_conseille if self.regles_actives else None)
        decideur = getattr(self.moteur, "brancher_decideur", None)
        if decideur is not None and (self._decideur is not None or self._exploration is not None):
            decideur(self._decideur, self._faits_de if self.regles_actives else None, self._exploration)

    def _fermer_memoire(self) -> None:
        """Fin de la passe de la mémoire ; les épisodes perdus sont dits (jamais une erreur de la récolte)."""
        producteur, self._memoire = self._memoire, None
        for con in self._lues:
            if con is not None:
                try:
                    con.close()
                except Exception:  # noqa: BLE001
                    pass
        self._lues = (None, None)
        brancher = getattr(self.moteur, "brancher_memoire", None)
        if brancher is not None:
            try:
                brancher(None)
            except Exception:  # noqa: BLE001
                pass
        if producteur is None or producteur.ecrivain is None:
            return
        self._marquer_identite_sensible()  # moteur `auto` : l'identité n'existe qu'une fois son cran ouvert
        try:
            producteur.ecrivain.fin_passe(producteur.passe)
            bilan = producteur.ecrivain.fermer()
            if bilan.perdus or bilan.alertes:
                self._ecran(f"Mémoire des sites : {bilan.perdus} épisode(s) perdu(s) ({'; '.join(bilan.alertes)}).")
        except Exception:  # noqa: BLE001
            pass
