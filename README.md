# Sous-titres 2000

Une application pour recaler et traduire des sous-titres SRT, avec un lecteur vidéo intégré. Elle sait aussi télécharger des vidéos et ajouter des sous-titres à celles que vous avez déjà.

Elle fonctionne sous Windows et sous Linux, et son interface est en français.

## Ce qu'elle fait

- **Recalage** : remet un fichier SRT en phase avec le film. Vous indiquez à quel moment apparaissent quelques répliques, à l'image près dans le lecteur intégré, et tout le fichier est corrigé.
- **Traduction** : traduit plusieurs fichiers à la suite, avec Google Traduction ou hors ligne. Langues proposées : français, anglais, espagnol, italien, allemand, néerlandais et portugais.
- **Téléchargement** : récupère une vidéo ou une playlist, avec le choix de la qualité, de la langue audio et des sous-titres, ou seulement le son en MP3.
- **Vidéo locale** : ajoute des sous-titres à une vidéo ou la compresse en HEVC, dans un nouveau fichier MKV. L'original n'est pas modifié.

## Windows : version prête à l'emploi (bêta)

1. Téléchargez l'archive `.zip` de la dernière version dans la page [Releases](https://github.com/ybediat/sous-titre2000/releases).
2. Décompressez-la dans un dossier à vous, puis lancez `SousTitres2000.exe`. Il n'y a rien d'autre à installer.

Windows peut afficher « Windows a protégé votre ordinateur », car l'exe n'est pas signé. Pour l'ouvrir : **Informations complémentaires**, puis **Exécuter quand même**.

C'est une version bêta : gardez une copie de vos fichiers, et signalez les problèmes dans [Issues](https://github.com/ybediat/sous-titre2000/issues).

## Windows : à partir du code

1. Installez [Python](https://www.python.org/downloads/) (l'application est développée avec la version 3.14).
2. Téléchargez ce dépôt (bouton **Code**, puis **Download ZIP**) et décompressez-le.
3. Dans ce dossier, ouvrez un terminal et lancez :

```
python -m pip install requests ctranslate2 sentencepiece python-mpv
python soustitre20003.py
```

Le lecteur intégré a besoin du fichier `libmpv-2.dll`, à copier à côté de l'application. On le trouve dans les archives `mpv-dev-x86_64` de [mpv](https://mpv.io/installation/). Si Stremio est installé, l'application utilise le sien.

Pour obtenir un seul fichier `.exe`, lancez `compiler.bat`. Il faut aussi les Visual Studio Build Tools, et la compilation prend 8 à 15 minutes. L'archive à partager est créée dans le dossier `publication`.

## Linux

Prévu pour Ubuntu 24.04. Téléchargez le dépôt, puis lancez dans son dossier :

```
./lancer.sh
```

Le premier lancement propose d'installer ce qui manque. Pour ajouter l'application au menu : `./lancer.sh --raccourci`.

## Bon à savoir

- `yt-dlp`, `ffmpeg` et les modèles de traduction hors ligne ne sont pas dans ce dépôt. L'application les télécharge à la première utilisation, après vous avoir demandé votre accord.
- Avec Google Traduction, le texte des sous-titres est envoyé à Google. En mode hors ligne, il reste sur votre ordinateur.
- Ne partagez jamais vos fichiers `reglages.json` et `cookies.txt` : un fichier de cookies donne accès à vos comptes.
- Ne téléchargez que des vidéos que vous avez le droit de copier. L'application ne contourne pas les protections anti-copie (DRM).

## Licence

Le code de ce dépôt est sous [licence MIT](LICENSE).

L'exe contient aussi des bibliothèques d'autres auteurs, qui gardent leur propre licence : la liste est dans [licences/LISEZ-MOI.txt](licences/LISEZ-MOI.txt).
