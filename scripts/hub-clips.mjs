// Records clips of the data hub being used, on whichever deployment APP_ADDRESS is. Needs ffmpeg and Playwright's Chromium (frontend_chat).
//   node scripts/hub-clips.mjs OUT_FOLDER [send fix upload pipeline airflow]
// AIRFLOW_ADDRESS and AIRFLOW_PASSWORD: only for the clip "airflow". GATE_PASSWORD: for a closed copy, such as staging. Made-up data only.
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readdirSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const { chromium } = createRequire(path.join(ROOT, 'frontend_chat/package.json'))('@playwright/test');
const APP = (process.env.APP_ADDRESS || 'http://localhost:8155').replace(/\/$/, '');
const AIRFLOW = (process.env.AIRFLOW_ADDRESS || 'http://localhost:8011').replace(/\/$/, '');
const [OUT, ...chosen] = process.argv.slice(2);
if (!OUT) throw new Error('Usage: node scripts/hub-clips.mjs OUT_FOLDER [names]');
const SIZE = { width: 1920, height: 1080 };
const ZOOM = 1.5; // So that the text can be read in a video
const SLOW = Number(process.env.WAIT_SECONDS || 40) * 1000; // More for a hub on Cloud Run, which may have to start first
// Not httpCredentials: with them, Chromium on a Mac never got the page (2026-12-27)
const GATE = process.env.GATE_PASSWORD
  && { authorization: `Basic ${Buffer.from(`carepath:${process.env.GATE_PASSWORD.trim()}`).toString('base64')}` };
const pause = (ms) => new Promise((done) => { setTimeout(done, ms); });

// A pointer that shows in the video, and a ring where it clicks
const pointer = (zoom) => {
  addEventListener('DOMContentLoaded', () => {
    document.documentElement.style.zoom = zoom;
    const dot = document.createElement('div');
    dot.style.cssText = 'position:fixed;z-index:99999;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:#2563eb66;'
      + 'border:2px solid #1d4ed8;pointer-events:none;left:-50px;top:-50px;transition:transform .15s';
    document.body.append(dot);
    addEventListener('mousemove', (e) => { dot.style.left = `${e.clientX / zoom}px`; dot.style.top = `${e.clientY / zoom}px`; }, true);
    addEventListener('mousedown', () => { dot.style.transform = 'scale(1.8)'; }, true);
    addEventListener('mouseup', () => { dot.style.transform = ''; }, true);
  });
};

async function press(page, target) {
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 25 });
  await pause(350);
  await target.click();
}

/** Scroll until a panel is near the top. Without one, to the top of the page */
async function glide(page, id) {
  await page.evaluate((name) => {
    const panel = name && document.querySelector(`#${name}, [aria-labelledby^="${name}"]`);
    scrollTo({ top: panel ? panel.getBoundingClientRect().top + scrollY - 30 : 0, behavior: 'smooth' });
  }, id);
  await pause(1100);
}

const kindBox = (page, name) => page.locator('div', { has: page.getByRole('button', { name: /Send a good file/ }) }).filter({ hasText: name }).last();
const row = (page, words) => page.getByRole('row').filter({ hasText: words }).first();

async function hub(page, where = 'hub') {
  await page.goto(APP);
  const signed = await page.evaluate((base) => fetch(`${base}/api/auth/login`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role: 'admin' }) }).then((r) => r.status), APP);
  if (signed !== 200) throw new Error(`Signing in gave ${signed}`);
  await page.goto(`${APP}/#${where}`);
  await page.reload();
  await page.getByRole('heading', { name: 'Data hub', exact: true }).waitFor({ timeout: SLOW });
}

async function send(page, kind, what) {
  await press(page, kindBox(page, kind).getByRole('button', { name: what }).first());
  await page.getByRole('status').filter({ hasText: /^Sent/ }).first().waitFor({ timeout: SLOW });
}

const settled = (page) => page.waitForFunction(() => {
  const rows = [...document.querySelectorAll('#hub-records tbody tr, [aria-labelledby="hub-records"] tbody tr, [aria-labelledby="hub-records-title"] tbody tr')];
  return rows.length > 0 && !rows.some((r) => /Received|Waiting|Being|Checked|Mapped/.test(r.querySelectorAll('td')[1]?.textContent ?? ''));
}, null, { timeout: SLOW });

const CLIPS = {
  async send(page) {
    await hub(page);
    await pause(1500);
    for (const kind of ['Eligibility', 'Lab results', 'Claims']) { await send(page, kind, /Send a good file/); await pause(700); }
    await glide(page, 'hub-way');
    await pause(14000);
    await glide(page, 'hub-records');
    await settled(page);
    await pause(3000);
    await glide(page, 'hub-send');
    await send(page, 'Claims', /same file again/);
    await glide(page, 'hub-records');
    await page.getByText('Duplicate').first().waitFor({ timeout: SLOW });
    await pause(3000);
  },
  async fix(page) {
    await hub(page);
    await send(page, 'Claims', /with mistakes/);
    await glide(page, 'hub-way');
    await row(page, 'Every claim has a known patient').waitFor({ timeout: SLOW });
    await glide(page, 'hub-records');
    await pause(2500);
    await press(page, row(page, 'Every claim has a known patient').getByRole('link').first());
    const text = page.getByRole('textbox', { name: /The record’s text/ });
    await text.waitFor();
    await glide(page, 'hub-text');
    await pause(3000);
    const raw = await text.inputValue();
    const wrong = raw.match(/REF\*EA\*([^\n~]+)/)[1];
    const at = raw.indexOf(`REF*EA*${wrong}`) + 'REF*EA*'.length;
    await text.evaluate((box, [from, to]) => { box.focus(); box.setSelectionRange(from, to); }, [at, at + wrong.length]);
    await pause(1500);
    await page.keyboard.type(wrong.replace(/O/g, '0'), { delay: 170 });
    await pause(1500);
    await press(page, page.getByRole('button', { name: 'Replay' }));
    await page.getByText(/^Try 2: loaded/).waitFor({ timeout: SLOW });
    await pause(2500);
    for (const id of ['hub-changes', 'hub-history', 'hub-fhir']) { await glide(page, id); await pause(3500); }
  },
  async upload(page) {
    await hub(page);
    const born = 'member_id,mrn,first_name,last_name,birth_date,sex,payer_id,payer_name,plan_name,group_number,coverage_start,coverage_end,status\n';
    const id = Date.now().toString().slice(-6);
    await page.locator('input[type=file]').setInputFiles({ name: 'my-members.csv', mimeType: 'text/csv', buffer: Buffer.from(
      `${born}M-${id}1,DEMO-${id},Robin,Example,1988-04-02,F,PAY-001,Demo Health Plan,Silver,G-10,2026-01-01,,active\n`
      + `M-${id}2,DEMO-${id}2,Alex,Sample,1988-13-40,M,PAY-001,Demo Health Plan,Silver,G-10,2026-01-01,,active\n`) });
    await pause(1500);
    await glide(page, 'hub-records');
    await settled(page);
    await glide(page, 'hub-records');
    await pause(4500);
  },
  async pipeline(page) {
    await hub(page);
    await send(page, 'Claims', /with mistakes/);
    await row(page, 'Every claim has a known patient').waitFor({ timeout: SLOW });
    await press(page, page.getByRole('link', { name: 'Pipeline', exact: true }).or(page.getByRole('button', { name: 'Pipeline', exact: true })).first());
    await page.getByText('intake.claims').first().waitFor({ timeout: SLOW });
    await pause(3000);
    await page.getByRole('combobox').first().selectOption({ label: 'intake.claims' }).catch(() => {});
    await pause(2500);
    for (const id of ['hub-runs', 'hub-checks']) { await glide(page, id); await pause(6000); }
  },
  async airflow(page) {
    await page.goto(AIRFLOW);
    await page.locator('input[name=username], input[type=text]').first().fill('admin');
    await page.locator('input[type=password]').first().fill(process.env.AIRFLOW_PASSWORD || 'local-only-not-a-secret');
    await page.keyboard.press('Enter');
    await page.waitForURL((url) => !url.pathname.includes('login'));
    await page.goto(`${AIRFLOW}/dags`);
    await page.getByText('data_checks').first().waitFor();
    await pause(4000);
    for (const dag of ['claims', 'data_checks']) {
      await page.goto(`${AIRFLOW}/dags/${dag}`);
      await page.getByText(dag === 'claims' ? 'map_to_fhir' : 'quarantine').first().waitFor();
      await pause(5000);
    }
  },
};

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch();
for (const name of chosen.length ? chosen : ['send', 'fix', 'upload', 'pipeline']) {
  const folder = mkdtempSync(path.join(tmpdir(), 'hub-clip-'));
  const context = await browser.newContext({ viewport: SIZE, recordVideo: { dir: folder, size: SIZE }, colorScheme: 'light',
    extraHTTPHeaders: GATE });
  const page = await context.newPage();
  await page.addInitScript(pointer, name === 'airflow' ? 1.25 : ZOOM);
  let problem;
  try { await CLIPS[name](page); } catch (error) { problem = error; await page.screenshot({ path: path.join(OUT, `${name}-failed.png`), fullPage: true }); }
  await context.close();
  const video = path.join(folder, readdirSync(folder)[0]);
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', video, '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', '30', path.join(OUT, `${name}.mp4`)]);
  rmSync(folder, { recursive: true });
  console.log(`${name}: ${problem ? `FAILED: ${problem.message.split('\n')[0]}` : 'recorded'}`);
}
await browser.close();
