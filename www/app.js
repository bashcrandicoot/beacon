(() => {
'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];

const t = (k, vars) => {
  const dict = window.BEACON_I18N?.strings || {};
  let str = dict[k] || k;
  if (vars){
    for (const [key, val] of Object.entries(vars)){
      str = str.replaceAll(`{${key}}`, () => val);
    }
  }
  return str;
};

const GLYPH = {
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  wx:'<path d="M7 18a4 4 0 1 1 1-7.9A5 5 0 0 1 17.6 11 3.5 3.5 0 1 1 17 18z"/>',
  cpu:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
  mem:'<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 11v2M11 11v2M15 11v2"/>',
  disk:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/>',
  search:'<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  notes:'<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1-2.5-2.5z"/><path d="M6 7h10M6 11h10M6 15h6"/>',
  status:'<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  bookmarks:'<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
  iframe:'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/>',
  rss:'<path d="M4 11a9 9 0 0 1 9 9M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/>',
};
const WX = c => c===0?t('wx_clear'):c<=2?t('wx_partly_cloudy'):c===3?t('wx_cloudy'):c<=48?t('wx_fog'):c<=57?t('wx_drizzle'):c<=67?t('wx_rain'):c<=77?t('wx_snow'):c<=82?t('wx_showers'):c<=86?t('wx_snow_showers'):t('wx_storms');
const LABEL = {up:t('up'), down:t('down'), unknown:t('unknown')};
const TITLES = {home:t('home'), library:t('library'), server:t('server'), notes:t('notes')};
const phone = matchMedia('(max-width: 899px), (max-height: 500px) and (pointer: coarse)');

function el(tag, cls, text){
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function svg(paths, box='0 0 24 24', cls=''){
  // Callers supply only the SVG literals defined in this file.
  const tpl = document.createElement('template');
  tpl.innerHTML = `<svg aria-hidden="true" class="${cls}" viewBox="${box}">${paths}</svg>`;
  return tpl.content.firstChild;
}
const setText = (e, txt) => { if (e && e.textContent !== txt) e.textContent = txt; };
const store = {
  get(k){ try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v){ try { localStorage.setItem(k, v); } catch {} },
};

let status = {}, checkedAt = 0, sys = null, wx, q = '';
let notesQ = '', selectedTag = '';
let brandVersion = 0;
let config, draft, snippets = [], draftSnippets = null, brandingOverrides = [];
let widgetRemoteData = {}, tileRemoteData = {}, pollTimer = 0;
let offline = false, cachedStartup = false;
let sections = [];
const validTab = id => Object.hasOwn(TITLES, id ?? '');
const hashTab = () => location.hash.slice(1);
const wanted = new URLSearchParams(location.search).get('tab') || store.get('tab');
const initialTab = validTab(wanted) ? wanted : 'home';
let tab = validTab(hashTab()) ? hashTab() : initialTab;
let pendingTab;

const live = () => !offline && Date.now()/1000 - checkedAt < 90;
const stateOf = id => !live() || !Object.hasOwn(status, id) ? 'unknown' : status[id].up ? 'up' : 'down';

function webUrl(raw, host = ''){
  if (typeof raw !== 'string') return '';
  const resolved = raw.replaceAll('${HOST}', host);
  if (!/^https?:\/\/(?:[a-z0-9.-]+|\[[0-9a-f:.]+\])(?::[0-9]{1,5})?(?:[/?#]|$)/i.test(resolved) || /[\s\\\x00-\x1f\x7f]/.test(resolved)) return '';
  try {
    const url = new URL(resolved);
    if (!url.username && !url.password && url.port !== '0' && ['http:', 'https:'].includes(url.protocol)) return url.href;
  } catch {}
  return '';
}

function resolveBrandUrl(raw){
  if (typeof raw !== 'string' || !raw) return '';
  if (/^brand:(?:icon|(?:wordmark|logo)-(?:light|dark)|wallpaper)$/.test(raw)){
    const name = raw.slice(6);
    const best = brandingOverrides.find(o => o.startsWith(name + '.')) || (name === 'icon' ? 'icon.svg' : '');
    return best ? '/brand/' + encodeURIComponent(best) + (brandVersion ? '?v=' + brandVersion : '') : '';
  }
  if (/^icons\/[A-Za-z0-9_. -]+\.(?:svg|png|jpe?g|webp|gif|avif|ico)$/i.test(raw)){
    return '/icons/' + encodeURIComponent(raw.slice(6));
  }
  const url = webUrl(raw, (draft || config)?.site?.host);
  return url.startsWith('https:') ? url : '';
}

// ==================== ACCESS & CONFIG ERRORS ====================
// The config schema uses this exact legacy value for the theme accent.
const DEFAULT_ACCENT = '#0A84FF', DEFAULT_BACKGROUND = 'icons/background.png';
const THEMES = [
  ['night-sky', t('theme_night_sky')], ['daylight', t('theme_daylight')], ['graphite', t('theme_graphite')],
  ['aurora', t('theme_aurora')], ['ember', t('theme_ember')], ['mono', t('theme_mono')]
];
const THEME_NAMES = Object.fromEntries(THEMES);
let canEdit = false;       // /api/me; stays false until the server says otherwise
let configError = null;    // null = not known yet, '' = fine
let previewAccent;         // Settings preview, undefined outside a colour edit
let previewTheme = '';     // theme picked in edit mode or Settings, not saved yet

// Saving while the file on disk is broken would overwrite the user's work.
const mayEditConfig = () => canEdit && !offline && configError === '';
const mayEdit = () => canEdit && !offline && (tab === 'notes' || configError === '');

function setOffline(value){
  if (offline === value) return;
  offline = value;
  const banner = $('#offline-banner');
  banner.hidden = !offline;
  setText(banner, t('offline_cached'));
  if (config) paintWidgets();
  refreshAccess();
  if (!$('#settings').hidden) settings();
}

function refreshAccess(){
  const editing = !!draft || !!draftSnippets;
  if ($('#edit')) $('#edit').hidden = editing || !config || !mayEdit();
  if ($('#empty-add')) $('#empty-add').hidden = !mayEditConfig();
  setText($('#empty-lede'), t(canEdit ? 'empty_lede' : 'empty_lede_viewer'));
}

function setConfigError(message){
  const changed = configError !== message, recovered = !!configError && !message;
  configError = message;
  if (!changed) return;
  const banner = $('#config-error');
  if (message){
    banner.replaceChildren(el('p', 'banner-text', t('server_error', {message})), el('p', 'banner-hint', t('config_error_hint')));
    if (sheet.open && sheet.dataset.welcome) sheet.close();
  } else banner.replaceChildren();
  banner.hidden = !message;
  refreshAccess();
  if (config) layout();
  if (document.body.classList.contains('settings-open')) settings();
  if (recovered) reloadConfig();
}

async function reloadConfig(){
  if (draft || draftSnippets || saving) return;
  saving = true;
  try {
    applyConfig(await api('/api/config'));
    if (!$('#settings').hidden) settings();
    fetchWidgetRemoteData();
    poll();
  } catch {} finally { saving = false; }
}

// ==================== THEMES & APPEARANCE ====================
let mediaSchemeQuery = matchMedia('(prefers-color-scheme: dark)');

function schemeFor(theme){
  const device = store.get('beacon-scheme') || 'auto';
  if (device === 'light' || device === 'dark') return device;
  if (theme?.mode === 'light' || theme?.mode === 'dark') return theme.mode;
  return mediaSchemeQuery.matches ? 'dark' : 'light';
}

const presetOf = theme => Object.hasOwn(THEME_NAMES, theme?.preset ?? '') ? theme.preset : 'night-sky';

function shownTheme(theme){
  const preset = presetOf(theme);
  const device = store.get('beacon-scheme') || 'auto';
  const explicit = device !== 'auto' || theme?.mode === 'light' || theme?.mode === 'dark';
  // On "auto", only the Night Sky / Daylight pair follows the device; other themes stay as picked.
  if (!explicit && preset !== 'night-sky' && preset !== 'daylight') return preset;
  if (schemeFor(theme) === 'light') return 'daylight';
  return preset === 'daylight' ? 'night-sky' : preset;
}

// Text explaining why a saved theme is not the one on screen, or ''.
function themeNote(theme){
  const preset = presetOf(theme), shown = shownTheme(theme);
  return preset === shown ? '' : t('theme_other_scheme',
    {name:THEME_NAMES[preset], scheme:t('scheme_' + schemeFor(theme)).toLowerCase(), shown:THEME_NAMES[shown]});
}

function luminance(hex){
  const [r, g, b] = [1, 3, 5].map(i => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
  });
  return .2126 * r + .7152 * g + .0722 * b;
}
function contrast(a, b){
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + .05) / (lo + .05);
}

function applyAccent(html, accent){
  const props = ['--accent', '--accent-soft', '--accent-strong', '--accent-ink', '--accent-text', '--focus'];
  for (const p of props) html.style.removeProperty(p);
  if (!accent || !/^#[0-9a-f]{6}$/i.test(accent) || accent === DEFAULT_ACCENT) return;
  const css = getComputedStyle(html);
  const worst = Math.min(...['--bg', '--surface', '--surface-2'].map(n => contrast(accent, css.getPropertyValue(n).trim())));
  html.style.setProperty('--accent', accent);
  html.style.setProperty('--accent-strong', accent);
  html.style.setProperty('--accent-soft', accent + '29');
  html.style.setProperty('--accent-ink', contrast(accent, '#000000') >= contrast(accent, '#FFFFFF') ? '#000000' : '#FFFFFF');
  // A custom colour may be unreadable as text or too faint as a focus ring on this theme.
  if (worst < 4.5) html.style.setProperty('--accent-text', 'var(--text)');
  if (worst < 3) html.style.setProperty('--focus', 'var(--text)');
}

function applyTheme(cfg){
  const theme = cfg?.theme || {};
  const shown = previewTheme || shownTheme(theme);
  const html = document.documentElement;
  html.dataset.theme = shown;
  html.dataset.scheme = shown === 'daylight' ? 'light' : 'dark';
  html.dataset.blur = theme.blur === false ? 'off' : 'on';
  applyAccent(html, previewAccent ?? cfg?.site?.accent);
  const accentInput = $('#settings input[name=site-accent]');
  if (accentInput) accentInput.value = getComputedStyle(html).getPropertyValue('--accent').trim();

  // Wallpaper. site.background is the older setting; its stock value means "the theme's own sky".
  const oldBackground = cfg?.site?.background;
  const legacyBg = shown === 'night-sky' && oldBackground !== DEFAULT_BACKGROUND ? oldBackground || '' : '';
  const bg = resolveBrandUrl(theme.wallpaper || legacyBg);
  const resolvedBg = bg ? 'url(' + JSON.stringify(bg) + ')' : '';
  html.classList.toggle('has-wallpaper', !!resolvedBg);
  if (resolvedBg) html.style.setProperty('--wallpaper', resolvedBg);
  else html.style.removeProperty('--wallpaper');

  const computedBg = getComputedStyle(html).getPropertyValue('--bg').trim();
  for (const m of $$('meta[name="theme-color"]')) m.content = computedBg;
  if (config) applyBrandingToHeader();
  paintSwatches();
}

mediaSchemeQuery.addEventListener('change', () => {
  if (config) applyTheme(draft || config);
});

function pickTheme(name){
  if (!draft) return;
  draft.theme = {mode:'auto', wallpaper:'', blur:true, ...draft.theme, preset:name};
  previewTheme = name;
  applyTheme(draft);
  announce(THEME_NAMES[name]);
}

function paintSwatches(){
  const current = draft ? presetOf(draft.theme) : '';
  for (const b of $$('#theme-picker .swatch')){
    if (b.dataset.swatch === current) b.setAttribute('aria-current', 'true');
    else b.removeAttribute('aria-current');
  }
}

function buildSwatches(){
  for (const [key, name] of THEMES){
    const b = button('', () => pickTheme(key), 'swatch');
    b.dataset.swatch = key;
    b.setAttribute('aria-label', name);
    b.title = name;
    const face = el('span', 'swatch-face');
    face.dataset.theme = key;
    b.append(face);
    $('#theme-picker').append(b);
  }
}

// ==================== HEADER ====================
const brokenLogos = new Set();

function headerLogoSrc(){
  const logo = config?.branding?.logo || {};
  const dark = document.documentElement.dataset.scheme === 'dark';
  const raw = dark ? logo.dark || logo.light : logo.light || logo.dark;
  if (raw) return resolveBrandUrl(raw);
  const has = name => brandingOverrides.some(o => o.startsWith(name + '.'));
  const order = dark ? ['wordmark-dark', 'wordmark-light'] : ['wordmark-light', 'wordmark-dark'];
  const name = order.find(has);
  return name ? resolveBrandUrl('brand:' + name) : '';
}

function applyBrandingToHeader(){
  const siteTitle = config?.site?.title || t('brand_name');
  const logo = config?.branding?.logo || {};
  const title = $('#page-title');
  let src = headerLogoSrc();
  if (brokenLogos.has(src)) src = '';
  const replaceTitle = logo.replaceTitle !== false;
  $('.logo-well').hidden = !!src && replaceTitle && store.get('beacon-hide-mark') === 'true';
  $('#topbar').classList.toggle('logo-center', !!src && replaceTitle && logo.align === 'center');
  if (src && replaceTitle){
    let img = title.querySelector('img.header-logo');
    if (!img){
      img = el('img', 'header-logo');
      img.decoding = 'async';
      title.replaceChildren(img);
    }
    img.onerror = () => {
      brokenLogos.add(src);
      applyBrandingToHeader();
    };
    title.setAttribute('aria-label', siteTitle);
    img.alt = '';
    img.style.height = (logo.height || 24) + 'px';
    if (img.getAttribute('src') !== src) img.src = src;
  } else if (title.textContent !== siteTitle || title.querySelector('img')){
    title.removeAttribute('aria-label');
    title.replaceChildren(siteTitle);
  }
  // The server lists overrides newest first.
  const activeIcon = brandingOverrides.find(name => ['icon.svg', 'icon-192.png', 'favicon.ico'].includes(name));
  const mark = '/brand/' + (activeIcon || 'icon.svg');
  const markImg = $('#brand-mark');
  const markSrc = mark + (brandVersion ? '?t=' + brandVersion : '');
  const fallback = '/icons/app-icon.svg';
  const visibleMark = brokenLogos.has(markSrc) ? fallback : markSrc;
  markImg.onerror = () => {
    if (markImg.getAttribute('src') === fallback) return;
    brokenLogos.add(markSrc);
    markImg.src = fallback;
  };
  if (markImg.getAttribute('src') !== visibleMark) markImg.src = visibleMark;
}

function localDateTime(date, format, timeZone, method){
  const locale = window.BEACON_I18N?.lang;
  try { return date[method](locale, {...format, timeZone}); }
  catch (error){
    if (!(error instanceof RangeError)) throw error;
    return date[method](locale, format);
  }
}

function paintHeader(){
  if (!config) return;
  const now = new Date(), timeZone = config.site.timezone || undefined;
  setText($('#header-time'), localDateTime(now, {hour:'numeric', minute:'2-digit'}, timeZone, 'toLocaleTimeString'));
  setText($('#today'), localDateTime(now, {weekday:'long', month:'short', day:'numeric'}, timeZone, 'toLocaleDateString'));
  const first = (config.widgets || []).find(w => w.type === 'weather');
  const data = wx || (first && Object.hasOwn(widgetRemoteData, first.id) && widgetRemoteData[first.id]);
  const ok = !!data && !data.error && data.temp != null;
  $('#header-weather').hidden = !ok;
  if (ok) setText($('#header-weather-text'), `${data.temp}° ${WX(data.code)}`);
}

// ==================== BOARD ====================
const STATE_ICON = {
  up:'<path d="M5 12.5l4.5 4.5L19 7.5"/>', down:'<path d="M6 6l12 12M18 6L6 18"/>',
  warn:'<path d="M12 5v9M12 18.5h.01"/>', unknown:'<path d="M6 12h12"/>'
};

// Dot + icon (Mono only, by CSS) + label: status is never colour alone.
function stateMark(state){
  const icon = el('span', 'st-icon');
  icon.append(svg(STATE_ICON[state]));
  return [el('span', 'dot ' + state), icon];
}

function buildItem(d, style){
  const href = webUrl(d.href, (draft || config).site.host);
  const node = el(draft || d.copy ? 'button' : href ? 'a' : 'div', 'tile tile-1x1');
  if (draft || d.copy) node.type = 'button';
  if (!draft && d.copy) node.dataset.copy = resolveCopy(d.copy);
  else if (!draft && href){ node.href = href; node.rel = 'noopener noreferrer'; }
  const ic = el('span', d.fill ? 'ic fill' : 'ic'), img = el('img');
  img.alt = '';
  img.loading = 'lazy';
  img.decoding = 'async';
  img.width = img.height = 24;
  img.draggable = false;
  img.onerror = () => {
    img.onerror = null;
    img.src = '/icons/app-icon.svg';
  };
  img.src = resolveBrandUrl(d.icon) || '/brand/icon.svg';
  ic.append(img);
  const meta = el('span', 'meta'), st = el('span', 'st unknown');
  const text = el('span', 'st-text', d.check ? LABEL.unknown : d.external ? t('web') : d.copy ? t('copy') : t('unchecked'));
  st.append(...stateMark('unknown'), text);
  const name = el('span', 'nm', d.name);
  name.title = d.name;
  meta.append(name);
  if (d.desc && style !== 'apps'){
    const description = el('span', 'ds', d.desc);
    description.title = d.desc;
    meta.append(description);
  }
  meta.append(st);
  const stats = el('div', 'tile-stats');
  stats.hidden = true;
  meta.append(stats);
  node.dataset.item = d.id || '';
  node.append(ic, meta);
  return {data:d, node, st, text, stats, state:'unknown'};
}

function build(cfg){
  $('#sections').replaceChildren();
  sections = [];
  for (const data of cfg.sections){
    const node = el('section', 'sec'); node.id = 's-' + data.id;
    const h = el('h2', 'section-label', data.name), count = el('small'); h.id = 'h-' + data.id; h.append(count);
    node.setAttribute('aria-labelledby', h.id);
    node.tabIndex = -1;
    const box = el('div', 'board');
    const items = data.items.map(d => buildItem(d, data.style));
    box.append(...items.map(i => draft ? editableTile(data, i) : i.node));
    if (draft) box.append(addTileCard(data));
    node.append(h, box);
    if (draft) decorateSection(data, node, h);
    $('#sections').append(node);
    sections.push({data, node, count, items});
  }
}

function renderNotes(){
  const listContainer = $('#snippets-list');
  const chipsContainer = $('#tag-chips');
  if (!listContainer || !chipsContainer) return;
  listContainer.replaceChildren();
  chipsContainer.replaceChildren();

  const currentSnippets = draftSnippets || snippets;
  const allTags = [...new Set(currentSnippets.map(s => s.tag).filter(Boolean))].sort();

  if (!draftSnippets && !allTags.includes(selectedTag)) selectedTag = '';
  chipsContainer.hidden = !!draftSnippets;
  const allChip = el('button', 'tag-chip' + (!selectedTag ? ' on' : ''), t('all'));
  allChip.type = 'button';
  allChip.setAttribute('aria-pressed', String(!selectedTag));
  allChip.onclick = () => { selectedTag = ''; renderNotes(); chipsContainer.firstChild.focus(); };
  chipsContainer.append(allChip);

  for (const [index, tag] of allTags.entries()){
    const chip = el('button', 'tag-chip' + (selectedTag === tag ? ' on' : ''), tag);
    chip.type = 'button';
    chip.setAttribute('aria-pressed', String(selectedTag === tag));
    chip.onclick = () => { selectedTag = tag === selectedTag ? '' : tag; renderNotes(); chipsContainer.children[index + 1].focus(); };
    chipsContainer.append(chip);
  }

  const words = notesQ.trim().toLowerCase().split(/\s+/).filter(Boolean);
  let shownCount = 0;

  for (const snip of currentSnippets){
    if (!draftSnippets && selectedTag && snip.tag !== selectedTag) continue;
    const hay = `${snip.title} ${snip.tag || ''} ${snip.body}`.toLowerCase();
    const hit = words.every(w => hay.includes(w));
    if (!hit && !draftSnippets) continue;

    shownCount++;
    const card = el('div', 'snippet-card' + (hit ? '' : ' hidden-match'));
    if (draftSnippets) card.dataset.snippetId = snip.id;

    const top = el('div', 'snippet-header');
    const title = el('h3', 'snippet-title', snip.title);
    title.title = snip.title;
    top.append(title);
    if (snip.tag){
      const pill = el('span', 'snippet-tag', snip.tag);
      top.append(pill);
    }
    card.append(top);

    if (snip.lang){
      const lang = el('span', 'snippet-lang', snip.lang);
      card.append(lang);
    }

    const pre = el('pre', 'snippet-pre');
    const code = el('code', 'snippet-code', snip.body);
    pre.append(code);
    card.append(pre);

    const footer = el('div', 'snippet-footer');
    const copyBtn = button(t('copy'), () => copy(snip.body), 'action snippet-copy');
    copyBtn.type = 'button';
    copyBtn.setAttribute('aria-label', t('copy_named', {name:snip.title}));
    footer.append(copyBtn);

    if (draftSnippets){
      const editBtn = button(t('edit'), () => snippetSheet(snip), 'action');
      editBtn.id = 'note-edit-' + snip.id;
      editBtn.setAttribute('aria-label', t('edit_named', {name:snip.title}));
      const rmBtn = removeButton(snip.title, () => {
        draftSnippets.splice(draftSnippets.indexOf(snip), 1);
        renderNotes();
        $('#add-snippet')?.focus();
      });
      const upBtn = button('↑', e => {
        const idx = draftSnippets.indexOf(snip);
        if (idx > 0) {
          draftSnippets.splice(idx, 1);
          draftSnippets.splice(idx - 1, 0, snip);
          renderNotes();
          document.getElementById(e.currentTarget.id)?.focus();
        }
      }, 'action');
      const downBtn = button('↓', e => {
        const idx = draftSnippets.indexOf(snip);
        if (idx < draftSnippets.length - 1) {
          draftSnippets.splice(idx, 1);
          draftSnippets.splice(idx + 1, 0, snip);
          renderNotes();
          document.getElementById(e.currentTarget.id)?.focus();
        }
      }, 'action');
      upBtn.id = 'note-up-' + snip.id;
      downBtn.id = 'note-down-' + snip.id;
      upBtn.setAttribute('aria-label', t('move_up', {name:snip.title}));
      downBtn.setAttribute('aria-label', t('move_down', {name:snip.title}));
      footer.append(editBtn, rmBtn, upBtn, downBtn);
    }

    card.append(footer);
    listContainer.append(card);
  }

  const emptyEl = $('#empty');
  if (emptyEl){
    emptyEl.hidden = shownCount > 0 || !!draft || !!draftSnippets;
    setText(emptyEl, words.length || selectedTag ? t('no_notes_matching') : t('no_notes'));
  }
}

function paintSubtitle(){
  let text = (TITLES[tab] || '').toLowerCase();
  if (document.body.classList.contains('settings-open')) text = t('settings').toLowerCase();
  else if (draft || draftSnippets) text = t('editing');
  else if (q.trim() && tab !== 'notes') text = t('search').toLowerCase();
  else if (tab === 'home' && !config.sections.some(s => s.items.length) && !config.widgets?.length) text = t('first_run');
  setText($('#page-subtitle'), text);
}

function paintNavigation(){
  const settingsOpen = document.body.classList.contains('settings-open');
  for (const b of $$('#nav button, #tabbar button')){
    const on = !settingsOpen && b.dataset.tab === tab;
    b.classList.toggle('on', on);
    if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  }
}

function layout(){
  const isNotes = tab === 'notes';
  const words = isNotes ? [] : q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const widgetCount = ((draft || config).widgets || []).length;
  $('#notes').hidden = !isNotes;
  $('#sections').hidden = isNotes;
  $('#widgets-section').hidden = isNotes || !widgetCount || (!draft && (!!words.length || tab !== 'home'));
  document.body.classList.toggle('notes-open', isNotes);
  paintNavigation();
  paintSubtitle();
  refreshAccess();
  const hasTiles = sections.some(s => s.items.length);
  $('#empty-state').hidden = isNotes || hasTiles || !!draft || tab !== 'home' || !!words.length || widgetCount > 0;
  if (isNotes){ renderNotes(); return; }

  // Desktop Home is the whole board; Library and Server (and every tab on phones) filter it.
  const all = !!draft || words.length || (tab === 'home' && !phone.matches);
  let shown = 0;
  for (const s of sections){
    let n = 0;
    for (const i of s.items){
      const hay = `${i.data.name} ${i.data.desc} ${s.data.name}`.toLowerCase();
      const hit = words.every(w => hay.includes(w));
      i.node.hidden = !draft && !hit;
      if (hit) n++;
    }
    s.node.hidden = !draft && (!n || (!all && s.data.tab !== tab));
    if (!s.node.hidden) shown += n;
  }
  const emptyEl = $('#empty');
  emptyEl.hidden = shown > 0 || !!draft || !$('#empty-state').hidden || (tab === 'home' && !words.length && widgetCount > 0);
  setText(emptyEl, words.length ? t('no_results', {q: q.trim()}) : t('no_tab_apps'));
}


function formatBytes(n){
  n = Number(n) || 0;
  const units = ['B', 'kB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1000 && i < units.length - 1){ n /= 1000; i++; }
  let num;
  if (i === 0) num = String(Math.round(n));
  else if (n >= 100) num = n.toFixed(0);
  else if (n >= 10) num = n.toFixed(1);
  else num = n.toFixed(2);
  return `${num} ${units[i]}`;
}

function formatDurationSec(sec){
  sec = Math.max(0, Number(sec) || 0);
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d) return `${d}d${h}h`;
  if (h) return `${h}h${m}m`;
  if (m) return `${m}m`;
  return '0';
}

function formatClock(sec){
  sec = Math.max(0, Number(sec) || 0);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  const two = n => String(n).padStart(2, '0');
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

function formatRate(v){
  if (v == null || v === '') return '0 B/s';
  if (typeof v === 'string' && /[a-zA-Z]/.test(v)) return v;
  const n = Number(v);
  if (!isFinite(n)) return String(v);
  return formatBytes(n) + '/s';
}

function statsEntries(kind, data){
  if (!data || data.error) return [];
  const rows = [];
  const add = (value, label) => { if (value != null && value !== '') rows.push({value, label}); };
  switch (kind){
    case 'jellyfin':
      add(data.movies, 'Movies'); add(data.series, 'Series'); add(data.episodes, 'Episodes'); add(data.songs, 'Songs');
      break;
    case 'navidrome':
      add(data.streams ? data.streams : 'No Active Streams', data.streams ? 'Streams' : '');
      break;
    case 'audiobookshelf':
      add(data.podcasts, 'Podcasts');
      add(formatDurationSec(data.podcastDuration), 'Duration');
      add(data.books, 'Books');
      add(formatDurationSec(data.bookDuration), 'Duration');
      break;
    case 'seerr':
      add(data.pending, 'Pending'); add(data.approved, 'Approved'); add(data.completed, 'Completed');
      break;
    case 'sonarr':
      add(data.wanted, 'Wanted'); add(data.queue, 'Queued'); add(data.series, 'Series');
      break;
    case 'radarr':
      add(data.wanted, 'Wanted'); add(data.missing, 'Missing'); add(data.queue, 'Queued'); add(data.movies, 'Movies');
      break;
    case 'lidarr':
      add(data.wanted, 'Wanted'); add(data.queue, 'Queued'); add(data.missing, 'Missing');
      break;
    case 'prowlarr':
      add(data.grabs, 'Grabs'); add(data.queries, 'Queries'); add(data.failGrabs, 'Fail Grabs'); add(data.failQueries, 'Fail Queries');
      break;
    case 'maintainerr':
      add(data.itemsHandled, 'Items Handled'); add(data.episodesHandled, 'Episodes Handled');
      add(data.moviesHandled, 'Movies Handled'); add(formatBytes(data.reclaimable), 'Reclaimable');
      break;
    case 'qbittorrent':
      add(data.leech, 'Leech'); add(formatRate(data.dl), 'Download'); add(data.seed, 'Seed'); add(formatRate(data.ul), 'Upload');
      break;
    case 'sabnzbd':
      add(formatRate(data.rate), 'Rate'); add(data.queue, 'Queue'); add(data.timeleft || '0:00:00', 'Time Left');
      break;
    case 'lifetime':
      add(formatBytes(data.sabAllTime), 'SABnzbd all-time'); add(formatBytes(data.sabToday), 'SABnzbd today');
      add(formatBytes(data.qbitAllTimeDl), 'qBit all-time DL'); add(formatBytes(data.qbitAllTimeUl), 'qBit all-time UL');
      break;
    case 'jellystat':
      add(data.songs, 'Songs'); add(data.movies, 'Movies'); add(data.episodes, 'Episodes'); add(data.other, 'Other');
      break;
    case 'portainer':
      add(data.running, 'Running'); add(data.stopped, 'Stopped'); add(data.total, 'Total');
      break;
    case 'uptimekuma':
      add(data.sitesUp, 'Sites Up'); add(data.sitesDown, 'Sites Down');
      if (data.uptime != null) add(`${data.uptime}%`, 'Uptime');
      break;
    case 'scrutiny':
      add(data.passed, 'Passed'); add(data.failed, 'Failed'); add(data.unknown, 'Unknown');
      break;
    default:
      for (const [k, v] of Object.entries(data)){
        if (k === 'error' || k === 'nowPlaying' || v == null || typeof v === 'object') continue;
        add(typeof v === 'number' && v > 10000 ? formatBytes(v) : v, k);
      }
  }
  return rows;
}

function paintTileStats(){
  for (const s of sections){
    for (const i of s.items){
      if (!i.stats) continue;
      const kind = i.data.stats;
      const data = kind ? tileRemoteData[i.data.id] : null;
      i.stats.replaceChildren();
      if (!kind){ i.stats.hidden = true; continue; }
      const rows = statsEntries(kind, data);
      const playing = data && data.nowPlaying;
      if (!rows.length && !playing){
        if (data && data.error && data.error !== 'unconfigured'){
          i.stats.append(el('span', 'tile-stat-error', 'Stats unavailable'));
          i.stats.hidden = false;
        } else {
          i.stats.hidden = true;
        }
        continue;
      }
      for (const row of rows){
        const cell = el('span', 'tile-stat');
        cell.append(el('b', '', String(row.value)));
        if (row.label) cell.append(el('span', '', row.label));
        i.stats.append(cell);
      }
      if (playing && playing.title){
        const line = el('div', 'tile-nowplaying', playing.title + (playing.duration ? `  ${formatClock(playing.position)} / ${formatClock(playing.duration)}` : ''));
        i.stats.append(line);
      }
      i.stats.hidden = false;
    }
  }
}

function paintStatus(){
  const tabs = {home:0, library:0, server:0, notes:0};
  let up = 0, down = 0, total = 0;
  for (const s of sections){
    let bad = 0;
    for (const i of s.items){
      if (!i.data.check) continue;
      const st = stateOf(i.data.id), r = status[i.data.id];
      total++;
      if (st === 'up') up++;
      if (st === 'down'){ down++; bad++; }
      if (i.state !== st){
        i.state = st;
        i.st.className = 'st ' + st;
        i.st.replaceChildren(...stateMark(st), i.text);
      }
      const detail = st === 'up' && r.ms != null ? ` · ${t('milliseconds', {n:r.ms})}` : st === 'down' && r.code ? ` · ${t('http_result', {code:r.code})}` : '';
      setText(i.text, LABEL[st] + detail);
    }
    if (s.data.tab in tabs) tabs[s.data.tab] += bad;
    setText(s.count, bad ? t('n_down', {n:bad}) : '');
  }
  for (const b of $$('#nav button, #tabbar button')){
    const n = tabs[b.dataset.tab], badge = b.querySelector('.badge');
    if (!badge) continue;
    badge.hidden = !n; setText(badge, String(n));
    const label = b.querySelector('span').textContent + (n ? ` ${t('n_down', {n})}` : '');
    if (b.getAttribute('aria-label') !== label) b.setAttribute('aria-label', label);
  }
  const known = up + down;
  const text = offline ? t('can_reach_server') : !total ? t('no_checks') : !known ? t('checking') : down ? t('some_down', {down, total}) : t('all_up', {count: up});
  for (const e of $$('.health-text')) setText(e, text);
  const dot = $('.health .dot');
  const dotClass = 'dot ' + (!known ? 'unknown' : down ? 'down' : 'up');
  if (dot.className !== dotClass) dot.className = dotClass;
}

// ==================== WIDGETS RENDERING ====================
let widgetPolling = false;
async function fetchWidgetRemoteData(){
  const current = config;
  if (widgetPolling) return;
  widgetPolling = true;
  try {
    const data = await api('/api/widgets');
    if (current === config){
      widgetRemoteData = data.widgets || {};
      tileRemoteData = data.tileStats || {};
    }
  } catch {}
  widgetPolling = false;
  if (current !== config) return fetchWidgetRemoteData();
  paintWidgets();
  paintTileStats();
}

function formatUptime(sec){
  if (sec == null || isNaN(sec)) return '';
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d > 0) return t('duration_days', {d, h});
  if (h > 0) return t('duration_hours', {h, m});
  return t('duration_minutes', {m});
}

function expandedWidgets(){
  try {
    const saved = JSON.parse(store.get('beacon-expanded'));
    if (Array.isArray(saved)) return new Set(saved);
  } catch {}
  // First visit: one wide widget starts open, the rest are 64px bars.
  const first = (config.widgets || []).find(w => w.size !== 's' && w.type !== 'search');
  return new Set(first ? [first.id] : []);
}

function metricBlock(m, withLabel){
  const box = el('div', 'metric');
  if (withLabel) box.append(el('p', 'widget-kicker', m.label));
  box.append(el('p', 'wv', m.value));
  const level = m.pct == null ? '' : m.pct >= 85 ? 'error' : m.pct >= 60 ? 'warn' : 'ok';
  const foot = el('p', 'ws');
  if (level === 'warn' || level === 'error'){
    const flag = el('span', 'level ' + level, t('level_' + level));
    flag.prepend(...stateMark(level === 'error' ? 'down' : 'warn').slice(1));
    foot.append(flag, m.meta ? ' · ' : '');
  }
  foot.append(m.meta || '');
  box.append(foot);
  if (level){
    const bar = el('div', 'bar ' + level), fill = el('span');
    fill.style.width = Math.max(0, Math.min(100, m.pct)) + '%';
    bar.append(fill); box.append(bar);
  }
  return box;
}

function systemMetrics(show){
  const list = [];
  if (show.includes('cpu') && sys.cpu != null)
    list.push({label:t('cpu'), value:`${sys.cpu}%`, pct:sys.cpu, meta:sys.load ? t('load_value', {v:sys.load}) : ''});
  if (show.includes('mem') && sys.mem != null)
    list.push({label:t('memory'), value:`${sys.mem}%`, pct:sys.mem,
      meta:sys.memGB ? t('mem_value', {used:(sys.memGB * sys.mem / 100).toFixed(1), total:sys.memGB}) : ''});
  if (show.includes('disks')) for (const d of sys.disks || [])
    list.push({label:d.label, value:`${d.used}%`, pct:d.used, meta:t('disk_free', {n:d.freeGB})});
  if (show.includes('load') && sys.load) list.push({label:t('load'), value:sys.load});
  if (show.includes('uptime') && sys.uptime) list.push({label:t('uptime'), value:formatUptime(sys.uptime)});
  return list;
}

const SPANS = {s:'1x1', m:'2x1', l:'2x2'};
const SERVER_WIDGETS = new Set(['weather', 'system', 'rss', 'drive', 'downloads']);

function widgetContent(w){
  const cfg = draft || config;
  const size = w.size || 'm';
  const DEFAULT_NAMES = {
    clock: t('clock'), weather: t('weather_widget'), search: t('search_widget'),
    notes: t('notes_widget'), status: t('status_widget'), system: t('system_widget'),
    bookmarks: t('bookmarks_widget'), iframe: t('iframe_widget'), rss: t('rss_widget'),
    drive: t('drive_widget'), downloads: t('downloads_widget')
  };
  let label = w.title || DEFAULT_NAMES[w.type] || w.type;
  let primary = '', compactPrimary = false;
  const body = el('div', 'wb');

  const opts = w.options || {};
  const timeZone = opts.timezone || cfg.site.timezone || undefined;
  const now = new Date();

  if (offline && SERVER_WIDGETS.has(w.type)){
    body.append(el('div', 'w-empty', t('offline')));
    primary = t('offline');
    compactPrimary = true;
  }
  else if (w.type === 'clock'){
    const timeFormat = {hour12:opts.hour12, hour:'numeric', minute:'2-digit', second:opts.seconds ? '2-digit' : undefined};
    const dateFormat = {weekday:'long', month:'long', day:'numeric'};
    primary = localDateTime(now, timeFormat, timeZone, 'toLocaleTimeString');
    const dateStr = localDateTime(now, dateFormat, timeZone, 'toLocaleDateString');
    body.append(el('p', 'wv', primary), el('p', 'ws', dateStr));
  }
  else if (w.type === 'weather'){
    const wxData = Object.hasOwn(widgetRemoteData, w.id) ? widgetRemoteData[w.id] : undefined;
    if ((opts.lat ?? cfg.site.weather?.lat) == null || (opts.lon ?? cfg.site.weather?.lon) == null){
      body.append(el('div', 'w-empty', t('no_weather_location')));
    } else if (wxData === undefined && wx !== null){
      body.append(el('div', 'w-loading', t('checking')));
    } else if (wxData?.error === 'blocked'){
      body.append(el('div', 'w-error', t('blocked')));
    } else if (!wxData || wxData.error){
      body.append(el('div', 'w-empty', t('weather_temporarily_unavailable')));
    } else {
      primary = t(wxData.units === 'fahrenheit' ? 'temperature_f' : 'temperature_c', {n:wxData.temp});
      const place = wxData.place ? ` · ${wxData.place}` : '';
      body.append(el('p', 'wv', primary), el('p', 'ws', `${WX(wxData.code)} · ${t('weather_range', {hi:wxData.hi, lo:wxData.lo})}${place}`));
    }
  }
  else if (w.type === 'search'){
    const btn = button('', ev => openCommandPalette(ev), 'search header-search w-search-unified');
    btn.setAttribute('aria-haspopup', 'dialog');
    btn.setAttribute('aria-controls', 'palette');
    btn.setAttribute('aria-label', w.title || t('search_unified'));
    btn.append(svg(GLYPH.search || '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>'), el('span', 'header-search-label', t('search_unified')));
    body.append(btn);
  }
  else if (w.type === 'notes'){
    const currentSnippets = snippets || [];
    let filtered = currentSnippets;
    if (opts.ids && Array.isArray(opts.ids)){
      filtered = opts.ids.map(id => currentSnippets.find(s => s.id === id)).filter(Boolean);
    } else if (opts.tag){
      filtered = currentSnippets.filter(s => s.tag === opts.tag);
    }
    const limit = opts.limit || 5;
    const list = filtered.slice(0, limit);

    if (!list.length){
      body.append(el('div', 'w-empty', t('no_notes')));
    } else {
      const ul = el('div', 'w-notes-list');
      for (const s of list){
        const row = el('div', 'w-note-row');
        const tEl = el('span', 'w-note-title', s.title);
        const codePre = el('pre', 'w-note-code', s.body.split('\n')[0]);
        const cp = button(t('copy'), () => copy(s.body), 'action');
        cp.setAttribute('aria-label', t('copy_named', {name:s.title}));
        row.append(tEl, codePre, cp);
        ul.append(row);
      }
      body.append(ul);
    }
  }
  else if (w.type === 'status'){
    const allowedSecs = opts.sections;
    const rows = [];
    let upCount = 0, downCount = 0;
    const times = [];
    for (const s of sections){
      if (allowedSecs && Array.isArray(allowedSecs) && !allowedSecs.includes(s.data.id)) continue;
      for (const i of s.items){
        if (!i.data.check) continue;
        const st = stateOf(i.data.id), r = status[i.data.id];
        if (st === 'up') upCount++;
        if (st === 'down') downCount++;
        if (st === 'up' && r?.ms != null) times.push(r.ms);
        rows.push([st, i.data.name, st === 'up' && r?.ms != null ? `${LABEL[st]} · ${t('milliseconds', {n:r.ms})}` : LABEL[st]]);
      }
    }
    primary = rows.length ? `${upCount} / ${rows.length}` : '–';
    const foot = !rows.length ? t('no_checks') : !upCount && !downCount ? t(offline ? 'all_checks_unknown' : 'checking')
      : downCount === 1 ? t('one_down') : downCount ? t('many_down', {n:downCount})
      : times.length && size !== 's' ? t('latency', {avg:Math.round(times.reduce((a, b) => a + b, 0) / times.length), max:Math.max(...times)})
      : t('all_up', {count:upCount});
    body.append(el('p', 'wv', primary), el('p', 'ws', foot));
    if (size === 'l'){
      const list = el('div', 'widget-rows');
      const order = {down:0, unknown:1, up:2};
      for (const [st, name, val] of rows.sort((a, b) => order[a[0]] - order[b[0]])){
        const row = el('div', 'row ' + st);
        row.append(...stateMark(st), el('span', 'name', name), el('span', 'val', val));
        list.append(row);
      }
      body.append(list);
    }
  }
  else if (w.type === 'system'){
    const show = opts.show || ['cpu', 'mem', 'disks'];
    const metrics = live() && sys ? systemMetrics(show) : [];
    if (!metrics.length){
      body.append(el('div', 'w-loading', t(live() && sys ? 'unavailable' : 'checking')));
    } else {
      primary = metrics[0].value;
      if (metrics.length === 1){
        if (!w.title) label = metrics[0].label;
        body.append(metricBlock(metrics[0], false));
      } else {
        primary = metrics.slice(0, 2).map(m => `${m.label} ${m.value}`).join(' · ');
        compactPrimary = true;
        const container = el('div', 'metrics');
        container.append(...metrics.map(m => metricBlock(m, true)));
        body.append(container);
      }
    }
  }
  else if (w.type === 'bookmarks'){
    const links = opts.links || [];
    const grid = el('div', 'w-bookmarks');
    for (const l of links){
      const href = webUrl(l.href, cfg.site.host);
      const a = el(href ? 'a' : 'span', 'w-bookmark-chip', l.name);
      if (href) a.href = href;
      if (href) a.rel = 'noopener noreferrer';
      const avatar = el('span', 'w-bm-avatar', l.name.charAt(0).toUpperCase());
      avatar.setAttribute('aria-hidden', 'true');
      a.prepend(avatar);
      grid.append(a);
    }
    body.append(grid);
  }
  else if (w.type === 'iframe'){
    const url = webUrl(opts.url, cfg.site.host);
    const height = opts.height || 320;
    const iframe = el('iframe', 'w-iframe');
    iframe.style.height = height + 'px';
    iframe.setAttribute('sandbox', 'allow-scripts');
    iframe.referrerPolicy = 'no-referrer';
    iframe.loading = 'lazy';
    const host = url ? new URL(url).hostname : '';
    iframe.title = w.title || (host ? t('embed_from', {host}) : t('iframe_widget'));
    const hostname = el('div', 'ws', host);
    if (url && !draft){
      iframe.src = url;
      body.append(iframe);
    }
    body.append(hostname);
  }
  else if (w.type === 'rss'){
    const rssData = Object.hasOwn(widgetRemoteData, w.id) ? widgetRemoteData[w.id] : undefined;
    if (rssData === undefined){
      body.append(el('div', 'w-loading', t('checking')));
    } else if (!rssData || rssData.error){
      body.append(el('div', 'w-error', rssData?.error === 'blocked' ? t('blocked_feed') : t('unavailable')));
    } else {
      const list = el('div', 'w-rss-list');
      for (const item of (rssData.items || [])){
        const href = webUrl(item.link);
        const row = el(href ? 'a' : 'div', 'w-rss-item');
        if (href){
          row.href = href;
          row.target = '_blank';
          row.rel = 'noopener noreferrer';
        }
        const tEl = el('span', 'w-rss-title', item.title);
        const date = new Date(item.date);
        const dateLabel = Number.isNaN(date.getTime()) ? item.date || '' : localDateTime(date,
          {month:'short', day:'numeric'}, timeZone, 'toLocaleDateString');
        const d = el('span', 'w-rss-date', dateLabel);
        row.append(tEl, d);
        list.append(row);
      }
      body.append(list);
    }
  }
  else if (w.type === 'drive'){
    const data = Object.hasOwn(widgetRemoteData, w.id) ? widgetRemoteData[w.id] : undefined;
    if (data === undefined){
      body.append(el('div', 'w-loading', t('checking')));
    } else if (!data || data.error){
      body.append(el('div', 'w-empty', t('drive_no_data')));
    } else {
      const list = el('div', 'w-drive-list');
      for (const disk of data.disks || []){
        const row = el('div', 'w-drive');
        const state = disk.asleep ? 'asleep' : (disk.state || 'unknown');
        const mark = {ok:'🟢', warn:'🟡', fail:'🔴', asleep:'⚪', unknown:'⚪'}[state] || '⚪';
        const title = el('div', 'w-drive-head');
        title.append(el('span', 'w-drive-mark', mark), el('span', 'w-drive-model', disk.model || disk.id));
        const bits = [];
        if (disk.asleep) bits.push(t('drive_asleep'));
        else if (disk.smart) bits.push(disk.smart);
        if (disk.temperature_c != null && !disk.asleep) bits.push(t('drive_temp', {n: disk.temperature_c}));
        if (disk.power_on_hours != null) bits.push(t('drive_hours', {n: disk.power_on_hours}));
        if (disk.reallocated_sectors != null) bits.push(t('drive_realloc', {n: disk.reallocated_sectors}));
        if (disk.pending_sectors != null) bits.push(t('drive_pending', {n: disk.pending_sectors}));
        row.append(title, el('div', 'ws', bits.join(' · ')));
        for (const m of disk.mounts || []){
          const bar = el('div', 'w-drive-mount');
          const pct = m.used_pct != null ? m.used_pct : 0;
          const fill = el('span', 'w-drive-fill');
          fill.style.width = Math.min(100, pct) + '%';
          const meter = el('span', 'w-drive-bar');
          meter.append(fill);
          bar.append(el('span', 'w-drive-path', m.path), meter, el('span', 'w-drive-pct', pct + '%'));
          row.append(bar);
        }
        list.append(row);
      }
      if (data.stale) list.prepend(el('div', 'ws', t('drive_stale')));
      if (!list.childElementCount) body.append(el('div', 'w-empty', t('drive_no_data')));
      else body.append(list);
    }
  }
  else if (w.type === 'downloads'){
    const data = Object.hasOwn(widgetRemoteData, w.id) ? widgetRemoteData[w.id] : undefined;
    if (data === undefined){
      body.append(el('div', 'w-loading', t('checking')));
    } else if (!data || data.error){
      body.append(el('div', 'w-empty', t('downloads_no_data')));
    } else {
      const list = el('div', 'w-downloads');
      const rows = [];
      const names = {sabnzbd: t('svc_sabnzbd'), qbittorrent: t('svc_qbittorrent'), sonarr: t('svc_sonarr'), radarr: t('svc_radarr'), lidarr: t('svc_lidarr')};
      const fmt = bps => {
        if (bps == null) return '';
        if (bps < 1024) return bps + ' B/s';
        if (bps < 1048576) return (bps/1024).toFixed(1) + ' KB/s';
        return (bps/1048576).toFixed(1) + ' MB/s';
      };
      for (const [key, s] of Object.entries(data)){
        if (!s || key === 'error') continue;
        if (s.error === 'unconfigured') continue;
        const label = names[key] || (key.charAt(0).toUpperCase() + key.slice(1));
        if (s.error){
          rows.push([label, t('unavailable')]);
          continue;
        }
        if (key === 'sabnzbd') rows.push([label, [s.speed && t('dl_speed', {n: s.speed}), t('dl_queue', {n: s.queue ?? 0}), s.timeleft && t('dl_timeleft', {n: s.timeleft})].filter(Boolean).join(' · ')]);
        else if (key === 'qbittorrent') rows.push([label, [t('dl_down', {n: fmt(s.dl)}), t('dl_up', {n: fmt(s.ul)}), t('dl_active', {n: s.active ?? 0})].join(' · ')]);
        else if (s.jobs != null && s.queue == null) rows.push([label, t('dl_jobs', {n: s.jobs ?? 0})]);
        else rows.push([label, [t('dl_queue', {n: s.queue ?? 0}), t('dl_wanted', {n: s.wanted ?? 0}), t('dl_missing', {n: s.missing ?? 0})].join(' · ')]);
      }
      if (!rows.length) body.append(el('div', 'w-empty', t('downloads_no_data')));
      else {
        for (const [name, line] of rows){
          const row = el('div', 'w-dl-row');
          row.append(el('span', 'w-dl-name', name), el('span', 'ws', line));
          list.append(row);
        }
        body.append(list);
      }
    }
  }
  return {body, label, primary, compactPrimary};
}

function renderWidgetCard(w){
  const size = w.size || 'm';
  const {body, label, primary, compactPrimary} = widgetContent(w);
  const node = el('div', `widget widget-${size} widget-type-${w.type} tile-${SPANS[size]}`);
  node.setAttribute('role', 'group');
  node.dataset.widgetId = w.id;
  const wrap = el('div', 'wb-wrap');
  wrap.id = 'wb-' + w.id;
  wrap.append(body);
  const heading = el('h3', 'wl widget-kicker', label);
  heading.title = label;
  heading.classList.toggle('sr-only', !!body.querySelector('.metrics'));
  if (w.type === 'notes' && !draft){
    heading.replaceChildren(button(`${label} →`, () => goTab('notes'), 'widget-notes-link'));
    if (size !== 's') wrap.append(button(`${t('notes')} →`, () => goTab('notes'), 'action notes-mobile-link'));
  }
  node.append(heading, wrap);
  node.setAttribute('aria-label', label);

  if (draft){
    const wrapper = el('div', `editable-widget tile-${SPANS[size]}`);
    wrapper.dataset.widget = w.id;
    body.inert = true;       // the card itself is the control while editing
    node.tabIndex = 0;
    node.setAttribute('role', 'button');
    node.setAttribute('aria-label', t('widget_edit_hint', {name:label, size:size.toUpperCase()}));
    node.onclick = () => { if (!dragged()) widgetSheet(w); };
    const remove = () => removeWithUndo(draft.widgets, w, label, '#add-widget');
    const focusCard = `[data-widget="${w.id}"] > .widget`;
    node.addEventListener('keydown', e => tileKeys(e, {
      wrapper, list:draft.widgets, entry:w, label, focus:focusCard, remove,
      open:() => widgetSheet(w), resize:step => resizeWidget(w, label, step, focusCard)
    }));

    const rmBtn = removeButton(label, remove);
    rmBtn.classList.add('widget-remove');
    const sizeBtn = button(size.toUpperCase(), () => resizeWidget(w, label, 1, `[data-widget="${w.id}"] .widget-size-btn`), 'widget-size-btn');
    sizeBtn.setAttribute('aria-label', t('size_label', {size:t('size_' + size)}));
    sizeBtn.title = sizeBtn.getAttribute('aria-label');
    const gripBtn = grip(label, draft.widgets, w, 'widget');
    gripBtn.classList.add('widget-grip');
    enableDrag(node, draft.widgets, w, 'widget', true);
    wrapper.append(node, rmBtn, sizeBtn, gripBtn);
    return wrapper;
  }

  if (size !== 's'){
    const setOpen = open => {
      node.classList.toggle('collapsed', !open);
      toggle.setAttribute('aria-expanded', String(open));
    };
    const toggle = button('', () => {
      const open = expandedWidgets();
      if (open.has(w.id)) open.delete(w.id); else open.add(w.id);
      store.set('beacon-expanded', JSON.stringify([...open]));
      setOpen(open.has(w.id));
    }, 'collapse-btn');
    toggle.setAttribute('aria-controls', wrap.id);
    toggle.append(el('span', 'widget-kicker', label), el('span', 'collapse-value' + (compactPrimary ? ' compact' : ''), primary), svg('<path d="M6 9l6 6 6-6"/>', '0 0 24 24', 'chevron'));
    node.classList.add('collapsible');
    node.prepend(toggle);
    setOpen(expandedWidgets().has(w.id));
  }
  return node;
}

function resizeWidget(w, label, step, focus){
  const sizes = ['s', 'm', 'l'];
  w.size = sizes[(sizes.indexOf(w.size || 'm') + step + sizes.length) % sizes.length];
  const card = renderWidgetCard(w);
  $(`[data-widget="${w.id}"]`)?.replaceWith(card);
  const view = widgetViews.get(w);
  if (view){
    view.node = card.querySelector('.widget');
    view.input = widgetInputs(w, Date.now(), live());
  }
  $(focus)?.focus();
  announce(t('resized_to', {name:label, size:t('size_' + w.size)}));
}

function doSearch(opts, query, host){
  if (!query.trim()) return;
  const qEnc = encodeURIComponent(query.trim());
  const engine = opts.engine || 'duckduckgo';
  const urls = {
    duckduckgo: `https://duckduckgo.com/?q=${qEnc}`,
    google: `https://www.google.com/search?q=${qEnc}`,
    bing: `https://www.bing.com/search?q=${qEnc}`,
    startpage: `https://www.startpage.com/do/search?q=${qEnc}`,
    kagi: `https://kagi.com/search?q=${qEnc}`,
    custom: (opts.url || '').replaceAll('{q}', qEnc)
  };
  const targetUrl = webUrl(Object.hasOwn(urls, engine) ? urls[engine] : urls.duckduckgo, host);
  if (targetUrl) window.open(targetUrl, '_blank', 'noopener,noreferrer');
}


const widgetViews = new Map();

function widgetInputs(w, now, isLive){
  if (offline && SERVER_WIDGETS.has(w.type)) return 'offline';
  switch (w.type){
    case 'clock': return w.options?.seconds ? Math.floor(now / 1000) : Math.floor(now / 60000);
    case 'weather':
    case 'rss': return widgetRemoteData[w.id];
    case 'notes': return snippets;
    case 'status': return isLive ? status : offline ? 'offline' : null;
    case 'system': return isLive && sys;
    case 'drive':
    case 'downloads': return widgetRemoteData[w.id];
  }
}

function renderWidgets(){
  const widgets = (draft || config).widgets || [];
  const now = Date.now(), isLive = live();
  widgetViews.clear();
  $('#widgets').replaceChildren(...widgets.map(w => {
    const node = renderWidgetCard(w);
    if (!draft || SERVER_WIDGETS.has(w.type)){
      widgetViews.set(w, {node:draft ? node.querySelector('.widget') : node, input:widgetInputs(w, now, isLive)});
    }
    return node;
  }));
}

function paintWidgets(){
  const now = Date.now(), isLive = live();
  for (const [w, view] of widgetViews){
    const input = widgetInputs(w, now, isLive);
    if (!view.node.isConnected || view.input === input) continue;
    const {node} = view;
    const current = node.querySelector('.wb');
    if (input !== 'offline' && current.contains(document.activeElement)) continue;
    if (draft && input !== 'offline' && view.input !== 'offline') continue;
    view.input = input;
    const {body, label, primary, compactPrimary} = widgetContent(w);
    if (w.type === 'clock'){
      setText(current.querySelector('.wv'), primary);
      setText(current.querySelector('.ws'), body.querySelector('.ws').textContent);
    } else if (!current.isEqualNode(body)){
      const scroll = current.firstElementChild?.scrollTop || 0;
      body.inert = !!draft;
      current.replaceWith(body);
      if (scroll && body.firstElementChild) body.firstElementChild.scrollTop = scroll;
    }
    if (!draft && node.getAttribute('aria-label') !== label) node.setAttribute('aria-label', label);
    const heading = node.querySelector('.wl');
    if (w.type !== 'notes') setText(heading, label);
    heading.classList.toggle('sr-only', !!body.querySelector('.metrics'));
    heading.title = label;
    setText(node.querySelector('.collapse-btn .widget-kicker'), label);
    const summary = node.querySelector('.collapse-value');
    setText(summary, primary);
    summary?.classList.toggle('compact', compactPrimary);
  }
  paintHeader();
}

let polling = false;
async function poll(){
  if (polling) return;
  polling = true; clearTimeout(pollTimer);
  const current = config;
  const ctl = new AbortController(), limit = setTimeout(() => ctl.abort(), 8000);
  let error = null;
  try {
    const r = await fetch('/api/status', {cache:'no-store', signal:ctl.signal});
    if (!r.ok) throw new Error(r.status);
    const d = await r.json();
    if (current === config){
      status = d.status || {}; sys = d.sys;
      wx = d.weather;
      checkedAt = d.checked ? d.checked + (Date.now()/1000 - d.now) : 0;
      error = String(d.configError || '');
      if (cachedStartup){
        if (!draft && !draftSnippets && !saving){
          try { await loadDashboard(); } catch {}
        }
      } else setOffline(false);
    }
  } catch {
    if (current === config) setOffline(true);
  }
  clearTimeout(limit); polling = false;
  paintStatus(); paintWidgets();
  if (!document.hidden) pollTimer = setTimeout(poll, offline || !checkedAt ? 4000 : 15000);
  if (error !== null){
    setConfigError(error);
    if (needsSetup && mayEditConfig() && !draft && !draftSnippets && !sheet.open){
      needsSetup = false;
      welcome();
    }
  }
}

// ==================== WIDGET EDITING & SHEETS ====================
const WIDGET_TYPES = [
  ['clock', t('clock'), t('clock_desc')],
  ['weather', t('weather_widget'), t('weather_desc')],
  ['search', t('search_widget'), t('search_desc')],
  ['notes', t('notes_widget'), t('notes_desc')],
  ['status', t('status_widget'), t('status_desc')],
  ['system', t('system_widget'), t('system_desc')],
  ['bookmarks', t('bookmarks_widget'), t('bookmarks_desc')],
  ['iframe', t('iframe_widget'), t('iframe_desc')],
  ['rss', t('rss_widget'), t('rss_desc')],
  ['drive', t('drive_widget'), t('drive_desc')],
  ['downloads', t('downloads_widget'), t('downloads_desc')]
];

function widgetPickerSheet(){
  openSheet(t('add_widget'));
  const picker = el('div', 'widget-picker');
  picker.id = 'widget-picker';
  for (const [type, name, desc] of WIDGET_TYPES){
    const card = el('button', 'widget-picker-card');
    card.type = 'button';
    card.dataset.type = type;
    const icon = el('span', 'wp-icon'); icon.append(svg(GLYPH[{weather:'wx', system:'cpu'}[type] || type] || GLYPH.clock));
    const titleEl = el('span', 'wp-name', name);
    const descEl = el('span', 'wp-desc', desc);
    card.append(icon, titleEl, descEl);
    card.onclick = () => {
      const base = type.replace(/[^a-z]/g, '');
      const used = new Set((draft.widgets || []).map(x => x.id));
      let id = base, n = 2;
      while (used.has(id)) id = `${base}-${n++}`;
      const defaults = {notes:{limit:5}, search:{engine:'duckduckgo'}, rss:{limit:6}, iframe:{height:320}};
      widgetSheet({id, type, title:'', size: type === 'iframe' ? 'l' : 'm', options:{...(defaults[type] || {})}}, true);
    };
    picker.append(card);
  }
  sheet.append(picker, button(t('cancel'), () => sheet.close(), 'btn btn-ghost widget-picker-cancel'));
  picker.querySelector('button')?.focus();
}

function widgetSheet(w, isNew = false){
  const typeName = WIDGET_TYPES.find(([type]) => type === w.type)?.[1] || w.type;
  const original = w.options || {};
  let initial;
  const group = sheetForm(t(isNew ? 'new_widget' : 'edit_widget', {type:typeName}), values => {
    w.title = values.title.trim();
    w.size = values.size;
    const opts = {};
    if (w.type === 'clock'){
      if (values.timezone.trim()) opts.timezone = values.timezone.trim();
      if (values.hour12) opts.hour12 = values.hour12 === '12';
      if (values.seconds === 'on') opts.seconds = true;
    } else if (w.type === 'weather'){
      if (values.place.trim()) opts.place = values.place.trim();
      if (values.lat !== '') opts.lat = Number(values.lat);
      if (values.lon !== '') opts.lon = Number(values.lon);
      if (values.units) opts.units = values.units;
    } else if (w.type === 'search'){
      opts.engine = values.engine;
      if (values.url.trim()) opts.url = values.url.trim();
    } else if (w.type === 'notes'){
      if (values.tag.trim()) opts.tag = values.tag.trim();
      if (values.ids.trim()) opts.ids = values.ids.split(',').map(s => s.trim()).filter(Boolean);
      if (values.limit) opts.limit = Number(values.limit);
    } else if (w.type === 'status'){
      const secs = [];
      for (const s of draft.sections){
        if (sheet.querySelector(`[name="sec-${s.id}"]`)?.checked) secs.push(s.id);
      }
      if (secs.length) opts.sections = secs;
    } else if (w.type === 'system'){
      const show = [];
      for (const k of ['cpu', 'mem', 'load', 'disks', 'uptime']){
        if (sheet.querySelector(`[name="sys-${k}"]`)?.checked) show.push(k);
      }
      opts.show = show;
    } else if (w.type === 'bookmarks'){
      const lines = values.links.split('\n');
      const links = [];
      for (const line of lines){
        const delimiter = line.includes(' | ') ? ' | ' : '|';
        const separator = delimiter === '|' ? line.indexOf(delimiter) : line.lastIndexOf(delimiter);
        if (separator < 0) continue;
        const name = line.slice(0, separator).trim(), href = line.slice(separator + delimiter.length).trim();
        if (name && href) links.push({name, href});
      }
      if (links.length) opts.links = links;
    } else if (w.type === 'iframe'){
      if (values.url.trim()) opts.url = values.url.trim();
      if (values.height) opts.height = Number(values.height);
    } else if (w.type === 'rss'){
      if (values.url.trim()) opts.url = values.url.trim();
      if (values.limit) opts.limit = Number(values.limit);
    } else if (w.type === 'drive'){
      if (values.source.trim()) opts.source = values.source.trim();
    } else if (w.type === 'downloads'){
      const show = [];
      for (const id of ['sabnzbd', 'qbittorrent', 'sonarr', 'radarr', 'lidarr']){
        if (sheet.querySelector(`[name="dl-${id}"]`)?.checked) show.push(id);
      }
      opts.show = show;
    }
    const updated = {...original};
    const changed = name => values[name] !== initial[name];
    const update = (key, names = [key]) => {
      if (!names.some(changed)) return;
      if (Object.hasOwn(opts, key)) updated[key] = opts[key];
      else delete updated[key];
    };
    if (w.type === 'status'){
      const shown = draft.sections.map(s => s.id);
      const selected = [...(original.sections || []).filter(id => !shown.includes(id)), ...(opts.sections || [])];
      if (selected.length) opts.sections = selected;
      update('sections', shown.map(id => 'sec-' + id));
    } else if (w.type === 'system'){
      update('show', ['cpu', 'mem', 'load', 'disks', 'uptime'].map(key => 'sys-' + key));
    } else if (w.type === 'drive'){
      update('source');
    } else if (w.type === 'downloads'){
      update('show', ['sabnzbd', 'qbittorrent', 'sonarr', 'radarr', 'lidarr'].map(id => 'dl-' + id));
    } else {
      for (const name of new Set([...Object.keys(initial), ...Object.keys(values)])){
        if (name !== 'title' && name !== 'size') update(name);
      }
    }
    w.options = updated;
    if (isNew){ draft.widgets = draft.widgets || []; draft.widgets.push(w); }
  }, t('done'), () => $(`[data-widget="${w.id}"] > .widget`));
  field(group, t('field_title'), 'title', w.title || '');
  field(group, t('field_size'), 'size', w.size || 'm', {choices:['s', 'm', 'l'].map(k => [k, t('size_' + k)])});

  const opts = w.options || {};
  if (w.type === 'clock'){
    field(group, t('field_timezone'), 'timezone', opts.timezone || '');
    field(group, t('clock_format'), 'hour12', opts.hour12 == null ? '' : opts.hour12 ? '12' : '24',
      {choices:[['', t('scheme_auto')], ['12', t('clock_12')], ['24', t('clock_24')]]});
    field(group, t('show_seconds'), 'seconds', !!opts.seconds, {type:'checkbox'});
  } else if (w.type === 'weather'){
    field(group, t('field_place'), 'place', opts.place || '');
    field(group, t('field_latitude'), 'lat', opts.lat ?? '', {type:'number'});
    field(group, t('field_longitude'), 'lon', opts.lon ?? '', {type:'number'});
    field(group, t('field_units'), 'units', opts.units || '',
      {choices:[['', t('site_default')], ['celsius', t('unit_celsius')], ['fahrenheit', t('unit_fahrenheit')]]});
  } else if (w.type === 'search'){
    field(group, t('field_engine'), 'engine', opts.engine || 'duckduckgo', {choices:[['duckduckgo',t('engine_duckduckgo')],['google',t('engine_google')],['bing',t('engine_bing')],['startpage',t('engine_startpage')],['kagi',t('engine_kagi')],['custom',t('engine_custom')]]});
    field(group, t('field_custom_url'), 'url', opts.url || '');
  } else if (w.type === 'notes'){
    field(group, t('field_tag_filter'), 'tag', opts.tag || '');
    field(group, t('field_snippet_ids'), 'ids', (opts.ids || []).join(', '));
    field(group, t('field_limit'), 'limit', opts.limit || 5, {type:'number'});
  } else if (w.type === 'status'){
    const sub = el('div', 'setting-group');
    sub.append(el('span', 'setting-row', t('filter_sections')));
    for (const s of draft.sections){
      field(sub, s.name, `sec-${s.id}`, (opts.sections || []).includes(s.id), {type:'checkbox'});
    }
    group.append(sub);
  } else if (w.type === 'system'){
    const sub = el('div', 'setting-group');
    const show = opts.show || ['cpu', 'mem', 'disks'];
    for (const k of ['cpu', 'mem', 'load', 'disks', 'uptime']){
      field(sub, t(k === 'mem' ? 'memory' : k), `sys-${k}`, show.includes(k), {type:'checkbox'});
    }
    group.append(sub);
  } else if (w.type === 'bookmarks'){
    const linksText = (opts.links || []).map(l => `${l.name} | ${l.href}`).join('\n');
    const links = field(group, t('field_bookmark_links'), 'links', linksText, {textarea:true});
    const hint = el('p', 'field-hint', t('bookmark_links_hint'));
    hint.id = 'bookmark-links-hint';
    links.setAttribute('aria-describedby', hint.id);
    group.append(hint);
  } else if (w.type === 'iframe'){
    field(group, t('field_url'), 'url', opts.url || '', {required:true});
    field(group, t('field_height'), 'height', opts.height || 320, {type:'number'});
  } else if (w.type === 'rss'){
    field(group, t('field_feed_url'), 'url', opts.url || '', {required:true});
    field(group, t('field_limit'), 'limit', opts.limit || 6, {type:'number'});
  } else if (w.type === 'drive'){
    field(group, t('field_drive_source'), 'source', opts.source || '/data/drive-health.json');
  } else if (w.type === 'downloads'){
    const sub = el('div', 'setting-group');
    sub.append(el('span', 'setting-row', t('downloads_sources')));
    const selected = opts.show || ['sabnzbd', 'qbittorrent', 'sonarr', 'radarr', 'lidarr'];
    for (const id of ['sabnzbd', 'qbittorrent', 'sonarr', 'radarr', 'lidarr']){
      field(sub, t('svc_' + id), 'dl-' + id, selected.includes(id), {type:'checkbox'});
    }
    group.append(sub);
  }
  initial = Object.fromEntries(new FormData(group.closest('form')));
}


function setQuery(v){
  if (!config) return;
  if (tab === 'notes'){
    notesQ = v;
    layout();
    return;
  }
  q = v;
  layout();
}
const toTop = () => scrollTo({top:0, behavior:'instant'});

function goTab(id, fromHistory = false){
  if (paletteOpen) closeCommandPalette();
  if (!config || !validTab(id)) return;
  if (draft || draftSnippets){
    if (fromHistory) pendingTab = id;
    if (id !== tab) toast(t('finish_editing'));
    return;
  }
  if (document.body.classList.contains('settings-open')) showSettings(false);
  if (!fromHistory && hashTab() !== id) history.pushState(null, '', '#' + id);
  tab = id;
  store.set('tab', tab);
  setQuery('');
  toTop();
}

window.addEventListener('hashchange', () => {
  if (validTab(hashTab())) goTab(hashTab(), true);
  else if (!location.hash) goTab(initialTab, true);
});


document.addEventListener('click', e => {
  const c = e.target.closest('[data-copy]');
  if (c) return void copy(c.dataset.copy);
  const tBtn = e.target.closest('#tabbar button, #nav button');
  if (tBtn) goTab(tBtn.dataset.tab);
});

// ==================== COMMAND PALETTE & KEYBOARD SHORTCUTS ====================
let paletteOpen = false;
let paletteTrigger = null;

function isPaletteOutside(target){
  return target && !target.closest?.('.palette-inner');
}

function searchOptions(){
  const w = (config?.widgets || []).find(x => x.type === 'search');
  return w?.options || {engine:'duckduckgo'};
}

function openCommandPalette(e, query){
  const dialog = $('#palette');
  if (!dialog || dialog.open || sheet.open || !config) return;
  const from = e?.currentTarget || document.activeElement;
  paletteTrigger = (from && from !== document.body && from !== dialog && typeof from.focus === 'function') ? from : null;
  paletteOpen = true;
  dialog.showModal();
  const initial = typeof query === 'string' ? query : '';
  const dismiss = ev => {
    if (!isPaletteOutside(ev.target)) return;
    ev.preventDefault();
    ev.stopPropagation();
    closeCommandPalette();
  };
  dialog.onclick = dismiss;
  const input = $('#palette-input');
  if (input){
    input.value = initial;
    input.oninput = () => renderPaletteList(input.value);
    input.focus();
  }
  dialog.onclose = () => {
    if (dialog.open) return;
    paletteOpen = false;
    dialog.onclick = null;
    dialog.onpointerdown = null;
    const trigger = paletteTrigger;
    paletteTrigger = null;
    const moving = sheet.open || document.body.classList.contains('settings-open') || document.body.classList.contains('editing');
    if (!trigger || moving) return;
    if (document.contains(trigger)) trigger.focus({preventScroll:true});
    else if (!sheet.open) $('#main')?.focus({preventScroll:true});
  };
  renderPaletteList(initial);
}

function closeCommandPalette(restoreFocus = true){
  const dialog = $('#palette');
  if (!dialog) return;
  if (!restoreFocus) paletteTrigger = null;
  paletteOpen = false;
  if (dialog.open) dialog.close();
}

function renderPaletteList(query){
  const listbox = $('#palette-list');
  if (!listbox) return;
  listbox.replaceChildren();

  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const items = [];

  // Apps
  if (config && config.sections){
    for (const sec of config.sections){
      for (const item of sec.items){
        const href = webUrl(item.href, config.site.host);
        if (!href && !item.copy) continue;
        items.push({
          group: t('palette_apps'),
          name: item.name,
          desc: item.desc ? `${sec.name} · ${item.desc}` : sec.name,
          action: () => {
            closeCommandPalette();
            if (item.copy){
              copy(resolveCopy(item.copy));
            } else {
              window.open(href, '_blank', 'noopener,noreferrer');
            }
          }
        });
      }
    }
  }

  // Notes
  const currentSnippets = snippets || [];
  for (const snip of currentSnippets){
    items.push({
      group: t('palette_notes'),
      name: snip.title,
      desc: snip.tag ? `#${snip.tag}` : t('note'),
      searchText: snip.body || '',
      action: () => {
        closeCommandPalette();
        copy(snip.body);
      }
    });
  }

  // Go to
  const tabs = [
    {id:'home', name: t('home')},
    {id:'library', name: t('library')},
    {id:'server', name: t('server')},
    {id:'notes', name: t('notes')}
  ];
  for (const tb of draft || draftSnippets ? [] : tabs){
    items.push({
      group: t('palette_goto'),
      name: tb.name,
      desc: t('tab'),
      action: () => {
        closeCommandPalette(false);
        goTab(tb.id);
      }
    });
  }
  if (!draft && !draftSnippets && $('#settings').hidden) items.push({
    group: t('palette_goto'),
    name: t('settings'),
    desc: t('settings'),
    action: () => {
      closeCommandPalette(false);
      showSettings(true);
    }
  });

  // Actions
  if (mayEdit() && !draft && !draftSnippets && $('#settings').hidden) items.push({
    group: t('palette_actions'),
    name: t('action_edit'),
    desc: t('action'),
    action: () => {
      closeCommandPalette(false);
      enterEdit();
    }
  });
  if (mayEditConfig() && tab !== 'notes' && !draftSnippets && $('#settings').hidden) items.push({
    group: t('palette_actions'),
    name: t('action_add_widget'),
    desc: t('action'),
    action: () => {
      closeCommandPalette(false);
      if (!draft) enterEdit(true);
      if (draft) widgetPickerSheet();
    }
  });

  for (const [pKey, pName] of mayEditConfig() && !draftSnippets && $('#settings').hidden ? THEMES : []){
    items.push({
      group: t('palette_actions'),
      name: t('action_theme', {name: pName}),
      desc: t('theme'),
      action: async () => {
        closeCommandPalette();
        if (draft) return pickTheme(pKey);
        if (draftSnippets) return toast(t('finish_editing'));
        const theme = {mode:'auto', wallpaper:'', blur:true, ...config.theme, preset:pKey};
        try {
          if (await saveConfig({...config, theme})) toast(themeNote(theme) || pName);
        } catch (err) { toast(err.message); }
      }
    });
  }

  for (const [sKey, sName] of [['auto', t('scheme_auto')], ['light', t('scheme_light')], ['dark', t('scheme_dark')]]){
    items.push({
      group: t('palette_actions'),
      name: t('action_scheme', {scheme: sName}),
      desc: t('device_scheme_label'),
      action: () => {
        closeCommandPalette();
        setDeviceScheme(sKey);
        toast(t('device_scheme', {scheme:sName}));
      }
    });
  }

  items.push({
    group: t('palette_actions'),
    name: t('action_export'),
    desc: t('export'),
    action: () => {
      closeCommandPalette();
      const link = el('a');
      link.href = '/api/config/export?format=yaml';
      link.download = '';
      document.body.append(link);
      link.click();
      link.remove();
    }
  });

  if (!draft && !draftSnippets){
    const settingsGroups = [
      ['appearance', 'appearance'], ['general', 'general'], ['header_logo', 'header_logo'],
      ['branding_icons', 'branding_icons'], ['weather', 'weather'], ['disks', 'disks'],
      ['import', 'import'], ['export', 'export'], ['notes', 'notes'], ['backups', 'backups'],
      ['about', 'about']
    ];
    for (const [id, key] of settingsGroups){
      items.push({
        group: t('settings'),
        name: t(({header_logo:'logo_nav', branding_icons:'icons_nav'})[id] || key),
        desc: t('settings'),
        action: async () => {
          closeCommandPalette(false);
          await showSettings(true);
          const node = document.getElementById('settings-group-' + id);
          node?.scrollIntoView({block:'start'});
          node?.focus({preventScroll:true});
        }
      });
    }
  }

  const filtered = items.filter(it => {
    const hay = `${it.group} ${it.name} ${it.desc} ${it.searchText || ''}`.toLowerCase();
    return words.every(w => hay.includes(w));
  });
  if (words.length){
    const phrase = words.join(' ');
    const score = it => {
      const name = it.name.toLowerCase();
      return name === phrase ? 0 : name.startsWith(phrase) ? 1 : name.includes(phrase) ? 2 : 3;
    };
    filtered.sort((a, b) => score(a) - score(b));
  } else {
    const weight = it => it.group === t('palette_goto') || it.group === t('palette_actions') ? 0 : 1;
    filtered.sort((a, b) => weight(a) - weight(b));
  }
  filtered.splice(50);
  if (query.trim()){
    filtered.push({
      group: t('palette_web'),
      name: t('search_web_for', {q: query.trim()}),
      desc: t('search_web'),
      action: () => {
        closeCommandPalette();
        doSearch(searchOptions(), query, config.site.host);
      }
    });
  }
  $('#palette-empty').hidden = !!filtered.length;

  let selectedIdx = 0;
  const renderListItems = () => {
    listbox.replaceChildren();
    filtered.forEach((it, idx) => {
      const opt = el('div', 'palette-option' + (idx === selectedIdx ? ' on' : ''));
      opt.id = `palette-opt-${idx}`;
      opt.setAttribute('role', 'option');
      opt.setAttribute('aria-selected', idx === selectedIdx ? 'true' : 'false');

      const left = el('div', 'palette-opt-info');
      left.append(el('span', 'palette-opt-name', it.name), el('span', 'palette-opt-desc', it.desc));
      const badge = el('span', 'palette-opt-group', it.group);
      opt.append(left, badge);

      opt.onmouseenter = () => { selectedIdx = idx; updateSelection(); };
      opt.onclick = () => it.action();
      listbox.append(opt);
    });
  };

  const updateSelection = () => {
    [...listbox.children].forEach((child, idx) => {
      const isSel = idx === selectedIdx;
      child.classList.toggle('on', isSel);
      child.setAttribute('aria-selected', isSel ? 'true' : 'false');
    });
    const active = document.getElementById(`palette-opt-${selectedIdx}`);
    if (active) active.scrollIntoView({block:'nearest'});
    const input = $('#palette-input');
    if (active) input?.setAttribute('aria-activedescendant', active.id);
    else input?.removeAttribute('aria-activedescendant');
  };

  renderListItems();
  updateSelection();

  const input = $('#palette-input');
  if (input){
    input.onkeydown = e => {
      if (e.isComposing) return;
      if (e.key === 'ArrowDown'){
        e.preventDefault();
        selectedIdx = (selectedIdx + 1) % Math.max(1, filtered.length);
        updateSelection();
      } else if (e.key === 'ArrowUp'){
        e.preventDefault();
        selectedIdx = (selectedIdx - 1 + filtered.length) % Math.max(1, filtered.length);
        updateSelection();
      } else if (e.key === 'Enter'){
        e.preventDefault();
        if (filtered[selectedIdx]) filtered[selectedIdx].action();
      } else if (e.key === 'Escape'){
        e.preventDefault(); e.stopPropagation();     // must not also cancel edit mode
        closeCommandPalette();
      }
    };
  }
}

// Keyboard shortcuts handling
let gPressedTime = 0;
document.addEventListener('keydown', e => {
  if (!config || e.isComposing || e.defaultPrevented) return;
  if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'k' && !sheet.open){
    e.preventDefault();
    if (e.repeat) return;
    if (paletteOpen) closeCommandPalette(); else openCommandPalette();
    return;
  }
  if (paletteOpen || sheet.open) return;

  const isInput = ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || e.target.isContentEditable;
  const unmodified = !e.metaKey && !e.altKey && !e.ctrlKey;
  if (!isInput && unmodified && e.key === '?'){
    e.preventDefault();
    showKeyboardShortcuts();
    return;
  }
  if (!isInput && unmodified && e.key.toLowerCase() === 'e' && !mayEdit()){
    e.preventDefault();
    toast(t(offline ? 'offline_cached' : canEdit ? 'config_error_blocked' : 'view_only'));
    return;
  }

  if (draft || draftSnippets){
    if (e.key === 'Escape'){
      e.preventDefault();
      if (drag) cancelDrag(); else $('#cancel-edit').click();
    } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)){
      e.preventDefault();      // also stops the focused tile from opening its settings
      if (!e.repeat) $('#save-edit').click();
    }
    return;
  }
  if (document.body.classList.contains('settings-open')) return;

  if (isInput || !unmodified) return;

  const key = e.key.toLowerCase();
  const now = Date.now();

  // 'g' then h/l/s/n sequence
  if (key === 'g'){
    gPressedTime = now;
    return;
  }
  if (now - gPressedTime < 1500){
    gPressedTime = 0;
    const tabMap = {h:'home', l:'library', s:'server', n:'notes'};
    if (Object.hasOwn(tabMap, key)){
      e.preventDefault();
      goTab(tabMap[key]);
      return;
    }
  }

  if (key === '/'){
    e.preventDefault();
    openCommandPalette();
  } else if (key === 'e'){
    if (!mayEdit()) return;
    e.preventDefault();
    enterEdit();
  } else if (key === ','){
    e.preventDefault();
    showSettings(true);
  } else if (key === 't'){
    e.preventDefault();
    const current = store.get('beacon-scheme') || 'auto';
    const next = current === 'auto' ? 'light' : current === 'light' ? 'dark' : 'auto';
    setDeviceScheme(next);
    toast(t('device_scheme', {scheme:t('scheme_' + next)}));
  }
});

// Long-press a tile on touch to start editing.
let pressTimer = 0, pressAt = null;
const endPress = () => { clearTimeout(pressTimer); pressAt = null; };
document.addEventListener('pointerdown', e => {
  endPress();
  if (e.pointerType !== 'touch' || !e.isPrimary || draft || draftSnippets || tab === 'notes' || !mayEdit()) return;
  if (document.body.classList.contains('settings-open')) return;
  if (!e.target.closest('#sections .tile, #widgets .widget') || e.target.closest('input')) return;
  pressAt = [e.clientX, e.clientY];
  pressTimer = setTimeout(() => { endPress(); enterEdit(); }, 550);
});
document.addEventListener('pointermove', e => {
  if (pressAt && Math.hypot(e.clientX - pressAt[0], e.clientY - pressAt[1]) > 10) endPress();
});
for (const type of ['pointerup', 'pointercancel']) document.addEventListener(type, endPress);
document.addEventListener('contextmenu', e => { if (pressAt) e.preventDefault(); });

function showKeyboardShortcuts(){
  openSheet(t('keyboard_shortcuts_title'));
  const group = el('div', 'setting-group');
  const shortcuts = [
    ['/', t('shortcut_search')],
    ...(mayEdit() ? [['e', t('shortcut_edit')]] : []),
    [',', t('shortcut_settings')],
    [t('keys_palette'), t('shortcut_palette')],
    ['t', t('shortcut_scheme')],
    ['?', t('shortcut_shortcuts')],
    [t('keys_goto'), t('shortcut_goto')],
    ...(mayEdit() ? [[t('keys_arrows'), t('shortcut_move')], [t('keys_resize'), t('shortcut_resize')],
      [t('keys_delete'), t('shortcut_remove')], [t('keys_done'), t('shortcut_done')], [t('keys_escape'), t('shortcut_cancel')]] : [])
  ];
  for (const [k, desc] of shortcuts){
    const row = el('div', 'setting-row');
    row.append(el('span', '', desc), el('kbd', '', k));
    group.append(row);
  }
  const actions = el('div', 'sheet-actions');
  actions.append(button(t('done'), () => sheet.close()));
  sheet.append(group, actions);
}

const staleSaveMessage = t('stale_save');
const resolveCopy = raw => raw.replaceAll('${HOST}', config.site.host);
const sheet = $('#sheet');
$('#revision-conflict p').textContent = staleSaveMessage;
setText($('#reload-revision'), t('reload_beacon'));
$('#reload-revision').onclick = () => location.reload();
const fileInput = $('#import-file');
const brandInput = $('#brand-file');
const wallpaperInput = $('#wallpaper-file');
const sectionTabs = [['home', t('home')], ['library', t('library')], ['server', t('server')]];
const sectionStyles = [['apps', t('style_apps')], ['cards', t('style_cards')]];

const revisions = {};

function showRevisionConflict(){
  const banner = $('#revision-conflict');
  banner.hidden = false;
  if (sheet.open && !sheet.querySelector('.revision-conflict')){
    const notice = el('div', 'banner revision-conflict');
    notice.append(el('p', '', staleSaveMessage), button(t('reload_beacon'), () => location.reload()));
    notice.setAttribute('role', 'alert');
    sheet.append(notice);
  }
  (sheet.open ? sheet.querySelector('.revision-conflict button') : $('#reload-revision'))?.focus();
}

async function api(path, method = 'GET', body, type = 'application/json'){
  const controller = new AbortController();
  const options = {method, cache:'no-store', signal:controller.signal};
  const resource = /^\/api\/(config|snippets)(?:\/(?:import|restore))?$/.exec(path)?.[1];
  if (method !== 'GET'){
    options.referrerPolicy = 'same-origin';
    options.headers = {'X-Beacon-Edit':'1', 'Content-Type':type};
    if (resource && revisions[resource]) options.headers['If-Match'] = revisions[resource];
    options.body = typeof body === 'string' || body instanceof Blob ? body : JSON.stringify(body);
  }
  const timer = setTimeout(() => controller.abort(), method === 'GET' ? 8000 : 35000);
  try {
    const response = await fetch(path, options);
    const data = await response.json().catch(() => null);
    if (response.status === 412 && resource){
      showRevisionConflict();
      throw Object.assign(new Error(staleSaveMessage), {status:412});
    }
    if (!response.ok || data === null){
      throw Object.assign(new Error(data?.error ? t('server_error', {message:data.error}) : t('request_failed')), {status:response.status});
    }
    const revision = response.headers.get('ETag');
    if (response.headers.get('X-Beacon-Cached') === '1'){
      cachedStartup = true;
      setOffline(true);
    } else if (resource && revision) revisions[resource] = revision;
    return data;
  } catch (error){
    if (controller.signal.aborted) throw new Error(t('request_timeout'));
    if (error instanceof TypeError) throw new Error(t('request_failed'));
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

function button(label, handler, cls = 'action'){
  const b = el('button', cls, label);
  b.type = 'button';
  b.addEventListener('click', handler);
  return b;
}


function render(){
  const isEditing = !!draft || !!draftSnippets;
  document.body.classList.toggle('editing', isEditing);
  document.body.classList.toggle('editing-board', !!draft);
  for (const id of ['done-bar', 'cancel-edit', 'save-edit', 'edit-tools']) $('#' + id).hidden = !isEditing;
  for (const id of ['add-section', 'add-widget', 'theme-picker']) $('#' + id).hidden = !draft;
  $('#add-snippet').hidden = !draftSnippets;
  setText($('#save-edit'), t(draftSnippets ? 'save' : 'done'));
  $('#open-settings').hidden = isEditing;
  build(draft || config);
  renderWidgets();
  if (!isEditing && pendingTab){
    const destination = pendingTab;
    pendingTab = undefined;
    goTab(destination, true);
  } else layout();
  paintStatus(); paintWidgets(); paintTileStats(); paintSwatches();
}

function policyOrigins(data){
  const origin = raw => {
    const url = webUrl(raw, data.site.host);
    return url ? new URL(url).origin : '';
  };
  const logo = data.branding?.logo || {};
  const images = [data.theme?.wallpaper, logo.light, logo.dark].map(origin);
  const frames = (data.widgets || []).filter(w => w.type === 'iframe').map(w => origin(w.options?.url));
  return JSON.stringify([images, frames].map(group => [...new Set(group.filter(Boolean))].sort()));
}

function applyConfig(data){
  if (config && policyOrigins(config) !== policyOrigins(data)){
    location.reload();
    return;
  }
  config = data;
  widgetRemoteData = {};
  tileRemoteData = {};
  draft = null; draftSnippets = null; previewTheme = ''; previewAccent = undefined;
  status = {}; sys = null; wx = undefined; checkedAt = 0;
  document.title = config.site.title;
  $('link[rel="canonical"]')?.remove();
  const baseUrl = webUrl(config.site.baseUrl, config.site.host);
  if (baseUrl){
    const canonical = el('link');
    canonical.rel = 'canonical'; canonical.href = baseUrl;
    document.head.append(canonical);
  }
  $('meta[name="apple-mobile-web-app-title"]').content = config.site.title;
  applyTheme(config);
  render();
}

async function saveConfig(data){
  if (saving) return false;
  if (!mayEditConfig()) throw new Error(t(offline ? 'offline_cached' : 'config_error_blocked'));
  saving = true;
  try {
    applyConfig(await api('/api/config', 'PUT', data));
    poll();
    fetchWidgetRemoteData();
    return true;
  } finally {
    saving = false;
  }
}

async function saveSnippetsData(data){
  if (saving || !mayEdit()) return false;
  saving = true;
  try {
    const res = await api('/api/snippets', 'PUT', data);
    snippets = res;
    draftSnippets = null;
    render();
    return true;
  } catch (err) {
    if (err.status !== 412) alert(err.message);
    return false;
  } finally {
    saving = false;
  }
}

let saving = false;

function enterEdit(board = false){
  if (saving || draft || draftSnippets || !config || !mayEdit()) return;
  if (document.body.classList.contains('settings-open')) showSettings(false);
  if (board && tab === 'notes') goTab('home');
  if (tab === 'notes'){
    draftSnippets = structuredClone(snippets);
  } else {
    setQuery('');
    draft = structuredClone(config);
    draft.widgets ||= [];
  }
  render();
  $(draftSnippets ? '#add-snippet' : '#add-section').focus();
  announce(t('edit_started'));
}

$('#edit').onclick = () => enterEdit();
$('#empty-add').onclick = () => {
  enterEdit(true);
  if (!draft) return;
  const section = draft.sections.find(s => s.tab === 'home');
  itemSheet(section || {id:nextId(t('services')), name:t('services'), tab:'home', style:'apps', items:[]});
};
$('#cancel-edit').onclick = () => {
  if (saving) return;
  if (drag) cancelDrag();
  draft = null; draftSnippets = null; previewTheme = '';
  hideToast();
  applyTheme(config);
  render(); $('#edit').focus({preventScroll:true});
  announce(t('edit_cancelled'));
};
$('#save-edit').onclick = async e => {
  const done = e.currentTarget;
  if (done.disabled || drag) return;
  if (!mayEdit()) return toast(t(offline ? 'offline_cached' : 'config_error_blocked'));
  done.disabled = true;
  try {
    if (draftSnippets){
      if (await saveSnippetsData(draftSnippets)) $('#edit').focus({preventScroll:true});
    } else if (draft){
      const picked = !!previewTheme;
      if (await saveConfig(draft)){
        hideToast();
        $('#edit').focus({preventScroll:true});
        if (picked && themeNote(config.theme)) toast(themeNote(config.theme), 6000);
      }
    }
  }
  catch (error) { if (error.status !== 412) alert(error.message); }
  finally { done.disabled = false; }
};
$('#add-section').onclick = () => sectionSheet();
$('#add-snippet').onclick = () => snippetSheet();
$('#add-widget').onclick = () => widgetPickerSheet();

let sheetOpener;
function openSheet(title){
  const h = el('h2', '', title); h.id = 'sheet-title'; h.tabIndex = -1;
  sheet.replaceChildren(h);
  if (!sheet.open){
    sheetOpener = document.activeElement;
    sheet.showModal();
  }
  h.focus();
}

function field(parent, label, name, initial = '', options = {}){
  const row = el('label', 'setting-row');
  row.append(el('span', '', label));
  const control = el(options.choices ? 'select' : options.textarea ? 'textarea' : 'input');
  control.name = name;
  if (options.choices){
    for (const [value, text] of options.choices){
      const option = el('option', '', text);
      option.value = value; control.append(option);
    }
  } else {
    if (!options.textarea){
      control.type = options.type || 'text';
      if (control.type === 'number') control.step = 'any';
      if (control.type === 'text') control.maxLength = 2048;
    }
  }
  if (control.type === 'checkbox') control.checked = initial;
  else control.value = initial;
  control.required = !!options.required;
  row.append(control); parent.append(row);
  return control;
}

function sheetForm(title, commit, submitLabel = t('done'), restoreFocus){
  openSheet(title);
  const form = el('form'), group = el('div', 'setting-group');
  const actions = el('div', 'sheet-actions');
  const submit = el('button', 'btn btn-primary', submitLabel);
  submit.type = 'submit';
  actions.append(button(t('cancel'), () => sheet.close(), 'btn btn-ghost'), submit);
  form.append(group, actions); sheet.append(form);
  form.onsubmit = e => {
    e.preventDefault();
    commit(Object.fromEntries(new FormData(form)));
    sheet.close();
    render();
    (restoreFocus?.() || $('#cancel-edit'))?.focus({preventScroll:true});
  };
  return group;
}

function nextId(name){
  const used = new Set(draft.sections.flatMap(section => [section.id, ...section.items.map(i => i.id)]));
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 52) || 'item';
  let id = base;
  for (let n = 2; used.has(id); n++) id = base + '-' + n;
  return id;
}

function sectionSheet(section){
  const group = sheetForm(section ? t('edit_section') : t('add_section'), values => {
    if (section) Object.assign(section, values, {name: values.name.trim()});
    else draft.sections.push({...values, id:nextId(values.name), name:values.name.trim(), items:[]});
  });
  field(group, t('field_name'), 'name', section?.name, {required:true}).pattern = '.*\\S.*';
  field(group, t('tab'), 'tab', section?.tab || tab, {choices:sectionTabs});
  field(group, t('field_style'), 'style', section?.style || 'cards', {choices:sectionStyles});
  group.querySelector('input').focus();
}

function snippetSheet(snippet){
  let id = snippet?.id;
  const group = sheetForm(snippet ? t('edit_note') : t('add_note'), values => {
    const base = values.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0,40) || 'snippet';
    id ||= base;
    for (let n = 2; !snippet && draftSnippets.some(s => s.id === id); n++) id = base + '-' + n;
    const updated = {
      id,
      title: values.title.trim(),
      tag: values.tag.trim() || undefined,
      body: values.body,
      lang: values.lang.trim() || undefined
    };
    if (snippet){
      const idx = draftSnippets.findIndex(s => s.id === snippet.id);
      if (idx >= 0) draftSnippets.splice(idx, 1, updated);
      else draftSnippets.push(updated);
    } else {
      draftSnippets.push(updated);
    }
  }, t('save'), () => document.getElementById('note-edit-' + id) || $('#add-snippet'));
  field(group, t('field_title'), 'title', snippet?.title, {required:true}).pattern = '.*\\S.*';
  field(group, t('field_tag'), 'tag', snippet?.tag || '');
  field(group, t('field_language'), 'lang', snippet?.lang || 'bash');
  const bodyField = field(group, t('field_body'), 'body', snippet?.body || '', {textarea:true, required:true});
  bodyField.className = 'snippet-textarea';
  bodyField.maxLength = 2048;
  group.querySelector('input').focus();
}

async function itemSheet(section, item){
  let updatedId;
  const available = draft.sections.includes(section) ? draft.sections : [section, ...draft.sections];
  const group = sheetForm(item ? t('edit_app') : t('add_app'), values => {
    const target = available.find(s => s.id === values.section);
    if (!draft.sections.includes(target)) draft.sections.push(target);
    const updated = {...item, id:item?.id || nextId(values.name), name:values.name.trim(),
      desc:values.desc, href:values.href.trim(), icon:values.icon,
      external:values.external === 'on', copy:values.copy};
    updatedId = updated.id;
    if (values.check.trim()) updated.check = values.check.trim();
    else delete updated.check;
    if (item && target === section) section.items.splice(section.items.indexOf(item), 1, updated);
    else {
      if (item) section.items.splice(section.items.indexOf(item), 1);
      target.items.push(updated);
    }
  }, t('done'), () => $(`[data-item="${updatedId}"] > .tile`));
  field(group, t('field_name'), 'name', item?.name, {required:true}).pattern = '.*\\S.*';
  field(group, t('field_description'), 'desc', item?.desc);
  field(group, t('field_link'), 'href', item?.href);
  const selected = item?.icon || '';
  const iconChoices = [['', t('default_icon')], ...(selected ? [[selected, selected.slice(6)]] : [])];
  const icons = field(group, t('field_icon'), 'icon', selected, {choices:iconChoices});
  field(group, t('field_check_url'), 'check', item?.check);
  field(group, t('field_section'), 'section', section.id, {choices:available.map(s => [s.id, s.name])});
  field(group, t('field_external'), 'external', item?.external, {type:'checkbox'});
  field(group, t('field_copy_text'), 'copy', item?.copy);
  group.querySelector('input').focus();
  try {
    for (const path of await api('/api/icons')){
      if (path === selected) continue;
      const option = el('option', '', path.slice(6)); option.value = path; icons.append(option);
    }
  } catch { icons.title = t('icons_failed'); }
}


function move(source, target){
  const [from, entry] = source;
  const [to, before] = target;
  if (entry === before) return;
  const index = before ? to.indexOf(before) : to.length;
  from.splice(from.indexOf(entry), 1);
  to.splice(Math.min(index, to.length), 0, entry);
  render();
}

const announce = msg => { $('#live').textContent = msg; };

// The sibling one cell away from `wrapper` in the direction of an arrow key.
function neighbor(wrapper, list, entry, key){
  const step = {ArrowLeft:-1, ArrowRight:1}[key];
  if (step) return list[list.indexOf(entry) + step];
  const dir = key === 'ArrowDown' ? 1 : -1, from = wrapper.getBoundingClientRect();
  let best = null, score = Infinity;
  for (const other of wrapper.parentElement.children){
    if (other === wrapper || !(other.dataset.item || other.dataset.widget)) continue;
    const r = other.getBoundingClientRect();
    const dy = (dir > 0 ? r.top - from.top : from.bottom - r.bottom);
    if (dy < Math.min(r.height, from.height) / 2) continue;
    const s = dy * 2 + Math.abs(r.left - from.left);
    if (s < score){ score = s; best = other; }
  }
  return best && list.find(x => x.id === (best.dataset.item || best.dataset.widget));
}

function moveByKey(key, o){
  const next = o.wrapper ? neighbor(o.wrapper, o.list, o.entry, key)
    : o.list[o.list.indexOf(o.entry) + ({ArrowUp:-1, ArrowLeft:-1}[key] || 1)];
  if (!next) return;
  move([o.list, o.entry], [o.list, next]);
  $(o.focus)?.focus();
  announce(t('moved_to', {name:o.label, n:o.list.indexOf(o.entry) + 1, total:o.list.length}));
}

const ARROWS = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);

function tileKeys(e, o){
  if (e.target !== e.currentTarget || e.isComposing || e.metaKey || e.ctrlKey || e.altKey || saving) return;
  if (ARROWS.has(e.key)){
    e.preventDefault();
    if (!e.shiftKey) moveByKey(e.key, o);
    else if (o.resize) o.resize(e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1);
    else announce(t('fixed_size'));
  } else if (e.key === 'Delete' || e.key === 'Backspace'){
    e.preventDefault();
    o.remove();
  } else if (e.key === 'Enter' || e.key === ' '){
    e.preventDefault();
    o.open();
  }
}

let drag = null, dragEnd = 0;
// True right after a drag, so the click that follows it does not open a sheet.
const dragged = () => Date.now() - dragEnd < 250;

function cancelDrag(){
  drag?.node?.classList.remove('drop-target');
  if (drag?.active) dragEnd = Date.now() + 10000;   // until the button is released
  drag = null;
  announce(t('drag_cancelled'));
}

function enableDrag(handle, list, entry, kind, mouseOnly = false){
  handle.addEventListener('pointerdown', e => {
    if (!e.isPrimary || e.button !== 0 || saving || (mouseOnly && e.pointerType !== 'mouse')) return;
    dragEnd = 0;
    handle.setPointerCapture(e.pointerId);
    drag = {kind, source:[list, entry], x:e.clientX, y:e.clientY, handle};
  });
  handle.addEventListener('pointermove', e => {
    if (!drag || drag.handle !== handle) return;
    if (!drag.active && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
    drag.active = true;
    const hit = document.elementFromPoint(e.clientX, e.clientY);
    const target = kind === 'section' ? hit?.closest('[data-section]') :
      kind === 'widget' ? hit?.closest('[data-widget]') :
      hit?.closest('[data-item]') || hit?.closest('[data-section]');
    if (target !== drag.node){
      drag.node?.classList.remove('drop-target');
      target?.classList.add('drop-target');
      drag.node = target;
    }
    if (e.clientY < 75 || e.clientY > innerHeight - 95)
      window.scrollBy({top:e.clientY < 75 ? -24 : 24, behavior:'instant'});
  });
  const stop = () => {
    if (drag?.handle !== handle) return;
    if (drag.active) dragEnd = Date.now();
    drag.node?.classList.remove('drop-target');
    drag = null;
  };
  handle.addEventListener('lostpointercapture', stop);
  handle.addEventListener('pointercancel', stop);
  handle.addEventListener('pointerup', e => {
    if (!drag && dragEnd) dragEnd = Date.now();     // Escape cancelled this drag
    if (!drag || drag.handle !== handle) return;
    const {active, source} = drag;
    const hit = active ? document.elementFromPoint(e.clientX, e.clientY) : null;
    stop();
    if (!active) return;
    if (kind === 'widget'){
      const destId = hit?.closest('[data-widget]')?.dataset.widget;
      const destination = draft.widgets.find(w => w.id === destId);
      if (!destination) return;
      move(source, [draft.widgets, destination]);
    } else {
      const destination = draft.sections.find(s => s.id === hit?.closest('[data-section]')?.dataset.section);
      if (!destination) return;
      if (kind === 'section') move(source, [draft.sections, destination]);
      else {
        const item = destination.items.find(i => i.id === hit?.closest('[data-item]')?.dataset.item);
        move(source, [destination.items, item]);
      }
    }
    const name = entry.name || entry.title || entry.type;
    const now = [draft.widgets, draft.sections, ...draft.sections.map(s => s.items)].find(l => l.includes(entry));
    if (now) announce(t('moved_to', {name, n:now.indexOf(entry) + 1, total:now.length}));
  });
}

const GRIP = '<circle cx="5" cy="3.5" r="1"/><circle cx="9" cy="3.5" r="1"/><circle cx="5" cy="7" r="1"/><circle cx="9" cy="7" r="1"/><circle cx="5" cy="10.5" r="1"/><circle cx="9" cy="10.5" r="1"/>';

function grip(label, list, entry, kind){
  const handle = button('', () => {}, 'grip');
  handle.append(svg(GRIP, '0 0 14 14'));
  handle.setAttribute('aria-label', t('move_label', {name:label}));
  handle.title = handle.getAttribute('aria-label');
  handle.dataset.grip = kind + '-' + entry.id;
  handle.addEventListener('keydown', e => {
    if (!ARROWS.has(e.key) || e.shiftKey || saving) return;
    e.preventDefault();
    const wrapper = kind === 'section' ? null : handle.closest('[data-item], [data-widget]');
    moveByKey(e.key, {wrapper, list, entry, label, focus:`[data-${kind}="${entry.id}"] [data-grip="${handle.dataset.grip}"]`});
  });
  enableDrag(handle, list, entry, kind);
  return handle;
}

function removeButton(label, remove){
  const b = button('', remove, 'remove');
  b.append(svg('<path d="M2.5 2.5l7 7M9.5 2.5l-7 7"/>', '0 0 12 12'));
  b.setAttribute('aria-label', t('remove_label', {name:label}));
  b.title = b.getAttribute('aria-label');
  return b;
}

function removeWithUndo(list, entry, label, fallbackFocus){
  const index = list.indexOf(entry);
  if (index < 0) return;
  const kind = list === draft.widgets ? 'widget' : list === draft.sections ? 'section' : 'item';
  const selector = e => `[data-${kind}="${e.id}"] > ${kind === 'widget' ? '.widget' : kind === 'item' ? '.tile' : '.section-head .grip'}`;
  const owner = draft;
  list.splice(index, 1);
  render();
  const next = list[Math.min(index, list.length - 1)];
  ((next && $(selector(next))) || $(fallbackFocus))?.focus();
  toast(t('removed', {name:label}), 8000, () => {
    if (saving || draft !== owner || list.includes(entry)) return;
    list.splice(Math.min(index, list.length), 0, entry);
    render();
    $(selector(entry))?.focus();
    announce(t('restored', {name:label}));
  });
}

function editableTile(section, tile){
  const {node, data} = tile;
  const wrapper = el('div', 'editable-tile tile-1x1');
  wrapper.dataset.item = data.id;
  node.setAttribute('aria-label', t('tile_edit_hint', {name:data.name}));
  const open = () => itemSheet(section, data);
  const remove = () => removeWithUndo(section.items, data, data.name, `[data-section="${section.id}"] .section-add`);
  node.onclick = () => { if (!dragged()) open(); };
  node.addEventListener('keydown', e => tileKeys(e, {
    wrapper, list:section.items, entry:data, label:data.name, focus:`[data-item="${data.id}"] > .tile`, remove, open
  }));
  enableDrag(node, section.items, data, 'item', true);
  wrapper.append(node, removeButton(data.name, remove), grip(data.name, section.items, data, 'item'));
  return wrapper;
}

function addTileCard(section){
  const b = button('', () => itemSheet(section), 'add-tile section-add tile-1x1');
  b.append(svg('<path d="M12 5v14M5 12h14"/>'), el('span', '', t('add_tile')));
  b.setAttribute('aria-label', t('add_tile_to', {name:section.name}));
  return b;
}

function decorateSection(data, node, heading){
  node.dataset.section = data.id;
  const controls = el('div', 'section-actions');
  const edit = button(t('edit'), () => sectionSheet(data));
  edit.setAttribute('aria-label', t('edit_named', {name:data.name}));
  controls.append(edit,
    removeButton(data.name, () => {
      if (data.items.length && !confirm(t('delete_section', {name:data.name}))) return;
      removeWithUndo(draft.sections, data, data.name, '#add-section');
    }));
  const head = el('div', 'section-head');
  node.prepend(head); head.append(heading, controls, grip(data.name, draft.sections, data, 'section'));
}

function pane(parent, key){
  const title = t(key);
  const section = el('section', 'settings-pane');
  const group = el('div', 'setting-group');
  const heading = el('h2', '', title);
  heading.id = 'settings-group-' + key;
  heading.tabIndex = -1;
  section.append(heading, group);
  parent.append(section);

  const nav = $('#settings-nav');
  const link = el('a', '', t(({header_logo: 'logo_nav', branding_icons: 'icons_nav'})[key] || key));
  link.href = '#' + heading.id;
  if (!nav.firstElementChild) link.setAttribute('aria-current', 'location');
  link.onclick = e => {
    e.preventDefault();
    nav.querySelector('[aria-current]')?.removeAttribute('aria-current');
    link.setAttribute('aria-current', 'location');
    heading.focus({preventScroll:true});
    heading.scrollIntoView();
  };
  nav.append(link);
  return group;
}

let brandingRequest = 0;
async function loadBrandingList(){
  const request = ++brandingRequest;
  try {
    const overrides = await api('/api/branding');
    if (request !== brandingRequest) return;
    brandingOverrides = overrides;
    if (config) applyTheme(draft || config);
  } catch {
    // Keep the last successful list if a refresh fails.
  }
}

function themePreview(key){
  const preview = el('span', 'theme-preview');
  preview.dataset.theme = key;
  const head = el('span', 'mini-header');
  const previewTime = localDateTime(new Date(), {hour:'numeric', minute:'2-digit'},
    config.site.timezone || undefined, 'toLocaleTimeString');
  head.append(el('span', '', config.site.title), el('span', '', previewTime));
  const grid = el('span', 'mini-grid');
  for (const [name, pct, level] of [[t('cpu'), 14, 'ok'], [t('memory'), 21, 'accent']]){
    const tile = el('span', 'mini-tile'), bar = el('span', 'bar ' + level), fill = el('span');
    fill.style.width = pct + '%';
    bar.append(fill);
    tile.append(el('span', 'mini-kicker', name), el('span', 'mini-metric', pct + '%'), bar);
    grid.append(tile);
  }
  for (const [name, st, value] of [[t('preview_app'), 'up', `${LABEL.up} · ${t('milliseconds', {n:12})}`], [t('preview_backup'), 'down', LABEL.down]]){
    const tile = el('span', 'mini-tile mini-service'), line = el('span', 'st ' + st);
    line.append(...stateMark(st), el('span', '', value));
    tile.append(el('span', 'mini-name', name), line);
    grid.append(tile);
  }
  preview.append(head, grid);
  preview.setAttribute('aria-hidden', 'true');
  return preview;
}

function setDeviceScheme(value){
  store.set('beacon-scheme', value);
  const select = $('#settings select[name="device-scheme"]');
  if (select) select.value = value;
  previewTheme = '';
  applyTheme(draft || config);
}

function deviceSchemeRow(parent){
  const row = el('label', 'setting-row'), select = el('select');
  row.append(el('span', '', t('device_theme')));
  select.name = 'device-scheme';
  for (const v of ['auto', 'light', 'dark']){
    const opt = el('option', '', t('scheme_' + v)); opt.value = v; select.append(opt);
  }
  select.value = store.get('beacon-scheme') || 'auto';
  select.onchange = () => setDeviceScheme(select.value);
  row.append(select);
  parent.append(row);
}

function exportLinks(parent, path, label){
  for (const format of ['yaml', 'json']){
    const link = el('a', 'action setting-row', t('export_format', {label, format:format.toUpperCase()}));
    link.href = `${path}?format=${format}`; link.download = '';
    parent.append(link);
  }
}

// Viewers, and everyone while the file on disk is broken, get only what cannot 403 or overwrite it.
function limitedSettings(body){
  deviceSchemeRow(pane(body, 'appearance'));
  if (canEdit && !offline) pane(body, 'import').append(button(t('import_config_picker'), () => chooseImport('config'), 'action setting-row'));
  exportLinks(pane(body, 'export'), '/api/config/export', t('export'));
  exportLinks(pane(body, 'notes'), '/api/snippets/export', t('export_snippets'));
  if (canEdit && !offline) pane(body, 'backups').append(button(t('restore_backup_picker'), showBackups, 'action setting-row'));
  pane(body, 'about').append(el('p', 'setting-row', t('about_beacon')));
}

let settingsRun = 0;
async function settings(refresh = true){
  const run = ++settingsRun;
  previewTheme = '';
  previewAccent = undefined;
  if (refresh && !offline) await loadBrandingList();
  if (run !== settingsRun || $('#settings').hidden) return;
  const body = $('#settings-body');
  body.replaceChildren();
  $('#settings-nav').replaceChildren();
  if (!mayEditConfig()) return limitedSettings(body);

  const site = config.site;
  const theme = {preset:'night-sky', mode:'auto', wallpaper:'', blur:true, ...config.theme};
  const logo = config.branding.logo;
  const logoValues = {};
  const form = el('form');

  // 1) Appearance Pane FIRST
  const appearancePane = pane(form, 'appearance');
  const gridContainer = el('div', 'theme-card-grid');
  let selectedPreset = presetOf(theme);

  for (const [pKey, pName] of THEMES){
    const card = el('button', 'theme-card' + (selectedPreset === pKey ? ' on' : ''));
    card.type = 'button';
    card.setAttribute('aria-pressed', selectedPreset === pKey ? 'true' : 'false');
    card.setAttribute('aria-label', pName);
    card.dataset.themePreset = pKey;
    card.append(themePreview(pKey), el('span', 'theme-name', pName));
    card.onclick = () => {
      selectedPreset = pKey;
      for (const btn of $$('.theme-card')){
        const isMatch = btn.dataset.themePreset === pKey;
        btn.classList.toggle('on', isMatch);
        btn.setAttribute('aria-pressed', isMatch ? 'true' : 'false');
      }
      theme.preset = pKey;
      previewTheme = pKey;
      applyTheme({...config, theme});
    };
    gridContainer.append(card);
  }
  appearancePane.append(gridContainer);

  const currentWp = theme.wallpaper || (site.background !== DEFAULT_BACKGROUND ? site.background : '') || '';
  const readTheme = f => ({
    preset: selectedPreset,
    mode: f.get('theme-mode'),
    wallpaper: f.get('theme-wp-url').trim() || f.get('theme-wp-type'),
    blur: f.get('theme-blur') === 'on'
  });
  // Choosing "None" also clears an older custom site.background.
  const siteBackground = th => th.wallpaper || site.background === DEFAULT_BACKGROUND ? site.background : '';

  // Mode segmented control
  const modeRow = el('label', 'setting-row');
  modeRow.append(el('span', '', t('mode')));
  const modeSelect = el('select');
  modeSelect.name = 'theme-mode';
  for (const [v, n] of [['auto', t('scheme_auto')], ['light', t('scheme_light')], ['dark', t('scheme_dark')]]){
    const opt = el('option', '', n); opt.value = v; if ((theme.mode || 'auto') === v) opt.selected = true;
    modeSelect.append(opt);
  }
  modeSelect.onchange = () => {
    theme.mode = modeSelect.value;
    previewTheme = '';
    applyTheme({...config, theme});
  };
  modeRow.append(modeSelect);
  appearancePane.append(modeRow);

  // This device segmented control
  deviceSchemeRow(appearancePane);

  // Accent colour input + reset
  const accentRow = el('div', 'setting-row');
  accentRow.append(el('span', '', t('accent_color')));
  const accentWrap = el('div', 'sheet-actions');
  const accentInput = el('input');
  accentInput.type = 'color';
  accentInput.name = 'site-accent';
  accentInput.setAttribute('aria-label', t('accent_color'));
  const html = document.documentElement;
  let customAccent = !!site.accent && site.accent !== DEFAULT_ACCENT;
  let accentChoice = site.accent;
  accentInput.value = getComputedStyle(html).getPropertyValue('--accent').trim();
  accentInput.oninput = () => {
    customAccent = true;
    accentChoice = previewAccent = accentInput.value;
    applyTheme({...config, theme});
  };
  const resetAccentBtn = button(t('reset'), () => {
    customAccent = false;
    previewAccent = '';
    applyTheme({...config, theme});
  }, 'action');
  const savedAccent = () => customAccent ? accentChoice : DEFAULT_ACCENT;
  accentWrap.append(accentInput, resetAccentBtn);
  accentRow.append(accentWrap);
  appearancePane.append(accentRow);

  // Wallpaper options
  const wpRow = el('div', 'setting-row');
  wpRow.append(el('span', '', t('wallpaper')));
  const wpWrap = el('div', 'sheet-actions');
  const wpSelect = el('select');
  wpSelect.name = 'theme-wp-type';
  wpSelect.setAttribute('aria-label', t('wallpaper'));
  const wpChoices = [
    ['', t('wallpaper_none')],
    ['icons/background.png', t('wallpaper_default')],
    ...(currentWp && currentWp !== DEFAULT_BACKGROUND ?[[currentWp, t('wallpaper_custom')]] : [])
  ];
  for (const [v, n] of wpChoices){
    const opt = el('option', '', n); opt.value = v; if (currentWp === v) opt.selected = true;
    wpSelect.append(opt);
  }

  const uploadWpBtn = button(t('wallpaper_upload'), () => wallpaperInput.click(), 'action');
  wpWrap.append(wpSelect, uploadWpBtn);
  wpRow.append(wpWrap);
  appearancePane.append(wpRow);

  const wpUrlRow = el('label', 'setting-row');
  wpUrlRow.append(el('span', '', t('wallpaper_url_label')));
  const wpUrlInput = el('input');
  wpUrlInput.type = 'text';
  wpUrlInput.name = 'theme-wp-url';
  wpUrlInput.value = currentWp && currentWp.startsWith('http') ? currentWp : '';
  wpUrlInput.placeholder = 'https://...';
  wpSelect.onchange = () => { wpUrlInput.value = wpSelect.value.startsWith('http') ? wpSelect.value : ''; };
  wpUrlRow.append(wpUrlInput);
  appearancePane.append(wpUrlRow);

  // Blur toggle
  const blurRow = el('label', 'setting-row');
  blurRow.append(el('span', '', t('blur')));
  const blurCheck = el('input');
  blurCheck.type = 'checkbox';
  blurCheck.name = 'theme-blur';
  blurCheck.checked = theme.blur !== false;
  blurRow.append(blurCheck);
  appearancePane.append(blurRow);

  const appFeedback = el('p', 'form-feedback'); appFeedback.setAttribute('role', 'status');
  const saveAppBtn = button(t('save_appearance'), async () => {
    const f = new FormData(form);
    const updatedTheme = readTheme(f);
    const edited = {
      ...config,
      site: {...config.site, accent: savedAccent(), background: siteBackground(updatedTheme)},
      theme: updatedTheme
    };
    try {
      if (await saveConfig(edited)){
        appFeedback.textContent = themeNote(config.theme) || t('appearance_saved');
      }
    } catch (err) {
      appFeedback.textContent = err.message;
    }
  }, 'action setting-row');
  appearancePane.append(saveAppBtn, appFeedback);

  // 2) General Pane
  const general = pane(form, 'general');
  field(general, t('field_title'), 'title', site.title, {required:true});
  field(general, t('field_host'), 'host', site.host);
  field(general, t('field_base_url'), 'baseUrl', site.baseUrl);
  field(general, t('field_timezone'), 'timezone', site.timezone);

  // 3) Header Logo Pane — one card, with extra options collapsed
  const headerLogoPane = pane(form, 'header_logo');
  const scheme = document.documentElement.dataset.scheme === 'dark' ? 'dark' : 'light';
  const sources = {light: logo.light || '', dark: logo.dark || ''};
  logoValues.light = () => sources.light;
  logoValues.dark = () => sources.dark;

  const card = el('div', 'logo-card');
  const preview = el('img', 'logo-card-preview');
  preview.alt = '';
  const currentSrc = () => resolveBrandUrl(sources[scheme] || sources.light || sources.dark) || '/brand/icon.svg';
  const refreshPreview = () => {
    const src = currentSrc();
    if (preview.getAttribute('src') !== src) preview.src = src;
  };
  refreshPreview();

  const mainUrl = el('input', 'logo-url logo-card-url');
  mainUrl.type = 'text';
  mainUrl.placeholder = 'https://...';
  mainUrl.setAttribute('aria-label', t('logo_url'));
  const syncMainUrl = () => {
    const cur = sources[scheme] || sources.light || sources.dark || '';
    mainUrl.value = cur.startsWith('brand:') ? '' : cur;
  };
  syncMainUrl();
  mainUrl.oninput = () => {
    const v = mainUrl.value.trim();
    sources[scheme] = v;
    const other = scheme === 'light' ? 'dark' : 'light';
    if (!sources[other]) sources[other] = v;
    refreshPreview();
  };

  const uploadBtn = button(t('logo_upload_url'), () => {
    brandInput.dataset.target = 'logo-' + scheme;
    brandInput.click();
  }, 'action');
  uploadBtn.setAttribute('aria-label', t('logo_upload_url'));
  const removeBtn = button(t('logo_remove'), () => {
    sources.light = '';
    sources.dark = '';
    mainUrl.value = '';
    refreshPreview();
    if (lightUrl) lightUrl.value = '';
    if (darkUrl) darkUrl.value = '';
  }, 'action destructive');
  removeBtn.setAttribute('aria-label', t('logo_remove'));

  const logoActions = el('div', 'logo-card-actions');
  logoActions.append(uploadBtn, mainUrl, removeBtn);

  const replaceRow = el('label', 'logo-card-toggle');
  const replaceBox = el('input');
  replaceBox.type = 'checkbox';
  replaceBox.name = 'logo-replace-title';
  replaceBox.checked = logo.replaceTitle !== false;
  replaceRow.append(replaceBox, el('span', '', t('show_logo_instead')));

  const sizeRow = el('div', 'logo-card-size');
  sizeRow.append(el('span', '', t('logo_height')));
  const hInput = el('input');
  hInput.type = 'range'; hInput.min = '16'; hInput.max = '96'; hInput.name = 'logo-height';
  hInput.setAttribute('aria-label', t('logo_height'));
  hInput.value = logo.height || 32;
  let heightChanged = false;
  const hVal = el('span', '', hInput.value + 'px');
  hInput.oninput = () => { heightChanged = true; setText(hVal, hInput.value + 'px'); };
  sizeRow.append(hInput, hVal);

  let lightUrl, darkUrl;
  const variantRow = (key, label) => {
    const row = el('div', 'setting-row brand-setting-row');
    const actionsSpan = el('div', 'sheet-actions');
    const thumb = el('img', 'brand-preview-thumb');
    thumb.alt = '';
    thumb.src = resolveBrandUrl(sources[key]) || '/brand/icon.svg';
    const up = button(t('wallpaper_upload'), () => {
      brandInput.dataset.target = 'logo-' + key;
      brandInput.click();
    }, 'action');
    up.setAttribute('aria-label', t('upload_named', {name:label}));
    const url = el('input', 'logo-url');
    url.type = 'text';
    url.placeholder = 'https://...';
    url.setAttribute('aria-label', t('url_named', {name:label}));
    url.value = (sources[key] || '').startsWith('brand:') ? '' : (sources[key] || '');
    url.oninput = () => { sources[key] = url.value.trim(); refreshPreview(); syncMainUrl(); };
    const rm = button(t('delete'), () => {
      sources[key] = '';
      url.value = '';
      thumb.src = '/brand/icon.svg';
      refreshPreview();
      syncMainUrl();
    }, 'action destructive');
    rm.setAttribute('aria-label', t('remove_label', {name:label}));
    actionsSpan.append(thumb, url, up, rm);
    row.append(el('span', '', label), actionsSpan);
    return {row, url};
  };
  const light = variantRow('light', t('logo_light'));
  const dark = variantRow('dark', t('logo_dark'));
  lightUrl = light.url;
  darkUrl = dark.url;

  const alignRow = el('div', 'setting-row');
  alignRow.append(el('span', '', t('logo_align')));
  const alignSelect = el('select');
  alignSelect.name = 'logo-align';
  alignSelect.setAttribute('aria-label', t('logo_alignment'));
  for (const [v, tName] of [['left', t('align_left')], ['center', t('align_center')]]){
    const opt = el('option', '', tName); opt.value = v; if (logo.align === v) opt.selected = true;
    alignSelect.append(opt);
  }
  alignRow.append(alignSelect);

  const moreInner = el('div', 'logo-more-body');
  moreInner.append(light.row, dark.row);
  const hideMark = field(moreInner, t('hide_logo_mark'), 'hide-logo-mark',
    store.get('beacon-hide-mark') === 'true', {type:'checkbox'});
  hideMark.onchange = () => {
    store.set('beacon-hide-mark', String(hideMark.checked));
    applyBrandingToHeader();
  };
  moreInner.append(alignRow);

  const more = el('details', 'logo-more');
  const summary = el('summary', '', t('logo_more'));
  more.append(summary, moreInner);

  card.append(preview, logoActions, replaceRow, sizeRow, more);
  headerLogoPane.append(card);

  // 4) Branding Icons Pane
  const brandingPane = pane(form, 'branding_icons');
  const brandItems = [
    {key: 'icon-512.png', label: t('app_icon_formats'), names: ['icon-512.png', 'icon.svg', 'icon-192.png', 'apple-touch-icon.png', 'favicon.ico']},
    {key: 'wordmark-dark.svg', label: t('wordmark_dark'), names: ['wordmark-dark.svg', 'wordmark-dark.png']},
    {key: 'wordmark-light.svg', label: t('wordmark_light'), names: ['wordmark-light.svg', 'wordmark-light.png']}
  ];
  for (const item of brandItems){
    const row = el('div', 'setting-row brand-setting-row');
    const labelSpan = el('span', '', item.label);
    const actionsSpan = el('div', 'sheet-actions');
    const hasOverride = item.names.some(n => brandingOverrides.includes(n));
    const previewImg = el('img', 'brand-preview-thumb');
    previewImg.alt = '';
    const current = item.names.find(n => brandingOverrides.includes(n));
    if (current) previewImg.src = `/brand/${current}?t=${Date.now()}`;
    else if (item.key.startsWith('icon')) previewImg.src = '/icons/app-icon.svg';
    else previewImg.hidden = true;
    
    const uploadBtn = button(t('wallpaper_upload'), () => {
      brandInput.dataset.target = item.key;
      brandInput.click();
    }, 'action');
    
    const resetBtn = button(t('reset'), async () => {
      if (saving || !mayEditConfig()) return;
      saving = true;
      resetBtn.disabled = true;
      try {
        for (const n of item.names.filter(n => brandingOverrides.includes(n))){
          await api('/api/branding/' + n, 'DELETE');
        }
      } catch (error) { toast(error.message); }
      finally {
        saving = false;
        resetBtn.disabled = false;
      }
      await refreshBrandingAssets();
      await settings(false);
      $('#settings-title')?.focus();
    }, 'action destructive');
    uploadBtn.setAttribute('aria-label', t('upload_named', {name:item.label}));
    resetBtn.setAttribute('aria-label', t('reset_named', {name:item.label}));
    resetBtn.hidden = !hasOverride;

    actionsSpan.append(previewImg, uploadBtn, resetBtn);
    row.append(labelSpan, actionsSpan);
    brandingPane.append(row);
  }

  // 5) Weather Pane
  const weather = pane(form, 'weather');
  const enabled = field(weather, t('show_weather'), 'weather', !!site.weather, {type:'checkbox'});
  const weatherFields = [
    field(weather, t('field_place'), 'place', site.weather?.place),
    field(weather, t('field_latitude'), 'lat', site.weather?.lat ?? '', {type:'number'}),
    field(weather, t('field_longitude'), 'lon', site.weather?.lon ?? '', {type:'number'}),
    field(weather, t('field_units'), 'units', site.weather?.units || 'celsius', {choices:[['celsius',t('unit_celsius')],['fahrenheit',t('unit_fahrenheit')]]})
  ];
  const toggleWeather = () => {
    for (const control of weatherFields) control.disabled = !enabled.checked;
    for (const control of weatherFields.slice(0, 3)) control.required = enabled.checked;
  };
  enabled.onchange = toggleWeather; toggleWeather();

  // 6) Disks Pane
  const disks = pane(form, 'disks');
  const addDisk = button(t('add_disk'), () => diskFields({label:'', path:''}).querySelector('input').focus(), 'action setting-row');
  const diskFields = disk => {
    const row = el('div', 'disk-fields');
    field(row, t('field_label'), 'disk-label', disk.label, {required:true});
    field(row, t('container_path'), 'disk-path', disk.path, {required:true});
    row.append(button(t('remove_disk'), () => { row.remove(); addDisk.focus(); }, 'action destructive setting-row'));
    disks.insertBefore(row, addDisk);
    return row;
  };
  disks.append(addDisk);
  for (const disk of site.disks) diskFields(disk);

  const feedback = el('p', 'form-feedback'); feedback.setAttribute('role', 'status');
  const save = button(t('save_settings'), () => form.requestSubmit(), 'action');
  const actions = el('div', 'sheet-actions'); actions.append(save);
  form.append(actions, feedback); body.append(form);

  form.onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(form);
    const editedTheme = readTheme(f);
    const edited = {
      site:{...site, background: siteBackground(editedTheme)},
      sections:config.sections,
      widgets:config.widgets,
      theme: editedTheme,
      branding: {
        logo: {
          light: logoValues.light(),
          dark: logoValues.dark(),
          height: heightChanged ? Number(hInput.value) : logo.height,
          align: f.get('logo-align') || logo.align || 'left',
          replaceTitle: f.get('logo-replace-title') === 'on'
        }
      }
    };
    edited.site.accent = savedAccent();
    for (const k of ['title','host','baseUrl','timezone']) edited.site[k] = f.get(k).trim();
    edited.site.weather = enabled.checked ?
      {place:f.get('place').trim(), lat:Number(f.get('lat')), lon:Number(f.get('lon')), units:f.get('units')} : null;
    edited.site.disks = f.getAll('disk-label').map((label, index) => ({label:label.trim(), path:f.getAll('disk-path')[index].trim()}));
    
    save.disabled = true;
    try {
      if (await saveConfig(edited)){
        feedback.textContent = t('settings_saved');
        applyBrandingToHeader();
      }
    }
    catch (error) { feedback.textContent = error.message; }
    finally { save.disabled = false; }
  };

  pane(body, 'import').append(button(t('import_config_picker'), () => chooseImport('config'), 'action setting-row'));
  exportLinks(pane(body, 'export'), '/api/config/export', t('export'));

  const notesSettings = pane(body, 'notes');
  notesSettings.append(button(t('import_snippets_picker'), () => chooseImport('snippets'), 'action setting-row'));
  exportLinks(notesSettings, '/api/snippets/export', t('export_snippets'));

  pane(body, 'backups').append(button(t('restore_backup_picker'), showBackups, 'action setting-row'));
  pane(body, 'about').append(el('p', 'setting-row', t('about_beacon')));
}


async function refreshBrandingAssets(){
  await loadBrandingList();
  brandVersion = Date.now();
  brokenLogos.clear();
  applyTheme(config);
}

brandInput.onchange = async () => {
  const file = brandInput.files[0];
  const targetKey = brandInput.dataset.target;
  brandInput.value = '';
  if (!file || !targetKey || !mayEditConfig() || saving) return;
  
  const original = config;
  const ext = file.name.split('.').pop().toLowerCase();
  const isLogo = targetKey === 'logo-light' || targetKey === 'logo-dark';
  let apiName = targetKey;
  if (isLogo && ['svg', 'png', 'webp'].includes(ext)) apiName += '.' + ext;
  else if (targetKey.startsWith('wordmark-') && ext === 'png') apiName = targetKey.replace('.svg', '.png');
  else if (targetKey === 'icon-512.png' && ext === 'svg') apiName = 'icon.svg';
  else if (targetKey === 'icon-512.png' && ext === 'ico') apiName = 'favicon.ico';
  const mime = {svg:'image/svg+xml', png:'image/png', webp:'image/webp', ico:'image/x-icon'}[ext] || 'application/octet-stream';

  try {
    await api(`/api/branding/${apiName}`, 'POST', file, mime);
    if (isLogo){
      const key = targetKey === 'logo-light' ? 'light' : 'dark';
      if (original !== config || saving) throw new Error(t('image_already_uploaded'));
      if (!await saveConfig({...original, branding:{logo:{...original.branding.logo, [key]:'brand:' + targetKey}}})) return;
    }
    await refreshBrandingAssets();
    await settings(false);
    if (!$('#settings').hidden) $('#settings-title').focus();
    toast(t('branding_updated'));
  } catch (err) {
    if (err.status !== 412) alert(err.message);
  }
};

wallpaperInput.onchange = async () => {
  const file = wallpaperInput.files[0];
  wallpaperInput.value = '';
  if (!file || !mayEditConfig() || saving) return;
  const original = config;
  const ext = file.name.split('.').pop().toLowerCase().replace(/^jpeg$/, 'jpg');
  if (!['png', 'jpg', 'webp'].includes(ext)) return alert(t('wallpaper_format'));
  const apiName = 'wallpaper.' + ext;
  const mime = ext === 'jpg' ? 'image/jpeg' : `image/${ext}`;
  try {
    await api(`/api/branding/${apiName}`, 'POST', file, mime);
    if (original !== config || saving) throw new Error(t('image_already_uploaded'));
    if (!await saveConfig({...original, theme:{...original.theme, wallpaper:'brand:wallpaper'}})) return;
    await refreshBrandingAssets();
    await settings(false);
    if (!$('#settings').hidden) $('#settings-title').focus();
    toast(t('wallpaper_updated'));
  } catch (err) {
    if (err.status !== 412) alert(err.message);
  }
};

function showSettings(open){
  if (!config) return Promise.resolve();
  if (open && (draft || draftSnippets)){
    toast(t('finish_editing'));
    return Promise.resolve();
  }
  document.body.classList.toggle('settings-open', open);
  $('#settings').hidden = !open;
  $('#settings-nav').hidden = !open;
  paintNavigation();
  previewTheme = '';
  previewAccent = undefined;
  applyTheme(config);
  paintSubtitle();
  toTop();
  if (!open){
    settingsRun++;
    $('#open-settings')?.focus({preventScroll:true});
    return Promise.resolve();
  }
  return Promise.resolve(settings()).then(() => {
    $('#settings-title')?.focus({preventScroll:true});
  });
}
$('#open-settings').onclick = () => showSettings(true);
$('#back-settings').onclick = () => showSettings(false);

async function replaceConfig(job, errorNode){
  if (saving || !canEdit || offline) return;
  saving = true;
  const controls = [...sheet.querySelectorAll('button:not(:disabled)')];
  for (const control of controls) control.disabled = true;
  errorNode.textContent = '';
  try {
    applyConfig(await job());
    setConfigError('');      // the server just wrote a valid file
    if (sheet.open) sheet.close();
    if (document.body.classList.contains('settings-open')){
      settings(); $('#settings-title')?.focus();
    }
    poll();
    fetchWidgetRemoteData();
    return true;
  } catch (error) { errorNode.textContent = error.message; }
  finally {
    saving = false;
    for (const control of controls) control.disabled = false;
  }
}

function sheetMessage(){
  const message = el('p', 'form-feedback');
  message.setAttribute('role', 'status');
  sheet.append(message);
  return message;
}

async function showBackups(){
  openSheet(t('restore_backup'));
  const group = el('div', 'setting-group');
  sheet.append(group);
  const message = sheetMessage();
  sheet.append(button(t('cancel'), () => sheet.close()));
  try {
    const names = await api('/api/config/backups');
    if (!names.length) message.textContent = t('no_backups');
    for (const name of names){
      const text = name.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)(\d{6})Z\.yaml$/, '$1-$2-$3T$4:$5:$6.$7Z');
      const date = new Date(text.slice(0, 23) + 'Z');
      const local = Number.isNaN(date.getTime()) ? name : localDateTime(date, {
        year:'numeric', month:'short', day:'numeric', hour:'numeric', minute:'2-digit',
        second:'2-digit', fractionalSecondDigits:3
      }, config.site.timezone || undefined, 'toLocaleString');
      group.append(button(local, () => {
        if (confirm(t('confirm_restore', {date:local})))
          replaceConfig(() => api('/api/config/restore', 'POST', {name}), message);
      }, 'action setting-row'));
    }
  } catch (error) { message.textContent = error.message; }
}


async function runSetup(choice){
  if (!mayEditConfig()) return false;
  if (saving) return false;
  saving = true;
  const buttons = [...sheet.querySelectorAll('button')];
  for (const control of buttons) control.disabled = true;
  try {
    try { await api('/api/setup', 'POST', {choice}); }
    catch (error) { if (error.status !== 409) throw error; }
    const [data, notes] = await Promise.all([api('/api/config'), api('/api/snippets')]);
    snippets = notes;
    applyConfig(data);
    if (sheet.open) sheet.close();
    goTab('home');
    poll();
    fetchWidgetRemoteData();
    return true;
  } catch (err) {
    setText(sheet.querySelector('.form-feedback'), err.message);
    return false;
  } finally {
    saving = false;
    for (const control of buttons) control.disabled = false;
  }
}

function welcome(){
  openSheet(t('welcome'));
  sheet.dataset.welcome = 'true';
  sheet.append(el('p', '', t('setup_prompt')));
  const group = el('div', 'setting-group'); sheet.append(group);
  sheetMessage();
  group.append(
    button(t('setup_sample'), () => runSetup('sample'), 'action setting-row'),
    button(t('setup_import'), () => chooseImport('config'), 'action setting-row'),
    button(t('setup_empty'), async () => {
      if (await runSetup('empty')){
        ($('#empty-add').offsetParent ? $('#empty-add') : $('#edit')).focus();
      }
    }, 'action setting-row'),
    button(t('cancel'), () => sheet.close(), 'action setting-row'));
}

sheet.addEventListener('cancel', e => {
  if (saving) e.preventDefault();
});
sheet.addEventListener('close', () => {
  if (sheet.open) return;
  delete sheet.dataset.welcome;
  const opener = sheetOpener;
  sheetOpener = null;
  if (document.activeElement !== document.body) return;
  const fallback = draft || draftSnippets ? $('#cancel-edit')
    : document.body.classList.contains('settings-open') ? $('#settings-title') : $('#main');
  if (opener?.isConnected && !opener.closest('[hidden]')) opener.focus({preventScroll:true});
  if (document.activeElement === document.body) fallback.focus({preventScroll:true});
});

function chooseImport(kind){
  fileInput.dataset.kind = kind;
  fileInput.click();
}

fileInput.onchange = async () => {
  const file = fileInput.files[0];
  const isSnippetImport = fileInput.dataset.kind === 'snippets';
  delete fileInput.dataset.kind;
  fileInput.value = '';
  if (!file || !canEdit || offline || saving || draft || draftSnippets) return;

  if (isSnippetImport){
    saving = true;
    try {
      if (file.size > 512 * 1024) throw new Error(t('file_size_limit'));
      const text = await file.text();
      const mime = /\.json$/i.test(file.name) ? 'application/json' : 'text/yaml';
      const res = await api('/api/snippets/import', 'POST', text, mime);
      snippets = res;
      render();
      if (sheet.open) sheet.close();
      toast(t('snippets_imported'));
    } catch (err) {
      if (err.status !== 412) alert(err.message);
    } finally { saving = false; }
    return;
  }

  if (!sheet.dataset.welcome){
    openSheet(t('import_config'));
    sheet.append(el('p', '', file.name));
    const message = sheetMessage();
    const actions = el('div', 'sheet-actions');
    actions.append(button(t('cancel'), () => sheet.close()), button(t('import'), () => importFile(file, message)));
    sheet.append(actions);
  } else {
    await importFile(file, sheet.querySelector('.form-feedback'));
  }
};

async function importFile(file, message){
  if (file.size > 512 * 1024){
    message.textContent = t('file_size_limit');
    return;
  }
  const mime = /\.json$/i.test(file.name) ? 'application/json' : 'text/yaml';
  if (await replaceConfig(async () => api('/api/config/import', 'POST', await file.text(), mime), message)){
    toast(t('config_imported'));
  }
}

async function copy(text){
  try {
    await navigator.clipboard.writeText(text);
    toast(t('copied'));
    return;
  } catch {} // Clipboard access can be missing or denied.
  const previous = document.activeElement;
  const area = el('textarea', 'clipboard-fallback');
  area.value = text;
  area.readOnly = true;
  const dialog = document.querySelector('dialog[open]');
  (dialog || document.body).append(area);
  area.focus({preventScroll:true});
  area.select();
  let copied = false;
  try { copied = document.execCommand('copy'); }
  catch {} finally {
    area.remove();
    previous?.focus({preventScroll:true});
  }
  toast(t(copied ? 'copied' : 'copy_failed'));
}

let toastTimer = 0;
function hideToast(){
  clearTimeout(toastTimer);
  $('#toast').classList.remove('show');
  $('#toast button')?.remove();
}
function toast(msg, ms = 2500, undo){
  const tEl = $('#toast');
  hideToast();
  tEl.replaceChildren(el('span', '', msg));
  if (undo) tEl.append(button(t('undo'), () => { hideToast(); undo(); }, 'toast-action'));
  tEl.classList.add('show');
  const arm = () => {
    toastTimer = setTimeout(() => { if (tEl.contains(document.activeElement)) arm(); else hideToast(); }, ms);
  };
  arm();
}

function localizeShell(){
  document.documentElement.lang = window.BEACON_I18N?.lang || 'en';
  for (const [selector, key] of Object.entries({
    '.skip':'skip_to_content', '.health-text':'checking', '#widgets-title':'widgets',
    '#empty-title':'empty_title', '#empty-add span':'add_tile', '#back-settings':'back_to_apps',
    '#settings-title':'settings', '#add-section':'add_section_short', '#add-widget':'add_widget_short',
    '#add-snippet':'add_note_short', '#cancel-edit':'cancel', '#save-edit':'done',
    '#theme-picker .label':'theme', '#palette-empty':'no_commands', '#page-subtitle':'home'
  })) setText($(selector), t(key));
  for (const b of $$('#nav button, #tabbar button')) setText(b.querySelector('span'), TITLES[b.dataset.tab]);
  for (const [selector, key] of Object.entries({
    '#nav':'pages', '#tabbar':'tabs', '#settings-nav':'settings_groups', '#q':'search_unified',
    '#edit':'action_edit', '#open-settings':'settings',
    '#mobile-palette':'shortcut_palette', '#done-bar':'editing', '#theme-picker':'theme',
    '#palette':'command_palette', '#palette-input':'search_commands', '#palette-list':'commands'
  })) $(selector).setAttribute('aria-label', t(key));
  for (const [selector, key] of Object.entries({
    '#palette-input':'palette_placeholder'
  })) if ($(selector)) $(selector).placeholder = t(key);
  const searchLabel = $('.header-search-label');
  if (searchLabel) setText(searchLabel, t('search'));
  const kbd = $('.header-search-kbd');
  if (kbd){
    const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');
    setText(kbd, mac ? '⌘K' : 'Ctrl+K');
    kbd.hidden = false;
  }
}

let needsSetup = false;

async function loadDashboard(){
  cachedStartup = false;
  const [cfg, notes, identity] = await Promise.allSettled([
    api('/api/config'), api('/api/snippets'), api('/api/me')
  ]);
  if (cfg.status !== 'fulfilled'){
    cachedStartup = !!config;
    throw cfg.reason;
  }
  canEdit = identity.status === 'fulfilled' && identity.value.canEdit === true;
  if (notes.status === 'fulfilled') snippets = notes.value;
  needsSetup = identity.status === 'fulfilled' && identity.value.needsSetup === true;
  setOffline(cachedStartup || identity.status === 'rejected' || notes.status === 'rejected');
  cachedStartup = offline;
  applyConfig(cfg.value);
  loadBrandingList();
  fetchWidgetRemoteData();
}

async function start(){
  $('#mobile-palette').addEventListener('click', openCommandPalette);
  $('#q')?.addEventListener('click', openCommandPalette);
  buildSwatches();
  localizeShell();
  try {
    await loadDashboard();
  } catch {
    setText($('#empty'), t('load_failed'));
    $('#empty').hidden = false;
    $('#open-settings').disabled = true;
    $('#mobile-palette').disabled = true;
    return;
  }
  if (validTab(hashTab()) && hashTab() !== tab) goTab(hashTab(), true);
  if (!location.hash) history.replaceState(history.state, '', '#' + tab);
  // Status reports file errors before the first-run chooser is shown.
  await poll();
  phone.addEventListener('change', layout);
  document.addEventListener('visibilitychange', () => { if (document.hidden) clearTimeout(pollTimer); else { paintStatus(); paintWidgets(); poll(); fetchWidgetRemoteData(); } });
  setInterval(() => { if (!document.hidden){ paintWidgets(); paintStatus(); } }, 5000);
  setInterval(() => { if (!document.hidden){ fetchWidgetRemoteData(); } }, 300000);
  setInterval(() => { if (!document.hidden && !draft && (config.widgets || []).some(w => w.type === 'clock' && w.options?.seconds)) paintWidgets(); }, 1000);
}
start();
if ('serviceWorker' in navigator && isSecureContext){
  if (!navigator.serviceWorker.controller){
    // The first page may finish its initial reads before the worker takes control.
    navigator.serviceWorker.addEventListener('controllerchange', async () => {
      const seeds = ['/api/config', '/api/snippets'].map(path => fetch(path, {cache:'no-store'}));
      await Promise.allSettled([...seeds, loadBrandingList()]);
      for (const img of $$('#brand-mark, .header-logo')) new Image().src = img.src;
    }, {once:true});
  }
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
})();
