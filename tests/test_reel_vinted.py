"""Test réel contre Vinted (Cloudflare) — diagnostic complet.

Exécute 4 niveaux de test pour mesurer exactement où on en est :
1. HTTP brut avec empreinte TLS (curl_cffi)
2. HTTP avec plusieurs empreintes TLS (rotation)
3. Cookie farming via navigateur stealth
4. HTTP avec cookies farmés

Usage : .venv/bin/python tests/test_reel_vinted.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from wisp.profils.empreintes_tls import CATALOGUE, PoolEmpreintes, entetes_pour_empreinte
from wisp.masse import moteur_rapide_depuis_empreinte

URL_TEST = "https://www.vinted.fr/catalog?search_text=robe&order=newest_first"
URL_SIMPLE = "https://www.vinted.fr/"
HOTE = "www.vinted.fr"


def afficher(titre: str, largeur: int = 60):
    print(f"\n{'=' * largeur}")
    print(f"  {titre}")
    print(f"{'=' * largeur}")


def diagnostiquer_reponse(reponse, label: str) -> dict:
    """Analyse une réponse HTTP et retourne un diagnostic."""
    status = reponse.status_code
    taille = len(reponse.text)
    headers = dict(reponse.headers)

    # Détection Cloudflare
    cf_ray = headers.get("cf-ray", "")
    cf_cache = headers.get("cf-cache-status", "")
    server = headers.get("server", "")

    # Détection challenge
    est_challenge = False
    est_bloc = False
    contenu_ok = False

    texte = reponse.text[:5000].lower()
    if "managed challenge" in texte or "challenge-platform" in texte:
        est_challenge = True
    if "just a moment" in texte or "checking your browser" in texte:
        est_challenge = True
    if status == 403:
        est_bloc = True
    if status == 200 and taille > 5000 and not est_challenge:
        # Vérifier si c'est du vrai contenu (pas une page de challenge)
        if "vinted" in texte and ("catalog" in texte or "item" in texte or "annonce" in texte):
            contenu_ok = True

    verdict = "INCONNU"
    if contenu_ok:
        verdict = "SUCCES"
    elif est_challenge:
        verdict = "CHALLENGE_CF"
    elif est_bloc:
        verdict = "BLOQUE_403"
    elif status == 200 and taille < 1000:
        verdict = "PAGE_VIDE"
    elif status == 200:
        verdict = "200_SUSPECT"
    elif status == 429:
        verdict = "RATE_LIMIT"
    elif status >= 500:
        verdict = "ERREUR_SERVEUR"
    else:
        verdict = f"HTTP_{status}"

    resultat = {
        "label": label,
        "status": status,
        "taille": taille,
        "verdict": verdict,
        "cf_ray": cf_ray[:20] if cf_ray else "-",
        "server": server,
    }

    symbole = {
        "SUCCES": "✅",
        "CHALLENGE_CF": "🛡️",
        "BLOQUE_403": "🔴",
        "RATE_LIMIT": "⚠️",
        "PAGE_VIDE": "⚪",
        "200_SUSPECT": "🟡",
    }.get(verdict, "❓")

    print(f"  {symbole} [{label}] HTTP {status} | {taille:,} octets | {verdict}")
    if cf_ray:
        print(f"     CF-Ray: {cf_ray[:20]} | Server: {server}")

    return resultat


# ─── Test 1 : HTTP brut avec différentes empreintes TLS ───

async def test_http_empreintes():
    afficher("TEST 1 : HTTP avec empreintes TLS (curl_cffi)")
    print(f"  URL: {URL_SIMPLE}")
    print(f"  Empreintes disponibles: {len(CATALOGUE)}")
    print()

    resultats = []
    # Tester les empreintes qui passaient dans le benchmark
    empreintes_a_tester = ["chrome131", "chrome150", "firefox133", "firefox155", "safari"]

    for nom in empreintes_a_tester:
        empreinte = None
        for e in CATALOGUE:
            if e.impersonate == nom:
                empreinte = e
                break
        if not empreinte:
            print(f"  ⏭️  {nom} : non trouvé dans le catalogue")
            continue

        try:
            moteur = moteur_rapide_depuis_empreinte(empreinte, (HOTE,), timeout=15.0)
            headers = entetes_pour_empreinte(empreinte)
            reponse = await asyncio.to_thread(
                moteur.session.get, URL_SIMPLE, timeout=15, headers=headers
            )
            r = diagnostiquer_reponse(reponse, f"TLS:{nom}")
            resultats.append(r)
            moteur.fermer()
        except Exception as ex:
            print(f"  💥 {nom} : {type(ex).__name__}: {ex}")
            resultats.append({"label": f"TLS:{nom}", "verdict": "ERREUR", "detail": str(ex)})

        await asyncio.sleep(2)  # Pas trop agressif

    return resultats


# ─── Test 2 : HTTP sur la page catalogue (plus protégée) ───

async def test_http_catalogue():
    afficher("TEST 2 : HTTP sur page catalogue (protection renforcée)")
    print(f"  URL: {URL_TEST}")
    print()

    resultats = []
    for nom in ["chrome131", "firefox155"]:
        empreinte = None
        for e in CATALOGUE:
            if e.impersonate == nom:
                empreinte = e
                break
        if not empreinte:
            continue

        try:
            moteur = moteur_rapide_depuis_empreinte(empreinte, (HOTE,), timeout=15.0)
            headers = entetes_pour_empreinte(empreinte)
            reponse = await asyncio.to_thread(
                moteur.session.get, URL_TEST, timeout=15, headers=headers
            )
            r = diagnostiquer_reponse(reponse, f"CATALOG:{nom}")
            resultats.append(r)

            # Si challenge, montrer un extrait
            if r["verdict"] in ("CHALLENGE_CF", "200_SUSPECT", "PAGE_VIDE"):
                extrait = reponse.text[:500].replace("\n", " ")[:200]
                print(f"     Extrait: {extrait}...")

            moteur.fermer()
        except Exception as ex:
            print(f"  💥 {nom} : {type(ex).__name__}: {ex}")

        await asyncio.sleep(2)

    return resultats


# ─── Test 3 : Cookie farming via navigateur stealth ───

async def test_farming_cookies():
    afficher("TEST 3 : Cookie farming via navigateur stealth (Camoufox)")
    print(f"  URL: {URL_SIMPLE}")
    print()

    try:
        from wisp.navigateur_stealth import farmer_cookies, Backend
    except ImportError as e:
        print(f"  💥 Import impossible : {e}")
        return []

    try:
        print("  🔄 Lancement du farming (peut prendre ~45s)...")
        debut = time.time()

        farme = await asyncio.to_thread(
            farmer_cookies, URL_SIMPLE,
            backend=Backend.CAMOUFOX, headless=True, timeout_s=45,
        )
        duree = time.time() - debut

        if farme and farme.cookies:
            nb = len(farme.cookies)
            print(f"  ✅ {nb} cookies obtenus en {duree:.1f}s")
            cf_cookies = {k: v for k, v in farme.cookies.items() if "cf" in k.lower()}
            autres = {k: v for k, v in farme.cookies.items() if "cf" not in k.lower()}
            if cf_cookies:
                print(f"     Cookies CF: {', '.join(cf_cookies.keys())}")
            if autres:
                print(f"     Autres: {', '.join(list(autres.keys())[:10])}")
            print(f"     User-Agent: {farme.user_agent[:80]}...")
            return [{"label": "FARMING", "verdict": "SUCCES", "cookies": nb, "duree": duree,
                      "_farme": farme}]
        else:
            print(f"  🔴 Aucun cookie obtenu après {duree:.1f}s")
            return [{"label": "FARMING", "verdict": "ECHEC", "cookies": 0, "duree": duree}]

    except Exception as ex:
        print(f"  💥 Erreur farming : {type(ex).__name__}: {ex}")
        import traceback
        traceback.print_exc()
        return [{"label": "FARMING", "verdict": "ERREUR", "detail": str(ex)}]


# ─── Test 4 : HTTP avec cookies farmés ───

async def test_http_avec_cookies(farme):
    afficher("TEST 4 : HTTP avec cookies farmés")
    if not farme:
        print("  ⏭️  Pas de cookies — test sauté")
        return []

    print(f"  Cookies injectés: {len(farme.cookies)}")
    print(f"  User-Agent du farming: {farme.user_agent[:60]}...")
    print()

    empreinte = None
    for e in CATALOGUE:
        if e.impersonate == "chrome131":
            empreinte = e
            break
    if not empreinte:
        print("  💥 Empreinte chrome131 introuvable")
        return []

    resultats = []
    for url, label in [(URL_SIMPLE, "ACCUEIL+COOKIES"), (URL_TEST, "CATALOG+COOKIES")]:
        try:
            moteur = moteur_rapide_depuis_empreinte(empreinte, (HOTE,), timeout=15.0)
            headers = entetes_pour_empreinte(empreinte)
            headers["user-agent"] = farme.user_agent

            for nom, valeur in farme.cookies.items():
                moteur.session.cookies.set(nom, valeur, domain=f".{HOTE}")

            reponse = await asyncio.to_thread(
                moteur.session.get, url, timeout=15, headers=headers
            )
            r = diagnostiquer_reponse(reponse, label)
            resultats.append(r)

            if r["verdict"] in ("CHALLENGE_CF", "200_SUSPECT"):
                extrait = reponse.text[:500].replace("\n", " ")[:200]
                print(f"     Extrait: {extrait}...")

            moteur.fermer()
        except Exception as ex:
            print(f"  💥 {label} : {type(ex).__name__}: {ex}")

        await asyncio.sleep(2)

    return resultats


# ─── Rapport final ───

def rapport_final(tous_resultats: list[dict]):
    afficher("RAPPORT FINAL")

    succes = sum(1 for r in tous_resultats if r.get("verdict") == "SUCCES")
    challenges = sum(1 for r in tous_resultats if r.get("verdict") == "CHALLENGE_CF")
    bloques = sum(1 for r in tous_resultats if r.get("verdict") in ("BLOQUE_403", "RATE_LIMIT"))
    erreurs = sum(1 for r in tous_resultats if r.get("verdict") in ("ERREUR", "ERREUR_SERVEUR"))
    total = len(tous_resultats)

    print(f"  Total: {total} tests")
    print(f"  ✅ Succès:    {succes}")
    print(f"  🛡️  Challenges: {challenges}")
    print(f"  🔴 Bloqués:   {bloques}")
    print(f"  💥 Erreurs:   {erreurs}")
    print()

    if succes == 0 and challenges > 0:
        print("  DIAGNOSTIC: Cloudflare Managed Challenge actif.")
        print("  → Le HTTP seul ne passe pas. Il faut un solver de challenge")
        print("    ou un farming de cookies qui résout le challenge JS.")
    elif succes > 0:
        print("  DIAGNOSTIC: Le scraping HTTP passe sur certaines routes.")
        print("  → Identifier quelles pages sont protégées et lesquelles non.")
    elif bloques > 0:
        print("  DIAGNOSTIC: IP/empreinte bloquée au niveau WAF.")
        print("  → Rotation IP et/ou empreintes TLS différentes nécessaires.")

    print()


async def main():
    print("╔══════════════════════════════════════════════════════════╗")
    print("║   WISP — Test réel contre Vinted (Cloudflare)          ║")
    print("║   Date: ", time.strftime("%Y-%m-%d %H:%M:%S"), "                   ║")
    print("╚══════════════════════════════════════════════════════════╝")

    tous_resultats = []

    # Test 1 : HTTP brut
    r1 = await test_http_empreintes()
    tous_resultats.extend(r1)

    # Test 2 : Catalogue
    r2 = await test_http_catalogue()
    tous_resultats.extend(r2)

    # Test 3 : Farming
    r3 = await test_farming_cookies()
    farme = None
    if r3 and r3[0].get("verdict") == "SUCCES":
        farme = r3[0].get("_farme")
    tous_resultats.extend(r3)

    # Test 4 : HTTP avec cookies farmés
    r4 = await test_http_avec_cookies(farme)
    tous_resultats.extend(r4)

    rapport_final(tous_resultats)


if __name__ == "__main__":
    asyncio.run(main())
