#!/usr/bin/env node
// 생성된 하네스를 검사해 위반을 한 줄에 하나씩 낸다(formats 8절 check.mjs 행).
import fs from 'node:fs';
import path from 'node:path';
import { REASONS, reasonOf, projectRoot, readConfig, checkItemErrors } from './lib.mjs';

const root = projectRoot();

const out = [];
const bad = (where, msg) => out.push(where + ': ' + msg);
const read = (rel) => { const p = path.join(root, rel); return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null; };
const lines = (s) => s.split(/\r?\n/);

// 6-1: 에이전트 정의의 사유 줄, 예외의 근거 줄, 검증·권한의 tools 제한
const agentsDir = path.join(root, '.claude', 'agents');
const agentFiles = fs.existsSync(agentsDir) ? fs.readdirSync(agentsDir).filter((f) => f.endsWith('.md')) : [];
for (const f of agentFiles) {
  const rel = '.claude/agents/' + f;
  const text = read(rel);
  const ls = lines(text);
  const reason = reasonOf(text);
  if (!reason) { bad(rel, '사유 줄이 없다'); continue; }
  if (!REASONS.includes(reason)) bad(rel, '사유 값이 아니다: ' + reason);
  if (reason === '예외' && !ls.some((l) => /^근거:\s*\S/.test(l.trim()))) bad(rel, '사유가 예외인데 근거 줄이 없다');
  if (reason === '검증' || reason === '권한') {
    // frontmatter의 tools. 쉼표 꼴과 YAML 목록 꼴을 읽는다. tools가 없으면 모든 도구를 물려받는다.
    const end = ls[0].trim() === '---' ? ls.findIndex((l, k) => k > 0 && l.trim() === '---') : -1;
    const fm = end > 0 ? ls.slice(1, end) : [];
    const i = fm.findIndex((l) => /^tools:/.test(l));
    if (i < 0) { bad(rel, '사유가 ' + reason + '인데 frontmatter에 tools가 없다(모든 도구를 물려받음)'); continue; }
    // 따옴표와 괄호 꼴(Bash(git *))까지 떼고 도구 이름만 본다.
    const clean = (t) => t.trim().replace(/^["']|["']$/g, '').trim();
    const tools = fm[i].slice(6).replace(/[\[\]]/g, '').split(',').map(clean).filter(Boolean);
    for (let j = i + 1; j < fm.length && /^\s*-/.test(fm[j]); j++) tools.push(clean(fm[j].replace(/^\s*-\s*/, '')));
    // 파일을 바꿀 수 있는 도구. Bash는 .claude/hooks/evaluator_shell.py가 명령을 제한하고, 그 목록은 tests/test_evaluator_shell.py가 본다.
    for (const t of ['PowerShell', 'Edit', 'NotebookEdit']) if (tools.some((x) => x === t || x.startsWith(t + '('))) bad(rel, '사유가 ' + reason + '인데 tools에 ' + t + '가 있다');
  }
}

// 7-3·10-4: config.json에 템플릿 자리표시(<…>)가 남으면 검사 명령이나 축이 비어 있는 것과 같다
const cfg = read('.claude/harness/config.json');
if (cfg !== null && /"<[^"<>]*>"/.test(cfg)) bad('.claude/harness/config.json', '템플릿 자리표시(<…>)가 남았다');
for (const e of checkItemErrors(readConfig(root).check)) bad('.claude/harness/config.json', e);

// 1절: .gitignore의 _workspace/ 줄
const gi = read('.gitignore');
if (gi === null || !lines(gi).some((l) => l.trim() === '_workspace/')) bad('.gitignore', '_workspace/ 줄이 없다');

if (out.length) { console.log(out.join('\n')); process.exitCode = 1; }
