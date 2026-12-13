# Sannysoft — mesure du 2026-12-13

Page générée par `scripts/mesure_sannysoft.py` à partir de `sannysoft-2026-12-13.json` : ne pas la retoucher à la main, relancer la mesure.

`https://bot.sannysoft.com/` est une page de détection rendue par JavaScript ; elle note ce qu'un site
peut lire d'un navigateur. Quatre lancements réels : profil réécrit (défaut) et identité native, sans
interface puis avec. Lignes rouges (`td.failed`), UA annoncée, `sec-ch-ua`, `navigator.languages` et
géométrie de la fenêtre.

Deux lectures à faire avec ce qu'elles sont :

- les en-têtes sont lus à l'interception de la requête (le filtre et le CDP du moteur) ; en identité
  native, Chrome pose `Accept-Language` plus loin, dans son service réseau : il apparaît ici absent alors
  que le site le reçoit. `tests/test_furtivite_identite_locale.py` le lit sur un vrai serveur (faux site
  local) — c'est lui qui fait foi pour les en-têtes.
- une fenêtre avec interface ne dépasse pas l'écran de la machine : si l'écran du profil est plus grand
  que celui de l'hôte (2560×1440 sur un écran de 1680×1050), la fenêtre ouverte par l'OS est plus
  petite que la zone d'affichage du profil, et le moteur ramène la zone d'affichage à la fenêtre réelle
  (voir `DriverWisp._ajuster_fenetre_a_l_ecran`) — d'où un `inner` plus petit que le viewport du profil.

## Résumé

| configuration | lignes rouges | « HeadlessChrome » | langues | zone d'affichage | écran | dpr |
| --- | --- | --- | --- | --- | --- | --- |
| profil-headless | 0 | non | en-GB, en, en-US | 1920×1080 | 2560×1440 | 2 |
| profil-headful | 0 | non | en-US, en | 1728×940 | 1728×1117 | 2 |
| natif-headless | 0 | non | fr-FR, fr, en-US, en | 756×469 | 800×600 | 1 |
| natif-headful | 0 | non | fr-FR, fr, en-US, en | 1200×889 | 1680×1050 | 1 |

## profil-headless

- options : `{"headless": true}`
- durée : 6.3 s
- navigateur : `156.0.8078.4` ; titre de la page : « Antibot »
- profil : `profil-a917ddc6` (OS macos, locale en-GB, `Accept-Language` `en-GB,en;q=0.9,en-US;q=0.8`), zone d'affichage du profil 1920×1080, écran 2560×1440, dpr 2.0
- UA annoncée : `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36`
- `navigator.userAgentData` : Not:A-Brand/8, Chromium/156, Google Chrome/156 (platform macOS)
- `navigator.languages` : ['en-GB', 'en', 'en-US'] ; `navigator.language` : en-GB ; `navigator.webdriver` : False
- fenêtre : zone d'affichage 1920×1080, extérieur 1922×1160, écran 2560×1440 (disponible 2560×1440), dpr 2
- en-têtes reçus : `user-agent` = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36…`, `sec-ch-ua` = `"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"`, `accept-language` = `en-GB,en;q=0.9,en-US;q=0.8`

**Aucune ligne rouge.**

## profil-headful

- options : `{"headless": false}`
- durée : 7.6 s
- navigateur : `156.0.8078.4` ; titre de la page : « Antibot »
- profil : `profil-b4f230df` (OS macos, locale en-US, `Accept-Language` `en-US,en;q=0.9`), zone d'affichage du profil 1728×1037, écran 1728×1117, dpr 2.0
- UA annoncée : `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36`
- `navigator.userAgentData` : Not:A-Brand/8, Chromium/156, Google Chrome/156 (platform macOS)
- `navigator.languages` : ['en-US', 'en'] ; `navigator.language` : en-US ; `navigator.webdriver` : False
- fenêtre : zone d'affichage 1728×940, extérieur 1730×1020, écran 1728×1117 (disponible 1728×1117), dpr 2
- en-têtes reçus : `user-agent` = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36…`, `sec-ch-ua` = `"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"`, `accept-language` = `en-US,en;q=0.9`

**Aucune ligne rouge.**

## natif-headless

- options : `{"headless": true, "identite_native": true}`
- durée : 5.9 s
- navigateur : `156.0.8078.4` ; titre de la page : « Antibot »
- UA annoncée : `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36`
- `navigator.userAgentData` : Not:A-Brand/8, Chromium/156 (platform macOS)
- `navigator.languages` : ['fr-FR', 'fr', 'en-US', 'en'] ; `navigator.language` : fr-FR ; `navigator.webdriver` : False
- fenêtre : zone d'affichage 756×469, extérieur 756×556, écran 800×600 (disponible 800×600), dpr 1
- en-têtes reçus : `user-agent` = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36…`, `sec-ch-ua` = `"Not:A-Brand";v="8", "Chromium";v="156"`, `accept-language` = `None`
  - `Accept-Language` absent à l'interception : en identité native Chrome le pose dans son service réseau, après le filtre (le faux site local des tests le reçoit)

**Aucune ligne rouge.**

## natif-headful

- options : `{"headless": false, "identite_native": true, "channel": "chrome"}`
- durée : 5.8 s
- navigateur : `158.0.8127.108` ; titre de la page : « Antibot »
- UA annoncée : `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36`
- `navigator.userAgentData` : Chromium/158, Not.A/Brand/24, Google Chrome/158 (platform macOS)
- `navigator.languages` : ['fr-FR', 'fr', 'en-US', 'en'] ; `navigator.language` : fr-FR ; `navigator.webdriver` : False
- fenêtre : zone d'affichage 1200×889, extérieur 1200×976, écran 1680×1050 (disponible 1680×1020), dpr 1
- en-têtes reçus : `user-agent` = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36…`, `sec-ch-ua` = `"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"`, `accept-language` = `None`
  - `Accept-Language` absent à l'interception : en identité native Chrome le pose dans son service réseau, après le filtre (le faux site local des tests le reçoit)

**Aucune ligne rouge.**

