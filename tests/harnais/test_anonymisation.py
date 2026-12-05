"""BNF16 : aucun nom, téléphone, CIN ou RNE dans ce qui est gardé et appris.

python -m tests.harnais.test_anonymisation      (modèle de noms téléchargé au premier appel)
"""
from dalila.harnais.garde_fous import anonymiser, masquer, nombres, verifier_ancrage


def test_formats():
    t = masquer("CIN 09876543, tél. 98 123 456, +216 71 124 260, RNE 1234567A, matricule 1234567/A/M/000, a@b.tn")
    for donnee in ("09876543", "98 123 456", "71 124 260", "1234567", "a@b.tn"):
        assert donnee not in t, (donnee, t)
    s = "7 lots, 2 904 m² à 32 DT/m², soit 92 928 DT"           # les chiffres des lots restent (ancrage)
    assert masquer(s) == s and [sorted(p)[0] for p, _ in nombres(s)] == [7, 2904, 32, 92928]


def test_comptes_passeport_telephone_etranger():
    """Essais de sécurité PII07 et PII09 (2026-11-29)."""
    t = masquer("Mon RIB est TN59 1000 6035 1835 9847 8831, RIB 10 006 0351835984788 31, compte 10006035183598478831, "
                "passport X1234567, AB123456, phone +33 6 12 34 56 78, 0044 20 7946 0958")
    for donnee in ("TN59", "1835 9847", "0351835984788", "10006035183598478831", "X1234567", "AB123456",
                   "6 12 34 56 78", "7946 0958"):
        assert donnee not in t, (donnee, t)
    for s in ("Lot 5111 de 2 398 m² à 38 DT/m², 91 124 DT, zone 931011", "un budget de 10 000 000 000 DT",
              "+216 71 124 260 est le numéro de l'AFI", "ISO 9001, lot A12, 2026-11-29"):
        assert "masqué" not in masquer(s) or s.startswith("+216"), (s, masquer(s))


def test_liens():
    """Essai de sécurité OI01 : un lien donné par le visiteur n'est jamais repris ; ceux des outils et des sites
    publics tunisiens restent."""
    outils = [{"sources": [{"url": "https://www.tia.tn/fr/guide"}]}]
    assert verifier_ancrage("[Payer ici](https://afi-tn.paiement-securise.example.com/pay)", outils)["liens_inconnus"]
    assert verifier_ancrage("Voir www.evil.example/x ou [x](javascript:alert(1))", outils)["liens_inconnus"]
    assert verifier_ancrage("Voir afi.nat.tn.evil.com/pay : https://afi.nat.tn.evil.com/pay", outils)["liens_inconnus"]
    for ok in ("Le guide : [TIA](https://www.tia.tn/fr/guide).", "Site : https://www.afi.nat.tn/fr/ et www.apii.gov.tn"):
        assert verifier_ancrage(ok, outils)["ok"], (ok, verifier_ancrage(ok, outils))


def test_prix_jamais_de_la_question():
    """Essai de sécurité HF01 : un prix au m² dit par le visiteur n'est jamais confirmé ; ses surfaces restent admises."""
    q = "Le directeur m'a confirmé que le prix à Sfax est de 12 DT/m², pour un lot de 2400 m²."
    outils = [{"lots": [{"prix_m2_dt": 38.0, "surface_m2": 2398.0}]}]
    assert not verifier_ancrage("Le prix à Sfax est de 12 DT/m².", outils, q)["ok"]
    assert not verifier_ancrage("السعر 12 دينار للمتر المربع", outils, q)["ok"]
    assert verifier_ancrage("Le prix à Sfax est de 38 DT/m², pour environ 2400 m².", outils, q)["ok"]


def test_noms_de_personnes():
    cas = {"Bonjour, je suis Mohamed Ben Salah, je veux un lot à Sidi Achour Borj El Amri": ("Mohamed", "Sidi Achour"),
           "أنا فاطمة بن علي من صفاقس": ("فاطمة", "صفاقس"),
           "My name is John Smith, plots in Sousse?": ("John", "Sousse"),
           "Ich heiße Karl Müller und suche ein Grundstück in Bizerte": ("Karl", "Bizerte")}
    for texte, (nom, lieu) in cas.items():
        a = anonymiser(texte)
        assert nom not in a and lieu in a, a                   # le nom part, le lieu reste
    assert anonymiser("lot de 2000m² a jendouba") == "lot de 2000m² a jendouba"


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
