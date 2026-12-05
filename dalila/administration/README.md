# Module administration

Supervision de l'apprentissage (journal, annulation), gestion des connaissances et de l'ontologie (versions), des sources, des besoins exprimés, des moteurs, des langues et des droits.

| | |
|---|---|
| **Exigences** | BF12, BF15, BF21, cas d'utilisation 12 à 16, BNF10 |
| **Contrat** | API pour le back-office de l'interface ; réglages sans modifier le code. |
| **S'appuie sur** | apprentissage, sources, moteurs |
| **État** | Écran /admin/ (questions mal traitées, apprentissage, comptes) : `dalila/communication/admin.py`, `frontend/app/src/admin`. Supervision technique (temps de réponse, ancrage, langues, outils, sources, alertes) : Grafana, `docs/supervision.md`. |
