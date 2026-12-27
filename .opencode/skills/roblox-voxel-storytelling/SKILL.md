---
name: roblox-voxel-storytelling
description: >-
  Conçoit et valide des storyboards vidéo verticaux de storytelling Roblox/Voxel
  au montage rapide, avec avatars cubiques expressifs, décors 3D colorés,
  narration française, sous-titres à fort contraste et effets sonores synchronisés.
  À utiliser pour transformer une narration courte en séquences visuelles minutées
  destinées à un pipeline local Python, Node.js et FFmpeg.
---

# Roblox Voxel Storytelling

## Invariants testables

1. La cible par défaut est verticale 9:16, 1080×1920 à 30 i/s ; toute autre cible doit être déclarée dans `video`.
2. La timeline couvre exactement `00:00.000` à `video.duration_seconds`, sans chevauchement ni intervalle non décrit.
3. Chaque scène contient un texte transcrit exact, une action visuelle concrète, une caméra, des animations, des textes écran et des SFX ; utiliser `[]` quand une catégorie est volontairement absente.
4. Les timecodes utilisent `MM:SS.mmm` ; tous les offsets d’animation, de texte et de SFX sont relatifs au début de la scène et restent dans sa durée.
5. Le langage visuel reste cohérent : univers 3D cubique type Roblox/Voxel, silhouettes lisibles, couleurs saturées, éclairage contrasté et personnage identifiable d’une scène à l’autre.
6. Les sous-titres suivent les paroles réellement prononcées, restent courts, très contrastés (blanc + contour sombre) et placés dans une zone sûre ; les bandeaux narratifs peuvent utiliser le jaune/noir.
7. Les effets visuels et sonores sont motivés par l’action ou le rythme ; aucune animation, transition ou SFX ne doit masquer une information narrative.

## Style à encoder

- **Format :** vidéo verticale 9:16, storytelling social court.
- **Univers :** scènes 3D cubiques inspirées des jeux Roblox/Voxel ; rues, chambres, intérieurs et accessoires à grande lisibilité.
- **Personnage :** avatar récurrent aux expressions simples et immédiatement lisibles ; accessoires narratifs récurrents possibles (couronne, pyjama, réveil, horloge).
- **Montage :** alternance de plans d’établissement, plans moyens, gros plans et inserts d’objets ; coupes franches et changements de cadrage motivés par la narration.
- **Titres :** accroches courtes en capitales, cartouches jaune/noir à contour arrondi ; compteurs et alarmes numériques rouge lumineux lorsque l’histoire le justifie.
- **Sous-titres :** français, synchronisés au texte prononcé, typographie grasse blanche avec contour noir, généralement au centre-bas sans empiéter sur les éléments importants.
- **Ambiance :** décors saturés, nuit bleutée et éclairages chauds possibles, particules ou scintillements ponctuels pour les moments de révélation.
- **Audio :** voix/narration au premier plan ; SFX ponctuels (whoosh, pop, impact, réveil, bip, scintillement) synchronisés aux événements. La musique, si elle existe, est gérée séparément du storyboard et ne remplace jamais les SFX.
- **Exclusion visuelle :** ne pas reproduire le watermark, le pseudo, l'interface ou l'identité de compte présents sur la vidéo de référence.

## Workflow

1. Lire la narration ou la transcription fournie ; ne pas inventer de paroles ni de faits.
2. Découper le récit en scènes contiguës correspondant à un changement d’action, de lieu, de cadrage ou de beat narratif.
3. Attribuer à chaque scène ses timecodes `start`/`end` et recopier le texte exact prononcé dans `transcribed_text`.
4. Décrire une action visuelle réalisable avec des assets 3D/voxel ; préciser le cadrage, l’angle et le mouvement caméra.
5. Décrire les animations comme des événements relatifs à la scène ; privilégier des actions lisibles (entrée, zoom, rebond, rotation, shake, glow, burst de particules).
6. Placer les sous-titres sur les paroles et les cartouches sur les informations clés ; ajouter seulement les SFX utiles.
7. Écrire le JSON, puis lancer `node scripts/validate-storyboard.mjs` avec le fichier à contrôler.
8. Corriger chaque erreur de validation avant de transmettre le storyboard au pipeline de rendu.

## Critères de Done

- Le JSON est accepté par `schemas/storyboard.schema.json`.
- `node scripts/validate-storyboard.mjs [fichier.json]` termine avec le code `0`.
- La timeline commence à zéro, ne comporte ni trou ni chevauchement et se termine exactement à la durée vidéo déclarée.
- Aucun événement interne ne dépasse sa scène.
- Les textes écran ne contredisent pas `transcribed_text` ; chaque texte de sous-titre correspond à une portion réellement prononcée.
- Les scènes permettent à un renderer de déterminer sans supposition le sujet, l’action, la caméra, l’animation et les événements audio.
- Une revue visuelle humaine confirme la continuité du personnage, la lisibilité des sous-titres et la cohérence du rythme après rendu.

## Contrats et fichiers

- `schemas/storyboard.schema.json` : contrat JSON Schema Draft 2020-12 strict, avec `additionalProperties: false`.
- `fixtures/storyboard.example.json` : exemple complet de storyboard vertical de 15 secondes.
- `scripts/validate-storyboard.mjs` : validateur Node.js autonome, sans dépendance npm ; vérifie les structures, les champs, les enums, les timecodes, l’ordre des scènes et les offsets.
- Timecode : `MM:SS.mmm` (minutes, secondes, millisecondes), par exemple `00:03.250`.
- Les offsets `start_offset_ms` et `duration_ms` sont mesurés depuis le début de la scène.
- Les descriptions caméra/animation sont des instructions de production, pas des appels directs à GSAP, Remotion ou FFmpeg. Le moteur de rendu est choisi par le pipeline vidéo.

## Limites et délégation

- Le skill produit un storyboard structuré ; il ne modélise pas les personnages, ne crée pas les assets 3D et ne construit pas les scènes Roblox Studio.
- Il ne choisit pas lui-même le moteur de rendu. Déléguer la production à `media-motion` et respecter son moteur canonique par cible.
- Déléguer l’écriture de scripts d’intégration, les adaptateurs et la logique de pipeline à `code`.
- Déléguer la reproduction d’un défaut de rendu, l’inspection de logs et les tests de non-régression à `debug-qa`.
- La transcription doit être fournie ou validée en amont ; ce skill ne prétend pas effectuer de reconnaissance vocale.

## REFUSE

- Refuse de fabriquer une transcription, des citations, des statistiques ou des événements narratifs absents des sources.
- Refuse les timecodes ambigus, les événements hors scène, les scènes non ordonnées et les timelines avec trous ou chevauchements.
- Refuse les sous-titres inventés ou incompatibles avec le texte transcrit.
- Refuse de copier les watermarks, pseudos, interfaces ou éléments d'identité de la vidéo de référence.
- Refuse de produire du code de rendu, des appels réseau, du scraping ou des assets propriétaires ; déléguer au skill spécialisé correspondant.
