// One Chrome per batch. Use private CDP pipes so there is no debugging port to expose.
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const { setTimeout: delay } = require('node:timers/promises');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const [chrome, ...pages] = process.argv.slice(2);
const width = 1080, height = 1440;
const killGraceMs = 3000;

// Only one request can be in flight. The virtual time event can precede its reply.
function connect(child) {
  const [, , , input, output] = child.stdio;
  let pending, failure, buffer = '', id = 0;

  function fail(error) {
    failure ??= error;
    pending?.reject(failure);
  }
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
    process.on(signal, () => fail(new Error('渲染中断 ' + signal)));
  }
  process.stdout.on('error', fail);
  child.on('error', fail);
  child.on('exit', (code, signal) => fail(new Error('Chrome 退出 ' + (signal || code))));
  input.on('error', fail);
  output.on('error', fail);
  output.on('end', () => fail(new Error('Chrome 调试管道关闭')));
  output.setEncoding('utf8');
  output.on('data', chunk => {
    const messages = (buffer + chunk).split('\0');
    buffer = messages.pop();
    for (const message of messages) {
      if (!pending) continue;
      let reply;
      try {
        reply = JSON.parse(message);
      } catch (error) {
        fail(error);
        return;
      }
      if (reply.id === id) {
        if (reply.error || !reply.result || reply.result.errorText) {
          fail(new Error(reply.error?.message || reply.result?.errorText || 'Chrome 响应无效'));
          return;
        }
        pending.result = reply.result;
      } else if (reply.sessionId === pending.sessionId && reply.method === pending.event) {
        pending.event = null;
      }
      if (pending.result && !pending.event) pending.resolve(pending.result);
    }
  });

  return async (method, params = {}, sessionId, event) => {
    if (failure) throw failure;
    const timer = setTimeout(() => fail(new Error(method + ' 超时')), 30000);
    try {
      return await new Promise((resolve, reject) => {
        pending = { resolve, reject, sessionId, event };
        input.write(JSON.stringify({ id: ++id, method, params, sessionId }) + '\0');
      });
    } finally {
      clearTimeout(timer);
      pending = null;
    }
  };
}

async function render(send, file) {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  const page = (method, params, event) => send(method, params, sessionId, event);
  await page('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  await page('Emulation.setVirtualTimePolicy', { policy: 'pause' });
  await page('Page.navigate', { url: pathToFileURL(file).href });
  await page('Emulation.setVirtualTimePolicy', {
    policy: 'pauseIfNetworkFetchesPending', budget: 3000,
  }, 'Emulation.virtualTimeBudgetExpired');
  // Waiting for load while virtual time is paused can deadlock.
  const { result } = await page('Runtime.evaluate', { expression: 'document.readyState' });
  if (result.value !== 'complete') throw new Error('页面未加载完成');
  const { data } = await page('Page.captureScreenshot', { format: 'png' });
  const { success } = await send('Target.closeTarget', { targetId });
  if (!success) throw new Error('Chrome 未关闭页面');

  const png = Buffer.from(data, 'base64');
  if (png.length < 45 || png.toString('hex', 0, 8) !== '89504e470d0a1a0a' ||
      png.subarray(-8).toString('hex') !== '49454e44ae426082' ||
      png.readUInt32BE(16) !== width || png.readUInt32BE(20) !== height) {
    throw new Error('Chrome 未返回 1080×1440 的 PNG');
  }
  const out = file.slice(0, -5) + '.png';
  const temp = fs.mkdtempSync(path.join(path.dirname(out), '.xhs-render-'));
  try {
    const staged = path.join(temp, 'page.png');
    fs.writeFileSync(staged, png);
    fs.renameSync(staged, out);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
  console.log('已生成 ' + out);
}

async function main() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'xhs-render-'));
  let current, status;
  try {
    const child = spawn(chrome, [
      '--headless=new', '--disable-gpu', '--hide-scrollbars',
      '--force-device-scale-factor=1', '--window-size=1080,1440',
      '--user-data-dir=' + profile, '--remote-debugging-pipe', 'about:blank',
    ], { detached: true, stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'] });
    const exited = new Promise(resolve => child.once('close', (code, signal) => resolve(signal || code)));
    // detached creates a private group. A descendant can hold the pipe after Chrome exits.
    function signalGroup(signal) {
      if (!child.pid) return false;
      try {
        return process.kill(-child.pid, signal);
      } catch (error) {
        if (error.code === 'ESRCH') return false;
        // A crashing child may already be exiting. Preserve the original render error.
        if (signal === 0) throw error;
        console.error('无法向 Chrome 进程组发送 ' + signal + '：' + error.message);
        child.kill(signal);
      }
    }
    const send = connect(child);
    try {
      for (current of pages) await render(send, current);
      await send('Browser.close');
    } catch (error) {
      signalGroup('SIGTERM');
      throw new Error('渲染失败：' + current + '，' + error.message);
    } finally {
      const timer = setTimeout(() => signalGroup('SIGKILL'), killGraceMs);
      try {
        status = await exited;
        // Helpers can close their pipes before their final profile writes.
        for (let i = 0; ; i++) {
          try {
            if (!signalGroup(0)) break;
          } catch (error) {
            // macOS can report EPERM briefly while the group is exiting.
            // Keep waiting within the same deadline, never assume it is gone.
            if (error.code !== 'EPERM' || i === 200) throw error;
          }
          if (i === 200) throw new Error('Chrome 子进程未退出');
          await delay(20);
        }
      } finally {
        clearTimeout(timer);
      }
    }
  } finally {
    fs.rmSync(profile, { recursive: true, force: true, maxRetries: 3 });
  }
  if (status !== 0) throw new Error('Chrome 异常退出 ' + status);
  console.log('完成，共 ' + pages.length + ' 张。');
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
