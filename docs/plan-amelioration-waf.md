# Plan d'amélioration anti-WAF — Wisp

> Date : 18/12/2026
> Auteur : session d'analyse (aucun code modifié)
> Branche analysée : `hermes-dev` (675 commits, ~54 000 lignes)

---

## 1. Diagnostic de l'existant

### 1.1 Ce qui est solide

**Furtivité navigateur (12 scripts JS, ~1 650 lignes)**

| Script | Rôle | Points forts |
|---|---|---|
| `navigateur.js` | Cœur : `natif()`, plugins, permissions, `window.chrome`, `userAgentData` | Résiste aux tests `toString()`, prototype et rebrowser ; patch direct sans Proxy (détectable) |
| `headless.js` | `webdriver`, `hasFocus`, `speechSynthesis`, `mediaDevices`, `performance.memory`, `PerformancePaintTiming` | Couvre les 6 signaux headless classiques + FirstPaint/FCP injectés |
| `canvas.js` | Bruit déterministe par profil (xorshift32) | Hash stable par session, différent entre profils |
| `webgl.js` | Paramètres GPU corrélés à l'OS, extensions filtrées, `readPixels` bruité | Corrélation Apple Metal / D3D11 / Mesa ; shader precision cohérente |
| `audio.js` | Bruit ~1e-7 sur `OfflineAudioContext` + `getOutputTimestamp` | Invisible, déterministe |
| `polices.js` | Défense contre l'énumération de polices (offsetWidth, getBoundingClientRect, getClientRects, Range, SVG, FontFaceSet.check, measureText) | Très complet : couvre Element, Range (anti-CreepJS), SVG et CSS font-check |
| `codecs.js` | `canPlayType` retourne les bonnes valeurs (H.264 = "probably", etc.) | Simple et efficace |
| `environnement.js` | Écran, WebRTC, batterie, connexion, Intl | Prévention de fuite IP WebRTC (SDP scrubbing + ICE vide) |
| `workers.js` | Propagation dans Workers et SharedWorkers | Intercepte constructeurs, blobs, module workers |
| `cdp.js` | Timing des méthodes console, corrections `enumerable` | Contrecarre la détection CDP par timing |
| `automation.js` | Nettoyage de 20+ globales d'automatisation, CSS media queries, `performance.now()` à 100 µs | Dernière couche, efface les traces |
| `webgpu.js` | GPU.requestAdapter() → null sur Linux sans GPU | Cas précis, fait le minimum |

**Profils et cohérence**

- 23 machines réalistes (macOS M1–M5 Pro, Windows NVIDIA/AMD/Intel, Linux Mesa/NVIDIA/AMD) avec corrélation GPU ↔ OS ↔ cœurs ↔ mémoire ↔ résolutions.
- Chrome 129–132 avec UA complète.
- 7 locales (fr-FR, en-US ×3 fuseaux, en-GB, de-DE, es-ES) avec timezone et Accept-Language corrélés.
- Polices par OS (19 macOS, 19 Windows, 14 Linux).
- Extensions WebGL filtrées par rapport au vrai backend.

**Verrou d'empreinte (`verrou.py`)**

- Lie le profil navigateur ET la cible TLS (JA3/JA4 via `curl_cffi`, ex. `chrome131`) en un seul objet.
- Vérification de cohérence : TLS ↔ version Chrome ↔ Client Hints.
- Détection de dérive (GPU, canvas, audio, timezone, locale, écran).
- Digeste SHA-256 stable pour identifier un profil.

**Empreinte TLS et HTTP/2**

- `curl_cffi` rejoue la poignée TLS et les trames HTTP/2 de Chrome (impersonation par version).
- Transport à deux niveaux : `NU` (httpx, honnête) → `EMPREINTE` (curl_cffi, Chrome) avec escalade automatique sur détection WAF.
- En-têtes WAF reconnus : `cf-mitigated`, `x-datadome`, `x-px-blocked`, `x-amzn-waf-action`, `x-kpsdk-ct`.
- Cookies de défi reconnus : 15+ patterns (cf_clearance, datadome, _px*, incap_ses*, reese84, _abck, etc.).

**Proxy par identité (`proxy_identite.py`)**

- Relais local (127.0.0.1) qui isole Chrome des identifiants du proxy réel.
- Jeton aléatoire en mémoire seule (Proxy-Authorization), comparé en temps constant.
- Support HTTP et SOCKS5.
- Périmètre réseau : Chrome n'a aucun chemin direct vers Internet.
- Aucun repli sur connexion directe (sauf `local` pour le frontal Arena).

**Comportement humain**

- Souris : trajectoire minimum-jerk (Flash & Hogan 1985), loi de Fitts, tremor physiologique AR(2) 8–12 Hz, dépassement avec sous-mouvements.
- Clavier : digraphes (Card, Moran & Newell 1983), distribution ex-gaussienne, simulation de fautes de frappe + correction.
- Défilement : mode trackpad (profil en cloche + inertie) et mode molette (ticks discrets, intervalles log-normaux).
- Rythme : marche aléatoire multiplicative pour l'auto-corrélation temporelle.

**En-têtes (`entetes.py`)**

- 3 couches pour retirer HeadlessChrome : arg de lancement, CDP `setUserAgentOverride`, filtre réseau.
- Alignement `Accept-Language` ↔ `navigator.languages`.
- Parsing `sec-ch-ua` depuis la marque Chrome du profil.
- Génération `x-client-data` protobuf pour les hôtes Google.

**Résolution de défis**

- Cloudflare managed + interactive (Turnstile checkbox avec SimulateurSouris).
- Proof-of-work (attente de la résolution SHA-256 côté navigateur).
- Google consent et OneTrust (popups cookies).
- Détection de 7 types : DATADOME_SLIDER, TURNSTILE, RECAPTCHA_V2, RECAPTCHA_V3, AKAMAI, CLOUDFLARE_MANAGED, INCONNU.

---

### 1.2 Faiblesses et lacunes

#### Priorité haute (ce qui fait échouer des pages aujourd'hui)

| # | Faiblesse | Détail | Impact |
|---|---|---|---|
| F1 | **Pas de solveur DataDome** | Le slider DataDome est détecté (`x-datadome`, `DATADOME_SLIDER`) mais jamais résolu. Les sites DataDome (Vinted secondaire, Foot Locker, etc.) restent bloqués. | Sites DataDome inaccessibles |
| F2 | **Pas de solveur Akamai** | Détection par cookies (`ak_bmsc`, `bm_sz`, `bm_sv`) et en-tête (`x-kpsdk-ct`), mais aucun code de résolution. | Sites Akamai inaccessibles |
| F3 | **Turnstile limité aux clés de test** | `turnstile.py` gère l'auto-validation par clé de test. Les vrais Turnstile en production passent par `cloudflare.py` (clic sur checkbox dans l'iframe), mais les challenges avancés (preuves navigateur, challenges interactifs multi-étapes) ne sont pas couverts. | Échecs sur Turnstile renforcé |
| F4 | **Versions Chrome 129–132 seulement** | Chrome est à la version 131+ en production. Les versions 133+ manquent dans `CHROME_VERSIONS` et dans les cibles `curl_cffi`. Un profil qui annonce Chrome 129 avec le TLS de Chrome 132 sera incohérent dès la prochaine rotation. | Risque de détection croissant |
| F5 | **WebGPU : fuite si l'hôte a un GPU** | `webgpu.js` ne gère que le cas « Linux sans GPU » (adapter → null). Si l'hôte a un GPU, `GPUAdapter.info` expose le vrai matériel, incohérent avec le GPU WebGL du profil. | Incohérence détectable |

#### Priorité moyenne (améliorations défensives)

| # | Faiblesse | Détail | Impact |
|---|---|---|---|
| F6 | **Pas de solveur PerimeterX / HUMAN** | Détection (`_px*`, `x-px-blocked`) mais aucun code de résolution. | Sites PerimeterX bloqués |
| F7 | **Pas de solveur Kasada** | Listé dans `FOURNISSEURS_ANTI_ROBOT` mais aucun code spécifique. | Sites Kasada bloqués |
| F8 | **Pas de stratégie de rotation de profil** | Le `Verrou` lie un profil à une identité, mais rien ne gère la situation où un profil est « grillé » (trop de challenges, ban d'IP). Pas de signal de burn-out ni de remplacement automatique. | Dégradation progressive sans récupération |
| F9 | **Pas de gestion des cookies WAF entre sessions** | Les cookies de défi (`cf_clearance`, `datadome`, etc.) sont reconnus mais pas persistés ni réutilisés entre les sessions navigateur. Chaque nouvelle session repart de zéro. | Challenges inutiles, ralentissement |
| F10 | **`navigator.connection` basique** | `environnement.js` pose un jitter temporel mais pas de variation réaliste du `rtt` et `downlink` corrélés au type de connexion (`4g` → rtt ~50–100 ms, pas 150 ms). | Signal mineur de détection |
| F11 | **Pas de gestion du `Permissions-Policy` / `Accept-CH`** | Le serveur peut envoyer `Accept-CH` demandant des Client Hints supplémentaires (UA-Full-Version-List, Architecture, Bitness, Model). Le navigateur les envoie par défaut, mais `entetes.py` ne contrôle pas ces en-têtes additionnels dans le chemin rapide (curl_cffi). | Incohérence possible sur le chemin rapide |

#### Priorité basse (nettoyage et dette technique)

| # | Faiblesse | Détail |
|---|---|---|
| F12 | **`iframes.js` = code mort** | Noté dans `patches.py` : Patchright gère les iframes nativement, l'ancien script était détecté par rebrowser. Fichier présent mais jamais injecté. |
| F13 | **35 branches locales fusionnées** | Sur 37 branches locales, 35 sont déjà fusionnées dans `hermes-dev` (`wt/t_*`). 4 ont encore un worktree actif. |
| F14 | **Pas de mise à jour automatique des profils** | L'ajout de nouvelles versions Chrome, de nouveaux GPU ou de nouvelles résolutions est entièrement manuel. |

---

## 2. Plan d'amélioration

### Phase 1 — Mise à jour et cohérence (effort faible, impact immédiat)

| Action | Effort | Impact | Détail |
|---|---|---|---|
| **A1. Ajouter Chrome 133+** | 2 h | Élevé | Ajouter les versions 133, 134 dans `CHROME_VERSIONS` du générateur ET vérifier que `curl_cffi` supporte `chrome133` / `chrome134` comme cible d'impersonation. Mettre à jour les UA. |
| **A2. Corriger WebGPU** | 2 h | Moyen | Quand le profil déclare un GPU, `webgpu.js` doit renvoyer un `GPUAdapterInfo` cohérent (vendor, architecture, description, device) au lieu de laisser fuir le vrai matériel. Quand le profil ne déclare pas de GPU, adapter → null (déjà fait). |
| **A3. Supprimer `iframes.js`** | 15 min | Nettoyage | Supprimer le fichier et son import éventuel (déjà non injecté mais présent dans le répertoire). |
| **A4. Nettoyer les branches fusionnées** | 30 min | Nettoyage | `git branch --merged hermes-dev | grep wt/ | xargs git branch -d` pour les 35 branches fusionnées. Supprimer les 4 worktrees orphelins si leur branche est fusionnée (`git worktree remove`). Vérifier d'abord qu'aucun fichier non versionné n'y reste. |
| **A5. Client Hints sur chemin rapide** | 3 h | Moyen | Dans le chemin `EMPREINTE` (curl_cffi), ajouter les en-têtes `Sec-CH-UA-Full-Version-List`, `Sec-CH-UA-Platform-Version`, `Sec-CH-UA-Arch`, `Sec-CH-UA-Bitness` cohérents avec le profil. |

### Phase 2 — Solveurs WAF manquants (effort moyen, impact élevé)

| Action | Effort | Impact | Détail |
|---|---|---|---|
| **A6. Solveur DataDome slider** | 2–3 j | Élevé | DataDome présente un slider CAPTCHA dans une iframe. Approche : détecter l'iframe DataDome, simuler le mouvement de slider avec `SimulateurSouris` (comme Turnstile). Étudier la structure du DOM DataDome (balise `#datadome-container` ou iframe `geo.captcha-delivery.com`). Mesurer avant/après sur un site DataDome connu. |
| **A7. Solveur Akamai Bot Manager** | 3–5 j | Élevé | Akamai utilise un script `_bm*` qui collecte des signaux navigateur (sensor data) et envoie un cookie `_abck`. Approche : laisser le script Akamai s'exécuter dans le vrai Chromium (il est déjà couvert par les 12 scripts de furtivité), attendre le cookie `_abck`, détecter si le challenge est passé (cookie valide vs. rejeté). Le vrai travail est de s'assurer que les scripts de furtivité résistent au sensor data d'Akamai. |
| **A8. Solveur PerimeterX / HUMAN** | 3–5 j | Moyen | Similaire à Akamai : script JS côté client (`_px*`), collecte de signaux, cookie de validation. Approche : identifier les signaux spécifiques que PerimeterX mesure (souvent liés à l'événementiel souris/clavier), s'assurer que le comportement humain simulé les satisfait. |
| **A9. Améliorer la résolution Turnstile** | 2–3 j | Moyen | Couvrir les challenges Turnstile avancés : preuves navigateur (vérification que le navigateur exécute correctement du WASM/JS), challenges multi-étapes. Tester sur des sites en production avec Turnstile renforcé. |

### Phase 3 — Résilience et rotation (effort moyen, impact moyen)

| Action | Effort | Impact | Détail |
|---|---|---|---|
| **A10. Stratégie de rotation de profil** | 2 j | Moyen | Ajouter un signal de « profil grillé » : si un profil accumule N challenges ou bans en T minutes, le marquer comme compromis et en générer un nouveau. Intégrer ce signal dans le Thompson Bandit existant. |
| **A11. Persistance des cookies WAF** | 1 j | Moyen | Persister les cookies de validation WAF (`cf_clearance`, `datadome`, etc.) entre les sessions navigateur d'une même identité, avec TTL. Évite de repasser les challenges à chaque session. |
| **A12. Enrichir `navigator.connection`** | 4 h | Faible | Corréler `rtt`, `downlink` et `effectiveType` de façon réaliste : 4g → rtt 20–80 ms, downlink 5–15 Mbps ; variations log-normales autour de la médiane plutôt que jitter uniforme. |
| **A13. Mise à jour semi-automatique des profils** | 2 j | Moyen | Script qui lit les versions Chrome stables depuis Chromium releases, vérifie la compatibilité `curl_cffi`, et propose un patch de `CHROME_VERSIONS`. Alerter quand la plus récente version supportée a plus de 2 mois. |

### Phase 4 — Défense en profondeur (effort élevé, impact défensif)

| Action | Effort | Impact | Détail |
|---|---|---|---|
| **A14. Solveur Kasada** | 5+ j | Faible (peu de sites) | Kasada utilise un challenge JavaScript (`ips.js`) avec obfuscation lourde. Approche similaire à Akamai : laisser le script s'exécuter dans Chromium, s'assurer que l'environnement de furtivité le satisfait. Complexe car le script est régulièrement mis à jour. |
| **A15. Solveur Incapsula/Imperva** | 3–5 j | Faible | Imperva utilise des cookies (`incap_ses_*`, `visid_incap_*`) et un challenge JS. Similaire aux autres : détection + exécution dans le navigateur patchée. |
| **A16. Fingerprint réseau avancé** | 5+ j | Défensif | Pour le chemin navigateur (Patchright) : vérifier que les trames HTTP/2 SETTINGS, WINDOW_UPDATE et PRIORITY sont celles d'un vrai Chrome (elles devraient l'être, Patchright utilise Chromium réel, mais à vérifier après proxy). Pour le chemin rapide : vérifier la conformité JA4+ (incluant les extensions TLS et l'ordre ALPN). |
| **A17. Rotation du `x-client-data` Google** | 1 j | Défensif | Le protobuf `ClientVariations` généré par `entetes.py` est statique par session. Les vrais Chrome le mettent à jour quand les field trials changent. Rafraîchir périodiquement les variations. |

---

## 3. Matrice impact / effort

```
                    Effort faible       Effort moyen        Effort élevé
                  ┌─────────────────┬──────────────────┬──────────────────┐
Impact élevé      │ A1 Chrome 133+  │ A6 DataDome      │                  │
                  │ A5 Client Hints │ A7 Akamai        │                  │
                  ├─────────────────┼──────────────────┼──────────────────┤
Impact moyen      │ A2 WebGPU       │ A8 PerimeterX    │ A14 Kasada       │
                  │                 │ A9 Turnstile+    │ A16 Fingerprint  │
                  │                 │ A10 Rotation     │      réseau      │
                  │                 │ A11 Cookies WAF  │                  │
                  │                 │ A13 Auto-profils │                  │
                  ├─────────────────┼──────────────────┼──────────────────┤
Impact faible     │ A3 iframes.js   │ A12 Connection   │ A15 Imperva      │
                  │ A4 Branches     │ A17 x-client-data│                  │
                  └─────────────────┴──────────────────┴──────────────────┘
```

---

## 4. Planning recommandé

**Semaine 1** — Phase 1 (A1–A5) : mise à jour Chrome, WebGPU, nettoyage, Client Hints.
Résultat attendu : profils à jour, cohérence renforcée, dette technique réduite.

**Semaines 2–3** — Phase 2 (A6–A9) : solveurs DataDome et Akamai en priorité.
Résultat attendu : les deux WAF les plus courants après Cloudflare sont couverts.

**Semaine 4** — Phase 3 (A10–A13) : rotation, persistance, profils semi-automatiques.
Résultat attendu : résilience accrue, moins de challenges répétés.

**Semaines 5+** — Phase 4 (A14–A17) : défense en profondeur selon les besoins terrain.
Résultat attendu : couverture complète des WAF rencontrés.

---

## 5. Méthode de validation

Chaque action suit le protocole du **régime rapide** (`docs/regles.md`) :

1. **Mesurer avant** : taux de challenge/403 sur un panel de sites représentatifs (au moins un par WAF ciblé).
2. **Un seul changement à la fois** : une action = une branche = une mesure.
3. **Mesurer après** : même panel, mêmes conditions (même proxy, même heure ±2h).
4. **Verdict** : amélioration ≥ seuil → fusionner ; aucun effet → abandonner ; régression → annuler.
5. **Journal** : entrée datée dans `notes/ia/journal.md` avec les chiffres.

---

## 6. Notes

- Ce document est un **plan**, pas du code. Aucun fichier source n'a été modifié.
- Les estimations d'effort supposent une connaissance du code existant (1ère contribution : ×1,5).
- Les solveurs WAF (A6–A9, A14–A15) dépendent de la structure des challenges, qui évolue. Chaque solveur nécessite une phase de recherche sur le DOM et le protocole du WAF ciblé avant l'implémentation.
- La furtivité existante est d'un niveau élevé : les 12 scripts JS, le verrou d'empreinte et le comportement humain scientifiquement calibré forment une base solide. Les améliorations proposées sont des extensions, pas une refonte.
