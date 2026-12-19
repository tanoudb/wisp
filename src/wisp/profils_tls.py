"""Sélection intelligente du profil TLS pour curl_cffi.

Le profil TLS (impersonate) détermine l'empreinte JA3/JA4 de la connexion.
Certains profils sont bloqués par certains WAF — ce module choisit le meilleur
profil selon le WAF détecté et l'historique des succès/échecs.

Résultats empiriques (2026-12-19, curl_cffi 0.17.1) :
- DataDome : chrome131, chrome145-151, safari, firefox133-155 passent ;
  chrome (générique), chrome136, chrome142, chrome152, edge sont bloqués.
- Cloudflare : la plupart des profils passent avec IPv6 rotation.
- Akamai : le profil TLS seul ne suffit pas (challenge JS obligatoire).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

PROFILS_CHROME = (
    "chrome131",
    "chrome145",
    "chrome146",
    "chrome150",
    "chrome151",
)
PROFILS_FIREFOX = (
    "firefox133",
    "firefox135",
    "firefox153",
    "firefox155",
)
PROFILS_SAFARI = ("safari",)

PROFILS_BLOQUES_DATADOME = frozenset({
    "chrome",
    "chrome136",
    "chrome142",
    "chrome152",
    "edge",
})

# Certains sites DataDome bloquent aussi chrome131 (ex: Vinted) mais pas
# firefox/safari. Le sélecteur apprend ça dynamiquement via Thompson sampling.
# On ne les met pas dans la blacklist statique car LeBonCoin les accepte.

# Profils préférés par WAF (testé empiriquement 2026-12-19 via IPv6)
PROFILS_PREFERES: dict[str, tuple[str, ...]] = {
    "datadome": PROFILS_FIREFOX + PROFILS_SAFARI + PROFILS_CHROME,
    "cloudflare": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "cloudflare_strict": PROFILS_FIREFOX + PROFILS_SAFARI,
    "akamai": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "perimeterx": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "kasada": PROFILS_CHROME + PROFILS_SAFARI,
    "shape": PROFILS_CHROME + PROFILS_FIREFOX,
    "reblaze": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "imperva": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "aws_waf": PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI,
    "datadome_strict": PROFILS_FIREFOX + PROFILS_SAFARI,
}

TOUS_PROFILS = PROFILS_CHROME + PROFILS_FIREFOX + PROFILS_SAFARI

PROFIL_DEFAUT = "chrome131"


@dataclass
class ProfilTLS:
    """Un profil TLS avec son score de confiance."""

    nom: str
    succes: int = 0
    echecs: int = 0

    @property
    def score(self) -> float:
        total = self.succes + self.echecs
        if total == 0:
            return 0.5
        return self.succes / total


@dataclass
class SelecteurProfil:
    """Choisit le meilleur profil TLS selon le WAF et l'historique.

    Le sélecteur maintient un score par profil et par WAF.
    Il favorise les profils qui ont réussi récemment et évite ceux qui échouent.
    """

    _scores: dict[str, dict[str, ProfilTLS]] = field(default_factory=dict)

    def choisir(self, waf: str = "") -> str:
        """Renvoie le meilleur profil pour le WAF donné.

        Si le WAF est connu (datadome, cloudflare, akamai), exclut les profils
        connus pour échouer. Sinon, choisit parmi tous les profils avec un
        biais vers les meilleurs scores (Thompson sampling simplifié).
        """
        waf = waf.lower()

        # Exclure les profils connus pour échouer
        candidats = list(TOUS_PROFILS)
        if waf == "datadome":
            candidats = [p for p in candidats if p not in PROFILS_BLOQUES_DATADOME]

        if not candidats:
            candidats = list(TOUS_PROFILS)

        # Scores pour ce WAF
        scores_waf = self._scores.get(waf, {})

        # Thompson sampling simplifié : beta(succès+1, échecs+1)
        poids = []
        for nom in candidats:
            profil = scores_waf.get(nom)
            if profil is None:
                poids.append(random.betavariate(1, 1))
            else:
                poids.append(random.betavariate(profil.succes + 1, profil.echecs + 1))

        meilleur = candidats[poids.index(max(poids))]
        return meilleur

    def noter(self, profil: str, waf: str, succes: bool) -> None:
        """Enregistre le résultat d'une requête avec ce profil."""
        waf = waf.lower()
        if waf not in self._scores:
            self._scores[waf] = {}
        if profil not in self._scores[waf]:
            self._scores[waf][profil] = ProfilTLS(nom=profil)
        p = self._scores[waf][profil]
        if succes:
            p.succes += 1
        else:
            p.echecs += 1

    def meilleur_score(self, waf: str = "") -> str | None:
        """Le profil avec le meilleur taux de succès pour ce WAF, ou None."""
        scores_waf = self._scores.get(waf.lower(), {})
        if not scores_waf:
            return None
        return max(scores_waf.values(), key=lambda p: p.score).nom


def detecter_waf(entetes: dict[str, str], html: str = "") -> str:
    """Détecte le WAF à partir des en-têtes et du début du corps."""
    entetes_bas = {k.lower(): v.lower() for k, v in entetes.items()}
    extrait = html[:5000].lower() if html else ""

    if "x-datadome" in entetes_bas or "captcha-delivery" in extrait:
        return "datadome"
    cf_mitigated = entetes_bas.get("cf-mitigated", "")
    is_cf = "cf-ray" in entetes_bas or "cloudflare" in entetes_bas.get("server", "")
    if is_cf:
        if cf_mitigated == "challenge" or "just a moment" in extrait:
            return "cloudflare_strict"
        return "cloudflare"
    if "px-captcha" in extrait or "perimeterx" in extrait:
        return "perimeterx"
    cookies_brut = entetes_bas.get("set-cookie", "")
    if "_abck" in cookies_brut or "ak_bmsc" in cookies_brut or "akamaihd" in extrait:
        return "akamai"
    if "x-amzn-waf-action" in entetes_bas or "x-amzn-requestid" in entetes_bas or "aws-waf" in extrait or "awswafintegration" in extrait:
        return "aws_waf"
    if "x-iinfo" in entetes_bas or "imperva" in extrait:
        return "imperva"
    return ""


def retour_requete(profil: str, hote: str, statut: int, entetes: dict[str, str], html: str = "") -> None:
    """Enregistre le résultat d'une requête auprès du sélecteur global."""
    waf = detecter_waf(entetes, html)
    if not waf:
        return
    succes = 200 <= statut < 400
    selecteur.noter(profil, waf, succes)


# Instance globale (partagée par tous les moteurs d'une même commande)
selecteur = SelecteurProfil()


def profil_pour_hote(hote: str, waf: str = "") -> str:
    """Choisit un profil TLS adapté pour un hôte et un WAF.

    Utilisé par le moteur rapide quand il crée une session curl_cffi.
    """
    return selecteur.choisir(waf)
