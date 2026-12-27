# Sous-titres 2000

Une application pour recaler et traduire des sous-titres SRT, avec un lecteur vidéo intégré. Elle sait aussi télécharger des vidéos et ajouter des sous-titres à celles que vous avez déjà.

Elle fonctionne sous Windows et sous Linux, et son interface est en français.

## Ce qu'elle fait

- **Mes films** : chaque film est rangé avec ses pistes de sous-titres, et l'application propose la suite à faire. Déposez une vidéo, un SRT, ou collez une adresse.
- **Recalage** : remet un fichier SRT en phase avec le film. Sous l'image, un ruban montre le son et les répliques : glissez une réplique sous la voix qui la prononce, et tout le fichier est corrigé.
- **Autres formats** : les sous-titres VTT et ASS s'ouvrent comme les SRT. Une copie en SRT est créée à côté ; polices, couleurs et effets sont perdus.
- **Lisibilité** : après une traduction, un recalage ou une conversion, les répliques trop rapides restent affichées plus longtemps, les petits chevauchements sont retirés et les lignes trop longues sont mieux coupées. Les mots ne changent pas.
- **Traduction** : traduit plusieurs fichiers à la suite, avec Google Traduction ou hors ligne. Langues proposées : français, anglais, espagnol, italien, allemand, néerlandais et portugais.
- **Téléchargement** : récupère une vidéo ou une playlist, avec le choix de la qualité, de la langue audio et des sous-titres, ou seulement le son en MP3.
- **Assemblage** : ajoute des sous-titres à une vidéo ou la compresse en HEVC, dans un nouveau fichier MKV. L'original n'est pas modifié.

## Windows : version prête à l'emploi (bêta)

1. Téléchargez l'archive `.zip` de la dernière version dans la page [Releases](https://github.com/ybediat/sous-titre2000/releases).
2. Décompressez-la dans un dossier à vous, puis lancez `SousTitres2000.exe`. Il n'y a rien d'autre à installer.

Windows peut afficher « Windows a protégé votre ordinateur », car l'exe n'est pas signé. Pour l'ouvrir : **Informations complémentaires**, puis **Exécuter quand même**.

C'est une version bêta : gardez une copie de vos fichiers, et signalez les problèmes dans [Issues](https://github.com/ybediat/sous-titre2000/issues).

## Windows : à partir du code

1. Installez [Python](https://www.python.org/downloads/) (l'application est développée avec la version 3.14).
2. Téléchargez ce dépôt (bouton **Code**, puis **Download ZIP**) et décompressez-le.
3. Dans ce dossier, lancez `lancer.bat`. La première fois, il installe les bibliothèques Python et le lecteur vidéo.

Pour obtenir un seul fichier `.exe`, lancez `compiler.bat`. Il faut aussi les Visual Studio Build Tools, et la compilation prend 10 à 20 minutes. L'archive à partager est créée dans le dossier `publication`.

## Linux : version prête à l'emploi (bêta)

Pour Ubuntu 24.04, Debian 13 ou plus récent.

1. Téléchargez l'archive `linux-x86_64.tar.gz` de la dernière version, si elle est proposée, dans la page [Releases](https://github.com/ybediat/sous-titre2000/releases), et décompressez-la dans un dossier à vous.
2. Installez une seule fois le lecteur vidéo et une petite bibliothèque d'affichage : `sudo apt install libmpv2 libxcb-cursor0`
3. Lancez `SousTitres2000`.

## Linux : à partir du code

Prévu pour Ubuntu 24.04. Téléchargez le dépôt, puis lancez dans son dossier :

```
./lancer.sh
```

Le premier lancement propose d'installer ce qui manque. Pour ajouter l'application au menu : `./lancer.sh --raccourci`.

Pour obtenir un seul fichier à lancer, avec son archive à partager : `bash compiler.sh`.

## Compiler et publier depuis GitHub

Dans l'onglet **Actions** du dépôt, choisissez **Compiler l'application**, puis **Run workflow**, et cochez Linux, Windows et, si vous voulez, la publication d'une version. Les archives sont en bas de la page de la compilation. Le numéro de version est la ligne `set VERSION=` de `compiler.bat` : il faut l'augmenter avant chaque publication.

## Bon à savoir

- `yt-dlp`, `Deno` (utilisé par `yt-dlp` pour YouTube), `ffmpeg` et les modèles de traduction hors ligne ne sont pas dans ce dépôt. L'application les télécharge à la première utilisation, après vous avoir demandé votre accord.
- Avec Google Traduction, le texte des sous-titres est envoyé à Google. En mode hors ligne, il reste sur votre ordinateur.
- Ne partagez jamais vos fichiers `reglages.json` et `cookies.txt` : un fichier de cookies donne accès à vos comptes.
- Ne téléchargez que des vidéos que vous avez le droit de copier. L'application ne contourne pas les protections anti-copie (DRM).

## Licence

Le code de ce dépôt est sous [licence MIT](LICENSE).

Le programme compilé contient aussi des bibliothèques d'autres auteurs, qui gardent leur propre licence : la liste est dans [licences/LISEZ-MOI.txt](licences/LISEZ-MOI.txt).
