#!/usr/bin/env node
/**
 * Standalone storyboard validator. No npm dependencies required.
 * Usage: node scripts/validate-storyboard.mjs [path/to/storyboard.json]
 * The checks mirror the structural constraints in schemas/storyboard.schema.json
 * and add cross-field timeline/event consistency checks that JSON Schema cannot
 * express portably.
 */
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const inputPath = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.resolve(here, '../fixtures/storyboard.example.json');
const errors = [];

function fail(at, message) {
  errors.push(`${at}: ${message}`);
}
function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}
function exactKeys(value, required, at) {
  if (!isObject(value)) {
    fail(at, 'doit être un objet JSON');
    return false;
  }
  for (const key of required) {
    if (!Object.hasOwn(value, key)) fail(at, `champ obligatoire absent: ${key}`);
  }
  for (const key of Object.keys(value)) {
    if (!required.includes(key)) fail(at, `champ non autorisé: ${key}`);
  }
  return true;
}
function str(value, at, { nonEmpty = true } = {}) {
  if (typeof value !== 'string' || (nonEmpty && value.trim().length === 0)) {
    fail(at, nonEmpty ? 'doit être une chaîne non vide' : 'doit être une chaîne');
    return false;
  }
  return true;
}
function num(value, at, { integer = false, min = -Infinity, max = Infinity, exclusiveMin = false } = {}) {
  const valid = typeof value === 'number' && Number.isFinite(value)
    && (integer ? Number.isInteger(value) : true)
    && (exclusiveMin ? value > min : value >= min)
    && value <= max;
  if (!valid) fail(at, `nombre invalide (attendu ${exclusiveMin ? '>' : '>='}${min}${max < Infinity ? ` et <=${max}` : ''}${integer ? ', entier' : ''})`);
  return valid;
}
function enumValue(value, allowed, at) {
  if (!allowed.includes(value)) fail(at, `valeur invalide; valeurs autorisées: ${allowed.join(', ')}`);
}
function array(value, at) {
  if (!Array.isArray(value)) {
    fail(at, 'doit être un tableau');
    return false;
  }
  return true;
}
function parseTimecode(value, at) {
  if (typeof value !== 'string' || !/^\d{2,}:[0-5]\d\.\d{3}$/.test(value)) {
    fail(at, 'timecode invalide; format attendu MM:SS.mmm');
    return null;
  }
  const [minutes, rest] = value.split(':');
  const [seconds, millis] = rest.split('.');
  return (Number(minutes) * 60 + Number(seconds)) * 1000 + Number(millis);
}
function validateEventBounds(event, at, sceneDurationMs) {
  const start = event.start_offset_ms;
  const duration = event.duration_ms;
  if (Number.isInteger(start) && Number.isInteger(duration) && start >= 0 && duration > 0) {
    if (start + duration > sceneDurationMs) {
      fail(at, `dépasse la scène (${start} + ${duration} ms > ${sceneDurationMs} ms)`);
    }
  }
}
function validateStyle(style) {
  const at = 'style';
  const keys = ['name', 'visual_language', 'pacing', 'caption_rules', 'color_palette', 'recurring_motifs'];
  if (!exactKeys(style, keys, at)) return;
  for (const key of ['name', 'visual_language', 'pacing', 'caption_rules']) str(style[key], `${at}.${key}`);
  for (const key of ['color_palette', 'recurring_motifs']) {
    if (array(style[key], `${at}.${key}`)) {
      if (key === 'color_palette' && style[key].length < 1) fail(`${at}.${key}`, 'doit contenir au moins une couleur');
      style[key].forEach((item, index) => str(item, `${at}.${key}[${index}]`));
    }
  }
}
function validateVideo(video) {
  const at = 'video';
  if (!exactKeys(video, ['width', 'height', 'fps', 'duration_seconds'], at)) return null;
  num(video.width, `${at}.width`, { integer: true, min: 1 });
  num(video.height, `${at}.height`, { integer: true, min: 1 });
  num(video.fps, `${at}.fps`, { min: 0, exclusiveMin: true });
  num(video.duration_seconds, `${at}.duration_seconds`, { min: 0, exclusiveMin: true });
  if (Number.isInteger(video.width) && Number.isInteger(video.height) && video.width > 0 && video.height > 0) {
    if (video.width >= video.height) fail(at, 'la cible doit être verticale (width < height)');
  }
  return Number.isFinite(video.duration_seconds) && video.duration_seconds > 0
    ? Math.round(video.duration_seconds * 1000)
    : null;
}
function validateCamera(camera, at) {
  if (!exactKeys(camera, ['framing', 'angle', 'movement'], at)) return;
  enumValue(camera.framing, ['extreme_wide', 'wide', 'medium', 'close_up', 'detail'], `${at}.framing`);
  enumValue(camera.angle, ['eye_level', 'low_angle', 'high_angle', 'top_down', 'pov'], `${at}.angle`);
  enumValue(camera.movement, ['static', 'push_in', 'pull_out', 'pan_left', 'pan_right', 'tilt_up', 'tilt_down', 'tracking', 'handheld', 'whip_pan', 'orbit'], `${at}.movement`);
}
function validateAnimations(items, at, durationMs) {
  if (!array(items, at)) return;
  items.forEach((item, i) => {
    const p = `${at}[${i}]`;
    if (!exactKeys(item, ['target', 'effect', 'easing', 'start_offset_ms', 'duration_ms'], p)) return;
    str(item.target, `${p}.target`);
    enumValue(item.effect, ['enter', 'exit', 'scale', 'rotate', 'bounce', 'shake', 'glow', 'particle_burst', 'pop', 'sway', 'reveal', 'hold'], `${p}.effect`);
    enumValue(item.easing, ['linear', 'ease_in', 'ease_out', 'ease_in_out', 'back_out', 'elastic_out', 'step'], `${p}.easing`);
    num(item.start_offset_ms, `${p}.start_offset_ms`, { integer: true, min: 0 });
    num(item.duration_ms, `${p}.duration_ms`, { integer: true, min: 1 });
    validateEventBounds(item, p, durationMs);
  });
}
function validateTexts(items, at, durationMs) {
  if (!array(items, at)) return;
  items.forEach((item, i) => {
    const p = `${at}[${i}]`;
    if (!exactKeys(item, ['content', 'kind', 'position', 'visual_style', 'start_offset_ms', 'duration_ms'], p)) return;
    str(item.content, `${p}.content`);
    enumValue(item.kind, ['subtitle', 'title', 'label', 'counter', 'cta', 'sound_word'], `${p}.kind`);
    enumValue(item.position, ['top', 'upper_third', 'center', 'lower_third', 'bottom'], `${p}.position`);
    enumValue(item.visual_style, ['white_black_stroke', 'yellow_black_pill', 'red_digital', 'white_glow', 'multicolor_bold'], `${p}.visual_style`);
    num(item.start_offset_ms, `${p}.start_offset_ms`, { integer: true, min: 0 });
    num(item.duration_ms, `${p}.duration_ms`, { integer: true, min: 1 });
    validateEventBounds(item, p, durationMs);
  });
}
function validateSfx(items, at, durationMs) {
  if (!array(items, at)) return;
  items.forEach((item, i) => {
    const p = `${at}[${i}]`;
    if (!exactKeys(item, ['name', 'trigger', 'start_offset_ms', 'duration_ms', 'volume_db'], p)) return;
    enumValue(item.name, ['whoosh', 'pop', 'impact', 'alarm_clock', 'digital_beep', 'sparkle', 'riser', 'bell', 'record_scratch', 'cartoon_bounce', 'custom'], `${p}.name`);
    str(item.trigger, `${p}.trigger`);
    num(item.start_offset_ms, `${p}.start_offset_ms`, { integer: true, min: 0 });
    num(item.duration_ms, `${p}.duration_ms`, { integer: true, min: 1 });
    num(item.volume_db, `${p}.volume_db`, { min: -60, max: 6 });
    validateEventBounds(item, p, durationMs);
  });
}
function validateScene(scene, index) {
  const at = `scenes[${index}]`;
  const keys = ['id', 'start', 'end', 'transcribed_text', 'visual_action', 'camera', 'animation', 'on_screen_text', 'sfx'];
  if (!exactKeys(scene, keys, at)) return null;
  if (typeof scene.id !== 'string' || !/^[a-z0-9][a-z0-9_-]*$/.test(scene.id)) fail(`${at}.id`, 'format invalide');
  const startMs = parseTimecode(scene.start, `${at}.start`);
  const endMs = parseTimecode(scene.end, `${at}.end`);
  str(scene.transcribed_text, `${at}.transcribed_text`);
  str(scene.visual_action, `${at}.visual_action`);
  validateCamera(scene.camera, `${at}.camera`);
  const durationMs = startMs !== null && endMs !== null ? endMs - startMs : null;
  if (durationMs !== null && durationMs <= 0) fail(at, 'end doit être supérieur à start');
  const safeDuration = durationMs !== null && durationMs > 0 ? durationMs : 0;
  validateAnimations(scene.animation, `${at}.animation`, safeDuration);
  validateTexts(scene.on_screen_text, `${at}.on_screen_text`, safeDuration);
  validateSfx(scene.sfx, `${at}.sfx`, safeDuration);
  return { id: scene.id, startMs, endMs };
}

let raw;
try {
  raw = await readFile(inputPath, 'utf8');
} catch (error) {
  console.error(`Erreur: impossible de lire ${inputPath}: ${error.message}`);
  process.exit(2);
}

let data;
try {
  data = JSON.parse(raw);
} catch (error) {
  console.error(`JSON invalide: ${error.message}`);
  process.exit(2);
}

if (exactKeys(data, ['version', 'style', 'video', 'scenes'], 'root')) {
  if (data.version !== '1.0') fail('version', 'valeur attendue: "1.0"');
  validateStyle(data.style);
  const totalMs = validateVideo(data.video);
  if (array(data.scenes, 'scenes')) {
    if (data.scenes.length === 0) fail('scenes', 'doit contenir au moins une scène');
    const ids = new Set();
    const timeline = data.scenes.map((scene, index) => validateScene(scene, index));
    for (let i = 0; i < timeline.length; i += 1) {
      const scene = timeline[i];
      if (!scene) continue;
      if (ids.has(scene.id)) fail(`scenes[${i}].id`, `identifiant dupliqué: ${scene.id}`);
      ids.add(scene.id);
      if (i === 0 && scene.startMs !== null && scene.startMs !== 0) fail(`scenes[${i}].start`, 'la première scène doit commencer à 00:00.000');
      if (i > 0) {
        const previous = timeline[i - 1];
        if (previous && scene.startMs !== null && previous.endMs !== null) {
          if (scene.startMs < previous.endMs) fail(`scenes[${i}].start`, 'chevauchement avec la scène précédente');
          if (scene.startMs > previous.endMs) fail(`scenes[${i}].start`, 'trou dans la timeline après la scène précédente');
        }
      }
    }
    const last = timeline.at(-1);
    if (last && last.endMs !== null && totalMs !== null && last.endMs !== totalMs) {
      fail('scenes', `la dernière scène se termine à ${last.endMs} ms, durée vidéo déclarée: ${totalMs} ms`);
    }
  }
}

if (errors.length > 0) {
  console.error(`Storyboard invalide (${errors.length} erreur(s)) :`);
  for (const error of errors) console.error(`- ${error}`);
  process.exitCode = 1;
} else {
  console.log(`Storyboard valide: ${data.scenes.length} scène(s), ${data.video.duration_seconds}s, ${data.video.width}x${data.video.height} @ ${data.video.fps} fps.`);
}
