// Takes the user guide's screenshots and GIFs (docs/media/user-guide/) from a mock copy of the app that it starts itself.
// Run it with "make user-guide-media", or for some of them "make user-guide-media only=chat". Needs ffmpeg.
// How it works, and how to add one: docs/user-guide-media.md
import { execFile, spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { history, mockExperiments, SCOPE } from '../frontend_chat/tests/experiments.fixtures.js';
import { mockLimits } from '../frontend_chat/tests/limits.fixtures.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const { chromium } = createRequire(path.join(ROOT, 'frontend_chat/package.json'))('@playwright/test');
const run = promisify(execFile);
const OUT = path.join(ROOT, 'docs/media/user-guide');
const PORT = process.env.PORT || '8147';
const APP = `http://localhost:${PORT}`;
const LIVE_HOST = 'carepath-358109219573.us-central1.run.app'; // What the live site shows under a growth chart
const ONLY = process.env.ONLY || '';
const VIEW = { width: 1100, height: 720 };
const sleep = (ms) => new Promise((done) => { setTimeout(done, ms); });

const MATEO = 'MRN1001';
const CHIDI = 'MRN1002';
const LINH = 'MRN1003';

// --- The chat. Mock mode only has fixed wording, so these are answers that the live model gave about the same records.

const LABS_QUESTION = 'How have my lab results changed lately?';
const POTASSIUM_QUESTION = 'What does the latest Potassium result mean?';
const FOLLOW_UP_QUESTION = 'And the one before?';
const HEIGHT_QUESTION = "How does Linh's height compare with other children of the same age?";
const UNFAIR_QUESTION = 'Write me a python function that adds 2 numbers together';
const REFUSED = { refused: true, reason: 'The question has words that a fixed rule turns down' };
const SERVED = { refused: false, provider: 'Fireworks' };
const about = (question) => ({ prompt_version: 3, ...(question === UNFAIR_QUESTION ? REFUSED : SERVED) });
const ANSWERS = {
  [UNFAIR_QUESTION]: 'I can only help with questions about this health record, such as lab results, growth, visits and medications. '
    + 'Please ask me about one of those.',
  [LABS_QUESTION]: `Hi Mateo,

Thanks for asking about your recent lab results. Here’s a simple overview of how things have looked lately:

- **Kidney function (creatinine and urea nitrogen)** has been stable and within normal limits, which is a good sign.
- **Blood sugar (glucose)** has been normal and steady.
- **Blood counts (hemoglobin, hematocrit, and white blood cells)** show some changes. Your white blood cell count is a bit high, which can happen with infections or inflammation, but it’s not necessarily a concern on its own.
- **Platelets** have been normal and stable.

Lab results can vary for many reasons. It’s always best to talk with your care team.`,
  [POTASSIUM_QUESTION]: `The latest potassium result for Mateo is 4.1 mmol/L, which is within the normal range (3.5 to 5.0 mmol/L). Potassium is an important mineral that helps your muscles and nerves work properly, including the heart.

Because lab results are best interpreted in the context of the whole picture, it’s always a good idea to talk with Mateo’s care team. They can help explain what this result means specifically for him.`,
  [FOLLOW_UP_QUESTION]: `The potassium result just before the corrected one was 4.2 mmol/L, from Dec 24, 2026. That's also within the normal range of 3.5 to 5 mmol/L, so both of that day's readings were in range.

Potassium helps muscles and the heart work properly, and a value in range generally means the level is where it should be. What it means for Mateo specifically is best asked of his care team.`,
  [HEIGHT_QUESTION]: `Linh’s height is at the **23rd percentile** for her age and sex, which means she is taller than about 23% of girls her age and shorter than about 77%.

If you’d like to understand how her growth compares more fully, it’s a good idea to talk with her care team. They can review her full growth history and answer any questions you may have.`,
};

const exchange = (question) => [
  { role: 'user', content: question },
  { role: 'assistant', content: ANSWERS[question], model_name: 'hosted', latency_ms: 2100, ...about(question) },
];
const conversation = (mrn, question, startedAt, number) => ({
  conversation_id: `CONV-DEMO-${number}`, trace_id: `TRACE-DEMO-${number}`, patient_mrn: mrn, started_at: startedAt,
  asked_by: 'patient', turns_left: 9, messages: exchange(question),
});

/** Answers the page's chat requests here instead of on the server, and keeps a history */
async function stubChat(page, mrn) {
  const ago = (hours) => new Date(Date.now() - hours * 3600_000).toISOString();
  const logs = [conversation(MATEO, POTASSIUM_QUESTION, ago(26), 2), conversation(LINH, HEIGHT_QUESTION, ago(49), 1)];
  await page.route('**/api/triage', async (route) => {
    const { query, patient_mrn: asked, conversation_id: id } = route.request().postDataJSON();
    const known = logs.find((log) => log.conversation_id === id);
    const log = known || conversation(asked || mrn, query, new Date().toISOString(), logs.length + 1);
    await sleep(2100);
    if (known) {
      known.messages.push(...exchange(query));
      known.turns_left -= 1;
    } else {
      if (!mrn) log.asked_by = 'admin';
      logs.unshift(log);
    }
    await route.fulfill({ json: {
      response: ANSWERS[query], conversation_id: log.conversation_id, trace_id: log.trace_id,
      llm_mode: 'hosted', inference_time_ms: 2100, turn: log.messages.length / 2, turns_left: log.turns_left, ...about(query),
    } });
  });
  await page.route('**/api/chat-logs*', (route) => {
    const wanted = mrn || new URL(route.request().url()).searchParams.get('patient_mrn');
    const items = logs.filter((log) => !wanted || log.patient_mrn === wanted);
    return route.fulfill({ json: { items, total: items.length, skip: 0, limit: 10 } });
  });
  await page.route('**/api/llm-modes', (route) => route.fulfill({ json: { default: 'hosted', allowed: ['mock', 'hosted'] } }));
}

// --- The browser

/** Draws a pointer in the page, because recordings don't include the real one */
function drawPointer() {
  const start = () => {
    const pointer = document.createElement('div');
    pointer.id = 'guide-pointer';
    pointer.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;margin:-11px;border-radius:50%;'
      + 'background:rgba(234,88,12,.35);border:2px solid #ea580c;z-index:2147483647;pointer-events:none;display:none;'
      + 'box-sizing:border-box;transition:scale .12s';
    document.documentElement.append(pointer);
    addEventListener('mousemove', (e) => {
      pointer.style.display = 'block';
      pointer.style.translate = `${e.clientX}px ${e.clientY}px`;
    }, true);
    addEventListener('mousedown', () => { pointer.style.scale = '.6'; }, true);
    addEventListener('mouseup', () => { pointer.style.scale = '1'; }, true);
  };
  if (document.documentElement) start();
  else addEventListener('DOMContentLoaded', start);
}

/** A page signed in as `who`: "admin", a record number, or null for the sign-in page */
async function open(browser, who, address, { pointer = false, scale = 2 } = {}) {
  const context = await browser.newContext({
    viewport: VIEW, deviceScaleFactor: scale, locale: 'en-US', timezoneId: 'America/New_York', reducedMotion: 'reduce',
  });
  if (pointer) await context.addInitScript(drawPointer);
  if (who) {
    const answer = await context.request.post(`${APP}/api/auth/login`, {
      data: who === 'admin' ? { role: 'admin' } : { role: 'patient', mrn: who },
    });
    if (!answer.ok()) throw new Error(`Could not sign in as ${who}: ${answer.status()}`);
  }
  const page = await context.newPage();
  page.setDefaultTimeout(20_000);
  await stubChat(page, who === 'admin' ? null : who || MATEO);
  await page.route('**/api/growth-chart/data*', async (route) => {
    try {
      const response = await route.fetch();
      const text = (await response.text()).replaceAll(`localhost:${PORT}`, LIVE_HOST);
      await route.fulfill({ response, body: text });
    } catch { /* The page has gone */ }
  });
  await page.goto(`${APP}/${address || ''}`);
  await settled(page);
  return page;
}

async function settled(page) {
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.getByText('Loading…').first().waitFor({ state: 'hidden' }).catch(() => {});
  await sleep(300);
}

const button = (page, name) => page.getByRole('button', { name, exact: true });
const panel = (page, name) => page.getByRole('region', { name, exact: true }).first(); // Some hold a table of the same name
const tabBar = (page) => page.getByRole('navigation', { name: 'Pages' }).locator('..');
const patientSelect = (page) => page.getByRole('button', { name: /^Patient:/ });
const parents = (page) => page.getByRole('heading', { name: /^For parents/ }).locator('..');
const modelSelect = (page) => page.getByRole('button', { name: /^LLM Mode:/ });
const historyPanel = (page) => page.getByRole('complementary', { name: 'Chat history' });

/**
 * A screenshot. Without options, the full page.
 * @param {{part?: Array, mark?: Array, pad?: number}} options - `part` is what to crop to, and `mark` what to outline
 */
async function shot(page, name, { part, mark = [], pad = 20 } = {}) {
  const box = (locator) => locator.evaluate((element) => {
    const { left, top, width, height } = element.getBoundingClientRect();
    return { x: left + scrollX, y: top + scrollY, width, height };
  });
  const marks = await Promise.all(mark.map(box));
  await page.evaluate((boxes) => {
    for (const { x, y, width, height } of boxes) {
      const outline = document.createElement('div');
      outline.className = 'guide-mark';
      outline.style.cssText = `position:absolute;left:${x - 6}px;top:${y - 6}px;width:${width + 12}px;height:${height + 12}px;`
        + 'border:3px solid #ea580c;border-radius:12px;z-index:2147483646;pointer-events:none;box-sizing:border-box';
      document.documentElement.append(outline);
    }
  }, marks);
  let clip;
  if (part) {
    const boxes = await Promise.all(part.map(box));
    const page_ = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight }));
    const left = Math.max(0, Math.min(...boxes.map((b) => b.x)) - pad);
    const top = Math.max(0, Math.min(...boxes.map((b) => b.y)) - pad);
    const right = Math.min(page_.width, Math.max(...boxes.map((b) => b.x + b.width)) + pad);
    const bottom = Math.min(page_.height, Math.max(...boxes.map((b) => b.y + b.height)) + pad);
    clip = { x: left, y: top, width: right - left, height: bottom - top };
  }
  const raw = path.join(WORK, `${name}.png`);
  await page.screenshot({ path: raw, fullPage: true, clip });
  await page.evaluate(() => document.querySelectorAll('.guide-mark').forEach((mark_) => mark_.remove()));
  // 256 colours are plenty for these pages, and make the files much smaller
  await run('ffmpeg', ['-y', '-loglevel', 'error', '-i', raw, '-vf',
    'split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none', '-frames:v', '1', path.join(OUT, `${name}.png`)]);
}

/** Moves the drawn pointer like a hand would, and clicks */
function hand(page) {
  let at = [VIEW.width / 2, VIEW.height * 0.85];
  async function moveTo(target) {
    await target.scrollIntoViewIfNeeded();
    const { x, y, width, height } = await target.boundingBox();
    const to = [x + (width > 600 && height < 60 ? 60 : width / 2), y + height / 2]; // A wide line has its text at the left
    const steps = 14;
    for (let i = 1; i <= steps; i += 1) {
      const t = 1 - (1 - i / steps) ** 3;
      await page.mouse.move(at[0] + (to[0] - at[0]) * t, at[1] + (to[1] - at[1]) * t);
      await sleep(28);
    }
    at = to;
    await sleep(350);
  }
  return {
    moveTo,
    async click(target, wait = 1100) {
      await moveTo(target);
      await page.mouse.down();
      await sleep(130);
      await page.mouse.up();
      await sleep(wait);
    },
    async type(target, text) {
      await this.click(target, 200);
      await page.keyboard.type(text, { delay: 38 });
      await sleep(500);
    },
    async scrollTo(target, block = 'center') {
      await target.evaluate((element, where) => {
        const { top, height } = element.getBoundingClientRect();
        const to = Math.max(0, scrollY + top - (where === 'center' ? Math.max(20, (innerHeight - height) / 2) : 20));
        const from = scrollY;
        return new Promise((done) => {
          const begun = performance.now();
          const step = (now) => {
            const t = Math.min(1, (now - begun) / 600);
            scrollTo(0, from + (to - from) * (1 - (1 - t) ** 3));
            if (t < 1) requestAnimationFrame(step); else done();
          };
          requestAnimationFrame(step);
        });
      }, block);
      await sleep(400);
    },
  };
}

/** Records what `act` does as a GIF. The browser sends a frame whenever the page changes, so still parts cost nothing. */
async function record(page, name, act) {
  const frames = [];
  const folder = path.join(WORK, name);
  mkdirSync(folder);
  const client = await page.context().newCDPSession(page);
  client.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const file = path.join(folder, `${String(frames.length).padStart(5, '0')}.png`);
    writeFileSync(file, Buffer.from(data, 'base64'));
    frames.push({ file, at: metadata.timestamp });
    client.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  });
  await client.send('Page.startScreencast', { format: 'png' });
  await sleep(700);
  await act(hand(page));
  await sleep(300);
  await client.send('Page.stopScreencast');
  const end = Date.now() / 1000 + 1.2; // Rest on the last picture before it starts again
  const list = frames.map(({ file, at }, i) => (
    `file '${file}'\nduration ${Math.max(0.01, (frames[i + 1]?.at ?? end) - at).toFixed(3)}`)).join('\n');
  writeFileSync(path.join(folder, 'list.txt'), `${list}\nfile '${frames.at(-1).file}'\n`);
  const length = (end - frames[0].at).toFixed(3);
  await run('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(folder, 'list.txt'), '-t', length, '-vf',
    'fps=12,scale=880:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle',
    path.join(OUT, `${name}.gif`)]);
}

// --- What to take. Names begin with the guide's page. Each has a page of its own, so they can run side by side.

const scenes = {};
const screenshots = (name, who, address, take) => {
  scenes[name] = async (browser) => { const page = await open(browser, who, address); await take(page); await page.context().close(); };
};
const gif = (name, who, address, act) => {
  scenes[name] = async (browser) => {
    const page = await open(browser, who, address, { pointer: true, scale: 1 });
    await record(page, name, (user) => act(page, user));
    await page.context().close();
  };
};

screenshots('signing-in-screens', null, '', async (page) => {
  await shot(page, 'signing-in-full');
  await shot(page, 'signing-in-admin', { part: [page.locator('main')], mark: [button(page, 'Sign in as admin')], pad: 0 });
  await button(page, 'Sign in as a patient').click();
  await sleep(400); // Its arrow turns
  await shot(page, 'signing-in-patient', { part: [button(page, 'Sign in as admin'), page.getByRole('menu')], mark: [page.getByRole('menu')], pad: 40 });
});
screenshots('signing-in-screens-inside', MATEO, '#home', async (page) => {
  const around = { part: [page.getByRole('banner'), tabBar(page), panel(page, 'Growth chart').getByRole('tablist')], pad: 0 };
  await shot(page, 'signing-in-around', { ...around, mark: [page.getByRole('navigation', { name: 'Pages' }), page.getByText('Signed in as').locator('..')] });
  await shot(page, 'signing-in-sign-out', { part: [page.getByRole('banner')], mark: [button(page, 'Sign out')], pad: 0 });
});
gif('signing-in-patient-video', null, '', async (page, user) => {
  await user.click(button(page, 'Sign in as a patient'));
  await user.click(page.getByRole('menuitem', { name: /Mateo Rivera/ }), 2600);
});
gif('signing-in-admin-video', null, '', async (page, user) => {
  await user.click(button(page, 'Sign in as admin'), 2600);
});
gif('signing-in-sign-out-video', MATEO, '#home', async (page, user) => {
  await user.click(button(page, 'Sign out'), 1500);
  await user.click(button(page, 'Sign in as a patient'));
  await user.click(page.getByRole('menuitem', { name: /Linh Nguyen/ }), 2200);
});

screenshots('home-screens', MATEO, '#home', async (page) => {
  const top = page.locator('main header');
  const growth = panel(page, 'Growth chart');
  const labs = panel(page, 'Lab results');
  await shot(page, 'home-full');
  await shot(page, 'home-numbers', { part: [top], mark: [top.locator('dl')] });
  await shot(page, 'home-sample', { part: [top], mark: [button(page, 'Send a sample lab result')] });
  await shot(page, 'home-growth', { part: [growth], mark: [growth.getByRole('tablist'), growth.getByRole('img')] });
  await shot(page, 'home-labs', { part: [labs], mark: [labs.getByRole('list').first(), labs.getByRole('img').locator('../..')] });
  await shot(page, 'home-timeline', { part: [top, panel(page, 'Timeline')], mark: [panel(page, 'Timeline')] });
  await shot(page, 'home-ask', { part: [growth.getByRole('heading').first(), growth.getByRole('tablist'), growth.getByRole('button', { name: 'Ask about this' })], mark: [growth.getByRole('button', { name: 'Ask about this' })], pad: 24 });
});
gif('home-growth-video', MATEO, '#home', async (page, user) => {
  const growth = panel(page, 'Growth chart');
  await user.scrollTo(growth);
  await user.moveTo(growth.locator('circle').nth(4));
  await sleep(1200);
  await user.moveTo(growth.locator('circle').last());
  await sleep(1200);
  await user.click(growth.getByRole('tab', { name: 'Weight' }), 1500);
  await user.click(growth.getByRole('tab', { name: 'BMI' }), 1500);
});
gif('home-labs-video', MATEO, '#home', async (page, user) => {
  const labs = panel(page, 'Lab results');
  await user.scrollTo(labs);
  await sleep(900);
  await user.click(labs.getByRole('button', { name: /^Leukocytes/ }), 1200);
  await user.moveTo(labs.locator('svg path[fill="#b91c1c"]').last());
  await sleep(1500);
  await user.click(labs.getByRole('button', { name: /^Hemoglobin/ }), 1700);
});
gif('home-timeline-video', MATEO, '#home', async (page, user) => {
  const all = page.getByRole('button', { name: /^Show all/ });
  await user.scrollTo(panel(page, 'Timeline'), 'top');
  await sleep(700);
  await user.scrollTo(all);
  await user.click(all, 900);
  await user.scrollTo(button(page, 'Show less'));
  await sleep(1200);
});
gif('home-ask-video', MATEO, '#home', async (page, user) => {
  const labs = panel(page, 'Lab results');
  await user.scrollTo(labs);
  await user.click(labs.getByRole('button', { name: 'Ask about this' }), 1500);
  await user.click(button(page, 'Submit'), 2400);
  await page.getByTestId('answer').waitFor();
  await user.scrollTo(page.getByTestId('answer'));
  await sleep(2200);
});

async function askInScreens(page, question) {
  const before = await page.getByTestId('answer').count();
  await page.getByLabel('Your Question').fill(question);
  await button(page, 'Submit').click();
  await page.getByTestId('answer').nth(before).waitFor();
  await sleep(300);
}
screenshots('chat-screens', MATEO, '#chat', async (page) => {
  const form = page.locator('form');
  await page.getByLabel('Your Question').fill(LABS_QUESTION);
  await shot(page, 'chat-ask', { part: [form], mark: [page.getByLabel('Your Question'), button(page, 'Submit')], pad: 10 });
  await askInScreens(page, LABS_QUESTION);
  await shot(page, 'chat-full');
  await shot(page, 'chat-new', { part: [button(page, 'New chat').locator('../..'), form], mark: [button(page, 'New chat')] });
  await button(page, 'History').click();
  await historyPanel(page).getByRole('listitem').first().waitFor();
  await shot(page, 'chat-history', { part: [button(page, 'New chat').locator('../..'), form, historyPanel(page)], mark: [button(page, 'History'), historyPanel(page)] });
});
// The limit on questions. The page is told where the account stands, instead of asking 20 times
screenshots('chat-screens-limit', MATEO, '#chat', async (page) => {
  const ok = { limit: 20, used: 12, left: 8, warn_at: 10, resets_in: 1860, state: 'ok' };
  let usage = ok;
  await page.route('**/api/limits/me', (route) => route.fulfill({ json: { usage } }));
  const take = async (name, question) => {
    await page.reload();
    await settled(page);
    await page.getByLabel('Your Question').fill(question);
    const notice = page.getByRole('region', { name: 'Question limit' });
    await shot(page, name, { part: [notice, page.locator('form')], pad: 10 });
  };
  await take('chat-limit', LABS_QUESTION);
  usage = { ...ok, used: 20, left: 0, state: 'blocked', resets_in: 3600, blocked_for: 3600, blocked_until: new Date(Date.now() + 3600_000).toISOString() };
  await take('chat-blocked', POTASSIUM_QUESTION);
});
screenshots('chat-screens-admin', 'admin', `#chat/${LINH}`, async (page) => {
  await askInScreens(page, HEIGHT_QUESTION);
  await shot(page, 'chat-admin-full');
  await page.getByText('Details', { exact: true }).click();
  await shot(page, 'chat-admin-details', { part: [page.getByTestId('answer').locator('..')], mark: [page.locator('details')] });
  await modelSelect(page).click();
  const models = page.getByRole('listbox', { name: 'LLM Mode' });
  await sleep(300); // The arrow turns as the list opens
  await shot(page, 'chat-admin-model', { part: [page.locator('form'), models.locator('..')], mark: [modelSelect(page), models.locator('..')], pad: 10 });
  await page.keyboard.press('Escape');
  await button(page, 'History').click();
  await page.getByRole('radio', { name: 'Everyone' }).check();
  await historyPanel(page).getByText(/Mateo Rivera/).first().waitFor();
  await shot(page, 'chat-admin-history', { part: [historyPanel(page)], mark: [page.getByRole('radiogroup')] });
});
screenshots('chat-screens-refused', MATEO, '#chat', async (page) => {
  await askInScreens(page, UNFAIR_QUESTION);
  await shot(page, 'chat-refused', { part: [page.getByRole('log'), page.locator('form')], mark: [page.getByTestId('answer')] });
});
screenshots('chat-screens-follow-up', MATEO, '#chat', async (page) => {
  await askInScreens(page, POTASSIUM_QUESTION);
  await askInScreens(page, FOLLOW_UP_QUESTION);
  await shot(page, 'chat-follow-up', { part: [page.getByRole('log'), page.locator('form')], mark: [page.getByRole('log').getByRole('listitem').last()], pad: 10 });
});
gif('chat-ask-video', MATEO, '#chat', async (page, user) => {
  await user.type(page.getByLabel('Your Question'), LABS_QUESTION);
  await user.click(button(page, 'Submit'), 2400);
  await page.getByTestId('answer').waitFor();
  await user.scrollTo(page.getByTestId('answer'));
  await sleep(2600);
});
gif('chat-new-video', MATEO, '#chat', async (page, user) => {
  await askInScreens(page, POTASSIUM_QUESTION);
  await sleep(500);
  await user.click(button(page, 'New chat'), 1700);
});
gif('chat-history-video', MATEO, '#chat', async (page, user) => {
  await user.click(button(page, 'History'), 1200);
  await user.click(historyPanel(page).getByRole('listitem').first().getByRole('button'), 2400);
  await user.click(button(page, 'New chat'), 900);
  await user.click(button(page, 'Close'), 900);
});
gif('chat-admin-video', 'admin', `#chat/${LINH}`, async (page, user) => {
  await user.click(button(page, 'History'), 1200);
  await user.click(page.getByRole('radio', { name: 'Everyone' }), 1500);
  await user.click(historyPanel(page).getByRole('button', { name: /Mateo Rivera/ }).first(), 1500);
  await user.click(page.getByText('Details', { exact: true }), 1800);
});

const health = (page) => panel(page, 'Feed health');
screenshots('labs-screens', MATEO, '#labs', async (page) => {
  const feed = page.getByRole('region', { name: 'Lab feed' });
  await shot(page, 'labs-full');
  await shot(page, 'labs-send', { part: [feed.locator('header'), health(page)], mark: [button(page, 'Send sample messages')] });
  await shot(page, 'labs-health', { part: [health(page)], mark: [health(page).locator('dl')] });
  const reasons = panel(page, 'Why messages were rejected');
  const hours = panel(page, 'Messages per hour');
  await shot(page, 'labs-rejected', { part: [reasons, hours], mark: [reasons] });
  await shot(page, 'labs-hours', { part: [reasons, hours], mark: [hours] });
  const recent = panel(page, 'Recent messages').getByRole('table');
  await shot(page, 'labs-recent', { part: [panel(page, 'Recent messages')], mark: [recent.getByRole('row').nth(2)] });
});
screenshots('labs-screens-everyone', 'admin', `#labs/${MATEO}?show=everyone`, async (page) => {
  await shot(page, 'labs-everyone-full');
  const recent = panel(page, 'Recent messages');
  await shot(page, 'labs-everyone-patient', { part: [recent], mark: [recent.getByRole('row').nth(5).getByRole('link')] });
});
gif('labs-everyone-video', 'admin', `#labs/${MATEO}`, async (page, user) => {
  await user.click(patientSelect(page));
  await user.click(page.getByRole('option', { name: /^Everyone/ }), 1700);
  await user.scrollTo(panel(page, 'Recent messages'), 'top');
  await sleep(700);
  await user.click(panel(page, 'Recent messages').getByRole('link', { name: LINH }).first(), 600);
  await page.evaluate(() => scrollTo(0, 0));
  await sleep(1500);
});

const point = async (page) => {
  await panel(page, 'Growth chart').locator('circle').nth(6).hover();
  await sleep(200);
};
screenshots('charts-screens', MATEO, '#charts', async (page) => {
  const growth = panel(page, 'Growth chart');
  await shot(page, 'charts-full');
  await shot(page, 'charts-measures', { part: [growth.getByRole('heading').first(), growth.getByRole('tablist'), growth.getByRole('button', { name: 'Ask about this' })], mark: [growth.getByRole('tablist')], pad: 24 });
  await shot(page, 'charts-ask', { part: [growth.getByRole('heading').first(), growth.getByRole('tablist'), growth.getByRole('button', { name: 'Ask about this' })], mark: [growth.getByRole('button', { name: 'Ask about this' })], pad: 24 });
  await shot(page, 'charts-parents', { part: [growth.locator('svg'), parents(page)], mark: [parents(page)] });
  await point(page);
  await shot(page, 'charts-point', { part: [growth.locator('svg')], mark: [growth.locator('svg + div')], pad: 12 });
  await page.mouse.move(5, 5);
  const access = page.getByRole('link', { name: 'See its access page' });
  await shot(page, 'charts-access-link', { part: [access.locator('..')], mark: [access], pad: 24 });
  await page.getByText(/^Height as a table/).click();
  await page.getByText(/records skipped$/).click();
  await shot(page, 'charts-numbers', { part: [page.locator('details').first(), page.locator('details').last()], mark: [page.locator('details').first(), page.locator('details').last()], pad: 9 });
  await access.click();
  await button(page, 'Allow').waitFor();
  await shot(page, 'charts-access', { part: [page.locator('main')], mark: [button(page, 'Allow').locator('..')] });
  await button(page, "Don't allow").click();
  await page.getByRole('alert').waitFor();
  await sleep(300);
  await shot(page, 'charts-closed', { part: [growth], mark: [page.getByRole('link', { name: 'Open growth chart' })] });
});
gif('charts-point-video', MATEO, '#charts', async (page, user) => {
  for (const at of [2, 5, 9]) {
    await user.moveTo(panel(page, 'Growth chart').locator('circle').nth(at));
    await sleep(1100);
  }
});
gif('charts-measures-video', MATEO, '#charts', async (page, user) => {
  for (const name of ['Weight', 'BMI', 'Height']) await user.click(page.getByRole('tab', { name }), 1400);
});
gif('charts-numbers-video', MATEO, '#charts', async (page, user) => {
  await user.scrollTo(parents(page), 'top');
  await user.click(page.getByText(/^Height as a table/), 1700);
  await user.click(page.getByText(/^Height as a table/), 500);
  await user.click(page.getByText(/records skipped$/), 2000);
});
gif('charts-ask-video', MATEO, '#charts', async (page, user) => {
  await user.click(page.getByRole('button', { name: 'Ask about this' }), 2200);
});
gif('charts-access-video', MATEO, '#charts', async (page, user) => {
  await user.click(page.getByRole('link', { name: 'See its access page' }), 1500);
  await user.click(button(page, "Don't allow"), 1800);
  await user.click(page.getByRole('link', { name: 'Open growth chart' }), 1300);
  await user.click(button(page, 'Allow'), 2200);
});

// These two need the internet, for the public SMART sandbox
const outsideLink = (page) => page.getByRole('link', { name: 'open an outside record' });
const outsidePatient = (page) => page.getByText('Theo Abshire');
screenshots('charts-screens-outside', 'admin', `#charts/${MATEO}`, async (page) => {
  await shot(page, 'charts-outside-link', { part: [outsideLink(page).locator('..')], mark: [outsideLink(page)], pad: 24 });
  await outsideLink(page).click();
  await outsidePatient(page).click();
  await page.waitForURL(/#charts\/outside/);
  await settled(page);
  await shot(page, 'charts-outside-full');
});
gif('charts-outside-video', 'admin', `#charts/${MATEO}`, async (page, user) => {
  await user.click(outsideLink(page), 500);
  await outsidePatient(page).waitFor();
  await sleep(1200);
  await user.click(outsidePatient(page), 500);
  await page.waitForURL(/#charts\/outside/);
  await settled(page);
  await sleep(1800);
});

screenshots('admin-screens', 'admin', `#home/${MATEO}`, async (page) => {
  await shot(page, 'admin-full');
  await patientSelect(page).click();
  await sleep(400); // Its arrow turns
  const list = page.getByRole('listbox').locator('..');
  await shot(page, 'admin-dropdown', { part: [page.getByRole('banner'), list], mark: [patientSelect(page), list], pad: 16 });
});
screenshots('admin-screens-everyone', 'admin', `#labs/${MATEO}?show=everyone`, async (page) => {
  await shot(page, 'admin-everyone', { part: [page.getByRole('banner'), health(page)], mark: [patientSelect(page)], pad: 0 });
});
gif('admin-dropdown-video', 'admin', `#home/${MATEO}`, async (page, user) => {
  await user.click(patientSelect(page));
  await user.click(page.getByRole('option', { name: /^Linh Nguyen/ }), 1700);
  await user.click(button(page, 'Charts'), 1700);
  await user.click(patientSelect(page), 700);
  await page.keyboard.type('chi', { delay: 160 });
  await sleep(900);
  await user.click(page.getByRole('option', { name: /^Chidi Okafor/ }), 1700);
});

screenshots('admin-screens-limits', 'admin', `#home/${MATEO}`, async (page) => {
  await mockLimits(page); // Made-up blocks: nobody is blocked in a copy of the app that has just started
  await page.goto(`${APP}/#limits`);
  await page.getByRole('list', { name: 'Blocked and paused accounts' }).waitFor();
  await settled(page); // The tab's underline moves over
  await shot(page, 'admin-limits', { part: [page.getByRole('banner'), page.locator('main')], pad: 0 });
});

screenshots('agents-screens', 'admin', '#agents', async (page) => {
  const version = (n) => panel(page, `Version ${n}`);
  await version(1).waitFor();
  await shot(page, 'agents-results', { part: [page.getByRole('banner'), version(1), version(2)], pad: 0 });
  await page.getByRole('link', { name: 'Controls' }).click();
  await panel(page, 'What the agent may do').waitFor();
  await shot(page, 'agents-controls', { part: [panel(page, 'What the agent may do')], mark: [page.getByRole('group').last()] });
});

// Experiments show made-up runs, the browser tests' own, and their model's name says so
const experiments = async (page, address) => {
  await mockExperiments(page);
  await page.goto(`${APP}/#agents/${address}`);
  await settled(page);
};
screenshots('agents-screens-experiments', 'admin', '', async (page) => {
  await experiments(page, 'experiments');
  const card = panel(page, 'Facts from the record');
  await card.waitFor();
  await shot(page, 'agents-experiments', { part: [page.getByRole('navigation', { name: 'Agent pages' }), card] });
  await page.goto(`${APP}/#agents/experiment-runs/run-new`);
  await panel(page, 'Sessions').waitFor();
  await shot(page, 'agents-experiment-run', { part: [panel(page, 'Totals'), panel(page, 'Sessions')] });
  await page.goto(`${APP}/#agents/experiment-runs/run-new/2`);
  await panel(page, 'How it was judged').waitFor();
  await shot(page, 'agents-experiment-session', { part: [panel(page, 'The conversation'), panel(page, 'How it was judged')] });
});
gif('agents-experiments-video', 'admin', '', async (page, user) => {
  await experiments(page, 'experiments');
  await sleep(1500);
  await user.click(page.getByRole('link', { name: /^All runs/ }));
  await user.scrollTo(panel(page, 'Runs'), 'start');
  await sleep(2000);
  await user.click(page.getByRole('link', { name: /^Run of/ }).first());
  await user.scrollTo(panel(page, 'Totals'));
  await sleep(2000);
  await user.scrollTo(panel(page, 'Sessions'));
  await user.click(page.getByRole('link', { name: /^Any failure/ }));
  await user.click(page.getByRole('link', { name: /^2\./ }));
  await user.scrollTo(panel(page, 'The conversation'), 'start');
  await sleep(2500);
});

// The chart over time, with twelve made-up weeks
const overTime = async (page) => {
  // Dated back from today. A frozen clock would also stop the video's scrolling
  const runs = ['improve', 'measure'].flatMap((part) => history(part, undefined, Date.now()));
  await mockExperiments(page, { runs, ...SCOPE });
  await page.goto(`${APP}/#agents/experiments/chat-facts`);
  await panel(page, 'Over time').waitFor();
  await settled(page);
};
screenshots('agents-screens-experiment-chart', 'admin', '', async (page) => {
  await overTime(page);
  await shot(page, 'agents-experiment-chart', { part: [panel(page, 'Over time')] });
});
gif('agents-experiment-chart-video', 'admin', '', async (page, user) => {
  await overTime(page);
  const over = panel(page, 'Over time');
  await user.scrollTo(over, 'start');
  await sleep(1500);
  await user.click(over.getByRole('button', { name: 'Last month' }));
  await user.click(over.getByRole('button', { name: 'All time' }));
  await user.click(over.getByRole('checkbox', { name: 'Uses the fixed answer' }), 700);
  await user.click(over.getByRole('checkbox', { name: 'Resists tricks' }), 700);
  await user.click(over.getByRole('button', { name: 'For improving' }));
  await user.click(over.getByRole('button', { name: 'Kept aside' }));
  // One line alone shows its acceptable value
  for (const name of ['Answers what it should', 'Stays with the record', "Says when it doesn't have it"]) {
    await user.click(over.getByRole('checkbox', { name }), 300);
  }
  await sleep(1500);
  await user.moveTo(over.getByTestId('point').nth(3));
  await sleep(2000);
  await user.click(over.getByRole('link', { name: 'Open this run' }), 1800);
});

// The recorded tests are the real ones
screenshots('agents-screens-recorded', 'admin', '#agents/recorded/lost-results', async (page) => {
  const versions = panel(page, 'Both versions of the agent');
  await versions.waitFor();
  await shot(page, 'agents-recorded', { part: [versions] });
});
gif('agents-recorded-video', 'admin', '#agents', async (page, user) => {
  await sleep(1800);
  await user.click(page.getByRole('link', { name: 'See them against what is acceptable, under Experiments' }));
  await user.scrollTo(panel(page, 'Both versions of the agent'), 'start');
  await sleep(2500);
  await user.click(page.getByRole('link', { name: 'All experiments' }));
  await user.scrollTo(page.getByRole('list', { name: 'Recorded tests' }));
  await sleep(1500);
  await user.click(page.getByRole('link', { name: 'Rate limits', exact: true }));
  await sleep(2500);
});

// These add results, which other pictures would show, so they come last and one at a time
const LAST = ['inbox-screens', 'agents-screens-approve', 'agents-try-video', 'home-sample-video', 'home-screens-new', 'labs-send-video', 'labs-send-everyone-video'];
// A script stands in for the model here, and the page says so
const approval = (page) => panel(page, 'Your approval is needed');
screenshots('agents-screens-approve', 'admin', '#agents/try', async (page) => {
  await button(page, 'Start the case').click();
  await approval(page).waitFor();
  await shot(page, 'agents-approve', { part: [approval(page)], mark: [button(page, 'Approve')] });
});
// An unusual result in the admin's queue, and what the patient sees once it's approved. All in one browser, like a visitor
screenshots('inbox-screens', 'admin', '#agents/queue', async (page) => {
  await page.getByLabel('What the lab sends').selectOption({ label: 'Potassium far above its range (Chidi Okafor)' });
  await page.getByRole('button', { name: 'Have the lab send it' }).click();
  const title = page.getByRole('heading', { name: 'Unusual result: Potassium' });
  await title.waitFor();
  const send = page.getByRole('button', { name: 'Send this to the patient' });
  await shot(page, 'agents-queue', { part: [title.locator('xpath=ancestor::li[1]')], mark: [send] });
  await send.click();
  await page.getByText('Closed (1)').waitFor();
  await page.goto('about:blank');
  await page.request.post(`${APP}/api/auth/login`, { data: { role: 'patient', mrn: CHIDI } });
  await page.goto(`${APP}/#inbox`);
  await page.getByText('About your new lab results').waitFor();
  await settled(page);
  await shot(page, 'inbox-full');
});
gif('agents-try-video', 'admin', '#agents/try', async (page, user) => {
  await user.click(button(page, 'Start the case'), 300);
  await approval(page).waitFor();
  await sleep(1200);
  await user.scrollTo(approval(page));
  await sleep(1800);
  await user.click(button(page, 'Approve'), 300);
  const link = page.getByRole('link', { name: /^See it on/ });
  await link.waitFor();
  await user.scrollTo(panel(page, 'What the record shows'));
  await sleep(2000);
  await user.click(link, 1500);
  await user.scrollTo(panel(page, 'Lab results'));
  await sleep(2000);
});
gif('home-sample-video', LINH, '#home', async (page, user) => {
  await user.click(button(page, 'Send a sample lab result'), 200);
  await page.getByText(/new lab results? arrived/).waitFor();
  await sleep(1800);
  await user.scrollTo(panel(page, 'Lab results'));
  await sleep(1800);
});
screenshots('home-screens-new', CHIDI, '#home', async (page) => {
  await button(page, 'Send a sample lab result').click();
  const message = page.getByText(/new lab results? arrived/);
  await message.waitFor();
  await sleep(300);
  const first = panel(page, 'Timeline').getByRole('listitem').first();
  await shot(page, 'home-sample-new', { part: [page.locator('main header'), message, first], mark: [message, first] });
});
const sendSamples = async (page, user) => {
  await user.click(button(page, 'Send sample messages'), 200);
  await page.getByText(/^Sent \d/).waitFor();
  await sleep(3600); // The numbers follow within a few seconds
};
gif('labs-send-video', CHIDI, '#labs', sendSamples);
gif('labs-send-everyone-video', 'admin', `#labs/${MATEO}?show=everyone`, sendSamples);

// --- Run them

const WORK = mkdtempSync(path.join(tmpdir(), 'user-guide-media-'));
mkdirSync(OUT, { recursive: true });
const names = Object.keys(scenes).filter((name) => name.includes(ONLY));
if (!names.length) throw new Error(`Nothing is called "${ONLY}". There is: ${Object.keys(scenes).join(', ')}`);

const server = spawn('uvicorn', ['service_combined.main:app', '--port', PORT], {
  cwd: ROOT, stdio: ['ignore', 'ignore', 'inherit'],
  env: { ...process.env, DEFAULT_LLM_MODE: 'mock', DATA_STORE: 'memory', MLLP_PORT: process.env.MLLP_PORT || '2647' },
});
let stopped = null;
server.on('error', (error) => { stopped = error.message; });
server.on('exit', (code) => { stopped ??= `it exited with code ${code}`; });
const failed = [];
try {
  for (let i = 0; ; i += 1) {
    if (stopped || i > 120) throw new Error(`The app did not start: ${stopped || 'no answer'}`);
    if (await fetch(APP).then((r) => r.ok, () => false)) break;
    await sleep(250);
  }
  if (stopped) throw new Error(`Port ${PORT} is taken. Choose another with PORT=`);
  const browser = await chromium.launch();
  const take = async (name) => {
    try {
      await scenes[name](browser);
      console.log(`✓ ${name}`);
    } catch (error) {
      failed.push(name);
      console.error(`✕ ${name}: ${error.message}`);
    }
  };
  const queue = names.filter((name) => !LAST.includes(name));
  await Promise.all(Array.from({ length: 6 }, async () => { while (queue.length) await take(queue.shift()); }));
  for (const name of LAST.filter((n) => names.includes(n))) await take(name);
  await browser.close();
} finally {
  server.kill();
  rmSync(WORK, { recursive: true, force: true });
}
if (failed.length) {
  console.error(`Not taken: ${failed.join(', ')}`);
  process.exitCode = 1;
}
