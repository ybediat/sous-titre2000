"""Choix de la compression HEVC, commun aux onglets Téléchargement et Vidéo locale et aux playlists."""

import tkinter as tk
from tkinter import ttk

from telechargement import (
    ENCODEURS_HEVC, MODE_AUTO, MODE_AVANCE, NIVEAU_DEFAUT, NIVEAUX_COMPRESSION, encodeur_auto
)
from theme import POLICE_PETITE


class ReglagesCompression(ttk.Frame):
    """Case « Recompresser », mode automatique / avancé (encodeur, niveau) et ce qu'on peut en
    attendre. Les encodeurs qui marchent sur ce PC sont donnés par definir_encodeurs()."""

    def __init__(self, parent, invite):
        super().__init__(parent, style="Interne.TFrame")
        self.invite = invite    # texte tant que les encodeurs ne sont pas connus
        self.encodeurs = None
        self.pret = False
        self.note = ""
        self.compresser_var = tk.BooleanVar(value=False)
        self.mode_var = tk.StringVar(value=MODE_AUTO)
        self.encodeur_var = tk.StringVar()
        self.niveau_var = tk.StringVar(value=NIVEAU_DEFAUT)
        ligne = ttk.Frame(self, style="Interne.TFrame")
        ligne.pack(anchor="w")
        self.case = ttk.Checkbutton(ligne, variable=self.compresser_var, style="Carte.TCheckbutton",
                                    text="Recompresser en HEVC (plus léger)", command=self.maj)
        self.case.pack(side="left")
        self.cb_mode = ttk.Combobox(ligne, textvariable=self.mode_var, state="disabled", width=12,
                                    values=[MODE_AUTO, MODE_AVANCE])
        self.cb_mode.pack(side="left", padx=(12, 0))
        self.ligne_avance = ttk.Frame(self, style="Interne.TFrame")    # montrée en mode avancé
        self.cb_encodeur = ttk.Combobox(self.ligne_avance, textvariable=self.encodeur_var, state="readonly",
                                        width=30)
        self.cb_encodeur.pack(side="left")
        self.cb_niveau = ttk.Combobox(self.ligne_avance, textvariable=self.niveau_var, state="readonly", width=16,
                                      values=list(NIVEAUX_COMPRESSION))
        self.cb_niveau.pack(side="left", padx=(8, 0))
        for cb in (self.cb_mode, self.cb_encodeur, self.cb_niveau):
            cb.bind("<<ComboboxSelected>>", lambda e: self.maj())
        self.lbl = ttk.Label(self, text="", style="CarteTexte.TLabel", font=POLICE_PETITE, justify="left")
        self.lbl.pack(anchor="w", pady=(2, 0))
        self.bind("<Configure>", lambda e: self.lbl.configure(wraplength=max(200, e.width - 10)), add="+")

    def definir_encodeurs(self, encodeurs):
        self.encodeurs = encodeurs
        noms = [ENCODEURS_HEVC[e]["nom"] for e in encodeurs]
        self.cb_encodeur.configure(values=noms)
        if self.encodeur_var.get() not in noms and encodeurs:
            self.encodeur_var.set(ENCODEURS_HEVC[encodeur_auto(encodeurs)]["nom"])
        self.maj()

    def reglage(self):
        """(clé de l'encodeur, niveau) choisis, ou None si la compression est décochée."""
        if not self.compresser_var.get() or not self.encodeurs:
            return None
        if self.mode_var.get() == MODE_AVANCE:
            cle = next((e for e in self.encodeurs if ENCODEURS_HEVC[e]["nom"] == self.encodeur_var.get()),
                       encodeur_auto(self.encodeurs))
            return cle, self.niveau_var.get() if self.niveau_var.get() in NIVEAUX_COMPRESSION else NIVEAU_DEFAUT
        return encodeur_auto(self.encodeurs), NIVEAU_DEFAUT

    def arguments(self):
        """Arguments ffmpeg du réglage choisi, ou None."""
        r = self.reglage()
        return ENCODEURS_HEVC[r[0]]["args"](r[1]) if r else None

    def activer(self, pret, note=""):
        """pret : les commandes peuvent servir maintenant. note : remarque ajoutée sous le réglage."""
        self.pret, self.note = pret, note
        self.maj()

    def maj(self):
        """Montre / grise les réglages et dit ce qu'on peut en attendre."""
        dispo = self.pret and bool(self.encodeurs)
        self.case.configure(state="normal" if dispo else "disabled")
        actif = dispo and self.compresser_var.get()
        self.cb_mode.configure(state="readonly" if actif else "disabled")
        if self.mode_var.get() == MODE_AVANCE:
            self.ligne_avance.pack(anchor="w", pady=(4, 0), before=self.lbl)
        else:
            self.ligne_avance.pack_forget()
        for cb in (self.cb_encodeur, self.cb_niveau):
            cb.configure(state="readonly" if actif else "disabled")
        reglage = self.reglage()
        if not self.compresser_var.get():
            texte = "Désactivée : la vidéo n'est pas réencodée."
        elif reglage is None:
            texte = self.invite
        else:
            cle, niveau = reglage
            enc = ENCODEURS_HEVC[cle]
            texte = (f"{enc['nom']} · {niveau.lower()} : {enc['attendu'][niveau]}. "
                     "L'audio et les sous-titres ne sont pas touchés.")
        if self.note and self.compresser_var.get():
            texte += "\n" + self.note
        self.lbl.configure(text=texte)
