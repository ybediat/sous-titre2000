"""Liste « Mes films » (nouvelle interface)."""

import json
import unittest

from bibliotheque import EN_PHASE, FOURNI, JAMAIS, RECALE, Bibliotheque, avec_article, date_fr, titre_et_annee
from tests import AvecDossier


class Titres(unittest.TestCase):
    def test_titre_et_annee(self):
        for nom, attendu in {"Film (1999)": ("Film", "1999"), "Low.Tide.Radio.2022": ("Low Tide Radio", "2022"),
                             "Blade.Runner.2049": ("Blade Runner 2049", ""), "1917": ("1917", ""), "": ("Sans titre", "")}.items():
            self.assertEqual(titre_et_annee(nom), attendu)

    def test_affichage(self):
        self.assertEqual(date_fr("2026-12-23"), "23/12/2026")
        self.assertEqual(date_fr(""), "")
        self.assertEqual((avec_article("Français"), avec_article("Anglais")), ("le français", "l'anglais"))


class Films(AvecDossier):
    def setUp(self):
        super().setUp()
        self.b = Bibliotheque(self.dossier / "films.json")

    def test_video_et_srt_du_meme_nom(self):
        video = self.creer("Film (2019).mkv", "Film (2019).fr.srt", "Film (2019).en.srt", "Autre.fr.srt")
        f = self.b.ajouter_video(video)
        self.assertEqual({p.code for p in f.pistes}, {"fr", "en"})
        self.assertEqual(f.a_faire(), ("Recaler le français", "ouvrir"))
        self.assertIs(self.b.ajouter_srt(self.dossier / "Film (2019).fr.srt"), f)
        self.assertEqual(len(self.b.films), 1)

    def test_srt_puis_sa_video(self):
        srt = self.creer("Film.fr.srt")
        f = self.b.ajouter_srt(srt)
        self.assertEqual((f.video, f.piste("fr").chemin), ("", str(srt)))
        self.assertIs(self.b.ajouter_video(self.creer("Film.mkv")), f)

    def test_versions(self):
        video = self.creer("Film.mkv", "Film.fr.srt", "Film.fr.recale.srt")
        f = self.b.ajouter_video(video)
        f.choisir_version(self.dossier / "Film.fr.recale.srt", RECALE)
        self.assertEqual((f.piste("fr").etat, len(f.piste("fr").versions)), (RECALE, 2))
        self.assertEqual(f.a_faire(), ("Assembler le MKV", "assembler"))
        f.choisir_version(self.dossier / "Film.fr.srt")         # « Annuler »
        self.assertEqual(f.piste("fr").etat, JAMAIS)

    def test_suite_logique(self):
        f = self.b.ajouter_video(self.creer("Film.mkv", "Film.en.srt"), [self.dossier / "Film.en.srt"], FOURNI)
        self.assertEqual(f.a_faire(), ("Traduire en français", "traduire"))
        f.choisir_version(self.creer("Film.fr.srt"), EN_PHASE)
        self.assertEqual(f.a_faire()[1], "assembler")
        f.resultat = str(self.creer("Film.SUBTITLE.mkv"))
        self.assertEqual(f.a_faire()[1], "ouvrir")

    def test_garde_et_retire(self):
        video = self.creer("Film.mkv", "Film.fr.srt")
        self.b.ajouter_video(video)
        autre = Bibliotheque(self.dossier / "films.json")
        self.assertEqual((autre.films[0].titre, autre.films[0].pistes[0].code), ("Film", "fr"))
        autre.retirer(autre.films[0])
        self.assertTrue(video.exists())
        self.assertEqual(Bibliotheque(self.dossier / "films.json").films, [])

    def test_fichier_abime(self):
        self.creer("films.json", contenu="{pas du json")
        self.assertEqual(Bibliotheque(self.dossier / "films.json").films, [])
        self.assertTrue((self.dossier / "films.abime.json").exists())
        # Champ ajouté par une version plus récente : ignoré
        self.creer("films.json", contenu=json.dumps({"films": [{"titre": "Film", "nouveau": 1}]}))
        self.assertEqual(Bibliotheque(self.dossier / "films.json").films[0].titre, "Film")


if __name__ == "__main__":
    unittest.main()
