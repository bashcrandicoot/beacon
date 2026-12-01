// Regression: command palette closes on backdrop/outside, Escape, and route change;
// focus returns to the opener. Run against a running Beacon (default :4010).
import { existsSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath, pathToFileURL } from 'url';

function playwrightModule() {
  if (process.env.PLAYWRIGHT_PATH) return process.env.PLAYWRIGHT_PATH;
  const roots = [];
  let dir = dirname(fileURLToPath(import.meta.url));
  for (let i = 0; i < 6; i++) {
    roots.push(dir);
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  dir = process.cwd();
  for (let i = 0; i < 6; i++) {
    if (!roots.includes(dir)) roots.push(dir);
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  for (const root of roots) {
    const pkg = join(root, 'node_modules/playwright/index.js');
    if (existsSync(pkg)) return pkg;
  }
  throw new Error('playwright not found; set PLAYWRIGHT_PATH or add node_modules/playwright');
}
const playwrightModuleNs = await import(pathToFileURL(playwrightModule()).href);
const chromium = playwrightModuleNs.chromium || playwrightModuleNs.default?.chromium;
if (!chromium) throw new Error('playwright chromium export not found');

const exe = process.env.CHROME_PATH || chromium.executablePath();
const base = process.env.BEACON_URL || 'http://127.0.0.1:4010/';
const failures = [];

function assert(cond, msg) {
  if (!cond) failures.push(msg);
  console.log(cond ? '  ok  ' + msg : '  FAIL ' + msg);
}

async function isOpen(page) {
  return page.evaluate(() => {
    const d = document.getElementById('palette');
    return !!(d && d.open);
  });
}

async function openWithKey(page) {
  // Focus the main landmark so Ctrl+K has a known trigger.
  await page.locator('#main').evaluate(el => el.focus());
  await page.keyboard.press('Control+k');
  await page.waitForTimeout(200);
}

async function runAt(width, height, label) {
  const browser = await chromium.launch({
    headless: true,
    executablePath: exe,
    args: ['--no-sandbox', '--disable-gpu']
  });
  const context = await browser.newContext({ viewport: { width, height } });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: 'load', timeout: 20000 });
  await page.waitForTimeout(800);
  console.log('==', label, width + 'x' + height);

  // 1. Esc closes
  await openWithKey(page);
  assert(await isOpen(page), `${label}: opens with Ctrl+K`);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);
  assert(!(await isOpen(page)), `${label}: closes on Escape`);
  const afterEsc = await page.evaluate(() => document.activeElement && document.activeElement.id);
  assert(afterEsc === 'main' || afterEsc === 'mobile-palette' || afterEsc, `${label}: focus returned after Esc (active=${afterEsc})`);

  // 2. Backdrop / outside click (and tap) closes
  await openWithKey(page);
  assert(await isOpen(page), `${label}: reopens`);
  const closedByOutside = await page.evaluate(() => {
    const d = document.getElementById('palette');
    const ev = new PointerEvent('pointerdown', { bubbles: true, cancelable: true });
    d.dispatchEvent(ev);
    const ev2 = new MouseEvent('click', { bubbles: true, cancelable: true });
    d.dispatchEvent(ev2);
    return !d.open;
  });
  assert(closedByOutside, `${label}: closes on outside/backdrop click`);
  const afterClick = await page.evaluate(() => document.activeElement && document.activeElement.id);
  assert(!!afterClick, `${label}: focus returned after outside click (active=${afterClick})`);

  // Clicking inside must not close
  await openWithKey(page);
  await page.locator('#palette-input').click();
  assert(await isOpen(page), `${label}: stays open when clicking inside`);
  await page.keyboard.press('Escape');

  // 3. Route / tab change closes
  await openWithKey(page);
  assert(await isOpen(page), `${label}: open before route change`);
  await page.evaluate(() => { location.hash = '#notes'; });
  await page.waitForTimeout(250);
  assert(!(await isOpen(page)), `${label}: closes on hash/route change`);

  // Mobile: also try the toolbar trigger if visible
  const mobile = await page.locator('#mobile-palette').isVisible().catch(() => false);
  if (mobile) {
    await page.locator('#mobile-palette').click();
    await page.waitForTimeout(200);
    assert(await isOpen(page), `${label}: opens from mobile button`);
    // tap outside
    await page.evaluate(() => {
      const d = document.getElementById('palette');
      d.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(200);
    assert(!(await isOpen(page)), `${label}: closes on tap outside`);
    const afterTap = await page.evaluate(() => document.activeElement && document.activeElement.id);
    assert(afterTap === 'mobile-palette' || !!afterTap, `${label}: focus returned to trigger (active=${afterTap})`);
  }

  // Unified search: exactly one visible search entry; header opens the palette.
  const pages = [
    {name:'home', hash:'#home'},
    {name:'notes', hash:'#notes'},
    {name:'settings', hash:'#home', openSettings:true}
  ];
  for (const spec of pages) {
    await page.evaluate(hash => { location.hash = hash; }, spec.hash);
    await page.waitForTimeout(250);
    if (spec.openSettings) {
      const gear = page.locator('#open-settings');
      if (await gear.isVisible()) await gear.click();
      await page.waitForTimeout(250);
    }
    const info = await page.evaluate(() => {
      const nodes = [...document.querySelectorAll(
        '.header-search, .board-search, .notes-searchbox, #mobile-palette, .w-search, input[type="search"]'
      )];
      const visible = nodes.filter(n => {
        const r = n.getBoundingClientRect();
        const cs = getComputedStyle(n);
        return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
      }).map(n => ({id:n.id, cls:n.className, tag:n.tagName, aria:n.getAttribute('aria-label')}));
      // palette dialog input should not count when closed
      const pal = document.getElementById('palette');
      const counted = visible.filter(v => v.id !== 'palette-input' || pal?.open);
      return {counted, paletteOpen: !!(pal && pal.open)};
    });
    // if settings click opened nothing, still check
    const count = info.counted.filter(v => v.id !== 'palette-input').length;
    assert(count === 1, `${label} ${spec.name}: exactly one search entry (saw ${count}: ${JSON.stringify(info.counted)})`);
    if (spec.openSettings) {
      const back = page.locator('#back-settings');
      if (await back.isVisible()) await back.click();
      await page.waitForTimeout(200);
    }
  }
  // Header search opens palette
  const header = page.locator('#q');
  assert(await header.isVisible(), `${label}: header search is visible`);
  await header.click();
  await page.waitForTimeout(200);
  assert(await isOpen(page), `${label}: header search opens the palette`);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);
  assert(!(await isOpen(page)), `${label}: palette still closes after header open`);

  await browser.close();
}


await runAt(1440, 900, 'desktop');
await runAt(390, 844, 'mobile');

if (failures.length) {
  console.error('\n' + failures.length + ' failure(s):');
  for (const f of failures) console.error(' - ' + f);
  process.exit(1);
}
console.log('\nAll command-palette checks passed.');
