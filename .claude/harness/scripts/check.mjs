#!/usr/bin/env node
// 생성된 하네스를 검사해 위반을 한 줄에 하나씩 낸다(formats 8절 check.mjs 행).
import fs from 'node:fs';
import path from 'node:path';
import { TYPES, REASONS, reasonOf, CL, projectRoot, parseArgs, changelogRows, harnessRange, readConfig, checkItemErrors } from './lib.mjs';

const a = parseArgs(process.argv.slice(2));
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

// 4절: 변경 이력의 칸, 장치, build 첫 행
const KINDS = ['쌓임', '보완'];
const cl = read(CL);
if (cl === null) bad(CL, '파일이 없다');
else {
  const body = changelogRows(cl);
  body.forEach((r, i) => {
    const at = CL + ' ' + (i + 1) + '행';
    if (r.length !== 8) { bad(at, '칸이 8개가 아니다(' + r.length + '개)'); return; }
    if (!KINDS.includes(r[1])) bad(at, '종류 값이 아니다: ' + r[1] + ' (쓸 수 있는 값: ' + KINDS.join(', ') + ')');
    if (!TYPES.includes(r[2])) bad(at, '유형 값이 아니다: ' + r[2] + ' (쓸 수 있는 값: ' + TYPES.join(', ') + ')');
    if (!r[6] || /^장치 없음:\s*$/.test(r[6])) bad(at, '장치 칸이 비었다');
  });
  const f = body[0];
  if (!f || f[1] !== '쌓임' || f[2] !== 'workflow' || f[6] !== '장치 없음: 첫 구축' || f[7] !== 'build') {
    bad(CL, '첫 행이 build 행이 아니다(종류 쌓임, 유형 workflow, 장치 "장치 없음: 첫 구축", 근거 build)');
  }
}

// 7-3·10-4: config.json에 템플릿 자리표시(<…>)가 남으면 검사 명령이나 축이 비어 있는 것과 같다
const cfg = read('.claude/harness/config.json');
if (cfg !== null && /"<[^"<>]*>"/.test(cfg)) bad('.claude/harness/config.json', '템플릿 자리표시(<…>)가 남았다');
for (const e of checkItemErrors(readConfig(root).check)) bad('.claude/harness/config.json', e);

// 1절: .gitignore의 _workspace/ 줄
const gi = read('.gitignore');
if (gi === null || !lines(gi).some((l) => l.trim() === '_workspace/')) bad('.gitignore', '_workspace/ 줄이 없다');

// 4절 범위 규칙: merge-base부터 HEAD까지 하네스 파일이 바뀌었는데 변경 이력에 새 행이 없으면 위반
const base = typeof a.base === 'string' ? a.base : 'origin/main';
const range = harnessRange(root, base);
if (!range) bad('--base ' + base, 'HEAD와의 merge-base를 찾지 못했다');
else if (range.touched.length && !range.newRows.length) bad(CL, '하네스 파일이 바뀌었는데 새 행이 없다: ' + range.touched.join(', '));

if (out.length) { console.log(out.join('\n')); process.exitCode = 1; }
