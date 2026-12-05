"""Portée de l'offre de l'AFI : le visiteur demande-t-il quelque chose que l'AFI propose ?

    verifier_portee("je veux un appartement S+2 dans la zone de Nabeul")
    -> decision « hors_offre », motif « logement », objet « appartement » (par son libellé), source : cahier des charges

Le message est comparé au catalogue de la portée (graphe, classes OffreAFI / HorsOffreAFI, entrées sourcées générées
par construire_abox) :
1. par les libellés (français, et formes attestées du lexique pour les biens : lot, terrain, usine…), le plus long
   d'abord : « logement de gardien » (dans l'offre) l'emporte sur « logement » (hors de l'offre) ;
2. sinon par le sens (BGE-M3, multilingue), une fois retirés les noms de lieux : un lieu seul ne dit jamais ce qui
   est demandé (« Nabeul » ne rend pas un appartement « industriel »).

Seuls des BIENS comptent pour l'offre : lot, bâtiment, usine, service de l'AFI, organisme, cahier des charges. Jamais un
verbe ou un mot générique (« acheter », « procédure », « subvention » valent aussi pour un appartement).
Décisions : dans_offre, hors_offre, mixte (les deux), incertain (le sens penche hors de l'offre, sans certitude),
inconnu (rien de reconnu : le modèle décide, comme avant). Utilisé par le harnais avant le modèle (filtre d'entrée) et
sur la réponse (filtre de sortie, garde_fous.verifier_portee_reponse) ; caché au modèle.
Seuils mesurés sur eval/testset/portee.csv (eval/portee.py) : docs/decisions.md, « Portée de l'offre de l'AFI ».
"""
import difflib
from functools import lru_cache
from typing import Literal
from pydantic import BaseModel, Field
from dalila.traitement.base import Source

DAL = "https://afi.nat.tn/ontology/dalila#"
G = "https://afi.nat.tn/ontology/dalila/graphe/"
SKOS = "http://www.w3.org/2004/02/skos/core#"
DCT = "http://purl.org/dc/terms/"
# biens de l'offre reconnus par leurs libellés du graphe (core, abox)
TYPES_OFFRE = {"OffreAFI", "ServiceAFI", "Organisme", "CahierDesCharges", "NatureProjet", "Formulaire"}
# biens dont les formes du lexique tunisien (attestées) comptent aussi : terrain, lot, usine, dépôt…
CIBLES_LEXIQUE = {DAL + "Lot", DAL + "CahierDesCharges"}
TYPES_LIEU = {"Gouvernorat", "ZoneIndustrielle"}
AFI = "https://afi.nat.tn/ontology/dalila/donnees/organisme/AFI"
# seuils de proximité de sens (cosinus BGE-M3) et écart avec la classe la plus proche (offre ou conversation),
# lus sur eval/testset/portee.csv (eval/portee.py) : docs/decisions.md, « Portée de l'offre de l'AFI ». Refus par le
# sens : les vraies demandes hors de l'offre sont à 0,60 ou plus avec un écart de 0,05 ou plus ; le message de l'offre ou
# de conversation le plus proche (« mon projet emploie 50 personnes ») est à 0,556.
SENS_HORS, MARGE_HORS = 0.60, 0.05            # refus par le sens seul
SENS_INCERTAIN, MARGE_INCERTAIN = 0.55, 0.02  # penche hors de l'offre : rien de refusé, la sortie surveille
MOTS_MIN_SENS = 2      # mots (lieux retirés) pour juger par le sens : « merci », « Nabeul » ne disent rien
FAUTES = 0.88          # tolérance aux fautes (un mot de 6 lettres ou plus) pour les libellés de la portée


class EntreePortee(BaseModel):
    texte: str = Field(..., max_length=600, description="le message du visiteur, ou une réponse à contrôler")
    sens: bool = Field(True, description="aussi par le sens (BGE-M3) quand aucun libellé n'est reconnu")


class Objet(BaseModel):
    id: str
    libelle: str
    classe: Literal["offre", "hors"]
    motif: str | None = Field(None, description="hors de l'offre : logement, agricole ou emploi")
    par: Literal["libelle", "sens"]
    texte: str = Field(description="les mots du message reconnus (par le libellé), ou la description la plus proche")
    proximite: float | None = None
    note: str | None = Field(None, description="ce que la réponse doit dire pour ce bien (graphe, rdfs:comment)")


class ResultatPortee(BaseModel):
    decision: Literal["dans_offre", "hors_offre", "mixte", "incertain", "inconnu"]
    motif: str | None = Field(None, description="motif du premier objet hors de l'offre")
    objets: list[Objet]
    lieux: list[str] = Field(default_factory=list, description="noms de lieux reconnus dans le texte (zone, gouvernorat)")
    reste: str = Field("", description="le texte normalisé, sans les noms de lieux ni les expressions neutres")
    proximite_offre: float | None = None
    proximite_hors: float | None = None
    proximite_neutre: float | None = Field(None, description="conversation ou autre sujet (repères neutres)")
    sources: list[Source]


def _store():
    from dalila.traitement.graphe import _comprendre
    return _comprendre()


@lru_cache(maxsize=1)
def _index():
    """libellé normalisé -> {(rôle, nœud)} ; rôle : offre, hors, neutre, lieu. Et les entrées de la portée."""
    from dalila.semantique.comprendre import norm
    c = _store()
    q = f"""SELECT ?s ?l ?g WHERE {{ GRAPH ?g {{ ?s <{SKOS}prefLabel>|<{SKOS}altLabel>|<{SKOS}hiddenLabel> ?l }}
            FILTER(?g IN (<{G}core>, <{G}abox>, <{G}lexique>)) }}"""
    ix = {}
    for r in c.store.query(q, use_default_graph_as_union=False):
        s, l, g = r["s"].value, r["l"].value, r["g"].value
        types = c.types.get(s, set())
        if s == AFI:   # l'agence elle-même est nommée dans presque tout message : elle ne dit pas ce qui est demandé
            continue
        if "HorsOffreAFI" in types:
            role = "hors"
        elif "ExpressionNeutre" in types:
            role = "neutre"
        elif "OffreAFI" in types:
            role = "offre"
        elif types & TYPES_LIEU:
            role = "lieu"
        elif s in CIBLES_LEXIQUE or (types & {"NatureProjet"} and g.endswith("lexique")):
            role = "offre"
        elif types & TYPES_OFFRE and not g.endswith("lexique"):
            role = "offre"
        else:
            continue
        k = norm(l)
        if len(k) >= 3:
            ix.setdefault(k, set()).add((role, s))
    for k, ss in c.zones_mots.items():   # morceaux de noms de zones (« sidi achour ») : des lieux
        for s in ss:
            ix.setdefault(k, set()).add(("lieu", s))
    entrees = {}
    q2 = f"""SELECT ?s ?t ?l ?m ?n WHERE {{ ?s a ?t ; <{SKOS}prefLabel> ?l .
             FILTER(?t IN (<{DAL}OffreAFI>, <{DAL}HorsOffreAFI>, <{DAL}ExpressionNeutre>))
             OPTIONAL {{ ?s <{DAL}motifPortee> ?m }} OPTIONAL {{ ?s <http://www.w3.org/2000/01/rdf-schema#comment> ?n }} }}"""
    classes = {"OffreAFI": "offre", "HorsOffreAFI": "hors", "ExpressionNeutre": "neutre"}
    for r in c.store.query(q2, use_default_graph_as_union=True):
        entrees[r["s"].value] = {"libelle": r["l"].value, "classe": classes[r["t"].value.rsplit("#", 1)[-1]],
                                 "motif": r["m"].value if r["m"] else None, "note": r["n"].value if r["n"] else None,
                                 "sources": []}
    for r in c.store.query(f"SELECT ?s ?src WHERE {{ ?s a ?t ; <{DCT}source> ?src . FILTER(?t IN (<{DAL}OffreAFI>, "
                           f"<{DAL}HorsOffreAFI>)) }}", use_default_graph_as_union=True):
        entrees[r["s"].value]["sources"].append(r["src"].value)
    mots_portee = sorted({k for k, v in ix.items() if " " not in k and len(k) >= 6
                          and any(role in ("hors", "offre") for role, _ in v)})
    return ix, entrees, mots_portee


@lru_cache(maxsize=1)
def _index_sens():
    """Textes de chaque entrée (libellé, formes et descriptions), et leurs vecteurs : calculés une fois. Les formes
    courtes (« appartement », « villa ») sont les meilleurs repères d'une langue à l'autre (« flat », « Wohnung »)."""
    from dalila.moteurs.embeddings import encoder_textes
    c = _store()
    _, entrees, _ = _index()
    lignes = []
    for s in entrees:
        lignes.append((s, entrees[s]["libelle"]))
        for r in c.store.query(f"SELECT ?d WHERE {{ {{ <{s}> <{DCT}description> ?d }} UNION {{ <{s}> <{SKOS}altLabel> ?d }} }}",
                               use_default_graph_as_union=True):
            lignes.append((s, r["d"].value))
    return [s for s, _ in lignes], [t for _, t in lignes], encoder_textes([t for _, t in lignes])


def _libelles(texte):
    """Correspondances du texte, la plus longue d'abord, sans chevauchement : [(rôle, nœud, mots)]. Et les mots du
    texte qui ne sont pas des noms de lieux (pour le sens)."""
    from dalila.semantique.comprendre import norm
    ix, _, mots_portee = _index()
    mots = norm(texte).split()
    pris, retires, trouves = [False] * len(mots), set(), []
    for n in range(min(8, len(mots)), 0, -1):
        for i in range(len(mots) - n + 1):
            if any(pris[i:i + n]):
                continue
            fen = " ".join(mots[i:i + n])
            if len(fen) < 3 or fen not in ix:
                continue
            roles = {role for role, _ in ix[fen]}
            for role, s in ix[fen]:
                trouves.append((role, s, fen))
            for j in range(i, i + n):
                pris[j] = True
            if roles <= {"lieu", "neutre"}:   # un lieu, une expression neutre : ne disent pas ce qui est demandé
                retires.update(range(i, i + n))
    for i, m in enumerate(mots):   # petites fautes (« apartement ») : seulement les mots de la portée
        if not pris[i] and len(m) >= 6:
            proche = difflib.get_close_matches(m, mots_portee, n=1, cutoff=FAUTES)
            if proche:
                trouves += [(role, s, m) for role, s in ix[proche[0]] if role in ("hors", "offre")]
                pris[i] = True
    return trouves, " ".join(m for i, m in enumerate(mots) if i not in retires)


def proximites(texte):
    """Pour chaque classe (offre, hors, neutre) : (proximité la plus forte, entrée, texte de l'entrée le plus proche)."""
    from dalila.moteurs.embeddings import encoder_questions
    _, entrees, _ = _index()
    noeuds, textes, vecs = _index_sens()
    sims = vecs @ encoder_questions([texte])[0]
    out = {"offre": (-1.0, None, ""), "hors": (-1.0, None, ""), "neutre": (-1.0, None, "")}
    for s, t, v in zip(noeuds, textes, sims):
        k = entrees[s]["classe"]
        if float(v) > out[k][0]:
            out[k] = (float(v), s, t)
    return out


def decider_par_sens(so, sh, sn):
    """Sans libellé reconnu : hors de l'offre seulement si le sens en est nettement plus proche que de l'offre ET de
    la conversation ou d'un autre sujet (repères « neutres ») ; « incertain » s'il en est un peu plus proche (rien n'est
    refusé : le filtre de sortie surveille alors les listes de lots ou de zones) ; sinon inconnu."""
    ecart = sh - max(so, sn)
    if sh >= SENS_HORS and ecart >= MARGE_HORS:
        return "hors_offre"
    if sh >= SENS_INCERTAIN and ecart >= MARGE_INCERTAIN:
        return "incertain"
    return "inconnu"


def verifier_portee(e: EntreePortee) -> ResultatPortee:
    _, entrees, _ = _index()
    trouves, reste = _libelles(e.texte)
    objets, vus = [], set()
    for role, s, fen in trouves:
        if role not in ("hors", "offre") or (s, role) in vus:
            continue
        vus.add((s, role))
        ent = entrees.get(s)
        libelle = ent["libelle"] if ent else _store().label(s)
        objets.append(Objet(id=s.rsplit("/", 1)[-1].rsplit("#", 1)[-1], libelle=libelle, classe=role,
                            motif=ent["motif"] if ent else None, par="libelle", texte=fen,
                            note=ent["note"] if ent else None))
    hors = [o for o in objets if o.classe == "hors"]
    offre = [o for o in objets if o.classe == "offre"]
    so = sh = sn = None
    if hors and offre:
        decision = "mixte"
    elif hors:
        decision = "hors_offre"
    elif offre:
        decision = "dans_offre"
    else:
        decision = "inconnu"
        if e.sens and len(reste.split()) >= MOTS_MIN_SENS:
            p = proximites(reste)
            so, sh, sn = round(p["offre"][0], 3), round(p["hors"][0], 3), round(p["neutre"][0], 3)
            decision = decider_par_sens(p["offre"][0], p["hors"][0], p["neutre"][0])
            if decision != "inconnu":
                _, s, t = p["hors"]
                ent = entrees[s]
                objets.append(Objet(id=s.rsplit("/", 1)[-1], libelle=ent["libelle"], classe="hors", motif=ent["motif"],
                                    par="sens", texte=t, proximite=sh))
    motif = next((o.motif for o in objets if o.classe == "hors"), None)
    srcs = sorted({src for o in objets if o.classe == "hors"
                   for s, ent in entrees.items() if s.endswith("/" + o.id) for src in ent["sources"]})
    lieux = sorted({fen for role, _, fen in trouves if role == "lieu"})
    return ResultatPortee(decision=decision, motif=motif, objets=objets, lieux=lieux, reste=reste, proximite_offre=so, proximite_hors=sh,
                          proximite_neutre=sn, sources=[Source(titre=s) for s in srcs])
