#!/usr/bin/env node
// PreToolUse hook(formats 7-2). 판정은 7-3, 검증·권한 에이전트의 Write 제한은 6-1, 관찰과 라운드는 3-1·3-3, 알림은 3-5, 시간은 3-6.
// 막을 때만 deny JSON을 stdout에 쓰고, 통과면 아무것도 쓰지 않는다. 끝 코드는 늘 0이다.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { projectRoot, readConfig, queuePath, findingsDir, readQueue, appendQueue, addTree, removeTree, currentTask, normPath, relPath, reasonOf, git, pending, pendingMarkdown, harnessRange, sides, readRounds, findingObservations } from './lib.mjs';

const SCRIPTS = path.dirname(fileURLToPath(import.meta.url));

// 7-1: 거부 규칙 꼴은 프로젝트 .claude/settings.json에서 읽는다. Bash(...) 꼴만 읽는다. *는 아무 글자열이다.
// 읽지 못하면 빈 목록을 돌려 main-push·broad-add 관찰만 빠지고 나머지 검사는 돈다.
function denyPatterns(root) {
  try {
    return JSON.parse(fs.readFileSync(path.join(root, '.claude', 'settings.json'), 'utf8')).permissions.deny
      .map((r) => r.match(/^Bash\((.*)\)$/)?.[1]).filter(Boolean);
  } catch { return []; }
}
const glob = (p) => new RegExp('^' + p.split('*').map((s) => s.replace(/[.+?^$(){}|[\]\\]/g, '\\$&')).join('.*') + '$');

function deny(reason) {
  process.stdout.write(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: reason } }));
}

// 3-1 관찰. 이미 있는 id는 건너뛴다.
function observe(root, e) {
  const file = queuePath(root);
  if (readQueue(file).some((x) => x.kind === 'observation' && x.id === e.id)) return;
  appendQueue(file, { kind: 'observation', id: e.id, task: e.task, source: e.source, type: e.type, target: e.target, summary: e.summary, ref: e.ref });
}
const guardObs = (root, task, id, summary, ref, source = 'guard', type = 'workflow') =>
  observe(root, { id: task + ':' + source + ':' + id + ':' + Date.now(), task, source, type, target: 'guard#' + id, summary, ref });

// 6-1: agent_type(정의의 name)으로 정의 파일을 찾아 사유 값을 읽는다.
function agentReason(root, name) {
  const dir = path.join(root, '.claude', 'agents');
  if (!name || !fs.existsSync(dir)) return null;
  for (const f of fs.readdirSync(dir).filter((f) => f.endsWith('.md'))) {
    const text = fs.readFileSync(path.join(dir, f), 'utf8');
    const fmName = text.match(/^name:\s*(.+)$/m)?.[1].trim().replace(/^["']|["']$/g, '');
    if (fmName !== name && f !== name + '.md') continue;
    return reasonOf(text) ?? null;
  }
  return null;
}

// eval-write(7-3): 검증·권한 에이전트는 findings 폴더(기본 작업 트리의 _workspace/findings/) 아래에만 쓴다.
// 질문 작성 에이전트는 테스트용 질문이 records로 공유되지 않게 _workspace/questions/ 아래에만 쓴다.
const writeDir = (root, agent) => (agent === 'question-writer' ? path.join(root, '_workspace', 'questions') : findingsDir(root));
function evalWrite(root, cwd, agent, filePath) {
  const reason = agentReason(root, agent);
  if (reason !== '검증' && reason !== '권한') return;
  const p = normPath(path.resolve(cwd, String(filePath)));
  const dir = normPath(writeDir(root, agent));
  if (p.startsWith(dir + '/')) return;
  deny('[guard#eval-write] 사유가 ' + reason + '인 에이전트(' + agent + ')는 ' + dir + '/ 아래에만 쓸 수 있다: ' + filePath);
}

// 3-3: findings 파일이 쓰일 때마다 라운드를 남긴다. 작업과 라운드 번호는 경로에서, 지적 수는 쓰는 내용에서 읽는다.
function roundWrite(root, cwd, filePath, content) {
  const p = normPath(path.resolve(cwd, String(filePath)));
  const pre = normPath(findingsDir(root)) + '/';
  const m = p.startsWith(pre) && p.slice(pre.length).match(/^(.+)\/r(\d+)\.json$/);
  if (!m) return;
  const e = { kind: 'round', task: m[1], n: Number(m[2]) };
  try {
    const fs_ = JSON.parse(String(content)).findings || [];
    e.counts = ['must', 'should'].map((s) => fs_.filter((f) => f && f.severity === s).length);
  } catch { /* 내용을 못 읽으면 counts 없이 남긴다 */ }
  appendQueue(queuePath(root), e);
}

// 3-6: 사유가 검증인 에이전트를 부르면 평가 시작을 남긴다.
function evalStart(root, name) {
  if (agentReason(root, name) !== '검증') return;
  // commit은 record.mjs checks가 다음 라운드 diff의 base로 쓴다(3-6, 3-7).
  appendQueue(queuePath(root), { kind: 'eval-start', task: currentTask(root), agent: name, commit: git(['rev-parse', 'HEAD'], root) });
}

// 5절: 위임 원칙을 Agent 호출 결과 옆에 맥락으로 더한다. 막지 않는다.
function delegationContext() {
  const text = fs.readFileSync(path.join(SCRIPTS, '..', 'context', 'delegation.md'), 'utf8').trim();
  process.stdout.write(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PreToolUse', additionalContext: text } }));
}

// 3-6: 브랜치를 만든 시각(reflog의 가장 오래된 줄). 없으면 범위의 첫 커밋 시각, 그것도 없으면 null.
function branchStart(root, task, mb, head) {
  try {
    const last = git(['reflog', 'show', '--date=unix', '--format=%gd', 'refs/heads/' + task], root).split(/\r?\n/).filter(Boolean).at(-1);
    const t = last && last.match(/@\{(\d+)\}$/);
    if (t) return new Date(Number(t[1]) * 1000).toISOString();
  } catch { /* reflog가 없으면 다음으로 */ }
  try {
    const first = mb && git(['log', '--reverse', '--format=%cI', mb + '..' + head], root).split(/\r?\n/).filter(Boolean)[0];
    if (first) return new Date(first).toISOString();
  } catch { /* 없으면 null */ }
  return null;
}

// PR 본문: --body-file/-F 파일, 아니면 --body/-b 뒤의 명령 문자열(heredoc 안의 따옴표에 끊기지 않게 나머지를 통째로 본다).
function prBody(cmd, cwd) {
  const f = cmd.match(/(?:^|\s)(?:--body-file|-F)(?:=|\s+)(?:"([^"]*)"|'([^']*)'|(\S+))/);
  if (f) {
    const p = path.resolve(cwd, f[1] ?? f[2] ?? f[3]);
    return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : '';
  }
  const b = cmd.match(/(?:^|\s)(?:--body|-b)(?:=|\s+)/);
  return b ? cmd.slice(b.index) : '';
}

// PR에 들어갈 커밋(head)을 임시 worktree로 꺼내 그 안에서 검사한다. 커밋하지 않은 변경이 판정에 섞이지 않게 한다.
function prCreate(root, cwd, cmd, task, head) {
  let tree;
  try { tree = addTree(root, head); }
  catch (e) {
    // 내부 오류로 통과시키면 평가 검사까지 건너뛰므로 막는다.
    const reason = 'PR 브랜치 커밋(' + head + ')을 임시 worktree로 꺼내지 못했다: ' + String(e.message || e).split('\n')[0];
    guardObs(root, task, 'pr-harness', reason, cmd);
    return deny('[guard#pr-harness] ' + reason);
  }
  try { prChecks(root, cwd, cmd, task, head, tree); } finally { removeTree(root, tree); }
}

function prChecks(root, cwd, cmd, task, head, tree) {
  const block = (id, reason, obs = true) => {
    if (obs) guardObs(root, task, id, reason, cmd);
    deny('[guard#' + id + '] ' + reason);
  };
  // pr-harness: head 커밋의 check.mjs가 실패하면 막는다(4절의 변경 이력 행 규칙 포함). 검사 규칙을 고친 PR이 옛 규칙으로 막히지 않게 한다.
  try {
    execFileSync(process.execPath, [path.join(tree, '.claude', 'harness', 'scripts', 'check.mjs'), '--base', 'origin/main'],
      { cwd: tree, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 60000, env: { ...process.env, CLAUDE_PROJECT_DIR: tree } });
  } catch (e) {
    return block('pr-harness', 'check.mjs가 실패했다. 고친 뒤 다시 만든다.\n' + ((e.stdout || '') + (e.stderr || '')).trim());
  }

  // 평가 생략 조건(7-3): outputs가 있으면 하네스 쪽이 아닌 산출물이 바뀌지 않았을 때,
  // 없으면 변경 이력 새 행이 있고 바뀐 파일이 모두 하네스 쪽(하네스 파일, 새 행의 대상·장치 칸)일 때 1~3을 건너뛴다.
  // 4(pr-check)는 평가 생략과 상관없이 본다. 칸을 잘못 채워도 검사까지 빠지지는 않게 한다.
  const range = harnessRange(root, 'origin/main', head);
  const config = readConfig(tree);
  const checks = config.check || [];
  const skip = range && sides(root, range, config).skip;

  const rounds = readRounds(root, task);
  if (!skip) {
    // 1. pr-findings
    if (!rounds.length) return block('pr-findings', '이번 작업(' + task + ')의 findings가 없다. 평가 에이전트로 평가해 _workspace/findings/' + task + '/r<N>.json을 남긴 뒤 만든다.');
    const last = rounds.at(-1);
    if (rounds.some((x) => !x.data)) return block('pr-findings', 'findings 파일을 읽지 못했다(JSON이 아니거나, commit·rubric 칸이 없거나, findings·inputs 형식이나 지적의 id·item이 어긋난다): ' + rounds.filter((x) => !x.data).map((x) => x.ref).join(', ') + '. 평가를 다시 받는다.');
    let changedSince;
    try { changedSince = git(['-c', 'core.quotepath=false', 'diff', '--name-only', '--no-renames', last.data.commit, head], root).split(/\r?\n/).filter(Boolean); }
    catch { return block('pr-findings', last.ref + '의 commit(' + last.data.commit + ')을 찾지 못했다. 평가를 다시 받는다.'); }
    // 2. pr-verdict: 마지막 라운드에 must가 없어야 통과
    const musts = (last.data.findings || []).filter((f) => f.severity === 'must');
    if (musts.length) return block('pr-verdict', last.ref + '에 must 지적이 ' + musts.length + '개 있다(' + musts.map((f) => f.id).join(', ') + '). 고치고 다시 평가한다.');
    // 3. pr-stale: 평가한 commit 뒤에 입력 파일이 바뀌었으면 막는다
    // inputs가 절대 경로나 ./x 꼴이어도 git diff의 저장소 기준 경로와 맞춘다.
    const stale = last.data.inputs.map((f) => relPath(root, f)).filter((f) => changedSince.includes(f));
    if (stale.length) return block('pr-stale', '평가 뒤 입력 파일이 바뀌었다: ' + stale.join(', ') + '. 다시 평가한다.');
  }
  // 4. pr-check: check가 있으면 head와 같은 트리의 check-pass 줄(3-7)이 있어야 한다. 평가 생략 조건에 들어도 본다.
  // 검사를 어떻게 돌릴지는 프로젝트가 정하므로 여기서 명령을 돌리지 않는다.
  if (checks.length) {
    const headTree = git(['rev-parse', head + '^{tree}'], root);
    if (!readQueue(queuePath(root)).some((e) => e.kind === 'check-pass' && e.tree === headTree)) {
      const reason = 'head(' + head + ')와 같은 트리의 검사 통과 기록이 없다. 커밋한 뒤 record.mjs checks를 돌리고 다시 만든다.';
      guardObs(root, task, 'pr-check', reason, cmd, 'check', 'mechanical');
      return block('pr-check', reason, false);
    }
  }

  // 5. 모든 라운드 지적을 관찰로 남긴다(3-1). 라운드 줄은 findings를 쓸 때 이미 남았다(3-3).
  // 평가 생략 조건에 들어 1단계를 건너뛰었으면 깨진 findings가 있을 수 있어 읽힌 라운드만 쓴다.
  for (const e of findingObservations(root, rounds, task)) observe(root, e);

  // 6. pr-alert: 알릴 키가 있는데 본문에 하네스 변경 후보 절이 없으면 막는다. 관찰은 남기지 않는다.
  const list = pending(readQueue(queuePath(root)));
  if (list.length && !/#+\s*하네스 변경 후보/.test(prBody(cmd, cwd))) {
    return block('pr-alert', 'PR 본문에 하네스 변경 후보 절이 없다. 아래 절을 본문에 넣어 다시 만든다.\n\n' + pendingMarkdown(list), false);
  }
  // 7. 모두 통과하면 pr 줄을 남긴다(3-6). harness는 4절의 하네스 변경 PR(변경 이력 새 행이 있음).
  appendQueue(queuePath(root), { kind: 'pr', task, start: branchStart(root, task, range?.mb, head), harness: Boolean(range?.newRows.length) });
}

// 따옴표 안의 글자를 같은 길이의 _로 가린다. 메시지 본문에 든 명령 글자를 명령으로 읽지 않기 위해서다.
function maskQuotes(cmd, bash) {
  let out = '';
  let q = null;
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i];
    if (q) {
      if (c === q && !(q === '"' && cmd[i - 1] === '\\')) { q = null; out += c; } else out += '_';
    } else if (bash && c === '\\') {
      // bash: 따옴표 밖의 역슬래시는 다음 글자를 가리고('it'\''s' 꼴), 역슬래시+줄바꿈은 명령을 잇는다. PowerShell에서 역슬래시는 경로 구분자다.
      if (i + 1 < cmd.length) out += c + (cmd[i + 1] === '\n' ? ' ' : '_');
      else out += c;
      i++;
    } else {
      if (c === "'" || c === '"') q = c;
      out += c;
    }
  }
  // 따옴표가 끝까지 닫히지 않으면 가리지 않는다. 가리면 뒤따르는 명령까지 검사 없이 지나간다.
  return q ? cmd : out;
}

// 명령 단위(&&, ||, ;, |, 줄바꿈으로 나뉨. bash 줄 이음은 나누지 않음)가 gh pr create(별칭 gh pr new, -R 같은 전역 옵션 포함)로 시작하면 그 단위를 원문과 가린 꼴로 돌려준다.
function prSegment(cmd, bash) {
  const m = maskQuotes(cmd, bash);
  let start = 0;
  for (const x of [...m.matchAll(/&&|\|\||;|\||\n/g), { index: m.length, 0: '' }]) {
    const seg = m.slice(start, x.index);
    const lead = seg.length - seg.trimStart().length;
    if (/^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*gh(?:\.exe)?\s+(?:\S+\s+)*?pr\s+(?:create|new)\b/.test(seg.trimStart())) {
      return { text: cmd.slice(start + lead, x.index), masked: seg.slice(lead) };
    }
    start = x.index + x[0].length;
  }
  return null;
}

// --head/-H 값. owner:branch 꼴이면 브랜치만 쓴다.
function headOf(seg) {
  const i = seg.masked.search(/(?:^|\s)(?:--head|-H)(?:=|\s)/);
  if (i < 0) return null;
  const h = seg.text.slice(i).match(/^\s?(?:--head|-H)(?:=|\s+)(?:"([^"]*)"|'([^']*)'|(\S+))/);
  const v = h && (h[1] ?? h[2] ?? h[3]);
  return v ? v.replace(/^[^:]*:/, '') : null;
}

function main(input) {
  const cwd = input.cwd || process.cwd();
  const root = projectRoot(cwd);
  const ti = input.tool_input || {};
  if (input.tool_name === 'Write') { roundWrite(root, cwd, ti.file_path, ti.content); return evalWrite(root, cwd, input.agent_type, ti.file_path); }
  if (input.tool_name === 'Agent') { evalStart(root, ti.subagent_type); return delegationContext(); }
  // PowerShell 도구도 같은 명령 문자열(tool_input.command)로 본다. Windows에서는 Bash 대신 쓰인다.
  if (input.tool_name !== 'Bash' && input.tool_name !== 'PowerShell') return;
  const cmd = String(ti.command || '');
  const segs = cmd.split(/&&|\|\||;|\||\n/).map((s) => s.trim()).filter(Boolean);
  const hit = (pats) => segs.some((s) => pats.some((p) => glob(p).test(s)));
  const task = () => currentTask(root);
  // main-push, broad-add: 관찰만 남기고 통과(막는 것은 7-1 거부 규칙)
  const patterns = denyPatterns(root);
  if (hit(patterns.filter((p) => p.startsWith('git push')))) guardObs(root, task(), 'main-push', 'main 푸시 꼴의 명령을 시도했다', cmd);
  if (hit(patterns.filter((p) => p.startsWith('git add')))) guardObs(root, task(), 'broad-add', '넓은 add 꼴의 명령을 시도했다', cmd);
  // PR 검사는 --head가 가리키는 브랜치로 판정한다. 셸이 정하는 작업 폴더를 짐작하지 않도록 --head를 요구한다.
  const seg = prSegment(cmd, input.tool_name === 'Bash');
  if (!seg) return;
  const name = headOf(seg);
  if (!name) return deny('[guard#pr-head] gh pr create에 --head가 없다. 작업 브랜치를 원격에 올린 뒤 --head <작업>을 붙여 다시 만든다.');
  let head = null;
  for (const r of ['refs/heads/' + name, 'refs/remotes/origin/' + name]) {
    try { head = git(['rev-parse', '--verify', '--quiet', r + '^{commit}'], root); break; } catch { /* 다음 후보 */ }
  }
  if (!head) {
    const reason = 'PR 브랜치(' + name + ')를 찾지 못했다. 브랜치를 만들고 커밋한 뒤 다시 만든다.';
    guardObs(root, name, 'pr-harness', reason, seg.text);
    return deny('[guard#pr-harness] ' + reason);
  }
  prCreate(root, cwd, seg.text, name, head);
}

// 내부 오류는 통과시킨다(막을 일만 막는다).
try { main(JSON.parse(fs.readFileSync(0, 'utf8'))); } catch { /* 통과 */ }
