"""Tests du verrou d'empreinte (`profils.verrou`).

Le verrou assemble toutes les couches d'un profil et les garde cohérentes : c'est la brique P1 du plan
Wisp Ultimate. Aucun réseau, aucun navigateur : tout est hors ligne.
"""

from __future__ import annotations

import random

from wisp.profils.generateur import ProfilNavigateur, generer_profil
from wisp.profils.verrou import (
    Verrou,
    chrome_major_de_cible,
    cible_tls,
    detection_derive,
    empreinte,
    verifier,
    verrouiller,
)


def _profil(graine: int = 1, nom: str = "essai") -> ProfilNavigateur:
    """Un profil déterministe (Linux : aucun filtrage par le GPU de la machine hôte)."""
    return generer_profil(nom=nom, os="linux", rng=random.Random(graine))


def _erreurs(anomalies) -> list:
    return [a for a in anomalies if a.severite == "erreur"]


def test_cible_tls_suit_la_version_chrome() -> None:
    profil = _profil()
    assert cible_tls(profil) == f"chrome{profil.chrome_major}"


def test_verrouiller_deduit_la_cible() -> None:
    profil = _profil()
    verrou = verrouiller(profil)
    assert verrou.tls_cible == f"chrome{profil.chrome_major}"


def test_verrouiller_conserve_une_cible_fournie() -> None:
    profil = _profil()
    verrou = verrouiller(profil, "chrome130")
    assert verrou.tls_cible == "chrome130"


def test_chrome_major_de_cible() -> None:
    assert chrome_major_de_cible("chrome131") == "131"
    assert chrome_major_de_cible("chrome") is None
    assert chrome_major_de_cible("safari") is None


def test_verifier_un_profil_genere_est_sain() -> None:
    verrou = verrouiller(_profil())
    assert _erreurs(verifier(verrou)) == []


def test_verifier_detecte_une_cible_tls_incoherente() -> None:
    profil = _profil()
    # Une cible d'une autre version Chrome que celle de l'UA.
    autre = "chrome129" if profil.chrome_major != "129" else "chrome130"
    verrou = verrouiller(profil, autre)
    codes = [a.code for a in _erreurs(verifier(verrou))]
    assert "tls_chrome_incoherent" in codes


def test_verifier_signal_une_cible_non_versionnee() -> None:
    verrou = verrouiller(_profil(), "chrome")
    codes = [a.code for a in verifier(verrou)]
    assert "tls_cible_non_epinglee" in codes
    # Ce n'est qu'un avertissement : pas une erreur bloquante.
    assert _erreurs(verifier(verrou)) == []


def test_empreinte_stable_apres_rechargement() -> None:
    verrou = verrouiller(_profil())
    recharge = Verrou.de_dict(verrou.en_dict())
    assert recharge.profil == verrou.profil
    assert recharge.tls_cible == verrou.tls_cible
    assert empreinte(recharge) == empreinte(verrou)


def test_empreinte_change_quand_une_couche_change() -> None:
    base = empreinte(verrouiller(_profil(graine=1)))
    autre_profil = _profil(graine=2)  # un profil différent, donc une couche au moins diffère
    autre = empreinte(verrouiller(autre_profil))
    assert autre != base


def test_empreinte_ne_depend_pas_du_nom() -> None:
    a = empreinte(verrouiller(_profil(graine=3, nom="alpha")))
    b = empreinte(verrouiller(_profil(graine=3, nom="beta")))
    assert a == b


def test_detection_derive_rien_sur_le_meme_profil() -> None:
    profil = _profil()
    assert detection_derive(verrouiller(profil), profil) == []


def test_detection_derive_nomme_la_couche_qui_a_bouge() -> None:
    profil = _profil()
    observe = ProfilNavigateur.de_dict(profil.en_dict())
    observe.gpu_renderer = "Mesa AMD Radeon RX 9999 (derive)"
    derives = detection_derive(verrouiller(profil), observe)
    codes = {a.code for a in derives}
    assert "derive_gpu" in codes
    # Une dérive est une erreur, pas un avertissement.
    assert all(a.severite == "erreur" for a in derives)
