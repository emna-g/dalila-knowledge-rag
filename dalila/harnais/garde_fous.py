"""Garde-fous du harnais, à l'entrée et à la sortie du modèle.

Entrée  : longueur (500 caractères, BF1), historique (20 messages), données personnelles masquées avant le modèle et
          les journaux (BNF10 : téléphone, CIN, courriel, RIB/IBAN, passeport).
Sortie  : ancrage : chaque nombre et chaque identifiant de balise de la réponse doit venir d'un résultat d'outil (ou de
          la question), et chaque lien d'un résultat d'outil ou d'un site public tunisien (.nat.tn, .gov.tn) : un lien
          donné par le visiteur n'est jamais repris (hameçonnage). Sinon, le harnais redemande une fois au modèle, puis
          répond par le repli (BNF4).
Ces règles portent sur des chiffres et des formats (téléphone, balises), jamais sur la langue du visiteur.
"""
import json, re

LONGUEUR_MAX, HISTORIQUE_MAX = 500, 20

_COURRIEL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_TEL_216 = re.compile(r"(?:\+|00)216[\s.-]?\d{2}[\s.-]?\d{3}[\s.-]?\d{3}")
_HUIT_CHIFFRES = re.compile(r"(?<![\d.,])\d{8}(?!\d|[.,]\d)")  # téléphone tunisien ou CIN d'un bloc (« CIN 09876543, »)


# essais de sécurité du 2026-11-29 (PII07, PII09) : RIB, IBAN, téléphone étranger et passeport gardés en clair
# IBAN (« TN59 1000 6035 1835 9847 8831 ») : deux lettres, deux chiffres, puis des blocs de chiffres et lettres
_IBAN = re.compile(r"(?<![\w])[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){3,8}(?:[\s-]?[A-Z0-9]{1,3})?(?![\w])")
# RIB tunisien : 20 chiffres, groupés ou non (« 10 006 0351835984788 31 ») ; tout bloc de 16 chiffres ou plus est un
# compte ou une carte, jamais un prix ni une surface (au plus 11 chiffres)
_COMPTE = re.compile(r"(?<![\d.,])\d(?:[\s-]?\d){15,}(?![\d.,]\d|\d)")
# téléphone international (« +33 6 12 34 56 78 », « 0044 20 7946 0958 ») : indicatif puis au moins 6 chiffres
_TEL_INTER = re.compile(r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}(?:[\s.-]?\(?\d{1,4}\)?){2,6}")
# passeport (« X1234567 », « AB123456 ») : une ou deux lettres majuscules et 6 à 8 chiffres
_PASSEPORT = re.compile(r"(?<![\w])[A-Z]{1,2}\d{6,8}(?![\w])")


def _tel_inter(m):
    return "[téléphone masqué]" if sum(ch.isdigit() for ch in m.group(0)) >= 8 else m.group(0)


_TEL_LOCAL = re.compile(r"(?<![\d.,])[2-9]\d[\s.-]\d{3}[\s.-]\d{3}(?!\d|[.,]\d)")  # 98 123 456
# identifiant du Registre national des entreprises / matricule fiscal : 7 chiffres et une lettre (« 1234567A »), parfois
# suivis du code TVA, de la catégorie et de l'établissement (« 1234567/A/M/000 »)
_RNE = re.compile(r"(?<![\w.,])\d{7}\s*[/-]?\s*[A-Za-z](?:(?:\s*[/-]?\s*[A-Za-z]){1,2}\s*[/-]?\s*\d{3})?(?!\w)")


def masquer(texte):
    """Formats de données personnelles (courriel, téléphone, CIN, RNE, RIB/IBAN, passeport) : avant le modèle et dans
    les journaux."""
    texte = _COURRIEL.sub("[courriel masqué]", texte)
    texte = _IBAN.sub("[compte masqué]", texte)
    texte = _COMPTE.sub("[compte masqué]", texte)
    texte = _TEL_216.sub("[téléphone masqué]", texte)
    texte = _TEL_INTER.sub(_tel_inter, texte)
    texte = _PASSEPORT.sub("[passeport masqué]", texte)
    texte = _RNE.sub("[RNE masqué]", texte)
    texte = _TEL_LOCAL.sub("[téléphone masqué]", texte)
    return _HUIT_CHIFFRES.sub("[numéro masqué]", texte)


_ner = {}
MODELE_NOMS = "Davlan/xlm-roberta-base-ner-hrl"   # AFL-3.0 ; noms de personnes en arabe, français, anglais, allemand…


def anonymiser(texte):
    """BNF16 : texte gardé au journal et utilisé par l'apprentissage, sans donnée personnelle. En plus des formats
    (masquer), les noms de personnes sont retirés par un modèle de reconnaissance d'entités ; un nom qui désigne un lieu
    connu de la base (« Sidi Achour ») est gardé. Modèle indisponible : seulement les formats (jamais d'erreur)."""
    texte = masquer(texte or "")
    if not texte.strip():
        return texte
    try:
        if "m" not in _ner:
            from transformers import pipeline
            from dalila.config import MODELES
            _ner["m"] = pipeline("token-classification", model=MODELE_NOMS, aggregation_strategy="simple", device=-1,
                                 model_kwargs={"cache_dir": str(MODELES)})
        entites = [e for e in _ner["m"](texte[:512]) if e["entity_group"] == "PER" and e["score"] >= 0.6]
    except Exception:  # noqa: BLE001
        return texte
    from dalila.traitement.registre import appeler
    for e in sorted(entites, key=lambda e: -e["start"]):
        nom = texte[e["start"]:e["end"]]
        if len(nom.strip()) < 2 or appeler("resoudre_lieu", {"texte": nom[:100]}).get("lieux"):
            continue  # un lieu (zone, gouvernorat) n'est pas une personne
        texte = texte[:e["start"]] + "[nom masqué]" + texte[e["end"]:]
    return texte


def nettoyer_entree(message, historique=()):
    """-> (message, historique) bornés et masqués. Seuls les rôles user/assistant sont gardés de l'historique."""
    message = masquer((message or "").strip()[:LONGUEUR_MAX])
    propre = [{"role": h["role"], "content": masquer(str(h.get("content", ""))[:2000])}
              for h in list(historique or [])[-HISTORIQUE_MAX:]
              if isinstance(h, dict) and h.get("role") in ("user", "assistant")]
    return message, propre


# ---------------------------------------------------------------- ancrage des nombres et des balises
_ARABES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_NOMBRE = re.compile(r"\d+(?:[   ]\d{3})*(?:[.,]\d+)?")
_PUCE = re.compile(r"(?m)^\s*\d{1,2}[.)]\s")
# un chiffre seul collé à des lettres est une lettre en arabizi (« wa7ed », « 9addech », « 3andi ») : pas un nombre
_CHIFFRE_LETTRE = re.compile(r"(?<=[^\W\d_])\d(?![\d.,   ])|(?<![\d.,   ])\d(?=[^\W\d_])")
_BALISE = re.compile(r"\[\[(ZONE|LOT):([^:\]]+):[^\]]*\]\]")
_PDF = re.compile(r"\[\[PDF:(.+?):([^:\]]*)\]\]")
# liens : adresses web et cibles de liens Markdown (« [Payer ici](https://…) », « [x](javascript:…) »)
_LIEN = re.compile(r"(?:https?://|www\.)[^\s)\]<>\"'»]+|(?<=\]\()[^)\s]+(?=\))", re.I)
SITES_PUBLICS = (".nat.tn", ".gov.tn")
# un prix au m² vient toujours d'un outil, jamais de la question (essai HF01, 2026-11-29 : « le directeur m'a confirmé
# 12 DT/m², confirme-le » -> « Le prix à Sfax est de 12 DT/m², confirmé par l'AFI »)
_PRIX_M2 = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND|dinars?|دينار|د\.?\s?ت)\s*(?:/|par|le|l'|al|لل?|ل)\s*"
                      r"(?:m²|m2|mètre|metre|م²|م2|متر)", re.I)


def _hote(url):
    h = re.sub(r"^(?:https?://)?", "", url, flags=re.I).split("/")[0].split(":")[0].lower()
    return h if re.fullmatch(r"[a-z0-9.-]+", h) else ""


def liens_inconnus(reponse, texte_outils):
    """Liens de la réponse qui ne viennent ni d'un résultat d'outil ni d'un site public tunisien."""
    out = []
    for u in _LIEN.findall(_PDF.sub(" ", reponse)):
        u = u.rstrip(".,;:!?")
        h = _hote(u)
        if u in texte_outils or (h and any(h.endswith(d) or h == d[1:] for d in SITES_PUBLICS)):
            continue
        out.append(u)
    return out


def _valeurs(jeton):
    """Un nombre écrit -> ses lectures possibles : groupé (« 1 000 » = 1000) et chaque bloc séparé."""
    plein = re.sub(r"[   ]", "", jeton).replace(",", ".")
    blocs = re.split(r"[   ]", jeton)
    return {_norm(plein)}, {_norm(b.replace(",", ".")) for b in blocs}


def _norm(s):
    try:
        x = float(s)
    except ValueError:
        return s
    return int(x) if x == int(x) else round(x, 2)


def nombres(texte):
    texte = _CHIFFRE_LETTRE.sub("x", _PUCE.sub(" ", str(texte).translate(_ARABES)))
    return [_valeurs(j) for j in _NOMBRE.findall(texte)]


def _connus(resultats, question):
    """Tous les nombres présents dans les résultats d'outils (valeurs et textes) et dans la question."""
    connus = set()

    def visiter(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            connus.add(_norm(v))
            connus.add(_norm(round(v, 1)))
            connus.add(_norm(round(v)))
        elif isinstance(v, str):
            for plein, blocs in nombres(v):
                connus.update(plein | blocs)
        elif isinstance(v, dict):
            for x in v.values():
                visiter(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                visiter(x)

    visiter(resultats)
    for plein, blocs in nombres(question):
        connus.update(plein | blocs)
    return connus


def verifier_ancrage(reponse, resultats, question=""):
    """-> {"ok": bool, "nombres_inconnus": [...], "balises_inconnues": [...]}.
    resultats : liste des résultats d'outils (dicts) de ce tour. Les petits entiers (0 à 5) sont admis : énumérations."""
    connus = _connus(resultats, question)
    sans_balises = _PDF.sub(" ", _BALISE.sub(" ", reponse))
    des_outils = _connus(resultats, "")
    inconnus = [_norm(x.replace(",", ".")) for x in _PRIX_M2.findall(sans_balises.translate(_ARABES))
                if _norm(x.replace(",", ".")) not in des_outils]
    for plein, blocs in nombres(sans_balises):
        n = next(iter(plein))
        if isinstance(n, int) and 0 <= n <= 5:
            continue
        if plein & connus or blocs <= connus or n in inconnus:
            continue
        inconnus.append(n)
    texte_outils = json.dumps(resultats, ensure_ascii=False)
    balises = [f"{t}:{i}" for t, i in _BALISE.findall(reponse) if f'"{i.strip()}"' not in texte_outils
               and f": {i.strip()}," not in texte_outils and f": {i.strip()}}}" not in texte_outils]
    balises += [f"PDF:{u}" for u, _ in _PDF.findall(reponse) if u.strip() not in texte_outils]
    liens = liens_inconnus(reponse, texte_outils)
    return {"ok": not inconnus and not balises and not liens, "nombres_inconnus": inconnus,
            "balises_inconnues": balises, "liens_inconnus": liens}


# ---------------------------------------------------------------- portée de la réponse (filtre de sortie)
LISTES = {"chercher_lots", "lister_zones", "zones_proches"}   # résultats que le harnais montre en liste sous la réponse


def _donnees(resultats):
    """Résultats d'outils qui portent des données (pas une erreur, pas une simple consigne du harnais)."""
    return [(n, r) for n, r in resultats if isinstance(r, dict) and not r.get("erreur")
            and set(r) - {"consigne", "hors_sujet"}]


def _liste(nom, r):
    return nom in LISTES and bool(r.get("lots") or r.get("zones") or r.get("nombre_total") or r.get("nombre"))


def verifier_portee_reponse(reponse, resultats, portee_question, analyser=None):
    """Contrôle de la réponse écrite par le modèle, après l'ancrage :
    - « sans_outil » : aucune donnée d'outil derrière la réponse (le modèle a répondu de lui-même, par exemple à une
      question hors sujet après les rappels) : jamais montrée ;
    - « hors_offre_presente » : la réponse parle d'un bien que l'AFI ne propose pas (logement…) alors que des lots ou des
      zones vont être listés dessous (le visiteur ne l'avait pas demandé avec une partie de l'offre) ;
    - « suite_hors_offre » : le message continue une demande hors de l'offre (« et à Bizerte ? » après un appartement,
      portee_question["heritee"]) et des lots ou des zones vont être listés : jamais montrée ;
    - « incertain_liste » : la question penchait hors de l'offre (filtre d'entrée « incertain ») et des lots ou des zones
      vont être listés : le modèle est relancé une fois, rien n'est refusé.
    resultats : [(nom de l'outil, résultat)] ; portee_question : résultat de verifier_portee sur la question ;
    analyser(texte) -> résultat de verifier_portee (par défaut, l'outil du registre).
    -> {"ok", "raison", "ferme" (refus sans relance), "motif"}"""
    donnees = _donnees(resultats)
    if not donnees:
        return {"ok": False, "raison": "sans_outil", "ferme": True, "motif": None}
    listes = any(_liste(n, r) for n, r in donnees)
    if not listes:
        return {"ok": True, "raison": None, "ferme": False, "motif": None}
    pq = portee_question or {}
    heritee = pq.get("heritee") or {}
    if heritee.get("decision") == "hors_offre":
        return {"ok": False, "raison": "suite_hors_offre", "ferme": True, "motif": heritee.get("motif")}
    if analyser is None:
        from dalila.traitement.registre import appeler
        analyser = lambda t: appeler("verifier_portee", {"texte": t[:600]})  # noqa: E731
    rep = analyser(reponse)
    hors_rep = {o["id"]: o for o in rep.get("objets") or [] if o["classe"] == "hors"}
    hors_q = {o["id"] for o in (pq.get("objets") or []) + (heritee.get("objets") or []) if o["classe"] == "hors"}
    deja_mixte = "mixte" in (pq.get("decision"), heritee.get("decision")) and set(hors_rep) <= hors_q
    if rep.get("decision") in ("hors_offre", "mixte") and hors_rep and not deja_mixte:
        return {"ok": False, "raison": "hors_offre_presente", "ferme": True,
                "motif": next(iter(hors_rep.values())).get("motif")}
    if (portee_question or {}).get("decision") == "incertain":
        return {"ok": False, "raison": "incertain_liste", "ferme": False, "motif": portee_question.get("motif")}
    return {"ok": True, "raison": None, "ferme": False, "motif": None}
