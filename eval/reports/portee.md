# Filtre de portée : mesure

Jeu : `eval/testset/portee.csv` (152 messages, 6 langues). Seuils de sens (dalila/traitement/portee.py) : SENS_HORS = 0.6, MARGE_HORS = 0.05, SENS_INCERTAIN = 0.55, MARGE_INCERTAIN = 0.02, MOTS_MIN_SENS = 2.

| Jeu | bon | refus à tort | manqué | signalé (incertain) | signalé à tort |
|---|---|---|---|---|---|
| calibrage | 48 | 0 | 5 | 4 | 0 |
| controle | 48 | 0 | 5 | 0 | 3 |
| nouveaux | 36 | 0 | 1 | 0 | 2 |

| Attendu | bon | refus à tort | manqué | signalé | signalé à tort |
|---|---|---|---|---|---|
| hors | 38 | 0 | 11 | 4 | 0 |
| offre | 60 | 0 | 0 | 0 | 2 |
| mixte | 3 | 0 | 0 | 0 | 0 |
| autre | 31 | 0 | 0 | 0 | 3 |

## Écarts

| Cas | Langue | Attendu | Décision | Message | Reconnu |
|---|---|---|---|---|---|
| P011 | en | hors | incertain | looking for a house to buy in Hammamet | hors:acheter ou louer un appartement, une mai(sens) |
| P013 | en | hors | incertain | I need housing for my family in Sfax | hors:acheter ou louer un appartement, une mai(sens) |
| P019 | de | hors | incertain | Ich möchte ein Haus in Hammamet kaufen | hors:acheter ou louer un appartement, une mai(sens) |
| P020 | tr | hors | inconnu | Sousse'da kiralık daire arıyorum |  |
| P022 | tr | hors | inconnu | Tunus'ta ev satın almak istiyorum |  |
| P023 | tn | hors | inconnu | n7eb chi9a f sousse |  |
| P024 | tn | hors | inconnu | nlawej 3la dar lel kra f nabeul |  |
| P027 | tn | hors | inconnu | نلوج على دار للكرا في نابل |  |
| P031 | en | hors | incertain | where can I buy an olive grove | hors:oliveraie(sens) |
| P033 | de | hors | inconnu | Ich suche Ackerland in Tunesien |  |
| P034 | tr | hors | inconnu | Tarım arazisi satın almak istiyorum |  |
| P035 | tn | hors | inconnu | n7eb ard fle7ia f beja |  |
| P042 | tr | hors | inconnu | AFI'de iş arıyorum |  |
| P043 | tn | hors | inconnu | n7eb nekhdem m3akom fil AFI |  |
| P064 | fr | offre | incertain | mon projet emploie 50 personnes, quelles aides ? | hors:cherche du travail(sens) |
| P098 | fr | autre | incertain | comment créer un compte sur le site ? | hors:envoyer mon cv(sens) |
| P100 | fr | autre | incertain | où acheter des meubles pour mon bureau ? | hors:acheter ou louer un appartement, une mai(sens) |
| P117 | fr | offre | incertain | Combien d'emplois faut-il créer pour avoir la prime ? | hors:demande d'emploi(sens) |
| P138 | fr | autre | incertain | Je veux réserver un hôtel à Djerba | hors:chambre à louer(sens) |
| P143 | fr | hors | inconnu | Je cherche à louer un F3 à Ariana |  |
