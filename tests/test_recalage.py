"""Lecture des SRT et calcul du recalage."""

import unittest

from tests import AvecDossier, texte_srt
from recalage import alerte_points_proches, calculer_recalage, choisir_ancres, lire_srt


class Lecture(AvecDossier):
    def test_encodages(self):
        contenu = texte_srt([(1, 2, "Ça a été une œuvre"), (3, 4, "Voilà")])
        for encodage in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp1252"):
            with self.subTest(encodage=encodage):
                f = self.dossier / f"{encodage}.srt"
                f.write_bytes(contenu.encode(encodage))
                self.assertEqual([s.text for s in lire_srt(f)[0]], ["Ça a été une œuvre", "Voilà"])


class Calcul(unittest.TestCase):
    def test_simple_decalage(self):
        echelle, decalage, _ = calculer_recalage([(60, 62.5), (3600, 3602.5)])
        self.assertAlmostEqual(echelle, 1)
        self.assertAlmostEqual(decalage, 2.5)

    def test_changement_de_vitesse(self):       # 23,976 → 25 im/s : les heures rétrécissent
        k = 23.976 / 25
        echelle, decalage, _ = calculer_recalage([(t, t * k + 1) for t in (60, 2000, 5400)])
        self.assertAlmostEqual(echelle, k, places=6)
        self.assertAlmostEqual(decalage, 1, places=3)


class PointsProches(AvecDossier):
    FILM = 7200     # 2 h

    def test_alerte(self):
        texte = alerte_points_proches([(600, 601), (1320, 1321.5)], self.FILM, simple=False)
        self.assertIn("12 min", texte)
        self.assertIn("0,3 s", texte)
        self.assertIn("vitesse", alerte_points_proches([(600, 601), (900, 901)], self.FILM, simple=True))

    def test_pas_d_alerte(self):
        for points in ([(600, 601)],                                    # un seul point : un simple décalage
                       [(60, 61), (3600, 3601)],                        # bien écartés
                       [(60, 61), (1200, 1201), (2400, 2401), (3600, 3601)]):
            with self.subTest(points=points):
                self.assertIsNone(alerte_points_proches(points, self.FILM, simple=False))

    def test_points_proposes_par_l_application(self):   # tous relevés : jamais d'alerte
        for duree in (1300, 2700, 5400, 9000):
            f = self.creer(f"{duree}.srt", contenu=texte_srt(
                [(t, t + 2, f"Réplique numéro {t} assez longue pour être repérée") for t in range(30, duree, 6)]))
            subs = lire_srt(f)[0]
            points = [(subs[c[0]].start.ordinal / 1000,) * 2 for c in choisir_ancres(subs)]
            with self.subTest(duree=duree):
                self.assertIsNone(alerte_points_proches(points, duree, simple=False))
