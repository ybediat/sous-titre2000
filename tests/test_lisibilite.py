"""Correction de la lisibilité : ce qui change, et surtout ce qui ne doit pas changer."""

import copy
import unittest

from fichier_srt import FichierSrt
from lisibilite import corriger, recouper
from recalage import texte_brut
from tests import texte_srt


def faire(*repliques):
    subs = FichierSrt.lire(texte_srt(repliques))
    return subs, corriger(subs)


def heures(subs):
    return [(s.start.ordinal, s.end.ordinal) for s in subs]


class Durees(unittest.TestCase):
    def test_trop_rapide(self):
        subs, b = faire((10, 11, "x" * 34), (20, 22, "Suite"))
        self.assertEqual((heures(subs)[0], b.allongees, b.restes), ((10000, 12000), 1, 0))

    def test_jamais_sur_la_suivante(self):
        subs, b = faire((10, 11, "x" * 80), (12, 14, "Suite"))
        self.assertEqual((heures(subs)[0], b.allongees, b.rapides), ((10000, 11920), 1, 1))

    def test_eclair(self):
        self.assertEqual(heures(faire((10, 10.3, "Oui."))[0]), [(10000, 11000)])
        self.assertEqual(heures(faire((10, 9, "Oui."))[0]), [(10000, 11000)])      # finit avant de commencer

    def test_bonne_replique_intacte(self):
        subs, b = faire((10, 12, "Bonjour à tous."), (12, 14, "Salut !"))
        self.assertEqual((heures(subs), b.corrections, b.resume()), ([(10000, 12000), (12000, 14000)], 0, ""))


class Chevauchements(unittest.TestCase):
    def test_separe(self):
        subs, b = faire((10, 13, "Bonjour."), (12, 14, "Salut."))
        self.assertEqual((heures(subs), b.separees), ([(10000, 12000), (12000, 14000)], 1))

    def test_simultanees_laissees(self):
        repliques = (10, 13, "Bonjour à toi, vieil ami."), (10.2, 13, "Salut tout le monde.")
        subs, b = faire(*repliques)
        self.assertEqual((heures(subs), b.separees, b.chevauchements), ([(10000, 13000), (10200, 13000)], 0, 1))

    def test_panneau_en_haut(self):
        subs, b = faire((10, 15, r"{\an8}GARE DE LYON"), (12, 14, "On y est."))
        self.assertEqual((heures(subs)[0], b.corrections, b.restes), ((10000, 15000), 0, 0))

    def test_fichier_mal_trie(self):
        subs, _ = faire((12, 14, "Salut."), (10, 13, "Bonjour."))
        self.assertEqual(heures(subs), [(12000, 14000), (10000, 12000)])


class Lignes(unittest.TestCase):
    LONG = "Je ne crois pas que ce soit une bonne idée, mais allons-y."

    def test_deux_lignes(self):
        for texte in (self.LONG, f"<i>{self.LONG}</i>", '<font color="#ff0000">' + self.LONG + "</font>", r"{\an8}" + self.LONG):
            coupe = recouper(texte)
            self.assertEqual(coupe.count("\n"), 1)
            self.assertEqual(coupe.replace("\n", " "), texte)       # aucun mot, aucune balise de touché
            self.assertTrue(all(len(texte_brut(l)) <= 42 for l in coupe.split("\n")))

    def test_laisses(self):
        for texte in ("Court.", "- " + self.LONG + "\n- Oui.", "<i>- " + self.LONG + "</i>", "a" * 60, self.LONG * 2):
            self.assertEqual(recouper(texte), texte)

    def test_insecables_gardees(self):
        texte = "Vous êtes vraiment certain de vouloir y aller ce soir\u00a0?"
        self.assertIn("soir\u00a0?", recouper(texte))


class Ensemble(unittest.TestCase):
    def test_refaire_ne_change_rien(self):
        subs, b = faire((10, 11, "x" * 80), (12, 14.1, Lignes.LONG), (14, 17, "Bonjour."), (16, 18, "Un."), (30, 30.1, "Hé"))
        self.assertGreater(b.corrections, 3)
        avant = copy.deepcopy(subs)
        self.assertEqual(corriger(subs).corrections, 0)
        self.assertEqual(subs.data, avant.data)

    def test_resume(self):
        _, b = faire((10, 11, "x" * 80), (12, 14, "Suite"))
        self.assertEqual(b.resume(), "lisibilité : 1 réplique affichée plus longtemps ; reste 1 réplique trop rapide, "
                                     "1 réplique trop longue")


if __name__ == "__main__":
    unittest.main()
