-- Supervision de la portée de l'offre de l'AFI (docs/decisions.md, « Portée d'une suite de conversation ») : la décision
-- du filtre d'entrée à chaque tour, lue dans le journal des outils (premier outil, écrit par le harnais). Des états
-- seulement, jamais le texte du visiteur ni les arguments écrits par lui.
CREATE OR REPLACE VIEW v_suivi_tours AS
SELECT id, session_id, created_at, langue, script AS ecriture, source, garde_faits, latence_ms, avis,
       IF(p, JSON_VALUE(outils, '$[0].arguments.decision'), NULL) AS portee_decision,
       IF(p, JSON_VALUE(outils, '$[0].arguments.effective'), NULL) AS portee_effective,
       IF(p, JSON_VALUE(outils, '$[0].arguments.motif'), NULL) AS portee_motif,
       IF(p, JSON_VALUE(outils, '$[0].arguments.heritee'), NULL) AS portee_heritee,
       IF(p, JSON_VALUE(outils, '$[0].arguments.desaccord') = 'true', NULL) AS portee_desaccord
FROM (SELECT t.*, (JSON_VALID(t.outils) AND JSON_VALUE(t.outils, '$[0].outil') = 'verifier_portee') AS p
      FROM agent_turns t) x;
