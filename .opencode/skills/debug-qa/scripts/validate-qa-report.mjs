#!/usr/bin/env node
import fs from 'node:fs';
const file = process.argv[2];
const fail = (m) => { console.error(`INVALID: ${m}`); process.exit(1); };
if (!file) { console.error('Usage: node scripts/validate-qa-report.mjs <report.json>'); process.exit(2); }
let r;
try { r = JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { fail(`JSON unreadable: ${e.message}`); }
for (const k of ['incident_id','status','expected','observed','environment','reproduction','tests','evidence','unresolved']) if (!(k in r)) fail(`missing ${k}`);
if (!['confirmed','not_reproduced','fixed','blocked'].includes(r.status)) fail('invalid status');
if (!r.environment || typeof r.environment.os !== 'string' || typeof r.environment.runtime !== 'string') fail('environment.os and environment.runtime are required');
if (!r.reproduction || typeof r.reproduction.reproducible !== 'boolean' || !Array.isArray(r.reproduction.steps)) fail('invalid reproduction');
if (!Array.isArray(r.tests) || !Array.isArray(r.evidence) || !Array.isArray(r.unresolved)) fail('tests/evidence/unresolved must be arrays');
for (const [i,t] of r.tests.entries()) {
  if (!t.command || !['passed','flaky','failed','skipped'].includes(t.status)) fail(`tests[${i}] invalid command/status`);
  if (!Number.isInteger(t.attempts) || t.attempts < 1) fail(`tests[${i}].attempts must be >= 1`);
  if (!['passed','failed','skipped'].includes(t.first_attempt_status)) fail(`tests[${i}].first_attempt_status invalid`);
  if (t.status === 'flaky' && t.first_attempt_status !== 'failed') fail(`tests[${i}] flaky must preserve failed first attempt`);
  if (t.status === 'passed' && t.first_attempt_status !== 'passed') fail(`tests[${i}] passed must pass first try`);
}
console.log(`VALID QA report: ${r.incident_id}`);
