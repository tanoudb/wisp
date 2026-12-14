"""Le lot de pages lues en parallèle : largeur, plafond d'un hôte (429 gelé, retenu par la mémoire), lecture
d'avance, rendu du lot et fin d'une visite partagée.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

from ..devinette import deviner_la_suite, valeur_du_parametre
from ..etat import Etat, Page
from ..export import FORMAT_CSV
from ..hotes import correspond, lignes_hors_site
from ..recettes import (
    chemin_et_parametres,
)
from ..sentinelle import Alerte
from ._base import LECTURE_AVANCE_MAX, RefusParcours, Reponse
from .options import SIGNE_REFUS_EXPLICITE, Bilan, _chemin_et_requete, _hote, pages_faites
from .socle import Socle


class _Lot(Socle):
    def _prochaine_du_lot(self) -> Page:
        """La page du lot dont la lecture est finie (la plus ancienne d'abord) ; si aucune ne l'est, on attend
        la première qui finit. Une lecture lente (une page qui traîne, une connexion à refaire) ne retient donc jamais
        les autres pages du lot. Une page dont aucune lecture n'est partie est prise telle quelle (lue plus tard, comme
        sans concurrence)."""
        while True:
            for i, page in enumerate(self._lot):
                futur = self._prelues.get(page.adresse)
                if futur is None or futur.done():
                    del self._lot[i]
                    return page
            wait([self._prelues[p.adresse] for p in self._lot], return_when=FIRST_COMPLETED)

    # ── Concurrence (`concurrence` de la recette) ───────────────────────
    def _largeur_voulue(self) -> int:
        """Combien de pages lire à la fois : la clé de la recette (1 par défaut). Seul le moteur http sait lire de
        plusieurs fils ; la lecture humaine (une page à la fois, à la durée d'un visiteur) et la porte d'entrée (une
        première page lue seule) n'y vont pas."""
        voulue = self.recette.concurrence
        if voulue > 1 and not getattr(self.moteur, "lecture_parallele", False):
            raise RefusParcours("concurrence : plusieurs pages à la fois demande le moteur http")
        if self._plan is not None or self.recette.porte_entree is not None or self._identite_partage is not None:
            return 1
        if voulue > 1:
            voulue = min(voulue, self._plafond_retenu() or voulue)  # jamais plus que le `N` de la recette
        self._largeur_depart = voulue
        return voulue

    # ── Plafond de l'hôte (appris au 429, gelé, retenu par la mémoire) ───
    def _partition_memoire(self, hote: str) -> str:
        from ..memoire.producteur import source_par_defaut
        from ..memoire.schema import PARTITION, SOURCES

        source = self.options.source if self.options.source in SOURCES else source_par_defaut(hote)
        return PARTITION[source]

    def _plafond_retenu(self) -> int | None:
        """Le plus bas plafond que la mémoire retient pour les hôtes de départ de la recette (None : aucun). Une mémoire
        illisible, ou coupée (`--sans-memoire`), ne retient rien."""
        if not self.options.memoire:
            return None
        from .. import memoire as memoire_des_sites
        from ..memoire import base as base_memoire
        from ..memoire import plafonds

        chemins = memoire_des_sites.chemins(self.options.sensible)
        trouves: list[int] = []
        for chemin in (chemins.partagee, chemins.privee):
            if chemin is None or not chemin.exists():
                continue
            try:
                con = base_memoire.ouvrir(chemin, lecture_seule=True)
            except Exception:  # noqa: BLE001 — une mémoire illisible ne retient rien
                continue
            try:
                for hote in {_hote(d.url) for d in self.recette.depart if d.url is not None}:
                    plafond = plafonds.lire(con, hote, self._partition_memoire(hote), self.empreinte, self._murale())
                    if plafond is not None:
                        trouves.append(plafond)
            finally:
                con.close()
        return min(trouves) if trouves else None

    def _reduire_le_plafond(self, hote: str) -> None:
        """Un 429 ou 503 : le plafond est divisé par deux (au moins 1), puis **gelé** : aucune remontée, jamais de
        sonde. Les refus d'une même rafale (lectures lancées avant la division) comptent pour un seul. Le niveau est
        retenu."""
        if self._epoque_de_la_lecture != self._epoque or self._largeur <= 1:
            return
        self._epoque += 1
        self._largeur = max(1, self._largeur // 2)
        if self._largeur_depart > 1 and self.options.memoire:
            self._retenir_le_plafond(hote, self._largeur)

    def _retenir_le_plafond(self, hote: str, plafond: int) -> None:
        from .. import memoire as memoire_des_sites
        from ..memoire import plafonds

        try:
            chemins = memoire_des_sites.chemins(self.options.sensible)
            plafonds.retenir(
                chemins.privee or chemins.partagee, hote, self._partition_memoire(hote), self.empreinte, plafond,
                self._murale(),
            )  # fmt: skip
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            pass

    def _remplir_lot(self, restant: int | None) -> None:
        """Complète le lot jusqu'à `_largeur` pages en lecture et lance la lecture de chacune des nouvelles. Une place
        libérée est reprise tout de suite : une lecture lente ne retient pas les autres (un lot qui attendrait sa plus
        lente avant le suivant rendrait le quart du débit du réseau). Le départ de chaque requête passe par la cadence
        de la recette (délai, plafond par heure, attente d'un 429) : la concurrence recouvre les durées de réponse, elle
        n'accélère jamais le rythme que la recette fixe. `restant` : pages encore permises par la limite, celles du
        lot déjà comptées."""
        en_cours = len(self._lot)
        place = self._largeur - en_cours
        if restant is not None:
            place = min(place, restant - en_cours)
        if not self._lot:
            place = max(place, 1)
        for _ in range(place):
            page = self._etat.prochaine(self._passe)
            if page is None:
                break
            self._lot.append(page)
            self._lancer_la_lecture(page)

    def _lancer_la_lecture(self, page: Page) -> None:
        """Lance dans un fil la lecture d'une page qui sera lue telle quelle (GET simple, hôte et robots permis) ; toute
        autre page est lue plus tard, comme sans concurrence."""
        self._lancer_la_lecture_de(page.adresse, page.type)

    def _lancer_la_lecture_de(self, adresse: str, type_page: str) -> bool:
        """Le même départ pour une adresse et son type. Rend vrai si la lecture est partie."""
        if adresse in self._prelues:
            return True  # déjà demandée d'avance : jamais une seconde fois
        if (
            self._incrementale
            or self.recette.pages[type_page].post is not None
            or not correspond(_hote(adresse), self._hotes)
        ):
            return False
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                return False
            crawl_delay = robots.crawl_delay
        entetes = self._entetes_de(
            type_page
        )  # relevés une fois, ici dans le fil principal ; jamais dans un fil de lecture
        self._ralentir_selon_les_faits(adresse)
        self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        if self._refus_recu.is_set():
            return False  # un refus est arrivé pendant l'attente : la page sera lue plus tard, après examen du refus
        if self._fils is None:
            self._fils = ThreadPoolExecutor(max_workers=self._largeur, thread_name_prefix="wisp-lecture")
        self._epoques[adresse] = self._epoque
        self._prelues[adresse] = self._fils.submit(self._lire_en_avance, adresse, entetes)
        return True

    def _deviner_la_suite(self, page: Page, liens: Sequence[tuple[str, str]], suites_max: Mapping[str, int]) -> None:
        """Lecture d'avance des pages d'après. Quand la page suivante que le site annonce suit un modèle évident (un
        seul numéro qui avance : `devinette.deviner_la_suite`), les pages encore d'après sont demandées tout de
        suite, dans le rythme et le Crawl-delay, au plus `LECTURE_AVANCE_MAX` et jamais plus que la fenêtre. Ce ne
        sont que des lectures d'avance : aucune n'entre dans la récolte tant qu'un vrai lien ne la désigne, et une
        réponse jamais réclamée est jetée. Jamais au-delà de la dernière page que la réponse annonce, ni de la limite
        de pages."""
        if self._largeur <= 1 or self._incrementale or self._refus_recu.is_set():
            return
        regle = next((r.suite for r in self.recette.pages[page.type].suivre if r.suite is not None), None)
        pas = regle.pas if regle is not None else 1
        combien = min(LECTURE_AVANCE_MAX, self._largeur - 1)
        if self._restant is not None:
            combien = min(combien, self._restant - 2)  # la page en cours et la suivante sont déjà comptées
        if combien < 1:
            return
        for adresse, type_page in liens:
            if type_page != page.type or adresse == page.adresse:
                continue
            for devinee in deviner_la_suite(page.adresse, adresse, combien, pas):
                if regle is not None and regle.parametre in suites_max:
                    valeur = valeur_du_parametre(devinee, regle.parametre)
                    if valeur is None or valeur > suites_max[regle.parametre]:
                        break
                cible = chemin_et_parametres(devinee, self._ignores)
                if re.search(self.recette.pages[page.type].url, cible) is None:
                    break
                en_vol = sum(1 for futur in self._prelues.values() if not futur.done())
                if devinee in self._prelues or en_vol >= self._largeur:
                    continue
                self._lancer_la_lecture_de(devinee, page.type)

    def _lire_en_avance(self, adresse: str, entetes: Mapping[str, str] | None = None) -> Reponse | None:
        """Dans le fil de lecture : ne part pas si un refus a été reçu (rend None : la page sera lue normalement) ; pose
        la barrière dès qu'une réponse est un refus, sans attendre que le fil principal l'examine."""
        if self._refus_recu.is_set():
            return None
        # Les en-têtes ne sont pas au protocole `Moteur` : le moteur `auto` et le cran `rapide` les reçoivent.
        moteur: Any = self.moteur
        reponse = moteur.lire(adresse, entetes=entetes) if entetes else moteur.lire(adresse)
        if self._refus_en_avance(reponse):
            self._refus_recu.set()
        return reponse

    def _rendre_le_lot(self) -> None:
        """Fin de boucle : les pages prises en avance et non lues repartent en file ; les lectures en route sont
        attendues (le moteur se ferme après)."""
        for futur in self._prelues.values():
            futur.cancel()
        self._refus_recu.clear()
        if self._fils is not None:
            self._fils.shutdown(wait=True)
            self._fils = None
        self._prelues.clear()
        while self._lot:
            self._etat.rendre(self._lot.popleft())

    def _file_vide(self) -> str:
        """Plus rien à prendre. Seul : la passe est terminée. Récolte partagée : terminée si plus aucune page n'est à
        faire ni en cours (cette visite la termine), `finie` si une autre identité vient de la terminer, `attente` si
        d'autres identités tiennent encore des pages (elles peuvent revenir en file, ou en ajouter)."""
        if self._identite_partage is None:
            return "terminee"
        if self._etat.terminer_si_finie(self._passe, self._horodatage()):
            return "terminee"
        return "finie" if self._etat.passe(self._passe)["statut"] == "terminee" else "attente"

    def _limite_atteinte(self) -> str:
        """Limite de pages atteinte. Récolte partagée : si plus rien n'est à faire, cette visite termine la passe ; si
        c'est la borne de la recette (toute la récolte), la passe est notée `limitee` : aucune identité n'ira plus
        loin."""
        if self._identite_partage is None:
            return "limitee"
        if self._etat.terminer_si_finie(self._passe, self._horodatage()):
            return "terminee"
        if self._borne_partagee_atteinte() and self._etat.passe(self._passe)["statut"] != "limitee":
            self._etat.terminer_passe(self._passe, "limitee", None, self._horodatage())
        return "limitee"

    def _identite_tombee(self) -> str | None:
        """Récolte partagée : pourquoi l'identité de cette visite ne peut plus servir (bannie, retirée), ou None. Une
        page lue par une identité qui tombe n'est jamais un échec de la page : elle revient en file."""
        if self._identite_partage is None:
            return None
        from ..identite import lire_etat

        donnees = lire_etat(self._identite_partage) or {}
        if donnees.get("etat") in ("banni", "retiree"):
            return f"identité {self._identite_partage} {donnees['etat']} : {donnees.get('raison', '')}"
        return None

    def _noter_rendue(self, page: Page, alerte: Alerte | None) -> None:
        """Récolte partagée : la page que tenait l'identité est revenue en file sans être lue (elle tombe, ou la visite
        est interrompue) ; une autre identité la lira. Tracé (événement `rendue`)."""
        if self._identite_partage is None:
            return
        detail = {"adresse": page.adresse, "type": page.type, "signe": alerte.signe if alerte else "interruption"}
        self._evenement(self._etat, self._passe, "rendue", detail)

    def _finir_visite_partagee(
        self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None, *, travail_fini: bool = False
    ) -> Bilan:
        """Fin d'une visite d'une récolte partagée : la visite est notée (`visites_identites`), la passe n'est jamais
        notée `arretee` par une identité ; seule la visite qui a fini la passe écrit les exports et `resume.json`."""
        nom = self._identite_partage
        assert nom is not None
        etat.rendre_de(passe, nom)
        if arret:
            self._evenement(etat, passe, "arret", arret)
        a_moi = etat.pages_par_identite(passe).get(nom, {"lues": 0, "echecs": 0})
        lancement = {
            "pages": a_moi["lues"] - self._lues_identite_debut[0],
            "echecs": a_moi["echecs"] - self._lues_identite_debut[1],
            "relectures": len(self._relectures),
        }
        etat.noter_visite(
            passe, nom, debut=self._debut_visite, fin=self._horodatage(), pages=lancement["pages"], statut=statut,
            arret=arret,
        )  # fmt: skip
        a_faire, en_cours = etat.pages_restantes(passe)
        resume = self._resume(etat, passe, statut, arret)
        resume.update(
            identite=nom,
            lancement=lancement,
            passe_statut=etat.passe(passe)["statut"],
            travail_fini=travail_fini
            or statut in ("terminee", "finie")
            or (arret or {}).get("signe") == SIGNE_REFUS_EXPLICITE  # l'hôte a refusé : plus rien à faire pour personne
            or self._borne_partagee_atteinte(),
            file={"a_faire": a_faire, "en_cours": en_cours, "en_cours_par_identite": etat.en_cours_par_identite(passe)},
        )
        dossier_passe = self.dossier / f"passe-{passe:03d}"
        if arret:
            self._ecran(
                f"ARRÊT de l'identité {nom} : signe d'alerte ({arret['detail']}) sur {arret['adresse']}. Aucun nouvel "
                "essai, aucune page de plus ; sa page revient en file, les autres identités continuent."
            )
        self._ecran(
            f"Visite de {nom} : {pages_faites(lancement['pages'])} ({statut}) · file : {a_faire} à faire, "
            f"{en_cours} en cours"
        )
        if statut == "terminee":
            resume["fichiers"] = self._exporter(etat, dossier_passe, passe, resume)
            resume["csv"] = FORMAT_CSV
            self._ecrire_sorties(dossier_passe, resume)
            c = etat.compteurs(passe)
            self._ecran(
                f"Récolte terminée : {pages_faites(c['faites'])}, {c['echecs']} échec(s) de lecture"
                + (", voir echecs.jsonl" if c["echecs"] else "")
                + f". Données : {dossier_passe}"
            )
            for ligne in lignes_hors_site(resume["hors_site_hotes"]):
                self._ecran(ligne)
        code = {"terminee": 0, "limitee": 0, "attente": 0, "finie": 0, "arretee": 3}.get(statut, 1)
        if code == 0 and self.options.strict and resume["pages"]["echecs"]:
            code = 1  # `--strict` : une page attendue qui n'a rien rendu n'est pas un succès
        return Bilan(code, statut, passe, arret, resume, dossier_passe)
