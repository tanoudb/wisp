# Stratégie d'acquisition : multi-sources, recoupement, volume (08/12/2026)

Note de cadrage, écrite après le rejeu leboncoin du 08/12 (bloqué par DataDome à la 6ᵉ page, pas sur l'empreinte).
Décidée avec l’équipe. À relire avec la vision produit (le moteur choisit lui-même la meilleure méthode d'extraction).

## Le constat
- Les sites « forteresses » (DataDome, Kasada, Akamai, HUMAN, Imperva, Cloudflare Enterprise) sont un jeu du chat
  et de la souris permanent, qui brasse beaucoup d'argent. **Un acteur seul ne gagne pas cette course de vitesse.**
  L’équipe, 08/12 : « on peut pas égaler un site qui mise tout sur la sécurité ».
- Diagnostic leboncoin (08/12) : notre Chrome a lu la liste + 4 fiches **sans défi** ; le CAPTCHA n'est tombé qu'à
  la 6ᵉ page. L'empreinte a tenu : c'est le **volume / comportement de session** qui a fait durcir la protection.

## Le principe : ne pas avoir besoin de gagner la course
1. **Choisir la source la plus facile.** La plupart des données publiques existent à plusieurs endroits (API ouverte,
   open-data, sitemap, agrégateur moins protégé, cache). Pour une donnée demandée, Wisp prend d'abord la source la
   moins protégée et la moins coûteuse, pas la forteresse.
2. **Recoupement multi-sources.** La même donnée vue sur 2-3 sources : (a) qualité, par vérification croisée (une
   valeur qui diverge est signalée, pas prise en silence) ; (b) **répartition du volume**, donc aucun site ne nous
   voit assez pour nous signaler.
3. **Budget de volume par site et par IP**, étalé dans le temps et entre sources, sous le seuil comportemental.
   C'est le levier qui nous a manqué chez leboncoin (bascule à la 6ᵉ page).
4. **S'arrêter proprement sur une forteresse** (déjà fait : lire ce qu'on peut, stopper au CAPTCHA) plutôt que
   s'acharner. La forteresse se contourne par les côtés (autres sources), pas par la porte.

## Les techniques « pro » triées (contre nos limites et notre économie)
- **Empreinte + comportement humain** : oui, travail en cours. Marge surtout côté comportement ; l'empreinte native
  est déjà quasi au niveau de l'état de l'art (détecteurs publics, 17/11).
- **Proxies mobiles / résidentiels 4G-5G (CGNAT)** : efficaces et légitimes, mais **payant → décision de l’équipe**
  (coût récurrent + conditions des sites). La coordination ne souscrit rien seule.
- **Reverse-engineering du token d'un WAF (`_abck` Akamai, `x-kpsdk-ct` Kasada, token DataDome)** : tapis roulant —
  casse à chaque mise à jour du WAF (parfois hebdomadaire), maintenance sans fin. **Mauvaise économie pour nous.**
- **Solvers de CAPTCHA, tokens achetés (Discord/Telegram), fermes de téléphones** : **hors de nos limites et hors
  stratégie.** Aucun solveur de CAPTCHA (règle tenue) ; pas de marché gris ; pas d'infrastructure matérielle lourde.

## Ce que ça veut dire pour Wisp (produit)
- **Brique « choix de source »** : pour une donnée demandée, connaître plusieurs sources candidates et les classer par
  coût / risque / protection ; commencer par la plus facile ; n'aller vers une source protégée qu'en dernier recours.
- **Brique « budget de volume »** : par site, par IP, par jour ; réparti dans le temps ; déclenche le recoupement sur
  une autre source plutôt que de pousser le volume sur une seule.
- **Recoupement** : fusionner les données de plusieurs sources, signaler les divergences, ne jamais inventer.
- Garder le comportement actuel sur forteresse (arrêt propre).

## Comment on mesure chez nous (pas de vrai WAF reproductible)
- Volume / comportement : notre Arena de mesure (détecteurs de débit, de corrélation de session) et nos sites factices.
- Recoupement : testable hors ligne sur des sources factices à contenu connu.
- Preuve finale sur un vrai site protégé : rejeu par l’équipe (comme les essais réels).

## Limites, à décider par l’équipe (dit une fois)
- **Juridique / conditions d'usage** : lire des données publiques est en général admis, mais les conditions de chaque
  site et le contournement d'une protection qui se défend activement augmentent l'exposition. C'est une décision
  stratégique et juridique, qui revient à l’équipe, site par site.
- **Dépenses** : proxies, sources payantes, toute souscription — décision de l’équipe.
- Ce qui vient de **moi** (coordination) et pas du projet : pas de solveur de CAPTCHA, pas de marché gris de tokens,
  pas de visite de vrai site par moi ou mes sous-agents (l’équipe rejoue).

## Prochaines étapes possibles (à prioriser avec l’équipe)
- A. Étude en cours : furtivité d'empreinte + comportement de session (marge réelle, mesurable sur l'Arena).
- B. Concevoir la brique « choix de source » + « budget de volume » (le cœur de cette note).
- C. Recenser, pour nos cibles (immobilier d'abord), les sources publiques alternatives d'une même donnée.
