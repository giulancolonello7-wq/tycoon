#!/usr/bin/env node
import fs from 'node:fs';
const file = process.argv[2];
const fail = (m) => { console.error(`INVALID: ${m}`); process.exit(1); };
if (!file) { console.error('Usage: node scripts/validate-render-job.mjs <job.json>'); process.exit(2); }
let j;
try { j = JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { fail(`JSON unreadable: ${e.message}`); }
const expected = {'react-composition':'remotion','procedural-graphics':'html-canvas','postprocess':'ffmpeg'};
if (!j.job_id || !expected[j.job_type]) fail('job_id or job_type invalid');
if (j.renderer !== expected[j.job_type]) fail(`${j.job_type} requires renderer ${expected[j.job_type]}`);
if (!j.output || typeof j.output.path !== 'string' || !Number.isInteger(j.output.width) || j.output.width < 1 || !Number.isInteger(j.output.height) || j.output.height < 1 || typeof j.output.fps !== 'number' || j.output.fps <= 0) fail('invalid output contract');
if (!j.timeline || !Number.isInteger(j.timeline.duration_frames) || j.timeline.duration_frames < 1) fail('duration_frames must be a positive integer');
if (!Array.isArray(j.inputs)) fail('inputs must be an array');
console.log(`VALID render job: ${j.job_id} -> ${j.renderer}`);
