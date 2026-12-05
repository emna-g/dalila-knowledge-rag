"""Parcours guidé d'une recherche de lot : une question à la fois, comme un conseiller (conversation suivie demandée par
l'AFI). Après le lieu : zone industrielle, surface, budget, proximité, activité du projet, puis les suites (fiche de la
zone, demande d'acquisition, étude de projet).

Le harnais, pas le modèle, tient le parcours : chaque bouton porte un libellé fixe (ci-dessous, dans les 6 langues) ;
quand le visiteur clique, le harnais sait quelle valeur il a choisie (« de 1 000 à 5 000 m² » -> 1 000 à 5 000 m²) et
l'ajoute à la recherche même si le modèle l'oublie. Une étape n'est jamais redemandée ; « peu importe » compte comme une
réponse. Une question n'est posée que si elle départage vraiment les lots trouvés (plusieurs zones, surfaces ou prix
différents). Nommer un nouveau lieu recommence le parcours.

    e = etat(messages_du_visiteur, messages_de_dalila)          # ce qui a été choisi, d'après les boutons cliqués
    criteres(e)                                                 # -> arguments ajoutés à chercher_lots
    prochaine(resultat_chercher_lots, e, langue, ecriture)      # -> lignes : question + [[CHOIX:...]] (ou les suites)

Les libellés sont des textes d'interface (comme les boutons du site), pas des règles de langue. Allemand et turc : à
faire relire par un locuteur.
"""
import re, unicodedata

LANGUES = ("fr", "en", "ar", "de", "tr", "tn_latin", "tn_arabe")   # tunisien : arabizi, lettres arabes
SURFACES = [(None, 1000), (1000, 5000), (5000, None)]
BUDGETS = [(None, 50000), (50000, 200000), (200000, None)]
PROXIMITES = ["port", "aeroport", "autoroute", "gare"]
KM_PROCHE = 30

T = {
    "zone": {"fr": "Quelle zone industrielle vous intéresse ?", "en": "Which industrial zone interests you?",
             "ar": "أي منطقة صناعية تهمّك؟", "de": "Welches Industriegebiet interessiert Sie?",
             "tr": "Hangi sanayi bölgesi ilginizi çekiyor?", "tn_latin": "Ama zone industrielle t7eb?",
             "tn_arabe": 'آما منطقة صناعية تحب؟'},
    "toutes_zones": {"fr": "Toutes les zones", "en": "All zones", "ar": "كل المناطق", "de": "Alle Gebiete",
                     "tr": "Tüm bölgeler", "tn_latin": "Les zones lkol",
             "tn_arabe": 'المناطق الكل'},
    "surface": {"fr": "Quelle surface vous faut-il ?", "en": "How much land do you need?",
                "ar": "ما المساحة التي تحتاجها؟", "de": "Wie viel Fläche brauchen Sie?",
                "tr": "Ne kadar alana ihtiyacınız var?", "tn_latin": "9addech surface tesha9?",
             "tn_arabe": 'قدّاش مساحة تستحق؟'},
    "surfaces": {"fr": ["moins de 1 000 m²", "de 1 000 à 5 000 m²", "plus de 5 000 m²"],
                 "en": ["under 1,000 m²", "1,000 to 5,000 m²", "over 5,000 m²"],
                 "ar": ["أقل من 1000 م²", "من 1000 إلى 5000 م²", "أكثر من 5000 م²"],
                 "de": ["unter 1.000 m²", "1.000 bis 5.000 m²", "über 5.000 m²"],
                 "tr": ["1.000 m²'den az", "1.000 ile 5.000 m² arası", "5.000 m²'den fazla"],
                 "tn_latin": ["a9al men 1000 m²", "bin 1000 w 5000 m²", "akther men 5000 m²"],
             "tn_arabe": ['أقل من 1000 م²', 'بين 1000 و5000 م²', 'أكثر من 5000 م²']},
    "budget": {"fr": "Quel est votre budget pour le terrain ?", "en": "What is your budget for the land?",
               "ar": "ما هي ميزانيتك لشراء الأرض؟", "de": "Wie hoch ist Ihr Budget für das Grundstück?",
               "tr": "Arsa için bütçeniz ne kadar?", "tn_latin": "9addech el budget mte3ek lel ardh?",
             "tn_arabe": 'قدّاش الميزانية متاعك للأرض؟'},
    "budgets": {"fr": ["moins de 50 000 DT", "de 50 000 à 200 000 DT", "plus de 200 000 DT"],
                "en": ["under 50,000 DT", "50,000 to 200,000 DT", "over 200,000 DT"],
                "ar": ["أقل من 50000 دينار", "من 50000 إلى 200000 دينار", "أكثر من 200000 دينار"],
                "de": ["unter 50.000 DT", "50.000 bis 200.000 DT", "über 200.000 DT"],
                "tr": ["50.000 DT'den az", "50.000 ile 200.000 DT arası", "200.000 DT'den fazla"],
                "tn_latin": ["a9al men 50000 DT", "bin 50000 w 200000 DT", "akther men 200000 DT"],
             "tn_arabe": ['أقل من 50000 دينار', 'بين 50000 و200000 دينار', 'أكثر من 200000 دينار']},
    "proximite": {"fr": "Votre activité a-t-elle besoin d'être proche de… ?", "en": "Does your activity need to be near…?",
                  "ar": "هل يحتاج نشاطك إلى القرب من…؟", "de": "Muss Ihr Betrieb in der Nähe sein von…?",
                  "tr": "Faaliyetinizin yakın olması gereken yer…?", "tn_latin": "L'activité mte3ek lazemha 9rib men…?",
             "tn_arabe": 'النشاط متاعك يلزمو يكون قريب من…؟'},
    "proximites": {"fr": ["un port", "un aéroport", "une autoroute", "une gare"],
                   "en": ["a port", "an airport", "a motorway", "a railway station"],
                   "ar": ["ميناء", "مطار", "طريق سيارة", "محطة قطار"],
                   "de": ["einem Hafen", "einem Flughafen", "einer Autobahn", "einem Bahnhof"],
                   "tr": ["liman", "havalimanı", "otoyol", "tren istasyonu"],
                   "tn_latin": ["port", "aéroport", "autoroute", "gare"],
             "tn_arabe": ['ميناء', 'مطار', 'أوتوروت', 'محطة ترينو']},
    "activite": {"fr": "Quelle sera l'activité de votre projet ? Écrivez-la en quelques mots : je vérifie l'organisme "
                       "compétent et ce dont la zone doit disposer.",
                 "en": "What will your project's activity be? Write it in a few words: I will check the competent "
                       "agency and what the zone must offer.",
                 "ar": "ما هو نشاط مشروعك؟ اكتبه في بضع كلمات: سأتحقق من الهيكل المختص وما يجب أن توفره المنطقة.",
                 "de": "Welche Tätigkeit hat Ihr Projekt? Beschreiben Sie sie in wenigen Worten: Ich prüfe die "
                       "zuständige Behörde und was das Gebiet bieten muss.",
                 "tr": "Projenizin faaliyeti ne olacak? Birkaç kelimeyle yazın: yetkili kurumu ve bölgenin "
                       "sunması gerekenleri kontrol edeyim.",
                 "tn_latin": "Chnoua l'activité mta3 l projet mte3ek? Ekteb-ha fi kelmtin: nchouf l'organisme "
                             "l'compétent w chnoua lazem tkoun fil zone.",
             "tn_arabe": 'شنوّة النشاط متاع المشروع متاعك؟ اكتبو في كلمتين: نشوف الهيكل المختص وشنوّة لازم يكون في المنطقة.'},
    "peu_importe": {"fr": "Peu importe", "en": "No preference", "ar": "لا يهم", "de": "Egal", "tr": "Fark etmez",
                    "tn_latin": "Mouch mouhem",
             "tn_arabe": 'موش مهم'},
    "passer": {"fr": "Passer cette étape", "en": "Skip this step", "ar": "تخطّي هذه المرحلة", "de": "Schritt überspringen",
               "tr": "Bu adımı geç", "tn_latin": "Fout hal étape",
             "tn_arabe": 'فوت هالمرحلة'},
    "suites": {"fr": "Pour continuer :", "en": "Next steps:", "ar": "للمواصلة:", "de": "Nächste Schritte:",
               "tr": "Devam etmek için:", "tn_latin": "Bech tkammel:",
             "tn_arabe": 'باش تكمّل:'},
    "fiche": {"fr": "Voir la fiche de la zone {z}", "en": "See the details of the {z} zone", "ar": "عرض بطاقة منطقة {z}",
              "de": "Steckbrief des Gebiets {z} ansehen", "tr": "{z} bölgesinin bilgilerini gör",
              "tn_latin": "Warrini la fiche mta3 zone {z}",
             "tn_arabe": 'ورّيني فيشة منطقة {z}'},
    "etude": {"fr": "Faire l'étude de mon projet", "en": "Do the study of my project", "ar": "إعداد دراسة مشروعي",
              "de": "Die Studie meines Projekts erstellen", "tr": "Projemin etüdünü yap",
              "tn_latin": "N7eb na3mel l'étude mta3 projet mte3i",
             "tn_arabe": 'نحب نعمل الدراسة متاع مشروعي'},
}


def joli_nom(nom):
    """« KAIROUAN II », « sejnane » -> « Kairouan II », « Sejnane » : majuscule initiale, chiffres romains gardés."""
    return re.sub(r"\b[IVXivx]+\b", lambda m: m.group().upper(), (nom or "").title())


def cle_langue(langue, ecriture=None):
    if langue == "tn":
        return "tn_latin" if ecriture == "latin" else "tn_arabe"
    return langue if langue in LANGUES else "fr"


def _norm(t):
    t = unicodedata.normalize("NFKC", (t or "")).strip().lower()
    return re.sub(r"\s+", " ", t.replace(" ", " ").replace(" ", " "))


def _index():
    """libellé normalisé -> (étape, valeur), toutes langues : un clic est reconnu quelle que soit la langue."""
    ix = {}
    for lg in LANGUES:
        for (mn, mx), lib in zip(SURFACES, T["surfaces"][lg]):
            ix[_norm(lib)] = ("surface", (mn, mx))
        for (mn, mx), lib in zip(BUDGETS, T["budgets"][lg]):
            ix[_norm(lib)] = ("budget", (mn, mx))
        for p, lib in zip(PROXIMITES, T["proximites"][lg]):
            ix[_norm(lib)] = ("proximite", p)
        ix[_norm(T["toutes_zones"][lg])] = ("zone", "passe")
        ix[_norm(T["etude"][lg])] = ("etude", True)
    return ix


INDEX = _index()
# une surface ou un montant écrits (nombre et unité) : un critère de recherche, jamais une activité de projet
CRITERE = re.compile(r"\d[\d\s.,]*\s*(?:m²|m2|م²|م2|متر|ha\b|hectares?|dt\b|tnd|dinars?|دينار|mdt|millions?)", re.I)
PASSER = {_norm(T[k][lg]) for k in ("peu_importe", "passer") for lg in LANGUES}
QUESTIONS = {etape: {_norm(T[etape][lg])[:40] for lg in LANGUES} for etape in ("zone", "surface", "budget", "proximite",
                                                                           "activite")}


def _etape_demandee(texte_dalila):
    """L'étape dont Dalila a posé la question dans ce message (le harnais l'a écrite : texte connu)."""
    n = _norm(texte_dalila)
    for etape, debuts in QUESTIONS.items():
        if any(d and d in n for d in debuts):
            return etape
    return None


def zone_de_la_fiche(texte):
    """« Voir la fiche de la zone Sbikha 2 » (dans toute langue) -> « Sbikha 2 » ; sinon None."""
    n = _norm(texte)
    for lg in LANGUES:
        avant, _, apres = _norm(T["fiche"][lg]).partition("{z}")
        if n.startswith(avant) and n.endswith(apres) and len(n) > len(avant) + len(apres):
            return texte.strip()[len(avant):len(texte.strip()) - len(apres) or None].strip()
    return None


def lignes_du_harnais(texte):
    """Le message de Dalila sans ce que le harnais y a ajouté pour l'interface (questions du parcours, boutons) : le
    modèle relit la conversation sans ces lignes, qu'il recopiait sinon comme sa propre réponse."""
    garde = []
    for l in (texte or "").splitlines():
        n = _norm(l)
        if l.startswith("[[CHOIX:") or l.startswith("[[DEMANDE") or any(n.startswith(d) for ds in QUESTIONS.values()
                                                                       for d in ds if d) \
                or n in {_norm(T["suites"][lg]) for lg in LANGUES}:
            continue
        garde.append(l)
    return "\n".join(garde).strip()


def etat(echanges, lieux_de=None):
    """echanges : [(role, texte)] de la conversation, message courant compris (dernier). lieux_de(texte) -> [(type, nom)]
    (résolveur de lieux), ou [(type, nom, ressemblance)]. -> {"lieu", "zone", "surface", "budget", "proximite", "activite", "etude"} : valeur choisie,
    « passe », ou absent. Un nouveau gouvernorat ou une nouvelle région nommés recommencent le parcours."""
    e, question = {}, None
    for role, texte in echanges:
        if role != "user":
            question = _etape_demandee(texte) or question
            continue
        n = _norm(texte)
        lieux = lieux_de(texte) if lieux_de and len(n) <= 100 else []
        # avec une surface ou un montant, seul un nom de lieu exact change de lieu : vu le 2026-11-29, « akther men
        # 5000 m2 » (plus de 5000 m²) lu comme la zone MAKTHER (ressemblance 0,92)
        lieux = [l[:2] for l in lieux if len(l) < 3 or l[2] >= 1.0 or not CRITERE.search(n)]
        # un lieu autre que celui du parcours en cours (nouveau gouvernorat ou région, autre zone)
        autre_lieu = any(nom != e.get("lieu") if t in ("gouvernorat", "region") else nom != e.get("zone")
                         for t, nom in lieux)
        if n in INDEX:
            etape, valeur = INDEX[n]
            e[etape] = valeur
        elif zone_de_la_fiche(texte):
            e["fiche"] = zone_de_la_fiche(texte)
        elif n in PASSER and question:
            e[question] = "passe"
        elif question == "zone" and any(t == "zone" for t, _ in lieux):   # « Om Laatham Sidi Bouzid » : une zone,
            e["zone"] = next(nom for t, nom in lieux if t == "zone")      # pas un nouveau gouvernorat
        elif question == "activite" and not autre_lieu and not CRITERE.search(n):
            # vu le 2026-11-29 : « Je cherche un lot de plus de 5000 m² à Bizerte » et « Finalement je veux plus de
            # 5000 m² », écrits après la question de l'activité, pris pour l'activité (guide de projet sur Sfax)
            e["activite"] = texte.strip()[:200]
        elif lieux and any(t in ("gouvernorat", "region") for t, _ in lieux):
            e = {"lieu": next(nom for t, nom in lieux if t in ("gouvernorat", "region"))}   # nouveau parcours
        elif lieux and any(t == "zone" for t, _ in lieux):
            e["zone"] = next(nom for t, nom in lieux if t == "zone")
        question = None
    return e


def est_un_clic(texte):
    """Le message est un libellé de bouton du parcours (ou « peu importe ») : il ne dit rien de la langue du visiteur."""
    n = _norm(texte)
    return n in INDEX or n in PASSER


def criteres(e):
    """Ce que les boutons cliqués imposent à chercher_lots (prioritaire sur ce que le modèle a écrit)."""
    a = {}
    if e.get("zone") and e["zone"] != "passe":
        a["lieu"] = e["zone"]
    elif e.get("lieu"):
        a["lieu"] = e["lieu"]
    if isinstance(e.get("surface"), tuple):
        mn, mx = e["surface"]
        a.update({k: v for k, v in (("surface_min_m2", mn), ("surface_max_m2", mx)) if v is not None})
    if isinstance(e.get("budget"), tuple) and e["budget"][1] is not None:
        a["budget_max_dt"] = e["budget"][1]
    if e.get("proximite") and e["proximite"] != "passe":
        a.update({"proche_de": e["proximite"], "distance_max_km": KM_PROCHE})
    return a


def reponse_du_parcours(e_avant, e_apres):
    """Vrai si le message courant a répondu à une étape du parcours (clic ou « peu importe »). « Passer » à l'activité
    compte aussi (vu : « Fout hal étape » parti au modèle, qui a répondu en français sur la démarche) ; une activité
    écrite, elle, va au guide de projet."""
    passe_activite = e_apres.get("activite") == "passe" and e_avant.get("activite") != "passe"
    return (passe_activite or any(e_apres.get(k) != e_avant.get(k) for k in ("zone", "surface", "budget", "proximite"))) \
        and e_apres.get("lieu") == e_avant.get("lieu")


def _boutons(libelles):
    return [f"[[CHOIX:{l}]]" for l in libelles]


def _se_recoupe(mn, mx, bas, haut):
    return (mx is None or bas is None or bas <= mx) and (mn is None or haut is None or haut >= mn)


def prochaine(res, e, langue=None, ecriture=None):
    """Lignes à ajouter sous les lots trouvés : la question suivante du parcours et ses boutons, ou les suites."""
    lg = cle_langue(langue, ecriture)
    if not isinstance(res, dict) or not res.get("nombre_total"):
        return []
    zones = res.get("zones_trouvees") or []
    et = res.get("etendue") or {}
    if "zone" not in e and len(zones) >= 2:
        return [T["zone"][lg], *_boutons([joli_nom(z["zone"]) for z in zones[:6]] + [T["toutes_zones"][lg]])]
    if "surface" not in e and res["nombre_total"] > 3:
        ok = [lib for (mn, mx), lib in zip(SURFACES, T["surfaces"][lg])
              if _se_recoupe(mn, mx, et.get("surface_min_m2"), et.get("surface_max_m2"))]
        if len(ok) >= 2:
            return [T["surface"][lg], *_boutons(ok + [T["peu_importe"][lg]])]
    if "budget" not in e and res["nombre_total"] > 3:
        ok = [lib for (mn, mx), lib in zip(BUDGETS, T["budgets"][lg])
              if _se_recoupe(mn, mx, et.get("prix_total_min_dt"), et.get("prix_total_max_dt"))]
        if len(ok) >= 2:
            return [T["budget"][lg], *_boutons(ok + [T["peu_importe"][lg]])]
    if "proximite" not in e and len(zones) >= 2:
        return [T["proximite"][lg], *_boutons(T["proximites"][lg] + [T["peu_importe"][lg]])]
    if "activite" not in e:
        return [T["activite"][lg], *_boutons([T["passer"][lg]])]
    return suites(lg, zones[0]["zone"] if zones else None)


def suites(lg, zone=None):
    """Fin du parcours : la fiche de la zone, l'étude de projet, la demande d'acquisition (bouton de l'interface)."""
    lignes = [T["suites"][lg]]
    if zone and zone != "passe":
        lignes.append(f"[[CHOIX:{T['fiche'][lg].format(z=joli_nom(zone))}]]")
    return lignes + [f"[[CHOIX:{T['etude'][lg]}]]", "[[DEMANDE]]"]
