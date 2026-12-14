"""Les aides communes de la commande `wisp` : sortie, codes, moteur, recette et état gardé d'une passe.

Ici : la sortie (`_err`, `_lignes_nettoyees`, `_fermer_la_sortie`), les codes (`OK`, `ALERTE`, `USAGE`, `_code`),
`_executer_protege` (un refus devient un code de sortie, jamais une trace), la lecture d'une recette
(`_lire_recette`) et son périmètre (`_hotes_de_la_ligne`, `recette_elargie`, `_recette_de_profil`), les réglages de
la récolte (`_tranche`, `_types_exclus`, `_defis_de_la_ligne`), le dossier d'une récolte (`_dossier`,
`_options_reprise`), l'état gardé d'une passe (`_passe_de`, `_passe_en_godmode`, `_passe_en_strict`,
`_recette_de_la_passe`, `_hotes_de_la_passe`, `_defis_de_la_passe`), la mission sensible (`_identifiant_sensible`,
`_dire_sensible`), le JSON de la sortie (`_json`) et l'affichage d'un essai de page (`_afficher_essai`).

Ce qui touche le réseau d'une commande est dans `wisp.cli.moteurs` (le moteur, le lecteur de robots.txt et
l'identité de la passe) ; les options des parsers dans `wisp.cli.options`.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .. import memoire as memoire_des_sites
from ..etat import Etat
from ..hotes import controler_motif, hotes_du_site, normaliser
from ..identite import IdentiteRefusee
from ..parcours import (
    Bilan,
    Essai,
    RefusParcours,
    nettoyer,
)
from ..profil import explication_certificat
from ..recettes import Recette, RecetteInvalide, lire_texte
from ..reglage_defis import ReglageDefis, controler_attente_humain, defis_effectifs
from ..reglages import outputs

MOTEURS = ("http", "navigateur", "auto")
NOM_SENSIBLE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
OK, ALERTE, USAGE = 0, 1, 2


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _lignes_nettoyees(texte: str) -> str:
    """Une ligne reste une ligne ; ce qui n'est pas imprimable devient « ? »."""
    return "\n".join(nettoyer(ligne) for ligne in str(texte).split("\n"))


def _fermer_la_sortie() -> None:
    """Le lecteur du tube est parti (`… | head`) : la sortie va dans le vide, pour que l'arrêt de Python se taise."""
    with contextlib.suppress(AttributeError, OSError, ValueError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _pourcent(valeur: float | None) -> str:
    return "—" if valeur is None else f"{valeur * 100:.1f} %".replace(".", ",")


def _code(bilan: Bilan) -> int:
    """Le code de sortie d'un bilan du parcours : 0 terminée ou limitée ; 1 arrêtée sur alerte ou interrompue."""
    return OK if bilan.code == 0 else ALERTE


def _lire_recette(chemin: Path, *, sans_autorisation: bool = False) -> tuple[Recette, str]:
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as erreur:
        raise RecetteInvalide(f"recette introuvable ou illisible : {chemin} ({erreur})") from erreur
    return lire_texte(texte, source=str(chemin), sans_autorisation=sans_autorisation), texte


def _hotes_de_la_ligne(args: argparse.Namespace) -> tuple[str, ...]:
    """Les `--hote` de la ligne de commande, contrôlés comme `hotes` d'une recette (jokers trop larges refusés)."""
    gardes: list[str] = []
    for brut in getattr(args, "hote", None) or []:
        defaut = controler_motif(brut)
        if defaut:
            raise RefusParcours(f"--hote : {defaut}")
        hote = normaliser(brut)
        if hote not in gardes:
            gardes.append(hote)
    return tuple(gardes)


def recette_elargie(recette: Recette, en_plus: Iterable[str]) -> Recette:
    """La recette avec des hôtes de plus pour cette commande : le fichier de la recette n'est jamais touché."""
    hotes = list(dict.fromkeys([*recette.hotes, *en_plus]))
    return recette if hotes == recette.hotes else recette.model_copy(update={"hotes": hotes})


def _dossier(args: argparse.Namespace, nom: str) -> Path:
    return Path(args.sortie) if args.sortie else outputs() / "recoltes" / nom


def _options_reprise(args: argparse.Namespace) -> str:
    """Ce qu'il faut rappeler à `reprendre` pour qu'il retrouve la récolte : `--sortie` quand elle a servi."""
    return f" --sortie {shlex.quote(str(args.sortie))}" if args.sortie else ""


def _tranche(valeurs: list[str]) -> dict[str, str]:
    tranche: dict[str, str] = {}
    for valeur in valeurs:
        nom, egal, contenu = valeur.partition("=")
        if not egal or not nom.strip():
            raise RefusParcours(f"--tranche attend nom=valeur, reçu « {valeur} »")
        tranche[nom.strip()] = contenu.strip()
    return tranche


def _types_exclus(valeur: str) -> tuple[str, ...]:
    return tuple(t.strip() for t in valeur.split(",") if t.strip())


def _defis_de_la_ligne(args: argparse.Namespace, recette: Recette) -> ReglageDefis:
    """L'option des défis : la recette, surchargée par `--defis oui|non` (ou `--sans-defis`), `--humain` et
    `--attente-humain`. Valeurs incohérentes : un refus (code 2)."""
    if args.sans_defis and args.defis == "oui":
        raise RefusParcours("--sans-defis et --defis oui se contredisent")
    resoudre = False if args.sans_defis else None if args.defis is None else args.defis == "oui"
    humain = getattr(args, "humain", False)  # `essayer` n'a pas de pause humaine
    attente = getattr(args, "attente_humain", None)
    if attente is not None:
        try:
            controler_attente_humain(attente, "--attente-humain")
        except ValueError as erreur:
            raise RefusParcours(str(erreur)) from erreur
    reglage = defis_effectifs(recette, resoudre=resoudre, humain=True if humain else None, attente_s=attente)
    if (humain or attente is not None) and reglage.resoudre:
        _err("Avertissement : --humain et --attente-humain ne servent que sans clic automatique (--defis non).")
    return reglage


def _recette_de_profil(adresse: str, en_plus: Iterable[str] = ()) -> Recette:
    """Une recette de passage, sans enregistrement, pour construire les moteurs sur le site de l'adresse (son hôte sans
    `www.` et ses sous-domaines, plus `en_plus`)."""
    hotes = list(dict.fromkeys([*hotes_du_site(adresse), *en_plus]))
    return lire_texte(
        f"recette: 1\nnom: profil\nautorisation: profil en lecture seule\nhotes: {json.dumps(hotes)}\n"
        f"depart: [{{url: '{adresse}', type: page}}]\npages: {{page: {{url: '.*'}}}}\n"
    )


def _json(donnees: Any) -> str:
    return json.dumps(donnees, ensure_ascii=True, indent=2, default=str)  # ASCII : jamais de contrôle brut


def _executer_protege(faire: Callable[[], int]) -> int:
    try:
        return faire()
    except IdentiteRefusee as erreur:  # bannie, en alerte depuis moins d'une heure, ou prise : un refus
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE
    except (RefusParcours, RecetteInvalide) as erreur:
        texte = _lignes_nettoyees(str(erreur))
        _err(texte if isinstance(erreur, RecetteInvalide) else f"Refus : {texte}")
        return USAGE
    except BrokenPipeError:  # `wisp recolte etat --pages | head` : le lecteur a fermé le tube, ce n'est pas une erreur
        _fermer_la_sortie()
        return OK
    except Exception as erreur:  # noqa: BLE001 — la commande rend un code, jamais une trace
        # Un certificat TLS non vérifiable : la cause est nommée (le magasin de CA, jamais « intermédiaire non
        # envoyé » à tort), comme le profil le fait (`profil.explication_certificat`).
        _err(f"Erreur : {nettoyer(str(erreur))}{explication_certificat(str(erreur))}")
        return ALERTE


def _passe_de(args: argparse.Namespace) -> tuple[Path, dict[str, Any]]:
    """Dossier et dernière passe de la récolte nommée, ou refus."""
    dossier = _dossier(args, args.nom)
    if not (dossier / "etat.sqlite3").is_file():
        raise RefusParcours(f"aucune récolte « {args.nom} » dans {dossier} (`--sortie` si elle est ailleurs)")
    etat = Etat(dossier / "etat.sqlite3")
    try:
        passe = etat.derniere_passe()
    finally:
        etat.fermer()
    if passe is None:
        raise RefusParcours(f"aucune passe dans l'état de « {args.nom} »")
    return dossier, passe


def _passe_en_godmode(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--godmode` ? Gardé dans son état : la reprise reste en godmode."""
    return bool((passe["options"] or {}).get("godmode", False))


def _passe_en_strict(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--strict` ? Gardé dans son état : la reprise compte les échecs de lecture
    de la même façon (sans, une reprise ne change pas le code de sortie de la passe)."""
    return bool((passe["options"] or {}).get("strict", False))


def _recette_de_la_passe(
    passe: dict[str, Any], *, en_plus: Iterable[str] = (), dire: bool = False
) -> tuple[Recette, str]:
    """La recette de la passe, avec son périmètre : les hôtes de `--hote` gardés dans l'état de la passe (et ceux de
    `en_plus`, demandés à cette reprise). Une reprise garde donc le même périmètre."""
    chemin = Path(passe["chemin_recette"])
    godmode = _passe_en_godmode(passe)  # une passe lancée en godmode se relit comme elle a été lancée
    if chemin.is_file():
        recette, texte = _lire_recette(chemin, sans_autorisation=godmode)
    else:
        print(f"Recette d'origine absente ({chemin}) : copie gardée au début de la passe.", flush=True)
        texte = passe["texte_recette"]
        recette = lire_texte(texte, source="copie de la passe", sans_autorisation=godmode)
    gardes = tuple((passe["options"] or {}).get("hotes_en_plus", ()))
    if dire and (gardes or tuple(en_plus)):
        print(
            "Périmètre de la reprise : les hôtes de la recette, plus ceux de --hote : "
            f"{', '.join(dict.fromkeys([*gardes, *en_plus]))}.",
            flush=True,
        )
    return recette_elargie(recette, [*gardes, *en_plus]), texte


def _hotes_de_la_passe(passe: dict[str, Any], nouveaux: Iterable[str] = ()) -> tuple[str, ...]:
    """Les hôtes ajoutés par `--hote` : ceux gardés dans la passe, puis ceux de cette reprise."""
    return tuple(dict.fromkeys([*(passe["options"] or {}).get("hotes_en_plus", ()), *nouveaux]))


def _defis_de_la_passe(passe: dict[str, Any], recette: Recette) -> ReglageDefis:
    """Le réglage des défis de la passe (gardé dans son état), sinon celui de la recette (passe plus ancienne)."""
    gardee = (passe["options"] or {}).get("defis")
    return ReglageDefis.depuis_dict(gardee) if gardee else defis_effectifs(recette)


def _afficher_essai(essai: Essai) -> int:
    """Ce qu'une recette trouve dans une page : enregistrements, liens, alertes (`essayer` et `recette proposer`)."""
    print(nettoyer(f"Page {essai.adresse_finale} · statut {essai.statut or '(aucun)'} · type {essai.type}"))
    if essai.resultat is None:
        raison = "aucune réponse" if essai.statut is None else f"statut {essai.statut} (hors 2xx)"
        _err(f"Page non lue : {raison}.")
        return ALERTE
    resultat = essai.resultat
    if not resultat.conforme:
        _err(nettoyer(f"Page non conforme au type « {essai.type} » : {'; '.join(resultat.alertes)}"))
        return ALERTE
    print(f"Enregistrements ({len(resultat.enregistrements)}) :")
    for e in resultat.enregistrements:
        print(
            nettoyer(
                f"  {e.collection} {list(e.cle)}"
                + (f" · relocalisés : {', '.join(e.relocalises)}" if e.relocalises else "")
            )
        )
        for nom, valeur in e.donnees.items():
            print(nettoyer(f"    {nom}: {valeur!r}"[:200]))
    print(f"Liens à suivre ({len(resultat.liens)}) :")
    for lien in resultat.liens[:20]:
        print(nettoyer(f"  {lien.type:<10} {lien.adresse}"))
    if len(resultat.liens) > 20:
        print(f"  … et {len(resultat.liens) - 20} autres")
    for alerte in resultat.alertes:
        print(nettoyer(f"Alerte : {alerte}"))
    return OK


def _identifiant_sensible(args: argparse.Namespace) -> str | None:
    """L'identifiant de la mission sensible de la commande : None sans `--sensible`, le nom donné, ou un nom tiré."""
    valeur = getattr(args, "sensible", None)
    if valeur is None:
        return None
    if valeur == "":
        return memoire_des_sites.identifiant_sensible()
    if not NOM_SENSIBLE.fullmatch(valeur):
        raise RefusParcours("--sensible : un nom court en minuscules, chiffres, - et _ (64 caractères au plus)")
    return valeur


def _dire_sensible(identifiant: str | None, ecrit: bool = True) -> None:
    if identifiant is None:
        return
    if ecrit:
        chemin = memoire_des_sites.chemins(identifiant).privee
        print(f"Mission sensible « {identifiant} » : épisodes dans {chemin}, la mémoire partagée n'est que lue.",
              flush=True)  # fmt: skip
    else:
        _err(f"Mission sensible « {identifiant} » : cette commande n'écrit rien dans la mémoire des sites.")
