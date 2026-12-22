"""Apparence : couleurs, polices, style ttk (coins arrondis, icônes dessinées au démarrage),
infobulles et liste déroulante à cases à cocher."""

import base64
import math
import struct
import zlib
import tkinter as tk
from tkinter import ttk

from commun import EVENEMENTS_MOLETTE, police, sens_molette

# === THÈME ===
C = {
    "bg": "#f3f4f6",
    "carte": "#ffffff",
    "bordure": "#e2e5ea",
    "texte": "#1f2328",
    "muet": "#6b7280",
    "accent": "#2563eb",
    "accent_survol": "#1d4ed8",
    "accent_doux": "#e8efff",
    "secondaire": "#e9ecf1",
    "secondaire_survol": "#dde1e8",
    "succes": "#15803d",
    "danger": "#b91c1c",
    "alerte": "#b45309",
    "bordure_forte": "#c4cad3",   # bord d'un champ survolé, case à cocher vide
    "icone_grise": "#a3aab5",     # icône d'un bouton désactivé
}

# Familles choisies selon le système dans commun.py (Segoe UI sous Windows, DejaVu sous Linux)
POLICE = police(10)

POLICE_GRAS = police(10, demi_gras=True)

POLICE_PETITE = police(9)

POLICE_TITRE = police(16, demi_gras=True)

POLICE_SOUS_TITRE = police(13)


# =====================================================================
# Thème ttk
# =====================================================================
# --- Images du thème : coins arrondis, cases à cocher, icônes ---
# Tk ne sait ni arrondir un cadre ni lisser un trait : on dessine nous-mêmes ces petites images
# (lissées, avec transparence) à la taille de l'écran (100 %, 125 %, 150 %…), et ttk les étire.
# Chaque forme est décrite par sa « distance signée » (négative dedans, positive dehors) : un pixel
# est couvert à 0,5 − distance, ce qui donne des bords nets et lissés sans suréchantillonner.
# Pas de Pillow : un PNG se fabrique en quelques lignes avec zlib.

def _png(largeur, hauteur, lignes):
    """Lignes d'octets RGBA -> fichier PNG."""
    brut = b"".join(b"\x00" + ligne for ligne in lignes)

    def bloc(nature, donnees):
        return (struct.pack(">I", len(donnees)) + nature + donnees
                + struct.pack(">I", zlib.crc32(nature + donnees) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", largeur, hauteur, 8, 6, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(brut, 6)) + bloc(b"IEND", b""))


def _rvb(couleur):
    return tuple(int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5))


class Toile:
    """Petite image RGBA sur laquelle on peint des formes lissées, l'une par-dessus l'autre."""

    def __init__(self, largeur, hauteur, fond=None):
        """fond : couleur de départ (opaque). Une image opaque se dessine bien plus vite qu'une
        image transparente (pas de mélange pixel par pixel) : les images du thème partent de la
        couleur sur laquelle elles seront posées, et seules les petites icônes restent transparentes."""
        self.l, self.h = largeur, hauteur
        self.px = [(*_rvb(fond), 1.0) if fond else (0.0, 0.0, 0.0, 0.0)] * (largeur * hauteur)
        self.taille = (largeur, hauteur)    # taille finale, plus grande si l'image est « élargie »

    def peindre(self, distance, couleur):
        r, v, b = _rvb(couleur)
        px, l = self.px, self.l
        for y in range(self.h):
            for x in range(l):
                a = 0.5 - distance(x + 0.5, y + 0.5)
                if a <= 0:
                    continue
                a = min(a, 1.0)
                r0, v0, b0, a0 = px[y * l + x]
                a1 = a + a0 * (1 - a)
                k = a0 * (1 - a)
                px[y * l + x] = ((r * a + r0 * k) / a1, (v * a + v0 * k) / a1, (b * a + b0 * k) / a1, a1)
        return self

    def elargie(self, largeur=None, hauteur=None):
        """Même image agrandie en recopiant sa colonne et sa ligne du milieu (là où elle est unie).
        Indispensable : ttk répète le milieu d'une image en carreaux pour la remplir, et des
        carreaux de 4 pixels ramaient terriblement (2,6 s pour dessiner UNE carte, mesuré le
        01/12/2026) ; avec un milieu de 128 pixels, 0,01 s."""
        # On ne recopie qu'à la fabrication du PNG, en octets (rapide) : on ne peint plus ensuite
        self.taille = (max(largeur or self.l, self.l), max(hauteur or self.h, self.h))
        return self

    def png(self):
        (largeur, hauteur), pas = self.taille, self.l * 4
        octets = bytes(round(c * 255) for p in self.px for c in p)
        cx, cy = self.l // 2 * 4, self.h // 2
        lignes = []
        for y in range(self.h):
            ligne = octets[y * pas:(y + 1) * pas]
            lignes.append(ligne[:cx] + ligne[cx:cx + 4] * (largeur - self.l + 1) + ligne[cx + 4:])
        lignes = lignes[:cy] + [lignes[cy]] * (hauteur - self.h + 1) + lignes[cy + 1:]
        return _png(largeur, hauteur, lignes)

    def photo(self):
        img = tk.PhotoImage(data=base64.b64encode(self.png()))
        _IMAGES.append(img)     # sans référence gardée, Tk effacerait l'image
        return img


_IMAGES = []

# Taille (pixels) des images étirées du thème, selon ce qu'elles remplissent : ttk les répète
# en carreaux, et moins il y a de carreaux, plus c'est fluide (voir Toile.elargie)
GRANDE, LARGE, BASSE = 1200, 900, 80


def d_rect(x0, y0, x1, y1, r=0.0):
    """Rectangle aux coins arrondis de rayon r."""
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hx, hy = (x1 - x0) / 2 - r, (y1 - y0) / 2 - r

    def f(x, y):
        qx, qy = abs(x - cx) - hx, abs(y - cy) - hy
        return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r
    return f


def _dist_segment(x, y, ax, ay, bx, by):
    ex, ey, wx, wy = bx - ax, by - ay, x - ax, y - ay
    t = max(0.0, min(1.0, (wx * ex + wy * ey) / ((ex * ex + ey * ey) or 1)))
    return math.hypot(wx - ex * t, wy - ey * t)


def d_trait(points, epaisseur, ferme=False):
    """Ligne brisée aux bouts et aux angles arrondis."""
    segs = list(zip(points, points[1:] + (points[:1] if ferme else [])))
    return lambda x, y: min(_dist_segment(x, y, *a, *b) for a, b in segs) - epaisseur / 2


def d_polygone(points):
    def f(x, y):
        d, signe, j = float("inf"), 1, len(points) - 1
        for i, (xi, yi) in enumerate(points):
            xj, yj = points[j]
            d = min(d, _dist_segment(x, y, xi, yi, xj, yj))
            if (yi <= y) != (yj <= y) and x < xi + (y - yi) * (xj - xi) / (yj - yi):
                signe = -signe      # chaque bord croisé fait passer de dehors à dedans
            j = i
        return d * signe
    return f


def d_anneau(cx, cy, r, epaisseur):
    return lambda x, y: abs(math.hypot(x - cx, y - cy) - r) - epaisseur / 2


def d_disque(cx, cy, r):
    return lambda x, y: math.hypot(x - cx, y - cy) - r


def d_contour(forme, epaisseur):
    """Contour d'une forme pleine, tracé vers l'intérieur."""
    return lambda x, y: abs(forme(x, y) + epaisseur / 2) - epaisseur / 2


def d_union(*formes):
    return lambda x, y: min(f(x, y) for f in formes)


def _forme_icone(nom, k):
    """Icônes au trait (grille de 16 × 16, k = pixels par unité), façon Fluent / Lucide."""
    def P(*v):
        return [(v[i] * k, v[i + 1] * k) for i in range(0, len(v), 2)]
    ep = 1.6 * k
    if nom == "chevron_g":
        return d_trait(P(10, 3.5, 5.5, 8, 10, 12.5), ep)
    if nom == "chevron_d":
        return d_trait(P(6, 3.5, 10.5, 8, 6, 12.5), ep)
    if nom == "chevron_b":
        return d_trait(P(4, 6, 8, 10, 12, 6), ep)
    if nom == "coche":
        return d_trait(P(3, 8.5, 6.5, 12, 13, 4.5), ep * 1.15)
    if nom == "plus":
        return d_union(d_trait(P(8, 3, 8, 13), ep), d_trait(P(3, 8, 13, 8), ep))
    if nom == "stop":
        return d_rect(4 * k, 4 * k, 12 * k, 12 * k, 1.5 * k)
    if nom == "lecture":
        return lambda x, y: d_polygone(P(5, 3.8, 5, 12.2, 12, 8))(x, y) - 0.7 * k
    if nom == "lecture_pause":
        return d_union(lambda x, y: d_polygone(P(2.2, 4.2, 2.2, 11.8, 7.8, 8))(x, y) - 0.6 * k,
                       d_rect(10 * k, 4 * k, 11.8 * k, 12 * k, 0.6 * k),
                       d_rect(13.2 * k, 4 * k, 15 * k, 12 * k, 0.6 * k))
    if nom == "film":
        return d_union(d_contour(d_rect(1.5 * k, 3 * k, 14.5 * k, 13 * k, 2.2 * k), 1.4 * k),
                       lambda x, y: d_polygone(P(6.6, 5.9, 6.6, 10.1, 10.2, 8))(x, y) - 0.4 * k)
    if nom == "dossier":
        return d_trait(P(2, 4, 6.2, 4, 7.7, 5.7, 14, 5.7, 14, 12.6, 2, 12.6), ep, ferme=True)
    if nom == "telecharger":
        return d_union(d_trait(P(8, 2.5, 8, 10), ep), d_trait(P(4.5, 6.8, 8, 10.3, 11.5, 6.8), ep),
                       d_trait(P(3, 13.4, 13, 13.4), ep))
    if nom == "info":
        return d_union(d_anneau(8 * k, 8 * k, 6.3 * k, 1.4 * k), d_disque(8 * k, 5 * k, 1.05 * k),
                       d_trait(P(8, 7.6, 8, 11.4), 1.7 * k))
    if nom == "loupe":
        return d_union(d_anneau(7 * k, 7 * k, 4.3 * k, ep), d_trait(P(10.3, 10.3, 13.6, 13.6), ep))
    raise KeyError(nom)


_ICONES = {}


def icone(nom, couleur, marge=""):
    """Icône 16 × 16 (à l'échelle de l'écran). marge : un peu d'air à droite ("d"), à gauche ("g")
    ou des deux côtés ("gd")."""
    cle = (nom, couleur, marge)
    if cle not in _ICONES:
        k = _ECHELLE[0]
        cote, air = round(16 * k), round(7 * k)
        toile = Toile(cote + air * len(marge), cote)
        forme = _forme_icone(nom, k)
        dx = air if "g" in marge else 0
        _ICONES[cle] = toile.peindre(lambda x, y: forme(x - dx, y), couleur).photo()
    return _ICONES[cle]


_ECHELLE = [1.0]


def poser_icone(bouton, nom, accent=False, cote="left"):
    """Icône devant (ou derrière) le texte d'un bouton ; grisée quand il est désactivé."""
    seule = not str(bouton.cget("text"))
    marge = "" if seule else ("d" if cote == "left" else "g")
    normale = icone(nom, "#ffffff" if accent else C["texte"], marge)
    grisee = icone(nom, C["icone_grise"], marge)
    bouton.configure(image=(normale, "disabled", grisee), compound="image" if seule else cote)
    return bouton


def images_icone_application(tailles=(16, 24, 32, 48, 64, 256)):
    """Icône de l'application : carré bleu arrondi, une touche lecture et deux lignes de
    sous-titres. Renvoie {taille: Toile}."""
    toiles = {}
    for t in tailles:
        toile = Toile(t, t)
        toile.peindre(d_rect(0, 0, t, t, 0.22 * t), C["accent"])
        toile.peindre(lambda x, y, t=t: d_polygone([(0.40 * t, 0.17 * t), (0.40 * t, 0.45 * t),
                                                    (0.65 * t, 0.31 * t)])(x, y) - 0.025 * t, "#ffffff")
        toile.peindre(d_rect(0.17 * t, 0.57 * t, 0.83 * t, 0.68 * t, 0.055 * t), "#ffffff")
        toile.peindre(d_rect(0.30 * t, 0.75 * t, 0.70 * t, 0.86 * t, 0.055 * t), "#ffffff")
        toiles[t] = toile
    return toiles


def fichier_ico(toiles):
    """Fichier .ico (images PNG à l'intérieur, lu par Windows depuis Vista)."""
    pngs = [(t, toile.png()) for t, toile in sorted(toiles.items())]
    entete = struct.pack("<HHH", 0, 1, len(pngs))
    position, entrees = 6 + 16 * len(pngs), b""
    for t, donnees in pngs:
        entrees += struct.pack("<BBBBHHII", t % 256, t % 256, 0, 0, 1, 32, len(donnees), position)
        position += len(donnees)
    return entete + entrees + b"".join(d for _, d in pngs)


class Infobulle:
    """Bulle d'aide qui apparaît au survol d'un widget (après un court délai) et disparaît
    quand la souris s'en va ou qu'on clique."""
    DELAI = 300     # ms

    def __init__(self, widget, texte, largeur=380):
        self.widget, self.texte, self.largeur = widget, texte, largeur
        self.bulle = self.attente = None
        widget.bind("<Enter>", self._prevoir, add="+")
        widget.bind("<Leave>", self.cacher, add="+")
        widget.bind("<ButtonPress>", self.cacher, add="+")

    def _prevoir(self, _event):
        self.cacher()
        self.attente = self.widget.after(self.DELAI, self._montrer)

    def _montrer(self):
        self.attente = None
        w = self.widget
        bulle = self.bulle = tk.Toplevel(w)
        bulle.wm_overrideredirect(True)
        bulle.attributes("-topmost", True)
        tk.Label(bulle, text=self.texte, bg=C["texte"], fg="white", font=POLICE_PETITE, justify="left",
                 wraplength=round(self.largeur * _ECHELLE[0]), padx=10, pady=7).pack()
        # Sous le widget, sans sortir de l'écran
        bulle.update_idletasks()
        x = min(w.winfo_rootx(), w.winfo_screenwidth() - bulle.winfo_reqwidth() - 8)
        y = w.winfo_rooty() + w.winfo_height() + 6
        if y + bulle.winfo_reqheight() > w.winfo_screenheight() - 40:
            y = w.winfo_rooty() - bulle.winfo_reqheight() - 6
        bulle.geometry(f"+{max(0, x)}+{y}")

    def cacher(self, *_):
        if self.attente is not None:
            self.widget.after_cancel(self.attente)
            self.attente = None
        if self.bulle is not None:
            self.bulle.destroy()
            self.bulle = None


def bouton_aide(parent, texte, fond=None):
    """Petit « i » qui montre une aide au survol : l'aide ne prend plus de place à l'écran."""
    fond = fond or C["carte"]
    lbl = tk.Label(parent, image=icone("info", C["muet"]), bg=fond, bd=0, cursor="question_arrow")
    lbl.bind("<Enter>", lambda e: lbl.configure(image=icone("info", C["accent"])), add="+")
    lbl.bind("<Leave>", lambda e: lbl.configure(image=icone("info", C["muet"])), add="+")
    Infobulle(lbl, texte)
    return lbl


def appliquer_theme(root):
    s = ttk.Style(root)
    s.theme_use("clam")
    root.configure(bg=C["bg"])
    root.option_add("*TCombobox*Listbox.font", POLICE)
    root.option_add("*TCombobox*Listbox.selectBackground", C["accent"])
    e = _ECHELLE[0] = root.winfo_fpixels("1i") / 96
    trait = max(1, round(e))        # épaisseur d'un bord : 1 pixel à 100 %, 2 à partir de 150 %

    def cadre(rayon, fond, bord=None, ep=trait, cote=None, autour=C["carte"], taille=(LARGE, BASSE)):
        """Carré arrondi (fond + bord éventuel) posé sur la couleur « autour » ; ttk étire son
        milieu, garde ses coins."""
        cote = cote or 2 * rayon + 6
        toile = Toile(cote, cote, autour)
        if bord:
            toile.peindre(d_rect(0, 0, cote, cote, rayon), bord)
            toile.peindre(d_rect(ep, ep, cote - ep, cote - ep, max(rayon - ep, 0)), fond)
        else:
            toile.peindre(d_rect(0, 0, cote, cote, rayon), fond)
        return toile.elargie(*taille).photo()

    def element(nom, normal, *etats, bord, padding=None, sticky="nswe"):
        # width / height : taille minimale. Sans elles, l'image (élargie, voir GRANDE)
        # imposerait sa taille à chaque bouton
        opts = {"border": bord, "sticky": sticky, "width": 2 * bord + 2, "height": 2 * bord + 2}
        if padding is not None:
            opts["padding"] = padding
        s.element_create(nom, "image", normal, *etats, **opts)

    s.configure(".", background=C["bg"], foreground=C["texte"], font=POLICE,
                bordercolor=C["bordure"], lightcolor=C["bordure"], darkcolor=C["bordure"],
                troughcolor=C["secondaire"], focuscolor=C["accent"])
    s.configure("TFrame", background=C["bg"])
    s.configure("Interne.TFrame", background=C["carte"])

    # --- Cartes : coins arrondis. Leur fond « background » est celui de ce qui les entoure,
    # visible dans les coins (ttk peint ce fond sous l'image).
    r_carte = round(8 * e)
    element("Carte.bord", cadre(r_carte, C["carte"], C["bordure"], taille=(GRANDE, GRANDE)), bord=r_carte + trait, padding=trait)
    element("CarteActive.bord", cadre(r_carte, C["carte"], C["accent"], ep=2 * trait, taille=(GRANDE, GRANDE)),
            bord=r_carte + 2 * trait, padding=2 * trait)
    for nom in ("Carte", "CarteActive"):
        s.layout(f"{nom}.TFrame", [(f"{nom}.bord", {"sticky": "nswe"})])
        s.configure(f"{nom}.TFrame", background=C["carte"])

    # Libellés : fond gris (page) ou blanc (carte)
    s.configure("TLabel", background=C["bg"])
    s.configure("Titre.TLabel", font=POLICE_TITRE)
    s.configure("Muet.TLabel", foreground=C["muet"], font=POLICE_PETITE)
    s.configure("Section.TLabel", font=POLICE_GRAS)
    s.configure("Pastilles.TLabel", foreground=C["accent"], font=police(11))
    s.configure("Statut.TLabel", foreground=C["muet"], font=POLICE_PETITE)
    s.configure("Carte.TLabel", background=C["carte"])
    s.configure("CarteSection.TLabel", background=C["carte"], font=POLICE_GRAS)
    s.configure("CarteTitre.TLabel", background=C["carte"], foreground=C["muet"], font=police(8, demi_gras=True))
    s.configure("CarteTitreActif.TLabel", background=C["carte"], foreground=C["accent"], font=police(8, demi_gras=True))
    s.configure("CarteTexte.TLabel", background=C["carte"], foreground=C["muet"])
    s.configure("CarteTexteActif.TLabel", background=C["carte"], font=POLICE_SOUS_TITRE)

    # --- Boutons plats arrondis. Posés sur une carte (blanc) ; « Page.* » : posés sur le fond gris.
    r_bouton = round(6 * e)

    def coins(couleur):
        # clam change ce fond quand le bouton est survolé ou désactivé : on le fige
        return [(etat, couleur) for etat in ("disabled", "pressed", "active")]

    def bouton(nom, fond, survol, texte, autour=C["carte"]):
        element(f"{nom}.fond", cadre(r_bouton, fond, autour=autour),
                ("disabled", cadre(r_bouton, C["secondaire"], autour=autour)),
                ("pressed", cadre(r_bouton, survol, autour=autour)),
                ("active", cadre(r_bouton, survol, autour=autour)),
                bord=r_bouton + 1, padding=0)
        s.layout(f"{nom}.TButton", [(f"{nom}.fond", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        s.configure(f"{nom}.TButton", background=autour, foreground=texte, padding=(14, 7), font=POLICE)
        s.map(f"{nom}.TButton", foreground=[("disabled", C["muet"])], background=coins(autour))
    bouton("Normal", C["secondaire"], C["secondaire_survol"], C["texte"])
    bouton("Accent", C["accent"], C["accent_survol"], "white")
    bouton("Page.Accent", C["accent"], C["accent_survol"], "white", autour=C["bg"])
    s.layout("TButton", s.layout("Normal.TButton"))
    s.configure("TButton", **s.configure("Normal.TButton"))
    s.map("TButton", foreground=[("disabled", C["muet"])], background=coins(C["carte"]))
    s.configure("Icone.TButton", padding=(9, 7))

    # --- Champs de saisie : bord fin, bleu quand on y écrit ; fond gris quand inactifs
    r_champ = round(5 * e)
    champ = cadre(r_champ, "#ffffff", C["bordure"], taille=(LARGE, 2 * BASSE))
    champ_survol = cadre(r_champ, "#ffffff", C["bordure_forte"])
    champ_actif = cadre(r_champ, "#ffffff", C["accent"])
    champ_inactif = cadre(r_champ, C["bg"], C["bordure"])
    element("Champ.field", champ, ("disabled", champ_inactif), ("focus", champ_actif),
            ("active", champ_survol), bord=r_champ + trait, padding=trait)
    # Même dessin pour un cadre (liste à cocher maison) : « ouvert » = bord bleu
    element("Champ.bord", champ, bord=r_champ + trait, padding=trait)
    element("ChampOuvert.bord", champ_actif, bord=r_champ + trait, padding=trait)
    for nom in ("Champ", "ChampOuvert"):
        s.layout(f"{nom}.TFrame", [(f"{nom}.bord", {"sticky": "nswe"})])
        s.configure(f"{nom}.TFrame", background=C["carte"])

    s.layout("TEntry", [("Champ.field", {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    s.configure("TEntry", background=C["carte"], fieldbackground="white", padding=(8, 5),
                insertcolor=C["texte"])

    # Liste déroulante : la flèche est DANS le champ arrondi
    s.element_create("Chevron.arrow", "image", icone("chevron_b", C["muet"], "gd"),
                     ("disabled", icone("chevron_b", C["icone_grise"], "gd")),
                     ("active", icone("chevron_b", C["accent"], "gd")),
                     ("pressed", icone("chevron_b", C["accent"], "gd")), sticky="")
    s.layout("TCombobox", [("Champ.field", {"sticky": "nswe", "children": [
        ("Chevron.arrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
            ("Combobox.textarea", {"sticky": "nswe"})]})]})])
    s.configure("TCombobox", background=C["carte"], fieldbackground="white", padding=(8, 4))
    s.map("TCombobox", fieldbackground=[("readonly", "white")],
          selectbackground=[("readonly", "white")], selectforeground=[("readonly", C["texte"])],
          foreground=[("disabled", C["muet"])])

    # --- Cases à cocher : carré arrondi, bleu avec une coche blanche quand cochée
    c = round(16 * e)
    air = round(8 * e)          # espace entre la case et son libellé

    def case(fond, bord, coche=None):
        toile = Toile(c + air, c, C["carte"])
        toile.peindre(d_rect(0, 0, c, c, 4 * e), bord)
        if fond != bord:
            toile.peindre(d_rect(trait, trait, c - trait, c - trait, 4 * e - trait), fond)
        if coche:
            toile.peindre(d_trait([(0.27 * c, 0.52 * c), (0.44 * c, 0.69 * c), (0.75 * c, 0.33 * c)],
                                  0.13 * c), coche)
        return toile.photo()
    s.element_create("Case.indicator", "image", case("#ffffff", C["bordure_forte"]),
                     ("disabled", "selected", case(C["secondaire_survol"], C["secondaire_survol"], "#ffffff")),
                     ("disabled", case(C["bg"], C["bordure"])),
                     ("pressed", "selected", case(C["accent_survol"], C["accent_survol"], "#ffffff")),
                     ("active", "selected", case(C["accent_survol"], C["accent_survol"], "#ffffff")),
                     ("selected", case(C["accent"], C["accent"], "#ffffff")),
                     ("active", case(C["accent_doux"], C["accent"])), sticky="")
    s.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Case.indicator", {"side": "left", "sticky": ""}),
        ("Checkbutton.label", {"side": "left", "sticky": "w"})]})])
    for nom in ("Carte.TCheckbutton", "CarteEcarte.TCheckbutton"):
        s.configure(nom, background=C["carte"], padding=(0, 3))
        s.map(nom, background=[("active", C["carte"])])
    s.configure("CarteEcarte.TCheckbutton", foreground=C["muet"])

    # --- Onglets soulignés : texte gris, l'onglet choisi en bleu avec un trait dessous
    ep_onglet = round(3 * e)
    larg = 2 * ep_onglet + 4
    vide = Toile(larg, ep_onglet + 6, C["bg"]).elargie(BASSE * 3, BASSE).photo()
    souligne = Toile(larg, ep_onglet + 6, C["bg"])
    souligne.peindre(d_rect(0, 6, larg, ep_onglet + 6, ep_onglet / 2), C["accent"])
    souligne = souligne.elargie(BASSE * 3, BASSE)
    s.element_create("Onglet.tab", "image", vide, ("selected", souligne.photo()),
                     border=(ep_onglet + 1, 1, ep_onglet + 1, ep_onglet + 1), sticky="nswe", padding=0,
                     width=larg, height=ep_onglet + 6)
    s.layout("TNotebook.Tab", [("Onglet.tab", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    element("Onglets.client", cadre(r_carte, C["carte"], C["bordure"], autour=C["bg"],
                                            taille=(GRANDE, GRANDE)), bord=r_carte + trait)
    s.layout("TNotebook", [("Onglets.client", {"sticky": "nswe"})])
    s.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(0, 0, 0, round(8 * e)))
    s.configure("TNotebook.Tab", padding=(14, 6, 14, 6 + ep_onglet), background=C["bg"],
                foreground=C["muet"], font=POLICE_GRAS)
    s.map("TNotebook.Tab", foreground=[("selected", C["accent"]), ("active", C["texte"])],
          padding=[], expand=[])
    s.configure("Onglet.TFrame", background=C["carte"])

    # --- Tableau : en-têtes blancs, séparés des lignes par un filet
    s.layout("Treeview", [("Treeview.padding", {"sticky": "nswe", "children": [
        ("Treeview.treearea", {"sticky": "nswe"})]})])    # sans cadre carré : la carte autour suffit
    s.configure("Treeview", background="white", fieldbackground="white", rowheight=round(28 * e),
                borderwidth=0)
    s.configure("Treeview.Heading", background=C["carte"], foreground=C["muet"], relief="flat",
                font=police(9, demi_gras=True), padding=(8, 5), borderwidth=0,
                bordercolor=C["bordure"], lightcolor=C["carte"], darkcolor=C["bordure"])
    s.map("Treeview.Heading", background=[("active", C["secondaire"])])
    s.map("Treeview", background=[("selected", C["accent_doux"])], foreground=[("selected", C["texte"])])

    # --- Barres de progression : en pilule
    h = round(6 * e)
    piste = Toile(2 * h, h, C["carte"]).peindre(d_rect(0, 0, 2 * h, h, h / 2), C["secondaire"]).elargie(LARGE).photo()
    plein = Toile(2 * h, h, C["secondaire"]).peindre(d_rect(0, 0, 2 * h, h, h / 2), C["accent"]).elargie(LARGE).photo()
    s.element_create("Pilule.trough", "image", piste, border=(h // 2 + 1, 0), sticky="ew", padding=0,
                     width=2 * h, height=h)
    s.element_create("Pilule.pbar", "image", plein, border=(h // 2 + 1, 0), sticky="nswe", padding=0,
                     width=2 * h, height=h)
    s.layout("Horizontal.TProgressbar", [("Pilule.trough", {"sticky": "nswe", "children": [
        ("Pilule.pbar", {"side": "left", "sticky": "ns"})]})])
    s.configure("Horizontal.TProgressbar", background=C["carte"], thickness=h)

    # --- Barres de défilement : une pilule fine, sans flèches
    lb, eb = round(12 * e), round(6 * e)

    def pouce(couleur):
        return Toile(lb, 2 * lb, "#ffffff").peindre(d_rect((lb - eb) / 2, 2 * e, (lb + eb) / 2, 2 * lb - 2 * e, eb / 2),
                                         couleur).elargie(hauteur=LARGE).photo()
    s.element_create("Defil.thumb", "image", pouce(C["bordure_forte"]),
                     ("pressed", pouce(C["muet"])), ("active", pouce(C["muet"])),
                     border=(0, lb // 2 + 1), sticky="nswe", padding=0, width=lb, height=2 * lb)
    s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Defil.thumb", {"expand": "1", "sticky": "nswe"})]})])
    s.configure("Vertical.TScrollbar", troughcolor="white", background="white", borderwidth=0,
                bordercolor="white", lightcolor="white", darkcolor="white", arrowsize=lb)

    # --- Curseur (position dans la vidéo) : rail fin, poignée ronde
    p = round(16 * e)
    rail = Toile(2 * p, p, C["carte"]).peindre(d_rect(0, p / 2 - 2 * e, 2 * p, p / 2 + 2 * e, 2 * e), C["secondaire_survol"])
    s.element_create("Rail.trough", "image", rail.elargie(LARGE).photo(), border=(p // 2, 0), sticky="ew", padding=0,
                     width=2 * p, height=p)

    def poignee(couleur):
        t = Toile(p, p, C["carte"])
        t.peindre(d_disque(p / 2, p / 2, p / 2), couleur)
        t.peindre(d_disque(p / 2, p / 2, p / 2 - 3 * e), "#ffffff")
        return t.photo()
    s.element_create("Rail.slider", "image", poignee(C["accent"]),
                     ("pressed", poignee(C["accent_survol"])), ("active", poignee(C["accent_survol"])), sticky="")
    s.layout("Horizontal.TScale", [("Rail.trough", {"sticky": "ew", "children": [
        ("Rail.slider", {"side": "left", "sticky": ""})]})])
    s.configure("Horizontal.TScale", background=C["carte"])

    # Icône de la fenêtre (et des fenêtres filles), au lieu de la plume de Tk
    toiles = images_icone_application((16, 32, 48, 64))
    root.iconphoto(True, *(toiles[t].photo() for t in (64, 48, 32, 16)))


class ChoixMultiple(ttk.Frame):
    """Liste déroulante à cases à cocher : un champ d'une ligne (« 2/14 · Français, Allemand »)
    qui ouvre sous lui la liste des choix. L'onglet reste compact même avec 20 langues."""
    LIGNES_VISIBLES = 10

    def __init__(self, parent, vide="Aucun", invite="—", largeur=50, au_changement=None):
        super().__init__(parent, style="Champ.TFrame", padding=2)
        self.vide, self.invite, self.largeur = vide, invite, largeur
        self.au_changement = au_changement
        self.options = []    # [(clé, libellé)]
        self.vars = {}       # clé -> BooleanVar
        self.actif = False
        self.popup = None
        self.lbl = tk.Label(self, bg="white", font=POLICE, anchor="w", padx=6, pady=2, width=largeur)
        self.lbl.pack(side="left", fill="x", expand=True)
        self.fleche = tk.Label(self, bg="white", padx=6)
        self.fleche.pack(side="right")
        for w in (self, self.lbl, self.fleche):
            w.bind("<Button-1>", lambda e: self.basculer())
        # Fenêtre principale déplacée ou réduite : la liste ouverte ne doit pas rester en l'air
        racine = self.winfo_toplevel()
        racine.bind("<Configure>", lambda e: e.widget is racine and self.fermer(), add="+")
        racine.bind("<Unmap>", lambda e: e.widget is racine and self.fermer(), add="+")
        self._resumer()

    def definir(self, options, coches=(), invite=None):
        self.fermer()
        self.options = list(options)
        self.vars = {cle: tk.BooleanVar(value=cle in coches) for cle, _ in self.options}
        if invite is not None:
            self.invite = invite
        self._resumer()

    def choisis(self):
        """Clés cochées, dans l'ordre des options."""
        return [cle for cle, _ in self.options if self.vars[cle].get()]

    def activer(self, oui):
        self.actif = bool(oui and self.options)
        if not self.actif:
            self.fermer()
        self._resumer()

    def _resumer(self):
        if not self.options:
            texte = self.invite
        else:
            libelles = [lib for cle, lib in self.options if self.vars[cle].get()]
            texte = ", ".join(libelles) if libelles else self.vide
            if len(self.options) > 1:
                texte = f"{len(libelles)}/{len(self.options)} · {texte}"
        if len(texte) > self.largeur:
            texte = texte[:self.largeur - 1] + "…"
        self.lbl.configure(text=texte, fg=C["texte"] if self.actif else C["muet"],
                           cursor="hand2" if self.actif else "")
        self.fleche.configure(image=icone("chevron_b", C["accent"] if self.actif else C["icone_grise"]),
                              cursor="hand2" if self.actif else "")
        self.configure(style="ChampOuvert.TFrame" if self.popup else "Champ.TFrame")

    def basculer(self):
        if self.popup is not None:
            self.fermer()
        elif self.actif:
            self.ouvrir()

    def _tout(self, valeur):
        for v in self.vars.values():
            v.set(valeur)
        self._change()

    def _change(self):
        self._resumer()
        if self.au_changement:
            self.au_changement()

    def ouvrir(self):
        top = self.popup = tk.Toplevel(self)
        top.overrideredirect(True)
        top.attributes("-topmost", True)    # jamais cachée derrière la fenêtre principale
        top.configure(bg=C["accent"])
        interieur = tk.Frame(top, bg="white")
        interieur.pack(fill="both", expand=True, padx=1, pady=1)
        if len(self.options) > 2:
            barre = tk.Frame(interieur, bg="white")
            barre.pack(fill="x", padx=10, pady=(6, 2))
            for texte, valeur in (("Tout cocher", True), ("Tout décocher", False)):
                lien = tk.Label(barre, text=texte, bg="white", fg=C["accent"], font=POLICE_PETITE, cursor="hand2")
                lien.pack(side="left", padx=(0, 14))
                lien.bind("<Button-1>", lambda e, v=valeur: self._tout(v))
        zone = tk.Frame(interieur, bg="white")
        zone.pack(fill="both", expand=True, pady=(2, 6))
        canvas = tk.Canvas(zone, bg="white", highlightthickness=0)
        cadre = tk.Frame(canvas, bg="white")
        for cle, lib in self.options:
            ttk.Checkbutton(cadre, text=lib, variable=self.vars[cle], style="Carte.TCheckbutton",
                            command=self._change).pack(anchor="w", padx=10)
        canvas.create_window((0, 0), window=cadre, anchor="nw")
        cadre.update_idletasks()
        lignes = cadre.winfo_children()
        hauteur_ligne = lignes[0].winfo_reqheight() if lignes else 24
        hauteur = min(cadre.winfo_reqheight(), hauteur_ligne * self.LIGNES_VISIBLES)
        largeur = max(self.winfo_width() - 2, cadre.winfo_reqwidth() + 20)
        canvas.configure(width=largeur, height=hauteur, scrollregion=(0, 0, largeur, cadre.winfo_reqheight()))
        if cadre.winfo_reqheight() > hauteur:   # trop de choix : on fait défiler
            defil = ttk.Scrollbar(zone, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=defil.set)
            defil.pack(side="right", fill="y")
            for evenement in EVENEMENTS_MOLETTE:     # Linux : boutons 4 / 5 en plus de <MouseWheel>
                top.bind(evenement, lambda e: canvas.yview_scroll(sens_molette(e), "units"))
        canvas.pack(side="left", fill="both", expand=True)
        # Sous le champ ; au-dessus s'il n'y a pas la place en bas de l'écran
        top.update_idletasks()
        x, y = self.winfo_rootx(), self.winfo_rooty() + self.winfo_height()
        if y + top.winfo_reqheight() > self.winfo_screenheight() - 40:
            y = self.winfo_rooty() - top.winfo_reqheight()
        top.geometry(f"+{x}+{y}")
        top.bind("<Escape>", lambda e: self.fermer())
        top.bind("<ButtonPress-1>", self._clic, add="+")
        top.focus_force()
        top.grab_set()      # un clic n'importe où ailleurs dans l'application la referme
        self._resumer()

    def _clic(self, event):
        top = self.popup
        if top is None:
            return
        x, y = event.x_root - top.winfo_rootx(), event.y_root - top.winfo_rooty()
        if not (0 <= x < top.winfo_width() and 0 <= y < top.winfo_height()):
            self.fermer()

    def fermer(self):
        if self.popup is not None:
            try:
                self.popup.grab_release()
                self.popup.destroy()
            except tk.TclError:
                pass
            self.popup = None
            self._resumer()
