"""Un recalage en cours : les repères posés sur un SRT et ce qu'on en déduit (sans interface).

Un repère dit « cette réplique s'entend à telle heure ». Un seul décale tout le fichier ; à partir de deux, la
différence de vitesse est corrigée aussi. Le calcul lui-même est dans recalage.py."""

import copy
from bisect import bisect_right
from pathlib import Path

from calage_son import CALME_AVANT, RAYON
from commun import chemin_version, secondes
from fichier_srt import Heure
from lisibilite import corriger
from recalage import (
    alerte_points_proches, calculer_recalage, choisir_ancres, choisir_validation, derive_possible, lire_srt, texte_brut
)

ECART_MEME_REPERE = 20.0    # secondes : reposer une réplique si proche d'un repère remplace ce repère


class RecalageImpossible(ValueError):
    """Expliqué à l'utilisateur tel quel."""


class SessionRecalage:
    def __init__(self, chemin):
        self.chemin = Path(chemin)
        self.subs, self.encodage = lire_srt(chemin)
        if not len(self.subs):
            raise ValueError("aucun sous-titre trouvé dans ce fichier.")
        self._date = self.chemin.stat().st_mtime_ns
        self._preparer()

    def perime(self):
        """Le fichier a été modifié depuis par un autre programme."""
        try:
            return self.chemin.stat().st_mtime_ns != self._date
        except OSError:
            return False

    def _preparer(self):
        self.textes = [texte_brut(s.text) for s in self.subs]
        self.debuts = [secondes(s.start) for s in self.subs]
        self.fins = [secondes(s.end) for s in self.subs]
        # Un fichier mal trié s'affiche et se lit quand même dans l'ordre du temps
        self.ordre = sorted(range(len(self.subs)), key=self.debuts.__getitem__)
        self._tries = [self.debuts[i] for i in self.ordre]
        self.fin = max(self.fins)
        self._lisibilite = None
        self.zones = choisir_ancres(self.subs)      # par tranche du film : répliques possibles, la meilleure d'abord
        self.recommencer()

    def recommencer(self):
        self.reperes = {}                           # rang du sous-titre -> heure dans la vidéo
        self.choix = [0] * len(self.zones)
        self.echelle, self.decalage, self.simple = 1.0, 0.0, True

    # --- Lecture ---
    def debut(self, i):
        """Heure où le sous-titre i s'affiche avec les repères actuels."""
        return self.debuts[i] * self.echelle + self.decalage

    def fin_de(self, i):
        return self.fins[i] * self.echelle + self.decalage

    def visibles(self, t0, t1):
        """Rangs des sous-titres affichés entre deux heures de la vidéo, dans l'ordre."""
        if self.echelle <= 0:
            return []
        a = bisect_right(self._tries, (t0 - self.decalage) / self.echelle)
        b = bisect_right(self._tries, (t1 - self.decalage) / self.echelle)
        while a > 0 and self.fin_de(self.ordre[a - 1]) > t0:        # commencé avant t0, encore affiché
            a -= 1
        return self.ordre[a:b]

    def a_l_heure(self, t):
        """Rang du sous-titre affiché à l'heure t, ou None."""
        return next((i for i in reversed(self.visibles(t, t)) if self.debut(i) <= t < self.fin_de(i)), None)

    # --- Répliques conseillées ---
    def conseillee(self, k):
        return self.zones[k][self.choix[k]]

    def conseillees(self):
        return [self.conseillee(k) for k in range(len(self.zones))]

    def autre_replique(self, k):
        """Propose la réplique suivante de la même tranche ; son repère éventuel est retiré."""
        self.retirer(self.conseillee(k))
        self.choix[k] = (self.choix[k] + 1) % len(self.zones[k])
        return self.conseillee(k)

    def prochaine(self):
        """Première tranche sans repère à proximité, ou None."""
        for k in range(len(self.zones)):
            i = self.conseillee(k)
            if not any(j == i or abs(self.debuts[j] - self.debuts[i]) < ECART_MEME_REPERE for j in self.reperes):
                return k
        return None

    def controle(self):
        """Sous-titre qui n'a pas servi au calcul, pour vérifier le résultat ; None si le fichier est trop court."""
        i = choisir_validation(self.subs, sorted({*self.conseillees(), *self.reperes}))
        return None if i in self.reperes else i

    # --- Repères ---
    def voisins(self, i):
        """Repères que la réplique i remplacerait."""
        return [j for j in self.reperes if j != i and abs(self.debuts[j] - self.debuts[i]) < ECART_MEME_REPERE]

    def contredit(self, i, t):
        """Vrai si un autre repère rend l'heure t impossible : les répliques se suivent dans le même ordre."""
        voisins = self.voisins(i)
        return any(j != i and j not in voisins
                   and ((h - t) * (self.debuts[j] - self.debuts[i]) < 0 or abs(h - t) < 0.05)
                   for j, h in self.reperes.items())

    def poser(self, i, t):
        for j in self.voisins(i):
            del self.reperes[j]
        self.reperes[i] = max(0.0, t)
        self._calculer()

    def remettre(self, reperes):
        self.reperes = dict(reperes)
        self._calculer()

    def retirer(self, i):
        if self.reperes.pop(i, None) is not None:
            self._calculer()

    def _calculer(self):
        points = self.points()
        if points:
            self.echelle, self.decalage, self.simple = calculer_recalage(points)
        else:
            self.echelle, self.decalage, self.simple = 1.0, 0.0, True

    def points(self):
        return [(self.debuts[i], t) for i, t in sorted(self.reperes.items())]

    def ecart(self, t_fichier):
        """Décalage (secondes) appliqué à une heure du fichier."""
        return t_fichier * self.echelle + self.decalage - t_fichier

    def inhabituel(self):
        """Une vitesse si différente vient presque toujours d'un repère mal posé."""
        return len(self.reperes) > 1 and not 0.9 < self.echelle < 1.1

    def imprecision(self):
        """Décalage possible (secondes) en fin de film, vu l'écart entre les repères."""
        return derive_possible(self.points(), self.fin)

    def alerte(self):
        return alerte_points_proches(self.points(), self.fin, self.simple) if len(self.reperes) > 1 else None

    def rayon_de_calage(self, i):
        """Jusqu'où chercher le début de la voix (secondes) ; 0 si la réplique ne suit pas un silence : le son
        ne montrerait que le début de la réplique d'avant."""
        rang = self.ordre.index(i)
        rayon = RAYON
        if rang > 0:
            avant = self.ordre[rang - 1]
            if self.debuts[i] - self.fins[avant] < CALME_AVANT:
                return 0
            rayon = min(rayon, (self.debuts[i] - self.debuts[avant]) / 2)
        if rang + 1 < len(self.ordre):      # à mi-chemin des répliques voisines, on trouverait la leur
            rayon = min(rayon, (self.debuts[self.ordre[rang + 1]] - self.debuts[i]) / 2)
        return max(0, rayon)

    # --- Enregistrement : toujours un nouveau fichier ---
    def enregistrer(self):
        """Écrit le SRT recalé, lisibilité corrigée. Renvoie (chemin, nombre de sous-titres retirés car avant le début
        du film, Bilan de lisibilité)."""
        if not self.reperes:
            raise RecalageImpossible("Posez d'abord un repère.")
        if self.echelle <= 0:
            raise RecalageImpossible("Deux repères se contredisent. Vérifiez les heures relevées.")
        subs = copy.deepcopy(self.subs)
        for s in subs:
            s.start = Heure(round(max(0.0, secondes(s.start) * self.echelle + self.decalage) * 1000))
            s.end = Heure(round(max(0.0, secondes(s.end) * self.echelle + self.decalage) * 1000))
        gardes = [s for s in subs if s.end.ordinal > 0]     # avant le début du film, ils s'empileraient à zéro
        retires = len(subs) - len(gardes)
        if not gardes:
            raise RecalageImpossible("Avec ces repères, tous les sous-titres tomberaient avant le début de la vidéo.")
        if retires:
            subs.data = gardes
            for n, s in enumerate(subs, 1):
                s.index = n
        bilan = corriger(subs)
        return self._ecrire(subs, "recale"), retires, bilan

    def trier(self):
        """Écrit le SRT trié et renuméroté."""
        subs = copy.deepcopy(self.subs)
        subs.data = [subs[i] for i in self.ordre]
        for n, s in enumerate(subs, 1):
            s.index = n
        return self._ecrire(subs, "recompte")

    def lisibilite(self):
        """Ce que la correction de la lisibilité changerait, et ce qu'elle laisserait (Bilan)."""
        if self._lisibilite is None:
            self._lisibilite = corriger(copy.deepcopy(self.subs))
        return self._lisibilite

    def rendre_lisible(self):
        """Écrit le SRT à la lisibilité corrigée. Renvoie (chemin, Bilan)."""
        subs = copy.deepcopy(self.subs)
        bilan = corriger(subs)
        return self._ecrire(subs, "lisible"), bilan

    def _ecrire(self, subs, etiquette):
        sortie = chemin_version(self.chemin, etiquette)
        subs.save(str(sortie), encoding="utf-8")
        return sortie
