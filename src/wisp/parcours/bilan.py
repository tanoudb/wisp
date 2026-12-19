"""La fin de la passe : nouveaux essais d'une page (`_lire_une`), progression, bilan (`_conclure`), `resume.json`
(`_resume`, `_bilan_incremental`), contrôle de qualité et exports.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import qualite
from ..etat import Etat
from ..export import FORMAT_CSV, ecrire_exports
from ..hotes import lignes_hors_site
from ..identite import IdentiteRefusee
from ..perimetre import DestinationRefusee
from ..recettes import (
    niveaux_par_collection,
)
from ._base import ATTENTE_APRES_ALERTE_S, NOUVEAUX_ESSAIS, STATUTS_A_RETENTER, RefusParcours, Reponse
from .options import Bilan, _hote, _secondes, lignes_alertes, pages_faites
from .socle import Socle


class _Bilan(Socle):
    def _lire_une(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """Une requête, avec 2 nouveaux essais (attente croissante) sur panne réseau, 500, 502 ou 504, et 2 sur un 429
        ou 503 qui porte `Retry-After` (attente : `max(Retry-After, base × 2^n)`, jamais avant l'échéance)."""
        essai = limites = 0
        hote = _hote(adresse)
        # Le protocole `Moteur` ne dit que ce que tout moteur a ; la recette et le parcours demandent en plus une
        # lecture bornée (`lire_borne`), un POST, des en-têtes, la pénalité du débit (`derniere_penalite`) : le moteur
        # `auto` et le cran `rapide` les ont, et c'est à eux que ces appels vont (voir `_base.Moteur`).
        moteur: Any = self.moteur
        # Mémoire des sites : le moteur `auto` note lui-même chaque cran essayé ; pour les autres, le parcours note
        # chaque requête ici. Ses appels ne lèvent jamais ; ils sont HORS du `try` des nouveaux essais (une panne de la
        # mémoire n'est jamais prise pour une panne réseau).
        memoire = None if getattr(self.moteur, "note_sa_memoire", False) else self._memoire
        while True:
            avant = memoire.avant(adresse, self._cran_memoire) if memoire is not None else None
            try:
                prelue = self._prelues.pop(adresse, None) if essai == 0 and limites == 0 else None
                # l'époque du plafond quand cette lecture a été lancée (une lecture sans avance : l'époque présente)
                self._epoque_de_la_lecture = (
                    self._epoques.pop(adresse, self._epoque) if prelue is not None else self._epoque
                )
                reponse = prelue.result() if prelue is not None else None  # lancée en avance (concurrence)
                if reponse is not None:
                    pass  # seule sa première tentative ; une lecture qui n'est pas partie (None) se fait ci-dessous
                elif corps_post is not None:
                    if entetes and getattr(moteur, "accepte_entetes", False):
                        # les en-têtes de recette partent aussi avec un POST (M3) : mesuré, Viagogo le 18/12
                        reponse = moteur.lire(adresse, corps_post=corps_post, entetes=entetes)
                    else:
                        reponse = moteur.lire(adresse, corps_post=corps_post)
                elif borne is not None:
                    reponse = moteur.lire_borne(adresse, borne)
                elif entetes:
                    reponse = moteur.lire(adresse, conditionnel, entetes=entetes)
                elif conditionnel:
                    reponse = moteur.lire(adresse, conditionnel)
                else:
                    reponse = moteur.lire(adresse)
            except (DestinationRefusee, IdentiteRefusee, RefusParcours):
                raise  # un refus (adresse, identité, moteur absent) n'est pas une panne réseau : on ne le rejoue pas
            except Exception:
                if memoire is not None:
                    memoire.apres(avant, None, None)
                if essai >= NOUVEAUX_ESSAIS or self._identite_tombee() is not None:
                    raise  # une identité tombée (bannie, retirée) ne redemande aucune page, même pour un nouvel essai
            except BaseException:
                if memoire is not None:
                    memoire.interrompue(avant)  # Ctrl-C pendant la requête : tentative sans issue
                raise
            else:
                if getattr(self.moteur, "note_son_debit", False):
                    penalite = moteur.derniere_penalite  # le moteur `auto` a déjà noté chacune de ses requêtes
                else:
                    penalite = self._noter_debit(hote, reponse, memoire, avant)
                if self._refus_recu.is_set() and self._refus_en_avance(reponse):
                    self._refus_recu.clear()  # refus examiné (débit noté) : la barrière des lectures anticipées tombe
                if limites < NOUVEAUX_ESSAIS and self._reprendre_apres_limite(reponse, penalite):
                    limites += 1
                    self._cadence.debit.attendre(hote, self._dormir)
                    continue
                if reponse.statut not in STATUTS_A_RETENTER or essai >= NOUVEAUX_ESSAIS:
                    return reponse
            self._dormir(min(0.5 * 2**essai, 8.0) + self._alea.uniform(0, 0.3))
            essai += 1

    # ── Fin de passe ────────────────────────────────────────────────────
    def _progression(self, lues: int) -> None:
        c = self._etat.compteurs(self._passe)
        enregistrements = ", ".join(f"{n} {nom}" for nom, n in self._etat.nb_enregistrements().items()) or "0"
        alertes = self._etat.alertes_lecture(self._passe, 0)["total"]
        self._ecran(
            f"  pages lues {lues} · {enregistrements} · échecs {c['echecs']} · à faire {c['a_faire']}"
            f" · alertes de lecture {alertes}"
        )

    def _conclure(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> Bilan:
        c = etat.compteurs(passe)
        enregistrements = etat.nb_enregistrements()
        duree = self._horloge() - self._debut
        if self._cloture_partagee:  # récolte partagée : la durée de la passe, pas celle d'une visite (ou de la clôture)
            duree = max(duree, _secondes(etat.passe(passe)["debut"], self._horodatage()))
        dossier_passe = self.dossier / f"passe-{passe:03d}"
        resume = self._resume(etat, passe, statut, arret)
        resume["fichiers"] = self._exporter(etat, dossier_passe, passe, resume)
        resume["csv"] = FORMAT_CSV
        self._ecrire_sorties(dossier_passe, resume)
        par_type = ", ".join(f"{n} {t}" for t, n in etat.faites_par_type(passe).items())
        lignes = ", ".join(f"{n} {nom}" for nom, n in enregistrements.items()) or "aucun enregistrement"
        if statut == "terminee":
            self._ecran(
                f"Terminée : {c['faites']} page{'s' if c['faites'] > 1 else ''} ({par_type}), {lignes}, "
                f"{c['echecs']} échec(s)"
                + (
                    " de lecture (voir echecs.jsonl"
                    + (f" ; {c['fins']} fin(s) déclarée(s) à part" if c["fins"] else "")
                    + ")"
                    if c["echecs"]
                    else ""
                )
                + f", {c['relocalisations']} relocalisation(s), {c['interdites_robots']} interdite(s) par robots.txt, "
                f"durée {duree:.1f} s"
            )
        elif statut == "limitee":
            limite = self._pages_max()
            if self.recette.bornes.pages_max == limite:  # la limite est celle de la recette : seule elle la lève
                relancer = self._commande_reprendre("--recette-modifiee")
                suite = f"relever `bornes.pages_max` dans la recette, puis `{relancer}`"
            else:
                suite = (
                    f"`{self._commande_reprendre()}` (sans limite) "
                    f"ou `{self._commande_reprendre('--pages-max <N>')}` (N pages de plus)"
                )
            self._ecran(
                f"Limite atteinte ({limite} pages lues, échecs compris) : {pages_faites(c['faites'])}, {lignes}, "
                f"{c['a_faire']} à faire. Suite : {suite}"
            )
        elif statut == "budget" and arret:
            self._ecran(
                f"BUDGET : source à son seuil — {arret['detail']}. État gardé : {pages_faites(c['faites'])}, "
                f"{c['a_faire']} à faire."
            )
            self._ecran(
                "Suite : la source suivante (une seule commande multi-source), ou plus tard, la fenêtre du budget "
                "écoulée."
            )
        elif statut == "arretee" and arret and arret.get("signe") == "identites":  # récolte partagée
            self._ecran(f"ARRÊT : {arret['detail']}. État gardé : {pages_faites(c['faites'])}, {c['a_faire']} à faire.")
            relancer = self._commande_reprendre("--identites <nouvelles>")
            self._ecran(f"Suite : `{relancer}` (une identité bannie ne resservira jamais)")
        elif statut == "arretee" and arret:
            self._ecran(f"ARRÊT : signe d'alerte ({arret['detail']}) sur {arret['adresse']} à {arret['quand']}.")
            self._ecran(f"Aucun nouvel essai. État gardé : {pages_faites(c['faites'])}, {c['a_faire']} à faire.")
            self._ecran(f"Reprise conseillée après {ATTENTE_APRES_ALERTE_S // 3600} h : {self._commande_reprendre()}")
        incr = resume["incrementale"]
        if incr["active"]:
            self._ecran(
                f"Incrémental : {incr['pages_relues']} page(s) relue(s), {incr['pages_evitees']} évitée(s) "
                f"dont {incr['pages_inchangees']} inchangée(s) (lastmod), "
                f"{incr['pages_non_modifiees']} page(s) non modifiée(s) (304, ~{incr['octets_evites']} octets évités), "
                f"{incr['pages_nouvelles']} page(s) neuve(s) · {incr['nouveautes']} nouveauté(s), "
                f"{incr['modifies']} modifié(s)"
            )
        for ligne in lignes_alertes(resume["alertes_lecture"]):
            self._ecran(ligne)
        for ligne in lignes_hors_site(resume["hors_site_hotes"]):
            self._ecran(ligne)
        self._ecran(f"Données : {dossier_passe}")
        code = {"terminee": 0, "limitee": 0, "budget": 0, "arretee": 3}.get(statut, 1)
        if code == 0 and (resume.get("qualite") or {}).get("verdict") == qualite.BLOQUE:
            code = 1  # des données non écrites par le contrôle de qualité : jamais un succès silencieux
        if code == 0 and self.options.strict and c["echecs"]:
            code = 1  # `--strict` : une page attendue qui n'a rien rendu n'est pas un succès
        return Bilan(code, statut, passe, arret, resume, dossier_passe)

    def _resume(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> dict[str, Any]:
        # un robots.txt par hôte lu : ceux des sous-domaines lus après le départ sont gardés aussi
        if self._robots_resume:
            etat.enregistrer_robots(passe, {**(etat.passe(passe)["robots"] or {}), **self._robots_resume})
        ligne = etat.passe(passe)
        c = etat.compteurs(passe)
        origines = ligne["robots"] or {}
        premiere = next(iter(origines.values()), None)
        resume: dict[str, Any] = {
            "recette": self.recette.nom,
            "recette_empreinte": ligne["empreinte"],
            "passe": passe,
            "statut": statut,
            "debut": ligne["debut"],
            "fin": ligne["fin"],
            "moteur": ligne["moteur"],
            "autorisation": self.recette.autorisation or "aucune (hôtes locaux)",
            "godmode": self.options.godmode,
            "strict": self.options.strict,
            "robots": premiere,
            "tranche": self.options.tranche,
            "bornes": {"pages_max": self._pages_max(), "par_type": self.recette.bornes.par_type},
            "sans": list(self.options.sans),
            "pages": {
                "faites": c["faites"],
                "echecs": c["echecs"],
                "fins": c["fins"],
                "interdites_robots": c["interdites_robots"],
                "hors_site": c["hors_site"],
                "anormales": c["anormales"],
                "introuvables": c["introuvables"],
                "liens_exclus": c["liens_exclus"],
                "evitees": c["evitees"],
                "a_faire": c["a_faire"],
                "par_type": etat.faites_par_type(passe),
            },
            "enregistrements": etat.nb_enregistrements(),
            "incrementale": self._bilan_incremental(etat, passe, c["lues"]),
            "relocalisations": c["relocalisations"],
            "defis": {
                **{
                    "resoudre": self.reglage_defis.resoudre,
                    "intervention_humaine": self.reglage_defis.humain,
                    "attente_humain_s": self.reglage_defis.attente_humain_s,
                },
                "pauses_humaines": list(self._pauses_humaines),
            },
            "porte_entree": self._porte,
            "porte_repassages": self._bilan_repassages(),
            "debit": self._cadence.debit.bilan(),
            "alertes_lecture": etat.alertes_lecture(passe),
            "hotes": list(self.recette.hotes),
            "hotes_en_plus": list(self.options.hotes_en_plus),
            "hors_site_hotes": etat.hors_site_par_hote(passe),
            "arret": arret,
            # Ce que CE lancement a demandé (une visite d'une récolte qui dure) : pages de la passe lues (échecs
            # compris), échecs, relectures de la lecture humaine. Passe neuve : les compteurs de la passe.
            "lancement": {
                "pages": c["lues"] - self._lues_debut,
                "echecs": c["echecs"] - self._echecs_debut,
                "relectures": len(self._relectures),
            },
        }
        resume["memoire"] = {
            "active": self.options.memoire,
            "sensible": self.options.sensible,
            "cerveau": self.regles_actives,
            "multiplicateur_rythme_max": self._multiplicateur_max,
        }
        bilan_escalade = getattr(self.moteur, "bilan_escalade", None)
        if bilan_escalade is not None:  # moteur `auto` : le cran atteint, les montées et leur motif
            resume["escalade"] = bilan_escalade()
        chargements = getattr(self.moteur, "chargements", None)
        if chargements:  # moteur `navigateur` : ce que le défilement ou le bouton « voir plus » a chargé, page par page
            resume["chargements"] = list(chargements)
        attentes = getattr(self.moteur, "attentes", None)
        if attentes:  # moteur `navigateur` : le `attendre` du type de page, présent ou non, page par page
            resume["attentes"] = list(attentes)
        if self._plan is not None:
            resume["lecture_humaine"] = {
                "relectures": len(self._relectures),
                "pages": self._relectures,
                "attente_s": round(self._pause_totale, 1),
            }
        sitemaps = [e["detail"] for e in etat.evenements(passe) if e["genre"] == "sitemap"]
        if sitemaps:  # départs par sitemap : fichiers lus, adresses trouvées, écartées, mises en file
            resume["sitemaps"] = {"requetes": sum(d["requetes"] for d in sitemaps), "departs": sitemaps}
        if len(origines) > 1:
            resume["robots_origines"] = origines
        if (ligne["options"] or {}).get("partagee"):  # récolte partagée : chaque identité, son état et ses pages
            from ..gestionnaire import decrire_identites  # le gestionnaire importe ce module

            resume.update(decrire_identites(etat, passe, ligne["options"]))  # `identites` et `renouvellement`
        return resume

    def _bilan_incremental(self, etat: Etat, passe: int, lues: int) -> dict[str, Any]:
        """Ce que la passe a relu, évité, trouvé de neuf ou de changé (`active` : la passe s'appuie sur les
        précédentes ; faux à la première passe et avec --tout-refaire)."""
        relues = etat.pages_relues(passe, self._base)
        nouveautes = etat.nouveautes(passe)
        non_modifiees, octets_evites = etat.pages_non_modifiees(passe)
        return {
            "active": self._incrementale,
            "pages_relues": relues,
            "pages_evitees": etat.compteurs(passe)["evitees"],
            "pages_inchangees": etat.compteurs(passe)["inchangees"],
            "pages_non_modifiees": non_modifiees,  # le serveur a répondu 304 : rien n'a été retéléchargé
            "octets_evites": octets_evites,  # taille de leur dernière lecture (estimation)
            "pages_nouvelles": lues - relues,
            "nouveautes": sum(1 for n in nouveautes if n["_changement"] == "nouveau"),
            "modifies": sum(1 for n in nouveautes if n["_changement"] == "modifie"),
        }

    def _exporter(self, etat: Etat, dossier_passe: Path, passe: int, resume: dict[str, Any]) -> list[str]:
        """Contrôle de qualité (`qualite.py`) puis exports. `rapport.md` et `qualite.csv` sont toujours écrits. Verdict
        BLOQUÉ : les fichiers de données ne sont pas écrits (elles restent dans l'état, reprenables). Sinon, les lignes
        retenues (doublons retirés, valeurs douteuses mises de côté) sont écrites. `resume["qualite"]` : le verdict et
        les chiffres."""
        specs = qualite.specs_de_recette(self.recette)
        niveaux = niveaux_par_collection(self.recette)
        collections: dict[str, list[dict[str, Any]]] = {}
        attente: set[tuple[str, str]] = set()
        for nom in etat.collections():
            if nom not in specs:
                continue
            if nom in niveaux:  # liste puis fiche : une ligne dont la fiche reste à lire n'est ni écrite ni jugée
                collections[nom], cles = etat.separer_en_attente(nom, niveaux[nom], passe, self._ignores)
                attente |= {(nom, cle) for cle in cles}
            else:
                collections[nom] = etat.enregistrements(nom)
        controle = qualite.controler(
            collections,
            specs,
            hotes=tuple(self.recette.hotes),
            precedent=qualite.volumes_precedents(self.dossier, passe),
            echecs=etat.echecs_lecture(passe),
        )
        controle.en_attente = {nom: sum(1 for c, _ in attente if c == nom) for nom in sorted({c for c, _ in attente})}
        resume["qualite"] = controle.resume()
        if controle.en_attente:
            resume["en_attente"] = controle.en_attente
        fichiers = qualite.ecrire_rapport(controle, dossier_passe, self.recette.nom, passe)
        fichiers += qualite.ecrire_echecs(controle, dossier_passe)  # la trace des pages qui n'ont rien rendu
        if controle.verdict == qualite.BLOQUE:
            self._ecran(f"Qualité : BLOQUÉ, données non écrites ({'; '.join(controle.bloquants)}). Voir rapport.md.")
            return sorted(fichiers)
        if controle.alertes:
            self._ecran(f"Qualité : {controle.verdict} ({len(controle.alertes)} avertissement(s)). Voir rapport.md.")
        if controle.en_attente:
            self._ecran(f"{controle.phrase_en_attente()} (`reprendre` les lit) : leurs lignes ne sont pas écrites.")
        return sorted(fichiers + ecrire_exports(etat, dossier_passe, passe, controle.retenues, attente))

    def _ecrire_sorties(self, dossier_passe: Path, resume: Mapping[str, Any]) -> None:
        dossier_passe.mkdir(parents=True, exist_ok=True)
        (dossier_passe / "resume.json").write_text(
            json.dumps(resume, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
