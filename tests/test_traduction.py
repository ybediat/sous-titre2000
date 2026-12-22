"""Balises (italique…) autour et à l'intérieur des répliques."""

import unittest

from tests import AvecDossier       # noqa: F401 (rend les modules de l'application accessibles)
from traduction import analyser_balises, remettre_fragments


class Balises(unittest.TestCase):
    def traduire(self, texte, traduit, mots):
        debut, _, fin, fragments = analyser_balises(texte)
        return debut + remettre_fragments(traduit, fragments, mots) + fin

    def test_autour(self):
        self.assertEqual(self.traduire("<i>Hello you</i>", "Bonjour toi", {}), "<i>Bonjour toi</i>")
        self.assertEqual(self.traduire("{\\an8}<i>Hello</i>", "Bonjour", {}), "{\\an8}<i>Bonjour</i>")

    def test_au_milieu(self):
        self.assertEqual(self.traduire("I <i>really</i> like it", "J'aime vraiment ça", {"really": "vraiment"}),
                         "J'aime <i>vraiment</i> ça")

    def test_mot_introuvable(self):     # mieux vaut perdre l'italique que le mettre au hasard
        self.assertEqual(self.traduire("I <i>do</i> care", "Ça compte pour moi", {"do": "faire"}), "Ça compte pour moi")

    def test_signes_mathematiques(self):
        self.assertEqual(analyser_balises("1 < 2 et 3 > 2")[1], "1 < 2 et 3 > 2")
