-- Supervision technique (Grafana, docs/supervision.md) : des vues de compteurs, et un compte dalila_suivi qui ne lit
-- qu'elles. Jamais le texte des visiteurs (texte_anonymise), ni les réponses, ni les arguments des outils (lieu, secteur
-- écrits par le visiteur), ni les comptes : seulement des dates, des durées, des langues, des noms d'outils et des états.
-- Le compte n'est créé que si DB_SUIVI_PASSWORD est dans .env (migrer saute sinon les lignes de dalila_suivi).

-- Un tour de conversation : quand, en combien de temps, dans quelle langue, réponse ancrée ou repli, avis du visiteur.
CREATE OR REPLACE VIEW v_suivi_tours AS
SELECT id, session_id, created_at, langue, script AS ecriture, source, garde_faits, latence_ms, avis
FROM agent_turns;

-- Les outils appelés à chaque tour (le nom seul, sans les arguments).
CREATE OR REPLACE VIEW v_suivi_outils AS
SELECT t.id AS tour_id, t.created_at, t.source, j.outil
FROM agent_turns t,
     JSON_TABLE(IF(JSON_VALID(t.outils), t.outils, '[]'), '$[*]' COLUMNS (outil VARCHAR(60) PATH '$.outil')) j
WHERE j.outil IS NOT NULL;

-- Les questions sans réponse fiable : combien, dans quelle langue, pourquoi (jamais leur texte).
CREATE OR REPLACE VIEW v_suivi_besoins AS
SELECT id, created_at, langue, raison
FROM agent_needs;

-- Les sources surveillées chaque semaine (dalila.sources.hebdo) : en erreur depuis leur dernier succès ?
CREATE OR REPLACE VIEW v_suivi_sources AS
SELECT url, last_ok_at, last_error_at, LEFT(last_error, 300) AS derniere_erreur,
       (last_error_at IS NOT NULL AND (last_ok_at IS NULL OR last_error_at > last_ok_at)) AS en_erreur
FROM agent_source_status;

-- Les décisions de l'apprentissage contrôlé (noms de lieux, synonymes) : publié, rejeté, annulé ensuite.
CREATE OR REPLACE VIEW v_suivi_apprentissage AS
SELECT j.id, j.created_at, c.kind AS sorte, j.decision, j.revoked_at
FROM agent_learning_journal j LEFT JOIN agent_learning_candidates c ON c.id = j.candidate_id;

CREATE USER IF NOT EXISTS 'dalila_suivi'@'%' IDENTIFIED BY ':SUIVI_PASSWORD';
ALTER USER 'dalila_suivi'@'%' IDENTIFIED BY ':SUIVI_PASSWORD';
GRANT SELECT ON afi.v_suivi_tours TO 'dalila_suivi'@'%';
GRANT SELECT ON afi.v_suivi_outils TO 'dalila_suivi'@'%';
GRANT SELECT ON afi.v_suivi_besoins TO 'dalila_suivi'@'%';
GRANT SELECT ON afi.v_suivi_sources TO 'dalila_suivi'@'%';
GRANT SELECT ON afi.v_suivi_apprentissage TO 'dalila_suivi'@'%';
FLUSH PRIVILEGES;
