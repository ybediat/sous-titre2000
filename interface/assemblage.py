"""Fenêtre « Assembler le MKV » : ce qui ira dans le fichier final, avant de le lancer."""

from PySide6.QtWidgets import QDialog, QGridLayout

from bibliotheque import JAMAIS
from telechargement import chemin_resultat_local, libelle_sous_titres, nom_langue

from .outils_ui import SuiviMuet, bouton, case, colonne, en_fond, ligne, texte


class Assemblage(QDialog):
    def __init__(self, app, film, niveau, encodeur):
        super().__init__(app)
        self.app, self.film, self.niveau, self.encodeur = app, film, niveau, encodeur
        self.infos = None
        self.setWindowTitle("Assembler le MKV")
        self.setFixedWidth(620)
        d = colonne(self, 24, 16)
        d.addWidget(texte(film.nom_complet(), "titre"))
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(12)
        g.setColumnStretch(1, 1)
        d.addLayout(g)
        i = film.infos
        g.addWidget(texte("Image", "gras", retour=False), 0, 0)
        g.addWidget(texte(", ".join(x for x in (i.get("resolution"), f"allégée en HEVC ({niveau.lower()})" if niveau else
                                                f"{film.codec()} telle quelle".strip()) if x)), 0, 1)
        g.addWidget(texte("Son", "gras", retour=False), 1, 0)
        langues = [nom_langue(l) for l, _ in i.get("audios") or [] if l and l != "und"]
        g.addWidget(texte((", ".join(dict.fromkeys(langues)) + ", " if langues else "") + "sans changement"), 1, 1)
        g.addWidget(texte("Sous-titres", "gras", retour=False), 2, 0)
        choix = colonne(espace=6)
        self.cases = []
        for p in film.pistes:
            c = case(p.nom + (", jamais vérifié" if p.etat == JAMAIS else ""), p.etat != JAMAIS or len(film.pistes) == 1,
                     lambda _: self._maj())
            self.cases.append((c, p))
            choix.addWidget(c)
        if not film.pistes:
            choix.addWidget(texte("Aucun SRT pour ce film", "doux"))
        self.dedans = len(i.get("sous_titres") or [])
        if self.dedans:
            choix.addWidget(texte(f"Ceux déjà dans la vidéo sont gardés ({self.dedans}).", "doux"))
        g.addLayout(choix, 2, 1)
        g.addWidget(texte("Résultat", "gras", retour=False), 3, 0)
        self.resultat = texte("")
        g.addWidget(self.resultat, 3, 1)
        d.addWidget(texte("Le nouveau fichier est créé à côté de l'original, qui n'est pas modifié.", "doux"))
        self.b_lancer = bouton("Assembler", self.lancer, "principal")
        d.addLayout(ligne(self.b_lancer, bouton("Annuler", self.reject), None))
        self._maj()
        en_fond(lambda: app.moteur.analyser_video(film.video, SuiviMuet(), app.arret), self._analysee, lambda e: None)

    def _choisis(self):
        return [p for c, p in self.cases if c.isChecked()]

    def _analysee(self, infos):
        self.infos = infos
        try:
            self._maj()
        except RuntimeError:
            pass        # fenêtre déjà fermée

    def _maj(self):
        choisis = self._choisis()
        self.b_lancer.setEnabled(bool(choisis or self.niveau))
        self.b_lancer.setToolTip("" if choisis or self.niveau else "Cochez un sous-titre, ou choisissez un allègement")
        if self.infos is not None:
            nom = chemin_resultat_local(self.film.video, self.infos, bool(self.niveau), len(choisis)).name
            self.resultat.setText(nom.replace(".", ".\u200b"))      # coupure possible après chaque point

    def lancer(self):
        srts = [(p.chemin, p.code, libelle_sous_titres(p.code, []) if p.code else p.fichier.stem) for p in self._choisis()]
        self.app.lancer_assemblage(self.film, srts, (self.encodeur, self.niveau) if self.niveau else None)
        self.accept()
