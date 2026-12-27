#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
const file = process.argv[2];
if (!file) { console.error('Usage: node scripts/probe-media.mjs <media-file>'); process.exit(2); }
const r = spawnSync('ffprobe', ['-v','error','-show_streams','-show_format','-of','json',file], {encoding:'utf8', timeout:60000});
if (r.error) { console.error(`FFPROBE_UNAVAILABLE: ${r.error.message}`); process.exit(2); }
if (r.status !== 0) { console.error(r.stderr || `ffprobe exited ${r.status}`); process.exit(r.status || 1); }
let data;
try { data = JSON.parse(r.stdout); } catch (e) { console.error(`Invalid ffprobe JSON: ${e.message}`); process.exit(1); }
const streams = data.streams || [];
const video = streams.find(s => s.codec_type === 'video');
const audio = streams.find(s => s.codec_type === 'audio');
if (!video) { console.error('INVALID: no video stream'); process.exit(1); }
console.log(JSON.stringify({file, duration: data.format?.duration ?? null, format: data.format?.format_name ?? null, video: {codec: video.codec_name, width: video.width, height: video.height, fps: video.avg_frame_rate ?? null, pixel_format: video.pix_fmt ?? null}, audio: audio ? {codec: audio.codec_name, sample_rate: audio.sample_rate ?? null, channels: audio.channels ?? null} : null}, null, 2));
