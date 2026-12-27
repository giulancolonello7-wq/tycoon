---
name: media-motion
description: Plan deterministic video and motion compositions, select the canonical renderer by output target, render media, post-process with FFmpeg, and verify technical and visual output. Use for motion-design and video production.
---

# Media motion

## Moteur canonique par cible

| Cible | Moteur canonique | Rôle autorisé |
|---|---|---|
| Composition vidéo pilotée par React, timeline frame-based, rendu reproductible | **Remotion** | Composition, animation et rendu image par image |
| Graphiques procéduraux ou animation autonome dans navigateur, sans composition React | **HTML/Canvas** | Dessin et animation déterministe par frame |
| Encodage, transcodage, recadrage, extraction, concaténation et mixage audio après rendu | **FFmpeg** | Postproduction média ; pas moteur principal d'animation |

Ne pas faire cohabiter deux propriétaires de timeline dans une même composition. GSAP n'est pas le moteur canonique : l'utiliser uniquement dans un projet HTML/SVG autonome déjà conçu autour de GSAP, jamais pour piloter en parallèle la timeline Remotion ou la progression Canvas. Dans un projet existant, préserver le moteur en place sauf migration explicitement demandée.

## Invariants testables

1. Chaque job déclare exactement un `job_type` et son renderer autorisé selon `schemas/render-job.schema.json`.
2. Toute animation est déterministe à partir de `frame` et de ses entrées ; aucun `Date.now()`, timer indépendant ou état aléatoire non seedé ne pilote une frame rendue.
3. Déclarer dimensions, ratio, FPS, durée et codec avant rendu ; les valeurs finales sont vérifiées avec FFprobe.
4. La timeline possède un seul propriétaire ; FFmpeg intervient en postproduction, pas comme second moteur de scènes animées.
5. La voix, musique, SFX, sous-titres et mouvements utilisent une timeline et des unités temporelles explicites.
6. Contrôler des frames représentatives, les safe zones, les textes coupés, les scintillements et la synchronisation ; un succès de processus seul ne suffit pas.
7. Conserver les paramètres et versions des moteurs utilisés avec le rapport de rendu.

## Workflow

1. Identifier le type de sortie et choisir le moteur selon la table ci-dessus.
2. Inspecter le projet existant et ses versions avant de créer ou migrer une composition.
3. Définir le contrat de rendu, le storyboard, la timeline, les assets et les zones de sécurité.
4. Construire une composition déterministe avec un seul moteur de timeline.
5. Rendre un échantillon ou des frames de contrôle avant le rendu complet lorsque le coût le justifie.
6. Utiliser FFmpeg uniquement pour les transformations et l'assemblage média requis.
7. Inspecter le fichier final avec FFprobe et des images extraites ; documenter les défauts visuels non automatisables.

## Critères de Done

- Job accepté par `scripts/validate-render-job.mjs`.
- Fichier de sortie lisible et caractéristiques techniques comparées au contrat.
- Aucune erreur connue de cadence, dimension, durée, track audio ou frame manquante.
- Échantillons visuels vérifiés ; les contrôles humains non exécutés sont signalés.
- Versions et commandes de rendu conservées.

## Contrats et fichiers

- Job de rendu : `schemas/render-job.schema.json`.
- Validation du choix moteur : `node scripts/validate-render-job.mjs <job.json>`.
- Inspection du média : `node scripts/probe-media.mjs <output.mp4>` (FFprobe requis).
- Références : `references/renderer-matrix.md`.

## Limites et délégation

- REFUSE de créer une timeline Remotion et une timeline GSAP concurrentes pour la même composition.
- REFUSE d'utiliser FFmpeg comme moteur principal de scènes animées ; il reste un outil de postproduction.
- REFUSE de conclure à la qualité artistique à partir des seules métadonnées ; demande une inspection visuelle.
- REFUSE la collecte d'assets en ligne ; délègue à `automation-scraping` uniquement pour des sources autorisées, puis vérifie licence et provenance.
- REFUSE la correction de bugs d'application hors rendu ; délègue à `debug-qa` puis `code`.
