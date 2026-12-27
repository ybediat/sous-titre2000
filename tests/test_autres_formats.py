"""VTT et ASS convertis en SRT."""

import unittest

from autres_formats import convertir_en_srt, lire_autre_format
from tests import AvecDossier

ENTETE_ASS = """[Script Info]
PlayResY: 720

[V4+ Styles]
Format: Name, Fontname, Bold, Italic, Underline, Alignment
Style: Default,Arial,-1,0,0,2
Style: Pensée,Arial,0,-1,0,2
Style: Haut,Arial,0,0,0,8

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def dialogue(texte, debut="0:00:10.00", fin="0:00:12.50", style="Default", effet=""):
    return f"Dialogue: 0,{debut},{fin},{style},,0,0,0,{effet},{texte}\n"


class Formats(AvecDossier):
    def lire(self, nom, contenu):
        return [(s.start.ordinal, s.end.ordinal, s.text) for s in lire_autre_format(self.creer(nom, contenu=contenu))]

    def ass(self, *dialogues):
        return self.lire("a.ass", ENTETE_ASS + "".join(dialogues))


class Vtt(Formats):
    def test_courant(self):
        self.assertEqual(self.lire("a.vtt", """WEBVTT - Film

STYLE
::cue { color: yellow }

NOTE une note

intro
00:01.500 --> 00:03.000 align:center line:10%
<v Anna><i.fort>Salut</i> &amp; bienvenue</v>

01:00:00.000 --> 01:00:02.000 line:90%
<c.jaune>Une</c>
deux
"""), [(1500, 3000, r"{\an8}<i>Salut</i> & bienvenue"), (3600000, 3602000, "Une\ndeux")])

    def test_youtube_automatique(self):
        self.assertEqual(self.lire("a.vtt", """WEBVTT
Kind: captions

00:00:00.000 --> 00:00:02.000 align:start position:0%
 
bonjour<00:00:00.500><c> à</c><00:00:01.000><c> tous</c>

00:00:02.000 --> 00:00:02.010 align:start position:0%
bonjour à tous
 

00:00:02.010 --> 00:00:04.000 align:start position:0%
bonjour à tous
et<00:00:02.500><c> bienvenue</c>

00:00:04.000 --> 00:00:04.010 align:start position:0%
et bienvenue
 
"""), [(0, 2000, "bonjour à tous"), (2010, 4000, "et bienvenue")])


class Ass(Formats):
    def test_courant(self):
        self.assertEqual(self.ass(
            dialogue(r"{\be1\blur2}Bonjour, toi,\Net {\i1}vous{\i0} aussi.", fin="0:00:12.50"),
            dialogue("Je rêve.", "0:00:20.00", "0:00:22.00", "Pensée"),
            dialogue("PARIS", "0:00:30.00", "0:00:32.00", "Haut"),
            dialogue(r"{\pos(100,50)}Affiche", "0:00:40.00", "0:00:42.00"),
            "Comment: 0,0:00:50.00,0:00:52.00,Default,,0,0,0,,Note de l'auteur\n"),
            [(10000, 12500, "Bonjour, toi,\net <i>vous</i> aussi."), (20000, 22000, "<i>Je rêve.</i>"),
             (30000, 32000, r"{\an8}PARIS"), (40000, 42000, r"{\an8}Affiche")])

    def test_dessins_calques_karaoke(self):
        self.assertEqual(self.ass(
            dialogue(r"{\p1}m 0 0 l 100 0 100 100{\p0}"), dialogue("Panneau"), dialogue(r"{\bord5}Panneau"),
            dialogue("Panneau", "0:00:12.50", "0:00:14.00"), dialogue("la", effet="fx")),
            [(10000, 14000, "Panneau")])

    def test_ssa(self):
        contenu = ("[V4 Styles]\nFormat: Name, Italic, Alignment\nStyle: Default,0,2\nStyle: Haut,0,6\n[Events]\n"
                   "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                   "Dialogue: Marked=0,0:00:01.00,0:00:03.00,*Default,,0,0,0,,Bas\n"
                   "Dialogue: Marked=0,0:00:05.00,0:00:07.00,Haut,,0,0,0,,Haut\n")
        self.assertEqual(self.lire("a.ssa", contenu), [(1000, 3000, "Bas"), (5000, 7000, r"{\an8}Haut")])


class Conversion(Formats):
    def test_noms_et_doublons(self):
        ass = self.creer("Film.eng.ass", contenu=ENTETE_ASS + dialogue("Bonjour."))
        original = ass.read_bytes()
        srt = self.creer("Film.en.srt", contenu="le mien")
        sortie, _ = convertir_en_srt(ass)
        self.assertEqual((sortie.name, srt.read_text(encoding="utf-8")), ("Film.en.2.srt", "le mien"))
        self.assertEqual(convertir_en_srt(ass)[0], sortie)          # déjà fait : pas de troisième fichier
        self.assertEqual(ass.read_bytes(), original)

    def test_encodages(self):
        contenu = ENTETE_ASS + dialogue("Où ça ?")
        for encodage in ("utf-16", "cp1252", "utf-8-sig"):
            f = self.dossier / "a.ass"
            f.write_bytes(contenu.encode(encodage))
            self.assertEqual(lire_autre_format(f)[0].text, "Où ça ?")

    def test_illisible(self):
        with self.assertRaises(ValueError):
            convertir_en_srt(self.creer("a.vtt", contenu="WEBVTT\n"))
        self.assertEqual(list(self.dossier.glob("*.srt")), [])


if __name__ == "__main__":
    unittest.main()
