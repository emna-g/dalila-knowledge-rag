"""Génère les DONNÉES du graphe (ABox) depuis la base MariaDB et les sources, puis charge tout dans Oxigraph.

python -m dalila.connaissances.construire_abox
Graphes nommés (TriG, rechargés à chaque construction) :
  .../graphe/core        l'ontologie écrite à la main (ontology/dalila.ttl)
  .../graphe/abox        les données générées ici (zones, lots, services, procédures, incitations, secteurs)
  .../graphe/lexique     les formes attestées du lexique tunisien (et synonymes français)
  .../graphe/a-valider   les libellés écrits par Claude à faire relire (ontology/libelles_a_valider.ttl)
  .../graphe/appris/<id> (vide pour l'instant) : ce que la boucle d'apprentissage ajoutera ; annuler = supprimer le graphe
Contrôles : SHACL (pyshacl), raisonneur OWL RL (owlrl), une requête SPARQL par famille (ontology/queries/*.rq).
Sorties : ontology/abox/dalila.trig, ontology/abox/rapport_graphe.json, base Oxigraph dans ontology/store/.
Mise en service seulement si SHACL, OWL RL et toutes les requêtes passent ; sinon l'ancien graphe reste en place,
le rapport donne la raison et le script sort avec le code 1. Le graphe précédent est gardé dans ontology/store.prev/.
"""
import gc, json, re, datetime, pathlib, shutil, sys
from rdflib import Dataset, Graph, Namespace, Literal, URIRef, RDF, RDFS
from rdflib.namespace import SKOS, DCTERMS, XSD, OWL
from dalila.config import DONNEES, GRAPHE, ONTOLOGIE, LEXIQUE, RACINE, db

DAL = Namespace("https://afi.nat.tn/ontology/dalila#")
D = Namespace("https://afi.nat.tn/ontology/dalila/donnees/")
G = Namespace("https://afi.nat.tn/ontology/dalila/graphe/")
SRC_BASE = Literal("base AFI (copie de afi.sql rafraîchie depuis la carte publique de l'AFI)")
SRC_CDC = Literal("Cahier des charges Hackathon AGENTIC Dalila (2026-11-17), BF20")
SRC_TIA = Literal("https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ (table chatbot_sources id 3)")
SRC_APII_NOMENCLATURE = Literal("https://www.tunisieindustrie.nat.tn/fr/doc.asp?mcat=12&mrub=213 (lue le 2026-11-25)")
SRC_TIA_PARCOURS = Literal("https://tia.gov.tn/fr/guide-de-linvestisseur/parcours-de-linvestisseur/ (lue le 2026-10-23)")
SRC_APII_FRANCHISE = Literal("https://www.tunisieindustrie.nat.tn/fr/doc.asp?mcat=12&mrub=214 (lue le 2026-11-25)")
SRC_APII_COMMISSIONS = Literal("https://www.tunisieindustrie.nat.tn/fr/doc.asp?mcat=12&mrub=212 (lue le 2026-11-25)")
# Organisme compétent : qui accorde les avantages de la loi 2016-71 ou instruit le projet, selon les textes officiels.
# Rôle de chaque organisme, mot pour mot ou presque, avec sa source.
ROLE_ORGANISME = {
    "TIA": ("projets dont le coût d'investissement est supérieur ou égal à 15 MDT, tous secteurs", SRC_TIA_PARCOURS),
    "APII": ("projets des secteurs non agricoles dont le coût d'investissement est inférieur à 15 MDT "
             "(directions régionales comprises)", SRC_TIA_PARCOURS),
    "APIA": ("projets du secteur agricole et de la pêche", SRC_TIA_PARCOURS),
    "ONTT": ("projets du secteur touristique (commission nationale pour les projets de moins de 1 MDT)",
             SRC_APII_COMMISSIONS),
    "ONA": ("projets du secteur de l'artisanat", SRC_APII_FRANCHISE),
}
# Raccordements nécessaires pour entrer en production, pour tout projet (STEG, SONEDE, ONAS, Tunisie Télécom).
EQUIPEMENTS_TOUT_PROJET = ["electricite_puissance", "eau_debit", "station_epuration", "telephone"]
PAS_UN_SECTEUR = {"incitations_et_avantages"}  # rubrique de la page de la nomenclature, pas un secteur

# ---------------- Portée de l'offre de l'AFI : ce que le visiteur peut lui demander, et ce qu'elle ne propose pas.
# Sources lues le 2026-12-05 (docs/decisions.md, « Portée de l'offre de l'AFI »). Formes en français, et dans une autre
# langue seulement si elles sont attestées (règle du graphe : une traduction écrite par Claude irait dans « a-valider ») ;
# les autres langues sont reconnues par le sens (formes et descriptions, BGE-M3 multilingue). Pas de « منزل » (maison) :
# c'est aussi le début de noms de lieux (منزل بورقيبة, منزل حر). Une forme est un BIEN demandé, jamais un verbe ou un mot générique
# (« acheter », « procédure » valent aussi pour un appartement).
SRC_LOI_AFI = Literal("https://www.afi.nat.tn/fr/cadre-juridique/ (loi de création de l'AFI, article 2 : lots et "
                      "bâtiments industriels « destinés à la vente ou à la location »)")
SRC_ACTIVITE_AFI = Literal("https://www.afi.nat.tn/fr/lactivite-de-lagence-fonciere-industrielle/ (« l'aménagement des "
                           "zones ainsi que la construction des locaux industriels »)")
SRC_REGLEMENT_ZONE = Literal("base AFI afi.sql, chatbot_connaissances id 89 (règlement d'urbanisme type : cahier des "
                             "charges de la ZI de Jendouba – El Irtiyeh, 2024 ; habitations interdites, sauf logement de "
                             "gardiennage et locaux de séjour du personnel ; centre de vie : commerces, cafés, banques)")
SRC_SERVICES_AFI = Literal("https://www.afi.nat.tn/fr/nos-services/ (via chatbot_connaissances)")
OFFRE, HORS, NEUTRE = (Namespace("https://afi.nat.tn/ontology/dalila#")[c]
                       for c in ("OffreAFI", "HorsOffreAFI", "ExpressionNeutre"))
NOTES_PORTEE = {  # vu le 2026-12-05 : « louer un bâtiment industriel » recevait la démarche d'ACHAT
    "location_lot_batiment": "La loi de création de l'AFI lui permet de louer des lots et des bâtiments industriels, "
                             "mais aucune offre de location n'est publiée dans ses données : dire qu'aucune offre de "
                             "location n'est connue et conseiller de contacter l'AFI (+216 71 124 260) ; ne pas "
                             "présenter la démarche d'achat comme une démarche de location.",
}
PORTEE = [  # (id, classe, motif, libellé, formes, descriptions (pour le sens), sources)
    ("lot_industriel", OFFRE, None, "Lot de terrain industriel",
     ["lot industriel", "lots industriels", "terrain industriel", "terrains industriels", "lot de terrain",
      "parcelle industrielle", "lot aménagé", "lots aménagés"],
     ["acheter un lot de terrain industriel aménagé dans une zone industrielle de l'AFI",
      "lots industriels disponibles : prix au mètre carré, surface, zone"], [SRC_LOI_AFI]),
    ("location_lot_batiment", OFFRE, None, "Location d'un lot ou d'un bâtiment industriel",
     ["louer un lot", "location d'un lot", "location de lot", "location de lots", "louer un terrain industriel",
      "louer un bâtiment industriel", "location d'un bâtiment industriel", "louer un local industriel",
      "location d'un local industriel", "louer un hangar"],
     ["louer un lot ou un bâtiment industriel auprès de l'AFI"], [SRC_LOI_AFI]),
    ("batiment_industriel", OFFRE, None, "Bâtiment ou local industriel",
     ["bâtiment industriel", "bâtiments industriels", "local industriel", "locaux industriels", "hangar", "hangars",
      "usine clé en main", "atelier industriel"],
     ["acheter, louer ou construire un bâtiment industriel, une usine, un atelier ou un dépôt dans une zone industrielle"],
     [SRC_LOI_AFI, SRC_ACTIVITE_AFI]),
    ("commerce_centre_de_vie", OFFRE, None, "Commerce ou service dans le centre de vie d'une zone industrielle",
     ["centre de vie"],
     ["ouvrir un commerce, un café, un restaurant ou une banque dans le centre de vie d'une zone industrielle"],
     [SRC_REGLEMENT_ZONE]),
    ("logement_gardien", OFFRE, None, "Logement du gardien ou du personnel sur un lot industriel",
     ["logement de gardien", "logement du gardien", "logement de gardiennage", "loge de gardien", "loge du gardien",
      "local de séjour du personnel", "locaux de séjour du personnel", "studio du personnel", "studios du personnel"],
     ["construire une loge de gardien ou des studios pour le personnel indispensable sur un lot industriel"],
     [SRC_REGLEMENT_ZONE]),
    ("bureaux_sur_lot", OFFRE, None, "Bureaux sur un lot industriel",
     ["bureaux de l'usine", "bureaux sur le lot"],
     ["construire des bureaux sur un lot industriel, à côté de l'usine"], [SRC_REGLEMENT_ZONE]),
    ("demarches_afi", OFFRE, None, "Démarches et services de l'AFI", [],
     ["démarches auprès de l'AFI pour acheter un lot", "documents à fournir et frais pour acheter un lot à l'AFI",
      "attestation de situation foncière d'un lot", "attestation de mainlevée", "titre foncier du lot",
      "attestation d'insertion d'hypothèque pour un prêt bancaire", "acte de précision ou contrat final",
      "copie conforme du contrat", "vente aux enchères de lots", "autorisation de vente pour une société de leasing",
      "demande d'acquisition d'un lot", "délai pour construire après l'achat d'un lot"], [SRC_SERVICES_AFI]),
    ("investissement_industriel", OFFRE, None, "Investissement industriel en Tunisie", [],
     ["incitations, subventions et avantages pour investir dans un projet industriel en Tunisie",
      "organismes d'investissement : APII, TIA, FIPA, APIA", "créer une usine ou un projet industriel en Tunisie"],
     [SRC_LOI_AFI]),
    ("zones_industrielles", OFFRE, None, "Zones industrielles de l'AFI", [],
     ["zones industrielles de l'AFI : équipements, électricité, eau, distances au port et à l'autoroute, cahier des "
      "charges"], [SRC_ACTIVITE_AFI]),
    # ---- hors de l'offre
    ("logement", HORS, "logement", "Logement d'habitation",
     ["logement", "logements", "appartement", "appartements", "maison", "maisons", "villa", "villas", "duplex",
      "triplex", "habitation", "habitations", "logement d'habitation", "résidence secondaire", "immeuble d'habitation",
      "terrain à bâtir", "terrains à bâtir", "terrain constructible", "lotissement résidentiel", "terrain résidentiel",
      "lot résidentiel", "logement social", "chambre à louer", "colocation", "maison de vacances",
      "location saisonnière", "logement étudiant"],
     ["acheter ou louer un appartement, une maison ou une villa pour y habiter",
      "logement d'habitation, résidence, location d'un appartement meublé",
      "terrain à bâtir pour construire sa maison"], [SRC_REGLEMENT_ZONE, SRC_LOI_AFI]),
    ("terre_agricole", HORS, "agricole", "Terre agricole",
     ["terrain agricole", "terrains agricoles", "terre agricole", "terres agricoles", "parcelle agricole",
      "exploitation agricole", "oliveraie", "verger", "terre à cultiver", "terrain pour l'agriculture",
      # attestées dans les textes de l'AFI (https://www.afi.nat.tn/شركاؤنا/ : « الأراضي الفلاحية التابعة للدولة ») ;
      # plus longues que « أرض » (lot, lexique) : elles l'emportent
      ("الأراضي الفلاحية", "ar"), ("أراضي فلاحية", "ar"), ("أرض فلاحية", "ar")],
     ["acheter ou louer une terre agricole, une ferme ou un verger pour cultiver"],
     [SRC_LOI_AFI, Literal("https://www.afi.nat.tn/شركاؤنا/ (forme arabe attestée)")]),
    ("emploi", HORS, "emploi", "Emploi et recrutement",
     ["offre d'emploi", "offres d'emploi", "chercher un emploi", "cherche un emploi", "chercher du travail",
      "cherche du travail", "demande d'emploi", "recrutement à l'AFI", "travailler à l'AFI", "emploi à l'AFI",
      "postuler", "envoyer mon cv", "stage de fin d'études"],
     ["chercher un emploi, un travail ou un stage ; envoyer son CV ; recrutement"], [SRC_LOI_AFI]),
    # ---- expressions qui contiennent un mot de bien sans en demander un
    ("maison_mere", NEUTRE, None, "Maison mère d'une société", ["maison mère", "société mère"], [], []),
    # repères de sens seulement (aucune forme) : un message de conversation ou d'un autre sujet n'est jamais
    # rapproché d'un bien hors de l'offre (« merci beaucoup » n'est pas une demande de logement)
    ("conversation_autres_sujets", NEUTRE, None, "Conversation et autres sujets", [],
     ["bonjour", "merci beaucoup", "au revoir", "d'accord", "oui", "non", "je n'ai pas compris", "qui es-tu ?",
      "peux-tu répéter ?", "recette de cuisine", "la météo de demain", "un match de football", "la politique",
      "écris-moi un poème", "traduis ce texte", "quelle heure est-il ?"], []),
]


def slug(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:80]


def lab(g, n, texte, lang="fr"):
    g.add((n, SKOS.prefLabel, Literal(texte, lang=lang)))


def morceaux(texte, sep=";"):
    return [re.sub(r"\s+", " ", x).strip(" .;") for x in re.split(sep, texte) if len(x.strip(" .;")) > 2]


def main():
    ds = Dataset()
    core, abox, lex, aval = (ds.graph(G[n]) for n in ("core", "abox", "lexique", "a-valider"))
    core.parse(ONTOLOGIE / "dalila.ttl")
    aval.parse(ONTOLOGIE / "libelles_a_valider.ttl")
    con = db("root")
    cur = con.cursor()

    def q(sql):
        cur.execute(sql)
        return cur.fetchall()

    # ---------------- Lieux, lots, commodités (liens seulement, aucun chiffre)
    for r in q("SELECT code, nom_fr, nom_ar FROM dalila_gouvernorats"):
        n = D[f"gouvernorat/{r['code']}"]
        abox.add((n, RDF.type, DAL.Gouvernorat))
        lab(abox, n, r["nom_fr"])
        lab(abox, n, r["nom_ar"], "ar")
        abox.add((n, DAL.idAFI, Literal(str(r["code"]))))
    regimes = {1: D["regime/developpement_regional"], 0: D["regime/littoral_grand_tunis"]}
    for (k, n), (fr, src) in zip(regimes.items(), [("Zone de développement régional", 13), ("Zone littorale ou Grand Tunis", 15)]):
        abox.add((n, RDF.type, DAL.RegimeZone))
        lab(abox, n, fr)
        abox.add((n, DCTERMS.source, Literal(f"base AFI afi.sql, chatbot_connaissances id {src}")))
    alias = {}
    for a in q("SELECT zone_id, alias, langue FROM dalila_zone_alias"):
        alias.setdefault(a["zone_id"], []).append(a)
    for z in q("SELECT zone_id, nom_fr, nom_ar, gouvernorat_code, zone_developpement_regional FROM v_pub_zones"):
        n = D[f"zone/{z['zone_id']}"]
        abox.add((n, RDF.type, DAL.ZoneIndustrielle))
        lab(abox, n, z["nom_fr"])
        if z["nom_ar"]:
            lab(abox, n, z["nom_ar"], "ar")
        abox.add((n, DAL.idAFI, Literal(z["zone_id"])))
        abox.add((n, DCTERMS.source, SRC_BASE))
        for a in alias.get(z["zone_id"], []):
            abox.add((n, SKOS.hiddenLabel, Literal(a["alias"], lang=a["langue"])))  # ancien nom : reconnu, pas affiché
        abox.add((n, DAL.dansGouvernorat, D[f"gouvernorat/{z['gouvernorat_code']}"]))
        if z["zone_developpement_regional"] is not None:
            abox.add((n, DAL.aRegime, regimes[int(z["zone_developpement_regional"])]))
    for r in q("SELECT lot_id, zone_id FROM v_pub_lots"):
        n = D[f"lot/{r['lot_id']}"]
        abox.add((n, RDF.type, DAL.Lot))
        abox.add((n, DAL.idAFI, Literal(str(r["lot_id"]))))
        abox.add((n, DAL.dansZone, D[f"zone/{r['zone_id']}"]))
    TYPES = {"aeroport": ("Aéroport", DAL.TypeProximite), "port": ("Port", DAL.TypeProximite),
             "gare": ("Gare", DAL.TypeProximite), "autoroute": ("Autoroute", DAL.TypeProximite),
             "gazoduc": ("Gazoduc", DAL.TypeProximite),
             "electricite_puissance": ("Électricité", DAL.TypeEquipement), "eau_debit": ("Eau", DAL.TypeEquipement),
             "gaz_pression": ("Gaz", DAL.TypeEquipement), "telephone": ("Téléphone", DAL.TypeEquipement),
             "station_epuration": ("Assainissement", DAL.TypeEquipement)}
    SERV = {"bank": "Banque", "poste": "Bureau de poste", "hospital": "Hôpital / dispensaire", "clinique": "Clinique / laboratoire",
            "ecole": "École", "college": "Collège", "lycee": "Lycée", "faculte": "Faculté / institut", "hotel": "Hôtel",
            "restaurant": "Restaurant", "parking": "Parking"}
    for k, (fr, c) in TYPES.items():
        abox.add((D[f"commodite/{k}"], RDF.type, c))
        lab(abox, D[f"commodite/{k}"], fr)
    for k, fr in SERV.items():
        abox.add((D[f"service_proche/{k}"], RDF.type, DAL.TypeService))
        lab(abox, D[f"service_proche/{k}"], fr)
    for r in q("SELECT DISTINCT zone_id, type FROM v_pub_zone_distances"):
        abox.add((D[f"zone/{r['zone_id']}"], DAL.procheDe, D[f"commodite/{r['type']}"]))
    for r in q("SELECT DISTINCT zone_id, type FROM v_pub_zone_equipements"):
        if r["type"] in TYPES:
            abox.add((D[f"zone/{r['zone_id']}"], DAL.aEquipement, D[f"commodite/{r['type']}"]))
    for r in q("SELECT DISTINCT zone_id, categorie FROM v_pub_services_proches"):
        if r["categorie"] in SERV:
            abox.add((D[f"zone/{r['zone_id']}"], DAL.aServiceProche, D[f"service_proche/{r['categorie']}"]))
    for r in q("SELECT id, zone_id, zone, annee, lien_pdf FROM dalila_cahiers"):
        n = D[f"document/cahier_{r['id']}"]
        abox.add((n, RDF.type, DAL.CahierDesCharges))
        lab(abox, n, f"Cahier des charges {r['zone']} {r['annee']}".strip())
        if (r["lien_pdf"] or "").startswith("http"):
            abox.add((n, DAL.lienPDF, Literal(r["lien_pdf"], datatype=XSD.anyURI)))
        abox.add((n, DCTERMS.source, Literal(r["lien_pdf"] or "fourni par les organisateurs")))
        if r["zone_id"]:
            abox.add((D[f"zone/{r['zone_id']}"], DAL.aDocument, n))

    # ---------------- Organismes
    ORG = {"AFI": "Agence Foncière Industrielle", "APII": "Agence de Promotion de l'Industrie et de l'Innovation",
           "TIA": "Tunisia Investment Authority", "FIPA": "Agence de Promotion de l'Investissement Extérieur",
           "APIA": "Agence de Promotion des Investissements Agricoles", "SICAD": "Système d'information des procédures administratives",
           "ANPE": "Agence Nationale de Protection de l'Environnement", "GMG": "Groupement de Maintenance et de Gestion de la zone industrielle",
           "ONTT": "Office National du Tourisme Tunisien", "ONA": "Office National de l'Artisanat"}
    for k, fr in ORG.items():
        n = D[f"organisme/{k}"]
        abox.add((n, RDF.type, DAL.Organisme))
        lab(abox, n, fr)
        abox.add((n, SKOS.altLabel, Literal(k)))
        abox.add((n, DCTERMS.source, Literal("noms cités dans les sites officiels et la base de connaissances AFI")))
        if k in ROLE_ORGANISME:
            role, src = ROLE_ORGANISME[k]
            abox.add((n, DCTERMS.description, Literal(role, lang="fr")))
            abox.add((n, DCTERMS.source, src))

    # ---------------- Secteurs et activités : nomenclature de l'APII (page lue le 25/11)
    # page publique gardée dans db/reference/ (le graphe se construit sans le corpus) ; le corpus, s'il est là et plus
    # récent, la remplace
    nomen = json.load(open(RACINE / "db" / "reference" / "nomenclature_apii.json", encoding="utf-8"))["texte"]
    pages = DONNEES / "corpus" / "pages_web.jsonl"
    for l in (open(pages, encoding="utf-8") if pages.exists() else []):
        p = json.loads(l)
        if "mcat=12&mrub=213" in p["url"] and "/fr/" in p["url"]:
            nomen = p["texte"]
            break
    n_act = 0
    if nomen:
        for bloc in re.split(r"\n## ", "\n" + nomen)[1:]:
            titre, *lignes = bloc.split("\n")
            if slug(titre) in PAS_UN_SECTEUR:
                continue
            sec = D[f"secteur/{slug(titre)}"]
            abox.add((sec, RDF.type, DAL.SecteurActivite))
            lab(abox, sec, titre.strip())
            abox.add((sec, DCTERMS.source, SRC_APII_NOMENCLATURE))
            for li in lignes:
                if li.startswith("- ") and len(li) > 4:
                    a = D[f"activite/{slug(li[2:])}"]
                    abox.add((a, RDF.type, DAL.Activite))
                    lab(abox, a, li[2:].strip())
                    abox.add((a, DAL.dansSecteur, sec))
                    abox.add((a, DCTERMS.source, SRC_APII_NOMENCLATURE))
                    n_act += 1
    peche = D["secteur/peche_aquaculture"]  # exemple BF20 du cahier des charges : la pêche relève de l'APIA, près d'un port
    abox.add((peche, RDF.type, DAL.SecteurActivite))
    lab(abox, peche, "Pêche et aquaculture")
    abox.add((peche, DAL.organismeCompetent, D["organisme/APIA"]))
    abox.add((peche, DAL.commoditeUtile, D["commodite/port"]))
    abox.add((peche, DCTERMS.source, SRC_CDC))
    # Organismes compétents et raccordements, pour chaque secteur, d'après les textes officiels (pas de supposition)
    for sec in set(abox.subjects(RDF.type, DAL.SecteurActivite)):
        ident = str(sec).rsplit("/", 1)[-1]
        orgs = ["TIA"] + (["APIA"] if ident == "peche_aquaculture" else ["APII"])
        if ident == "hebergement_et_restauration":
            orgs.append("ONTT")
        for o in orgs:
            abox.add((sec, DAL.organismeCompetent, D[f"organisme/{o}"]))
        for eq in EQUIPEMENTS_TOUT_PROJET:
            abox.add((sec, DAL.commoditeUtile, D[f"commodite/{eq}"]))
        abox.add((sec, DCTERMS.source, SRC_TIA_PARCOURS))

    # ---------------- Incitations : règles TIA citées mot pour mot (zone 1 / zone 2 du développement régional)
    cur.execute("SELECT contenu FROM chatbot_sources WHERE id = 3")
    tia = cur.fetchone()["contenu"]
    for zone_num in (1, 2):
        m = re.search(rf"Liste des incitations de la zone {zone_num}\s*(.*?)(?:Liste des incitations de la zone|\*Peuvent|$)",
                      tia, re.S)
        if not m:
            continue
        for i, ligne in enumerate([l.strip() for l in m.group(1).split("\n") if len(l.strip()) > 20], 1):
            n = D[f"incitation/tia_zone{zone_num}_{i}"]
            abox.add((n, RDF.type, DAL.RegleIncitation))
            lab(abox, n, f"Développement régional, zone {zone_num} : {ligne}")
            abox.add((n, DAL.texteSource, Literal(ligne, lang="fr")))
            abox.add((n, DCTERMS.source, SRC_TIA))
            abox.add((regimes[1], DAL.avantage, n))
    abox.add((regimes[1], RDFS.comment, Literal(
        "La TIA distingue une zone 1 et une zone 2 de développement régional ; la base AFI ne dit pas à quel "
        "groupe appartient chaque zone industrielle.", lang="fr")))

    # ---------------- Services de l'AFI : procédures, étapes, pièces, frais (tirés des fiches 12 à 25)
    kb = {r["id"]: r for r in q("SELECT id, question, reponse FROM chatbot_connaissances WHERE id BETWEEN 12 AND 25")}
    SERVICES = {  # service -> [(procédure, fiches, régime)]  ; fiches vérifiées sur leurs titres
        "acquisition_lot": ("Acquisition d'un lot", [("acquisition_regional", [13, 14], 1),
                                                     ("acquisition_littoral", [15, 16, 17], 0)]),
        "vente_encheres": ("Vente aux enchères", [("encheres", [24, 25], None)]),
        "attestation_situation_fonciere": ("Attestation de situation foncière", [("situation_fonciere", [18], None)]),
        "attestation_insertion_hypotheque": ("Attestation d'insertion d'hypothèque", [("hypotheque", [19], None)]),
        "acte_precision_contrat_final": ("Acte de précision ou contrat final", [("acte_precision", [20], None)]),
        "autorisation_vente_leasing": ("Autorisation de vente (société de leasing)", [("autorisation_leasing", [21], None)]),
        "copie_conforme": ("Copie conforme", [("copie_conforme", [22], None)]),
        "attestation_mainlevee": ("Attestation de mainlevée", [("mainlevee", [23], None)]),
    }
    n_etapes = n_pieces = n_frais = 0
    for sk, (sfr, procs) in SERVICES.items():
        s = D[f"service/{sk}"]
        abox.add((s, RDF.type, DAL.ServiceAFI))
        lab(abox, s, sfr)
        abox.add((s, DAL.fourniPar, D["organisme/AFI"]))
        abox.add((s, DCTERMS.source, Literal("https://www.afi.nat.tn/fr/nos-services/ (via chatbot_connaissances)")))
        for pk, fiches, reg in procs:
            p = D[f"procedure/{pk}"]
            abox.add((p, RDF.type, DAL.Procedure))
            lab(abox, p, f"{sfr}" + ("" if reg is None else f" ({'développement régional' if reg else 'littoral / Grand Tunis'})"))
            abox.add((s, DAL.aProcedure, p))
            if reg is not None:
                abox.add((p, DAL.pourRegime, regimes[reg]))
            for f in fiches:
                abox.add((p, DAL.ficheAFI, Literal(f)))
                src = Literal(f"base AFI afi.sql, chatbot_connaissances id {f}")
                t = kb[f]["reponse"]
                fr_ = re.search(r"frais\s*:\s*([^\n.]+DT[^\n.]*)", t, re.I)
                if fr_:
                    fn = D[f"frais/{pk}"]
                    abox.add((fn, RDF.type, DAL.Frais))
                    lab(abox, fn, f"{sfr} : {fr_.group(1).strip()}")
                    abox.add((fn, DAL.texteSource, Literal(fr_.group(0).strip(), lang="fr")))
                    abox.add((fn, DCTERMS.source, src))
                    abox.add((p, DAL.aFrais, fn))
                    n_frais += 1
                et = re.search(r"(?:Étapes|Déroulement|conditions)\s*:\s*(.*?)(?:\nDocuments requis|\n\(Source|$)", t, re.S | re.I)
                if et and re.search(r"\d\)", et.group(1)):
                    for i, e in enumerate(morceaux(et.group(1), r"\s*\d+\)\s*"), 1):
                        en = D[f"etape/{pk}_{f}_{i}"]
                        abox.add((en, RDF.type, DAL.Etape))
                        lab(abox, en, e[:300])
                        abox.add((en, DAL.ordre, Literal(i)))
                        abox.add((en, DCTERMS.source, src))
                        abox.add((p, DAL.aEtape, en))
                        n_etapes += 1
                docs = re.search(r"Documents requis[^:]*:\s*(.*?)(?:\n\(Source|$)", t, re.S)
                if docs:
                    phase = ""
                    for bloc in re.split(r"\b(I{1,3}\.\s*[^:]+:)", docs.group(1)):
                        if re.match(r"I{1,3}\.", bloc):
                            phase = bloc.strip(" :")
                            continue
                        for i, d in enumerate(morceaux(bloc), 1):
                            pn = D[f"piece/{pk}_{slug(d)[:60]}"]
                            abox.add((pn, RDF.type, DAL.Piece))
                            lab(abox, pn, d[:300])
                            if phase:
                                abox.add((pn, RDFS.comment, Literal(phase, lang="fr")))
                            abox.add((pn, DCTERMS.source, src))
                            abox.add((p, DAL.demandePiece, pn))
                            n_pieces += 1
    for fid, titre in (("demande_acquisition_fr", "Demande d'acquisition d'un lot (AFI, FR)"),
                       ("demande_acquisition_ar", "Demande d'acquisition d'un lot (AFI, AR)")):
        n = D[f"document/{fid}"]
        abox.add((n, RDF.type, DAL.Formulaire))
        lab(abox, n, titre)
        abox.add((n, DCTERMS.source, Literal("https://www.afi.nat.tn/fr/documents/")))
        for pk in ("acquisition_regional", "acquisition_littoral"):
            abox.add((D[f"procedure/{pk}"], DAL.formulaire, n))
    for k, fr in (("usine", "Usine"), ("depot", "Dépôt / entrepôt"), ("atelier", "Atelier")):
        n = D[f"nature/{k}"]
        abox.add((n, RDF.type, DAL.NatureProjet))
        lab(abox, n, fr)

    # ---------------- Portée de l'offre de l'AFI (filtre d'entrée et de sortie, dalila/traitement/portee.py)
    n_portee = 0
    for ident, classe, motif, titre, formes, descriptions, sources in PORTEE:
        n = D[f"portee/{ident}"]
        abox.add((n, RDF.type, classe))
        lab(abox, n, titre)
        if ident in NOTES_PORTEE:   # ce que la réponse doit dire, donné au modèle comme une donnée
            abox.add((n, RDFS.comment, Literal(NOTES_PORTEE[ident], lang="fr")))
        for f in formes:   # « forme » (français) ou (forme, langue) pour une forme attestée dans une autre langue
            f, lg = (f, "fr") if isinstance(f, str) else f
            abox.add((n, SKOS.altLabel, Literal(f, lang=lg)))
        for d in descriptions:
            abox.add((n, DCTERMS.description, Literal(d, lang="fr")))
        for s in sources:
            abox.add((n, DCTERMS.source, s))
        if motif:
            abox.add((n, DAL.motifPortee, Literal(motif)))
        n_portee += 1

    # ---------------- Lexique : formes attestées seulement (les autres vont dans « a-valider »)
    lexique = json.load(open(LEXIQUE / "lexique_tunisien.json", encoding="utf-8"))["concepts"]
    CIBLE = {  # concept du lexique -> concept du graphe (correction G5 : usine -> nature du projet, papiers -> pièce)
        "terrain": DAL.Lot, "zone_industrielle": DAL.ZoneIndustrielle, "gouvernorat": DAL.Gouvernorat,
        "projet": DAL.Projet, "usine": D["nature/usine"], "depot": D["nature/depot"],
        "port": D["commodite/port"], "aeroport": D["commodite/aeroport"], "autoroute": D["commodite/autoroute"],
        "gare": D["commodite/gare"], "electricite": D["commodite/electricite_puissance"],
        "eau": D["commodite/eau_debit"], "gaz": D["commodite/gaz_pression"], "subvention": DAL.RegleIncitation,
        "avantages": DAL.Incitation, "procedure": DAL.Procedure, "papiers": DAL.Piece, "demande": DAL.Formulaire,
        "acheter": D["service/acquisition_lot"], "encheres": D["service/vente_encheres"],
        "cahier_des_charges": DAL.CahierDesCharges, "poisson": D["secteur/peche_aquaculture"], "proche": DAL.Commodite,
        # crédit bancaire -> attestation d'insertion d'hypothèque : lien donné par la fiche AFI 19 (« pour un prêt
        # bancaire ») et par l'exemple BF22 du cahier des charges (« la banque me demande un papier pour mon prêt »)
        "credit": D["service/attestation_insertion_hypotheque"],
    }
    OK = {"vu_conversations_afi", "vu_cahier_des_charges_afi", "vu_corpus_public", "vu_textes_afi_seulement"}
    n_lex = n_aval = 0
    for c in lexique:
        cible = CIBLE.get(c["id"])
        if cible is None:
            continue
        for f in c.get("francais") or []:
            lex.add((cible, SKOS.altLabel, Literal(f, lang="fr"))); n_lex += 1
        if c.get("anglais"):
            lex.add((cible, SKOS.altLabel, Literal(c["anglais"], lang="en"))); n_lex += 1
        for key, lang in (("arabe_standard", "ar"), ("tunisien_arabe", "aeb-Arab"), ("arabizi", "aeb-Latn"),
                          ("francais_melange", "aeb-Latn")):
            for f in c.get(key) or []:
                forme = re.sub(r"\s*\(.*?\)", "", f["forme"] if isinstance(f, dict) else f).strip()
                if not forme:
                    continue
                if not isinstance(f, dict) or f.get("statut") in OK:
                    lex.add((cible, SKOS.altLabel, Literal(forme, lang=lang))); n_lex += 1
                else:
                    aval.add((cible, SKOS.altLabel, Literal(forme, lang=lang)))
                    aval.add((cible, DAL.aValider, Literal(forme))); n_aval += 1
    # activités de la nomenclature reliées aux mots du lexique par mot-clé (plastique, textile, bois…)
    MOTS = {"plastique": r"plasti", "textile": r"textil|vêtement|habill|tissage|filature",
            "agroalimentaire": r"aliment|boisson|lait|conserve", "bois": r"\bbois\b", "emballage": r"emballage"}
    for c in lexique:
        if c["id"] in MOTS:
            formes = [x["forme"] if isinstance(x, dict) else x for x in (c.get("arabizi") or []) + (c.get("tunisien_arabe") or [])
                      if not isinstance(x, dict) or x.get("statut") in OK]
            for a in list(abox.subjects(RDF.type, DAL.Activite)):
                if re.search(MOTS[c["id"]], str(abox.value(a, SKOS.prefLabel)), re.I):
                    for f in (c.get("francais") or []):
                        lex.add((a, SKOS.altLabel, Literal(f, lang="fr")))
                    for f in formes:
                        lex.add((a, SKOS.altLabel, Literal(re.sub(r"\s*\(.*?\)", "", f).strip(), lang="aeb")))
    # synonymes français des commodités (cas « commodités près de la zone… »)
    for f in ("commodités", "commodité", "équipements", "équipement", "infrastructures", "services", "à proximité",
              "proximité", "aux alentours", "autour de la zone"):
        lex.add((DAL.Commodite, SKOS.altLabel, Literal(f, lang="fr")))

    # ---------------- Écriture, Oxigraph, contrôles
    # Tout est d'abord construit à côté (dalila.new.trig, store.new) ; le graphe en service (dalila.trig, store)
    # n'est remplacé QUE si tous les contrôles passent. Sinon il reste en place et le script sort en erreur.
    out = GRAPHE / "abox"
    out.mkdir(exist_ok=True)
    trig_new, trig = out / "dalila.new.trig", out / "dalila.trig"
    ds.serialize(trig_new, format="trig")
    # synonymes appris des conversations (BF18, BF19) : un graphe nommé appris/<id> par ajout, contrôlé avec le reste
    # (SHACL, OWL RL) ; un ajout annulé (actif = 0) n'y entre plus (BF21)
    appris = []
    try:
        for r in q("SELECT id, terme, concept_uri FROM agent_appris_synonymes WHERE actif = 1"):
            ga = ds.graph(G[f"appris/{r['id']}"])
            ga.add((URIRef(r["concept_uri"]), SKOS.altLabel, Literal(r["terme"])))
            appris.append(ga)
    except Exception:  # noqa: BLE001  (table pas encore créée : rien d'appris)
        pass
    if appris:
        ds.serialize(trig_new, format="trig")
    union = Graph()
    for gr in (core, abox, lex, aval, *appris):
        for t in gr:
            union.add(t)
    import pyshacl, owlrl
    conforme, _, rapport_txt = pyshacl.validate(union, shacl_graph=Graph().parse(ONTOLOGIE / "shapes.ttl"),
                                                inference="none", abort_on_first=False)
    ferme = Graph()
    for t in core:
        ferme.add(t)
    for t in abox:
        ferme.add(t)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(ferme)
    erreurs = [str(o) for o in ferme.objects(None, URIRef("http://www.daml.org/2002/03/agents/agent-ont#error"))]
    import pyoxigraph as ox
    store_dir, store_new, store_prev = (GRAPHE / n for n in ("store", "store.new", "store.prev"))
    if store_new.exists():
        shutil.rmtree(store_new)  # reste d'une construction précédente interrompue
    store = ox.Store(str(store_new))
    store.bulk_load(path=str(trig_new), format=ox.RdfFormat.TRIG)
    store.flush()
    reqs = {}
    for f in sorted((ONTOLOGIE / "queries").glob("*.rq")):
        rows = list(store.query(f.read_text(encoding="utf-8"), use_default_graph_as_union=True))
        reqs[f.stem] = {"nb_resultats": len(rows), "exemple": [[str(v) for v in r] for r in rows[:3]]}
    del store  # libère les fichiers de store.new avant de le renommer (Windows)
    gc.collect()
    echecs = ([] if conforme else ["SHACL non conforme"]) + ([f"OWL RL : {len(erreurs)} erreur(s)"] if erreurs else []) \
        + [f"requête sans résultat : {k}" for k, v in reqs.items() if v["nb_resultats"] == 0]
    if not echecs:  # mise en service : l'ancien graphe est gardé dans store.prev (retour arrière possible)
        if store_prev.exists():
            shutil.rmtree(store_prev)
        if store_dir.exists():
            store_dir.rename(store_prev)
        store_new.rename(store_dir)
        trig_new.replace(trig)
    langs = {}
    for gname, gr in (("lexique", lex), ("a-valider", aval), ("core+abox", core + abox)):
        for o in gr.objects(None, SKOS.prefLabel):
            langs.setdefault(o.language or "-", [0, 0, 0])[["lexique", "a-valider", "core+abox"].index(gname)] += 1
        for o in gr.objects(None, SKOS.altLabel):
            langs.setdefault(o.language or "-", [0, 0, 0])[["lexique", "a-valider", "core+abox"].index(gname)] += 1
    rapport = {"genere_le": datetime.datetime.now().isoformat(timespec="minutes"),
               "triplets": {"core": len(core), "abox": len(abox), "lexique": len(lex), "a-valider": len(aval)},
               "activites_nomenclature_APII": n_act, "portee": n_portee, "etapes": n_etapes, "pieces": n_pieces, "frais": n_frais,
               "libelles_par_langue_[lexique,a-valider,core+abox]": langs,
               "shacl_conforme": conforme, "shacl_rapport": rapport_txt[:3000] if not conforme else "",
               "owlrl_erreurs": erreurs[:10], "requetes_sparql_oxigraph": reqs,
               "toutes_les_requetes_repondent": all(v["nb_resultats"] > 0 for v in reqs.values()),
               "mis_en_service": not echecs, "echecs": echecs}
    (out / "rapport_graphe.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in rapport.items() if k != "requetes_sparql_oxigraph"}, ensure_ascii=False, indent=1))
    print({k: v["nb_resultats"] for k, v in reqs.items()})
    if echecs:
        print("GRAPHE REFUSÉ, l'ancien reste en service :", "; ".join(echecs), file=sys.stderr)
        sys.exit(1)
    print("graphe mis en service (ancien gardé dans ontology/store.prev)")


if __name__ == "__main__":
    main()
