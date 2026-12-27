# Renderer matrix and version checks

- Remotion composition and renderer API: https://www.remotion.dev/docs/renderer/render-media
- Remotion renderer package and version alignment: https://www.remotion.dev/docs/renderer
- FFmpeg filters: https://ffmpeg.org/ffmpeg-filters.html
- FFprobe: https://ffmpeg.org/ffprobe.html
- HTML Canvas API: https://developer.mozilla.org/en-US/docs/Web/API/Canvas_API

Les noms d'options et types Remotion peuvent changer selon la version. Vérifier que `remotion` et les paquets `@remotion/*` sont alignés dans le lockfile. FFmpeg est requis uniquement pour les tâches de postproduction qui l'utilisent. Le rendu HTML/Canvas doit exposer une fonction déterministe `renderFrame(frame, inputs)` ou un contrat équivalent.
