# Datasets publics de sessions humaines — à récupérer pour calibrer (08/12/2026)

Demandé par l’équipe : des **jeux de données open source de vraies sessions humaines** (souris, défilement, frappe),
à récupérer pour nourrir et valider notre lecture humaine. Ça complète les traces d'Omniread (380 traces, ~890 Ko,
trop minces et trop mobiles). But : que Wisp **bouge et lise comme un humain**, et qu'on puisse **vérifier** qu'il
tombe dans le nuage « humain » et pas « robot ».

## Souris et défilement (trajectoire, pauses, scroll)

| Jeu | Signal | Taille | Licence | Source |
|---|---|---|---|---|
| **AdSERP** | souris + clics + **défilement** (le seul avec scroll) | 47 pers., 2 776 essais (~21 s) | CC BY 4.0 | zenodo.org/records/15236546 |
| **Freihaut & Göritz MouseTask** | souris | 179 pers., 10 783 essais (~10 s) | CC BY 4.0 | zenodo.org/records/6559329 |
| **DUX** | souris + clavier + clics + défilement (formulaires web) | 36 sessions | CC BY 4.0 | zenodo.org/records/7778612 |
| **Bogazici / BOUN** | usage libre bureau 1 mois (déplacement, glisser, clic) | 24 pers., 2 550 h | CC BY 4.0 | data.mendeley.com (DOI 10.17632/w6cxr8yc7p.2) — zip 4,9 Go |
| **SapiMouse** | souris (déplacement, point-clic, glisser), via appli JS | 120 pers. | pas de licence formelle (recherche) | ms.sapientia.ro/~manyi/sapimouse |
| **Chao Shen** | souris statique + continu | — | CC BY 4.0 | figshare (403 pour certains ; « meilleur ajout suivant » selon motorprint) |

Note : SapiMouse est collecté par une appli JavaScript dans le navigateur de l'utilisateur — **la même méthode que
notre relevé Omniread** : format très proche du nôtre.

## Clavier (rythme de frappe)

| Jeu | Signal | Taille | Licence | Source |
|---|---|---|---|---|
| **Aalto 136M Keystrokes** | texte libre, horodatage par touche | 168 000 pers., 136 M touches (16 Go décompressé) | recherche / non commercial + attribution | userinterfaces.aalto.fi/136Mkeystrokes |
| **KeyRecs** | texte libre, temps de digraphes (hold, DD, DU, UD, UU) | 100 pers. | CC BY 4.0 | zenodo.org/records/7886743 |
| **CMU Keystroke Benchmark** | mot de passe fixe tapé 400× | 51 pers. | pas de licence formelle (« freely available », citer) | cs.cmu.edu/~keystroke/DSL-StrongPasswordData.csv |

## Étiquetés humain vs robot — pour se valider (pas pour imiter)

| Jeu | Signal | Taille | Licence | Source |
|---|---|---|---|---|
| **CaptchaSolve30k** | souris, sessions de résolution de CAPTCHA, étiqueté bot/humain | 30 000 sessions | Apache-2.0 | huggingface.co/datasets/T40/CaptchaSolve30k |
| **Balabit Mouse Dynamics Challenge** | souris sur bureau distant, sessions « legal/illegal » | 10 pers. | pas de licence stipulée | GitHub (balabit) |
| **DELBOT-Mouse** | souris humain + bot, plusieurs résolutions | — | — | GitHub (chrisgdt) |
| **ReMouse** | sessions **répétées du même humain** (détection de rejeu) | — | conditions IEEE DataPort | IEEE DataPort |

**motorprint** (github.com/brainfish-ai/motorprint) : un détecteur ouvert (~5 Ko, pointeur/scroll/frappe) entraîné
sur six de ces jeux. Double intérêt : (1) catalogue tout prêt de données ouvertes, avec licences et commandes de
téléchargement ; (2) **détecteur open source qu'on peut faire tourner contre Wisp** — une seconde mesure, gratuite,
en plus de notre Arena.

## Référence de méthode (générer de l'humain, pas des données)

- **SapiAgent** (IEEE 2021) : réseau profond qui génère des trajectoires de souris d'allure humaine. C'est la
  piste pour notre générateur de trajectoire, au-delà du bruit pixel actuel.

## Licences — décision de l’équipe (dite une fois)

- **Utilisables dans un produit client** (attribution, commercial permis) : les **CC BY 4.0** (AdSERP, Freihaut,
  DUX, BOUN, KeyRecs, Chao Shen) et **Apache-2.0** (CaptchaSolve30k). CMU : « freely available », citer.
- **Calibration interne oui, livraison client non** : **Aalto 136M** (recherche / non commercial).
- **Recherche seulement tant que non vérifié** : SapiMouse, Balabit, DELBOT (pas de licence claire). ReMouse :
  conditions IEEE DataPort à lire.

## Ce que ça nous donne

1. **Calibration** : beaucoup plus de vrai mouvement humain qu'Omniread — surtout le **défilement** (AdSERP), le
   **bureau long** (BOUN) et le **rythme de frappe** (Aalto, KeyRecs). De quoi caler les durées de page, les pauses,
   la courbure de trajectoire, le rythme clavier.
2. **Validation** : les jeux étiquetés (CaptchaSolve30k, Balabit) + le détecteur ouvert motorprint permettent de
   vérifier que le comportement généré par Wisp **tombe dans le nuage humain**, pas dans le nuage robot.
3. **Aussi utile à la mesure (Arena)** : fournir des « humains connus » pour régler les détecteurs qui bloquent
   aujourd'hui à tort (trajectoire trop linéaire, position d'écran) — point qui attend justement des humains connus.

## Limites (à dire franchement)

- **Généralisation faible** d'une population à l'autre : un détecteur ouvert passe de très bon à ~35 % de faux
  positifs sur une population nouvelle. Donc ça calibre la **plausibilité**, ça ne garantit pas de passer un vrai WAF.
- **Scroll mince** : seul AdSERP a le défilement, et sans le delta de molette. **Skew bureau** sur la plupart.
- **Contextes de collecte ≠ « lire une annonce »** (bureau distant, résolution de CAPTCHA, formulaires, pages de
  résultats). Nos traces Omniread restent le signal le **plus proche de notre usage** : les datasets publics sont
  la grosse base générique, Omniread le calage fin.

## Prochaine étape

1. **Décision licences de l’équipe** → on fixe le sous-ensemble utilisable (par défaut : les CC BY 4.0 + Apache-2.0).
2. **Télécharger ce sous-ensemble sur le SSD** (pas le disque interne : BOUN 4,9 Go, Aalto 16 Go décompressé),
   un dossier par jeu, licence et source gardées à côté.
3. **Convertir au format trace de Wisp** (mêmes champs que `releve.js`) → une **source injectable** du plan de
   lecture. Le chantier « lecture humaine » en cours conçoit déjà le point de branchement pour ça.

Commandes de téléchargement de référence (sous-ensemble CC BY / Apache, à lancer vers le SSD, non lancées ici) :

```bash
# un dossier par jeu, sur le SSD ; garder licence + source à côté
# AdSERP (souris + scroll)   : https://zenodo.org/records/15236546  (mouse-movement-data.zip, trial-metadata.zip)
# Freihaut & Göritz          : https://zenodo.org/records/6559329   (MouseTask_dataset.json.gz)
# DUX                        : https://zenodo.org/records/7778612   (v1.csv)
# BOUN (4,9 Go, zip scindé)  : https://data.mendeley.com  DOI 10.17632/w6cxr8yc7p.2
# KeyRecs                    : https://zenodo.org/records/7886743   (free-text.csv)
# CMU (citer)                : https://www.cs.cmu.edu/~keystroke/DSL-StrongPasswordData.csv
# CaptchaSolve30k (étiqueté) : huggingface.co/datasets/T40/CaptchaSolve30k
```

## État du téléchargement (08/12) — sous-ensemble libre sur le SSD

Fait : **6 jeux sur 7** sur le SSD (`datasets-sessions-humaines/`, ~4,9 Go), chacun avec sa licence et sa source
(`LICENCE.txt`, `SOURCE.txt`) et un index `README.md`. AdSERP (11 Mo), Freihaut (50 Mo), DUX (256 Mo),
KeyRecs (25 Mo), CMU (5 Mo), CaptchaSolve30k (4,5 Go, étiqueté humain/bot). **BOUN en attente** : Mendeley
renvoie 403 à un client anonyme (même avec en-tête navigateur), à récupérer via un navigateur
(`boun-mouse/PENDING.txt`). Aalto, SapiMouse, Balabit, DELBOT, ReMouse non pris (licence non commerciale ou
non claire : décision de l’équipe).

Reste : convertir au format trace (source injectable du plan de lecture) ; valider sur les jeux étiquetés.
