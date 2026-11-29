/**
 * DSH host plugin: JX3 花萼楼 daily sign-in.
 *
 * The game runs at high integrity, so this host plugin only triggers a
 * Windows scheduled task registered with RunLevel=Highest. The task runs the
 * Python automation in the user's interactive session, with no UAC prompt.
 *
 * Tool definitions are registry-ready objects: `parameters` and
 * `output.schema` are raw JSON Schemas. Do not pass an empty `{}` here; the
 * model API rejects a missing `type: "object"`.
 */

import { execFile } from 'node:child_process';
import { promises as fs } from 'node:fs';
import path from 'node:path';

export const name = 'jx3-auto';
export const inject = ['tools'];

const DEFAULT_ROOT = 'F:\\work\\jx3Automatic';
const SIGNIN_TASK = 'JX3-Huaelou-Signin';
const PROBE_TASK = 'JX3-Huaelou-Probe';
const CHABING_TASK = 'JX3-Chabing-Daily';
const LOGIN_TASK = 'JX3-Login';

const NO_PARAMS = {
  type: 'object',
  properties: {},
};

const OUTPUT = {
  schema: {
    type: 'object',
    additionalProperties: false,
    properties: {
      ok: { type: 'boolean' },
      message: { type: 'string' },
      data: { type: 'object', additionalProperties: true },
    },
    required: ['ok', 'message'],
  },
  render: (_args, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }],
};

function exec(command, args, timeout = 30000) {
  return new Promise((resolve) => {
    execFile(command, args, { windowsHide: true, timeout }, (error, stdout, stderr) => {
      resolve({
        code: error?.code ?? 0,
        error: error ? String(error.message) : undefined,
        stdout: String(stdout ?? '').trim(),
        stderr: String(stderr ?? '').trim(),
      });
    });
  });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function listRuns(root, suffix) {
  const runsDir = path.join(root, 'debug', 'runs');
  const entries = await fs.readdir(runsDir, { withFileTypes: true }).catch(() => []);
  return entries
    .filter((entry) => entry.isDirectory() && entry.name.endsWith(suffix))
    .map((entry) => path.join(runsDir, entry.name));
}

async function readJson(file) {
  try {
    return JSON.parse(await fs.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

async function latestResult(root, suffix) {
  const dirs = await listRuns(root, suffix);
  const scored = [];
  for (const dir of dirs) {
    const file = path.join(dir, 'result.json');
    const stat = await fs.stat(file).catch(() => null);
    if (!stat) continue;
    scored.push({ dir, file, mtime: stat.mtimeMs });
  }
  scored.sort((a, b) => b.mtime - a.mtime);
  for (const item of scored) {
    const data = await readJson(item.file);
    if (data) return { ...data, run_dir: item.dir };
  }
  return null;
}

async function waitForNewResult(root, startedAt, timeoutMs, suffix) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    for (const dir of await listRuns(root, suffix)) {
      const file = path.join(dir, 'result.json');
      const stat = await fs.stat(file).catch(() => null);
      if (!stat || stat.mtimeMs < startedAt - 1000) continue;
      const data = await readJson(file);
      if (data) return { ...data, run_dir: dir };
    }
    await sleep(400);
  }
  return null;
}

async function triggerTask(taskName) {
  return exec('schtasks', ['/run', '/tn', taskName], 20000);
}

async function taskInstalled(taskName) {
  const result = await exec('schtasks', ['/query', '/tn', taskName, '/fo', 'LIST'], 15000);
  return result.code === 0;
}

async function waitForProbe(root, startedAt, timeoutMs) {
  const file = path.join(root, 'debug', 'probe_result.json');
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const stat = await fs.stat(file).catch(() => null);
    if (stat && stat.mtimeMs >= startedAt - 1000) {
      const data = await readJson(file);
      if (data) return data;
    }
    await sleep(400);
  }
  return null;
}

function present(title) {
  return { card: 'generic', title, kind: 'other' };
}

export function apply(ctx, config = {}) {
  const root = typeof config.root === 'string' && config.root ? config.root : DEFAULT_ROOT;

  ctx.tools.register({
    name: 'jx3_huaelou_signin',
    description:
      'Run the JX3 花萼楼 daily sign-in now: open the lantern, draw the fortune, confirm, and close the panel. ' +
      'It triggers the elevated scheduled task JX3-Huaelou-Signin (no UAC). The game must be running at 2560x1351 fullscreen.',
    parameters: NO_PARAMS,
    output: OUTPUT,
    async execute() {
      const startedAt = Date.now();
      const trigger = await triggerTask(SIGNIN_TASK);
      if (trigger.code !== 0) {
        return {
          ok: false,
          message: `无法启动计划任务 ${SIGNIN_TASK}: ${trigger.stderr || trigger.error || trigger.code}`,
          data: { task: SIGNIN_TASK },
        };
      }
      const result = await waitForNewResult(root, startedAt, 90000, '_huaelou');
      if (!result) {
        return {
          ok: false,
          message:
            '任务已触发，但 90 秒内没有产生新的签到结果。请确认游戏已启动、已登录并处于 2560x1351 全屏，然后重试。',
          data: { task: SIGNIN_TASK },
        };
      }
      return {
        ok: Boolean(result.ok),
        message: result.message || (result.ok ? '签到完成' : '签到失败'),
        data: {
          run_dir: result.run_dir,
          screenshots: result.screenshots ?? [],
        },
      };
    },
    presentCall: () => present('JX3 花萼楼签到'),
  });

  ctx.tools.register({
    name: 'jx3_chabing_daily',
    description:
      'Claim the JX3 每日茶饼 now: press ctrl+c to open 红尘侠影, click the 每日茶饼 button at the top, then close the panel. ' +
      'It triggers the elevated scheduled task JX3-Chabing-Daily (no UAC) and starts with a random delay under 5 seconds, ' +
      'so it does not run right on top of the sign-in. The game must be running at 2560x1351 fullscreen.',
    parameters: NO_PARAMS,
    output: OUTPUT,
    async execute() {
      const startedAt = Date.now();
      const trigger = await triggerTask(CHABING_TASK);
      if (trigger.code !== 0) {
        return {
          ok: false,
          message: `无法启动计划任务 ${CHABING_TASK}：${trigger.stderr || trigger.error || trigger.code}。先在管理员终端运行 tools/setup_tasks.ps1 注册任务。`,
          data: { task: CHABING_TASK },
        };
      }
      const result = await waitForNewResult(root, startedAt, 120000, '_chabing');
      if (!result) {
        return {
          ok: false,
          message:
            '任务已触发，但 120 秒内没有产生新的茶饼结果。请确认游戏已启动、已登录并处于 2560x1351 全屏，然后重试。',
          data: { task: CHABING_TASK },
        };
      }
      return {
        ok: Boolean(result.ok),
        message: result.message || (result.ok ? '茶饼已领取' : '茶饼领取失败'),
        data: {
          run_dir: result.run_dir,
          screenshots: result.screenshots ?? [],
        },
      };
    },
    presentCall: () => present('JX3 每日茶饼'),
  });

  ctx.tools.register({
    name: 'jx3_login',
    description:
      'Log into JX3 from scratch: bring the launcher up (or start it), wait for an update if there is one, ' +
      'click 开始游戏, wait for loading, type the account password into the login form, pick the configured ' +
      'character and enter the world. Triggers the elevated scheduled task JX3-Login (no UAC). ' +
      'It reports 游戏在更新 / 排队中 / 已停止：<reason> when it stops instead of finishing.',
    parameters: NO_PARAMS,
    output: OUTPUT,
    async execute() {
      const startedAt = Date.now();
      const trigger = await triggerTask(LOGIN_TASK);
      if (trigger.code !== 0) {
        return {
          ok: false,
          message: `无法启动计划任务 ${LOGIN_TASK}：${trigger.stderr || trigger.error || trigger.code}。先在管理员终端运行 tools/setup_tasks.ps1 注册任务。`,
          data: { task: LOGIN_TASK },
        };
      }
      const result = await waitForNewResult(root, startedAt, 300000, '_login');
      if (!result) {
        return {
          ok: false,
          message: '任务已触发，但 300 秒内没有产生新的登录结果。',
          data: { task: LOGIN_TASK },
        };
      }
      return {
        ok: Boolean(result.ok),
        message: result.message || (result.ok ? '登录完成' : '登录失败'),
        data: {
          run_dir: result.run_dir,
          screenshots: result.screenshots ?? [],
        },
      };
    },
    presentCall: () => present('JX3 登录'),
  });

  ctx.tools.register({
    name: 'jx3_huaelou_status',
    description:
      'Read the latest JX3 花萼楼 sign-in result and whether the elevated scheduled task is installed. Read-only; no clicks.',
    parameters: NO_PARAMS,
    output: OUTPUT,
    async execute() {
      const installed = await taskInstalled(SIGNIN_TASK);
      const latest = await latestResult(root, '_huaelou');
      return {
        ok: true,
        message: !installed
          ? `计划任务 ${SIGNIN_TASK} 未安装，请先在管理员终端运行 tools/setup_tasks.ps1`
          : latest
            ? `最近一次签到：${latest.message}`
            : '计划任务已安装，但还没有签到记录',
        data: {
          task: SIGNIN_TASK,
          installed,
          latest,
        },
      };
    },
    presentCall: () => present('JX3 签到状态'),
  });

  ctx.tools.register({
    name: 'jx3_huaelou_probe',
    description:
      'Verify the game window through the elevated task without clicking: captures one screenshot and reports whether the task runs with admin rights. Use before signing in if the game may not be running.',
    parameters: NO_PARAMS,
    output: OUTPUT,
    async execute() {
      const startedAt = Date.now();
      const trigger = await triggerTask(PROBE_TASK);
      if (trigger.code !== 0) {
        return {
          ok: false,
          message: `无法启动探测任务 ${PROBE_TASK}: ${trigger.stderr || trigger.error || trigger.code}`,
          data: { task: PROBE_TASK },
        };
      }
      const probe = await waitForProbe(root, startedAt, 30000);
      if (!probe) {
        return {
          ok: false,
          message: '30 秒内没有探测结果；请确认计划任务已安装并保持登录状态。',
          data: { task: PROBE_TASK },
        };
      }
      return {
        ok: Boolean(probe.ok),
        message: probe.ok
          ? `探测成功：admin=${probe.admin}，窗口 ${probe.window}`
          : `探测失败：${probe.error ?? 'unknown'}`,
        data: probe,
      };
    },
    presentCall: () => present('JX3 窗口探测'),
  });
}
