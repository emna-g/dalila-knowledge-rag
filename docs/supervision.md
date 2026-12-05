# Supervision technique (Grafana)

Pour qui fait tourner le serveur : Dalila répond-elle vite, de façon fiable, et quelque chose est-il en panne ? Le
travail de l'AFI (lire les questions mal traitées, annuler un apprentissage) reste dans l'administration, `/admin/`.

Ouvrir **http://127.0.0.1:3000/** (compte `admin`, mot de passe `GRAFANA_ADMIN_PASSWORD` de `.env`) : le tableau de
bord « Dalila : supervision » s'ouvre directement. Il se met à jour chaque minute ; période par défaut : 7 jours.

## Conforme aux contraintes du serveur de l'AFI

| Contrainte | Comment |
|---|---|
| Tout en local | Grafana OSS (AGPL v3, gratuit) dans un service Docker de plus. Aucun appel vers l'extérieur : statistiques d'usage, recherche de mises à jour, fil d'actualités, extensions préinstallées, Gravatar et instantanés publics coupés (`docker-compose.yml`). |
| Processeur seul, 8 fils, 16 Go | Environ 100 à 200 Mo de mémoire ; le processeur ne sert qu'à l'affichage et aux alertes (3 requêtes toutes les 5 minutes). Pas de Prometheus : les chiffres sont déjà dans la base. |
| MariaDB | Source de données MySQL de Grafana, compatible MariaDB. |
| Vie privée (BNF16) | Le compte `dalila_suivi` ne lit que les vues `v_suivi_*` (`db/migrations/010_suivi.sql`) : dates, durées, langues, noms d'outils, états. Jamais le texte des visiteurs, les réponses, les arguments des outils, les données de l'AFI ni les comptes (vérifié : refusé). |
| Accès | Grafana n'écoute que sur 127.0.0.1 ; connexion obligatoire, pas d'inscription, pas d'accès anonyme. |

## Ce que montre le tableau de bord

| Panneau | Ce qu'il dit | Exigence |
|---|---|---|
| Questions, Conversations | messages reçus, conversations distinctes | |
| Temps médian, 95 % en moins de | temps de réponse de l'agent (vert < 35 s, la cible ; orange de 35 à 40 s ; rouge à 40 s, la limite dure) | BNF2 |
| Réponses ancrées | part des réponses dont chaque chiffre, lien et balise vient d'un outil (le reste : repli) | BNF1 |
| Avis utiles | part des 👍 parmi les avis des visiteurs | |
| Sans réponse fiable | questions gardées pour l'AFI (`agent_needs`) | BF24 |
| Sources en erreur | pages et documents cités en erreur au dernier contrôle hebdomadaire | |
| Temps de réponse de l'agent | médiane et 95 % dans le temps, avec la cible de 35 s en orange et la limite dure de 40 s en rouge | BNF2 |
| Questions reçues | ancrées, repli, étude de projet, hors de l'offre de l'AFI (refus de la portée, réponse arrêtée), dans le temps | |
| Langue des questions | langue reconnue (fr, en, ar, tunisien, de, tr) | BF1, BF3 |
| Outils appelés | combien de fois chaque outil ; « rappel : outil d'abord » = le modèle a voulu répondre sans données | |
| Raisons du repli | délai dépassé, réponse non ancrée, erreur | |
| Avis des visiteurs | 👍 et 👎 par jour | |
| Apprentissage contrôlé | publiés et actifs, rejetés, annulés (noms de lieux, synonymes) | BF18, BF21 |
| Sources en erreur (liste) | adresse, erreur, date, dernier succès | |
| Portée des questions | décision du filtre de portée : dans l'offre, hors de l'offre, en partie, incertain, rien de reconnu ; « (suite) » : reprise de la demande en cours (`db/migrations/011_suivi_portee.sql`) | |
| Derniers tours à vérifier | tours en repli, refusés ou arrêtés par la portée, repris d'une suite, ou de plus de 25 s : durée, portée, motif, source de la reprise (conversation, journal, les deux), désaccord, outils. Sans texte : le n° de tour se relit dans `/admin/` ou `agent_turns` | |

## Alertes

Définies dans `deploy/grafana/provisioning/alerting/dalila.yml`, évaluées toutes les 5 minutes, visibles dans Grafana
(menu Alertes) :

| Alerte | Se déclenche quand |
|---|---|
| Réponses trop lentes (BNF2) | sur la dernière heure, le 95e centile du temps de réponse dépasse la cible de 35 s, pendant 10 minutes |
| Trop de réponses de repli (BNF1) | sur la dernière heure, plus de 30 % de repli (au moins 5 réponses), pendant 10 minutes |
| Sources citées en erreur | au moins une source en erreur au dernier contrôle |

Par courriel : seulement avec un serveur de courriel local (rien n'est confié à un service extérieur). Mettre dans
`.env` `GF_SMTP_ENABLED=true`, `GF_SMTP_HOST=hote:25` et `GF_SMTP_FROM_ADDRESS=...`, puis mettre l'adresse de
destination dans Grafana (Alertes > Points de contact > « default-email »).

## Mise en place

Rien à faire de plus que `docker compose up -d` (docs/docker.md), avec dans `.env` :

```
DB_SUIVI_PASSWORD=...        # compte de base dalila_suivi (créé par migrer) ; sans « $ »
GRAFANA_ADMIN_PASSWORD=...   # compte admin de Grafana
```

Sans `DB_SUIVI_PASSWORD`, `migrer` crée les vues mais pas le compte (jamais un compte sans mot de passe).

Sans Docker : installer Grafana OSS, copier `deploy/grafana/provisioning` dans son dossier `provisioning` et
`deploy/grafana/dashboards` dans `/etc/grafana/dashboards`, et définir `SUIVI_BASE=127.0.0.1:3306` et
`DB_SUIVI_PASSWORD` dans son environnement.

## Modifier le tableau de bord

Il vient du dépôt et ne se modifie pas dans Grafana : changer `deploy/grafana/construire_tableau.py`, puis

```
python deploy/grafana/construire_tableau.py
docker compose restart grafana
```

Une vue ou une colonne de plus pour Grafana : l'ajouter dans `db/migrations/010_suivi.sql` (ou une migration suivante, comme `011_suivi_portee.sql`), avec son `GRANT` à
`dalila_suivi`, puis relancer `migrer` (ou `docker compose up -d`, qui relance `preparer`).
