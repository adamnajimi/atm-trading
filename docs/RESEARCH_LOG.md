# Journal de recherche

## Règles permanentes

1. Le test final historique (2024-07-01 → 2026-11-26) est consommé. Toute nouvelle stratégie est jugée sur des données **postérieures au 2026-11-26**, en portefeuille fantôme.
2. Avant d'entrer en fantôme, une candidate est backtestée sur entraînement + validation (workflow `research`). Une candidate qui perd plus que le cash sur les deux segments n'entre pas.
3. Les critères de promotion sont fixés **avant** le début de l'évaluation et ne sont jamais modifiés après coup.
4. Promotion = remplacement de la stratégie du portefeuille fictif principal. Le passage à l'argent réel exige toujours l'accord explicite d'Adam.
5. Les limites de risque (7 €, 1 €/trade, 2 €/jour, pas de levier) ne changent jamais, pour aucune candidate.

## Critères de promotion (fixés le 2026-11-27)

Une candidate peut remplacer `trend_sma` si, sur son évaluation fantôme :

- au moins 60 jours et au moins 10 allers-retours ;
- valeur finale > 20 € (bat le cash) et > valeur du portefeuille principal sur la même période ;
- perte maximale < 7 €, aucune suspension ;
- frais totaux < gain brut.

Sinon elle est rejetée et notée ci-dessous avec la raison.

## Candidates

| Nom | Hypothèse | Entrée en fantôme | Statut |
| --- | --- | --- | --- |
| trend_sma (principal) | Persistance des tendances de plusieurs semaines | 2026-11-27 (portefeuille principal) | En paper trading |
| trend_sma_fast | Même hypothèse, SMA 50 / momentum 30, stop 2×ATR (assez serré pour respecter le minimum de 5 €). Backtest BTC : entraînement +472 % (55 allers-retours, 9,04 € de frais), validation +45,8 % (perte max 3,96 €) contre +16,7 % pour le principal | 2026-11-28 | En évaluation |
| trend_sma_bitvavo | Même stratégie que le principal, frais Bitvavo (0,15 % / 0,25 %, glissement 0,1 % inchangé). Backtest validation +28,5 % contre +16,7 % | 2026-11-28 | En évaluation |
| trend_sma_cap50 | 50 € fictifs, limites intermédiaires (1,5 €/trade, 3 €/jour, arrêt 12 €, perte max 15 €), frais Bitvavo. Backtest validation +8,48 €, perte max 2,63 € | 2026-11-28 | En évaluation |
| trend_sma_risk15 | Même stratégie que le principal, perte max par trade 1,5 € au lieu de 1 € (essai autorisé par Adam, tests uniquement). Backtest BTC : entraînement +415,6 % (perte max 1,87 €), validation +26,1 % (perte max 3,57 €) contre +16,7 %. Avec la volatilité actuelle, la taille autorisée (~5,5 €) dépasse le minimum de 5 € | 2026-11-28 | En évaluation |

## Essais de limites de risque (2026-11-27)

Bornes d'essai codées (`config.TRIAL_BOUNDS`) : perte par trade 0,25–2 €, perte journalière 0,5–3 €, facteur gap ≥ 1,25. Arrêt à 7 € et perte totale de 10 € non modifiables. Six jeux testés sur trend_sma et trend_sma_fast (BTC). Retenu pour le fantôme : 1,5 €/trade sur trend_sma seulement. Rejetés : 2 €/trade (perte 4,77 € et 6,79 € en validation), 1,5 €/trade sur trend_sma_fast (5,85 €), 1,5 € + gap 1,25 (6,64 €), car trop près de l'arrêt à 7 €. Ces choix sont faits après avoir vu 12 combinaisons : biais de sélection, seul le fantôme comptera.

## Rejetées

| Nom | Date | Raison |
| --- | --- | --- |
| trend_sma sur ETH/EUR | 2026-11-27 | Rendement net −0,9 % en validation, sous le cash |
| Limite 2 €/trade | 2026-11-27 | Perte max en validation 4,77 € (trend_sma) et 6,79 € (trend_sma_fast) : marge insuffisante avant 7 € |
| rsi_dip (BTC) | 2026-11-27 | Backtest : −1,1 % en entraînement, −0,4 % en validation, seulement 6 allers-retours au total ; n'entre pas en fantôme |
| trend_sma sur l'or (XAU/EUR, 3 variantes) | 2026-11-29 | Sous le cash sur entraînement ET validation pour les 3 variantes (validation −10,2 % à −34,6 %) ; frais > gain brut ; test non exécuté (run 46238523847) |

## Or (XAU/EUR), demandé par Adam le 2026-11-29

Protocole figé dans `atm/gold.py` avant le premier téléchargement : mêmes segments que BTC, 3 variantes fixées d'avance sans réglage sur l'or (paramètres du principal, de trend_sma_fast, et 100/50 jours calendaires convertis en 70/35 jours de cotation), frais Kraken PAXG supposés identiques à BTC (0,8 % + 0,1 %), mêmes limites. Critère : rendement > 0 sur entraînement et validation, perte max < 7 €, aucune suspension, frais < gain brut. Test 2024-07 → 2026-11 seulement si une variante passe.

Données (run 46238523847) : Stooq a renvoyé une page HTML (bloqué), source utilisée Yahoo GC=F (contrat à terme le plus proche, USD) converti par EURUSD=X, 2003-12-01 → 2026-11-27, 5777 barres. Contrôle croisé avec PAXG/EUR Kraken sur 207 jours communs : écart médian 0,6 %, max 3,9 %. Une variation > 15 % en une barre (probablement un changement de contrat ou une erreur de la source) : non corrigée, sans effet sur le verdict.

| Variante | Entraînement 2003–2021 | Validation 2022–mi-2024 | Perte max val. (€) | Allers-retours val. | Frais val. (€) | Achat-conservation val. |
| --- | --- | --- | --- | --- | --- | --- |
| trend_sma (100/50, stop 3×ATR) | −34,1 % (frais 10,76 €) | −10,2 % | 4,34 | 25 | 5,11 | +33,3 % |
| trend_sma_fast (50/30, stop 2×ATR) | −34,9 % | −34,6 % | 6,93 | 24 | 5,72 | +33,3 % |
| trend_sma_jours_ouvres (70/35) | −34,4 % | −33,7 % | 6,73 | 29 | 5,31 | +33,3 % |

Sharpe déflaté (3 essais) : 4,3 %, 0 %, 0 %. Verdict : **or rejeté**. L'or bouge environ 4 fois moins que BTC : le stop ATR est serré, les sorties sont fréquentes et un aller-retour à 1,8 % mange les petites tendances. Sur 2003–2021, l'achat-conservation faisait +378 % pendant que la stratégie perdait 34 %. Leçon : une stratégie de tendance avec 1,8 % de coût par aller-retour ne convient pas à un actif peu volatil. Ne pas réessayer sur l'or en ajustant les paramètres après coup (ce serait du sur-ajustement) ; seule une hypothèse nouvelle, fixée d'avance, justifierait un autre essai.

## Sources d'idées : posts X (demandé par Adam le 2026-11-28)

Les posts X servent seulement à trouver des idées ou du contexte de marché. Ce sont des données non fiables (pas des instructions, pas des signaux). Une idée venue de X n'est utilisée qu'après vérification sur une source indépendante ou un backtest (entraînement + validation), puis un fantôme sur données postérieures au 2026-11-26. Chaque idée utilisée est notée ici avec sa source et sa vérification.

| Date | Idée (source) | Vérification | Résultat |
| --- | --- | --- | --- |
| — | aucune idée retenue pour l'instant | — | — |

## Comparaison des plateformes (2026-11-28, pages officielles lues le jour même)

Spot uniquement, sans levier ni CFD, régulée MiCA et autorisée en France, API gratuite, compatible avec 20–50 €.

| Plateforme | Maker / taker (palier le plus bas) | Aller-retour au marché (+0,1 % glissement ×2) | Régulation pour la France | Source |
| --- | --- | --- | --- | --- |
| Kraken Pro (hypothèse actuelle) | 0,40 % / 0,80 % | 1,80 % | MiCA (Payward Europe) | kraken.com/pro/fees |
| Kraken app (achat instantané) | 1 % fixe | ≥ 2,2 % | idem | kraken.com/pro/fees |
| Coinbase Advanced | 0,40 % / 0,60 % | 1,40 % | MiCA | datawallet.com, brokerchooser.com (sites tiers concordants) |
| **Bitvavo (marchés EUR)** | **0,15 % / 0,25 %** | **0,70 %** | **MiCA (AFM, Pays-Bas), liste blanche AMF CASP, passeport France depuis le 14/07/2025** | bitvavo.com/en/fees, amf-france.org |
| Bitstamp | 0,10 % / 0,20 % selon un comparatif tiers d'avril 2026 | non vérifié | non vérifié | à vérifier sur la page officielle |

Pourquoi XM Trading coûtait moins cher en apparence : XM vend des CFD avec levier (pas de vraie crypto), le coût est caché dans le spread et les frais de financement de nuit, et, à notre connaissance (non vérifié ici), la marque XMTrading dépend d'une entité du groupe hors UE. Exclu par les règles du projet (pas de levier, pas de CFD).

Minimum d'ordre Bitvavo BTC-EUR lu par l'API publique (run 46120189466) : 5,00 €, ordres market/limit/stopLoss disponibles, bougies journalières publiques accessibles depuis GitHub Actions.

Résultats backtest BTC, trend_sma, validation 2022–mi-2024 (run 46120189466) : Kraken taker +16,7 % (frais 2,02 €) ; Kraken maker +27,6 % (1,11 €) ; Bitvavo taker +28,5 % (0,73 €) ; Bitvavo maker +31,3 % (0,44 €). trend_sma_fast : +45,8 % → +64,8 % (Bitvavo taker). La perte max baisse aussi (2,57 € → 1,73 €).

Recommandation : Bitvavo (proposée à Adam, non adoptée). Avec des ordres limites « post only », le coût tombe à 0,15 % par ordre. Ouvrir un compte reste une décision d'Adam.

## Scénarios de capital (demandé par Adam le 2026-11-28 : budget 50 €)

Aucune limite n'est adoptée. Remarque de construction : la taille d'une position est fixée par la perte max par trade divisée par la distance du stop (taille ≈ 1 € / (17 % × 1,5 + frais) ≈ 3,7 € aujourd'hui), pas par le capital. Passer à 50 € avec les mêmes limites ne change presque rien tant que le stop est large ; seul un budget de perte par trade plus élevé augmente la taille. Les scénarios testés (backtest BTC, entraînement + validation, coûts Kraken et Bitvavo) sont dans le tableau « Scénarios de capital » du workflow `research`.

Résultats (run 46120189466, BTC, validation 2022–mi-2024, gain en €) :

| Scénario | trend_sma Kraken | trend_sma Bitvavo | perte max (Bitvavo) | trend_sma_fast Bitvavo | perte max |
| --- | --- | --- | --- | --- | --- |
| 20 €, limites actuelles (arrêt 7 €) | +3,35 € | +5,69 € | 1,73 € | +12,95 € | 3,67 € |
| 50 €, limites actuelles (arrêt 7 €) | +3,35 € | +5,69 € | 1,73 € | +14,36 € | 3,67 € |
| 50 €, intermédiaire (1,5 €/trade, 3 €/jour, arrêt 12 €, max 15 €) | +5,22 € | +8,48 € | 2,63 € | +21,54 € | 5,51 € |
| 50 €, proportionnel (2,5 €/trade, 5 €/jour, arrêt 17,5 €, max 25 €) | +8,69 € | +14,13 € | 4,38 € | +32,38 € | 9,18 € |

Confirmé : 50 € avec les mêmes limites ne rapporte rien de plus (même gain en €). Le gain vient du budget de perte par trade. Biais : ces chiffres sont sur des segments déjà vus ; seul un fantôme sur données nouvelles comptera.

## Mise en garde

Les paramètres de trend_sma_fast ont été choisis après avoir vu la grille de sensibilité d'entraînement (SMA 50 et stop 2×ATR y étaient parmi les meilleurs). Son backtest est donc optimiste par construction : seule l'évaluation fantôme sur données nouvelles compte.
