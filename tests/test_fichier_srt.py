"""Lecture et écriture des SRT, y compris mal formés."""

import unittest

from tests import AvecDossier
from fichier_srt import FichierSrt, Heure, ouvrir_srt


def resume(contenu):
    return [(s.index, s.start.ordinal, s.end.ordinal, s.text) for s in FichierSrt.lire(contenu)]


class LectureSrt(AvecDossier):
    UN = (1, 1000, 2500, "A")
    DEUX = (2, 3000, 4000, "B")

    def test_variantes(self):
        for nom, contenu in {
            "normal": "1\n00:00:01,000 --> 00:00:02,500\nA\n\n2\n00:00:03,000 --> 00:00:04,000\nB\n",
            "sans fin de ligne": "1\n00:00:01,000 --> 00:00:02,500\nA\n\n2\n00:00:03,000 --> 00:00:04,000\nB",
            "sans numéros": "00:00:01,000 --> 00:00:02,500\nA\n\n00:00:03,000 --> 00:00:04,000\nB\n",
            "sans ligne vide": "1\n00:00:01,000 --> 00:00:02,500\nA\n2\n00:00:03,000 --> 00:00:04,000\nB\n",
            "points et espaces": " 1 \n00:00:01.000-->00:00:02.500\nA \n\n\n\n2\n 0:0:3 -->\u00a00:0:4 \nB\n",
            "marque au début": "\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\nA\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nB",
        }.items():
            with self.subTest(nom=nom):
                self.assertEqual(resume(contenu), [self.UN, self.DEUX])

    def test_texte_apres_une_ligne_vide(self):      # rien ne doit se perdre
        self.assertEqual(resume("1\n00:00:01,000 --> 00:00:02,500\nA\n\nsuite\n\n2\n00:00:03,000 --> 00:00:04,000\nB\n"),
                         [(1, 1000, 2500, "A\nsuite"), self.DEUX])

    def test_replique_faite_d_un_nombre(self):
        self.assertEqual(resume("1\n00:00:01,000 --> 00:00:02,500\n1984\n\n2\n00:00:03,000 --> 00:00:04,000\nB\n"),
                         [(1, 1000, 2500, "1984"), self.DEUX])

    def test_sans_sous_titre(self):
        self.assertEqual(resume(""), [])
        self.assertEqual(resume("bonjour\n"), [])

    def test_enregistrer_sans_rien_changer(self):
        contenu = ("1\r\n00:00:01,000 --> 00:00:02,500 X1:10 X2:20\r\n<i>Ça</i>\r\nsuite\r\n\r\n"
                   "2\r\n100:00:03,000 --> 100:00:04,007\r\n\r\n")
        f = self.dossier / "a.srt"
        f.write_bytes(contenu.encode("utf-8"))
        ouvrir_srt(f, "utf-8").save(f)
        self.assertEqual(f.read_bytes().decode("utf-8"), contenu)

    def test_heures(self):
        self.assertLess(Heure(999), Heure(1000))
        self.assertEqual(str(Heure(3_723_004)), "01:02:03,004")


if __name__ == "__main__":
    unittest.main()
