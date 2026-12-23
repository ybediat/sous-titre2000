"""Choix multiple en puces ; les options trop nombreuses (sous-titres de YouTube) passent dans un menu « Autres… »."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from .outils_ui import bouton, en_flot, vider


class Puces(QWidget):
    change = Signal()

    def __init__(self, options, coches=(), visibles=8):
        super().__init__()
        self.options = list(options)        # [(valeur, nom)]
        self.coches = set(coches)
        # Celles cochées d'office restent toujours à l'écran
        self.visibles = [v for k, (v, _) in enumerate(self.options) if k < visibles or v in self.coches]
        self.d = QVBoxLayout(self)
        self.d.setContentsMargins(0, 0, 0, 0)
        self._refaire()

    def choisis(self):
        return [v for v, _ in self.options if v in self.coches]

    def basculer(self, valeur):
        self.coches ^= {valeur}
        if valeur not in self.visibles:
            self.visibles.append(valeur)
            self._refaire()
        self.change.emit()

    def _refaire(self):
        vider(self.d)
        elements = [bouton(nom, lambda v=v: self.basculer(v), "puce", cochable=True, coche=v in self.coches)
                    for v, nom in self.options if v in self.visibles]
        reste = [(v, nom) for v, nom in self.options if v not in self.visibles]
        if reste:
            autres = bouton(f"Autres ({len(reste)})…", None, "puce")
            menu = QMenu(autres)
            menu.setStyleSheet("QMenu { menu-scrollable: 1; }")
            for v, nom in reste:
                menu.addAction(nom, lambda v=v: self.basculer(v))
            autres.clicked.connect(lambda: menu.exec(autres.mapToGlobal(autres.rect().bottomLeft())))
            elements.append(autres)
        self.d.addWidget(en_flot(*elements))
