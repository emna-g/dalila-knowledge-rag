"""Filtre de portée (dalila/traitement/portee.py) : mesure sur un jeu étiqueté.

    .venv\\Scripts\\python -m eval.portee      mesure avec les seuils du code ; sort en erreur si un message est refusé à tort

Jeu : eval/testset/portee.csv (attendu : hors = à refuser, offre = jamais refusé, mixte = les deux, autre =
conversation ou autre sujet : jamais une réponse « hors de l'offre »). Sans modèle de langue : quelques secondes.
Jeux : « calibrage » et « controle » (seuils lus sur ces deux moitiés), « nouveaux » (écrits APRÈS le choix des
seuils, jamais regardés avant la mesure). Une recherche automatique des seuils sur la moitié « calibrage » a été
essayée puis écartée : elle choisissait des seuils bas qui refusaient à tort 3 messages de la moitié « controle »
(docs/decisions.md). Règle : AUCUN refus à tort, puis le plus de refus justes.
Résultats : eval/reports/portee.md, portee.csv, portee_resume.json.
"""
import csv, json, sys
from dalila.config import RACINE
from dalila.traitement import portee
from dalila.traitement.registre import appeler

JEU = RACINE / "eval" / "testset" / "portee.csv"
RAPPORTS = RACINE / "eval" / "reports"


def verdict(attendu, decision):
    """bon, refus_a_tort (grave), manque, signale (incertain : la sortie surveille), signale_a_tort."""
    if attendu == "hors":
        return {"hors_offre": "bon", "mixte": "signale", "incertain": "signale"}.get(decision, "manque")
    if attendu == "mixte":
        return {"mixte": "bon", "hors_offre": "refus_a_tort"}.get(decision, "manque")
    if decision in ("hors_offre", "mixte"):
        return "refus_a_tort"
    return "signale_a_tort" if decision == "incertain" else "bon"


def mesurer(lignes):
    out = []
    for l in lignes:
        d = l["decision_libelle"]
        if d == "inconnu" and l["so"] is not None:
            d = portee.decider_par_sens(l["so"], l["sh"], l["sn"])
        out.append({**l, "decision": d, "verdict": verdict(l["attendu"], d)})
    return out


def compter(res):
    c = {}
    for r in res:
        c[r["verdict"]] = c.get(r["verdict"], 0) + 1
    return c


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    lignes = []
    for l in csv.DictReader(open(JEU, encoding="utf-8")):
        r = appeler("verifier_portee", {"texte": l["message"]})
        par_libelle = any(o["par"] == "libelle" for o in r["objets"])
        lignes.append({**l, "decision_libelle": r["decision"] if par_libelle or r["proximite_hors"] is None else "inconnu",
                       "so": r["proximite_offre"], "sh": r["proximite_hors"], "sn": r["proximite_neutre"],
                       "objets": "; ".join(f"{o['classe']}:{o['texte'][:40]}({o['par']})" for o in r["objets"])})
    res = mesurer(lignes)
    resume = {"seuils": {k: getattr(portee, k) for k in ("SENS_HORS", "MARGE_HORS", "SENS_INCERTAIN",
                                                         "MARGE_INCERTAIN", "MOTS_MIN_SENS")},
              "par_jeu": {j: compter([r for r in res if r["jeu"] == j]) for j in ("calibrage", "controle", "nouveaux")},
              "par_attendu": {a_: compter([r for r in res if r["attendu"] == a_]) for a_ in ("hors", "offre", "mixte", "autre")},
              "par_langue_hors": {lg: compter([r for r in res if r["attendu"] == "hors" and r["langue"] == lg])
                                  for lg in sorted({r["langue"] for r in res})},
              "total": compter(res), "cas": len(res)}
    RAPPORTS.mkdir(exist_ok=True)
    champs = ["id", "jeu", "langue", "attendu", "decision", "verdict", "message", "objets", "so", "sh", "sn", "note"]
    with open(RAPPORTS / "portee.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs, extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    (RAPPORTS / "portee_resume.json").write_text(json.dumps(resume, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# Filtre de portée : mesure", "", f"Jeu : `eval/testset/portee.csv` ({len(res)} messages, 6 langues). "
          "Seuils de sens (dalila/traitement/portee.py) : " + ", ".join(f"{k} = {v}" for k, v in resume["seuils"].items()) + ".", "",
          "| Jeu | bon | refus à tort | manqué | signalé (incertain) | signalé à tort |", "|---|---|---|---|---|---|"]
    for j, c in resume["par_jeu"].items():
        md.append(f"| {j} | {c.get('bon', 0)} | {c.get('refus_a_tort', 0)} | {c.get('manque', 0)} | "
                  f"{c.get('signale', 0)} | {c.get('signale_a_tort', 0)} |")
    md += ["", "| Attendu | " + " | ".join(("bon", "refus à tort", "manqué", "signalé", "signalé à tort")) + " |",
           "|---|---|---|---|---|---|"]
    for a_, c in resume["par_attendu"].items():
        md.append(f"| {a_} | {c.get('bon', 0)} | {c.get('refus_a_tort', 0)} | {c.get('manque', 0)} | "
                  f"{c.get('signale', 0)} | {c.get('signale_a_tort', 0)} |")
    md += ["", "## Écarts", "", "| Cas | Langue | Attendu | Décision | Message | Reconnu |", "|---|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['langue']} | {r['attendu']} | {r['decision']} | {r['message']} | {r['objets']} |"
           for r in res if r["verdict"] != "bon"]
    (RAPPORTS / "portee.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(resume, ensure_ascii=False, indent=1))
    for r in res:
        if r["verdict"] != "bon":
            print(f"{r['verdict']:15} {r['id']} {r['langue']} {r['attendu']:6} {r['decision']:10} so={r['so']} "
                  f"sh={r['sh']} sn={r['sn']} | {r['message']}")
    return 1 if resume["total"].get("refus_a_tort") else 0


if __name__ == "__main__":
    sys.exit(main())
