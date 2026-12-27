#!/usr/bin/env node
import fs from 'node:fs';

const [kind, file] = process.argv.slice(2);
const fail = (message) => { console.error(`INVALID: ${message}`); process.exit(1); };
if (!['task', 'result'].includes(kind) || !file) {
  console.error('Usage: node scripts/validate-contract.mjs task|result <file.json>');
  process.exit(2);
}
let value;
try { value = JSON.parse(fs.readFileSync(file, 'utf8')); }
catch (error) { fail(`JSON unreadable: ${error.message}`); }
if (!value || Array.isArray(value) || typeof value !== 'object') fail('root must be an object');
const required = kind === 'task'
  ? ['task_id','objective','skill','inputs','constraints','acceptance_criteria','max_tool_calls','max_delegation_depth']
  : ['task_id','status','summary','artifacts','evidence','unresolved'];
for (const key of required) if (!(key in value)) fail(`missing ${key}`);
if (typeof value.task_id !== 'string' || !value.task_id.trim()) fail('task_id must be non-empty');
if (kind === 'task') {
  const skills = ['agent-routing','debug-qa','automation-scraping','code','media-motion','growth-content','game-luau'];
  if (!skills.includes(value.skill)) fail('skill is not in the catalogue');
  if (!Number.isInteger(value.max_tool_calls) || value.max_tool_calls < 1) fail('max_tool_calls must be an integer >= 1');
  if (!Number.isInteger(value.max_delegation_depth) || value.max_delegation_depth < 0) fail('max_delegation_depth must be an integer >= 0');
  if (!Array.isArray(value.acceptance_criteria) || value.acceptance_criteria.length === 0) fail('acceptance_criteria must be a non-empty array');
} else {
  if (!['success','partial','failed'].includes(value.status)) fail('invalid status');
  for (const key of ['artifacts','evidence','unresolved']) if (!Array.isArray(value[key])) fail(`${key} must be an array`);
}
console.log(`VALID ${kind}: ${value.task_id}`);
