"""Écrit le tableau de bord de supervision (deploy/grafana/dashboards/dalila.json) : le modifier ici, puis relancer.

python deploy/grafana/construire_tableau.py

Requêtes sur les vues v_suivi_* seulement (compte dalila_suivi, db/migrations/010_suivi.sql).
"""
import json, pathlib

DS = {"type": "mysql", "uid": "dalila-db"}
AGENT = "source IN ('dalila', 'repli') AND latence_ms > 0"    # réponses calculées par l'agent (pas l'étude guidée)
LANGUE = ("CASE langue WHEN 'fr' THEN 'français' WHEN 'en' THEN 'anglais' WHEN 'ar' THEN 'arabe' WHEN 'tn' THEN "
          "'tunisien' WHEN 'de' THEN 'allemand' WHEN 'tr' THEN 'turc' ELSE COALESCE(langue, '?') END")
PORTEE = ("CASE WHEN portee_heritee IS NOT NULL THEN CONCAT(CASE portee_effective WHEN 'hors_offre' THEN 'hors de "
          "l''offre' WHEN 'mixte' THEN 'en partie hors de l''offre' ELSE portee_effective END, ' (suite)') ELSE CASE "
          "portee_effective WHEN 'dans_offre' THEN 'dans l''offre' WHEN 'hors_offre' THEN 'hors de l''offre' WHEN "
          "'mixte' THEN 'en partie hors de l''offre' WHEN 'incertain' THEN 'incertain' ELSE 'rien de reconnu' END END")
_ids = iter(range(1, 100))


def cible(sql, fmt="table"):
    return {"refId": "A", "datasource": DS, "format": fmt, "rawQuery": True, "editorMode": "code", "rawSql": sql}


def seuils(*paliers):
    """paliers : (couleur, à partir de) ; le premier sans borne."""
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in paliers]}


def stat(titre, sql, x, y, unite="none", decimales=0, paliers=(("blue", None),), description=""):
    return {"id": next(_ids), "type": "stat", "title": titre, "description": description, "datasource": DS,
            "gridPos": {"h": 4, "w": 3, "x": x, "y": y}, "targets": [cible(sql)],
            "fieldConfig": {"defaults": {"unit": unite, "decimals": decimales, "thresholds": seuils(*paliers),
                                         "color": {"mode": "thresholds"}, "noValue": "—"}, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "colorMode": "background", "graphMode": "none", "textMode": "value", "justifyMode": "center"}}


def courbe(titre, sql, x, y, w, h, unite="none", barres=False, empile=False, paliers=None, description=""):
    defaults = {"unit": unite, "custom": {"drawStyle": "bars" if barres else "line", "fillOpacity": 70 if barres else 10,
                                          "lineWidth": 2, "pointSize": 4, "showPoints": "auto", "spanNulls": False,
                                          "stacking": {"mode": "normal" if empile else "none"}},
                "color": {"mode": "palette-classic"}}
    if paliers:  # lignes de seuil (cible 35 s, limite dure 40 s)
        defaults["thresholds"] = seuils(*paliers)
        defaults["custom"]["thresholdsStyle"] = {"mode": "line+area"}
    return {"id": next(_ids), "type": "timeseries", "title": titre, "description": description, "datasource": DS,
            "gridPos": {"h": h, "w": w, "x": x, "y": y}, "interval": "10m",
            "targets": [cible(sql, "time_series")], "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}}


def jauges(titre, sql, x, y, w, h, description=""):
    return {"id": next(_ids), "type": "bargauge", "title": titre, "description": description, "datasource": DS,
            "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": [cible(sql)],
            "fieldConfig": {"defaults": {"unit": "none", "min": 0, "color": {"mode": "continuous-BlPu"},
                                         "thresholds": seuils(("blue", None))}, "overrides": []},
            "options": {"reduceOptions": {"calcs": [], "fields": "", "values": True}, "orientation": "horizontal",
                        "displayMode": "gradient", "showUnfilled": True, "valueMode": "color", "namePlacement": "left"}}


def tableau(titre, sql, x, y, w, h, description=""):
    return {"id": next(_ids), "type": "table", "title": titre, "description": description, "datasource": DS,
            "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": [cible(sql)],
            "fieldConfig": {"defaults": {"custom": {"cellOptions": {"type": "auto"}}, "noValue": "aucune"},
                            "overrides": []}, "options": {"showHeader": True, "cellHeight": "sm"}}


def centile(q, filtre="$__timeFilter(created_at)"):
    return (f"SELECT MAX(p) / 1000 AS valeur FROM (SELECT PERCENTILE_CONT({q}) WITHIN GROUP (ORDER BY latence_ms) OVER () "
            f"AS p FROM v_suivi_tours WHERE {filtre} AND {AGENT}) x")


def panneaux():
    # vert : dans la cible (35 s, BNF2) ; orange : au-delà de la cible, avant la limite dure ; rouge : 40 s, limite dure
    vert_orange_rouge = (("green", None), ("orange", 35), ("red", 40))
    return [
        stat("Questions", "SELECT COUNT(*) AS valeur FROM v_suivi_tours WHERE $__timeFilter(created_at)", 0, 0,
             description="Messages reçus (réponses de l'agent et de l'étude guidée)."),
        stat("Conversations", "SELECT COUNT(DISTINCT session_id) AS valeur FROM v_suivi_tours "
             "WHERE $__timeFilter(created_at)", 3, 0),
        stat("Temps médian", centile(0.5), 6, 0, "s", 1, vert_orange_rouge,
             "Moitié des réponses de l'agent en moins de ce temps."),
        stat("95 % en moins de", centile(0.95), 9, 0, "s", 1, vert_orange_rouge,
             "BNF2 : réponses prévues pour 35 s au plus (cible) ; la limite dure est 40 s (au-delà : repli)."),
        stat("Réponses ancrées", "SELECT 100 * SUM(garde_faits IN ('ancre', 'mixte')) / NULLIF(SUM(garde_faits IN "
             "('ancre', 'mixte', 'repli', 'sortie_bloquee')), 0) AS valeur FROM v_suivi_tours "
             "WHERE $__timeFilter(created_at)", 12, 0, "percent", 0,
             (("red", None), ("orange", 80), ("green", 90)),
             "BNF1 : réponses dont chaque chiffre, lien et balise vient d'un outil ; le reste est la réponse de repli."),
        stat("Avis utiles", "SELECT 100 * SUM(avis = 1) / NULLIF(COUNT(avis), 0) AS valeur FROM v_suivi_tours "
             "WHERE $__timeFilter(created_at)", 15, 0, "percent", 0, (("red", None), ("orange", 60), ("green", 80)),
             "Part des 👍 parmi les avis donnés par les visiteurs."),
        stat("Sans réponse fiable", "SELECT COUNT(*) AS valeur FROM v_suivi_besoins WHERE $__timeFilter(created_at)",
             18, 0, paliers=(("green", None), ("orange", 1)),
             description="Questions gardées pour l'AFI (administration, « Questions mal traitées »)."),
        stat("Sources en erreur", "SELECT COALESCE(SUM(en_erreur), 0) AS valeur FROM v_suivi_sources", 21, 0,
             paliers=(("green", None), ("red", 1)),
             description="Aujourd'hui (pas selon la période) : pages et documents en erreur au dernier contrôle."),

        courbe("Temps de réponse de l'agent",
               "SELECT DISTINCT t AS time, PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY latence_ms) OVER (PARTITION BY t) "
               "/ 1000 AS `médiane`, PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latence_ms) OVER (PARTITION BY t) "
               f"/ 1000 AS `95 %` FROM (SELECT $__timeGroup(created_at, $__interval) AS t, latence_ms FROM v_suivi_tours "
               f"WHERE $__timeFilter(created_at) AND {AGENT}) x ORDER BY 1", 0, 4, 12, 8, "s",
               paliers=(("transparent", None), ("orange", 35), ("red", 40)),
               description="Orange : la cible de 35 s (BNF2) ; rouge : la limite dure de 40 s (au-delà, le repli)."),
        courbe("Questions reçues",
               "SELECT $__timeGroupAlias(created_at, $__interval), SUM(garde_faits IN ('ancre', 'mixte')) AS `ancrées`, "
               "SUM(garde_faits = 'repli') AS `repli`, SUM(garde_faits = 'etude') AS `étude de projet`, "
               "SUM(garde_faits IN ('hors_offre', 'sortie_bloquee')) AS `hors de l'offre de l'AFI` "
               "FROM v_suivi_tours WHERE $__timeFilter(created_at) GROUP BY 1 ORDER BY 1", 12, 4, 12, 8,
               barres=True, empile=True),

        jauges("Langue des questions", f"SELECT {LANGUE} AS langue, COUNT(*) AS questions FROM v_suivi_tours "
               "WHERE $__timeFilter(created_at) GROUP BY 1 ORDER BY 2 DESC", 0, 12, 8, 8,
               "Langue reconnue par la détection (CAMeLBERT pour l'arabe, n-grammes pour l'écriture latine)."),
        jauges("Outils appelés", "SELECT CASE WHEN outil LIKE '(rappel%' THEN 'rappel : outil d''abord' ELSE outil "
               "END AS outil, COUNT(*) AS appels FROM v_suivi_outils WHERE $__timeFilter(created_at) GROUP BY 1 "
               "ORDER BY 2 DESC", 8, 12, 8, 8,
               "« rappel : outil d'abord » : le modèle a voulu répondre sans données, le harnais l'a renvoyé aux outils."),
        jauges("Raisons du repli", "SELECT raison, COUNT(*) AS questions FROM v_suivi_besoins "
               "WHERE $__timeFilter(created_at) GROUP BY 1 ORDER BY 2 DESC", 16, 12, 8, 8,
               "Pourquoi une question n'a pas eu de réponse fiable (délai, réponse non ancrée, erreur)."),

        courbe("Avis des visiteurs", "SELECT $__timeGroupAlias(created_at, '1d'), SUM(avis = 1) AS `utile`, "
               "SUM(avis = 0) AS `pas utile` FROM v_suivi_tours WHERE $__timeFilter(created_at) AND avis IS NOT NULL "
               "GROUP BY 1 ORDER BY 1", 0, 20, 8, 8, barres=True, empile=True),
        tableau("Apprentissage contrôlé", "SELECT CASE sorte WHEN 'synonyme' THEN 'synonymes d''activités' "
                "WHEN 'alias_lieu' THEN 'noms de lieux' ELSE sorte END AS sorte, "
                "SUM(decision = 'publie' AND revoked_at IS NULL) AS `publiés, actifs`, SUM(decision = 'rejete') AS "
                "`rejetés`, SUM(revoked_at IS NOT NULL) AS `annulés` FROM v_suivi_apprentissage "
                "WHERE $__timeFilter(created_at) GROUP BY 1", 8, 20, 6, 8,
                "Décisions du cycle hebdomadaire (dalila.sources.hebdo) ; le détail est dans /admin/, « Apprentissage »."),
        tableau("Sources en erreur", "SELECT url AS source, derniere_erreur AS erreur, last_error_at AS "
                "`en erreur le`, last_ok_at AS `dernier succès` FROM v_suivi_sources WHERE en_erreur "
                "ORDER BY last_error_at DESC LIMIT 50", 14, 20, 10, 8,
                "Contrôle hebdomadaire des pages et documents cités (dalila.sources.hebdo)."),

        # portée de l'offre de l'AFI (db/migrations/011_suivi_portee.sql) : décision du filtre d'entrée, héritée ou non
        jauges("Portée des questions", f"SELECT {PORTEE} AS `portée`, COUNT(*) AS questions FROM v_suivi_tours "
               "WHERE $__timeFilter(created_at) AND portee_effective IS NOT NULL GROUP BY 1 ORDER BY 2 DESC", 0, 28, 8, 9,
               "Filtre d'entrée : ce que le visiteur demande est-il dans l'offre de l'AFI ? « suite » : décision reprise "
               "de la demande en cours (conversation et journal de la session), le message ne nommant aucun bien."),
        tableau("Derniers tours à vérifier", "SELECT created_at AS `quand`, id AS `tour`, LEFT(session_id, 8) AS "
                "`session`, langue, garde_faits AS `réponse`, ROUND(latence_ms / 1000, 1) AS `durée (s)`, "
                f"{PORTEE} AS `portée`, portee_motif AS `motif`, portee_heritee AS `reprise de`, "
                "IF(portee_desaccord, 'oui', '') AS `désaccord`, (SELECT GROUP_CONCAT(o.outil ORDER BY o.outil "
                "SEPARATOR ', ') FROM v_suivi_outils o WHERE o.tour_id = t.id) AS `outils` FROM v_suivi_tours t "
                "WHERE $__timeFilter(created_at) AND (garde_faits IN ('repli', 'hors_offre', 'sortie_bloquee', 'mixte') "
                "OR portee_heritee IS NOT NULL OR latence_ms > 25000) ORDER BY id DESC LIMIT 100", 8, 28, 16, 9,
                "Repli, refus de la portée, réponse arrêtée, décision reprise d'une suite, ou réponse lente. Sans texte "
                "(vie privée) : le n° de tour se lit dans /admin/ (questions mal traitées) ou dans agent_turns."),
    ]


def main():
    tableau_de_bord = {
        "uid": "dalila-supervision", "title": "Dalila : supervision", "tags": ["dalila"], "editable": False,
        "timezone": "browser", "refresh": "1m", "schemaVersion": 39, "version": 1, "graphTooltip": 1,
        "time": {"from": "now-7d", "to": "now"}, "panels": panneaux(),
        "description": "Rapidité, fiabilité et usage de l'agent (aucun texte des visiteurs : vues v_suivi_*).",
    }
    f = pathlib.Path(__file__).parent / "dashboards" / "dalila.json"
    f.write_text(json.dumps(tableau_de_bord, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("écrit", f)


if __name__ == "__main__":
    main()
