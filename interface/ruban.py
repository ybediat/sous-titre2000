"""Le ruban (image, son, sous-titres qui défilent sous la tête de lecture) et la carte du film entier."""

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from recalage import format_temps

from .theme import couleur, police

HAUT_REGLE, HAUT_IMAGE, HAUT_SON, HAUT_TEXTE = 26, 48, 76, 56
ZOOM_MIN, ZOOM_MAX = 8.0, 240.0         # pixels par seconde
AIMANT = 0.3                            # secondes : le début de voix attire la réplique glissée
IMAGE, SON = "image", "son"


@dataclass
class Rangee:
    """Une piste de sous-titres du ruban."""
    cle: str                # chemin du SRT
    session: object         # SessionRecalage (heures d'affichage comprises)
    guide: bool             # déjà en phase


def heure_courte(t):
    """« 12:40 », « 1:02:05 »."""
    h, reste = divmod(int(max(0, t)), 3600)
    m, s = divmod(reste, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Ruban(QWidget):
    choisie = Signal(str)               # piste cliquée
    replique = Signal(int)              # réplique de la piste en cours, cliquée sans la déplacer
    deplacee = Signal(int, float, bool) # réplique lâchée à une nouvelle heure ; vrai : calée sur la voix
    glisse = Signal()                   # le recalage change pendant qu'on glisse
    aller = Signal(float)               # déplacer la tête de lecture
    refus = Signal(str)

    def __init__(self, vignettes):
        super().__init__()
        self.vignettes = vignettes
        vignettes.prete.connect(self.update)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Glissez pour avancer ou reculer. Ctrl + molette : zoom")
        self.video, self.duree, self.t = None, 0.0, 0.0
        self.onde = None
        self.message_son = ""
        self.rangees = []
        self.selection = None
        self.editable = False           # la piste choisie est en cours de recalage
        self.cible = None               # réplique à placer
        self.cache_apres = None         # heure après laquelle rien ne doit être dévoilé
        self.echelle = 60.0
        self._prise = None

    # --- Géométrie ---
    def hauteurs(self):
        return [(IMAGE, HAUT_IMAGE), (SON, HAUT_SON), *((r.cle, HAUT_TEXTE) for r in self.rangees)]

    def sizeHint(self):
        return QSize(600, HAUT_REGLE + sum(h for _, h in self.hauteurs()))

    def refaire(self):
        self.setFixedHeight(self.sizeHint().height())
        self.update()

    def x(self, t):
        return self.width() / 2 + (t - self.t) * self.echelle

    def temps(self, x):
        return self.t + (x - self.width() / 2) / self.echelle

    def rangee(self, cle=None):
        return next((r for r in self.rangees if r.cle == (cle or self.selection)), None)

    def zoomer(self, facteur):
        self.echelle = max(ZOOM_MIN, min(ZOOM_MAX, self.echelle * facteur))
        self.update()

    # --- Dessin ---
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        large = self.width()
        t0, t1 = self.temps(0), self.temps(large)
        p.fillRect(self.rect(), couleur("fond"))
        self._regle(p, t0, t1)
        y = HAUT_REGLE
        for cle, h in self.hauteurs():
            p.save()
            p.setClipRect(0, y, large, h)
            if cle == IMAGE:
                self._images(p, y, h, t0, t1)
            elif cle == SON:
                self._son(p, y, h, t0, t1)
            else:
                self._textes(p, self.rangee(cle), y, h, t0, t1)
            p.restore()
            y += h
            p.fillRect(0, y - 1, large, 1, couleur("trait"))
        # Tête de lecture, toujours au centre
        c = large / 2
        p.fillRect(QRectF(c - 1, 0, 2, self.height()), couleur("encre"))
        p.setBrush(couleur("encre"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(c - 8, 0), QPointF(c + 8, 0), QPointF(c, 11)]))

    def _regle(self, p, t0, t1):
        p.setFont(police(13))
        p.setPen(couleur("doux"))
        pas = next((n for n in (1, 2, 5, 10, 15, 30, 60) if n * self.echelle >= 70), 120)
        k = max(0, int(t0 // pas))
        while k * pas <= t1:
            x = self.x(k * pas)
            p.fillRect(QRectF(x, 18, 1, 8), couleur("doux"))
            p.drawText(QPointF(x + 5, 18), heure_courte(k * pas))
            k += 1

    def _images(self, p, y, h, t0, t1):
        if not self.video:
            return self._mot(p, y, h, "Pas de vidéo")
        large_image = (h - 3) * 16 / 9
        pas = next((n for n in (1, 2, 5, 10, 20, 30, 60) if n * self.echelle >= large_image), 60)
        k = max(0, int(t0 // pas))
        while k * pas <= t1 and k * pas < (self.duree or 1e9):
            t = k * pas
            case = QRectF(self.x(t), y + 1, min(large_image, pas * self.echelle) - 2, h - 3)
            image = None if self._masque(t) else self.vignettes.image(self.video, t)
            if image is None:
                p.fillRect(case, couleur("champ"))
            else:       # l'image entière, sans la déformer (film en cinémascope, vidéo verticale)
                e = min(case.width() / image.width(), case.height() / image.height())
                l, ht = image.width() * e, image.height() * e
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.fillRect(case, couleur("velours"))
                p.drawPixmap(QRectF(case.x() + (case.width() - l) / 2, case.y() + (case.height() - ht) / 2, l, ht),
                             image, QRectF(image.rect()))
            k += 1

    def _son(self, p, y, h, t0, t1):
        if self.onde is None or not self.onde.valeurs:
            return self._mot(p, y, h, self.message_son)
        valeurs, n = self.onde.valeurs, len(self.onde.valeurs)
        milieu, demi = y + h / 2, h / 2 - 5
        pas = max(1, round(300 / self.echelle))     # un trait tous les 3 pixels, toujours aux mêmes heures
        teinte = couleur("onde")
        for k in range(max(0, int(t0 * 100) // pas * pas), min(n, int(t1 * 100) + pas), pas):
            v = max(valeurs[k:k + pas])
            a = max(1.0, max(0, v - 30) / 60 * demi)    # sous −60 dB, ce n'est que du souffle
            p.fillRect(QRectF(self.x(k / 100), milieu - a, 2, a * 2), teinte)
        if not self.onde.complete and n / 100 < t1:
            self._mot(p, y, h, "Lecture du son…", max(14, self.x(n / 100) + 14))

    def _mot(self, p, y, h, texte, x=14):
        p.setFont(police(14))
        p.setPen(couleur("doux"))
        p.drawText(QRectF(x, y, self.width(), h), Qt.AlignmentFlag.AlignVCenter, texte)

    def _masque(self, t):
        return self.cache_apres is not None and t > self.cache_apres

    def _textes(self, p, r, y, h, t0, t1):
        s, actif = r.session, r.cle == self.selection
        if actif:
            p.fillRect(0, y, self.width(), h, couleur("champ"))
        fond, encre = (("accent", "sur_accent") if actif else ("guide", "sur_guide") if r.guide
                       else ("champ2", "encre"))
        p.setFont(police(14, QFont.Weight.DemiBold))
        for i in s.visibles(t0, t1):
            x, large = self.x(s.debut(i)), max(5.0, (s.fin_de(i) - s.debut(i)) * self.echelle - 2)
            boite = QRectF(x, y + 7, large, h - 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(couleur(fond))
            p.drawRoundedRect(boite, 5, 5)
            if actif and self.editable and i == self.cible:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(couleur("encre"), 3))
                p.drawRoundedRect(boite.adjusted(-2, -2, 2, 2), 7, 7)
            if large > 24:
                # Texte gardé visible quand le début de la réplique est sorti à gauche
                gauche = max(x, min(0, x + large - 80))
                p.setPen(couleur(encre))
                place = QRectF(gauche + 7, y + 8, x + large - gauche - 10, h - 17)
                mots = "· · ·" if self._masque(s.debut(i)) else s.textes[i]
                # Trop long pour la boîte : on montre le début plutôt que le milieu
                trop = p.boundingRect(place, Qt.TextFlag.TextWordWrap, mots).height() > place.height()
                p.setClipRect(place.intersected(QRectF(0, y, self.width(), h)))
                p.drawText(place, (Qt.AlignmentFlag.AlignTop if trop else Qt.AlignmentFlag.AlignVCenter)
                           | Qt.TextFlag.TextWordWrap, mots)
                p.setClipRect(0, y, self.width(), h)
            if actif and i in s.reperes:
                p.setPen(QPen(couleur("fond"), 2))
                p.setBrush(couleur("encre"))
                p.drawEllipse(QPointF(x, y + 8), 6.5, 6.5)

    # --- Souris ---
    def _sous(self, pos):
        """(piste, réplique de la piste en cours) sous la souris."""
        y = HAUT_REGLE
        for cle, h in self.hauteurs():
            if y <= pos.y() < y + h:
                if cle == self.selection and self.editable:
                    s, t = self.rangee().session, self.temps(pos.x())
                    marge = 4 / self.echelle
                    return cle, next((i for i in s.visibles(t - marge, t + marge)), None)
                return cle, None
            y += h
        return None, None

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(ev)
        cle, i = self._sous(ev.position())
        self._prise = {"x": ev.position().x(), "t": self.t, "cle": cle, "i": i, "bouge": False, "voix": False}
        if i is not None:
            s = self.rangee().session
            self._prise |= {"depart": s.debut(i), "avant": dict(s.reperes), "refus": False}
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        ev.ignore()         # l'établi reprend le clavier

    def mouseMoveEvent(self, ev):
        g = self._prise
        if g is None:
            i = self._sous(ev.position())[1]
            self.setCursor(Qt.CursorShape.SizeHorCursor if i is not None else Qt.CursorShape.OpenHandCursor)
            return
        dx = ev.position().x() - g["x"]
        g["bouge"] = g["bouge"] or abs(dx) > 4
        if not g["bouge"]:
            return
        if g["i"] is None:
            self.aller.emit(g["t"] - dx / self.echelle)
            return
        t = max(0.0, g["depart"] + dx / self.echelle)
        voix = self.onde.debut_proche(t, AIMANT) if self.onde is not None and self.onde.valeurs else None
        s = self.rangee().session
        s.remettre(g["avant"])
        g["refus"] = s.contredit(g["i"], t if voix is None else voix)
        if not g["refus"]:
            g["voix"] = voix is not None
            s.poser(g["i"], t if voix is None else voix)
        self.glisse.emit()
        self.update()

    def mouseReleaseEvent(self, ev):
        g, self._prise = self._prise, None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if g is None:
            return
        if not g["bouge"]:
            if g["i"] is not None:
                self.replique.emit(g["i"])
            elif g["cle"] is not None and g["cle"] != self.selection:
                self.choisie.emit(g["cle"])
        elif g["i"] is not None:
            s = self.rangee().session
            if g["refus"] or g["i"] not in s.reperes:
                s.remettre(g["avant"])
                self.refus.emit("Ce repère contredit les autres : deux répliques seraient inversées.")
                self.glisse.emit()
            else:
                self.deplacee.emit(g["i"], s.reperes[g["i"]], g["voix"])
        self.update()

    def wheelEvent(self, ev):
        d = ev.angleDelta().y() or ev.angleDelta().x()
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoomer(1.2 ** (d / 120))
        else:
            self.aller.emit(self.t - d / 120 * 75 / self.echelle)
        ev.accept()


class Carte(QWidget):
    """Le film entier sur une ligne : où l'on est, les répliques conseillées, les repères posés."""
    aller = Signal(float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.duree, self.t = 0.0, 0.0
        self.cache_apres = None
        self.conseils, self.reperes = [], []

    def _x(self, t):
        return 8 + (self.width() - 16) * max(0.0, min(1.0, t / self.duree if self.duree else 0))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(couleur("champ2"))
        p.drawRoundedRect(QRectF(8, 8, self.width() - 16, 10), 5, 5)
        if self.cache_apres is not None and self.duree:
            x = self._x(self.cache_apres)
            p.setBrush(couleur("velours"))
            p.drawRoundedRect(QRectF(x, 3, self.width() - 8 - x, 20), 5, 5)
            p.setFont(police(13))
            p.setPen(couleur("sur_velours"))
            p.drawText(QRectF(x, 3, self.width() - 8 - x, 20), Qt.AlignmentFlag.AlignCenter, "fin du film cachée")
        for t in self.conseils:
            p.setPen(QPen(couleur("accent"), 2))
            p.setBrush(couleur("fond"))
            p.drawEllipse(QPointF(self._x(t), 13), 5, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(couleur("accent"))
        for t in self.reperes:
            p.drawEllipse(QPointF(self._x(t), 13), 6, 6)
        p.setBrush(couleur("encre"))
        p.drawRoundedRect(QRectF(self._x(self.t) - 2, 1, 4, 24), 2, 2)

    def _vers(self, ev):
        if self.duree:
            self.aller.emit(max(0.0, min(1.0, (ev.position().x() - 8) / max(1, self.width() - 16))) * self.duree)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._vers(ev)
        ev.ignore()

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self._vers(ev)
        elif self.duree:
            self.setToolTip(format_temps((ev.position().x() - 8) / max(1, self.width() - 16) * self.duree)[:8])


class Courbe(QWidget):
    """Décalage appliqué du début à la fin du film : plate si la vitesse est la même."""

    def __init__(self, session, ecart_lisible):
        super().__init__()
        self.s, self.lisible = session, ecart_lisible
        self.setFixedHeight(96)

    def paintEvent(self, _):
        s, p = self.s, QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fin = max(s.fin, 1)
        points = [(s.debuts[i], t - s.debuts[i]) for i, t in s.reperes.items()]
        valeurs = [0.0, s.ecart(0), s.ecart(fin), *(e for _, e in points)]
        bas, haut = min(valeurs), max(valeurs)
        etendue = (haut - bas) or 1

        def xy(t, e):
            return QPointF(8 + t / fin * (self.width() - 16), 24 + (haut - e) / etendue * 46)
        p.setPen(QPen(couleur("trait"), 2))
        p.drawLine(xy(0, 0), xy(fin, 0))
        p.setPen(QPen(couleur("accent"), 3))
        p.drawLine(xy(0, s.ecart(0)), xy(fin, s.ecart(fin)))
        p.setBrush(couleur("fond"))
        for t, e in points:
            p.drawEllipse(xy(t, e), 5, 5)
        p.setFont(police(13))
        p.setPen(couleur("encre"))
        for t, cote in ((0, Qt.AlignmentFlag.AlignLeft), (fin, Qt.AlignmentFlag.AlignRight)):
            y = xy(t, s.ecart(t)).y()
            y = y - 26 if y > 42 else y + 9
            p.drawText(QRectF(8, y, self.width() - 16, 18), cote, self.lisible(s.ecart(t)))
