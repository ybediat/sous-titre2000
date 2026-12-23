"""Les quelques icônes du lecteur, dessinées à la taille de l'écran."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF

from .theme import couleur

COTE = 18


def icone(nom, teinte="encre"):
    image = QPixmap(COTE * 3, COTE * 3)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(3, 3)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(couleur(teinte))

    def forme(*points):
        p.drawPolygon(QPolygonF([QPointF(*q) for q in points]))

    def traits(epaisseur, *segments):
        p.setPen(QPen(couleur(teinte), epaisseur, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for a, b, c, d in segments:
            p.drawLine(QPointF(a, b), QPointF(c, d))
    if nom == "lire":
        forme((4, 1), (4, 17), (16, 9))
    elif nom == "pause":
        p.drawRect(QRectF(4, 2, 4, 14))
        p.drawRect(QRectF(11, 2, 4, 14))
    elif nom == "avant":        # image précédente
        forme((14, 2), (14, 16), (5, 9))
        p.drawRect(QRectF(2, 2, 2, 14))
    elif nom == "apres":
        forme((4, 2), (4, 16), (13, 9))
        p.drawRect(QRectF(14, 2, 2, 14))
    elif nom in ("son", "muet"):
        forme((1, 6), (5, 6), (10, 2), (10, 16), (5, 12), (1, 12))
        if nom == "muet":
            traits(2, (13, 6.5, 17, 11.5), (17, 6.5, 13, 11.5))
        else:
            traits(2, (13, 6, 13, 12), (16, 4, 16, 14))
    elif nom in ("plus", "moins"):
        traits(2.4, (3, 9, 15, 9), *([(9, 3, 9, 15)] if nom == "plus" else []))
    p.end()
    image.setDevicePixelRatio(3)
    return QIcon(image)


def poser(bouton, nom, teinte="encre"):
    bouton.setIcon(icone(nom, teinte))
    bouton.setIconSize(QSize(COTE, COTE))
