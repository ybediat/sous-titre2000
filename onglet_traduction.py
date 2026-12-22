"""Onglet « Traduction » : fichiers et langues, noms propres à garder, traduction à la chaîne."""

import copy
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import requests

import journal
from commun import EVENEMENTS_MOLETTE, LANGUAGES, LANGUE_AUTO, Interrompu, sens_molette
from file_travaux import creer_liste
from recalage import duree_lisible, lire_srt
from telechargement import nom_langue
from theme import C, POLICE, POLICE_PETITE, bouton_aide, poser_icone
from traduction import (
    COMMANDE_INSTALLATION, DOSSIER_MODELES, HORS_LIGNE_DISPONIBLE, MOTEUR_GOOGLE, MOTEUR_HORS_LIGNE, MOTEURS,
    TOUS_LES_SUBSTITUTS, analyser_noms, attribuer_sorties, Cadence, chaine_modeles, deviner_genres,
    exemples_noms, fonction_hors_ligne, ModeleIndisponible, modeles_manquants, resume_noms_manquants,
    semble_allemand, Tache, Traducteur, traduire_sous_titres, TropDeRequetes
)


class OngletTraduction:
    """Partie de l'application (voir soustitre20003.SubtitleToolApp) : self y est la fenêtre entière."""

    def _preparer_traduction(self):
        """État de l'onglet au lancement."""
        self.fichiers_trad = []
        self.fichier_auto = None  # mis dans la file par « Ouvrir » (pas ajouté exprès) : le suivant le remplace
        self.taches = []         # tâches à faire (pas encore réussies)
        self.lignes = {}         # iid -> chemin, pour toutes les lignes du tableau
        self.resultats = {}      # (chemin, langue) -> (texte, tag) des traductions réussies
        self.echecs = {}         # (chemin, langue) -> (texte, tag) de la dernière série ratée/annulée
        self._serie = {}         # iid -> Tache, pour la série en cours
        self.arret = threading.Event()
        self.travail_en_cours = False
        self._prog = None              # avancement de la tâche en cours (lu par _animer)
        self._tour = 0
        self.source_var = tk.StringVar(value="Anglais")
        self.moteur_var = tk.StringVar(value=MOTEUR_GOOGLE)
        self.noms_vars = {}      # nom -> BooleanVar (coché = à garder)
        self.noms_cases = {}     # nom -> case à cocher
        self.noms_exemples = {}  # nom -> phrase où il apparaît (bulle au survol)
        self.noms_motifs = {}    # nom -> pourquoi la détection l'a écarté (décoché d'office)
        self.noms_touches = set()  # noms cochés/décochés à la main : la détection n'y touche plus
        self.noms_blocs = {}     # nom -> cadre (case + symbole de genre), rangé dans la grille
        self.noms_genres = {}    # nom -> "M", "F" ou None (prénom de remplacement du même genre)
        self.noms_lbl_genre = {}  # nom -> symbole ♂ / ♀ / ? cliquable
        self.genres_touches = set()  # genres choisis à la main : la détection n'y touche plus
        self.cibles_vars = {nom: tk.BooleanVar(value=(nom == "Français")) for nom in LANGUAGES}

    def _construire_traduction(self):
        f = self.onglet_trad

        carte = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        carte.pack(fill="x")
        ligne = ttk.Frame(carte, style="Interne.TFrame")
        ligne.pack(fill="x")
        ttk.Label(ligne, text="Langue d'origine", style="CarteSection.TLabel").pack(side="left")
        self.cb_source = ttk.Combobox(ligne, textvariable=self.source_var, state="readonly", width=16,
                                      values=[LANGUE_AUTO, *LANGUAGES])
        self.cb_source.pack(side="left", padx=12)
        self.cb_source.bind("<<ComboboxSelected>>", lambda e: self._rafraichir_taches())
        self.cb_moteur = ttk.Combobox(ligne, textvariable=self.moteur_var, state="readonly", width=20,
                                      values=MOTEURS)
        self.cb_moteur.pack(side="right")
        self.cb_moteur.bind("<<ComboboxSelected>>", lambda e: self._expliquer_moteur())
        ttk.Label(ligne, text="Moteur", style="CarteSection.TLabel").pack(side="right", padx=12)
        self.lbl_moteur = ttk.Label(carte, text="", style="CarteTexte.TLabel", font=POLICE_PETITE)
        self.lbl_moteur.pack(anchor="w", pady=(4, 0))
        self._expliquer_moteur()

        ttk.Label(carte, text="Traduire vers", style="CarteSection.TLabel").pack(anchor="w", pady=(12, 2))
        grille = ttk.Frame(carte, style="Interne.TFrame")
        grille.pack(fill="x")
        self.cases = []
        for k, nom in enumerate(LANGUAGES):
            c = ttk.Checkbutton(grille, text=nom, variable=self.cibles_vars[nom],
                                style="Carte.TCheckbutton", command=self._rafraichir_taches)
            c.grid(row=k // 4, column=k % 4, sticky="w", padx=(0, 22))
            self.cases.append(c)

        # --- Noms propres : liste à cocher (proposée automatiquement, triée par l'utilisateur) ---
        entete_noms = ttk.Frame(carte, style="Interne.TFrame")
        entete_noms.pack(fill="x", pady=(12, 4))
        ttk.Label(entete_noms, text="Noms propres (ne pas traduire)", style="CarteSection.TLabel").pack(side="left")
        bouton_aide(entete_noms, "Proposés à l'ouverture d'un fichier. Décochez ce qui n'est pas un nom ; "
                                 "survolez-en un pour voir où il apparaît.\n\n"
                                 "♂ / ♀ : genre du nom (cliquez pour changer).\n\n"
                                 "Un nom que la traduction n'a pas su garder est signalé dans la file."
                    ).pack(side="left", padx=(6, 0))
        self.lbl_noms_compte = ttk.Label(entete_noms, text="", style="CarteTexte.TLabel", font=POLICE_PETITE)
        self.lbl_noms_compte.pack(side="left", padx=8)
        self.btn_nom_ajouter = poser_icone(ttk.Button(entete_noms, text="Ajouter", command=self._ajouter_nom_manuel), "plus")
        self.btn_nom_ajouter.pack(side="right")
        self.entry_nom = ttk.Entry(entete_noms, width=18)
        self.entry_nom.pack(side="right", padx=6)
        self.entry_nom.bind("<Return>", lambda e: self._ajouter_nom_manuel())

        zone = ttk.Frame(carte, style="Champ.TFrame", padding=3)
        zone.pack(fill="x")
        self.canvas_noms = tk.Canvas(zone, bg="white", height=104, highlightthickness=0)  # 4 rangées
        defil_noms = ttk.Scrollbar(zone, orient="vertical", command=self.canvas_noms.yview)
        self.canvas_noms.configure(yscrollcommand=defil_noms.set)
        self.canvas_noms.pack(side="left", fill="x", expand=True)
        defil_noms.pack(side="right", fill="y")
        self.cadre_noms = tk.Frame(self.canvas_noms, bg="white")
        fenetre = self.canvas_noms.create_window((0, 0), window=self.cadre_noms, anchor="nw")
        self.canvas_noms.bind("<Configure>", lambda e: (self.canvas_noms.itemconfigure(fenetre, width=e.width),
                                                        self._disposer_noms()))
        self.cadre_noms.bind("<Configure>", lambda e: self.canvas_noms.configure(
            scrollregion=self.canvas_noms.bbox("all")))
        for evenement in EVENEMENTS_MOLETTE:     # Linux : boutons 4 / 5 en plus de <MouseWheel>
            self.root.bind_all(evenement, self._molette, add="+")
        self._compter_noms()

        barre = ttk.Frame(f, style="Interne.TFrame")
        barre.pack(fill="x", pady=(16, 6))
        ttk.Label(barre, text="File d'attente", style="CarteSection.TLabel").pack(side="left")
        self.btn_vider = ttk.Button(barre, text="Vider", command=self._vider_fichiers)
        self.btn_vider.pack(side="right")
        self.btn_retirer = ttk.Button(barre, text="Retirer", command=self._retirer_fichiers)
        self.btn_retirer.pack(side="right", padx=6)
        self.btn_ajouter = poser_icone(ttk.Button(barre, text="Ajouter des fichiers…", command=self._ajouter_fichiers), "plus")
        self.btn_ajouter.pack(side="right")

        cadre_arbre = ttk.Frame(f, style="Carte.TFrame", padding=4)  # placé après le bas (voir plus loin)
        self.arbre = creer_liste(cadre_arbre, (("fichier", "Fichier", 260), ("langue", "Vers", 100, False),
                                               ("etat", "État", 220)), height=6)

        # Le bas est posé AVANT la liste : si la fenêtre manque de hauteur, c'est la liste
        # qui rétrécit, jamais les boutons
        bas = ttk.Frame(f, style="Interne.TFrame")
        bas.pack(side="bottom", fill="x")
        self.barre_prog = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.barre_prog.pack(side="bottom", fill="x", pady=(14, 6))
        cadre_arbre.pack(fill="both", expand=True)
        self.lbl_prog = ttk.Label(bas, text="", style="CarteTexte.TLabel")
        self.lbl_prog.pack(side="left")
        self.btn_lancer = poser_icone(ttk.Button(bas, text="Lancer les traductions", style="Accent.TButton",
                                                 command=self.run_translation), "lecture", accent=True)
        self.btn_lancer.pack(side="right")
        self.btn_arreter = poser_icone(ttk.Button(bas, text="Arrêter", command=self._arreter, state="disabled"), "stop")
        self.btn_arreter.pack(side="right", padx=6)

    def _code_source(self):
        nom = self.source_var.get()
        return "auto" if nom == LANGUE_AUTO else LANGUAGES[nom]

    def _rafraichir_taches(self):
        if self.travail_en_cours:
            return
        src = self._code_source()
        self.taches, self.lignes = [], {}
        self.arbre.delete(*self.arbre.get_children())
        for p in self.fichiers_trad:
            for nom, code in LANGUAGES.items():
                if not self.cibles_vars[nom].get() or code == src:
                    continue
                fait = self.resultats.get((p, nom))
                if fait:  # déjà traduit : affiché, mais pas relancé
                    iid = self.arbre.insert("", "end", values=(p.name, nom, fait[0]), tags=(fait[1],))
                else:
                    t = Tache(p, nom)
                    texte, tag = self.echecs.get((p, nom), ("En attente", ""))  # l'erreur reste lisible
                    t.iid = iid = self.arbre.insert("", "end", values=(p.name, nom, texte),
                                                    tags=(tag,) if tag else ())
                    self.taches.append(t)
                self.lignes[iid] = p
        if not self.lignes:
            raison = ("Ouvrez ou ajoutez un fichier." if not self.fichiers_trad
                      else "Cochez au moins une langue (différente de la langue d'origine).")
            self.arbre.insert("", "end", values=(raison, "", ""), tags=("muet",))
        self.btn_lancer.configure(state="normal" if self.taches else "disabled")
        n = len(self.taches)
        if n:
            texte = f"{n} traduction{'s' if n > 1 else ''} prête{'s' if n > 1 else ''}"
        elif self.lignes:
            texte = "Tout est traduit. « Retirer » ou « Vider » puis rajouter pour refaire."
        else:
            texte = ""
        self.lbl_prog.configure(text=texte)
        self.barre_prog["value"] = 0

    def _ajouter_fichiers(self):
        chemins = filedialog.askopenfilenames(title="Ajouter des fichiers SRT", filetypes=[("Sous-titres SRT", "*.srt")])
        for c in chemins:
            p = Path(c)
            if p == self.fichier_auto:      # ajouté exprès cette fois : « Ouvrir » ne le remplacera plus
                self.fichier_auto = None
            if p not in self.fichiers_trad:
                self.fichiers_trad.append(p)
                try:
                    self._ajouter_noms_detectes(lire_srt(p)[0])
                except Exception:
                    pass  # un fichier illisible le signalera lui-même pendant la traduction
        self._rafraichir_taches()

    def _expliquer_moteur(self):
        if self.moteur_var.get() == MOTEUR_GOOGLE:
            texte = "Meilleure qualité, mais Google peut bloquer si on traduit beaucoup."
            if HORS_LIGNE_DISPONIBLE:
                texte += " Dans ce cas, le moteur hors ligne prend le relais."
        elif HORS_LIGNE_DISPONIBLE:
            texte = ("Gratuit, illimité, rapide ; qualité un peu en dessous. Modèle téléchargé une fois "
                     "(~80 Mo par langue) dans le dossier « modeles ».")
        else:
            texte = f"Bibliothèques à installer d'abord : {COMMANDE_INSTALLATION}"
        self.lbl_moteur.configure(text=texte)

    # --- Liste des noms à garder ---
    def _noms(self):
        """Les noms cochés."""
        return [nom for nom, var in self.noms_vars.items() if var.get()]

    def _ajouter_nom(self, nom, exemple=None, motif=None, genre=None):
        """Ajoute une case : cochée si le nom est retenu, décochée (grisée) si la détection l'a écarté
        (`motif`). Un nom déjà présent que l'utilisateur a touché n'est plus jamais modifié ; un nom
        écarté d'office est coché si un autre fichier le retient. `genre` : "M" / "F" deviné."""
        if nom in self.noms_vars:
            if motif is None and nom not in self.noms_touches and not self.noms_vars[nom].get():
                self.noms_vars[nom].set(True)
                self.noms_motifs.pop(nom, None)
                self._styler_nom(nom)
            if genre and nom not in self.genres_touches and not self.noms_genres.get(nom):
                self.noms_genres[nom] = genre
                self._afficher_genre(nom)
            return
        var = tk.BooleanVar(value=motif is None)
        bloc = tk.Frame(self.cadre_noms, bg=C["carte"])
        case = ttk.Checkbutton(bloc, text=nom, variable=var, style="Carte.TCheckbutton",
                               command=lambda n=nom: self._nom_touche(n))
        case.pack(side="left")
        if self.travail_en_cours:  # fichier ouvert pendant une série : verrouillé comme les autres
            case.configure(state="disabled")
        lbl_genre = tk.Label(bloc, text="", bg=C["carte"], font=POLICE, cursor="hand2", padx=2)
        lbl_genre.pack(side="left")
        lbl_genre.bind("<Button-1>", lambda e, n=nom: self._changer_genre(n))
        for w in (case, lbl_genre):
            w.bind("<Enter>", lambda e, n=nom: self._bulle_afficher(e, n))
            w.bind("<Leave>", self._bulle_masquer)
        self.noms_vars[nom] = var
        self.noms_cases[nom] = case
        self.noms_blocs[nom] = bloc
        self.noms_lbl_genre[nom] = lbl_genre
        self.noms_genres[nom] = genre
        self._afficher_genre(nom)
        if motif:
            self.noms_motifs[nom] = motif
        if exemple:
            self.noms_exemples[nom] = exemple
        self._styler_nom(nom)

    def _styler_nom(self, nom):
        """Décoché = grisé : on repère d'un coup d'œil ce qui sera traduit."""
        coche = self.noms_vars[nom].get()
        self.noms_cases[nom].configure(style="Carte.TCheckbutton" if coche else "CarteEcarte.TCheckbutton")

    def _afficher_genre(self, nom):
        genre = self.noms_genres.get(nom)
        self.noms_lbl_genre[nom].configure(text={"M": "♂", "F": "♀"}.get(genre, "?"),
                                           fg=C["accent"] if genre else C["muet"])

    def _changer_genre(self, nom):
        """Clic sur le symbole : ? -> ♂ -> ♀ -> ?"""
        if self.travail_en_cours:
            return
        suivant = {None: "M", "M": "F", "F": None}
        self.noms_genres[nom] = suivant[self.noms_genres.get(nom)]
        self.genres_touches.add(nom)
        self._afficher_genre(nom)

    def _nom_touche(self, nom):
        self.noms_touches.add(nom)
        self._styler_nom(nom)
        self._compter_noms()

    def _ajouter_noms_detectes(self, subs):
        """Propose les noms propres devinés dans `subs` (retenus cochés, écartés décochés)."""
        source = self._code_source()
        if source == "de" or (source == "auto" and semble_allemand(subs)):
            return  # en allemand, tous les noms communs ont une majuscule : détection impossible
        analyse = analyser_noms(subs)
        exemples = exemples_noms(subs, [n for n in analyse if n not in self.noms_exemples])
        # Pronoms anglais (he / she) : inutile d'essayer sur une autre langue
        genres = deviner_genres(subs, list(analyse)) if source in ("en", "auto") else {}
        avant = len(self.noms_vars)
        for nom, motif in analyse.items():
            self._ajouter_nom(nom, exemples.get(nom), motif, genres.get(nom))
        if len(self.noms_vars) != avant:
            self._disposer_noms(forcer=True)
        self._compter_noms()

    def _ajouter_nom_manuel(self):
        for nom in self.entry_nom.get().split(","):
            nom = nom.strip()
            if nom:
                if nom in self.noms_vars:
                    self.noms_vars[nom].set(True)  # déjà là mais décoché : on le recoche
                    self._styler_nom(nom)
                else:
                    genre = deviner_genres(self.subs, [nom]).get(nom) if self.subs else None
                    self._ajouter_nom(nom, "Ajouté à la main.", genre=genre)
                self.noms_touches.add(nom)
        self.entry_nom.delete(0, "end")
        self._disposer_noms(forcer=True)
        self._compter_noms()

    def _disposer_noms(self, forcer=False):
        """Range les cases en colonnes, par ordre alphabétique, selon la largeur disponible."""
        colonnes = max(1, self.canvas_noms.winfo_width() // 130)
        if not forcer and colonnes == getattr(self, "_colonnes_noms", None):
            return
        self._colonnes_noms = colonnes
        for c in range(12):
            self.cadre_noms.grid_columnconfigure(c, weight=1 if c < colonnes else 0,
                                                 uniform="noms" if c < colonnes else "")
        for i, nom in enumerate(sorted(self.noms_blocs, key=str.lower)):
            self.noms_blocs[nom].grid(row=i // colonnes, column=i % colonnes, sticky="w", padx=(8, 4))

    def _compter_noms(self):
        total = len(self.noms_vars)
        coches = len(self._noms())
        self.lbl_noms_compte.configure(
            text=f"{coches} coché{'s' if coches > 1 else ''} sur {total}" if total
            else "aucun pour l'instant : ouvrez un fichier, ou ajoutez-en à droite")

    def _molette(self, event):
        """Molette au-dessus de la liste des noms -> défilement de la liste."""
        w = self.root.winfo_containing(event.x_root, event.y_root)
        if w is not None and str(w).startswith(str(self.canvas_noms)):
            self.canvas_noms.yview_scroll(sens_molette(event), "units")

    def _bulle_afficher(self, event, nom):
        self._bulle_masquer()
        texte = self.noms_exemples.get(nom)
        if texte:
            texte = f"« {texte} »"
        if nom in self.noms_motifs and not self.noms_vars[nom].get():
            texte = self.noms_motifs[nom].capitalize() + (f"\n{texte}" if texte else "")
        genre = {"M": "masculin", "F": "féminin"}.get(self.noms_genres.get(nom))
        aide_genre = (f"Genre : {genre}" if genre else "Genre inconnu") + (
            " — cliquez sur le symbole pour changer. Si le moteur traduit ce nom (« Hope » -> "
            "« Espoir »), il est remplacé le temps de la traduction par un prénom du même genre.")
        texte = (f"{texte}\n\n" if texte else "") + aide_genre
        bulle = tk.Toplevel(self.root)
        bulle.wm_overrideredirect(True)
        bulle.attributes("-topmost", True)
        tk.Label(bulle, text=texte, bg=C["texte"], fg="white", font=POLICE_PETITE,
                 wraplength=380, justify="left", padx=8, pady=5).pack()
        # Recalée pour ne pas sortir de l'écran (noms de la colonne de droite)
        bulle.update_idletasks()
        x = min(event.x_root + 12, self.root.winfo_screenwidth() - bulle.winfo_reqwidth() - 8)
        y = event.y_root + 18
        if y + bulle.winfo_reqheight() > self.root.winfo_screenheight() - 40:
            y = event.y_root - bulle.winfo_reqheight() - 10
        bulle.geometry(f"+{max(0, x)}+{y}")
        self._bulle = bulle

    def _bulle_masquer(self, *_):
        if getattr(self, "_bulle", None) is not None:
            self._bulle.destroy()
            self._bulle = None

    def _retirer_fichiers(self):
        a_retirer = {self.lignes[i] for i in self.arbre.selection() if i in self.lignes}
        self.fichiers_trad = [p for p in self.fichiers_trad if p not in a_retirer]
        # Rajouté plus tard, le fichier sera retraduit
        self.resultats = {k: v for k, v in self.resultats.items() if k[0] not in a_retirer}
        self.echecs = {k: v for k, v in self.echecs.items() if k[0] not in a_retirer}
        self._rafraichir_taches()

    def _vider_fichiers(self):
        self.fichiers_trad = []
        self.resultats, self.echecs = {}, {}
        # Les noms proposés par la détection partent avec les fichiers ; ceux que l'utilisateur a
        # ajoutés, cochés / décochés ou dont il a réglé le genre restent (ce sont ses choix)
        gardes = self.noms_touches | self.genres_touches
        for nom in [n for n in self.noms_vars if n not in gardes]:
            self.noms_blocs.pop(nom).destroy()
            for d in (self.noms_vars, self.noms_cases, self.noms_lbl_genre, self.noms_genres,
                      self.noms_exemples, self.noms_motifs):
                d.pop(nom, None)
        self._disposer_noms(forcer=True)
        self._compter_noms()
        self._rafraichir_taches()

    def _verrouiller(self, en_cours):
        etat = "disabled" if en_cours else "normal"
        for w in (self.btn_lancer, self.btn_ajouter, self.btn_retirer, self.btn_vider, self.entry_nom,
                  self.btn_nom_ajouter, *self.cases, *self.noms_cases.values()):
            w.configure(state=etat)
        self.cb_source.configure(state="disabled" if en_cours else "readonly")
        self.cb_moteur.configure(state="disabled" if en_cours else "readonly")
        self.btn_arreter.configure(state="normal" if en_cours else "disabled")

    def run_translation(self):
        if not self.taches or self.travail_en_cours:
            return
        moteur = self.moteur_var.get()
        if moteur == MOTEUR_HORS_LIGNE and not HORS_LIGNE_DISPONIBLE:
            messagebox.showwarning("Moteur hors ligne", "Le moteur hors ligne a besoin de deux bibliothèques "
                                   f"(~140 Mo). Installez-les dans un terminal :\n\n{COMMANDE_INSTALLATION}")
            return
        if moteur == MOTEUR_HORS_LIGNE and self._code_source() == "auto":
            messagebox.showwarning("Moteur hors ligne", "Le moteur hors ligne ne devine pas la langue : "
                                   "choisissez la langue d'origine.")
            return
        if moteur == MOTEUR_HORS_LIGNE:
            manquants = modeles_manquants(self._code_source(), {LANGUAGES[t.cible] for t in self.taches})
            if manquants:
                liste = "\n".join(f"• {nom_langue(s)} → {nom_langue(c)}" for s, c in manquants)
                n = len(manquants)
                if not messagebox.askyesno(
                        "Téléchargement nécessaire",
                        f"Le moteur hors ligne doit d'abord télécharger {n} modèle{'s' if n > 1 else ''} de traduction "
                        f"(une seule fois, environ 100 Mo chacun, depuis le catalogue Argos Translate) :\n\n{liste}\n\n"
                        f"Ils seront rangés dans :\n{DOSSIER_MODELES}\n\nTélécharger maintenant ?"):
                    self._statut("Téléchargement des modèles refusé : rien n'a été lancé.", "info")
                    return
        # Un fichier de sortie propre à chaque traduction, même si deux sources portent presque le même nom
        for t, sortie in zip(self.taches, attribuer_sorties([(t.chemin, LANGUAGES[t.cible]) for t in self.taches])):
            t.sortie = sortie
        existants = [t.sortie for t in self.taches if t.sortie.exists()]
        if existants:
            liste = "\n".join(f"• {s.name}" for s in existants[:6]) + ("\n…" if len(existants) > 6 else "")
            n = len(existants)
            if not messagebox.askyesno(
                    "Fichiers existants",
                    f"{n} fichier{'s' if n > 1 else ''} traduit{'s' if n > 1 else ''} existe{'nt' if n > 1 else ''} "
                    f"déjà et sera{'ont' if n > 1 else ''} remplacé{'s' if n > 1 else ''} :\n\n{liste}\n\nContinuer ?"):
                return
        self.travail_en_cours = True
        self._serie = {t.iid: t for t in self.taches}
        self.echecs = {}
        for t in self.taches:  # les erreurs de la série précédente s'effacent
            self.arbre.set(t.iid, "etat", "En attente")
            self.arbre.item(t.iid, tags=())
        self.arret.clear()
        self._verrouiller(True)
        self.barre_prog["value"] = 0
        self._prog = None
        self._animer()
        # Tout ce dont le thread a besoin est lu ICI, dans le thread de l'interface
        noms = self._noms()
        genres = {n: self.noms_genres[n] for n in noms if self.noms_genres.get(n)}
        self._lancer_fil(self._travail, list(self.taches), self._code_source(), noms, genres, moteur)

    def _arreter(self):
        self.arret.set()  # l'animation affiche alors « Arrêt en cours… »
        self.btn_arreter.configure(state="disabled")

    def _travail(self, taches, code_source, noms, genres, moteur):
        """Thread de traduction : enchaîne les tâches une par une."""
        poster = self.messages.put
        signaler = lambda texte: poster(("info", texte))
        sources = {}  # un fichier traduit en 3 langues n'est lu qu'une fois
        reussies = 0
        bloque = False
        secours = False  # passé sur le hors ligne parce que Google bloquait
        cadence = Cadence()  # partagée par toutes les tâches Google de la série
        for n, tache in enumerate(taches, 1):
            if self.arret.is_set() or bloque:
                poster(("etat", tache.iid, "Non lancée" if bloque else "Annulée", "muet"))
                continue
            poster(("debut", tache.iid, n, len(taches)))
            code_cible = LANGUAGES[tache.cible]
            while True:  # au plus 2 tours : Google, puis le hors ligne si Google bloque
                try:
                    if tache.chemin not in sources:
                        sources[tache.chemin] = lire_srt(tache.chemin)[0]
                    subs = copy.deepcopy(sources[tache.chemin])
                    if moteur == MOTEUR_HORS_LIGNE:
                        # Passé là tout seul (secours) : seulement avec les modèles déjà installés
                        modeles = chaine_modeles(code_source, code_cible, signaler, self.arret,
                                                 telechargement_permis=not secours)
                        # Prénoms de remplacement compris : « Greta. » tout seul reste « Greta. »
                        trad = Traducteur(code_source, code_cible, self.arret, signaler=signaler,
                                          fonction=fonction_hors_ligne(modeles, [*noms, *TOUS_LES_SUBSTITUTS]),
                                          cadence=Cadence(0))
                    else:
                        trad = Traducteur(code_source, code_cible, self.arret, signaler=signaler, cadence=cadence)
                    manquants = traduire_sous_titres(subs, trad, lambda fait, total: poster(("prog", fait, total)),
                                                     noms=noms, genres=genres)
                    sortie = tache.sortie
                    subs.save(str(sortie), encoding="utf-8")
                    texte = f"✓ {sortie.name}" + ("  · hors ligne" if secours else "")
                    if trad.erreurs:
                        texte += f"  ({trad.erreurs} ligne{'s' if trad.erreurs > 1 else ''} non traduite{'s' if trad.erreurs > 1 else ''})"
                    if manquants:
                        texte += f"  ({resume_noms_manquants(manquants)})"
                    poster(("etat", tache.iid, texte, "ok"))
                    reussies += 1
                except Interrompu:
                    poster(("etat", tache.iid, "Annulée", "muet"))
                except TropDeRequetes:
                    if HORS_LIGNE_DISPONIBLE and code_source != "auto" \
                            and not modeles_manquants(code_source, [code_cible]):
                        # Secours : on refait cette tâche (et les suivantes) avec le moteur hors ligne
                        moteur, secours = MOTEUR_HORS_LIGNE, True
                        signaler("Google refuse encore : passage au moteur hors ligne")
                        continue
                    bloque = True  # inutile d'enchaîner : les tâches suivantes seraient refusées aussi
                    poster(("etat", tache.iid, "Refusée par Google malgré les pauses", "erreur"))
                except ModeleIndisponible as e:
                    poster(("etat", tache.iid, f"Hors ligne impossible : {e}", "erreur"))
                except requests.RequestException as e:
                    journal.noter(f"Traduction de {tache.chemin.name}", e)
                    poster(("etat", tache.iid, f"Erreur réseau : {type(e).__name__}", "erreur"))
                except Exception as e:
                    journal.noter(f"Traduction de {tache.chemin.name}", e)
                    poster(("etat", tache.iid, f"Erreur : {e}", "erreur"))
                break
        poster(("fin", reussies, len(taches), self.arret.is_set(), bloque, secours))

    def _msg_etat(self, iid, texte, tag):
        t = self._serie.get(iid)
        if t and tag == "ok":  # retenu : ne sera pas relancé à la prochaine série
            self.resultats[(t.chemin, t.cible)] = (texte, tag)
        elif t and tag in ("erreur", "muet"):
            self.echecs[(t.chemin, t.cible)] = (texte, tag)
        if self.arbre.exists(iid):
            self.arbre.set(iid, "etat", texte)
            self.arbre.item(iid, tags=(tag,))
            self.arbre.see(iid)

    def _msg_debut(self, iid, n, nb):
        self._prog = {"iid": iid, "n": n, "nb": nb, "fait": 0, "total": 0,
                      "debut": time.monotonic(), "info": ""}
        self._msg_etat(iid, "En cours…", "encours")
        self.barre_prog["value"] = (n - 1) / nb * 100

    def _msg_info(self, texte):
        if self._prog:
            self._prog["info"] = texte

    def _msg_prog(self, fait, total):
        p = self._prog
        p.update(fait=fait, total=total, info="")
        part = fait / total if total else 1
        self.barre_prog["value"] = ((p["n"] - 1) + part) / p["nb"] * 100
        if self.arbre.exists(p["iid"]):
            self.arbre.set(p["iid"], "etat", f"En cours… {int(part * 100)} %")

    def _animer(self):
        """Toutes les 150 ms : petit sablier qui tourne + où on en est. Preuve que rien n'est figé."""
        if not self.travail_en_cours:
            return
        self._tour = (self._tour + 1) % 4
        p = self._prog
        alerte = False
        if self.arret.is_set():
            texte = "Arrêt en cours…"
        elif not p:
            texte = "Démarrage…"
        else:
            ecoule = time.monotonic() - p["debut"]
            morceaux = [f"Traduction {p['n']}/{p['nb']}"]
            if p["total"]:
                morceaux.append(f"{p['fait']}/{p['total']} sous-titres")
            if p["info"]:
                morceaux.append(p["info"])
                alerte = True
            elif p["fait"]:
                morceaux.append(f"encore ~{duree_lisible(ecoule / p['fait'] * (p['total'] - p['fait']))}")
            else:
                morceaux.append(f"premier lot en cours… {int(ecoule)} s")
            texte = " · ".join(morceaux)
        self.lbl_prog.configure(text=f"{'◐◓◑◒'[self._tour]}  {texte}",
                                foreground=C["alerte"] if alerte else C["muet"])
        self.root.after(150, self._animer)

    def _msg_fin(self, reussies, total, annule, bloque, secours):
        self.travail_en_cours = False
        self._prog = None
        self._serie = {}
        self._verrouiller(False)
        # Remet la file à jour : fichiers ouverts pendant la série, tâches réussies à ne pas refaire
        self._rafraichir_taches()
        self.lbl_prog.configure(foreground=C["muet"])
        if bloque:
            self.lbl_prog.configure(text=f"Interrompu · {reussies}/{total} terminée(s)")
            conseil = ("réessayez plus tard, ou choisissez la langue d'origine pour permettre le moteur hors ligne"
                       if HORS_LIGNE_DISPONIBLE else "réessayez dans un moment")
            self._statut(f"Google refuse encore après plusieurs essais : {conseil}.", "erreur")
        elif secours and not annule:
            self.barre_prog["value"] = 100
            self.lbl_prog.configure(text=f"Terminé · {reussies}/{total} réussie(s)")
            self._statut("Google refusait malgré les pauses : traductions faites avec le moteur hors ligne.", "erreur")
        elif annule:
            self.lbl_prog.configure(text=f"Arrêté · {reussies}/{total} terminée(s)")
            self._statut("Traductions arrêtées.", "info")
        else:
            self.barre_prog["value"] = 100
            self.lbl_prog.configure(text=f"Terminé · {reussies}/{total} réussie(s)")
            self._statut(f"{reussies} traduction(s) enregistrée(s) à côté des fichiers d'origine.",
                         "ok" if reussies == total else "erreur")
