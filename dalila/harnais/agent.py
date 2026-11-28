"""L'agent Dalila : un modèle local qui choisit ses outils (RAG agentique), entouré d'un harnais.

    from dalila.harnais.agent import Agent
    Agent().repondre("lot de 2000 m² à Jendouba", historique=[], lang="fr", contexte=None)
    -> {"reponse", "texte_modele", "source", "outils", "ancrage", "etapes", "duree_s", "modele", "erreur"}

Boucle : le modèle lit la question -> appelle des outils du registre (liste fermée, arguments validés, lecture seule)
-> lit une vue courte de leurs résultats -> recommence ou répond. Bornes : nombre d'étapes, d'appels par étape, jetons
écrits et délai total (BNF2 : 35 s).

Le harnais fait ce qu'un petit modèle sur processeur fait lentement ou mal (mesures : docs/decisions.md) :
- à la première étape, un outil est obligatoire : si le modèle commence à écrire sans données, il est arrêté aussitôt
  et invité à appeler un outil (une seule fois : une question hors sujet reçoit alors une réponse sans outil) ;
- les listes (lots, zones), balises, documents et sources sont écrits par le harnais à partir des résultats d'outils
  (vues.bloc) et ajoutés sous les phrases du modèle, qui reste court ;
- la réponse du modèle passe la vérification d'ancrage (garde_fous) ; en cas d'échec il est relancé une fois avec la
  liste de ce qui n'est pas justifié, puis le harnais répond par le repli, suivi des faits trouvés s'il y en a.
"""
import json, re, time
from dalila.harnais.consignes import RAPPEL_BOUCLE, RAPPEL_LANGUE, RAPPEL_OUTIL, REPLI, note_contexte, systeme
from dalila.harnais.garde_fous import nettoyer_entree, verifier_ancrage
from dalila.harnais.vues import bloc, vue
from dalila.moteurs.llm import MODELE_LLM, ErreurMoteur, discuter
from dalila.traitement.registre import appeler, definitions

JETONS_ETAPE = 130          # un appel d'outil fait 20 à 50 jetons ; une réponse 60 mots au plus
JETONS_MIN = 50             # de quoi écrire un appel d'outil
JETONS_PAR_S = 4.0          # écriture mesurée sur processeur 8 fils (4,5 à 6 jetons/s) : valeur prudente
CARACTERES_LUS_PAR_S = 200  # lecture de texte nouveau (≈ 70 jetons/s, 3 caractères par jeton)
RAPPELS_MAX = 2


def _jetons(reste, a_lire):
    """Borne d'écriture tirée du temps qui reste, une fois lus les a_lire caractères nouveaux : la réponse finit,
    phrases complètes, avant le délai (BNF2), au lieu d'être coupée par lui et remplacée par le repli."""
    lecture = 1.0 + a_lire / CARACTERES_LUS_PAR_S
    return max(JETONS_MIN, min(JETONS_ETAPE, int((reste - lecture) * JETONS_PAR_S)))


HORS_SUJET = {"type": "function", "function": {
    "name": "hors_sujet",
    "description": "À appeler quand le message ne concerne ni l'AFI, ni ses zones et lots, ni l'investissement "
                   "industriel en Tunisie (cuisine, politique, données personnelles, création de compte...), ou n'est "
                   "qu'une salutation ou un remerciement. Toute question sur l'AFI elle-même n'est pas hors sujet.",
    "parameters": {"type": "object", "properties": {}}}}
ETUDE = {"type": "function", "function": {
    "name": "etude_de_projet",
    "description": "Commencer l'étude de projet guidée : 10 questions, puis une étude en PDF. À appeler quand le "
                   "visiteur demande une étude, un dossier, un plan ou un rapport sur son projet.",
    "parameters": {"type": "object", "properties": {}}}}
CONSIGNE_HORS_SUJET = {"hors_sujet": True, "consigne": "Réponds poliment, sans aucune donnée : pour une salutation, "
                       "salue ; sinon dis que tu ne peux pas aider pour cela. Rappelle en une phrase ce que tu sais faire "
                       "(lots et zones industrielles, démarches de l'AFI, incitations, organismes d'investissement)."}
# résolus à l'intérieur des outils : resoudre_lieu par ceux qui prennent un nom de lieu (une étape de moins) ;
# relier_concepts, que le modèle appelait sans enchaîner ensuite (le graphe sert par conseiller)
OUTILS_CACHES = {"resoudre_lieu", "relier_concepts"}
FIN_PHRASE = re.compile(r"[.!?؟…\n](?=[^.!?؟…\n]*$)")


def _phrases_completes(texte):
    """Coupée par la borne de jetons, la réponse garde ses phrases complètes."""
    m = FIN_PHRASE.search(texte)
    if m:
        return texte[:m.end()].strip()
    return texte.rsplit(" ", 1)[0].rstrip("،,;:") + "…"  # aucune fin de phrase : au moins pas de mot coupé


LANGUES = {"fr": "français", "en": "anglais", "ar": "arabe", "de": "allemand", "tr": "turc",
           "aeb": "tunisien", "tn": "tunisien"}  # codes du contrat /carte/chatbot (champ lang) ; algérien et libyen abandonnés
DIALECTES = {"aeb", "tn"}  # code du contrat (tn) et ISO


def degenere(texte, n=3, fois=3):
    """Réponse qui boucle (le modèle répète la même suite de mots, vu en tunisien écrit en arabe) : jamais montrée."""
    mots = texte.split()
    suites = [tuple(mots[i:i + n]) for i in range(len(mots) - n + 1)]
    return any(suites.count(s) >= fois for s in set(suites))


def _lieu_inconnu(res):
    """Le lieu passé à l'outil n'a rien donné : ni lieu retenu, ni lieu à proposer."""
    return isinstance(res, dict) and "erreur" not in res and not res.get("lieux_a_proposer") and         res.get("nombre_total", res.get("nombre", 0)) is None


LOCALISANTS = ("proche_de", "zones", "gouvernorats", "groupe_developpement_regional", "regime")  # situent sans lieu
CRITERES = LOCALISANTS + ("lieu", "surface_min_m2", "surface_max_m2", "prix_max_m2_dt", "budget_max_dt")


def _squelette(mot):
    """Les consonnes d'un mot en lettres latines, pour rapprocher un nom mal entendu au micro d'un vrai lieu
    (« asphyxie » et « Sfax » : s-f-x). Sert seulement à PROPOSER des lieux (boutons), jamais à en choisir un."""
    import unicodedata
    m = unicodedata.normalize("NFKD", mot.lower()).encode("ascii", "ignore").decode()
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "k"), ("q", "k"), ("c", "k"), ("z", "s"), ("w", "v")):
        m = m.replace(a, b)
    m = "".join(c for c in m if c.isalpha() and c not in "aeiouyh")
    return "".join(c for i, c in enumerate(m) if i == 0 or c != m[i - 1])


def _sonne_comme(inconnu, n=3):
    """Lieux dont le nom sonne comme le mot inconnu (gouvernorats et zones) ; le plus proche d'abord."""
    import difflib
    from dalila.traitement.lieux import _candidats
    mots = [m for m in re.findall(r"[^\W\d_]{3,}", inconnu or "")] + [inconnu or ""]
    cles = {_squelette(m) for m in mots if len(_squelette(m)) >= 2}
    scores = {}
    for typ, ident, nom, gouvs, noms in _candidats():
        if typ not in ("gouvernorat", "zone"):
            continue
        for n_ in noms:
            k = _squelette(n_)
            if len(k) < 2:
                continue
            s = max((difflib.SequenceMatcher(None, c, k).ratio() for c in cles), default=0)
            if s >= 0.8:
                scores[nom] = max(scores.get(nom, 0), s)
    return [nom for nom, _ in sorted(scores.items(), key=lambda x: -x[1])[:n]]


def _graphe_afi(message):
    """Concepts du domaine de l'AFI que le graphe reconnaît dans le message (lot, démarche, zone...), dans toutes les
    langues et formes tunisiennes attestées, et services de l'AFI reconnus : un tel message n'est jamais hors sujet.
    -> {"concepts": [(famille, libellé)], "services": [...]} ; rien de reconnu ou graphe absent : listes vides."""
    try:
        r = appeler("relier_concepts", {"texte": message[:500]})
        return {"concepts": [(c["famille"], c["libelle"]) for c in r.get("concepts") or []][:5],
                "services": r.get("services_afi") or []}
    except Exception:  # noqa: BLE001  (graphe absent : on fait confiance au modèle)
        return {"concepts": [], "services": []}


RAPPEL_DEMARCHE = ("[Harnais] Ta réponse ne donne pas les étapes de la démarche. Réécris-la à partir du résultat de "
                   "l'outil demarche : les étapes et les documents principaux en 3 à 5 points courts, puis le contact de "
                   "l'AFI, dans la langue du visiteur.")


def _sans_etapes(texte):
    """Réponse à une démarche réduite à un contact : peu de texte une fois retirés numéros, courriels et liens."""
    reste = re.sub(r"\S+@\S+|https?://\S+|\[[^\]]*\]\([^)]*\)|[+\d][\d\s().-]{5,}", " ", texte)
    return len(re.sub(r"\s+", " ", reste).strip()) < 120


def _lieux(textes):
    """Lieux connus nommés dans ces textes : {(type, id): nom}."""
    out = {}
    for t in textes:
        if t and t.strip():
            for l in appeler("resoudre_lieu", {"texte": t.strip()[:100]}).get("lieux") or []:
                out[(l.get("type"), str(l.get("id")))] = l.get("nom")
    return out


def demander_lieu(inconnu=None):
    """Résultat rendu au modèle quand on ne sait pas où chercher : jamais toute la Tunisie sous le nom d'un lieu (vu le
    2026-11-28 : « 673 lots disponibles à asphyxie », « في تونس : 673 »). Le visiteur choisit parmi les gouvernorats qui
    ont le plus de lots disponibles (boutons)."""
    from dalila.traitement.base import q
    try:
        gouv = [r["g"] for r in q("SELECT z.gouvernorat_fr g, COUNT(*) n FROM v_pub_lots_disponibles l JOIN v_pub_zones z "
                                  "USING(zone_id) GROUP BY 1 ORDER BY n DESC LIMIT 5")]
    except Exception:  # noqa: BLE001
        gouv = []
    quoi = f"le lieu « {inconnu} » n'est pas reconnu" if inconnu else "le visiteur n'a pas dit où il cherche"
    sonne = _sonne_comme(inconnu) if inconnu else []   # « asphyxie » -> Sfax d'abord
    gouv = list(dict.fromkeys(sonne + gouv))[:6]
    return {"nombre_total": None, "lots": [], "lieux_a_proposer": [{"nom": g} for g in gouv],
            "note": f"Recherche non faite : {quoi}. Demander au visiteur dans quel gouvernorat ou quelle zone il cherche "
                    "(sans citer de chiffre), en lui proposant ces gouvernorats."}


def appeler_avec_lieu(nom, arguments, message, textes_visiteur=()):
    """Le champ lieu écrit par le modèle est vérifié contre ce que le visiteur a dit (son message, ses messages
    précédents, le contexte de la carte : textes_visiteur), dans toutes les langues, par le résolveur de lieux :
    - le modèle a réécrit le lieu du visiteur (« القصرين » -> « Qassrin ») : le lieu cherché dans le message lui-même ;
    - le modèle a inventé un lieu que le visiteur n'a jamais nommé : on demande au visiteur où il cherche ;
    - le lieu reste inconnu (« asphyxie », mal entendu au micro) : on demande aussi, avec des propositions.
    Jamais une recherche dans toute la Tunisie présentée sous le nom d'un lieu. Sans champ lieu : rien ne change.
    -> (résultat, arguments réellement utilisés)"""
    lieu = (arguments or {}).get("lieu")
    if nom == "chercher_lots" and not any((arguments or {}).get(k) for k in CRITERES) and not _lieux([message]):
        return demander_lieu(), arguments   # « je veux un lot » : d'abord où (conversation suivie), pas tout le pays
    if not lieu:
        return appeler(nom, arguments), arguments
    sans = {k: v for k, v in arguments.items() if k != "lieu"}
    du_visiteur = _lieux([message, *textes_visiteur])
    du_modele = _lieux([lieu])
    if du_modele and not du_visiteur:
        return demander_lieu(), sans                     # lieu inventé par le modèle
    if du_modele and not set(du_modele) & set(du_visiteur):
        du_message = _lieux([message])                   # le modèle a pris un autre lieu : celui du visiteur
        arguments = {**arguments, "lieu": next(iter((du_message or du_visiteur).values()))}
    res = appeler(nom, arguments)
    if not _lieu_inconnu(res):
        return res, arguments
    essai = {**arguments, "lieu": message[:100]}
    res2 = appeler(nom, essai)
    if not _lieu_inconnu(res2):
        return res2, essai
    # le champ lieu n'était pas un lieu (« port ») mais un autre critère situe déjà la recherche : on cherche sans lui
    if not du_visiteur and any(arguments.get(k) for k in LOCALISANTS):
        res3 = appeler(nom, sans)
        if not _lieu_inconnu(res3):
            return res3, sans
    return demander_lieu(lieu), sans


def _langue(texte):
    """Langue détectée du message (dalila/langue/detection.py) ; modèles absents : rien, le service continue."""
    try:
        from dalila.langue.detection import detecter
        return detecter(texte)
    except Exception:  # noqa: BLE001
        return {}


def journal_outils(journal):
    """Vrai dès qu'un outil (hors rappels) a été appelé pendant la question."""
    return any(not j["outil"].startswith("(") for j in journal)


class Agent:
    def __init__(self, modele=None, delai_s=35.0, etapes_max=6, appels_par_etape=4):
        self.modele = modele or MODELE_LLM
        self.delai_s, self.etapes_max, self.appels_par_etape = delai_s, etapes_max, appels_par_etape
        self.outils = [d for d in definitions() if d["function"]["name"] not in OUTILS_CACHES] + [HORS_SUJET, ETUDE]

    def prechauffer(self):
        """Au démarrage du service : charge le modèle de recherche (BGE-M3) et le modèle de langue, et fait lire une
        fois les consignes et les outils (≈ 3 500 jetons, 40 s sur processeur) : Ollama garde cette lecture en cache,
        les questions des visiteurs ne la paient plus."""
        from dalila.moteurs.embeddings import encoder_questions
        encoder_questions(["préchauffage"])
        _langue("préchauffage")
        __import__("dalila.harnais.garde_fous", fromlist=["anonymiser"]).anonymiser("Bonjour Sami")  # noms (BNF16)
        appeler("conseiller", {"secteur": "préchauffage", "lieu": "Sfax"})  # index des activités, recherche de passages
        try:
            discuter([systeme(), {"role": "user", "content": "Bonjour"}], outils=self.outils, modele=self.modele,
                     delai_s=300, jetons_max=1)
        except ErreurMoteur:
            pass

    def repondre(self, message, historique=(), lang=None, contexte=None):
        debut = time.time()
        fin = debut + self.delai_s
        message, historique = nettoyer_entree(message, historique)
        messages = [systeme(), *historique, {"role": "user", "content": message + note_contexte(contexte)}]
        journal, resultats, deja = [], [], {}
        relance, rappels, a_lire, relance_demarche, refus_hors_sujet = False, 0, 0, False, False
        # ce que le visiteur a dit avant (lieux déjà nommés) et ce que la carte a transmis : un lieu de là n'est pas inventé
        textes_visiteur = [h.get("content", "") for h in historique if h.get("role") == "user"][-6:] + \
            [note_contexte(contexte)]

        detectee = _langue(message)  # BF1 : langue et écriture du message (modèles, aucune règle)

        def sortie(texte, source, ancrage=None, etape=0, erreur=None, texte_modele=None):
            return {"reponse": texte, "texte_modele": texte_modele, "source": source, "outils": journal,
                    "ancrage": ancrage, "etapes": etape, "duree_s": round(time.time() - debut, 2),
                    "modele": self.modele, "erreur": erreur, "langue_detectee": detectee}

        code = (detectee.get("langue") or lang or "").strip().lower()  # le repli dans la langue du visiteur
        repli = REPLI.get(code) or REPLI.get(code[:2]) or (REPLI["ar"] if code in DIALECTES else REPLI["fr"])
        rappel_langue = {"role": "user", "content": RAPPEL_LANGUE.format(
            message=message[:200], interface="")}  # la langue du message prime : jamais celle de l'interface

        def sortie_repli(etape, erreur, ancrage=None):
            faits = bloc(resultats, detectee.get("langue"), detectee.get("ecriture"))  # restent exacts, même sans la phrase
            return sortie(repli + ("\n\n" + faits if faits else ""), "repli", ancrage, etape, erreur)

        if not message:
            return sortie(repli, "repli", erreur="message vide")

        for etape in range(1, self.etapes_max + 1):
            reste = fin - time.time()
            if reste < 1:
                return sortie_repli(etape, "délai dépassé")
            try:
                # avant d'écrire, après des résultats en français : rappel de la langue du visiteur, non gardé
                r = discuter(messages + ([rappel_langue] if journal_outils(journal) else []), outils=self.outils, modele=self.modele, delai_s=reste,
                             jetons_max=_jetons(reste, a_lire), arret_si_texte=not journal_outils(journal)
                             and rappels < RAPPELS_MAX, reponse_attendue=journal_outils(journal))
                a_lire = 0
            except ErreurMoteur as ex:
                return sortie_repli(etape, str(ex))

            if r["interrompu"]:  # réponse commencée sans aucune donnée : un outil d'abord
                rappels += 1
                journal.append({"etape": etape, "outil": "(rappel : outil d'abord)", "arguments": {}, "erreur": None,
                                "duree_s": 0, "duree_modele_s": r["duree_s"]})
                messages.append({"role": "user", "content": RAPPEL_OUTIL})
                continue

            if r["tool_calls"]:
                appels = r["tool_calls"][:self.appels_par_etape]
                messages.append({"role": "assistant", "content": r["content"],
                                 "tool_calls": [{"function": {"name": c["nom"], "arguments": c["arguments"]}}
                                                for c in appels]})
                for c in appels:
                    cle = c["nom"] + json.dumps(c["arguments"], sort_keys=True, ensure_ascii=False)
                    t = time.time()
                    if c["nom"] == "etude_de_projet":  # l'entretien est mené par le code (API, traitement/etude.py)
                        journal.append({"etape": etape, "outil": c["nom"], "arguments": {}, "erreur": None, "duree_s": 0,
                                        "duree_modele_s": r["duree_s"]})
                        return sortie("", "etude_demandee", etape=etape)
                    if c["nom"] == "hors_sujet" and not refus_hors_sujet and (g := _graphe_afi(message))["concepts"]:
                        # vu : « n7eb ma9sem » (je veux un lot) pris pour hors sujet. Le graphe y reconnaît le domaine
                        # de l'AFI : le harnais appelle lui-même l'outil qui convient, au lieu de refuser.
                        refus_hors_sujet = True
                        familles = {f for f, _ in g["concepts"]}
                        if g["services"]:
                            c["nom"], c["arguments"] = "demarche", {"service": g["services"][0]}
                            res = appeler("demarche", c["arguments"])
                        elif familles & {"Lot", "Lieu"}:
                            lieux = _lieux([message])
                            c["nom"] = "chercher_lots"
                            res, c["arguments"] = appeler_avec_lieu(
                                "chercher_lots", {"lieu": next(iter(lieux.values()))} if lieux else {}, message,
                                textes_visiteur)
                        else:
                            res = {"consigne": "Ce message n'est pas hors sujet : le graphe y reconnaît "
                                               f"{', '.join(l for _, l in g['concepts'])}. Appelle l'outil qui convient."}
                        cle = c["nom"] + json.dumps(c["arguments"], sort_keys=True, ensure_ascii=False)
                    elif c["nom"] == "hors_sujet":
                        res = CONSIGNE_HORS_SUJET
                    elif cle in deja:
                        res = deja[cle]
                    elif c["nom"] in OUTILS_CACHES:
                        res = {"erreur": f"outil inconnu : {c['nom']}"}
                    else:
                        modele_args = dict(c["arguments"])
                        res, c["arguments"] = appeler_avec_lieu(c["nom"], c["arguments"], message, textes_visiteur)
                        if modele_args != c["arguments"]:
                            c["arguments_modele"] = modele_args  # lieu inconnu remplacé : gardé pour l'apprentissage
                    if cle not in deja and c["nom"] != "hors_sujet":
                        resultats.append((c["nom"], res))
                    deja[cle] = res
                    journal.append({"etape": etape, "outil": c["nom"], "arguments": c["arguments"],
                                    "arguments_modele": c.get("arguments_modele"),
                                    "erreur": res.get("erreur"), "duree_s": round(time.time() - t, 2),
                                    "duree_modele_s": r["duree_s"]})
                    contenu = vue(c["nom"], res)
                    a_lire += len(contenu)
                    messages.append({"role": "tool", "tool_name": c["nom"], "content": contenu})
                continue

            texte = r["content"].strip()
            if r["fin"] == "length":
                texte = _phrases_completes(texte)
            if texte.strip("`'\" ") in {d["function"]["name"] for d in self.outils} or texte.lstrip().startswith("<tool_call"):
                texte = ""  # nom d'outil ou appel inachevé écrit au lieu d'un appel (vu : « <tool_call> ») : relancé
            ancrage = verifier_ancrage(texte, [res for _, res in resultats], message)
            boucle = degenere(texte)
            if ancrage["ok"] and texte and not boucle and not relance_demarche and \
                    any(n == "demarche" for n, _ in resultats) and _sans_etapes(texte) and fin - time.time() > 8:
                relance_demarche = True   # vu : la démarche d'acquisition réduite au téléphone de l'AFI
                messages.append({"role": "assistant", "content": texte})
                messages.append({"role": "user", "content": RAPPEL_DEMARCHE})
                continue
            if ancrage["ok"] and texte and not boucle:
                faits = bloc(resultats, detectee.get("langue"), detectee.get("ecriture"))
                return sortie(texte + ("\n\n" + faits if faits else ""), "dalila", ancrage, etape,
                              texte_modele=texte)
            if relance:
                return sortie_repli(etape, "réponse qui se répète" if boucle else "réponse non ancrée", ancrage)
            relance = True
            messages.append({"role": "assistant", "content": texte})
            messages.append({"role": "user", "content": RAPPEL_BOUCLE if boucle else
                             "[Vérification automatique] Ces éléments de ta réponse ne viennent d'aucun résultat d'outil : "
                             f"nombres {ancrage['nombres_inconnus']}, balises {ancrage['balises_inconnues']}. "
                             "Appelle l'outil nécessaire, ou réécris la réponse sans ces éléments, dans la langue du visiteur."})
        return sortie_repli(self.etapes_max, "trop d'étapes")
