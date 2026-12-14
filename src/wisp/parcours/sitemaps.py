"""Les départs par sitemap : mise en file des adresses, budget partagé par tous les fichiers annoncés, lecture
de chaque fichier et `robots.txt` lu pour ses seules lignes `Sitemap:`.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict
from typing import Any

from ..etat import Etat
from ..hotes import correspond
from ..identite import IdentiteRefusee
from ..perimetre import DestinationRefusee
from ..recettes import (
    SITEMAP_ROBOTS,
    Depart,
)
from ..sentinelle import STATUTS_ALERTE, Alerte, detecter_defi
from ..sitemap import ADRESSES_TOTAL_MAX, OCTETS_MAX, Lecture, filtrer, lire_sitemap, sitemaps_annonces
from ._base import SITEMAP_FACTEUR_PAGES, SITEMAP_PLANCHER, RefusParcours, _SautRefuse
from .options import SANS_ROBOTS, _adresse_du_depart, _chemin_et_requete, _hote, _origine
from .socle import Socle


class _Sitemaps(Socle):
    # ── Départs par sitemap ─────────────────────────────────────────────
    def _empiler_sitemaps(self, etat: Etat, passe: int) -> Alerte | None:
        """Lit le sitemap de chaque départ `sitemap` et met ses adresses en file, avec leur `lastmod`. Un départ lu est
        noté (événement `sitemap`) : une reprise ne relit que ceux qui ne l'étaient pas. Rend l'alerte qui arrête la
        passe (refus du site, ou aucune adresse lisible), sans rien avoir mis en file pour ce départ."""
        lus: dict[int, dict[str, Any]] = {}  # la dernière lecture de chaque départ (une reprise en ajoute une)
        for e in etat.evenements(passe):
            if e["genre"] == "sitemap":
                lus[e["detail"]["depart"]] = e["detail"]
        limite = self._limite_sitemap()
        for i, depart in enumerate(self.recette.depart):
            if depart.sitemap is None:
                continue
            dernier = lus.get(i)
            # Un départ déjà lu n'est relu que s'il avait été borné et que la limite d'aujourd'hui est plus large :
            # la reprise continue le sitemap là où il s'était arrêté (les adresses déjà en file ne sont pas remises).
            if dernier is not None and not (
                (dernier.get("restantes") or 0) > 0 and (limite is None or limite > (dernier.get("bornee_a") or 0))
            ):
                continue
            alerte = self._lire_depart_sitemap(etat, passe, i, depart)
            if alerte is not None:
                return alerte
        return None

    def _limite_sitemap(self) -> int | None:
        """Combien d'adresses d'un sitemap sont mises en file : quelques fois les pages que ce lancement doit lire
        (`--essai`, `--pages-max N`), jamais le sitemap entier pour en lire cinq. Sans `--pages-max` : aucune borne."""
        if self.options.pages_max is None:
            return None
        return max(SITEMAP_PLANCHER, SITEMAP_FACTEUR_PAGES * (self._decalage + self.options.pages_max))

    def _lire_depart_sitemap(self, etat: Etat, passe: int, rang: int, depart: Depart) -> Alerte | None:
        origine = _origine(_adresse_du_depart(depart))
        if depart.sitemap == SITEMAP_ROBOTS:
            sitemaps = list(sitemaps_annonces(self._texte_robots(origine), f"{origine}/robots.txt"))
            cible = f"{origine}/robots.txt"
        else:
            sitemaps = [str(depart.sitemap)]
            cible = sitemaps[0]
        self._alerte_sitemap = None
        requetes_avant = self._requetes_sitemap
        entrees, fichiers, hors_hotes, invalides = [], [], 0, 0
        par_hote_sitemap: Counter[str] = Counter()
        for adresse in sitemaps:
            restant = depart.fichiers_max - len(fichiers)
            budget = ADRESSES_TOTAL_MAX - len(entrees)  # le budget d'adresses est celui de toute la boucle
            if restant <= 0 or budget <= 0:
                break
            lu = lire_sitemap(
                adresse,
                self._lire_fichier_sitemap,
                self._hotes,
                fichiers_max=restant,
                adresses_total_max=budget,
                arret=lambda: self._alerte_sitemap is not None,
            )
            entrees += lu.entrees
            fichiers += lu.fichiers
            hors_hotes += lu.hors_hotes
            par_hote_sitemap.update(lu.hors_hotes_par_hote)
            invalides += lu.invalides
        etat.noter_hors_site_hotes(passe, par_hote_sitemap)
        motifs = [f"{f.adresse} : {f.motif}" for f in fichiers if f.motif]
        for motif in motifs:
            self._ecran(f"Sitemap : {motif}")
        if self._alerte_sitemap is not None:
            return self._alerte_sitemap
        if not entrees and (motifs or not sitemaps):
            raison = "; ".join(motifs) or "robots.txt n'annonce aucun sitemap"
            return Alerte("sitemap", f"aucune adresse lue depuis le sitemap ({raison})", cible)
        filtre = re.compile(depart.filtre) if depart.filtre else None  # regex-recette
        gardees, ecartees = filtrer(entrees, filtre)
        exclues_sans = 0
        if depart.type in self._sans:
            exclues_sans, gardees = len(gardees), []
        limite = self._limite_sitemap()
        restantes = 0
        if limite is not None and len(gardees) > limite:  # le fichier est lu en entier, la file seulement en partie
            restantes, gardees = len(gardees) - limite, gardees[:limite]
        empilement = etat.empiler(
            passe,
            [(e.adresse, depart.type) for e in gardees],
            self._ignores,
            self._plafonds,
            lastmods={e.adresse: e.lastmod for e in gardees if e.lastmod},
            depuis_lastmod=depart.depuis_lastmod,
        )
        detail = {
            "depart": rang,
            "sitemap": cible,
            "fichiers": [asdict(f) for f in fichiers],
            "requetes": self._requetes_sitemap - requetes_avant,
            "adresses_lues": len(entrees),
            "avec_lastmod": sum(1 for e in entrees if e.lastmod),
            "ecartees_par_filtre": ecartees,
            "ecartees_par_sans": exclues_sans,
            "hors_hotes": hors_hotes,
            "invalides": invalides,
            "mises_en_file": empilement.neufs,
            "deja_vues": empilement.deja_vus,
            "exclues_par_plafond": empilement.exclus,
            "depuis_lastmod": depart.depuis_lastmod,
            "bornee_a": limite,  # la file n'a reçu que ces adresses (`--pages-max`) ; None : aucune borne
            "restantes": restantes,  # les adresses du sitemap pas encore mises en file : `reprendre` les lit
        }
        self._evenement(etat, passe, "sitemap", detail)
        self._ecran(
            f"Sitemap {cible} : {len(fichiers)} fichier(s), {len(entrees)} adresse(s) dont {detail['avec_lastmod']} "
            f"avec lastmod, {ecartees} écartée(s) par le filtre, {hors_hotes} d'un autre hôte, "
            f"{empilement.neufs} mise(s) en file"
        )
        return None

    def _texte_robots(self, origine: str) -> str:
        """Le texte du robots.txt de l'origine (lignes `Sitemap:`), lu même quand robots.txt est ignoré."""
        if not self.options.ignorer_robots:
            self._robots_de(origine)
            return self._robots_texte.get(origine, "")
        lecture = self._lecteur_robots().lire(origine)  # le lecteur à part, jamais le moteur : aucune règle appliquée
        resume = self._robots_resume.setdefault(origine, {"respecte": False, "ignore_par": SANS_ROBOTS})
        resume.update(lecture.resume())
        self._noter_sortie_robots()
        return lecture.texte_permis()

    def _lire_fichier_sitemap(self, adresse: str) -> Lecture:
        """Un fichier de sitemap, par le chemin d'une page : hôte de la recette, `robots.txt`, rythme et débit,
        redirections contrôlées une à une. Ce n'est pas une page de récolte (ni comptée dans `pages_max`, ni notée dans
        l'état). Un statut d'alerte ou un défi arrête la passe (`_alerte_sitemap`) ; toute autre panne est un motif."""
        if not correspond(_hote(adresse), self._hotes):
            return Lecture(None, motif="hôte hors de la recette")
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                return Lecture(None, motif="interdit par robots.txt")
            crawl_delay = robots.crawl_delay
        self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        self._requetes_sitemap += 1
        try:
            reponse = self._lire(adresse, OCTETS_MAX + 1)
        except DestinationRefusee as erreur:
            return Lecture(None, motif=f"hors périmètre : {erreur}")
        except _SautRefuse as refus:
            if refus.alerte is None:
                return Lecture(None, motif="redirection interdite par robots.txt")
            self._alerte_sitemap = refus.alerte
            return Lecture(None, motif=refus.alerte.detail)
        except (IdentiteRefusee, RefusParcours):
            raise
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : ce fichier n'est pas lu, la passe continue
            return Lecture(None, motif=f"lecture impossible ({type(erreur).__name__})")
        self._noter_montees()
        corps = reponse.corps if reponse.corps is not None else reponse.html.encode("utf-8")
        if reponse.statut in STATUTS_ALERTE:
            self._alerte_sitemap = Alerte("statut", f"statut {reponse.statut}", adresse, reponse.statut)
        elif not corps.startswith(b"\x1f\x8b"):
            defi = detecter_defi(corps[:200_000].decode("utf-8", "replace"), reponse.entetes)
            if defi is not None:
                self._alerte_sitemap = Alerte("defi", f"page de défi ({defi})", adresse, reponse.statut)
        return Lecture(reponse.statut, corps, tronque=reponse.tronque)
