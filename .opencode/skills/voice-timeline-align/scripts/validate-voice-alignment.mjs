#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';

const EXIT_USAGE = 2;
const EXIT_INVALID = 1;
const EXIT_OK = 0;

function fail(message) {
  errors.push(message);
}

const errors = [];

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function exactKeys(value, allowed, required, label) {
  if (!isObject(value)) {
    fail(`${label} must be an object`);
    return false;
  }
  for (const key of Object.keys(value)) {
    if (!allowed.includes(key)) fail(`${label}.${key}: additional property is not allowed`);
  }
  for (const key of required) {
    if (!Object.hasOwn(value, key)) fail(`${label}.${key}: required property is missing`);
  }
  return true;
}

function nonEmptyString(value, label) {
  if (typeof value !== 'string' || value.trim().length === 0) {
    fail(`${label} must be a non-empty string`);
    return false;
  }
  return true;
}

function finiteNumber(value, label, { min = 0, exclusiveMin = false, max = Infinity } = {}) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    fail(`${label} must be a finite number`);
    return false;
  }
  if (exclusiveMin ? value <= min : value < min) fail(`${label} must be ${exclusiveMin ? '>' : '>='} ${min}`);
  if (value > max) fail(`${label} must be <= ${max}`);
  return true;
}

function checkInterval(item, label, limit, { allowZeroStart = true } = {}) {
  const startOk = finiteNumber(item.start_seconds, `${label}.start_seconds`, { min: 0 });
  const endOk = finiteNumber(item.end_seconds, `${label}.end_seconds`, { min: 0, exclusiveMin: true });
  if (startOk && endOk) {
    if (item.end_seconds <= item.start_seconds) fail(`${label}: end_seconds must be greater than start_seconds`);
    if (item.end_seconds > limit + 1e-9) fail(`${label}: interval exceeds timeline limit ${limit}`);
    if (!allowZeroStart && item.start_seconds === 0) fail(`${label}: start_seconds must be greater than zero`);
  }
}

function compareByStart(a, b) {
  return a.start_seconds - b.start_seconds || a.end_seconds - b.end_seconds;
}

function noOverlap(items, label) {
  const sorted = [...items].sort(compareByStart);
  for (let i = 1; i < sorted.length; i += 1) {
    if (sorted[i].start_seconds < sorted[i - 1].end_seconds - 1e-9) {
      fail(`${label}: overlapping intervals ${sorted[i - 1].id ?? i - 1} and ${sorted[i].id ?? i}`);
    }
  }
}

function normalizeText(text) {
  return text.normalize('NFC').replace(/\s+/gu, ' ').replace(/\s+([,.;:!?])/gu, '$1').trim();
}

function validateTrack(track, label, kind) {
  if (kind === 'voice') {
    if (!exactKeys(track, ['file', 'duration_seconds', 'sha256', 'content_modified'], ['file', 'duration_seconds', 'content_modified'], label)) return;
    nonEmptyString(track.file, `${label}.file`);
    finiteNumber(track.duration_seconds, `${label}.duration_seconds`, { min: 0, exclusiveMin: true });
    if (track.content_modified !== false) fail(`${label}.content_modified must be false`);
  } else {
    if (!exactKeys(track, ['file', 'duration_seconds', 'sha256', 'role', 'processing'], ['file', 'duration_seconds', 'role', 'processing'], label)) return;
    nonEmptyString(track.file, `${label}.file`);
    finiteNumber(track.duration_seconds, `${label}.duration_seconds`, { min: 0, exclusiveMin: true });
    if (track.role !== 'background') fail(`${label}.role must be "background"`);
    if (track.processing !== 'none') fail(`${label}.processing must be "none"`);
  }
  if (track.sha256 !== undefined && (typeof track.sha256 !== 'string' || !/^[a-fA-F0-9]{64}$/u.test(track.sha256))) {
    fail(`${label}.sha256 must contain exactly 64 hexadecimal characters`);
  }
}

function validateScreenText(item, label, segment) {
  if (!exactKeys(item, ['text', 'start_seconds', 'end_seconds', 'style'], ['text', 'start_seconds', 'end_seconds', 'style'], label)) return;
  nonEmptyString(item.text, `${label}.text`);
  nonEmptyString(item.style, `${label}.style`);
  checkInterval(item, label, segment.end_seconds);
  if (item.start_seconds < segment.start_seconds || item.end_seconds > segment.end_seconds) {
    fail(`${label}: screen text must remain inside its segment`);
  }
}

function validateSfx(item, label, segment) {
  if (!exactKeys(item, ['name', 'file', 'start_seconds', 'end_seconds'], ['name', 'start_seconds', 'end_seconds'], label)) return;
  nonEmptyString(item.name, `${label}.name`);
  if (item.file !== undefined) nonEmptyString(item.file, `${label}.file`);
  checkInterval(item, label, segment.end_seconds);
  if (item.start_seconds < segment.start_seconds || item.end_seconds > segment.end_seconds) {
    fail(`${label}: SFX cue must remain inside its segment`);
  }
}

function validateAlignment(data, { checkFiles = false, jsonDir = process.cwd() } = {}) {
  const rootKeys = ['schema_version', 'video_duration_seconds', 'voice_track', 'music_track', 'segments', 'words', 'silences', 'cues'];
  if (!exactKeys(data, rootKeys, rootKeys, 'root')) return;
  if (data.schema_version !== '1.0.0') fail('schema_version must be "1.0.0"');
  const durationOk = finiteNumber(data.video_duration_seconds, 'video_duration_seconds', { min: 0, exclusiveMin: true });
  const videoDuration = durationOk ? data.video_duration_seconds : 0;

  validateTrack(data.voice_track, 'voice_track', 'voice');
  validateTrack(data.music_track, 'music_track', 'music');

  for (const [label, track] of [['voice_track', data.voice_track], ['music_track', data.music_track]]) {
    if (checkFiles && isObject(track) && typeof track.file === 'string') {
      const resolved = path.isAbsolute(track.file) ? track.file : path.resolve(jsonDir, track.file);
      if (!fs.existsSync(resolved) || !fs.statSync(resolved).isFile()) fail(`${label}.file does not exist or is not a file: ${resolved}`);
    }
  }

  if (!Array.isArray(data.segments) || data.segments.length === 0) {
    fail('segments must be a non-empty array');
  }
  if (!Array.isArray(data.words) || data.words.length === 0) {
    fail('words must be a non-empty array');
  }
  for (const field of ['silences', 'cues']) {
    if (!Array.isArray(data[field])) fail(`${field} must be an array`);
  }
  if (!Array.isArray(data.segments) || !Array.isArray(data.words) || !Array.isArray(data.silences) || !Array.isArray(data.cues)) return;

  const segmentIds = new Set();
  const segmentMap = new Map();
  const segmentItems = [];
  const segmentKeys = ['id', 'start_seconds', 'end_seconds', 'transcript', 'visual_action', 'camera', 'animation', 'on_screen_text', 'sfx'];
  for (let i = 0; i < data.segments.length; i += 1) {
    const segment = data.segments[i];
    const label = `segments[${i}]`;
    if (!exactKeys(segment, segmentKeys, segmentKeys, label)) continue;
    nonEmptyString(segment.id, `${label}.id`);
    for (const field of ['transcript', 'visual_action', 'camera', 'animation']) nonEmptyString(segment[field], `${label}.${field}`);
    checkInterval(segment, label, videoDuration);
    if (segmentIds.has(segment.id)) fail(`${label}.id duplicates ${segment.id}`);
    segmentIds.add(segment.id);
    segmentMap.set(segment.id, segment);
    segmentItems.push(segment);
    if (!Array.isArray(segment.on_screen_text)) fail(`${label}.on_screen_text must be an array`);
    else segment.on_screen_text.forEach((item, j) => validateScreenText(item, `${label}.on_screen_text[${j}]`, segment));
    if (!Array.isArray(segment.sfx)) fail(`${label}.sfx must be an array`);
    else segment.sfx.forEach((item, j) => validateSfx(item, `${label}.sfx[${j}]`, segment));
  }
  noOverlap(segmentItems, 'segments');

  const wordIds = new Set();
  const wordsBySegment = new Map();
  const wordItems = [];
  const wordKeys = ['id', 'segment_id', 'start_seconds', 'end_seconds', 'text', 'confidence'];
  const wordRequired = ['id', 'segment_id', 'start_seconds', 'end_seconds', 'text'];
  for (let i = 0; i < data.words.length; i += 1) {
    const word = data.words[i];
    const label = `words[${i}]`;
    if (!exactKeys(word, wordKeys, wordRequired, label)) continue;
    nonEmptyString(word.id, `${label}.id`);
    nonEmptyString(word.segment_id, `${label}.segment_id`);
    nonEmptyString(word.text, `${label}.text`);
    checkInterval(word, label, videoDuration);
    if (isObject(data.voice_track) && typeof data.voice_track.duration_seconds === 'number' && word.end_seconds > data.voice_track.duration_seconds + 1e-9) {
      fail(`${label}: word exceeds voice_track.duration_seconds`);
    }
    if (word.confidence !== undefined) finiteNumber(word.confidence, `${label}.confidence`, { min: 0, max: 1 });
    if (wordIds.has(word.id)) fail(`${label}.id duplicates ${word.id}`);
    wordIds.add(word.id);
    const parent = segmentMap.get(word.segment_id);
    if (!parent) fail(`${label}.segment_id references unknown segment ${word.segment_id}`);
    else if (word.start_seconds < parent.start_seconds - 1e-9 || word.end_seconds > parent.end_seconds + 1e-9) {
      fail(`${label}: word interval must remain inside segment ${word.segment_id}`);
    }
    if (!wordsBySegment.has(word.segment_id)) wordsBySegment.set(word.segment_id, []);
    wordsBySegment.get(word.segment_id).push(word);
    wordItems.push(word);
  }
  noOverlap(wordItems, 'words');
  for (const segment of segmentItems) {
    const phraseWords = (wordsBySegment.get(segment.id) ?? []).slice().sort(compareByStart);
    if (phraseWords.length === 0) fail(`segment ${segment.id} has no word entries`);
    const reconstructed = normalizeText(phraseWords.map((word) => word.text).join(' '));
    const transcript = normalizeText(segment.transcript);
    if (reconstructed !== transcript) {
      fail(`segment ${segment.id}: transcript does not match ordered words (words="${reconstructed}", transcript="${transcript}")`);
    }
  }

  const silenceIds = new Set();
  const silenceItems = [];
  const silenceKinds = ['leading', 'natural_pause', 'breath', 'trailing'];
  for (let i = 0; i < data.silences.length; i += 1) {
    const silence = data.silences[i];
    const label = `silences[${i}]`;
    if (!exactKeys(silence, ['id', 'start_seconds', 'end_seconds', 'kind'], ['id', 'start_seconds', 'end_seconds', 'kind'], label)) continue;
    nonEmptyString(silence.id, `${label}.id`);
    checkInterval(silence, label, videoDuration);
    if (!silenceKinds.includes(silence.kind)) fail(`${label}.kind must be one of ${silenceKinds.join(', ')}`);
    if (silenceIds.has(silence.id)) fail(`${label}.id duplicates ${silence.id}`);
    silenceIds.add(silence.id);
    silenceItems.push(silence);
    for (const word of wordItems) {
      if (silence.start_seconds < word.end_seconds - 1e-9 && silence.end_seconds > word.start_seconds + 1e-9) {
        fail(`${label}: silence overlaps word ${word.id}`);
        break;
      }
    }
  }
  noOverlap(silenceItems, 'silences');

  const cueIds = new Set();
  const cueTypes = ['emphasis', 'delivery', 'pause', 'subtitle_emphasis', 'scene_change'];
  for (let i = 0; i < data.cues.length; i += 1) {
    const cue = data.cues[i];
    const label = `cues[${i}]`;
    const keys = ['id', 'type', 'start_seconds', 'end_seconds', 'label', 'intensity', 'word_ids'];
    if (!exactKeys(cue, keys, keys, label)) continue;
    nonEmptyString(cue.id, `${label}.id`);
    nonEmptyString(cue.label, `${label}.label`);
    checkInterval(cue, label, videoDuration);
    if (!cueTypes.includes(cue.type)) fail(`${label}.type must be one of ${cueTypes.join(', ')}`);
    finiteNumber(cue.intensity, `${label}.intensity`, { min: 0, max: 1 });
    if (!Array.isArray(cue.word_ids)) fail(`${label}.word_ids must be an array`);
    else {
      if (new Set(cue.word_ids).size !== cue.word_ids.length) fail(`${label}.word_ids must be unique`);
      for (const id of cue.word_ids) {
        if (typeof id !== 'string' || !wordIds.has(id)) fail(`${label}.word_ids references unknown word ${String(id)}`);
      }
    }
    if (cueIds.has(cue.id)) fail(`${label}.id duplicates ${cue.id}`);
    cueIds.add(cue.id);
  }
}

function main() {
  const args = process.argv.slice(2);
  const checkFiles = args.includes('--check-files');
  const positional = args.filter((arg) => arg !== '--check-files');
  if (positional.length !== 1 || positional[0] === '--help' || positional[0] === '-h') {
    console.error('Usage: node scripts/validate-voice-alignment.mjs <alignment.json> [--check-files]');
    process.exitCode = EXIT_USAGE;
    return;
  }

  const inputPath = path.resolve(process.cwd(), positional[0]);
  let data;
  try {
    data = JSON.parse(fs.readFileSync(inputPath, 'utf8'));
  } catch (error) {
    console.error(`Invalid JSON or unreadable file: ${error.message}`);
    process.exitCode = EXIT_INVALID;
    return;
  }

  validateAlignment(data, { checkFiles, jsonDir: path.dirname(inputPath) });
  if (errors.length > 0) {
    console.error(`Voice alignment invalid (${errors.length} error(s)):`);
    for (const error of errors) console.error(`- ${error}`);
    process.exitCode = EXIT_INVALID;
    return;
  }

  console.log(`Voice alignment valid: ${inputPath}`);
  process.exitCode = EXIT_OK;
}

main();
