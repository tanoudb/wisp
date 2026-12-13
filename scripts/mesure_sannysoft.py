"""Mesure Sannysoft : quatre lancements réels de `https://bot.sannysoft.com/`, puis la page datée.

La mesure écrit deux fichiers, jamais retouchés à la main : `sannysoft-<date>.json` (ce qui a été relevé) et
`sannysoft-<date>.md` (le même relevé, en tableau). Pour la refaire :

    PLAYWRIGHT_BROWSERS_PATH=<cache des navigateurs> uv run python scripts/mesure_sannysoft.py

Quatre configurations, les deux identités et les deux modes : profil réécrit sans interface puis avec, identité
native sans interface puis avec. La page de Sannysoft charge lodash, jQuery et ua-parser depuis des CDN : sans eux
`fpScanner.js` lève, toutes les lignes « (New) » restent vides et rouges — un défaut de la mesure, pas une
détection. Les hôtes de ces CDN sont donc dans le périmètre de la mesure (`HOTES`).

⚠️  La page note ce que le site voit ; elle ne remplace aucune preuve de la suite (`tests/`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import time
from pathlib import Path

from wisp.moteur import DriverWisp

URL = "https://bot.sannysoft.com/"

HOTES = (
    "bot.sannysoft.com",
    "cdnjs.cloudflare.com",
    "cdn.jsdelivr.net",
    "mc.yandex.ru",
)

CONFIGS: list[tuple[str, dict]] = [
    ("profil-headless", {"headless": True}),
    ("profil-headful", {"headless": False}),
    ("natif-headless", {"headless": True, "identite_native": True}),
    ("natif-headful", {"headless": False, "identite_native": True, "channel": "chrome"}),
]

TABLE_JS = """
(() => {
  const lignes = [];
  for (const tr of document.querySelectorAll('table tr')) {
    const tds = tr.querySelectorAll('td, th');
    if (tds.length < 2) continue;
    const libelle = (tds[0].innerText || '').trim();
    const valeur = Array.from(tds).slice(1).map(td => (td.innerText || '').trim()).join(' | ');
    const rouge = !!tr.querySelector('td.failed, .failed');
    lignes.push({libelle, valeur, rouge});
  }
  return lignes;
})()
"""

# Ce qu'un script de page lit : la même chose qu'un détecteur.
CLIENT_JS = """
(() => ({
  ua: navigator.userAgent,
  ua_data: navigator.userAgentData ? {
    brands: navigator.userAgentData.brands,
    mobile: navigator.userAgentData.mobile,
    platform: navigator.userAgentData.platform,
  } : null,
  languages: navigator.languages,
  language: navigator.language,
  viewport: {
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    outerWidth: window.outerWidth,
    outerHeight: window.outerHeight,
    devicePixelRatio: window.devicePixelRatio,
    screenWidth: screen.width,
    screenHeight: screen.height,
    availWidth: screen.availWidth,
    availHeight: screen.availHeight,
  },
  webdriver: navigator.webdriver,
}))()
"""


def _entetes(request) -> dict[str, str]:
    """Les en-têtes de la requête, en minuscules (ce que le site a reçu)."""
    try:
        brut = request.all_headers()
    except Exception:  # noqa: BLE001 — en-têtes pas encore disponibles : ceux d'avant l'appel
        brut = dict(request.headers)
    return {k.lower(): v for k, v in brut.items()}


def mesurer(nom: str, options: dict) -> dict:
    """Une passe : lance, ouvre la page, relève le tableau et l'identité, ferme."""
    debut = time.monotonic()
    releve: dict = {"configuration": nom, "options": options}
    vues: list[dict[str, str | None]] = []
    pilote = DriverWisp(HOTES, options)
    cle = (
        "user-agent",
        "sec-ch-ua",
        "sec-ch-ua-platform",
        "sec-ch-ua-mobile",
        "sec-ch-ua-full-version-list",
        "accept-language",
    )
    try:
        pilote.open()
        pilote.start_session()
        page = pilote._page
        erreurs: list[str] = []
        page.on("pageerror", lambda e: erreurs.append(str(e)))

        def noter(request):
            if request.url.startswith(URL) and len(vues) < 3:
                entetes = _entetes(request)
                vues.append({"url": request.url, **{k: entetes.get(k) for k in cle}})

        page.on("request", noter)
        page.goto(URL, wait_until="load", timeout=60_000)
        page.wait_for_timeout(4_000)  # les tests de la page finissent après le chargement
        releve["titre"] = page.title()
        releve["table"] = page.evaluate(TABLE_JS)
        releve["client"] = page.evaluate(CLIENT_JS)
        releve["navigateur"] = str(pilote._navigateur.version) if pilote._navigateur else None
        releve["profil"] = None
        if pilote._profil is not None:
            releve["profil"] = {
                "nom": pilote._profil.nom,
                "os": pilote._profil.os,
                "locale": pilote._profil.locale,
                "accept_language": pilote._profil.accept_language,
                "viewport": pilote._profil.viewport(),
                "ecran": [pilote._profil.screen_width, pilote._profil.screen_height],
                "device_pixel_ratio": pilote._profil.device_pixel_ratio,
            }
        releve["configuration_declaree"] = pilote.configuration()
        releve["entetes_vus"] = vues
        releve["erreurs_page"] = erreurs[:5]
    except Exception as exc:  # noqa: BLE001 — une passe qui échoue est notée, la mesure continue
        releve["erreur"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            pilote.close()
        except Exception:  # noqa: BLE001
            pass
    releve["duree_s"] = round(time.monotonic() - debut, 1)
    return releve


def _sans_headless(valeur: str | None) -> bool:
    return "HeadlessChrome" in (valeur or "")


def _langues(accept_language: str | None) -> list[str]:
    return [m.split(";")[0].strip() for m in (accept_language or "").split(",") if m.split(";")[0].strip()]


def rendre_page(releves: list[dict], date: dt.date) -> str:
    """La page datée : le même relevé, en tableau (elle est générée, jamais retouchée)."""
    lignes = [
        f"# Sannysoft — mesure du {date.isoformat()}",
        "",
        "Page générée par `scripts/mesure_sannysoft.py` à partir de `sannysoft-"
        f"{date.isoformat()}.json` : ne pas la retoucher à la main, relancer la mesure.",
        "",
        "`https://bot.sannysoft.com/` est une page de détection rendue par JavaScript ; elle note ce qu'un site",
        "peut lire d'un navigateur. Quatre lancements réels : profil réécrit (défaut) et identité native, sans",
        "interface puis avec. Lignes rouges (`td.failed`), UA annoncée, `sec-ch-ua`, `navigator.languages` et",
        "géométrie de la fenêtre.",
        "",
        "Deux lectures à faire avec ce qu'elles sont :",
        "",
        "- les en-têtes sont lus à l'interception de la requête (le filtre et le CDP du moteur) ; en identité",
        "  native, Chrome pose `Accept-Language` plus loin, dans son service réseau : il apparaît ici absent alors",
        "  que le site le reçoit. `tests/test_furtivite_identite_locale.py` le lit sur un vrai serveur (faux site",
        "  local) — c'est lui qui fait foi pour les en-têtes.",
        "- une fenêtre avec interface ne dépasse pas l'écran de la machine : si l'écran du profil est plus grand",
        "  que celui de l'hôte (2560×1440 sur un écran de 1680×1050), la fenêtre ouverte par l'OS est plus",
        "  petite que la zone d'affichage du profil, et le moteur ramène la zone d'affichage à la fenêtre réelle",
        "  (voir `DriverWisp._ajuster_fenetre_a_l_ecran`) — d'où un `inner` plus petit que le viewport du profil.",
        "",
        "## Résumé",
        "",
        "| configuration | lignes rouges | « HeadlessChrome » | langues | zone d'affichage | écran | dpr |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in releves:
        if "client" not in r:
            lignes.append(f"| {r['configuration']} | **erreur** : {r.get('erreur', '?')} | — | — | — | — | — |")
            continue
        c = r["client"]
        vp = c["viewport"]
        rouges = [ligne for ligne in r["table"] if ligne["rouge"]]
        vus = [valeur for entete in r["entetes_vus"] for valeur in entete.values()]
        marque = "oui" if (_sans_headless(c["ua"]) or any(_sans_headless(v) for v in vus)) else "non"
        lignes.append(
            f"| {r['configuration']} | {len(rouges)} | {marque} | {', '.join(c['languages'])} | "
            f"{vp['innerWidth']}×{vp['innerHeight']} | {vp['screenWidth']}×{vp['screenHeight']} | "
            f"{vp['devicePixelRatio']} |"
        )
    lignes.append("")
    for r in releves:
        lignes.append(f"## {r['configuration']}")
        lignes.append("")
        lignes.append(f"- options : `{json.dumps(r['options'], ensure_ascii=False)}`")
        lignes.append(f"- durée : {r['duree_s']} s")
        if "client" not in r:
            lignes += ["", f"**La passe a échoué** : {r.get('erreur', '?')}", ""]
            continue
        c = r["client"]
        vp = c["viewport"]
        lignes.append(f"- navigateur : `{r.get('navigateur')}` ; titre de la page : « {r.get('titre')} »")
        if r.get("profil"):
            p = r["profil"]
            lignes.append(
                f"- profil : `{p['nom']}` (OS {p['os']}, locale {p['locale']}, `Accept-Language` "
                f"`{p['accept_language']}`), zone d'affichage du profil {p['viewport']['width']}×"
                f"{p['viewport']['height']}, écran {p['ecran'][0]}×{p['ecran'][1]}, dpr "
                f"{p['device_pixel_ratio']}"
            )
        lignes.append(f"- UA annoncée : `{c['ua']}`")
        if c.get("ua_data"):
            marques = ", ".join(f"{b['brand']}/{b['version']}" for b in c["ua_data"]["brands"])
            lignes.append(f"- `navigator.userAgentData` : {marques} (platform {c['ua_data']['platform']})")
        lignes.append(
            f"- `navigator.languages` : {c['languages']} ; `navigator.language` : {c['language']} ; "
            f"`navigator.webdriver` : {c['webdriver']}"
        )
        lignes.append(
            f"- fenêtre : zone d'affichage {vp['innerWidth']}×{vp['innerHeight']}, extérieur "
            f"{vp['outerWidth']}×{vp['outerHeight']}, écran {vp['screenWidth']}×{vp['screenHeight']} "
            f"(disponible {vp['availWidth']}×{vp['availHeight']}), dpr {vp['devicePixelRatio']}"
        )
        for vue in r["entetes_vus"][:1]:
            lignes.append(
                f"- en-têtes reçus : `user-agent` = `{(vue.get('user-agent') or '')[:120]}…`, "
                f"`sec-ch-ua` = `{vue.get('sec-ch-ua')}`, `accept-language` = `{vue.get('accept-language')}`"
            )
            qualites = _langues(vue.get("accept-language"))
            if not vue.get("accept-language"):
                lignes.append(
                    "  - `Accept-Language` absent à l'interception : en identité native Chrome le pose dans son "
                    "service réseau, après le filtre (le faux site local des tests le reçoit)"
                )
            elif qualites != c["languages"]:
                lignes.append(f"  - **écart langues** : l'en-tête donne {qualites}, la page {c['languages']}")
        rouges = [ligne for ligne in r["table"] if ligne["rouge"]]
        lignes.append("")
        lignes.append(f"**Lignes rouges ({len(rouges)})** :" if rouges else "**Aucune ligne rouge.**")
        if rouges:
            lignes.append("")
            lignes.append("| ligne | valeur |")
            lignes.append("| --- | --- |")
            for rouge in rouges:
                valeur = re.sub(r"\s+", " ", rouge["valeur"])[:200].replace("|", "\\|")
                lignes.append(f"| {rouge['libelle'].replace(chr(10), ' ')} | {valeur} |")
        lignes.append("")
    return "\n".join(lignes) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Mesure Sannysoft du moteur, page datée générée.")
    parser.add_argument("--sortie", default="docs/essais", help="dossier des deux fichiers (défaut docs/essais)")
    parser.add_argument("--date", default=None, help="date des fichiers (défaut : aujourd'hui)")
    args = parser.parse_args()
    date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)

    releves = []
    for nom, options in CONFIGS:
        print(f"… {nom}", flush=True)
        releves.append(mesurer(nom, options))

    avec = dossier / f"sannysoft-{date.isoformat()}.json"
    avec.write_text(json.dumps(releves, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sans = dossier / f"sannysoft-{date.isoformat()}.md"
    sans.write_text(rendre_page(releves, date), encoding="utf-8")
    print(avec)
    print(sans)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
