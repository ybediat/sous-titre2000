"""Files d'attente de vidéos (téléchargements, vidéos locales) : la liste, la barre et l'enchaînement."""

import threading
from tkinter import ttk

import requests

import journal
from commun import Interrompu
from theme import C

COULEURS_GENRE = {"info": "muet", "ok": "succes", "erreur": "danger"}


def creer_liste(cadre, colonnes, **options):
    """Tableau avec sa barre de défilement et ses couleurs. colonnes : (nom, titre, largeur[, extensible])."""
    liste = ttk.Treeview(cadre, columns=[c[0] for c in colonnes], show="headings", selectmode="extended", **options)
    for nom, titre, largeur, *extensible in colonnes:
        liste.heading(nom, text=titre, anchor="w")
        liste.column(nom, width=largeur, stretch=extensible[0] if extensible else True, anchor="w")
    defil = ttk.Scrollbar(cadre, orient="vertical", command=liste.yview)
    liste.configure(yscrollcommand=defil.set)
    liste.pack(side="left", fill="both", expand=True)
    defil.pack(side="right", fill="y")
    for tag, couleur in (("ok", "succes"), ("erreur", "danger"), ("encours", "accent"), ("muet", "muet")):
        liste.tag_configure(tag, foreground=C[couleur])
    return liste


class Suivi:
    """Une barre de progression et le message qui va avec."""

    def __init__(self, barre, message):
        self.barre, self.message = barre, message

    def attendre(self, texte):
        """Étape sans pourcentage : la barre va et vient."""
        if str(self.barre["mode"]) != "indeterminate":
            self.barre.configure(mode="indeterminate")
            self.barre.start(12)
        self.message.configure(text=texte, foreground=C["muet"])

    def avancer(self, pourcent, *morceaux, vitesse="", reste=""):
        """pourcent : nombre ou « 12.3% ». « NA » / « Unknown » : ce que yt-dlp ne sait pas, non affiché."""
        self._arreter_va_et_vient()
        try:
            self.barre["value"] = float(str(pourcent).rstrip("%"))
        except ValueError:
            pass
        morceaux = list(morceaux)
        if vitesse and vitesse not in ("NA", "Unknown B/s"):
            morceaux.append(vitesse)
        if reste and reste not in ("NA", "Unknown"):
            morceaux.append(f"reste {reste}")
        self.message.configure(text=" · ".join(morceaux), foreground=C["muet"])

    def finir(self, texte, genre, valeur=0):
        self._arreter_va_et_vient()
        self.barre["value"] = valeur
        self.message.configure(text=texte, foreground=C[COULEURS_GENRE[genre]])

    def _arreter_va_et_vient(self):
        if str(self.barre["mode"]) != "determinate":
            self.barre.stop()
            self.barre.configure(mode="determinate")


class FileTravaux:
    """Traite des vidéos l'une après l'autre. Une vidéo ratée est notée et la suivante démarre ; après un
    arrêt, relancer reprend celles qui attendent.

    travail(iid, t) : le traitement d'une vidéo, dans un fil ; il finit par poster un message qui
    appelle terminer() ou echouer(). fait : « téléchargée », « traitée ». maj() : boutons à rafraîchir."""

    def __init__(self, app, travail, fait, maj):
        self.app, self.travail, self.fait, self.maj = app, travail, fait, maj
        self.arret = threading.Event()
        self.en_cours = False
        self.travaux = {}           # iid -> travail (réglages propres à l'onglet, et « etat »)
        self.bilan = [0, 0]         # [réussis, ratés] de la série en cours
        self.liste = self.suivi = None      # posés à la construction de l'onglet

    def poser(self, liste, suivi):
        self.liste, self.suivi = liste, suivi

    # --- contenu ---
    def ajouter(self, valeurs, travail):
        """valeurs : les colonnes de la ligne, sauf l'état."""
        iid = self.liste.insert("", "end", values=(*valeurs, "En attente"), tags=("muet",))
        self.travaux[iid] = {**travail, "etat": "attente"}
        self.liste.see(iid)
        return iid

    def retirer(self, lignes):
        """Enlève des vidéos de la file, sauf celle qui est en cours."""
        for iid in list(lignes):
            if iid in self.retirables():
                del self.travaux[iid]
                self.liste.delete(iid)
        self.maj()

    def retirables(self):
        return [iid for iid, t in self.travaux.items() if t["etat"] != "encours"]

    def en_attente(self):
        return any(t["etat"] == "attente" for t in self.travaux.values())

    def restants(self):
        """Travaux en attente ou en cours."""
        return [t for t in self.travaux.values() if t["etat"] in ("attente", "encours")]

    def etat_ligne(self, iid, texte, tag):
        if self.liste.exists(iid):
            self.liste.set(iid, "etat", texte)
            self.liste.item(iid, tags=(tag,))

    # --- enchaînement ---
    def lancer(self):
        self.en_cours = True
        self.bilan = [0, 0]
        self.arret.clear()
        self.suivi.attendre("Démarrage de la file…")
        self.suivant()

    def suivant(self):
        """Lance la prochaine vidéo en attente (dans l'ordre de la liste), ou clôt la série."""
        iid = None
        if not self.arret.is_set():
            iid = next((i for i in self.liste.get_children()
                        if self.travaux.get(i, {}).get("etat") == "attente"), None)
        if iid is None:
            self._cloturer()
            return
        self.travaux[iid]["etat"] = "encours"
        self.etat_ligne(iid, "Démarrage…", "encours")
        self.liste.see(iid)
        self.maj()
        self.app._lancer_fil(self.travail, iid, dict(self.travaux[iid]))

    def prefixe(self):
        fait = sum(self.bilan)
        return f"Vidéo {fait + 1}/{fait + len(self.restants())}"

    def informer(self, iid, texte):
        """Étape sans pourcentage de la vidéo en cours."""
        self.suivi.attendre(f"{self.prefixe()} · {texte}")
        self.etat_ligne(iid, texte.rstrip("…").split(" (")[0] + "…", "encours")

    # Ces deux méthodes passent toujours la main à la vidéo suivante (finally) : sinon une erreur ici
    # laisserait la file « en cours » pour toujours, boutons grisés jusqu'à la fermeture.
    def terminer(self, iid, rendre_compte):
        """rendre_compte(t) -> (texte, tag) de la ligne ; t : le travail, ou {} s'il a disparu."""
        try:
            t = self.travaux.get(iid, {})
            t["etat"] = "fait"
            self.bilan[0] += 1
            self.etat_ligne(iid, *rendre_compte(t))
        finally:
            self.suivant()

    def echouer(self, iid, e):
        try:
            journal.noter("Vidéo de la file en échec", e)
            t = self.travaux.get(iid, {})
            if isinstance(e, Interrompu):       # arrêt demandé : la vidéo reprendra à la prochaine série
                t["etat"] = "attente"
                self.etat_ligne(iid, "En attente (arrêtée)", "muet")
            else:
                t["etat"] = "erreur"
                self.bilan[1] += 1
                raison = f"erreur réseau ({type(e).__name__})" if isinstance(e, requests.RequestException) else str(e)
                self.etat_ligne(iid, f"Échec : {raison}", "erreur")
        finally:
            self.suivant()

    def _cloturer(self):
        self.en_cours = False
        reussis, rates = self.bilan
        if self.arret.is_set():
            texte, genre = f"File arrêtée · {reussis} vidéo(s) {self.fait}(s)", "info"
        else:
            texte = f"File terminée · {reussis} vidéo(s) {self.fait}(s)" + (f", {rates} en échec" if rates else "")
            genre = "erreur" if rates else "ok"
        self.suivi.finir(texte, genre, 0 if self.arret.is_set() else 100)
        self.app._statut(texte, genre)
        self.maj()
