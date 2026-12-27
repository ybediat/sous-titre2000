"""Lisibilité des sous-titres : répliques trop rapides, qui se chevauchent, ou aux lignes trop longues.

Seules la fin d'une réplique et la place de ses retours à la ligne changent : jamais son début, qui suit la voix,
ni ses mots. Ce qui ne peut pas être corrigé sans risque est laissé tel quel et compté."""

import re
import unicodedata
from dataclasses import dataclass

from commun import normaliser
from fichier_srt import Heure
from recalage import RE_BALISES, texte_brut
from traduction import LONGUEUR_LIGNE_MAX, meilleure_coupe

VITESSE_MAX = 20            # caractères par seconde : au-delà, on n'a pas le temps de lire
VITESSE_VISEE = 17          # quand on allonge une réplique trop rapide
DUREE_MIN = 1000            # millisecondes : en dessous, la réplique clignote
ECART = 80                  # millisecondes laissées avant la réplique suivante quand on allonge
CHEVAUCHEMENT_INFIME = 200  # millisecondes : simple imprécision, toujours retirée

# « {\an8} » : texte placé ailleurs dans l'image (panneau, chanson), affiché exprès en même temps qu'un autre
RE_PLACE = re.compile(r"\{[^}]*\\(?:an?\d|pos|move)", re.I)
RE_DIALOGUE = re.compile(r"^\s*[-–—]", re.M)


def longueur(texte):
    """Nombre de caractères à lire, sans les balises. Un caractère chinois ou japonais compte double."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in texte_brut(texte))


def _pluriel(n, un, plusieurs):
    return f"{n} {plusieurs if n > 1 else un}"


@dataclass
class Bilan:
    # Corrigé
    allongees: int = 0
    separees: int = 0
    recoupees: int = 0
    # Laissé tel quel
    rapides: int = 0
    chevauchements: int = 0
    longues: int = 0

    @property
    def corrections(self):
        return self.allongees + self.separees + self.recoupees

    @property
    def restes(self):
        return self.rapides + self.chevauchements + self.longues

    def corrige(self):
        """« 3 affichées plus longtemps, 1 chevauchement retiré » ; vide si rien n'a changé."""
        return ", ".join(t for n, t in (
            (self.allongees, _pluriel(self.allongees, "réplique affichée plus longtemps",
                                      "répliques affichées plus longtemps")),
            (self.separees, _pluriel(self.separees, "chevauchement retiré", "chevauchements retirés")),
            (self.recoupees, _pluriel(self.recoupees, "réplique mieux coupée en deux lignes",
                                      "répliques mieux coupées en deux lignes"))) if n)

    def reste(self):
        """Ce qui n'a pas pu être corrigé ; vide s'il n'y a rien."""
        return ", ".join(t for n, t in (
            (self.rapides, _pluriel(self.rapides, "réplique trop rapide", "répliques trop rapides")),
            (self.chevauchements, _pluriel(self.chevauchements, "chevauchement", "chevauchements")),
            (self.longues, _pluriel(self.longues, "réplique trop longue", "répliques trop longues"))) if n)

    def resume(self):
        """Pour un message ; vide s'il n'y a rien à dire."""
        corrige, reste = self.corrige(), self.reste()
        return " ; ".join(t for t in (f"lisibilité : {corrige}" if corrige else "",
                                      f"{'reste' if corrige else 'lisibilité, reste'} {reste}" if reste else "") if t)


def recouper(texte):
    """Le même texte sur deux lignes équilibrées si l'une dépasse la longueur maximale. Inchangé si c'est un
    dialogue (une ligne par personne), s'il ne tient pas en deux lignes, ou si une balise gêne."""
    if all(longueur(l) <= LONGUEUR_LIGNE_MAX for l in texte.split("\n")) or RE_DIALOGUE.search(texte_dialogue(texte)):
        return texte
    # Balises remplacées par un caractère chacune : leurs espaces ne sont pas des endroits où couper
    balises = []

    def garder(m):
        balises.append(m.group(0))
        return "\ue000"
    if "\ue000" in texte:
        return texte
    mots = [m for m in re.split(r"[ \t\n]+", RE_BALISES.sub(garder, texte)) if m]
    nus = [m.replace("\ue000", "") for m in mots]
    if not all(nus):        # balise isolée entre deux espaces
        return texte
    nu = " ".join(nus)
    coupe = meilleure_coupe(nu, len(nu) / 2, LONGUEUR_LIGNE_MAX)
    if coupe is None or max(longueur(nu[:coupe]), longueur(nu[coupe:])) > LONGUEUR_LIGNE_MAX:
        return texte
    n = nu[:coupe].count(" ") + 1
    reste = iter(balises)
    return re.sub("\ue000", lambda _: next(reste), " ".join(mots[:n]) + "\n" + " ".join(mots[n:]))


def texte_dialogue(texte):
    """Le texte sans balises, lignes gardées : « <i>- Oui.</i> » commence bien par un tiret."""
    return RE_BALISES.sub("", texte)


def _trop_rapide(texte, duree):
    return duree <= 0 or longueur(texte) * 1000 > VITESSE_MAX * duree


def corriger(subs):
    """Corrige `subs` sur place et renvoie un Bilan. Refaire la même correction ne change plus rien."""
    bilan = Bilan()
    # Un fichier mal trié se lit quand même dans l'ordre du temps ; l'ordre du fichier, lui, ne change pas
    ordre = sorted((s for s in subs if normaliser(texte_brut(s.text))), key=lambda s: s.start)
    for k, s in enumerate(ordre):
        debut, fin = s.start.ordinal, s.end.ordinal
        suivant = ordre[k + 1] if k + 1 < len(ordre) else None
        # --- Chevauchement ---
        if suivant and fin > suivant.start.ordinal and not (RE_PLACE.search(s.text) or RE_PLACE.search(suivant.text)
                                                            or s.position or suivant.position):
            limite = suivant.start.ordinal
            reste = limite - debut
            infime = fin - limite <= CHEVAUCHEMENT_INFIME and reste >= (fin - debut) / 2
            if infime or (reste >= DUREE_MIN and not _trop_rapide(s.text, reste)):
                fin = limite
                bilan.separees += 1
            else:           # la raccourcir la rendrait illisible : deux répliques vraiment simultanées
                bilan.chevauchements += 1
        # --- Trop courte ou trop rapide : elle reste affichée dans le silence qui suit ---
        rapide = _trop_rapide(s.text, fin - debut)
        if rapide or fin - debut < DUREE_MIN:
            voulue = DUREE_MIN
            if rapide:
                voulue = max(voulue, -(-longueur(s.text) * 1000 // VITESSE_VISEE))
            nouvelle = debut + voulue
            if suivant:
                nouvelle = min(nouvelle, suivant.start.ordinal - ECART)
            if nouvelle > fin:
                fin = nouvelle
                bilan.allongees += 1
            if _trop_rapide(s.text, fin - debut):
                bilan.rapides += 1
        if fin != s.end.ordinal:
            s.end = Heure(fin)
        # --- Lignes ---
        texte = recouper(s.text)
        if texte != s.text:
            s.text = texte
            bilan.recoupees += 1
        elif any(longueur(l) > LONGUEUR_LIGNE_MAX for l in texte.split("\n")):
            bilan.longues += 1
    return bilan
