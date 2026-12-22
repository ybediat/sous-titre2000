"""Noms de fichiers : quel sous-titre va avec quelle vidéo, langues, noms de sortie."""

import unittest
from pathlib import Path

from tests import AvecDossier
from commun import base_video, decouper_srt, normaliser, va_avec, video_du_srt
from telechargement import etiquette_resolution, srt_a_cote
from traduction import attribuer_sorties


class Association(AvecDossier):
    def test_episode_10_ne_va_pas_avec_episode_1(self):
        self.creer("Episode 1.mkv", "Episode 10.fr.srt", "Episode 1.fr.srt")
        self.assertIsNone(video_du_srt(self.dossier / "Episode 10.fr.srt"))
        self.assertEqual([p.name for p in srt_a_cote(self.dossier / "Episode 1.mkv")], ["Episode 1.fr.srt"])

    def test_va_avec(self):
        for srt, video, attendu in [
                ("Film.fr", "Film", True), ("Film fr", "Film", True), ("Film_FR_recalé", "Film", True),
                ("Film - Français", "Film", True), ("Film.1080p.x264-GRP.fr", "Film", True),
                ("Été\u00a0indien.fr", "E\u0301té indien", True),     # espace insécable, accent décomposé
                ("Film 2.fr", "Film", False), ("Rocky II.fr", "Rocky", False), ("Film.2.fr", "Film", False)]:
            with self.subTest(srt=srt, video=video):
                self.assertEqual(va_avec(srt, video), attendu)

    def test_sans_les_sous_titres_integres_de_preference(self):
        self.creer("Film.1080p.H264.IT.mkv", "Film.1080p.H264.IT.SUBTITLE.mkv", "Film.1080p.H264.IT.fr.srt")
        self.assertEqual(video_du_srt(self.dossier / "Film.1080p.H264.IT.fr.srt").name, "Film.1080p.H264.IT.mkv")


class Decoupage(unittest.TestCase):
    def test_decouper_srt(self):
        for nom, attendu in [("X.fr.recale.2.srt", ("X", "fr", ["recale"])), ("X.fr.2.srt", ("X", "fr", [])),
                             ("film_FR_recalé.srt", ("film", "fr", ["recale"])),
                             ("film.eng.srt", ("film", "en", [])), ("film.fre.srt", ("film", "fr", [])),
                             ("La.fin.srt", ("La.fin", "", [])), ("Apollo.13.srt", ("Apollo.13", "", [])),
                             ("Blade.Runner.2049.srt", ("Blade.Runner.2049", "", []))]:
            with self.subTest(nom=nom):
                self.assertEqual(decouper_srt(nom), attendu)

    def test_base_video(self):
        self.assertEqual(base_video("La Chimère.1080p.H264.IT.SUBTITLE.2"), "La Chimère.1080p.H264.IT")
        self.assertEqual(base_video("Apollo.13"), "Apollo.13")

    def test_normaliser(self):
        self.assertEqual(normaliser(" L\u2019ÉTÉ\u00a0 indien "), normaliser("l\u2019e\u0301te\u0301 indien"))

    def test_resolution_verticale(self):    # le petit côté fait la résolution, comme sur les sites
        self.assertEqual(etiquette_resolution(1080, 1920), "1080p")
        self.assertEqual(etiquette_resolution(1920, 1080), "1080p")
        self.assertEqual(etiquette_resolution(1920, 800), "1080p")      # bandes noires retirées


class SortiesTraduction(unittest.TestCase):
    def test_jamais_deux_fois_le_meme_fichier(self):
        sources = [Path("/a") / n for n in ("X.srt", "X.en.srt", "X.en.recale.srt", "X.en.recale.2.srt")]
        sorties = attribuer_sorties([(s, "fr") for s in sources])
        self.assertEqual(len({str(s).lower() for s in sorties}), len(sources))
        self.assertFalse(set(sorties) & set(sources))

    def test_jamais_une_source_ecrasee(self):
        sources = [Path("/a/Y.en.srt"), Path("/a/Y.fr.srt")]
        self.assertNotIn(attribuer_sorties([(sources[0], "fr"), (sources[1], "nl")])[0], sources)
