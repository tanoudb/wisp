"""Les requêtes HTTP d'une page : cache conditionnel (ETag, Last-Modified), 304, corps JSON d'un POST, en-têtes
de recette, redirections suivies une à une, débit de l'hôte et relance après `Retry-After`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlsplit, urlunsplit

from ..blocage import juger
from ..entetes import relever, source_de, valeur_valide
from ..etat import Page
from ..gardes import refus_explicite
from ..hotes import correspond
from ..memoire.producteur import Producteur
from ..recettes import (
    ReleveEntete,
    corps_avec_valeur,
)
from ..rythme import STATUTS_LIMITE
from ..sentinelle import Alerte
from ._base import REDIRECTIONS, REDIRECTIONS_MAX, RefusParcours, Reponse, _SautRefuse
from .options import _chemin_et_requete, _est_un_refus, _hote, _valider
from .socle import Socle


class _Http(Socle):
    # ── Cache conditionnel (ETag, Last-Modified) ────────────────────────
    def _conditionnel_de(
        self, page: Page, changement: bool | None
    ) -> tuple[dict[str, str] | None, tuple[str | None, str | None, int | None] | None]:
        """(en-têtes à envoyer, validateurs de la dernière lecture) pour relire `page` : `If-None-Match` avec son ETag,
        `If-Modified-Since` avec son Last-Modified. `(None, None)` : lecture ordinaire (mécanisme coupé par la recette
        ou `--sans-cache`, moteur qui ne sait pas, première passe ou `--tout-refaire`, page jamais lue ou sans
        validateur, sitemap qui dit qu'elle a changé, première page d'une récolte à porte d'entrée)."""
        if (
            not self.recette.conditionnel
            or self.options.sans_cache
            or not getattr(self.moteur, "accepte_conditionnel", False)
            or not self._incrementale
            or changement is True
            or (self._premiere_page and self.recette.porte_entree is not None)
        ):
            return None, None
        anciens = self._etat.validateurs(page.canon, self._base, self._passe)
        if anciens is None:
            return None, None
        etag, modifiee, _ = anciens
        entetes = {}
        if etag:
            entetes["If-None-Match"] = etag
        if modifiee:
            entetes["If-Modified-Since"] = modifiee
        return entetes, anciens

    def _page_non_modifiee(
        self,
        page: Page,
        reponse: Reponse,
        gardes: Sequence[tuple[str, str]],
        anciens: tuple[str | None, str | None, int | None],
        debut: float,
    ) -> Alerte | None:
        """Le serveur a répondu 304 : la page est lue avec succès (décision « ok », statut 304), ses enregistrements
        restent ceux déjà connus, et ses liens à suivre sont ceux de sa dernière lecture (`Etat.liens_gardes`),
        filtrés comme à la lecture (hôtes de la recette, `--sans`). Jamais une alerte : un 304 n'est pas un refus."""
        liens: list[tuple[str, str]] = []
        hors_site = exclus = 0
        par_hote: Counter[str] = Counter()
        for adresse, type_page in gardes:
            if not correspond(_hote(adresse), self._hotes):
                hors_site += 1
                par_hote[_hote(adresse)] += 1
            elif type_page in self._sans:
                exclus += 1
            else:
                liens.append((adresse, type_page))
        etag, modifiee, octets = anciens
        self._etat.terminer_page(
            page,
            etat="faite",
            statut=304,
            decision="ok",
            quand=self._horodatage(),
            duree_chargement_ms=reponse.duree_ms,
            duree_totale_ms=(self._horloge() - debut) * 1000,
            liens=liens,
            ignores=self._ignores,
            plafonds=self._plafonds,
            hors_site=hors_site,
            exclus=exclus,
            etag=_valider(reponse.entetes, "etag") or etag,  # un 304 peut renouveler le validateur
            last_modified=_valider(reponse.entetes, "last-modified") or modifiee,
            octets=octets,
            profondeur_max=self.recette.bornes.profondeur,
        )
        self._etat.noter_hors_site_hotes(self._passe, par_hote)
        return self._sentinelle.noter(page.type, "ok", page.adresse)

    def _corps_post_de(self, type_page: str, adresse: str) -> tuple[Any | None, str]:
        """Le corps JSON que la recette écrit pour l'API en POST de ce type de page, avec l'adresse à demander ;
        (None, adresse) pour une lecture en GET, comme toujours : jamais un POST deviné. `post: {}` (sans corps) :
        `""` est rendu, le POST part sans corps (`""` n'est jamais un corps JSON). Un moteur qui ne sait pas
        rappeler une API est refusé. Avec `post.variable`, la valeur du paramètre virtuel de l'adresse est écrite
        dans le corps, et ce paramètre est retiré de l'adresse demandée : le site ne le voit jamais."""
        post = self.recette.pages[type_page].post
        if post is None:
            return None, adresse
        if not getattr(self.moteur, "accepte_post", False):
            raise RefusParcours("post (API en POST JSON) demande le moteur http ou auto")
        corps = post.corps if post.corps is not None else ""
        variable = post.variable
        if variable is None:
            return corps, adresse
        assert isinstance(post.corps, dict)  # `variable` exige un corps objet (Recette)
        morceaux = urlsplit(adresse)
        parametres = parse_qsl(morceaux.query, keep_blank_values=True)
        valeur = next((v for k, v in parametres if k == variable.parametre), None)
        if valeur is None:
            return corps, adresse  # première page : le corps de la recette, tel qu'écrit
        gardes = [(k, v) for k, v in parametres if k != variable.parametre]
        reelle = urlunsplit(morceaux._replace(query=urlencode(gardes), fragment=""))
        return corps_avec_valeur(post.corps, variable, valeur), reelle

    def _ouvrir_le_moteur(self) -> None:
        """Ouvre le moteur et lui dit les statuts de fin de la recette (sinon il les lirait comme un refus)."""
        self.moteur.ouvrir()
        regler = getattr(self.moteur, "regler_statuts_de_fin", None)
        if self._fins and regler is not None:
            regler(self._fins)

    def _refus_en_avance(self, reponse: Reponse) -> bool:
        """`_est_un_refus`, sauf pour un statut que la recette lit comme « plus de page » (`statuts_de_fin`)."""
        if reponse.statut in self._fins and not refus_explicite(reponse.statut, reponse.entetes, reponse.html):
            return False
        return _est_un_refus(reponse)

    def _entetes_de(self, type_page: str) -> dict[str, str]:
        """Les en-têtes de recette de ce type de page, valeurs prêtes à partir : les fixes telles qu'écrites, les
        relevés sur la page de départ (une lecture, avec robots.txt et cadence, une fois par passe). Vide sans
        `entetes`. Un moteur qui ne sait pas les envoyer, ou une source introuvable, arrête la passe avant toute page
        lue."""
        voulus = self.recette.pages[type_page].entetes
        if not voulus:
            return {}
        if type_page in self._entetes_passe:
            return self._entetes_passe[type_page]
        if not getattr(self.moteur, "accepte_entetes", False):
            raise RefusParcours("entetes (en-têtes de recette) demande le moteur http ou auto")
        resolus: dict[str, str] = {}
        pages: dict[str, Reponse] = {}
        for nom, contenu in voulus.items():
            if not isinstance(contenu, ReleveEntete):
                resolus[nom] = contenu
                continue
            depart = self._depart_des_entetes(contenu)
            if depart not in pages:
                pages[depart] = self._lire_la_page_de_depart(depart)
            lire_cookies = getattr(self.moteur, "cookies", None)
            valeur = relever(contenu, pages[depart].html, lire_cookies() if lire_cookies else [])
            if valeur is None or valeur_valide(valeur) is None:
                raise RefusParcours(
                    f"en-tête « {nom} » : introuvable sur la page de départ {depart} ({source_de(contenu)}) ; "
                    "la page a changé, ou la source est à refaire"
                )
            resolus[nom] = valeur
        self._entetes_passe[type_page] = resolus
        return resolus

    def _depart_des_entetes(self, releve: ReleveEntete) -> str:
        """L'adresse de la page où un en-tête se relève : celle que la recette donne, sinon le premier départ du type
        `page`, sinon le premier départ."""
        if releve.adresse is not None:
            return releve.adresse
        departs = [d for d in self.recette.depart if d.url is not None]
        voulus = [d for d in departs if releve.page is None or d.type == releve.page]
        if not voulus:
            raise RefusParcours(f"entetes : aucun départ de type « {releve.page} » où relever l'en-tête")
        return voulus[0].url or ""

    def _lire_la_page_de_depart(self, adresse: str) -> Reponse:
        """Lit la page de départ d'un jeton, comme toute page : périmètre, robots.txt, cadence. Une page déjà en
        mémoire (lue par le profil ou l'essai) ne repart pas vers le site."""
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                raise RefusParcours(f"en-tête relevé sur {adresse} : page interdite par robots.txt")
            crawl_delay = robots.crawl_delay
        else:
            crawl_delay = None
        en_memoire = getattr(self.moteur, "en_memoire", None)
        if not (en_memoire is not None and en_memoire(adresse)):
            self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        reponse = self._lire(adresse)
        if reponse.statut is None or not 200 <= reponse.statut < 300:
            raise RefusParcours(f"en-tête relevé sur {adresse} : la page répond {reponse.statut}")
        return reponse

    def _lire(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """Lit une page. Les redirections sont suivies une à une, chacune contrôlée AVANT d'être demandée. `borne` :
        lire le corps en octets bruts, jamais au-delà (fichier de sitemap : `Moteur.lire_borne`). `conditionnel` : les
        en-têtes `If-None-Match` / `If-Modified-Since` (le serveur peut répondre 304). `entetes` : les en-têtes de
        recette du type de page."""
        courante = adresse
        for saut in range(REDIRECTIONS_MAX + 1):
            reponse = self._lire_une(courante, borne, conditionnel, corps_post, entetes)
            if corps_post is not None and reponse.statut in REDIRECTIONS:
                return reponse  # une redirection d'un POST n'est pas suivie : la page est notée telle qu'elle est
            if reponse.statut not in REDIRECTIONS or not reponse.location:
                # Un navigateur suit lui-même les redirections : son adresse finale est la vraie. Si elle sort des hôtes
                # de la recette, c'est une redirection vers un autre hôte, même avec un statut 200.
                if reponse.adresse_finale:
                    morceaux = urlsplit(reponse.adresse_finale)
                    if morceaux.scheme not in ("http", "https") or not correspond(
                        _hote(reponse.adresse_finale), self._hotes
                    ):
                        hote = _hote(reponse.adresse_finale) or reponse.adresse_finale
                        raise _SautRefuse(Alerte("hors_site", f"redirection vers un autre hôte : {hote}", adresse))
                else:
                    reponse.adresse_finale = courante
                return reponse
            if saut == REDIRECTIONS_MAX:
                raise _SautRefuse(Alerte("hors_motif", f"plus de {REDIRECTIONS_MAX} redirections de suite", adresse))
            courante = self._autoriser_saut(urldefrag(urljoin(courante, reponse.location))[0], adresse)
        raise AssertionError("inatteignable")  # pragma: no cover

    def _autoriser_saut(self, cible: str, adresse: str) -> str:
        """Hôte dans la recette, puis robots.txt de l'origine ; le périmètre est vérifié par le moteur à la demande."""
        morceaux = urlsplit(cible)
        if morceaux.scheme not in ("http", "https") or not correspond(_hote(cible), self._hotes):
            hote = _hote(cible) or cible
            raise _SautRefuse(Alerte("hors_site", f"redirection vers un autre hôte : {hote}", adresse))
        if not self.options.ignorer_robots and not self._robots_de(cible).permis(_chemin_et_requete(cible)):
            raise _SautRefuse(None)
        return cible

    def _noter_debit(self, hote: str, reponse: Reponse, memoire: Producteur | None = None, avant: Any = None):
        """Note la réponse dans l'état de débit de l'hôte (statut, `Retry-After`, latence, verdict limite ou bloque),
        et la tentative dans la mémoire des sites (le même verdict : aucun jugement de plus)."""
        verdict = juger(reponse.statut, reponse.entetes, reponse.html)
        if reponse.statut in STATUTS_LIMITE or verdict.etat == "limite":
            self._reduire_le_plafond(hote)  # le site demande de ralentir : moitié moins de pages ensemble, gelé
        elif verdict.etat == "bloque" and not (
            reponse.statut in self._fins and not refus_explicite(reponse.statut, reponse.entetes, reponse.html)
        ):
            self._largeur = 1  # un refus n'est pas une limite de débit : une page à la fois, jusqu'à la fin de la passe
        if memoire is not None:
            memoire.apres(avant, verdict, reponse)
        return self._cadence.debit.noter(hote, reponse.statut, reponse.entetes, reponse.duree_ms / 1000, verdict.etat)

    def _reprendre_apres_limite(self, reponse: Reponse, penalite) -> bool:
        """Faut-il attendre l'échéance du serveur et relire ? Seulement pour un 429 ou 503 qui dit quand revenir
        (`Retry-After`), une attente raisonnable, un moteur qui ne retente pas lui-même (une seule couche possède les
        429) et qui n'est pas une identité qui revient (elle ne réessaie jamais : un 429 n'est pas relancé)."""
        return (
            penalite is not None
            and reponse.statut in STATUTS_LIMITE
            and any(str(k).lower() == "retry-after" for k in reponse.entetes)
            and not penalite.trop_longue
            and getattr(self.moteur, "identite", None) is None
            and not getattr(self.moteur, "reessaie_les_limites", False)
        )
