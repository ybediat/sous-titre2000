"""Repères posés sur un SRT (nouvelle interface)."""

import unittest

from recalage import lire_srt
from session_recalage import RecalageImpossible, SessionRecalage
from tests import AvecDossier, texte_srt


class Session(AvecDossier):
    def session(self, repliques=None, nom="Film.fr.srt"):
        repliques = repliques or [(60 + k * 10, 62 + k * 10, f"Réplique numéro {k} du film") for k in range(200)]
        return SessionRecalage(self.creer(nom, contenu=texte_srt(repliques)))

    def test_un_repere_decale_tout(self):
        s = self.session()
        s.poser(5, s.debuts[5] + 3)
        self.assertAlmostEqual(s.debut(150), s.debuts[150] + 3, places=3)
        self.assertEqual(s.a_l_heure(s.debuts[7] + 3.5), 7)
        self.assertIsNone(s.a_l_heure(s.debuts[7] + 2.5))

    def test_vitesse_puis_enregistrement(self):
        s = self.session()
        for i in (3, 90):
            s.poser(i, s.debuts[i] * 1.004 + 2.4)
        self.assertAlmostEqual(s.echelle, 1.004, places=5)
        sortie, retires, _ = s.enregistrer()
        self.assertEqual((sortie.name, retires), ("Film.fr.recale.srt", 0))
        self.assertAlmostEqual(lire_srt(sortie)[0][199].start.ordinal / 1000, 2050 * 1.004 + 2.4, places=2)
        self.assertEqual(lire_srt(self.dossier / "Film.fr.srt")[0][199].start.ordinal, 2050000)     # original intact

    def test_repere_voisin_remplace(self):
        s = self.session()
        s.poser(5, s.debuts[5] + 3)
        s.poser(6, s.debuts[6] + 4)
        self.assertEqual(list(s.reperes), [6])

    def test_repere_contradictoire(self):
        s = self.session()
        s.poser(50, s.debuts[50])
        self.assertTrue(s.contredit(10, s.debuts[60]))
        self.assertFalse(s.contredit(10, s.debuts[12]))

    def test_retirer_remettre(self):
        s = self.session()
        s.poser(5, s.debuts[5] + 3)
        avant = dict(s.reperes)
        s.poser(100, s.debuts[100] + 9)
        s.remettre(avant)
        self.assertEqual((s.echelle, round(s.decalage, 3)), (1.0, 3.0))
        s.retirer(5)
        self.assertEqual((s.echelle, s.decalage), (1.0, 0.0))

    def test_sous_titres_avant_le_film(self):
        s = self.session([(1, 2, "Un"), (3, 4, "Deux"), (60, 62, "Trois"), (90, 92, "Quatre")])
        s.poser(2, 50)
        sortie, retires, _ = s.enregistrer()
        self.assertEqual(retires, 2)
        self.assertEqual([x.index for x in lire_srt(sortie)[0]], [1, 2])
        s.poser(2, 0)
        s.decalage = -500
        with self.assertRaises(RecalageImpossible):
            s.enregistrer()

    def test_sans_repere(self):
        with self.assertRaises(RecalageImpossible):
            self.session().enregistrer()

    def test_fichier_mal_trie(self):
        s = self.session([(50, 52, "Après"), (10, 12, "Avant"), (30, 32, "Milieu")])
        self.assertEqual([s.textes[i] for i in s.visibles(0, 100)], ["Avant", "Milieu", "Après"])
        self.assertEqual([x.text for x in lire_srt(s.trier())[0]], ["Avant", "Milieu", "Après"])

    def test_silence_avant_la_replique(self):
        s = self.session([(10, 12, "Un"), (12.1, 14, "Collée"), (20, 22, "Isolée"), (20.8, 23, "Proche")])
        self.assertEqual(s.rayon_de_calage(1), 0)
        self.assertAlmostEqual(s.rayon_de_calage(2), 0.4)

    def test_fichier_minuscule(self):
        s = self.session([(5, 6, "Seule")])
        s.poser(0, 7)
        self.assertIsNone(s.controle())
        self.assertEqual(s.enregistrer()[1], 0)

    def test_recalage_rend_lisible(self):
        s = self.session([(10, 10.5, "Une réplique bien trop rapide"), (20, 22, "Suite"), (30, 32, "Fin")])
        s.poser(0, 13)
        sortie, _, bilan = s.enregistrer()
        self.assertEqual(bilan.allongees, 1)
        premier = lire_srt(sortie)[0][0]
        self.assertEqual(premier.start.ordinal, 13000)      # le début suit la voix : jamais touché
        self.assertGreater(premier.end.ordinal, 14000)
        self.assertEqual(lire_srt(s.chemin)[0][0].end.ordinal, 10500)

    def test_rendre_lisible(self):
        s = self.session([(10, 10.5, "Une réplique bien trop rapide"), (20, 22, "Suite")])
        self.assertEqual(s.lisibilite().allongees, 1)
        sortie, _ = s.rendre_lisible()
        self.assertEqual(sortie.name, "Film.fr.lisible.srt")
        self.assertEqual(SessionRecalage(sortie).lisibilite().corrections, 0)


if __name__ == "__main__":
    unittest.main()
