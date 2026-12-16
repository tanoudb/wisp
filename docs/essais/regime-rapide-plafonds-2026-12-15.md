# Régime rapide — plafonds 3, 6 et 7 : mesures du 2026-12-15

Banc `scripts/mesure_regime_rapide_plafonds.py`, protocole écrit d'avance (docstring du script, jeu borné à
l'avance : une page de navigateur coûte 12 à 23 s d'interaction humaine) ; règle de verdict inchangée du
protocole v6 (`docs/ia/objectifs-et-metriques-v6.md`) : gain d'IC 95 % de vitesse au-dessus de 0 ET sans
perte (défis, 403 au plus +1 point ; exactitude −1 point au plus), sinon annulé ou non démontré.

Faux sites locaux seulement : aucune page réelle, aucun compte, aucun CAPTCHA contourné, aucun `.env` lu.
Un seul changement par mesure, appliqué dans le processus (`plafond_change`), aucun fichier touché par la
mesure ; témoin = plafonds d'aujourd'hui.

## Plafond 3 — Chrome chaud

- Changement mesuré : `wisp.cli.recolte.veiller.CHROME_CHAUD` (False → True).

- Vitesse médiane du témoin : 0.07 pages/s ; défis 25.00 % ; 403 0.00 % ; exactitude 100.0 % ; unités appariées : 6.
- Chrome : 12 lancement(s) réel(s) pour 6 commandes, 5.02 s de lancement cumulées (témoin).
- Changement : vitesse médiane 0.09 pages/s ; défis 25.00 % ; 403 0.00 % ; exactitude 100.0 %.
- Chrome (plafond) : 6 lancement(s) réel(s) pour 6 commandes, 2.69 s de lancement cumulées.
- Écart de vitesse : +0.023 pages/s, IC 95 % [+0.015 ; +0.031] ; défis +0.000 pt [+0.000 ; +0.000] ; 403 +0.000 pt [+0.000 ; +0.000] ; exactitude +0.000 pt [+0.000 ; +0.000]. **Verdict : gardé**.

- Durée du bras : témoin 182.3 s, plafond 134.9 s.
- Suite : le plafond passe à demain et le changement est commité.

## Plafond 6 — 403 muet

- Changement mesuré : `wisp.blocage.SANS_MONTEE_403_MUET` (False → True).

- Vitesse médiane du témoin : 0.13 pages/s ; défis 25.00 % ; 403 50.00 % ; exactitude 50.0 % ; unités appariées : 16.
- Changement : vitesse médiane 166.75 pages/s ; défis 25.00 % ; 403 50.00 % ; exactitude 50.0 %.
- Écart de vitesse : +276.015 pages/s, IC 95 % [+83.309 ; +499.955] ; défis +0.000 pt [+0.000 ; +0.000] ; 403 +0.000 pt [+0.000 ; +0.000] ; exactitude +0.000 pt [+0.000 ; +0.000]. **Verdict : gardé**.

- Durée du bras : témoin 130.1 s, plafond 80.6 s.
- Suite : le plafond passe à demain et le changement est commité.

## Plafond 7 — pose aveugle ~1,5 s

- Changement mesuré : `wisp.api.POSE_SEULEMENT_SANS_SUITE` (False → True).

- Vitesse médiane du témoin : 7.53 pages/s ; défis 50.00 % ; 403 0.00 % ; exactitude 100.0 % ; unités appariées : 12.
- Changement : vitesse médiane 9.93 pages/s ; défis 50.00 % ; 403 0.00 % ; exactitude 100.0 %.
- Écart de vitesse : +1.617 pages/s, IC 95 % [+0.675 ; +2.397] ; défis +0.000 pt [+0.000 ; +0.000] ; 403 +0.000 pt [+0.000 ; +0.000] ; exactitude +0.000 pt [+0.000 ; +0.000]. **Verdict : gardé**.

- Durée du bras : témoin 64.1 s, plafond 54.7 s.
- Suite : le plafond passe à demain et le changement est commité.

## Limites

- Le faux site local et le Chrome de ce poste mesurent leur capacité, pas la latence d'un vrai réseau ; un
  gain mesuré ici ne prouve rien pour un site réel hors du protocole.
- Le plafond 6 est mesuré sans `stealthplex` (absent du poste) : la chaîne est `rapide → navigateur`.
- Le plafond 3 mesure 6 commandes `veiller` sur 6 hôtes du jeu (2 passes, 1 fiche par passe) : la page de
  navigateur y coûte 12 à 23 s, le lancement de Chrome ~0,3 à 0,4 s ; la vitesse ne voit que ce coût.

