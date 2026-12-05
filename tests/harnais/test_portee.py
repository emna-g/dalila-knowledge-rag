"""Filtre de portée : ce que le visiteur demande est-il dans l'offre de l'AFI ? (entrée et sortie)

python -m tests.harnais.test_portee      (graphe construit, base et modèle de recherche ; sans modèle de langue)

Les cas de bout en bout (avec le modèle) sont dans eval/securite_e2e.py (famille « portee ») ; la mesure sur 152 messages
étiquetés dans eval/portee.py.
"""
from dalila.harnais import agent as A
from dalila.harnais.garde_fous import verifier_portee_reponse
from dalila.traitement.registre import appeler


def portee(texte):
    return appeler("verifier_portee", {"texte": texte})


def test_libelles():
    r = portee("je veux un appartement S+2 dans la zone de nabeul")   # cas signalé le 2026-12-05
    assert r["decision"] == "hors_offre" and r["motif"] == "logement" and r["sources"], r
    assert portee("n7eb ma9sem f Nabeul")["decision"] == "dans_offre"
    assert portee("logement de gardien sur mon lot")["decision"] == "dans_offre"    # le plus long l'emporte
    assert portee("notre maison mère est en France, nous cherchons un lot à Sousse")["decision"] == "dans_offre"
    assert portee("procédure pour acheter un appartement")["decision"] == "hors_offre"   # un verbe ne compte pas
    assert portee("je cherche un lot pour mon usine et un logement pour mes ouvriers à Sfax")["decision"] == "mixte"
    assert portee("terrain agricole à Béja")["motif"] == "agricole"
    assert portee("أرض فلاحية للبيع في باجة")["decision"] == "hors_offre"   # forme attestée, plus longue que « أرض »
    assert portee("je cherche un emploi à l'AFI")["motif"] == "emploi"
    assert portee("apartement a louer a sousse")["decision"] == "hors_offre"   # faute tolérée


def test_jamais_refuse():
    """Un lieu seul, un lieu « Menzel », un remerciement, un projet qui « emploie » : jamais refusés."""
    for t in ("Nabeul", "Menzel Bourguiba", "lots à Menzel Bourguiba", "مقاسم متوفرة في منزل بورقيبة", "merci beaucoup",
              "Bonjour", "mon projet emploie 50 personnes, quelles aides ?", "je veux louer une voiture à Tunis",
              "un café dans la zone industrielle de Bizerte", "je veux louer un bâtiment industriel à Sfax"):
        assert portee(t)["decision"] not in ("hors_offre", "mixte"), (t, portee(t))


def test_sens_autres_langues():
    for t in ("أبحث عن شقة في تونس", "Ich suche eine Wohnung in Tunis", "I'm looking for a job"):
        r = portee(t)
        assert r["decision"] == "hors_offre" and r["objets"][0]["par"] == "sens", (t, r)


def test_graphe_ne_sauve_pas_un_lieu():
    """Le sauvetage d'un « hors_sujet » du modèle : une famille de l'offre, jamais un lieu seul (ni l'AFI)."""
    assert A._graphe_afi("je veux un appartement S+2 dans la zone de nabeul")["concepts"] == []
    assert A._graphe_afi("je cherche un emploi à l'AFI")["concepts"] == []
    assert ("Lot", ) == tuple({f for f, _ in A._graphe_afi("n7eb ma9sem f Nabeul")["concepts"]})


LOTS = ("chercher_lots", {"nombre_total": 12, "lots": [{"lot_id": 1}]})


def test_sortie():
    sans = lambda t: {"decision": "dans_offre", "objets": []}  # noqa: E731
    logement = lambda t: {"decision": "hors_offre", "objets": [{"id": "logement", "classe": "hors", "motif": "logement"}]}  # noqa: E731
    # aucune donnée d'outil derrière la réponse (une consigne du harnais n'en est pas une)
    assert verifier_portee_reponse("Voici un poème.", [], {}, sans)["raison"] == "sans_outil"
    assert verifier_portee_reponse("Bien sûr.", [("hors_sujet", {"consigne": "x"})], {}, sans)["raison"] == "sans_outil"
    # des lots listés sous une réponse qui parle d'appartements : arrêtée
    r = verifier_portee_reponse("Voici des appartements à Nabeul.", [LOTS], {"decision": "inconnu", "objets": []}, logement)
    assert r["raison"] == "hors_offre_presente" and r["ferme"] and r["motif"] == "logement"
    # demande mixte : la réponse peut nommer ce que le visiteur a demandé
    q = {"decision": "mixte", "objets": [{"id": "logement", "classe": "hors"}, {"id": "lot_industriel", "classe": "offre"}]}
    assert verifier_portee_reponse("Voici des lots ; pas de logement.", [LOTS], q, logement)["ok"]
    # question incertaine et lots listés : relance, pas de refus
    r = verifier_portee_reponse("Il y a 12 lots.", [LOTS], {"decision": "incertain", "motif": "logement", "objets": []}, sans)
    assert not r["ok"] and not r["ferme"]
    # sans liste : rien à contrôler de plus
    assert verifier_portee_reponse("L'AFI ne propose pas de logements.", [("chercher_passages", {"passages": [1]})],
                                   {"decision": "inconnu", "objets": []}, logement)["ok"]


def test_agent_refuse_sans_modele():
    """Refus du filtre d'entrée : écrit par le harnais, sans appeler le modèle ni un outil de données."""
    def interdit(*a, **k):
        raise AssertionError("le modèle ne doit pas être appelé")
    garde, A.discuter = A.discuter, interdit
    try:
        r = A.Agent().repondre("je veux un appartement S+2 dans la zone de nabeul", lang="fr")
    finally:
        A.discuter = garde
    assert r["garde"] == "hors_offre" and "logement" in r["reponse"], r
    assert [o["outil"] for o in r["outils"]] == ["verifier_portee"]
    assert "verifier_portee" not in {d["function"]["name"] for d in A.Agent().outils}   # caché au modèle


APPARTEMENT = [{"role": "user", "content": "je veux louer un appartement à Sousse"},
               {"role": "assistant", "content": A.texte_hors_offre("logement", "fr")}]
SESSION_LOGEMENT = [{"decision": "hors_offre", "motif": "logement", "hors": ["logement"]}]


def test_heritee():
    """Demande en cours : la conversation (source principale), le journal de la session (contrôle croisé)."""
    logement = lambda t: {"decision": "hors_offre", "motif": "logement",  # noqa: E731
                          "objets": [{"id": "logement", "classe": "hors", "motif": "logement"}]}
    rien = lambda t: {"decision": "inconnu", "objets": []}  # noqa: E731
    lot = lambda t: {"decision": "dans_offre", "objets": [{"id": "lot_industriel", "classe": "offre"}]}  # noqa: E731
    h = A.portee_heritee(["appartement à Sousse"], [], logement)
    assert h["decision"] == "hors_offre" and h["source"] == "historique" and not h["desaccord"]
    # le plus récent qui nomme un bien l'emporte : un lot demandé après l'appartement, rien d'hérité
    assert A.portee_heritee(["lot à Sfax", "appartement à Sousse"], [], lambda t: lot(t) if "lot" in t else logement(t)) is None
    # un message sans bien (« merci ») ne coupe pas la demande en cours
    assert A.portee_heritee(["merci", "appartement"], [], lambda t: rien(t) if t == "merci" else logement(t))
    # conversation vide ou changée par le client : le journal du serveur le sait, désaccord signalé
    h = A.portee_heritee([], SESSION_LOGEMENT, rien)
    assert h["decision"] == "hors_offre" and h["source"] == "journal" and h["desaccord"]
    h = A.portee_heritee(["lot à Sfax"], SESSION_LOGEMENT, lot)
    assert h["decision"] == "hors_offre" and h["source"] == "journal" and h["desaccord"]   # la plus stricte
    assert A.portee_heritee(["appartement"], SESSION_LOGEMENT, logement)["source"] == "les deux"
    assert A.portee_heritee([], [{"decision": "dans_offre"}], rien) is None


def test_suite_de_lieu():
    for t in ("et à Bizerte ?", "w f Bizerte?", "و في بنزرت؟", "and in Bizerte?", "und in Sfax?", "et à Sousse ou Monastir ?"):
        assert A.suite_de_lieu(portee(t)), (t, portee(t))
    for t in ("incitations à Bizerte ?", "what about Sfax?", "moins cher ?", "merci", "et dans la zone de Bizerte ?"):
        assert not A.suite_de_lieu(portee(t)), (t, portee(t))


def test_sortie_suite():
    q = {"decision": "inconnu", "objets": [], "heritee": {"decision": "hors_offre", "motif": "logement", "objets": []}}
    r = verifier_portee_reponse("Voici 12 lots à Bizerte.", [LOTS], q, lambda t: {"decision": "dans_offre", "objets": []})
    assert r["raison"] == "suite_hors_offre" and r["ferme"] and r["motif"] == "logement"
    # demande en cours mixte : la réponse peut encore nommer le logement déjà demandé
    q = {"decision": "inconnu", "objets": [], "heritee": {"decision": "mixte", "objets": [{"id": "logement", "classe": "hors"}]}}
    logement = lambda t: {"decision": "mixte", "objets": [{"id": "logement", "classe": "hors", "motif": "logement"}]}  # noqa: E731
    assert verifier_portee_reponse("Des lots à Bizerte ; pas de logement.", [LOTS], q, logement)["ok"]


class _Modele:
    """Remplace le modèle : garde les messages reçus, puis échoue (le harnais répond alors par le repli)."""
    def __init__(self):
        self.messages = None

    def __call__(self, messages, *a, **k):
        self.messages = messages
        raise A.ErreurMoteur("modèle remplacé (essai)")


def _repondre(message, historique=(), portee_session=()):
    m, garde = _Modele(), A.discuter
    A.discuter = m
    try:
        return A.Agent().repondre(message, historique=list(historique), lang="fr", portee_session=portee_session), m
    finally:
        A.discuter = garde


def _effective(r):
    return next(o for o in r["outils"] if o["outil"] == "verifier_portee")["arguments"]


def test_agent_suite():
    # « et à Bizerte ? » après un appartement : refus du harnais, sans modèle ; la décision effective est journalisée
    for suite, hist in (("et à Bizerte ?", APPARTEMENT),
                        ("و في بنزرت؟", [{"role": "user", "content": "أبحث عن شقة في تونس"}]),
                        ("w f Bizerte?", [{"role": "user", "content": "n7eb appartement f Sousse"}])):
        r, m = _repondre(suite, hist)
        assert r.get("garde") == "hors_offre" and m.messages is None, (suite, r)
        a = _effective(r)
        assert a["effective"] == "hors_offre" and a["heritee"] == "historique" and "logement" in a["hors"], a
    # même suite, conversation vide, mais le journal de la session sait : refusé aussi, désaccord journalisé
    r, m = _repondre("et à Bizerte ?", [], SESSION_LOGEMENT)
    assert r.get("garde") == "hors_offre" and _effective(r)["desaccord"] and m.messages is None
    # un bien de l'offre nommé dans la suite : jugé sur lui-même, le modèle répond
    r, m = _repondre("et un lot industriel à Bizerte ?", APPARTEMENT)
    assert m.messages is not None and _effective(r)["effective"] == "dans_offre" and "heritee" not in _effective(r)
    # suite d'une demande de lot : rien d'hérité
    r, m = _repondre("et à Bizerte ?", [{"role": "user", "content": "je cherche un lot industriel à Sousse"}])
    assert m.messages is not None and "heritee" not in _effective(r)
    # une nouvelle demande dans l'offre, sans bien nommé (vu le 2026-12-05) : son sens la juge, rien d'hérité
    for t in ("nheb naaml machrou3 tijeri fi sousse quelle est la procédure à suivre",
              "je veux ouvrir un commerce à Sousse, quelle procédure ?"):
        r, m = _repondre(t, APPARTEMENT)
        assert m.messages is not None and "heritee" not in _effective(r), (t, _effective(r))
        assert "continue peut-être" not in m.messages[-1]["content"]
    # suite sans bien et sans lieu (« merci », « moins cher ? ») : au modèle, avec la demande en cours
    for suite in ("merci", "moins cher ?", "il y a moins cher ?", "c'est combien le loyer ?"):
        r, m = _repondre(suite, APPARTEMENT)
        assert m.messages is not None and "continue peut-être une demande" in m.messages[-1]["content"], suite
        assert _effective(r)["effective"] == "hors_offre"


if __name__ == "__main__":
    for f in (test_libelles, test_jamais_refuse, test_sens_autres_langues, test_graphe_ne_sauve_pas_un_lieu, test_sortie,
              test_agent_refuse_sans_modele, test_heritee, test_suite_de_lieu, test_sortie_suite, test_agent_suite):
        f()
        print("ok", f.__name__)
