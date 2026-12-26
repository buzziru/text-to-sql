// solo-harness 공통 모듈. 형식은 docs/formats.md 1·2·3절.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// 6-1 에이전트 정의의 사유 값과 사유 줄. check.mjs와 guard.mjs가 함께 쓴다.
export const REASONS = ['조사', '병렬', '검증', '권한', '예외'];
export const reasonOf = (text) => String(text).split(/\r?\n/).map((l) => l.trim().match(/^사유:\s*(.*)$/)).find(Boolean)?.[1].trim();

export function git(args, cwd) {
  return execFileSync('git', args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
}

// hook 프로세스에는 CLAUDE_PROJECT_DIR가 있고, Bash로 부른 명령에는 없다(formats 8절).
export function projectRoot(cwd = process.cwd()) {
  if (process.env.CLAUDE_PROJECT_DIR) return process.env.CLAUDE_PROJECT_DIR;
  try { return git(['rev-parse', '--show-toplevel'], cwd); } catch { return cwd; }
}

// 커밋을 임시 worktree로 꺼낸다(formats 7-3 검사 위치). 못 꺼내면 예외를 던진다.
export function addTree(root, rev) {
  const tree = fs.mkdtempSync(path.join(os.tmpdir(), 'solo-harness-'));
  try { git(['worktree', 'add', '-q', '--detach', tree, rev], root); } catch (e) { fs.rmSync(tree, { recursive: true, force: true }); throw e; }
  return tree;
}
export function removeTree(root, tree) {
  try { git(['worktree', 'remove', '--force', tree], root); } catch { try { fs.rmSync(tree, { recursive: true, force: true }); } catch { /* 남은 폴더는 임시 폴더 정리에 맡긴다 */ } }
  try { git(['worktree', 'prune'], root); } catch { /* 다음 prune에 맡긴다 */ }
}

// check는 명령 문자열의 배열이다(formats 7-3). 어긋난 곳마다 위반 문장을 낸다.
export function checkItemErrors(checks) {
  if (checks === undefined) return [];
  if (!Array.isArray(checks)) return ['check는 명령 문자열의 배열이다'];
  return checks.filter((c) => typeof c !== 'string')
    .map((c) => 'check 항목은 명령 문자열이다(paths 꼴은 없어졌다): ' + (c?.run ?? JSON.stringify(c)));
}

export const harnessDir = (root) => path.join(root, '.claude', 'harness');

export function readConfig(root) {
  try { return JSON.parse(fs.readFileSync(path.join(harnessDir(root), 'config.json'), 'utf8')); } catch { return {}; }
}

// 대기 목록은 git 공통 디렉터리에 둔다(formats 1절). 상대 경로로 나올 수 있어 절대 경로로 바꾼다.
const commonDir = (root) => path.resolve(root, git(['rev-parse', '--git-common-dir'], root));
export const queuePath = (root) => path.join(commonDir(root), 'solo-harness', 'queue.jsonl');
// findings는 기본 작업 트리(공통 디렉터리의 부모)의 _workspace/findings/에 둔다(formats 1절). 어느 worktree에서 쓰고 읽어도 같은 곳이다.
export const findingsDir = (root) => path.join(path.dirname(commonDir(root)), '_workspace', 'findings');

export function currentTask(root) {
  return git(['rev-parse', '--abbrev-ref', 'HEAD'], root);
}

export function normPath(p) {
  return String(p).split(String.fromCharCode(92)).join('/').replace(/^([A-Za-z]):/, (_, d) => d.toLowerCase() + ':');
}

// 대상 경로를 저장소 기준 상대 경로로 맞춘다(3-1). 앵커(#R2)와 guard#<id>는 그대로 둔다.
// 같은 파일이 절대 경로·./ 꼴로 들어와 다른 키로 갈리지 않게 한다.
export function relPath(root, t) {
  const s = String(t);
  const i = s.indexOf('#');
  const p = i < 0 ? s : s.slice(0, i);
  if (!p) return s;
  return normPath(path.isAbsolute(p) ? path.relative(root, p) : path.normalize(p)) + (i < 0 ? '' : s.slice(i));
}

export function readQueue(file) {
  if (!fs.existsSync(file)) return [];
  return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).flatMap((l) => {
    try { return [JSON.parse(l)]; } catch { return []; }
  });
}

// kind 다음에 date·at을 두고 나머지 칸을 잇는다. 넘긴 date·at이 있으면 그대로 쓴다.
export function appendQueue(file, entry) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const { kind, ...rest } = entry;
  fs.appendFileSync(file, JSON.stringify({ kind, ...stamp(), ...rest }) + '\n');
}

export const today = () => new Date().toISOString().slice(0, 10);
// 대기 목록의 모든 줄에 date와 at(시각)을 둔다(3절).
export const stamp = () => { const at = new Date().toISOString(); return { date: at.slice(0, 10), at }; };

export function parseArgs(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith('--')) {
      const k = argv[i].slice(2);
      const v = argv[i + 1] !== undefined && !argv[i + 1].startsWith('--') ? argv[++i] : true;
      out[k] = v;
    } else out._.push(argv[i]);
  }
  return out;
}

// base와 head의 merge-base부터 head까지 커밋된 변경. merge-base를 못 찾으면 null.
export function changedRange(root, base, head) {
  let mb;
  try { mb = git(['merge-base', base, head], root); } catch { return null; }
  return { mb, changed: git(['-c', 'core.quotepath=false', 'diff', '--name-only', '--no-renames', mb, head], root).split(/\r?\n/).filter(Boolean) };
}

// outputs의 항목은 디렉터리면 그 아래 모든 파일, 파일이면 그 파일 하나다.
const under = (root, list, p) => list.map((o) => relPath(root, o).replace(/\/+$/, '')).some((o) => p === o || p.startsWith(o + '/'));

// 바뀐 파일 가운데 평가받아야 하는 산출물. 무엇이 산출물인지는 review_diffs.py의 is_output과 같다.
export function evaluatedOutputs(root, changed, config) {
  return changed.filter((p) => path.posix.basename(p) !== 'CLAUDE.md' && under(root, config.outputs || [], p)
    && !under(root, config.no_reevaluation || [], p));
}

// 6-3 findings. 라운드 번호는 파일 이름의 N, 숫자 순으로 정렬한다.
export function readRounds(root, task) {
  const dir = path.join(findingsDir(root), ...task.split('/'));
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir).map((f) => f.match(/^r(\d+)\.json$/)).filter(Boolean)
    .map((m) => ({ n: Number(m[1]), ref: '_workspace/findings/' + task + '/' + m[0], data: parseFindings(path.join(dir, m[0])) }))
    .sort((a, b) => a.n - b.n);
}

// 깨진 findings는 null로 돌려 pr-findings에서 막는다. 예외로 두면 전체가 통과해 평가를 건너뛰게 된다.
function parseFindings(file) {
  try {
    const d = JSON.parse(fs.readFileSync(file, 'utf8'));
    const objs = (v) => Array.isArray(v) && v.every((x) => x && typeof x === 'object');
    const strs = (v) => Array.isArray(v) && v.every((x) => typeof x === 'string');
    if (!d || typeof d.commit !== 'string' || typeof d.rubric !== 'string' || !objs(d.findings ?? []) || !strs(d.inputs ?? [])) return null;
    if ((d.findings ?? []).some((f) => typeof f.id !== 'string' || typeof f.item !== 'string')) return null;
    return { ...d, findings: d.findings ?? [], inputs: d.inputs ?? [] };
  } catch { return null; }
}
