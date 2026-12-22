"""Fenêtre « Playlist » : choix des vidéos à mettre dans la file de téléchargements."""

import tkinter as tk
from tkinter import ttk

from reglages_compression import ReglagesCompression
from telechargement import (
    LANGUE_UTILISATEUR, NOMS_LANGUES, QUALITE_MAX, dossier_playlist, duree_courte, lire_deja_telecharges,
    marque_playlist
)
from theme import C, bouton_aide, ChoixMultiple, poser_icone


class FenetrePlaylist(tk.Toplevel):
    """Liste des vidéos d'une playlist, cochées sauf celles déjà récupérées (ou déjà dans la file),
    et réglages communs à toutes. Chaque vidéo peut avoir des pistes différentes : l'audio (la VO
    si le site l'indique) et les sous-titres des langues voulues sont choisis au moment de la
    télécharger. Le tout va dans un sous-dossier au nom de la playlist."""

    QUALITES = [QUALITE_MAX, "2160p", "1440p", "1080p", "720p", "480p", "360p"]
    COCHE, VIDE = "☑", "☐"

    def __init__(self, app, info, entrees):
        super().__init__(app.root)
        self.app = app
        self.entrees = entrees
        self.titre = info.get("title") or info.get("id") or "Playlist"
        # Le sous-dossier déjà utilisé par cette playlist (même renommée depuis sur le site), sinon son titre
        self.marque = marque_playlist(info)
        self.dossier = dossier_playlist(app.dl_dossier, self.titre, self.marque)
        self.title(f"Playlist — {self.titre}")
        self.configure(background=C["bg"])
        self.transient(app.root)
        e = self.winfo_fpixels("1i") / 96
        self.geometry(f"{int(760 * e)}x{int(700 * e)}")
        self.minsize(int(600 * e), int(560 * e))

        # Déjà récupérées (fichier du sous-dossier) ou déjà dans la file : décochées d'office
        deja = lire_deja_telecharges(self.dossier)
        en_file = {t.get("cle") for t in app.file_dl.travaux.values() if t["etat"] in ("attente", "encours")}
        self.coches = {}    # iid -> bool
        self.notes = {}     # iid -> pourquoi la vidéo n'est pas cochée d'office
        for k, entree in enumerate(entrees):
            if entree["cle"] in deja:
                self.notes[k] = "déjà téléchargée"
            elif entree["cle"] in en_file:
                self.notes[k] = "déjà dans la file"
        self._construire()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda ev: self.destroy())
        self.grab_set()     # la fenêtre principale attend la réponse

    def _construire(self):
        racine = ttk.Frame(self, padding=16, style="Onglet.TFrame")
        racine.pack(fill="both", expand=True)
        nb_deja = sum(1 for n in self.notes.values() if n == "déjà téléchargée")
        resume = f"{len(self.entrees)} vidéo{'s' if len(self.entrees) > 1 else ''}"
        if nb_deja:
            resume += f", dont {nb_deja} déjà téléchargée{'s' if nb_deja > 1 else ''} (décochée{'s' if nb_deja > 1 else ''})"
        ttk.Label(racine, text=self.titre, style="CarteSection.TLabel").pack(anchor="w")
        ttk.Label(racine, text=resume, style="CarteTexte.TLabel").pack(anchor="w", pady=(2, 8))

        # --- Bas (posé avant la liste : c'est la liste qui rétrécit si la fenêtre est basse) ---
        bas = ttk.Frame(racine, style="Interne.TFrame")
        bas.pack(side="bottom", fill="x", pady=(12, 0))
        self.btn_ajouter = poser_icone(ttk.Button(bas, text="Ajouter à la file", style="Accent.TButton",
                                                  command=self._ajouter), "plus", accent=True)
        self.btn_ajouter.pack(side="right")
        ttk.Button(bas, text="Annuler", command=self.destroy).pack(side="right", padx=6)
        self.lbl_compte = ttk.Label(bas, text="", style="CarteTexte.TLabel")
        self.lbl_compte.pack(side="left")

        # --- Réglages communs ---
        reglages = ttk.Frame(racine, style="Carte.TFrame", padding=(14, 12))
        reglages.pack(side="bottom", fill="x", pady=(12, 0))
        reglages.columnconfigure(1, weight=1)
        ttk.Label(reglages, text="Qualité", style="CarteSection.TLabel").grid(row=0, column=0, sticky="w")
        ligne_q = ttk.Frame(reglages, style="Interne.TFrame")
        ligne_q.grid(row=0, column=1, sticky="w", padx=12, pady=3)
        self.qualite_var = tk.StringVar(value=QUALITE_MAX)
        ttk.Combobox(ligne_q, textvariable=self.qualite_var, state="readonly", width=14,
                     values=self.QUALITES).pack(side="left")
        self.audio_seul_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(ligne_q, variable=self.audio_seul_var, style="Carte.TCheckbutton", text="Audio seulement",
                        command=self._etat).pack(side="left", padx=(16, 0))
        bouton_aide(ligne_q, "Audio : la version originale si le site l'indique, sinon la piste qu'il met "
                             "par défaut. Qualité : la meilleure disponible sans dépasser celle choisie.\n\n"
                             "Audio seulement : un MP3 par vidéo, avec titre et pochette."
                    ).pack(side="left", padx=6)
        ttk.Label(reglages, text="Sous-titres", style="CarteSection.TLabel").grid(row=1, column=0, sticky="w")
        langues = sorted(NOMS_LANGUES.items(), key=lambda c: (c[0] != LANGUE_UTILISATEUR, c[1]))
        self.choix_st = ChoixMultiple(reglages, vide="Aucun", largeur=40, au_changement=self._etat)
        self.choix_st.definir([(code, nom) for code, nom in langues], coches=[LANGUE_UTILISATEUR])
        self.choix_st.grid(row=1, column=1, sticky="w", padx=12, pady=3)
        ligne_i = ttk.Frame(reglages, style="Interne.TFrame")
        ligne_i.grid(row=2, column=1, sticky="w", padx=12, pady=(2, 0))
        self.integrer_var = tk.BooleanVar(value=self.app.integrer_var.get())
        self.case_integrer = ttk.Checkbutton(ligne_i, variable=self.integrer_var, style="Carte.TCheckbutton",
                                             text="Intégrer aussi les sous-titres dans le MKV")
        self.case_integrer.pack(side="left")
        bouton_aide(ligne_i, "Les langues cochées sont prises quand la vidéo les propose ; une vidéo sans "
                             "sous-titres dans ces langues est téléchargée sans.").pack(side="left", padx=6)
        ttk.Label(reglages, text="Compression", style="CarteSection.TLabel").grid(row=3, column=0, sticky="nw",
                                                                                  pady=(8, 0))
        self.compression = ReglagesCompression(reglages, "Encodeurs HEVC de ce PC inconnus : compression "
                                                         "indisponible.")
        self.compression.grid(row=3, column=1, sticky="ew", padx=12, pady=(8, 0))
        self.compression.definir_encodeurs(self.app.encodeurs or [])
        ttk.Label(reglages, text="Enregistrer dans", style="CarteSection.TLabel").grid(row=4, column=0,
                                                                                       sticky="nw", pady=(8, 0))
        self.lbl_dossier = ttk.Label(reglages, text=str(self.dossier), style="CarteTexte.TLabel", justify="left")
        self.lbl_dossier.grid(row=4, column=1, sticky="w", padx=12, pady=(8, 0))
        reglages.bind("<Configure>", lambda ev: self.lbl_dossier.configure(wraplength=max(200, ev.width - 200)),
                      add="+")

        # --- Liste des vidéos ---
        barre = ttk.Frame(racine, style="Interne.TFrame")
        barre.pack(fill="x", pady=(0, 6))
        ttk.Label(barre, text="Vidéos (clic : cocher / décocher)", style="CarteTexte.TLabel").pack(side="left")
        ttk.Button(barre, text="Tout décocher", command=lambda: self._tout(False)).pack(side="right")
        ttk.Button(barre, text="Tout cocher", command=lambda: self._tout(True)).pack(side="right", padx=6)
        ttk.Button(barre, text="Seulement les nouvelles", command=self._nouvelles).pack(side="right")
        cadre = ttk.Frame(racine, style="Carte.TFrame", padding=4)
        cadre.pack(fill="both", expand=True)
        self.arbre = ttk.Treeview(cadre, columns=("coche", "num", "titre", "duree", "note"), show="headings",
                                  selectmode="browse")
        for col, titre, largeur, etire in (("coche", "", 34, False), ("num", "N°", 44, False),
                                           ("titre", "Titre", 380, True), ("duree", "Durée", 70, False),
                                           ("note", "", 140, False)):
            self.arbre.heading(col, text=titre, anchor="w")
            self.arbre.column(col, width=largeur, stretch=etire, anchor="w")
        defil = ttk.Scrollbar(cadre, orient="vertical", command=self.arbre.yview)
        self.arbre.configure(yscrollcommand=defil.set)
        self.arbre.pack(side="left", fill="both", expand=True)
        defil.pack(side="right", fill="y")
        self.arbre.tag_configure("muet", foreground=C["muet"])
        for k, entree in enumerate(self.entrees):
            iid = str(k)
            self.coches[iid] = k not in self.notes
            self.arbre.insert("", "end", iid=iid, values=(
                self.COCHE if self.coches[iid] else self.VIDE, k + 1, entree["titre"],
                duree_courte(entree["duree"]), self.notes.get(k, "")), tags=(() if self.coches[iid] else ("muet",)))
        self.arbre.bind("<Button-1>", self._clic)
        self.arbre.bind("<space>", lambda ev: [self._basculer(i) for i in self.arbre.selection()])
        self._etat()

    def _basculer(self, iid, valeur=None):
        self.coches[iid] = (not self.coches[iid]) if valeur is None else valeur
        self.arbre.set(iid, "coche", self.COCHE if self.coches[iid] else self.VIDE)
        self.arbre.item(iid, tags=() if self.coches[iid] else ("muet",))
        self._etat()

    def _clic(self, ev):
        if self.arbre.identify_region(ev.x, ev.y) != "cell":
            return
        iid = self.arbre.identify_row(ev.y)
        if iid:
            self._basculer(iid)

    def _tout(self, valeur):
        for iid in self.coches:
            self._basculer(iid, valeur)

    def _nouvelles(self):
        for iid in self.coches:
            self._basculer(iid, int(iid) not in self.notes)

    def _etat(self):
        """Compte des vidéos cochées, réglages qui n'ont de sens qu'avec l'image."""
        n = sum(self.coches.values())
        self.lbl_compte.configure(text=f"{n} vidéo{'s' if n > 1 else ''} cochée{'s' if n > 1 else ''}")
        self.btn_ajouter.configure(state="normal" if n else "disabled",
                                   text=f"Ajouter {n} vidéo{'s' if n > 1 else ''} à la file" if n
                                   else "Ajouter à la file")
        video = not self.audio_seul_var.get()
        if self.choix_st.actif != video:
            self.choix_st.activer(video)
        self.case_integrer.configure(state="normal" if video and self.choix_st.choisis() else "disabled")
        self.compression.activer(video)

    def _ajouter(self):
        qualite = self.qualite_var.get()
        hauteur = int(qualite[:-1]) if qualite.endswith("p") else None
        audio_seul = self.audio_seul_var.get()
        reglages = {"dossier": self.dossier, "audio_seul": audio_seul, "hauteur": hauteur,
                    "audios": None, "codes": None, "libelles_st": {},    # None : choisis au téléchargement
                    "langues_st": [] if audio_seul else self.choix_st.choisis(),
                    "integrer": self.integrer_var.get(),
                    "compression": None if audio_seul else self.compression.reglage()}
        choisies = [self.entrees[int(iid)] for iid in self.arbre.get_children() if self.coches[iid]]
        for entree in choisies:
            self.app._mettre_en_file_dl({**reglages, "titre": entree["titre"], "url": entree["url"],
                                         "cle": entree["cle"], "marque": self.marque, "a_noter": True})
        self.destroy()
        n = len(choisies)
        self.app._statut(f"{n} vidéo{'s' if n > 1 else ''} de « {self.titre} » ajoutée{'s' if n > 1 else ''} "
                         "à la file de téléchargements.", "ok")
        self.app._etat_dl()
        self.app.nb.select(self.app.onglet_fdl)
