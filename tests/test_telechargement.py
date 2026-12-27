"""Téléchargement : qualité demandée, messages d'erreur, dossier provisoire, place libre, playlists."""

import os
import sys
import threading
import time
import unittest
from collections import namedtuple
from unittest import mock

from tests import AvecDossier
import commun
import telechargement
from commun import Interrompu, verifier_place
from telechargement import (creer_chantier, effacer_chantier, entrees_playlist, erreur_ffmpeg, erreur_ytdlp,
                            executer, lire_deja_telecharges, noter_telecharge, selection_formats,
                            sortir_du_chantier, tri_formats)

Disque = namedtuple("Disque", "total used free")
GO = 2**30


class Qualite(unittest.TestCase):
    def test_resolution_avant_codec(self):      # sinon la 4K, sans H.264, n'est jamais prise
        self.assertTrue(tri_formats(None).startswith("res"))
        self.assertTrue(tri_formats(1080).startswith("res:1080"))

    def test_pistes_audio(self):
        self.assertEqual(selection_formats(["a1", "a2"]), "bv*+a1+a2/b")
        self.assertEqual(selection_formats([]), "bv*+ba/b")


class Messages(unittest.TestCase):
    def verifier(self, attendu, *lignes, connexion=""):
        with self.subTest(lignes=lignes):
            self.assertIn(attendu, erreur_ytdlp(list(lignes), connexion))

    def test_compte(self):
        for texte in ("Sign in to confirm your age.", "Private video. Sign in if you've been granted access",
                      "This video is for premium members only.", "Login required to access this video",
                      "This video is only available for registered users. Use --cookies"):
            self.verifier("demande un compte", f"ERROR: [youtube] abc: {texte}")

    def test_pas_compte(self):      # ni l'adresse, ni l'identifiant, ni un simple conseil ne sont la cause
        self.verifier("404", "ERROR: [generic] Unable to download webpage: HTTP Error 404: Not Found "
                             "https://exemple.fr/premium/login")
        self.verifier("terminated", "ERROR: [youtube] abc: the YouTube account has been terminated.")
        self.verifier("500", "WARNING: [abc] 1: use --cookies for more", "ERROR: [abc] 1: HTTP Error 500")

    def test_connexion_coupee(self):        # le message restait vide
        self.verifier("Giving up", "ERROR: ", "[download] Got error: timed out. Giving up after 10 retries", "")

    def test_robot(self):
        self.verifier("robot", "ERROR: [youtube] abc: Sign in to confirm you\u2019re not a bot. Use --cookies")

    def test_drm(self):
        self.verifier("(DRM)", "ERROR: [abc] 1: This video is DRM protected")
        self.verifier("unavailable", "ERROR: [youtube] xxaDrMkkkk: Video unavailable")

    def test_fichier_refuse(self):
        refus = "ERROR: unable to download video data: HTTP Error 403: Forbidden"
        self.verifier("refusé d'envoyer", refus)
        self.verifier("Firefox", refus)
        self.assertNotIn("Firefox", erreur_ytdlp([refus], "Firefox"))      # déjà choisi
        self.verifier("403", "ERROR: [abc] 1: Unable to download webpage: HTTP Error 403: Forbidden")

    def test_disque_plein(self):
        self.verifier("disque est plein", "ERROR: unable to write data: [Errno 28] No space left on device")
        self.assertIn("disque est plein", erreur_ffmpeg(["av_interleaved_write_frame(): No space left on device", "fin"]))


class PlaceLibre(AvecDossier):
    def libre(self, octets):
        return mock.patch.object(commun.shutil, "disk_usage", return_value=Disque(100 * GO, 0, octets))

    def test_assez(self):
        with self.libre(10 * GO):
            verifier_place(self.dossier, 9 * GO)

    def test_pas_assez(self):
        with self.libre(3 * GO), self.assertRaisesRegex(RuntimeError, r"8,20 Go.*reste 3,00 Go"):
            verifier_place(self.dossier, 8 * GO)

    def test_disque_muet(self):     # disque réseau qui ne répond pas : on ne bloque pas
        with mock.patch.object(commun.shutil, "disk_usage", side_effect=OSError):
            verifier_place(self.dossier, 8 * GO)


class Chantier(AvecDossier):
    def test_sortie_sans_rien_ecraser(self):
        self.creer("Titre.mp3", contenu="ancien")
        chantier = creer_chantier(self.dossier)
        (chantier / "Titre.mp3").write_text("nouveau")
        self.assertEqual(sortir_du_chantier(chantier / "Titre.mp3", self.dossier).name, "Titre.2.mp3")
        effacer_chantier(chantier)
        self.assertEqual(sorted(p.name for p in self.dossier.iterdir()), ["Titre.2.mp3", "Titre.mp3"])
        self.assertEqual((self.dossier / "Titre.mp3").read_text(), "ancien")

    def test_seuls_les_vieux_chantiers_sont_effaces(self):
        vieux, recent, autre = (self.dossier / n for n in
                                ("_telechargement_0123abcd", "_telechargement_89abcdef", "_telechargement_photos"))
        for d in (vieux, recent, autre):
            d.mkdir()
        il_y_a_2_jours = time.time() - 2 * 24 * 3600
        for d in (vieux, autre):
            os.utime(d, (il_y_a_2_jours, il_y_a_2_jours))
        creer_chantier(self.dossier)
        self.assertEqual([d.exists() for d in (vieux, recent, autre)], [False, True, True])


class Outils(unittest.TestCase):
    PARLEUR = [sys.executable, "-u", "-c", "import time\nprint('pret')\ntime.sleep(30)"]

    def test_arreter(self):
        arret, debut = threading.Event(), time.monotonic()
        with self.assertRaises(Interrompu):
            executer(self.PARLEUR, arret, lambda l: arret.set())
        self.assertLess(time.monotonic() - debut, 15)

    def test_suivi_en_erreur(self):     # place insuffisante : l'outil est coupé, pas laissé à lui-même
        def ligne(l):
            raise RuntimeError("place")
        debut = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "place"):
            executer(self.PARLEUR, threading.Event(), ligne)
        self.assertLess(time.monotonic() - debut, 15)


class Refus403(unittest.TestCase):
    REFUS = (1, ["ERROR: unable to download video data: HTTP Error 403: Forbidden"])

    def lancer(self, *reponses, arret=None):
        """Renvoie (résultat, arguments de chaque lancement de yt-dlp)."""
        with mock.patch.object(telechargement, "executer_ytdlp", side_effect=reponses) as ytdlp, \
                mock.patch.object(telechargement, "PAUSE_403", 0):
            resultat = telechargement.telecharger_ytdlp("yt-dlp", ["url"], arret or threading.Event(), None,
                                                        lambda texte: None)
        return resultat, [a.args[1] for a in ytdlp.call_args_list]

    def test_accepte_au_deuxieme_essai(self):
        resultat, lancements = self.lancer(self.REFUS, (0, ["FICHIER x"]))
        self.assertEqual(resultat, (0, ["FICHIER x"]))
        self.assertEqual(lancements, [["url"], ["--no-continue", "url"]])

    def test_abandon(self):
        resultat, lancements = self.lancer(*[self.REFUS] * 3)
        self.assertEqual((resultat, len(lancements)), (self.REFUS, 3))

    def test_autres_erreurs_non_retentees(self):
        for texte in ("[abc] 1: Unable to download webpage: HTTP Error 403: Forbidden", "[youtube] a: Video unavailable"):
            self.assertEqual(len(self.lancer((1, ["ERROR: " + texte]))[1]), 1)

    def test_arreter_pendant_la_pause(self):
        arret = threading.Event()
        arret.set()
        with self.assertRaises(Interrompu):
            self.lancer(self.REFUS, arret=arret)


class Deno(AvecDossier):
    def test_echec_sans_consequence(self):      # yt-dlp doit rester utilisable sans lui
        outils = self.dossier / "outils"
        outils.mkdir()
        with mock.patch.object(telechargement, "DOSSIER_OUTILS", outils):
            for panne in (OSError("réseau"), lambda url, dest, *_: dest.write_bytes(b"pas un zip")):
                with mock.patch.object(telechargement, "telecharger_fichier", side_effect=panne):
                    telechargement.installer_deno(lambda texte: None, threading.Event())
                self.assertEqual(list(outils.iterdir()), [])

    def test_visible_par_ytdlp(self):
        with mock.patch.object(telechargement, "DOSSIER_OUTILS", self.dossier), \
                mock.patch.object(telechargement, "executer") as lancer:
            telechargement.executer_ytdlp("yt-dlp", [], threading.Event())
        self.assertEqual(lancer.call_args.args[3]["PATH"].split(os.pathsep)[0], str(self.dossier))


class Playlist(AvecDossier):
    def test_videos_deja_recuperees(self):
        entrees = entrees_playlist({"extractor_key": "Youtube", "entries": [
            {"url": "https://exemple.fr/1", "id": "aBc", "title": "Un"}, None, {"id": "privee"}]})
        self.assertEqual([e["titre"] for e in entrees], ["Un"])
        noter_telecharge(self.dossier, entrees[0]["cle"])
        self.assertIn(entrees[0]["cle"], lire_deja_telecharges(self.dossier))
        self.assertNotIn("youtube abc", lire_deja_telecharges(self.dossier))    # la casse compte sur YouTube
