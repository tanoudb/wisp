# Banc du régime rapide, voie `api` sur Vinted — la vérification Cloudflare passe seule ; le `DefiNonPasse` après 30 s était la façade (décision du 17/12/2026)

Carte `t_effff457` (suite de `t_48cd82c2`, mesure v8 du 17/12 : verdict « annulé », `api.TRAVAUX_DEFAUT`
revenu à 4 ; rapport `docs/essais/regime-rapide-v8-2026-12-17.md`). Ce document **décide** comment mesurer
le plafond 2 (`api.lire_pages`, `workers` 4 → 8) après ce qui a été mesuré le 17/12 sur Vinted (accord
d'Ethan du 16/12 : seule cible réelle autorisée ; aucun compte réel, aucun CAPTCHA contourné). Sonde et
sorties sous le SSD : `ecosysteme-hermes/cache/sonde-vinted-v9-2026-12-17/`.

## Ce qui a été constaté (mesuré)

### 1. Le 403 du HTTP seul est une vérification Cloudflare, pas un blocage WAF

`curl_cffi` (empreintes `chrome`, `chrome136`, sans empreinte) sur la liste (`catalog?search_text=mini%20pc`)
et sur une fiche Vinted : **403**, `server: cloudflare`, **`cf-mitigated: challenge`**, `cf-ray` présent,
`content-type: text/html; charset=UTF-8`, corps de 9 362 à 10 586 o, `<title>Vinted</title>`, aucun
`<form id="challenge-form">`, aucun `cf-turnstile`, aucun `challenges.cloudflare.com` dans le corps ; durée
~2,1 s (`probe_http.py`). Un **blocage** Cloudflare (« Attention Required! | Cloudflare », 1020/1015) n'a
pas cet en-tête : c'est une **vérification** (`sentinelle.detecter_defi` rend `cloudflare` sur
`cf-mitigated: challenge`), que le HTTP seul ne peut pas passer (pas de JavaScript). La liste et les fiches se
lisent donc en navigateur, comme en v8 — ce n'est pas un réglage de plafond.

### 2. Dans un Chrome neuf, la vérification passe seule en ~2–5 s, sans clic ni compte

Chrome headful `channel=chrome`, contexte neuf, un onglet sur la première fiche (`probe.py`, `sonde.txt`) :

- `goto` rend **403** avec `cf-mitigated: challenge` ; titre **« Un instant… »**, texte « Please wait Nous
  vérifions que vous êtes humain. Cette opération peut prendre quelques secondes. » ; seul cookie posé :
  `__cf_bm`.
- en **~3 s** (sans clic, sans action), la page devient la fiche (« Mini PC Dell OptiPlex 3050 - Core
  i3-7100T | Vinted », HTML 1 840 463 o) et le contexte porte **`cf_clearance`** (cookie posé par la
  vérification passée).
- un second onglet dans le même contexte : **200** ; trois onglets ouverts ensuite : **200** chacun.

### 3. La façade la disait « non passée » après 30 s : en-têtes de la première réponse gardés à chaque tour

- `api.lire_page_detail(url, delai_defi_s=8)` lève `DefiNonPasse` : « Défi non passé pour … (après 8 s) :
  contenu (cloudflare) » en 9,67 s (`probe_bug.py`).
- Le mécanisme (`probe_bug.py`, `probe_bug2.py`) : la réponse du `goto` porte `cf-mitigated: challenge` ;
  `_attendre_fin_du_defi` passait ces **mêmes** `entetes` à `_nature_du_defi` à chaque seconde, et
  `sentinelle.detecter_defi(html, entetes)` rend `cloudflare` sur cet en-tête **même quand la page est
  passée** : `detecter_defi(html, entetes initiales)` = `cloudflare`, `detecter_defi(html, {})` = `None` ;
  `_nature_du_defi(html, texte, entetes initiales, demandes)` = `contenu (cloudflare)`, sans en-têtes = `None` ;
  `_attendre_fin_du_defi(page, 5, statut=403, entetes=entetes initiales, …)` = `(False, "contenu
  (cloudflare)")` après 5,03 s sur une page déjà passée (titre réel, `cf_clearance` posé à 3 s).
- Même mécanisme pour la liste `demandes` (`_demandes_de`, `page.on("request")`) : une sous-ressource
  `challenges.cloudflare.com/…` demandée par la vérification n'était jamais effacée et gardait la nature
  « contenu (sous-ressource demandée : …) » à chaque tour.
- La `Reponse` gardait aussi le statut et les en-têtes de la vérification (403, `cf-mitigated: challenge`) :
  même quand la page relue était lue, `connecteur.lire_fiches` de Stok (statut ≥ 400 → « HTTP 403 », fiche
  non lue) l'aurait écartée. `lire_page_detail` rend désormais le statut, les en-têtes, l'adresse finale et
  le corps de la **page relue** (dernière réponse de navigation) ; un défi qui passe n'est plus une `Reponse`
  403.

### 4. Pourquoi la mesure v8 a vu « `workers` défis par passe »

Dans chaque passe d'un Chrome neuf, la rafale initiale de `workers` onglets reçoit la vérification ; elle
passe seule en ~2–5 s et pose `cf_clearance` ; la façade la disait non passée à 30 s (`DefiNonPasse`,
exception) ; les adresses suivantes, avec le cookie, rendent 200. Les **96 « défis » de v8** étaient donc
96 vérifications **passées**, mal jugées ; le verdict « annulé » de v8 reposait sur ce faux négatif, et
`workers=8` n'a jamais lu 8 adresses de front : 8 restaient bloquées par l'exception, 4 seulement étaient
lues après. La mesure v8 reste écrite telle quelle (elle rapporte ce que la façade rendait) ; son verdict ne
vaut plus comme mesure du plafond 2.

### 5. Mesure du correctif (sonde du correctif, pas une mesure du plafond 2)

`api.lire_pages` de la copie `wt/t_effff457` avec le correctif, `workers=4`, `delai_defi_s=30`, même jeu v8
(`probe_fix.py`) : **1 adresse** → 5,13 s, statut 404 (`items/11244695050` : fiche retirée entre 12:35 et
12:40, « Page not found ») ; **8 adresses** → 14,46 s, **7 fiches lues** (statut 200, `ld+json` Product,
titre et prix), 1 fiche retirée (404), **0 `DefiNonPasse`** ; étape `défi` : 4 126–4 810 ms pour les 4
premières adresses (la rafale qui passe la vérification), 302–543 ms pour les 4 suivantes (la vérification
une fois). Aucun seuil de verdict n'a été changé.

## Décision

1. **Pas de profil/session persistant, pas d'échauffement : la voie `api` garde le Chrome neuf**
   (`api.lire_pages(urls, workers=w)`, un Chrome par passe, un onglet par adresse, contexte neuf). La
   vérification Cloudflare de la rafale initiale passe seule en ~2–5 s (`cf_clearance` posée), sans clic,
   sans compte, sans CAPTCHA ; elle n'est plus une exception. Aucun changement de conduite dans `src/` pour
   le plafond 2 : `api.TRAVAUX_DEFAUT` reste **4**.
2. **Correctif de la façade (fait dans cette carte, commit séparé)** :
   - `_suivre_le_document` (branché sur `response` avant `goto`) suit le **document courant** : dernière
     réponse de navigation (en-têtes remplacés, demandes de ce document seules dans `demandes`, vidées) ;
     seules les navigations du cadre principal comptent (`is_navigation_request`, `frame == main_frame`).
   - `_attendre_fin_du_defi` et `_attendre_fin_du_defi_async` jugent sur ces en-têtes et demandes du
     document courant : une vérification qui se recharge passe ; un en-tête `cf-mitigated: challenge` ou une
     demande `challenges.cloudflare.com` d'une vérification ne juge plus le document suivant.
   - La `Reponse` (statut, en-têtes, adresse finale, corps) est celle de la **dernière réponse de
     navigation** : 200/404 de la page relue, pas 403 de la vérification (Stok `connecteur.lire_fiches` ne
     l'écarte plus comme « HTTP 403 »).
   - Un défi qui reste après `delai_defi_s` (30 s, inchangé) lève toujours `DefiNonPasse` ; un blocage
     lève toujours tout de suite ; le geste 429 (`_attente_de_limite` 2 s puis 4 s, `ESSAIS_LIMITE` 2,
     `_Porte` resserrée à 1) ne change pas.
   - Tests : `tests/test_api_detail.py` (vérification `403` + `cf-mitigated: challenge` qui recharge en 200
     en 2 s → `Reponse` 200, sans l'en-tête ; en-tête qui dure avec titre anodin ; sous-ressource
     `challenges.cloudflare.com` ; `_suivre_le_document` : sous-ressource ignorée, navigation remplace) et
     `tests/test_api_lot.py` (même cas en asynchrone). Vus rouges avant le correctif : le faux négatif de
     l'en-tête aurait levé `DefiNonPasse` après 30 s.
3. **Protocole v9 écrit d'avance** (`docs/ia/objectifs-et-metriques-v9.md`) : le plafond 2 (4 contre 8) se
   mesure sur Vinted avec la façade corrigée, **même jeu** (8 blocs de 12, appariement par bloc, même règle de
   verdict que v6/v8), la liste page 1 relue en navigateur **une fois avant les deux bras** (les annonces
   changent : une fiche du jeu v8 rend maintenant 404). Si le verdict est « gardé », `TRAVAUX_DEFAUT` passe à
   8 ; sinon (annulé ou non démontré), le changement 4 → 8 reste annulé et `TRAVAUX_DEFAUT` reste 4.
4. **Le HTTP seul reste hors jeu sur Vinted** : 403 `cf-mitigated: challenge` sur la liste et les fiches
   (vérification, pas blocage WAF) ; la liste se lit en navigateur, comme en v8.

## Suite

Carte `core` : mesurer le plafond 2 sur Vinted avec le protocole v9 et la façade corrigée (sonde v9 :
copie de `sonde_vinted_v8.py` avec le protocole v9, `liste` relu avant `mesurer`, 16 passes, rapport
`docs/essais/regime-rapide-v9-<date>.md`, verdict gardé → `TRAVAUX_DEFAUT = 8`, sinon reste 4).
