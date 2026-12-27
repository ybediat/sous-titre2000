"""Préparation de l'archive à publier : sans réseau, avec de faux fichiers."""

import hashlib
import os
import tarfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import publication
from tests import AvecDossier

NOM = "mpv-dev-lgpl-x86_64-20261220-git-abc1234567.7z"


class FausseReponse:
    def __init__(self, donnees=None, contenu=b""):
        self.donnees, self.contenu = donnees, contenu

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def raise_for_status(self):
        pass

    def json(self):
        return self.donnees

    def iter_content(self, _):
        yield self.contenu


class Publication(AvecDossier):
    def setUp(self):
        super().setUp()
        for nom, valeur in (("DOSSIER", self.dossier), ("DOSSIER_MPV", self.dossier / "mpv-lgpl")):
            remplacement = mock.patch.object(publication, nom, valeur)
            remplacement.start()
            self.addCleanup(remplacement.stop)

    def recuperer(self, dll=b"LGPL", empreinte=None):
        archive = b"archive"
        noms = ["mpv-dev-x86_64-20261220-git-abc1234567.7z", "mpv-dev-lgpl-x86_64-v3-20261220-git-abc1234567.7z", NOM,
                "ffmpeg-lgpl-x86_64-git-1328c5613.7z"]
        empreinte = empreinte or hashlib.sha256(archive).hexdigest()
        version = {"tag_name": "2026-12-20-abc1234567", "assets": [
            {"name": n, "size": 1 << 20, "digest": f"sha256:{empreinte}", "browser_download_url": f"https://x/{n}"}
            for n in noms]}
        adresses = []

        def get(url, **_):
            adresses.append(url)
            return FausseReponse(version, archive)

        def extraire(_, dossier):
            (Path(dossier) / publication.DLL).write_bytes(dll)

        with mock.patch("requests.get", get), mock.patch.object(publication, "extraire_7z", extraire), \
                mock.patch("builtins.print"):
            publication.recuperer_mpv()
        return adresses

    def test_libmpv(self):
        self.assertEqual(self.recuperer()[1], f"https://x/{NOM}")       # ni la GPL, ni la « v3 »
        self.assertTrue(publication.mpv_prete())
        texte = (self.dossier / "mpv-lgpl" / publication.PROVENANCE).read_text(encoding="utf-8")
        self.assertIn("mpv-player/mpv/tree/abc1234567\n", texte)
        self.assertIn("FFmpeg/FFmpeg/tree/1328c5613\n", texte)
        self.assertRegex(texte, r"Téléchargée le : \d\d/\d\d/\d{4}\n")
        self.assertEqual(self.recuperer(), [])      # déjà là : rien n'est retéléchargé

    def test_libmpv_refusee(self):
        for cas in ({"dll": b"xx --enable-gpl xx"}, {"empreinte": "0" * 64}):
            with self.subTest(cas=cas), self.assertRaises(publication.Erreur):
                self.recuperer(**cas)
            self.assertFalse(publication.mpv_prete())

    def creer_projet(self, *autres):
        """Les fichiers du projet, plus vieux que l'exe."""
        (self.dossier / "interface" / "polices").mkdir(parents=True)
        code = ("soustitres2000.py", "interface/fenetre.py", "interface/polices/OFL.txt")
        self.creer(*code, "README.md", "LICENSE", *autres)
        for f in code:
            os.utime(self.dossier / f, (10**9, 10**9))

    def test_archive(self):
        (self.dossier / "licences").mkdir()
        self.creer_projet("reglages.json", "cookies.txt", "licences/LISEZ-MOI.txt")
        self.creer(publication.EXE)
        with self.assertRaises(publication.Erreur):         # sans la libmpv LGPL
            publication.creer_archive("test")
        self.recuperer()
        with mock.patch.object(publication, "licences_bibliotheques", return_value=[("bibliotheques/a.txt", b"a")]), \
                mock.patch("builtins.print"):
            with zipfile.ZipFile(publication.creer_archive("test")) as z:
                noms = {n.split("/", 1)[1] for n in z.namelist()}
        self.assertEqual(noms, {publication.EXE, "README.md", "LICENSE", "licences/LISEZ-MOI.txt", "licences/Archivo-OFL.txt",
                                "licences/libmpv-provenance.txt", "licences/bibliotheques/a.txt"})

    def test_archive_linux(self):
        """Le programme reste exécutable, la licence d'Ubuntu est jointe, une bibliothèque imprévue est refusée."""
        (self.dossier / "licences").mkdir()
        (self.dossier / "publication").mkdir()
        self.creer_projet("reglages.json", "licences/LISEZ-MOI.txt")
        self.creer(publication.PROGRAMME_LINUX)

        def archiver(*bibliotheques, paquet):
            lignes = "".join(f'<included_dll source_path="{b}" ignored="no" />' for b in bibliotheques)
            self.creer(f"publication/{publication.RAPPORT_LINUX}", contenu=f"<rapport>{lignes}</rapport>")
            with mock.patch.object(publication, "licences_bibliotheques", return_value=[("bibliotheques/a.txt", b"a")]), \
                    mock.patch.object(publication, "paquet_systeme", return_value=paquet), \
                    mock.patch.object(Path, "is_file", return_value=True), mock.patch("builtins.print"), \
                    mock.patch.object(publication, "Path", FauxChemin):
                return publication.creer_archive_linux("test")

        lecture = Path.read_bytes

        class FauxChemin(type(Path())):     # /usr/share/doc n'existe pas sous Windows
            def read_bytes(self):
                return b"licence" if self.name == "copyright" else lecture(self)

        with tarfile.open(archiver("${sys.prefix}/a.so", "/lib/libffi.so.8", paquet="libffi8")) as t:
            modes = {m.name.split("/", 1)[1]: m.mode for m in t.getmembers()}
        self.assertEqual(set(modes), {publication.PROGRAMME_LINUX, "README.md", "LICENSE", "licences/LISEZ-MOI.txt",
                                      "licences/Archivo-OFL.txt", "licences/bibliotheques/a.txt", "licences/systeme/libffi8.txt"})
        self.assertEqual((modes[publication.PROGRAMME_LINUX], modes["README.md"]), (0o755, 0o644))
        for bibliotheques, paquet in ((["/lib/libreadline.so.8"], "libreadline8t64"), (["/lib/x.so"], None),
                                      (["${sys.real_prefix}/lib-dynload/readline.cpython-312.so"], "libffi8"), ([], "libffi8")):
            with self.subTest(bibliotheques=bibliotheques), self.assertRaises(publication.Erreur):
                archiver(*bibliotheques, paquet=paquet)

    def test_exe_perime(self):
        self.recuperer()
        self.creer_projet(publication.EXE)
        for modifie in ("soustitres2000.py", "interface/fenetre.py"):
            os.utime(self.dossier / publication.EXE, (11 * 10**8, 11 * 10**8))
            os.utime(self.dossier / modifie, (12 * 10**8, 12 * 10**8))
            with self.subTest(modifie=modifie), self.assertRaisesRegex(publication.Erreur, "recompilez"):
                publication.creer_archive("test")
            os.utime(self.dossier / modifie, (10**9, 10**9))


if __name__ == "__main__":
    unittest.main()
