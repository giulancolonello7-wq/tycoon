#!/usr/bin/env node
import fs from 'node:fs';
const file = process.argv[2];
const fail = (m) => { console.error(`INVALID: ${m}`); process.exit(1); };
if (!file) { console.error('Usage: node scripts/validate-extraction.mjs <export.json>'); process.exit(2); }
let x;
try { x = JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { fail(`JSON unreadable: ${e.message}`); }
for (const k of ['collection_id','collected_at','method','records','errors']) if (!(k in x)) fail(`missing ${k}`);
if (!['api','html','browser','ocr','manual_export'].includes(x.method)) fail('invalid method');
if (!Array.isArray(x.records) || !Array.isArray(x.errors)) fail('records and errors must be arrays');
if (!Number.isFinite(Date.parse(x.collected_at))) fail('collected_at must be an ISO-compatible date');
for (const [i,r] of x.records.entries()) {
  try { new URL(r.source_url); } catch { fail(`records[${i}].source_url invalid`); }
  if (!Number.isFinite(Date.parse(r.retrieved_at))) fail(`records[${i}].retrieved_at invalid`);
  if (!r.data || Array.isArray(r.data) || typeof r.data !== 'object') fail(`records[${i}].data must be an object`);
  if (r.ocr_confidence != null && (typeof r.ocr_confidence !== 'number' || r.ocr_confidence < 0 || r.ocr_confidence > 1)) fail(`records[${i}].ocr_confidence out of range`);
}
for (const [i,e] of x.errors.entries()) if (!e.source_url || !['http','timeout','policy_block','parse','schema','other'].includes(e.kind) || typeof e.message !== 'string') fail(`errors[${i}] invalid`);
console.log(`VALID extraction: ${x.collection_id} (${x.records.length} records, ${x.errors.length} errors)`);
