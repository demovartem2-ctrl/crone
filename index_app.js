/* ---------- тема ---------- */
const DEFAULT_THEME = 'Сектор';
const PRESETS = {
  'Сектор': {g: '#a6f3d9', bg: '#10181e', menu: '#0e151a', art: '#a6f3d9'},
  'Аркада': {g: '#a49aff', bg: '#0e111c', menu: '#101424'},
  'Мята': {g: '#62efd1', bg: '#101e29', menu: '#0c161f'},
  'Классика': {g: '#00e701', bg: '#0f212e', menu: '#0b1822'},
  'Синий': {g: '#3b82f6', bg: '#0e1a2b', menu: '#0a1220'},
  'Фиолетовый': {g: '#a855f7', bg: '#1a1530', menu: '#120e24'},
  'Золото': {g: '#ffb703', bg: '#1c1a14', menu: '#13110c'},
  'Красный': {g: '#ff4d4d', bg: '#1f1417', menu: '#160d10'},
  'Графит': {g: '#e5e7eb', bg: '#17181c', menu: '#101114'}
};
let TH = Object.assign({sh: 40, art: null}, PRESETS[DEFAULT_THEME]);
try {
  const saved = JSON.parse(localStorage.getItem('theme') || '{}');
  for (const k of ['g', 'bg', 'menu']) if (/^#[0-9a-f]{6}$/i.test(saved[k])) TH[k] = saved[k];
  if (/^#[0-9a-f]{6}$/i.test(saved.art)) TH.art = saved.art;
  if (Number.isFinite(saved.sh)) TH.sh = Math.max(0, Math.min(100, saved.sh));
} catch (e) {}
const hx = c => { c = c.replace('#', ''); return [0, 2, 4].map(i => parseInt(c.substr(i, 2), 16)); };
const toHex = a => '#' + a.map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
const mix = (a, b, t) => { const x = hx(a), y = hx(b); return toHex(x.map((v, i) => v + (y[i] - v) * t)); };
function contrastInk(hex) {
  const rgb = hx(hex).map(n => { n /= 255; return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4; });
  const L = .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2];
  return L > .179 ? '#000000' : '#ffffff';
}
function applyTheme() {
  const r = document.documentElement.style;
  const set = (k, v) => r.setProperty(k, v);
  set('--ghi', mix(TH.g, '#ffffff', .28)); set('--g', TH.g); set('--g2', mix(TH.g, '#000000', .12)); set('--gsh', mix(TH.g, '#000000', .35));
  set('--btxt', contrastInk(TH.g)); set('--gglow', mix(TH.g, TH.bg, .5) + '99');
  set('--bg', TH.bg); set('--bg2', TH.menu);
  set('--p', mix(TH.bg, '#ffffff', .07)); set('--p2', mix(TH.bg, '#ffffff', .12)); set('--p3', mix(TH.bg, '#ffffff', .19));
  set('--line', mix(TH.bg, '#ffffff', .22)); set('--sh', TH.sh);
  const art = TH.art || TH.g;
  set('--art-base', mix(art, '#dad8ff', .18)); set('--art-edge', mix(art, '#f3f1ff', .55));
  set('--art-shade', mix(art, '#292447', .45)); set('--art-deep', mix(art, '#080b1a', .82));
  set('--art-halo', mix(art, mix(TH.bg,'#080b19',.52), .72)); set('--surface-low', mix(TH.bg, '#080b19', .65));
  const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = TH.menu;
  try { tg.setHeaderColor(TH.menu); tg.setBackgroundColor(TH.bg); } catch (e) {}
}
function saveTheme() { try { localStorage.setItem('theme', JSON.stringify(TH)); } catch (e) {} applyTheme(); }
applyTheme();

/* ---------- связь с сервером ---------- */
let CONN = 'ok', failN = 0, connTimer = 0, pingId = 0, actionRev = 0;
function setConn(st) {
  const d = $('#conn'), b = $('#banner'); if (!d) return;
  const was = CONN; CONN = st;
  d.className = 'dot ' + (st === 'ok' ? '' : st === 'wait' ? 'wait' : 'off');
  d.setAttribute('aria-label', {ok: 'Сервер на связи', wait: 'Связь нестабильна', off: 'Нет связи с сервером'}[st]);
  if (st === 'ok' && was !== 'ok') { clearTimeout(connTimer); b.textContent = 'Связь восстановлена'; b.className = 'banner on ok'; connTimer = setTimeout(() => b.classList.remove('on'), 1800); }
  else if (st !== 'ok') { clearTimeout(connTimer); b.textContent = st === 'wait' ? 'Связь нестабильна, переподключаюсь…' : 'Нет связи с сервером. Переподключаюсь…'; b.className = 'banner on'; }
}
async function pingNow() {
  if (!S.me) return false;
  const id = ++pingId, rev = actionRev;
  try {
    const p = await api('ping', {g: S.route}, 1);
    if (id !== pingId) return true;
    failN = 0; setConn('ok');
    if (!S.busy && rev === actionRev) setBal(p.balance, false);
    S.me.online = p.online; S.me.total = p.total;
    if (p.games) { S.me.games = p.games; paintOnline(); }
    renderLive();
    if (JSON.stringify(p.feed || []) !== JSON.stringify(S.me.feed || [])) {
      S.me.feed = p.feed || []; const fe = $('#feed'); if (fe) fe.innerHTML = feedHTML();
    }
    return true;
  } catch (e) {
    if (id !== pingId) return false;
    if (e.code === 'auth') { fatal(INIT ? 'Сессия Telegram истекла. Закрой и заново открой игру.' : 'Сессия браузера истекла. Для входа в аккаунт Telegram запроси новую ссылку через /web.', false); return false; }
    if (e.code === 'banned') { fatal(ERR.banned, false); return false; }
    failN++; setConn(failN > 1 ? 'off' : 'wait'); return false;
  }
}
addEventListener('online', pingNow); addEventListener('offline', () => setConn('off'));
document.addEventListener('visibilitychange', () => { if (!document.hidden && S.me) pingNow(); });
(function loop() {
  setTimeout(async () => { if (S.me && !document.hidden && !S.busy) await pingNow(); loop(); }, CONN === 'ok' ? 20000 : 4000);
})();

/* ---------- состояние ---------- */
const S = {me: null, cfg: null, bal: 0, bet: 100, route: 'lobby', busy: false, wrot: 0, uprot: 0, upbp: 5000, mdiff: 3};
let balAnim = 0;
function setBal(n, anim = true) {
  const el = $('#bal'), from = S.bal; S.bal = n;
  document.querySelectorAll('[data-balance]').forEach(x => { x.textContent = fmt(n); });
  cancelAnimationFrame(balAnim);
  if (from !== n) { const b = $('#balbox'); b.classList.remove('up', 'dn'); void b.offsetWidth; b.classList.add(n > from ? 'up' : 'dn'); }
  if (!anim || from === n) { el.textContent = fmt(n); return; }
  const t0 = performance.now(), dur = 600;
  const step = t => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3); el.textContent = fmt(Math.round(from + (n - from) * e)); if (k < 1) balAnim = requestAnimationFrame(step); };
  balAnim = requestAnimationFrame(step);
}
async function guard(fn) {
  if (S.busy) return;
  S.busy = true; actionRev++;
  try { return await fn(); } catch (e) { toast(e.message || ERR.server); if (e.code === 'net' || e.code === 'server') setTimeout(pingNow, 800); }
  finally { S.busy = false; }
}
const GAMES = [
  {k: 'mines', t: 'Мины', s: 'Открывай клетки', ac: '#56c6a9'},
  {k: 'fish', t: 'Рыбалка', s: 'Лови рыбу', ac: '#598ff5'},
  {k: 'wheel', t: 'Колесо', s: 'Вращай колесо', ac: '#a97af3'},
  {k: 'upgrader', t: 'Апгрейдер', s: 'Выбери шанс', ac: '#ed9f6b'},
  {k: 'basket', t: 'Баскетбол', s: 'Бросок в кольцо', ac: '#ec826b'},
  {k: 'football', t: 'Футбол', s: 'Удар по воротам', ac: '#68c996'},
  {k: 'rocket', t: 'Ракета', s: 'Забери до краша'},
  {k: 'dice', t: 'Кости', s: 'Бросок кубика', ac: '#df82dc'}
];
/* ---------- art direction: polished, themeable vector glyphs ---------- */
let artSerial = 0;
const ART_MOTIFS = {
  mines: `<path d="M47 25l9-10 11 5-7 13z" fill="@metal"/><circle cx="46" cy="49" r="24" fill="@main" stroke="@edge" stroke-width="1.5"/><path d="M27 44a20 20 0 0 1 17-15" stroke="#fff" stroke-opacity=".60" stroke-width="2.5" stroke-linecap="round" fill="none"/><path d="M61 18q3-10 12-10" fill="none" stroke="@bright" stroke-width="2.8" stroke-linecap="round"/><path d="M74 3v10m-5-5h10" stroke="#ffdfad" stroke-width="2.2" stroke-linecap="round"/><path d="m61 59 7-8h14l7 8-14 16Z" fill="@metal" stroke="#e9e9ff" stroke-opacity=".65"/><path d="M61 59h28m-21-8 7 24 7-24" stroke="@deep" stroke-width="1.2" fill="none"/>`,
  fish: `<path d="M24 50c-6-10-10-11-15-12l5 13-5 13c6-1 12-5 17-10" fill="@metal"/><path d="M47 35c1-8 8-13 18-12l-3 15m-4 18c-2 10-10 15-17 16l2-13" fill="@metal"/><path d="M21 51c18-21 45-29 63-14 10 8 6 22-4 25-16 5-40 1-59-11Z" fill="@main" stroke="@edge" stroke-width="1.5"/><path d="M28 52c18 4 41 12 60-3-2 13-13 16-25 16-15-1-26-6-35-13Z" fill="#fff" opacity=".45"/><path d="M58 39q-8 9 2 17m16-2q5 1 9-2" stroke="@deep" stroke-width="1.6" stroke-linecap="round" fill="none"/><circle cx="77" cy="42" r="3.4" fill="@deep"/><circle cx="78" cy="41" r="1" fill="white"/><path d="M15 74q8-5 16 0t16 0 16 0 16 0" fill="none" stroke="@edge" stroke-width="2" stroke-linecap="round" opacity=".75"/>`,
  wheel: `<circle cx="50" cy="50" r="32" fill="@metal"/><circle cx="50" cy="50" r="27" fill="@deep"/><path d="M50 50V23a27 27 0 0 1 23.4 13.5L50 50l23.4 13.5A27 27 0 0 1 50 77V50L26.6 63.5a27 27 0 0 1 0-27Z" fill="@main"/><path d="M50 23v54M26.6 36.5l46.8 27m0-27-46.8 27" stroke="#fff" stroke-opacity=".31"/><circle cx="50" cy="50" r="10" fill="@metal" stroke="@bright" stroke-width="1.3"/><path d="m50 44 2 4 5 .4-3.6 3.2.9 5-4.3-2.6-4.3 2.6.9-5-3.6-3.2 5-.4Z" fill="@deep"/><path d="M41 14h18l-9 13Z" fill="#ffdcad" stroke="#fff1d2" stroke-width="1.25"/>`,
  upgrader: `<ellipse cx="50" cy="71" rx="33" ry="9" fill="@deep" stroke="@edge" stroke-width="1.2"/><ellipse cx="50" cy="67" rx="29" ry="7" fill="@metal"/><path d="M50 19 77 44H63v20H37V44H23Z" fill="@main" stroke="@bright" stroke-width="1.5" stroke-linejoin="round"/><path d="m50 25-19 17h10v13" fill="none" stroke="#fff" stroke-opacity=".55" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M17 51v10m-5-5h10m62-22v10m-5-5h10M43 14h14" stroke="@edge" stroke-width="2.3" stroke-linecap="round"/>`,
  basket: `<path d="M54 23h29v19H54Z" fill="@deep" stroke="@edge" stroke-width="1.7" stroke-linejoin="round"/><path d="M62 29h14v8H62Z" fill="none" stroke="@bright" stroke-opacity=".65"/><path d="M57 42l5 20h12l6-20m-20 1 13 19m6-19L63 62m-2-9h16" fill="none" stroke="@bright" stroke-opacity=".75" stroke-width="1.6"/><ellipse cx="68" cy="42" rx="15" ry="4" stroke="@edge" stroke-width="2.7" fill="@deep"/><circle cx="38" cy="55" r="23" fill="@main" stroke="@bright" stroke-width="1.4"/><path d="M16 53q21-2 43 12M31 34q11 13 7 44m12-43q-2 21-28 37m35-28q-13 16-6 28" fill="none" stroke="@deep" stroke-width="2" stroke-linecap="round"/><path d="M22 46a17 17 0 0 1 11-7" fill="none" stroke="#fff" stroke-opacity=".55" stroke-width="2" stroke-linecap="round"/>`,
  football: `<path d="M45 32h32l10 11v23H45Zm32 0v32M50 42h35M50 51h35M50 60h35m-27-23v29m9-31v31" fill="none" stroke="@edge" stroke-opacity=".62" stroke-width="1.2"/><path d="M45 66V33h32l10 11v22" fill="none" stroke="@bright" stroke-width="2" stroke-linejoin="round"/><circle cx="39" cy="54" r="23" fill="@metal" stroke="@bright" stroke-width="1.4"/><path d="m39 44 9 6-3 10H33l-3-10ZM17 55l7 3 2 10-3 2m16-39-5 6-10 2m30-3 1 8 7 6m-2 13-10 4-2 8-8 2m-13-5 3-5-4-7" fill="@deep" stroke="@deep" stroke-width="1.8" stroke-linejoin="round"/><path d="m34 37 5 7m16 0-7 6m-3 10 5 7m-17-7-3 7m0-17-6 8" fill="none" stroke="@deep" stroke-opacity=".6" stroke-width="1.5"/>`,
  rocket: `<path d="M42 54c-10-2-19 3-23 13l16-5 2 14c9-5 13-11 13-20" fill="@main" stroke="@edge" stroke-width="1.5"/><path d="M37 59q-13 3-17 18c7 0 13-4 18-11m-9 4-12 11" fill="none" stroke="#ffd6a2" stroke-width="2.7" stroke-linecap="round"/><path d="M34 52c4-17 21-30 47-35-2 20-12 41-34 47Z" fill="@metal" stroke="@bright" stroke-width="1.5"/><path d="M67 21l11 12c2-6 2-10 3-16-5 1-9 2-14 4Z" fill="@main" stroke="@edge" stroke-width="1.1"/><circle cx="58" cy="40" r="7" fill="@deep" stroke="@edge" stroke-width="2.3"/><circle cx="56" cy="38" r="1.5" fill="@bright"/><path d="M65 64h12m-6-6v12M29 24h9m-4.5-4.5v9" stroke="@edge" stroke-width="2" stroke-linecap="round"/>`,
  dice: `<g transform="rotate(-17 37 44)"><rect x="18" y="27" width="37" height="39" rx="9" fill="@main" stroke="@edge" stroke-width="1.5"/><path d="M24 37q0-5 6-5h16" stroke="#fff" opacity=".58" stroke-width="1.8" fill="none" stroke-linecap="round"/><path d="M28 38h.05m0 16h.05m16-16h.05m0 16h.05" stroke="@deep" stroke-width="5" stroke-linecap="round"/></g><g transform="rotate(16 64 58)"><rect x="47" y="40" width="36" height="39" rx="9" fill="@metal" stroke="@bright" stroke-width="1.5"/><path d="M53 51q0-6 6-6h14" stroke="white" opacity=".62" stroke-width="1.8" fill="none" stroke-linecap="round"/><path d="M56 52h.05m8 7h.05m8 8h.05" stroke="@deep" stroke-width="5.1" stroke-linecap="round"/></g>`
};
function gameArt(k) {
  if (!Object.hasOwn(ART_MOTIFS, k)) return '';
  const id = `art${++artSerial}`;
  const vars = {main:`url(#${id}a)`, metal:`url(#${id}b)`, edge:'var(--art-edge)', bright:'#f4f4ff', deep:'var(--art-deep)'};
  const d = ART_MOTIFS[k].replace(/@(main|metal|edge|bright|deep)/g, (_, key)=>vars[key]);
  return `<svg class="game-art" width="104" height="94" viewBox="0 0 104 94" aria-hidden="true"><defs><linearGradient id="${id}a" x2=".8" y2="1"><stop stop-color="var(--art-edge)"/><stop offset=".52" stop-color="var(--art-base)"/><stop offset="1" stop-color="var(--art-shade)"/></linearGradient><linearGradient id="${id}b" x2=".8" y2="1"><stop stop-color="#f9f8ff"/><stop offset=".53" stop-color="var(--art-edge)"/><stop offset="1" stop-color="var(--art-shade)"/></linearGradient></defs><ellipse cx="52" cy="82" rx="33" ry="5" fill="#060812" opacity=".56"/><path d="M12 30h7m-3.5-3.5v7m72 29h6m-3-3v6" stroke="var(--art-edge)" opacity=".55" stroke-width="1.6" stroke-linecap="round"/>${d}</svg>`;
}

const TITLES = Object.fromEntries(GAMES.map(g => [g.k, g.t]));

/* ---------- навигация ---------- */
const TABS = [['lobby', 'Игры', I.home], ['top', 'Рейтинг', I.top], ['bonus', 'Бонусы', I.gift], ['profile', 'Профиль', I.user]];
function drawNav() {
  const nav = $('#nav');
  if (!nav.children.length) nav.innerHTML = TABS.map(([k, title, icon]) =>
    `<button data-go="${k}"><span class="nav-icon" aria-hidden="true">${icon}</span><span>${title}</span>${k === 'bonus' ? '<i class="nb" aria-hidden="true" hidden></i>' : ''}</button>`).join('');
  const base = TABS.some(([k]) => k === S.route) ? S.route : 'lobby';
  for (const b of nav.children) {
    const active = b.dataset.go === base;
    b.classList.toggle('on', active);
    if (active) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  }
  const ready = Boolean(S.me && S.me.daily && S.me.daily.left <= 0);
  const bonus = nav.querySelector('[data-go="bonus"]');
  bonus.querySelector('.nb').hidden = !ready;
  bonus.setAttribute('aria-label', ready ? 'Бонусы: ежедневный бонус доступен' : 'Бонусы');
}
const pageHead = (title, sub) => `<div class="page-head"><h1>${title}</h1><p>${sub}</p></div>`;
let navPing = 0;
function go(r) {
  if (S.busy) return; // Перерисовка прервала бы сцену и обработку уже принятой ставки.
  if (S.route === 'rocket') rocketStop();
  if (Object.hasOwn(TITLES,r)) { sectorLast = r; sectorSave(); }
  S.route = r; drawNav(); sfx.click();
  const m = $('#main'); m.scrollTop = 0; m.classList.remove('in'); void m.offsetWidth; m.classList.add('in');
  clearTimeout(navPing); navPing = setTimeout(pingNow, 180);
  ({lobby: vLobby, top: vTop, bonus: vBonus, profile: vProfile, mines: vMines, wheel: vWheel, upgrader: vUpg, fish: vFish, rocket: vRocket,
    basket: () => vInstant('basket'), football: () => vInstant('football'), dice: () => vInstant('dice')}[r] || vLobby)();
}
document.addEventListener('click', e => {
  const g = e.target.closest('[data-go]'); if (g) go(g.dataset.go);
});
const head = (k, sub) => `<div class="gh"><button class="back" data-go="lobby" aria-label="Вернуться к играм">${I.back}</button><div><h1>${TITLES[k]}</h1><small>${esc(sub)}</small></div><span class="gh-art" aria-hidden="true">${gameArt(k)}</span></div><details class="sector-rules"><summary>Как играть</summary><p>${SECTOR_TIPS[k]}</p></details>`;

/* ---------- ставка ---------- */
function betBox() {
  return `<div class="card"><div class="lbl"><span>Ставка</span><span class="num">Мин. ${S.cfg.min_bet}</span></div>
  <input class="inp num" id="bet" aria-label="Ставка" inputmode="numeric" autocomplete="off" maxlength="${String(S.cfg.max_amount).length}" value="${S.bet}">
  <div class="presets"><button data-b="min">Мин</button><button data-b="half">½</button><button data-b="x2">×2</button><button data-b="max">Макс</button></div></div>`;
}
function bindBet(onChange) {
  const inp = $('#bet'); if (!inp) return;
  const set = v => { v = Math.min(S.cfg.max_amount, Math.max(0, Math.floor(v))); S.bet = v; inp.value = v || ''; onChange && onChange(); };
  inp.oninput = () => { const clean = inp.value.replace(/[^0-9]/g, ''); if (clean !== inp.value) inp.value = clean; S.bet = Number(clean); onChange && onChange(); };
  document.querySelectorAll('[data-b]').forEach(b => b.onclick = () => {
    const t = b.dataset.b; sfx.click();
    set(t === 'min' ? S.cfg.min_bet : t === 'half' ? S.bet / 2 : t === 'x2' ? S.bet * 2 : S.bal);
  });
}
function getBet() {
  const b = S.bet;
  if (!b || b < S.cfg.min_bet) { toast('Минимальная ставка ' + S.cfg.min_bet); return 0; }
  if (!Number.isSafeInteger(b) || b > S.cfg.max_amount) { toast('Максимальная ставка ' + fmt(S.cfg.max_amount)); return 0; }
  if (b > S.bal) { toast(ERR.funds); return 0; }
  return b;
}
function result(win, text) {
  pushHist(TITLES[S.route] || S.route, win, text);
  const r = $('#res'); if (!r) return;
  r.className = 'res'; void r.offsetWidth;
  r.className += win ? ' w' : ' l'; r.innerHTML = `<i class="rf">${win ? I.ok : I.minus}</i>${esc(text)}`; floatNum(r, text, win);
  if (win) { sfx.win(); } else sfx.lose();
}

/* ---------- лента, история ---------- */
function feedHTML() {
  const f = S.me.feed || [], GN = {mines: 'Мины', wheel: 'Колесо', upgrader: 'Апгрейдер', fish: 'Рыбалка', basket: 'Баскетбол', football: 'Футбол', rocket: 'Ракета', dice: 'Кости', dart: 'Дартс', bowl: 'Боулинг', slot: 'Слоты'};
  if (!f.length) return '<div class="none">Пока нет записей.</div>';
  const one = f.map(w => `<span>${esc(w.n)} · ${esc(GN[w.g] || w.g)} <b>x${esc(w.m)}</b> <em>+${fmt(w.p)}</em></span>`).join('');
  return `<div class="trk" style="--d:${Math.max(18, f.length * 5)}s">${one}</div>`;
}
function renderLive() {
  const el = $('#live'); if (!el || !S.me) return;
  el.innerHTML = `<i class="pulse"></i><span class="on">Онлайн</span><b class="cnt num">${fmt(S.me.online)}</b><span class="sp"></span><span class="tot">Игроков <b class="num">${fmt(S.me.total)}</b></span>`;
}
let HIST = [];
function pushHist(g, win, text) {
  HIST.unshift({g, w: win, t: text}); HIST = HIST.slice(0, 20);
  saveLocal();
}

/* ---------- статистика, достижения, большие выигрыши (хранится на устройстве, отдельно для каждого аккаунта) ---------- */
const todayKey = () => { const d = new Date(); return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`; };
let ST = {day: todayKey(), pl: 0, games: 0, wins: 0, streak: 0, best: 0, total: 0}, ACH = {};
const LKEY = () => 'cron_' + (S.me ? S.me.user.id : 0);
function shiftDay() { if (ST.day !== todayKey()) Object.assign(ST, {day: todayKey(), pl: 0, games: 0, wins: 0}); }
function loadLocal() {
  ST = {day: todayKey(), pl: 0, games: 0, wins: 0, streak: 0, best: 0, total: 0}; ACH = {}; HIST = [];
  try {
    const d = JSON.parse(localStorage.getItem(LKEY()) || '{}');
    if (d.st) Object.assign(ST, d.st); if (d.ach) ACH = d.ach; if (d.hist) HIST = d.hist;
  } catch (e) {}
  shiftDay();
}
function saveLocal() { try { localStorage.setItem(LKEY(), JSON.stringify({st: ST, ach: ACH, hist: HIST})); } catch (e) {} }
const ACHS = [
  ['first', 'target', 'Первая победа', 'Выиграй любую игру', c => c.win],
  ['s3', 'flame', 'Горячая серия', '3 победы подряд', () => ST.streak >= 3],
  ['s7', 'bolt', 'Неудержимый', '7 побед подряд', () => ST.streak >= 7],
  ['x10', 'burst', 'Хит x10', 'Выиграй с иксом 10 и больше', c => c.mult >= 10],
  ['x100', 'crown', 'Джекпот', 'Выиграй с иксом 100 и больше', c => c.mult >= 100],
  ['g50', 'pad', 'Завсегдатай', 'Сыграй 50 игр', () => ST.total >= 50],
  ['g500', 'trophy', 'Легенда арены', 'Сыграй 500 игр', () => ST.total >= 500],
  ['gem10', 'gem', 'Сапёр', 'Открой 10 камней за одну игру', c => c.gems >= 10],
  ['rich', 'coins', 'Миллионер', 'Накопи 1 000 000 крон', () => S.bal >= 1e6]
];
function checkAch(ctx) {
  for (const a of ACHS) {
    if (ACH[a[0]] || !a[4](ctx)) continue;
    ACH[a[0]] = Date.now();
    setTimeout(() => { toast(IC.trophy + esc(a[2]) + ': ' + esc(a[3]), true); sfx.win(); confetti(30); }, 700);
  }
}
function rec(bet, payout, o = {}) {
  shiftDay();
  const net = payout - bet, win = net > 0, mult = bet ? payout / bet : 0;
  if (!o.counted) S.me.user.spent += bet;
  ST.games++; ST.total++; ST.pl += net;
  if (win) { ST.wins++; ST.streak++; ST.best = Math.max(ST.best, mult); } else if (net < 0) ST.streak = 0;
  checkAch({win, mult, gems: o.gems || 0});
  saveLocal();
  const big = win && mult >= 8 && net >= 500;
  if (big) bigWin(mult, net);
}
function overlay(html, ms) {
  const el = document.createElement('div'); el.className = 'bigw'; el.innerHTML = html;
  const close = () => { el.style.transition = 'opacity .3s'; el.style.opacity = 0; setTimeout(() => el.remove(), 300); };
  el.onclick = close; document.body.appendChild(el); setTimeout(close, ms);
  return el;
}
function bigWin(mult, net) {
  const t = mult >= 100 ? 'ДЖЕКПОТ' : mult >= 25 ? 'ОГРОМНЫЙ ВЫИГРЫШ' : 'БОЛЬШОЙ ВЫИГРЫШ';
  const el = overlay(`<div class="bwc"><div class="bwf">${smiley('cool')}</div><small>${t}</small><div class="bwx">x${mult >= 10 ? Math.round(mult) : mult.toFixed(1)}</div><div class="bwn num">+0</div><p>нажми, чтобы закрыть</p></div>`, 3400);
  const n = el.querySelector('.bwn'), t0 = performance.now();
  const step = t => { const k = Math.min(1, (t - t0) / 1300); n.textContent = '+' + fmt(Math.round(net * (1 - Math.pow(1 - k, 3)))); if (k < 1 && n.isConnected) requestAnimationFrame(step); };
  requestAnimationFrame(step);
  sfx.win(); confetti(mult >= 25 ? 160 : 110); setTimeout(() => confetti(60), 450);
  try { const x = innerWidth / 2, y = innerHeight * .4; shock(x, y, '#ffb703', 150); coinRain(x, y, mult >= 25 ? 40 : 22); } catch (e) {}
  try { tg.HapticFeedback.notificationOccurred('success'); } catch (e) {}
}
document.addEventListener('pointerdown', e => {
  const b = e.target.closest('.btn'); if (!b || b.disabled) return;
  const r = b.getBoundingClientRect(), d = Math.max(r.width, r.height) * 2, s = document.createElement('span');
  s.className = 'rip'; s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
  b.appendChild(s); setTimeout(() => s.remove(), 650);
});

/* ---------- лобби ---------- */
function onlTxt(n) { return n > 0 ? `${fmt(n)} в игре` : '0 в игре'; }
function paintOnline() {
  const g = (S.me && S.me.games) || {};
  document.querySelectorAll('[data-onl]').forEach(el => { const n = g[el.dataset.onl] || 0; el.classList.toggle('z', !n); el.lastChild.textContent = onlTxt(n); });
}
/* ---------- CRON / Сектор ---------- */
const SECTOR_MARK = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3.5 14.6 9l6.1.8-4.5 4.3 1.1 6-5.3-2.9-5.3 2.9 1.1-6-4.5-4.3L9.4 9Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>`;
const SECTOR_TIPS = {
  mines: 'Выбери число мин и открой клетку. После безопасного хода можно забрать выигрыш. Мина завершит раунд без выплаты.',
  fish: 'Забрось удочку: выплата зависит от улова. Не каждый улов принесёт кроны.',
  wheel: 'Запусти колесо. Сектор, на котором оно остановится, определит множитель выплаты.',
  upgrader: 'Задай шанс на успех. Чем ниже шанс, тем выше возможный множитель.',
  basket: 'Сделай бросок в кольцо. При попадании игра начислит выплату.',
  football: 'Ударь по воротам. Если забьёшь гол, получишь выплату.',
  rocket: 'После старта множитель растёт. Нажми «Забрать» до краша. Результат и момент выплаты определяет сервер.',
  dice: 'Брось кубик. Удачный результат приносит выплату.'
};
let sectorFav = [], sectorLast = '', sectorFilter = 'all';
const sectorStoreKey = () => 'cron_sector_' + S.me.user.id;
function sectorLoad() {
  sectorFav = []; sectorLast = ''; sectorFilter = 'all';
  try {
    const o = JSON.parse(localStorage.getItem(sectorStoreKey()) || '{}');
    if (Array.isArray(o.fav)) sectorFav = [...new Set(o.fav.filter(k => Object.hasOwn(TITLES,k)))];
    if (Object.hasOwn(TITLES,o.last)) sectorLast = o.last;
  } catch (_) {}
}
function sectorSave() { try { localStorage.setItem(sectorStoreKey(),JSON.stringify({fav:sectorFav,last:sectorLast})); } catch (_) {} }
const sectorPanel = `<svg class="sector-blueprint" viewBox="0 0 218 157" fill="none" aria-hidden="true"><defs><linearGradient id="sf" x1="0" x2="1" y1="0" y2="1" gradientUnits="objectBoundingBox"><stop stop-color="#e4faff"/><stop offset=".40" stop-color="#91decf"/><stop offset="1" stop-color="#397e76"/></linearGradient><pattern id="se-grid" width="13" height="13" patternUnits="userSpaceOnUse"><path d="M0 13V0h13" stroke="#b6fce9" stroke-opacity=".14" stroke-width=".8"/></pattern></defs><path d="M18 10H218V157H18Z" fill="url(#se-grid)"/><g stroke="#a8f4e0"><circle cx="145" cy="79" r="58" opacity=".17"/><circle cx="145" cy="79" r="43" opacity=".20" stroke-dasharray="3 4"/><path d="M145 14v130M80 79h130M42 131h33m-23 6h13m127-108h18m-9-9v18" opacity=".35"/><path d="m61 131 51-42m-35 45 37-31m-23 37 31-31" opacity=".60"/><path d="M111 107c-9 5-11 13-9 17 10-1 16-5 19-13" fill="#81e4b7" stroke="#a6ffc9"/><path d="M127 76c-12 0-23 6-29 17l19-3 5 4m28 0c-1 12-10 21-22 26l4-16-2-5" fill="#4c8f89" stroke-linejoin="round"/><path d="M112 98c3-10 9-22 21-34 11-11 25-16 41-17-2 17-11 32-21 41-9 9-21 15-33 19Z" fill="url(#sf)" stroke="#d7fff1" stroke-width="1.3"/><path d="M158 51c2 6 6 10 12 13m-53 26 12 11" stroke="#234752" stroke-opacity=".72"/><circle cx="145" cy="75" r="8" fill="#193e44" stroke="#f1fff5" stroke-width="1.5"/><path d="m142 77 5-6" stroke="#81e4cf" stroke-linecap="round"/></g><g fill="#a9e3d5" font-size="6" font-family="monospace" letter-spacing="1"><text x="184" y="137">R–08</text><text x="191" y="49">01</text></g></svg>`;
function sectorTiles() {
  const b = $('#sector-games'); if (!b) return;
  const games = GAMES.filter(x => sectorFilter === 'all' || sectorFav.includes(x.k));
  const online = S.me.games || {};
  b.innerHTML = games.map(x => {
    const n = GAMES.indexOf(x) + 1, starred = sectorFav.includes(x.k);
    return `<article class="sector-tile" style="--zone:${x.ac || '#93ead0'}"><button type="button" class="sector-game" data-go="${x.k}"><span class="sector-index">${String(n).padStart(2,'0')}</span><span class="sector-art">${gameArt(x.k)}</span><span class="sector-copy"><b>${x.t}</b><small>${x.s}</small></span><i class="sector-arrow" aria-hidden="true">↗</i></button><button type="button" class="sector-star" data-sector-star="${x.k}" aria-label="В избранном: ${x.t}" aria-pressed="${starred}">${SECTOR_MARK}</button><span class="sector-online ${online[x.k] ? '' : 'z'}" data-onl="${x.k}"><i></i>${onlTxt(online[x.k] || 0)}</span></article>`;
  }).join('') || `<div class="sector-empty"><b>Здесь будут любимые игры</b><p>Нажми звёздочку на карточке игры, чтобы добавить её сюда.</p><button class="btn s" type="button" data-sector-filter="all">Показать все игры</button></div>`;
  document.querySelectorAll('.sector-filters button').forEach(el => el.setAttribute('aria-pressed',String(sectorFilter === el.dataset.sectorFilter)));
  $('#sector-fav-count').textContent = sectorFav.length || '';
}
function vLobby() {
  const active = S.me.mines;
  const last = sectorLast && TITLES[sectorLast];
  $('#main').innerHTML = `
    <section class="sector-hero" aria-labelledby="lobby-title">
      ${sectorPanel}<div class="sector-hero-copy"><span class="sector-kicker"><i></i> ИГРОВОЙ ЗАЛ</span><h1 id="lobby-title">К старту</h1><p>«Ракета» · забери кроны до краша</p><button type="button" class="sector-launch" data-go="rocket">Открыть «Ракету» <span aria-hidden="true">↗</span></button></div>
    </section>
    <div class="sector-quick"><button type="button" data-go="${active ? 'mines' : last ? sectorLast : 'mines'}"><i aria-hidden="true">${I.home}</i><span><b>${active ? 'Продолжить «Мины»' : last ? last : 'Открыть «Мины»'}</b><small>${active ? 'Раунд в процессе' : last ? 'Последняя открытая игра' : 'Открывай клетки'}</small></span></button><button type="button" id="sector-bonus" data-go="bonus"><i aria-hidden="true">${I.gift}</i><span><b>Бонус</b><small>${S.me.daily.left <= 0 ? '+' + fmt(S.me.daily.reward) + ' крон доступно' : 'Следующий через ' + fmtLeft(S.me.daily.left)}</small></span></button></div>
    <div class="sector-heading"><div><span class="sector-kicker">КАТАЛОГ</span><h2>Игры</h2></div><div class="sector-filters" aria-label="Фильтр игр"><button type="button" data-sector-filter="all" aria-pressed="true">Все</button><button type="button" data-sector-filter="fav" aria-pressed="false">Избранное <span id="sector-fav-count"></span></button></div></div>
    <div id="sector-games" class="sector-games"></div>
    <div class="sector-heading sector-feed-head"><div><span class="sector-kicker">АКТИВНОСТЬ</span><h2>Лента выигрышей</h2></div></div>
    <div class="feed" id="feed" tabindex="0" aria-label="Лента крупных выигрышей">${feedHTML()}</div>
    <p class="note page-note">Кроны — виртуальная валюта. Без пополнений и вывода.</p>`;
  sectorTiles();
}
function sectorUpdateBonus() {
  const el = $('#sector-bonus small'); if (!el) return;
  const d = S.me.daily;
  el.textContent = d.left <= 0 ? '+' + fmt(d.reward) + ' крон доступно' : 'Следующий через ' + fmtLeft(d.left);
}
document.addEventListener('click', e => {
  const star = e.target.closest('[data-sector-star]'), filter = e.target.closest('[data-sector-filter]');
  if (star) {
    const k=star.dataset.sectorStar;
    if (sectorFav.includes(k)) sectorFav=sectorFav.filter(x=>x!==k); else sectorFav.push(k);
    sectorSave(); sectorTiles();
    ($('#sector-games [data-sector-star="' + k + '"]') || $('.sector-filters [data-sector-filter="fav"]'))?.focus({preventScroll:true});
  } else if (filter) {
    sectorFilter=filter.dataset.sectorFilter; sectorTiles();
    $('.sector-filters [aria-pressed="true"]')?.focus({preventScroll:true});
  }
});

function vBonus() {
  const ref = S.me.ref;
  $('#main').innerHTML = `${pageHead('Бонусы', 'Бесплатные способы получить кроны.')}
  <div class="card bonus-balance"><div class="lbl"><span>Твой баланс</span></div><div class="tb num"><span data-balance>${fmt(S.bal)}</span> <small>крон</small></div>
    <p class="note" style="margin:6px 0 0">Кроны — виртуальная валюта. Пополнять её можно бесплатно: бонусом, промокодом или приглашением друзей.</p></div>
  <div class="card daily" id="daily"></div>
  <div class="card"><div class="lbl"><span>Промокод</span></div>
    <div class="row"><input class="inp" id="pc2" aria-label="Промокод" autocapitalize="characters" autocomplete="off" placeholder="Введи код"><button class="btn g" style="width:auto" id="pgo2">Применить</button></div></div>
  ${ref ? `<div class="card"><div class="lbl"><span>Пригласить друга</span><span>${ref.count} приглашено</span></div>
    <p class="note" style="margin:0 0 10px">За каждого друга +${fmt(ref.bonus)} крон.</p><button class="btn" id="rcp2">Копировать ссылку</button></div>` : ''}
  <div class="card"><div class="lbl"><span>Закончились кроны?</span></div>
    <p class="note" style="margin:0 0 10px">Напиши в поддержку, если что-то пошло не так.</p><a class="btn" style="text-decoration:none" href="${esc(S.cfg.links.support)}">Поддержка</a></div>`;
  drawDaily();
  if (ref) $('#rcp2').onclick = () => copy(ref.link);
  $('#pgo2').onclick = () => guard(async () => {
    const code = $('#pc2').value.trim(); if (!code) return toast('Введи код');
    const r = await api('promo', {code});
    const M = {ok: '+' + fmt(r.reward) + ' крон', none: 'Такого кода нет', exhausted: 'Код закончился', used: 'Ты уже использовал этот код'};
    toast(M[r.status] || ERR.server);
    if (r.status === 'ok') { setBal(r.balance); sfx.win(); confetti(40); $('#pc2').value = ''; }
  });
}
let dailyUntil = 0;
function setDaily(d) { S.me.daily = d; dailyUntil = Date.now() + d.left * 1000; sectorUpdateBonus(); }
function fmtLeft(s) { const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h} ч ${m} мин` : `${Math.max(1, m)} мин`; }
function drawDaily() {
  const el = $('#daily'); if (!el) return; const d = S.me.daily, cf = S.cfg.daily || {base: 100, step: 50};
  const done = Math.min(d.streak, 7), ready = d.left <= 0, nxt = ready ? Math.min(d.streak + 1, 7) : 0;
  const week = Array.from({length: 7}, (_, i) => `<div class="dd ${i < done ? 'done' : i + 1 === nxt ? 'next' : ''}"><b>${i < done ? IC.check : 'День ' + (i + 1)}</b><small>+${cf.base + cf.step * i}</small></div>`).join('');
  el.innerHTML = ready
    ? `<div class="t"><b>Ежедневный бонус</b><small>+${fmt(d.reward)} крон · серия ${d.streak}</small></div><button class="btn g s" id="dclaim">Забрать</button><div class="dwk">${week}</div>`
    : `<div class="t"><b>Ежедневный бонус</b><small>Следующий через ${fmtLeft(d.left)} · серия ${d.streak}</small></div><div class="dwk">${week}</div>`;
  const b = $('#dclaim');
  if (b) b.onclick = () => guard(async () => {
    const r = await api('daily');
    if (r.status === 'ok') { setDaily({left: r.left, streak: r.streak, reward: r.next}); setBal(r.balance); sfx.win(); confetti(50); toast('+' + fmt(r.reward) + ' крон'); }
    else setDaily({...S.me.daily, left: r.left});
    drawDaily(); drawNav();
  });
}

/* ---------- топ ---------- */
const AVC = ['#00e701', '#3b82f6', '#a855f7', '#ffb703', '#ff7a1a', '#14b8a6', '#ec4899'], MEDAL = ['#ffb703', '#cfd8e3', '#cd7f32'];
function avHTML(name, cls, badge) {
  let h = 0; for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const l = /^ID\s/.test(name) ? '#' : (Array.from(name.replace(/^@/, ''))[0] || '?');
  return `<span class="av ${cls || ''}" style="--avatar:${AVC[h % AVC.length]}">${esc(l)}${badge || ''}</span>`;
}
let topRequest = 0;
async function vTop() {
  const id = ++topRequest;
  $('#main').innerHTML = `${pageHead('Рейтинг', 'Места игроков по количеству крон.')}<div id="tl"><div class="skel" style="margin:0"></div></div>`;
  try {
    const d = await api('top'); if (S.route !== 'top' || id !== topRequest) return;
    const T = (d.top || []).map((u, i) => Object.assign({}, u, {rank: u.rank || i + 1})), me = d.me || T.find(u => u.me) || null;
    if (!T.length) { $('#tl').innerHTML = `<div class="sumtop">${smiley('smile')}<div><b>Пока никого</b><small>Сыграй первым и займи верхнюю строчку</small></div></div>`; return; }
    const sum = me
      ? `<div class="sumtop">${smiley(me.rank <= 3 ? 'joy' : 'cool')}<div><b>Ты на ${me.rank} месте</b><small>${d.total ? 'из ' + d.total + ' · ' : ''}${fmt(me.balance)} крон</small></div></div>`
      : `<div class="sumtop">${smiley('smile')}<div><b>Тебя пока нет в таблице</b><small>Сыграй хотя бы раз, чтобы попасть в рейтинг</small></div></div>`;
    const pd = (u, n) => `<div class="pd p${n} ${u.me ? 'me' : ''}">${n === 1 ? `<span class="cr">${IC.crown}</span>` : ''}${avHTML(u.name, '', `<span class="md" style="background:${MEDAL[n - 1]}">${n}</span>`)}<div class="pn">${esc(u.name)}${u.me ? ' · ты' : ''}</div><div class="pb num">${fmt(u.balance)}</div></div>`;
    const row = u => `<div class="trow ${u.me ? 'me' : ''}"><span class="rk">${u.rank}</span>${avHTML(u.name, 's')}<span class="tn">${esc(u.name)}${u.me ? ' (ты)' : ''}</span><span class="tb num">${fmt(u.balance)}</span></div>`;
    const pod = T.length >= 3;
    const rest = pod ? T.slice(3) : T;
    $('#tl').innerHTML = sum + (pod ? `<div class="pod">${pd(T[1], 2)}${pd(T[0], 1)}${pd(T[2], 3)}</div>` : '')
      + (rest.length ? `<div class="card ${pod ? 'lst' : ''}" style="padding:0">${rest.map(row).join('')}</div>` : '')
      + (me && !T.some(u => u.me) ? `<div class="mine-pl"><div class="hd">Твоё место</div>${row(me)}</div>` : '');
  } catch (e) { if (S.route !== 'top' || id !== topRequest || !$('#tl')) return; $('#tl').innerHTML = `<div class="card"><span class="note">${esc(e.message)}</span></div>`; }
}

/* ---------- профиль ---------- */
function vProfile() {
  shiftDay();
  const u = S.me.user, ref = S.me.ref;
  $('#main').innerHTML = `
  ${pageHead('Профиль', 'Аккаунт, статистика и настройки.')}
  <div class="card"><div class="lbl"><span>Твой ID</span></div>
    <div class="row"><div class="idbig num">${u.display_id}</div><span class="sp"></span><button class="btn s" id="cpid">${I.copy} Копировать</button></div>
    <p class="note" style="margin:8px 0 0">${S.me.guest ? 'Твой ID на этом устройстве.' : 'Это тот же ID, который показывает бот.'}</p></div>
  <div class="card">
    <div class="kv"><span>Имя</span><b>${u.username ? '@' + esc(u.username) : '—'}</b></div>
    <div class="kv"><span>Баланс</span><b class="num" data-balance>${fmt(S.bal)}</b></div>
    <div class="kv"><span>Поставлено всего</span><b class="num">${fmt(u.spent)}</b></div>
    <div class="kv"><span>В игре с</span><b>${esc(u.registered || '—')}</b></div></div>
  <div class="card"><div class="lbl"><span>Сегодня</span><span>Игр: ${ST.games} · побед: ${ST.wins}</span></div>
    <div class="kv"><span>Итог дня</span><b class="num" style="color:${ST.pl > 0 ? 'var(--g)' : ST.pl < 0 ? 'var(--red)' : 'inherit'}">${ST.pl > 0 ? '+' : ''}${fmt(ST.pl)}</b></div>
    <div class="kv"><span>Всего игр</span><b class="num">${fmt(ST.total)}</b></div></div>
  <div class="card"><div class="lbl"><span>Достижения</span><span>${Object.keys(ACH).length} из ${ACHS.length}</span></div>
    <div class="achg">${ACHS.map(a => `<div class="ach ${ACH[a[0]] ? 'on' : ''}"><i style="color:${ICC[a[1]]}">${IC[a[1]]}</i><div><b>${a[2]}</b><small>${a[3]}</small></div></div>`).join('')}</div>
    <p class="note" style="margin:10px 0 0">Достижения и статистика хранятся на этом устройстве.</p></div>
  <div class="card"><div class="lbl"><span>Промокод</span></div>
    <div class="row"><input class="inp" id="pc" aria-label="Промокод" autocapitalize="characters" autocomplete="off" placeholder="Введи код"><button class="btn g" style="width:auto" id="pgo">Применить</button></div></div>
  <div class="card"><div class="lbl"><span>Перевод игроку</span><span>${S.cfg.transfer.fee ? `Комиссия ${S.cfg.transfer.fee}%` : 'Без комиссии'}</span></div>
    ${S.cfg.transfer.min_spent ? `<p class="note">Переводы доступны после ставок на ${fmt(S.cfg.transfer.min_spent)} крон.</p>` : ''}
    <div class="row" style="margin-bottom:8px"><input class="inp" id="txto" aria-label="Получатель перевода" autocomplete="off" placeholder="ID или @username"></div>
    <div class="row"><input class="inp" id="txam" aria-label="Сумма перевода" inputmode="numeric" autocomplete="off" placeholder="Сумма (500, 1к, все)"><button class="btn g" style="width:auto" id="txgo">Отправить</button></div></div>
  ${ref ? `<div class="card"><div class="lbl"><span>Приглашения</span><span>${ref.count} друзей</span></div>
    <p class="note" style="margin:0 0 10px">За каждого друга +${fmt(ref.bonus)} крон.</p>
    <button class="btn" id="rcp">Копировать ссылку</button></div>` : ''}
  ${S.me.pair ? `<div class="card"><p class="note" style="margin:0 0 10px">ID здесь не совпадает с ботом? Подтверди аккаунт через бота.</p><a class="btn g" href="${esc(S.me.pair)}" style="text-decoration:none">Исправить ID</a></div>` : ''}
  ${HIST.length ? `<div class="card"><div class="lbl"><span>Последние игры</span></div>${HIST.slice(0, 8).map(x => `<div class="hist ${x.w ? 'w' : 'l'}"><span>${esc(x.g)}</span><b>${esc(x.t)}</b></div>`).join('')}</div>` : ''}
  ${S.me.guest ? '<div class="card"><p class="note" style="margin:0">Аккаунт хранится в этом браузере. Если потеряешь сессию браузера, гостевой аккаунт не восстановить. Для отдельного аккаунта Telegram открой бота.</p></div>' : ''}
  <div class="card"><div class="lbl"><span>Оформление</span></div>
    <p class="note" style="margin:0 0 8px">Выбери «Сектор» для новой палитры или оставь свои цвета.</p>
    <div class="themes">${Object.entries(PRESETS).map(([n, p]) => `<button data-th="${n}" title="${n}" aria-label="Тема: ${n}" aria-pressed="${TH.g === p.g && TH.bg === p.bg}" style="background:${p.g}" class="${TH.g === p.g && TH.bg === p.bg ? 'on' : ''}"></button>`).join('')}</div>
    <div class="cp"><span>Кнопки и акцент</span><input type="color" aria-label="Кнопки и акцент" id="c_g" value="${TH.g}"></div>
    <div class="cp"><span>Меню (шапка и навигация)</span><input type="color" aria-label="Цвет меню" id="c_menu" value="${TH.menu}"></div>
    <div class="cp"><span>Фон</span><input type="color" aria-label="Цвет фона" id="c_bg" value="${TH.bg}"></div>
    <div class="icon-style"><div class="lbl"><span>Иконки игр</span></div>
      <label class="cp"><span>Цвет как у темы</span><input id="artAuto" type="checkbox" ${TH.art ? '' : 'checked'}></label>
      <label class="cp"><span>Свой цвет иконок</span><input type="color" id="c_art" value="${TH.art || TH.g}" ${TH.art ? '' : 'disabled'}></label>
      <div class="art-preview" aria-label="Пример цвета иконок">${['mines','fish','rocket','dice'].map(k=>`<span class="ap">${gameArt(k)}</span>`).join('')}</div></div>
    <div class="lbl" style="margin:12px 0 0"><span>Тени</span><span id="shv">${TH.sh}%</span></div>
    <input type="range" aria-label="Интенсивность теней" id="c_sh" min="0" max="100" value="${TH.sh}">
    <button class="btn s" id="thr" style="margin-top:6px;width:100%">Сбросить</button></div>
  <div class="card"><div class="row"><span>Звук</span><span class="sp"></span><button class="btn s" id="snd">${SND ? 'Включён' : 'Выключен'}</button></div></div>
  <div class="row" style="margin-bottom:10px"><a class="btn" style="text-decoration:none" href="${esc(S.cfg.links.chat)}">Чат</a>
  <a class="btn" style="text-decoration:none" href="${esc(S.cfg.links.channel)}">Канал</a></div>
  <div class="row" style="margin-bottom:10px"><a class="btn" style="text-decoration:none" href="${esc(S.cfg.links.support)}">Поддержка</a>
  ${S.me.is_admin ? '<a class="btn" style="text-decoration:none" id="adm">Админ-панель</a>' : ''}</div>`;
  const colorPreview = () => { $('#c_art').disabled = !TH.art; $('#c_art').value = TH.art || TH.g; };
  $('#artAuto').onchange = e => { TH.art = e.target.checked ? null : TH.g; saveTheme(); colorPreview(); };
  $('#c_art').oninput = e => { TH.art = e.target.value; saveTheme(); };
  document.querySelectorAll('[data-th]').forEach(b => b.onclick = () => { Object.assign(TH, PRESETS[b.dataset.th]); saveTheme(); sfx.click(); document.querySelectorAll('[data-th]').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', String(x === b)); }); $('#c_g').value = TH.g; $('#c_menu').value = TH.menu; $('#c_bg').value = TH.bg; colorPreview(); });
  [['g', 'c_g'], ['menu', 'c_menu'], ['bg', 'c_bg']].forEach(([k, id]) => $('#' + id).oninput = e => { TH[k] = e.target.value; saveTheme(); if (k === 'g') colorPreview(); });
  $('#c_sh').oninput = e => { TH.sh = +e.target.value; $('#shv').textContent = TH.sh + '%'; saveTheme(); };
  $('#thr').onclick = () => { TH = Object.assign({sh: 40, art: null}, PRESETS[DEFAULT_THEME]); saveTheme(); vProfile(); toast('Оформление сброшено'); };
  $('#cpid').onclick = () => copy(String(u.display_id));
  if (ref) $('#rcp').onclick = () => copy(ref.link);
  $('#snd').onclick = e => { SND = !SND; try { localStorage.setItem('snd', SND ? '1' : '0'); } catch (x) {} e.target.textContent = SND ? 'Включён' : 'Выключен'; sfx.click(); };
  const a = $('#adm'); if (a) a.onclick = () => { location.href = '/admin' + location.search + location.hash; };
  $('#txgo').onclick = () => guard(async () => {
    const to = $('#txto').value.trim(), amount = $('#txam').value.trim();
    if (!to) return toast('Укажи, кому');
    if (!amount) return toast('Введи сумму');
    const r = await api('transfer', {to, amount});
    setBal(r.balance); sfx.win();
    toast('Отправлено ' + fmt(r.got) + ' → ' + r.to + (r.fee ? ' (комиссия ' + fmt(r.fee) + ')' : ''));
    $('#txam').value = '';
  });
  $('#pgo').onclick = () => guard(async () => {
    const code = $('#pc').value.trim(); if (!code) return toast('Введи код');
    const r = await api('promo', {code});
    const M = {ok: '+' + fmt(r.reward) + ' крон', none: 'Такого кода нет', exhausted: 'Код закончился', used: 'Ты уже использовал этот код'};
    toast(M[r.status] || ERR.server);
    if (r.status === 'ok') { setBal(r.balance); sfx.win(); confetti(40); $('#pc').value = ''; }
  });
}

/* ---------- мгновенные игры ---------- */
const PIPS = {1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8]};
const MOTION = matchMedia('(prefers-reduced-motion: reduce)');
const duration = n => MOTION.matches ? Math.min(n, 60) : n;
function move(el, frames, ms, extra = {}) {
  return el.animate(frames, {duration: duration(ms), ...extra});
}
function gymScene(k) {
  const basket = k === 'basket';
  const lines = Array.from({length: 9}, (_, i) => `<path d="M0 ${142 + i * 7}h360"/>`).join('');
  const crowd = Array.from({length: 112}, (_, i) => { const r = Math.floor(i / 28), x = (i % 28) * 13 + (r % 2) * 6; return `<circle cx="${x}" cy="${60 + r * 9 + (i * 13 % 4)}" r="${1.4 + (i % 3) * .32}" fill="${['#728da2','#3b5a76','#58647f','#ae8d7e'][i * 7 % 4]}"/>`; }).join('');
  const player = basket
    ? athlete('shooter', 48, 190, '#ed8b48', 'basket')
    : athlete('shooter', 54, 194, '#ea5556', 'football');
  return `<svg class="scene sport-scene" viewBox="0 0 360 218" aria-hidden="true"><defs>${ballGrad}
    ${grad('sportSky',basket?'#111c32':'#101e31','#365262')}${grad('pitch',basket?'#c39362':'#317353',basket?'#71492e':'#143a33')}
    <radialGradient id="arenaLight" cy="0" r="100%"><stop stop-color="#b9efff" stop-opacity=".32"/><stop offset="1" stop-color="#d5faff" stop-opacity="0"/></radialGradient>
    <pattern id="mesh" width="10" height="9" patternUnits="userSpaceOnUse"><path d="M0 0h10v9" fill="none" stroke="#d3eff3" stroke-opacity=".47" stroke-width=".7"/></pattern></defs>
    <rect width="360" height="218" fill="url(#sportSky)"/>
    <path d="M12 5h56l43 124H0ZM292 5h56l12 124H249Z" fill="url(#arenaLight)"/><path d="M10 15h62m216 0h62M20 21h41m238 0h41" stroke="#dffaff" stroke-width="2" opacity=".8"/>
    <path d="M0 57h360M0 76h360M0 96h360M0 108h360" stroke="#b2c9e6" stroke-width="1" opacity=".16"/><g opacity=".50">${crowd}</g>
    <path d="M0 121h360v97H0Z" fill="url(#pitch)"/>
    ${basket ? `<g stroke="#532e1c" stroke-opacity=".21">${lines}<path d="m22 121-22 75m73-75-33 97m76-97-23 97m66-97-6 97m51-97 11 97m29-97 25 97m16-97 41 97"/></g><path d="M0 198H360M217 121l-34 74m124-74 31 74M205 140h112m-132 31c-36-14-35-32 19-33" stroke="#ffebce" stroke-opacity=".58" stroke-width="1.7" fill="none"/>
    <path d="M288 45h11v132h-7V49l-25 16-4-7Z" fill="#273743"/><path id="board" d="M228 38l54 4v45l-54 2Z" fill="#829aaa" fill-opacity=".45" stroke="#d2ecf6" stroke-width="2"/><path d="M239 54h23v21h-23Z" fill="none" stroke="#e9f2ee" stroke-opacity=".83" stroke-width="1.5"/>
    <g id="net" class="sport-net"><path d="M215 79h42l-9 32h-23Z" fill="url(#mesh)" stroke="#d3eff3" stroke-opacity=".7" stroke-width="1"/><path d="M218 80l11 30m11-30v30m13-30-10 30" fill="none" stroke="#ffffff" stroke-opacity=".48"/></g><ellipse id="rim" cx="236" cy="79" rx="22" ry="4.5" fill="none" stroke="#e77542" stroke-width="3"/>`
    : `<path d="M0 139h360v11H0Zm0 26h360v16H0Zm0 35h360v18H0Z" fill="#87cfa7" opacity=".08"/><path d="M0 203h360M168 127l-46 66h228l-19-66m-130 1-13 25h125l-8-25M139 171c-32 0-51 9-56 21" stroke="#c2ead0" stroke-opacity=".62" stroke-width="1.6" fill="none"/>
    <g id="net" class="sport-net"><path d="M217 43h113l-10 13v73H207l10-17Z" fill="#081727" fill-opacity=".38"/><path d="M216 48h113l-9 80H207Z" fill="url(#mesh)" stroke="#9dbfcb" stroke-width="1"/></g><path id="post" d="M209 137V46h119v91" stroke="#eef7f7" fill="none" stroke-width="3.7" stroke-linejoin="round"/>${athlete('keeper',265,137,'#e5bf51','keeper')}`}
    ${player}<g id="bsh"><ellipse rx="12" ry="2.6" fill="#071220" opacity=".55"/></g>
    <g id="ball"><g id="ballg">${ballSkin(k)}</g></g>
    ${basket?'<path d="M214 79a22 4.5 0 0 0 44 0" fill="none" stroke="#fb9e6b" stroke-width="2"/>':''}</svg>`;
}
function athlete(id,x,y,jersey,pose) {
  const arm = pose === 'basket' ? 'M7-53 16-64 25-66' : pose === 'keeper' ? 'M9-56 18-51 23-58' : 'M8-55 16-46 25-49';
  const lower = pose === 'keeper' ? '#38485b' : '#212e43';
  const hand = pose === 'keeper' ? '#ecf4ff' : '#d09c78';
  return `<g transform="translate(${x} ${y})"><ellipse cy="1" rx="19" ry="3.8" fill="#071220" opacity=".42"/><g id="${id}" class="athlete"><path d="M-5-27l-6 12 1 11m14-23 6 13-1 10" fill="none" stroke="#d09c78" stroke-width="6" stroke-linecap="round"/><path d="M-6-29-12-17m16-12 6 12" stroke="${lower}" stroke-width="9" stroke-linecap="round"/><path d="M-10-7v4m19-4v4" stroke="#ddeded" stroke-width="6"/><path d="M-13-3h10m9 0h10" stroke="#e7edf3" stroke-width="4.5" stroke-linecap="round"/><path d="M-8-54-16-47-21-51" fill="none" stroke="${hand}" stroke-width="5" stroke-linecap="round"/><g id="${id}arm" class="athlete-arm"><path d="${arm}" fill="none" stroke="${hand}" stroke-width="5.4" stroke-linecap="round" stroke-linejoin="round"/></g><path d="M-9-56q10-4 18 1l2 27q-11 5-22 0Z" fill="${jersey}"/><path d="M-7-55-8-31M7-54l1 20" stroke="#fff" stroke-opacity=".32" stroke-width="1.3"/><path d="M-3-60v5h6v-5" fill="#b48167"/><ellipse cx="0" cy="-66" rx="6.9" ry="8.5" fill="#d5a180"/><path d="M-7-65a7 8.6 0 0 1 14-4l-3 3-5-2-4 4Z" fill="#34272a"/></g></g>`;
}
const ballRest = k => k === 'basket' ? [69,124,.67,0,193] : [79,181,.69,0,190];
const ballFrame = ([x,y,z,rot]) => ({transform:`translate(${x}px,${y}px) rotate(${rot}deg) scale(${z})`});
function shadowFrame([x,y,z,,ground]) {
  const lift = Math.max(0,ground-y-15*z), scale = z * (1 + lift/200);
  return {transform:`translate(${x}px,${ground}px) scale(${scale})`,opacity:Math.max(.09,.65-lift/212)};
}
function placeBall(k) {
  $('#ball').style.transform = ballFrame(ballRest(k)).transform;
  $('#bsh').style.transform = shadowFrame(ballRest(k)).transform;
  $('#bsh').style.opacity = shadowFrame(ballRest(k)).opacity;
}
async function flight(k,segments,cues) {
  let p = ballRest(k), t0=0;
  const ms = segments.reduce((t,s)=>t+s.ms,0), f=[], sh=[];
  for(const s of segments){
    const n=Math.max(9,Math.ceil(s.ms/28)), [xx,yy,zz,rr,g]=s.to;
    for(let i=f.length?1:0;i<=n;i++){
      const t=i/n, u=s.ease ? s.ease(t):t;
      const q = [p[0]+(xx-p[0])*u,p[1]+(yy-p[1])*t-4*s.arc*t*(1-t),p[2]+(zz-p[2])*t,p[3]+(rr-p[3])*t,p[4]+(g-p[4])*u];
      const offset=(t0+s.ms*t)/ms;
      f.push({...ballFrame(q),offset}); sh.push({...shadowFrame(q),offset});
    }
    p=s.to; t0+=s.ms;
  }
  const land = () => { const ball=$('#ball'), shadow=$('#bsh'); ball.style.transform=f.at(-1).transform; shadow.style.transform=sh.at(-1).transform; shadow.style.opacity=sh.at(-1).opacity; };
  if(MOTION.matches){land();return;}
  const opts={fill:'forwards'};
  const b=move($('#ball'),f,ms,opts), shadow=move($('#bsh'),sh,ms,opts);
  const timers=cues.map(([when,fn])=>setTimeout(fn,when));
  try { await b.finished; } finally { timers.forEach(clearTimeout); land(); b.cancel(); shadow.cancel(); }
}
const seg = (x,y,z,deg,ground,arc,ms,ease) => ({to:[x,y,z,deg,ground],arc,ms,ease});
const settle = t => 1-(1-t)*(1-t);
function bendNet() {
  move($('#net'),[{transform:'scale(1,1)'},{transform:'scale(1.09,1.2)',offset:.21},{transform:'scale(.98,.95)',offset:.55},{transform:'scale(1,1)'}],430);
  sfx.swish();
}
function frameHit(id) {
  move($(id),[{transform:'translate(0)'},{transform:'translate(1.4px,1.6px)'},{transform:'translate(-.6px,-1px)'},{transform:'translate(0)'}],260);
  sfx.clank();
}
async function animShot(k,win) {
  const shooter=$('#shooter');
  $('#stage').classList.add('is-playing');
  ['shooter','shooterarm','keeper','net','board','rim','post'].forEach(id=>document.getElementById(id)?.getAnimations().forEach(x=>x.cancel()));
  placeBall(k);
  if(k==='basket'){
    const a=move(shooter,[{transform:'translateY(0)'},{transform:'translateY(4px)',offset:.22},{transform:'translateY(-13px)',offset:.53},{transform:'translateY(0)'}],470);
    move($('#shooterarm'),[{transform:'rotate(0)'},{transform:'rotate(-29deg)',offset:.55},{transform:'rotate(-7deg)'}],480);
    await sleep(duration(210)); sfx.whoosh();
    const rimMiss= Math.random()<.58;
    if(win) await flight(k,[seg(236,70,.57,-260,160,79,780),seg(238,153,.56,-375,161,0,330),seg(248,156,.55,-472,164,18,280),seg(257,157,.55,-526,165,5,220,settle)],[[845,bendNet],[1110,()=>tone(175,.08,'sine',.04)],[1390,()=>tone(140,.07,'sine',.03)]]);
    else if(rimMiss) await flight(k,[seg(207,75,.62,-220,165,77,760),seg(157,157,.66,70,168,26,435),seg(132,163,.67,154,174,18,315),seg(118,164,.67,195,174,4,230,settle)],[[760,()=>frameHit('#rim')],[1195,()=>tone(163,.08,'sine',.04)]]);
    else await flight(k,[seg(220,51,.59,-235,165,69,735),seg(176,157,.63,-24,168,6,435),seg(158,161,.66,52,171,15,295),seg(151,161,.66,77,171,4,210,settle)],[[735,()=>frameHit('#board')],[1170,()=>tone(160,.08,'sine',.04)]]);
    await a.finished;
  } else {
    move(shooter,[{transform:'translateX(-11px) rotate(-5deg)'},{transform:'translateX(5px) rotate(8deg)',offset:.56},{transform:'translateX(10px) rotate(-2deg)'}],440);
    await sleep(duration(205)); sfx.whoosh();
    const saves= Math.random()<.6, keeper=$('#keeper');
    const dive=(dx,rot)=>move(keeper,[{transform:'translate(0,0)'},{transform:`translate(${dx}px,-6px) rotate(${rot}deg)`,offset:.54},{transform:`translate(${dx}px,6px) rotate(${rot}deg)`}],590,{fill:'forwards',easing:'ease-out'});
    if(win) await flight(k,[seg(308,72,.41,-480,132,22,510),seg(309,120,.39,-565,128,-1,300),seg(317,124,.37,-612,130,5,210,settle)],[[160,()=>dive(-20,-48)],[510,bendNet]]);
    else if(saves) await flight(k,[seg(248,88,.43,-405,137,19,490),seg(194,145,.53,30,153,13,310),seg(168,155,.56,99,164,10,250),seg(155,160,.58,119,169,4,200,settle)],[[130,()=>dive(-11,-28)],[490,()=>tone(160,.11,'triangle',.07)]]);
    else await flight(k,[seg(199,81,.50,-360,143,17,475),seg(158,139,.55,10,153,15,360),seg(139,160,.59,100,170,11,220),seg(126,161,.60,140,170,5,190,settle)],[[160,()=>dive(23,35)],[475,()=>frameHit('#post')]]);
  }
}

const FACE = {1:[0,0],2:[-90,0],3:[0,-90],4:[0,90],5:[90,0],6:[0,180]};
function diceHTML() {
  const sides=[['front',1],['back',6],['top',2],['bottom',5],['right',3],['left',4]];
  return `<div class="dice-board" id="dw" role="img" aria-label="Игральный кубик"><div class="dice-table"></div><div class="dice-shadow" id="die-sh"></div><div class="die-throw" id="die-throw"><div class="die-camera"><div class="die-cube" id="d3">${sides.map(([side,n])=>`<div class="die-face die-${side}">${Array.from({length:9},(_,i)=>`<i${PIPS[n].includes(i)?' class="pip"':''}></i>`).join('')}</div>`).join('')}</div></div></div></div>`;
}
const cubePose = (x,y) => `rotateX(${x}deg) rotateY(${y}deg)`;
async function animDice(win) {
  const cube=$('#d3'), box=$('#die-throw'), shade=$('#die-sh'), stage=$('#dw');
  const n=win?5+Math.floor(Math.random()*2):1+Math.floor(Math.random()*4);
  const [rx,ry]=FACE[n], old=FACE[Number(cube.dataset.face)||1];
  const pose=cubePose(rx,ry);
  if(!MOTION.matches){
    const ms=1050;
    const v=(x,y)=>`translate(${x}px,${y}px)`;
    const timings=[0,.18,.39,.52,.67,.76,.88,1];
    const positions=[[-60,0],[-36,-66],[5,0],[20,-25],[35,0],[43,-8],[48,0],[50,0]];
    const path=positions.map(([x,y],i)=>({transform:v(x,y),offset:timings[i],easing:i%2===0?'cubic-bezier(.08,.57,.45,1)':'cubic-bezier(.6,0,.92,.6)'}));
    const a=move(box,path,ms,{fill:'forwards'});
    const spins=move(cube,[{transform:cubePose(...old)},{transform:cubePose(270,190),offset:.39},{transform:cubePose(485,400),offset:.67},{transform:cubePose(720+rx,720+ry),offset:.90},{transform:cubePose(720+rx,720+ry)}],ms,{fill:'forwards'});
    const sh=move(shade,positions.map(([x,y],i)=>({transform:`translateX(${x}px) scale(${1-y*.009})`,opacity:.45+y*.004,offset:timings[i]})),ms,{fill:'forwards'});
    const beats=[.39,.67,.88].map((t,i)=>setTimeout(()=>tone(150-i*22,.065,'triangle',.053-i*.01),ms*t));
    try { await a.finished; } finally { beats.forEach(clearTimeout);[a,spins,sh].forEach(x=>x.cancel()); }
  }
  box.style.transform='translateX(50px)';shade.style.transform='translateX(50px)';cube.style.transform=pose;
  cube.dataset.face=n;stage.setAttribute('aria-label',`Игральный кубик: выпало ${n}`);
}

function vInstant(k) {
  const g = S.cfg.games[k];
  $('#main').innerHTML = head(k, `Шанс ${Math.round(g.chance * 100)}% · выплата x${g.mult}`) +
    `<div class="stage ${k === 'dice' ? '' : 'sport'}" id="stage">${k === 'dice' ? diceHTML() : gymScene(k)}<div class="res" id="res" role="status"></div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Играть</button>`;
  if (k !== 'dice') placeBall(k);
  bindBet();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#play').disabled = true; sfx.click();
    try {
      const r = await api('instant', {key: k, bet});
      try { if (k === 'dice') await animDice(r.win); else await animShot(k, r.win); } finally { $('#stage').classList.remove('is-playing'); }
      setBal(r.balance); rec(r.bet, r.payout);
      const sg = $('#stage'); if (sg) { sg.classList.remove('hitw', 'hitl'); void sg.offsetWidth; sg.classList.add(r.win ? 'hitw' : 'hitl'); }
      if (r.win) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(50); const s2 = $('#stage'); if (s2) { const [x, y] = ctr(s2); coinRain(x, y - 40, 14); } } else result(false, '−' + fmt(r.bet));
    } finally { const p = $('#play'); if (p) p.disabled = false; }
  });
}
/* ---------- колесо ---------- */
async function spinWatch(el, from, to, st, ms, ptr) {
  const angle = x => `rotate(${x}deg)`;
  if (MOTION.matches) { el.style.transform = angle(to % 360); return; }
  const animation = el.animate([{transform:angle(from)},{transform:angle(to)}],
    {duration:ms,easing:'cubic-bezier(.12,.70,.14,1)',fill:'forwards'});
  let frame=0, last=-1, lastTick=0;
  const tick = now => {
    if (!el.isConnected || animation.playState === 'finished') return;
    if (now-lastTick>46) {
      try {
        const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
        const seg = Math.floor(((Math.atan2(m.b,m.a)*180/Math.PI+360)%360)/st);
        if (last>=0 && seg!==last) {
          tone(470+(seg%6)*29,.025,'triangle',.022);
          if (ptr) { ptr.getAnimations().forEach(x=>x.cancel()); ptr.animate([{transform:'translateX(-50%) rotate(0)'},{transform:'translateX(-50%) rotate(-18deg)'},{transform:'translateX(-50%) rotate(0)'}],{duration:92}); }
        }
        last=seg; lastTick=now;
      } catch (_) {}
    }
    frame=requestAnimationFrame(tick);
  };
  frame=requestAnimationFrame(tick);
  try { await animation.finished; } finally { cancelAnimationFrame(frame); el.style.transform=angle(to % 360); animation.cancel(); }
}
function glowFx(box, win, big) {
  if (!box) return; const [x, y] = ctr(box), col = win ? (big || '#00e701') : '#ff4d4d';
  box.style.setProperty('--wc', col); box.classList.remove('fl', 'qk'); void box.offsetWidth; box.classList.add(win ? 'fl' : 'qk');
  shock(x, y, col, 130); sparks(x, y, win ? 36 : 14, win ? [col, '#fff', '#ffd23f'] : ['#ff4d4d', '#7a8fa0'], {sp: win ? 8 : 4, life: 40});
}

const WCOL = {0: '#2a3a50', 0.5: '#415b74', 1.5: '#1e6662', 2: '#29734d', 3: '#36559a', 5: '#66468e', 10: '#9b652e'};
function wheelSVG(secs) {
  const n = secs.length, st = 360 / n, R = 96, cx = 100, cy = 100, P = a => [cx + R * Math.sin(a * Math.PI / 180), cy - R * Math.cos(a * Math.PI / 180)];
  let s = '';
  secs.forEach((m, i) => {
    const a0 = i * st, a1 = (i + 1) * st, p0 = P(a0), p1 = P(a1), mid = a0 + st / 2;
    s += `<path d="M100 100L${p0[0].toFixed(2)} ${p0[1].toFixed(2)}A${R} ${R} 0 0 1 ${p1[0].toFixed(2)} ${p1[1].toFixed(2)}z" fill="${WCOL[m] || '#2a4252'}" stroke="#0f212e" stroke-width="1.5"/>`;
    s += `<text transform="rotate(${mid} 100 100) translate(100 28)" text-anchor="middle" font-size="12" font-weight="800" fill="#fff" >x${m}</text>`;
  });
  const ticks=secs.map((_,i)=>{const a=i*st;return `<circle cx="100" cy="7" r="1.7" transform="rotate(${a} 100 100)" fill="#fbdf9c"/>`;}).join('');
  return `<svg viewBox="0 0 200 200" aria-hidden="true"><defs>${grad('wheelBezel','#f6d69d','#685647')}<radialGradient id="wheelGloss" cx="38%" cy="33%"><stop stop-color="#fff" stop-opacity=".16"/><stop offset=".8" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#080926" stop-opacity=".23"/></radialGradient></defs><circle cx="100" cy="100" r="99" fill="url(#wheelBezel)"/><g id="wheel" style="transform:rotate(${S.wrot}deg)">${s}<circle cx="100" cy="100" r="94" fill="url(#wheelGloss)" stroke="#ebd3a4" stroke-opacity=".5" stroke-width="1"/>${ticks}</g><circle cx="100" cy="100" r="16" fill="#101b2a" stroke="url(#wheelBezel)" stroke-width="2.5"/><path d="m94 103 1-7 3 2 2-5 2 5 3-2 1 7Z" fill="#f2d89e"/></svg>`;
}
function vWheel() {
  const secs = S.cfg.wheel.sectors, uniq = [...new Set(secs)].sort((a, b) => a - b);
  $('#main').innerHTML = head('wheel', 'Крути и забирай') +
    `<div class="stage"><div class="wheelw"><div class="ptr"></div>${wheelSVG(secs)}</div><div class="res" id="res" role="status"></div>
    <div class="legend">${uniq.map(m => `<span style="color:${m === 0 ? '#8fa1b2' : '#fff'};border-left:4px solid ${WCOL[m] || '#2a4252'}">x${m}</span>`).join('')}</div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Крутить</button>`;
  $('#wheel').style.transform = `rotate(${S.wrot}deg)`;
  bindBet();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#play').disabled = true; sfx.click();
    try {
      const r = await api('wheel', {bet});
      const idxs = secs.map((m, i) => Math.abs(m - r.mult) < 1e-9 ? i : -1).filter(i => i >= 0);
      const idx = idxs.length ? idxs[Math.floor(Math.random() * idxs.length)] : 0, st = 360 / secs.length;
      const center = (idx + .5) * st + (Math.random() - .5) * st * .6;
      const cur = ((S.wrot % 360) + 360) % 360;
      S.wrot += 360 * 5 + ((360 - center - cur) % 360 + 360) % 360;
      const w = $('#wheel');
      sfx.whoosh();
      await spinWatch(w, cur, S.wrot, st, 2650, document.querySelector('.ptr'));
      S.wrot %= 360;
      setBal(r.balance); rec(r.bet, r.payout);
      glowFx(document.querySelector('.wheelw'), r.payout > r.bet, WCOL[r.mult]);
      if (r.mult >= 5 && r.payout > r.bet) { const [wx, wy] = ctr(document.querySelector('.wheelw')); coinRain(wx, wy - 50, 26); }
      if (r.payout > r.bet) { result(true, 'x' + r.mult + ' · +' + fmt(r.payout - r.bet)); confetti(r.mult >= 3 ? 90 : 40); }
      else if (r.payout === r.bet) { $('#res').className = 'res'; $('#res').textContent = 'x1 · возврат'; }
      else if (r.payout > 0) { result(false, 'x' + r.mult + ' · −' + fmt(r.bet - r.payout)); }
      else result(false, 'x0 · −' + fmt(r.bet));
    } finally { const p = $('#play'); if (p) p.disabled = false; }
  });
}

/* ---------- апгрейдер ---------- */
function vUpg() {
  const U = S.cfg.upgrader, C = 2 * Math.PI * 84;
  const ticks = Array.from({length:60},(_,i)=>`<path d="M100 ${i%5===0?4:8}v${i%5===0?9:4}" transform="rotate(${i*6} 100 100)" stroke="${i%5===0?'#aaa896':'#4c6676'}" stroke-width="${i%5===0?1.5:1}"/>`).join('');
  $('#main').innerHTML = head('upgrader', 'Выбери шанс — чем он ниже, тем больше икс') +
    `<div class="stage"><div class="ring"><svg viewBox="0 0 200 200" aria-hidden="true"><circle cx="100" cy="100" r="98" fill="#111e2b" stroke="#496270"/><circle cx="100" cy="100" r="75" fill="#101c28" stroke="#465d69"/><circle cx="100" cy="100" r="84" fill="none" stroke="#253d4d" stroke-width="12"/>${ticks}
    <circle id="arc" cx="100" cy="100" r="84" fill="none" stroke="var(--g)" stroke-width="10" transform="rotate(-90 100 100)"/>
    <g id="arrow" style="transform:rotate(${S.uprot}deg)"><path class="dial-needle" d="M100 5 94 29h12Z"/><circle cx="100" cy="33" r="2" fill="#fff1bb"/></g></svg>
    <div class="c"><div><b class="num" id="uch"></b><br><small id="umul"></small><small class="roll-readout" id="roll-readout" role="status"></small></div></div></div>
    <input type="range" id="usl" aria-label="Шанс на успех" min="${U.min_bp}" max="${U.max_bp}" value="${S.upbp}" step="1">
    <div class="seg" style="margin-top:8px">${[10, 25, 50, 75].map(p => `<button data-p="${p}">${p}%</button>`).join('')}</div>
    <div class="res" id="res" role="status"></div></div>` + betBox() +
    `<div class="card"><div class="kv" style="padding-top:0"><span>Икс</span><b class="num" id="ux"></b></div><div class="kv" style="border:0;padding-bottom:0"><span>Выигрыш</span><b class="num" id="upay"></b></div></div>
    <button class="btn g" id="play">${I.play}Апгрейд</button>`;
  const upd = () => {
    const bp = S.upbp;
    $('#arc').setAttribute('stroke-dasharray', `${C * bp / 10000} ${C}`);
    $('#uch').textContent = (bp / 100).toLocaleString('ru-RU', {maximumFractionDigits:2}) + '%';
    $('#usl').setAttribute('aria-valuetext', $('#uch').textContent);
    $('#roll-readout').textContent = '';
    const mult = U.rtp / bp; $('#umul').textContent = 'x' + mult.toFixed(2); $('#ux').textContent = 'x' + mult.toFixed(2);
    $('#upay').textContent = fmt(Math.floor(S.bet * U.rtp / bp));
  };
  $('#usl').oninput = e => { S.upbp = +e.target.value; upd(); };
  document.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { S.upbp = Math.min(U.max_bp, +b.dataset.p * 100); $('#usl').value = S.upbp; upd(); sfx.click(); });
  $('#arrow').style.transform = `rotate(${S.uprot}deg)`;
  bindBet(upd); upd();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#play').disabled = true;
    const controls=$('#main').querySelectorAll('input,[data-p],[data-b]'); controls.forEach(el=>el.disabled=true); sfx.click();
    try {
      const r = await api('upgrade', {chance_bp: S.upbp, bet});
      $('#roll-readout').textContent = '';
      const ang = r.roll / 10000 * 360 + 360 / 10000 / 2;
      const from = S.uprot;
      S.uprot += 360 * 2 + ((ang - S.uprot) % 360 + 360) % 360;
      const a = $('#arrow');
      sfx.whoosh();
      await spinWatch(a, from, S.uprot, 14, 1850);
      S.uprot %= 360;
      $('#roll-readout').textContent = 'Выпало: ' + (r.roll / 100).toLocaleString('ru-RU', {minimumFractionDigits:2}) + '%';
      setBal(r.balance); rec(r.bet, r.payout);
      glowFx(document.querySelector('.ring'), r.win);
      if (r.win) { const [ux, uy] = ctr(document.querySelector('.ring')); coinRain(ux, uy - 30, 18); }
      if (r.win) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(70); } else result(false, '−' + fmt(r.bet));
    } finally { controls.forEach(el=>el.disabled=false); const p = $('#play'); if (p) p.disabled = false; }
  });
}

/* ---------- рыбалка ---------- */
const FISHES = [['Старый ботинок', '#7a5a3a'], ['Водоросли', '#2f7d4f'], ['Пескарь', '#9bb0c1'], ['Плотва', '#c0cdd8'], ['Окунь', '#4caf50'],
  ['Щука', '#2e9e6b'], ['Сом', '#6b7c8f'], ['Тунец', '#3b82f6'], ['Акула', '#7f8fa6'], ['Золотая рыба', '#ffb703']];
function lakeHTML(){
  return `<svg class="lake-scene" viewBox="0 0 360 202" aria-hidden="true"><defs>${grad('lakeSky','#182740','#5b8182')}${grad('lakeWater','#357e8f','#0a283f')}${grad('reed','#46635b','#132e32')}
  <linearGradient id="floatGlass" x2="1" y2="0"><stop stop-color="#e1eef5"/><stop offset=".48" stop-color="#fff"/><stop offset="1" stop-color="#7c9aab"/></linearGradient></defs>
  <path d="M0 0h360v85H0Z" fill="url(#lakeSky)"/><circle cx="264" cy="31" r="17" fill="#ffd59a" opacity=".8"/>
  <path d="M0 69 46 41l32 23 48-37 52 41 36-17 63 18 42-38 41 31v21H0Z" fill="#334d5e"/><path d="M0 74l36-19 42 17 42-12 40 14 35-6 47 7 28-6 29 5 61-16v24H0Z" fill="#243f46"/>
  <path d="M0 79h360v123H0Z" fill="url(#lakeWater)"/><path d="M217 83h87M234 88h59m-64 8h55m-39 8h58m-55 11h29" stroke="#ffdea9" stroke-opacity=".23" stroke-linecap="round"/>
  <g fill="none" stroke="#a6e3e7" stroke-opacity=".22" stroke-linecap="round" class="water-lines"><path d="M16 93q31-3 62 0m-33 11q47-4 86-1m16 6q35-2 69 1m57 5q41-3 67 0M3 135q46-3 69 0m106 1q48-4 95 0m-168 11q30-3 72 0m104 11q35-2 61 0m-272 21q31-4 79 0m42 7q46-3 104 0"/></g>
  <path d="M0 191q43-14 76 11H0Z" fill="#182f38"/><path d="M14 198 9 157m11 40 11-49m-7 49 19-30m-10 33 18-21" stroke="url(#reed)" stroke-width="3" stroke-linecap="round"/>
  <path d="M-10 150Q32 109 88 34" stroke="#231b23" stroke-width="5" fill="none"/><path d="M0 141Q46 89 88 34" stroke="#ab8263" stroke-width="1.7" fill="none"/>
  <path id="line" d="M88 34Q140 65 192 113" stroke="#d5eaf1" stroke-opacity=".74" stroke-width=".9" fill="none"/>
  <g id="lake-ripples" fill="none" stroke="#bceffc"><ellipse class="lake-ripple r0" cx="192" cy="114" rx="25" ry="6"/><ellipse class="lake-ripple r1" cx="192" cy="114" rx="25" ry="6"/><ellipse class="lake-ripple r2" cx="192" cy="114" rx="25" ry="6"/></g>
  <g id="bob" transform="translate(192 113)"><ellipse cy="1" rx="7" ry="4" fill="#aa493c"/><path d="M-7 0a7 5 0 0 1 14 0Z" fill="url(#floatGlass)"/><path d="M0-4v-8m-2 0h4" stroke="#f69863" stroke-width="1.75" stroke-linecap="round"/></g></svg>`;
}
function fishSVG(c, type) {
  const art = type===0 ? `<path d="M21 7h27l2 27 24 6q12 4 5 15H20Z" fill="${c}" stroke="#d19c6e" stroke-width="2"/><path d="M20 49h62v6H20Zm6-42h21v6H26Z" fill="#242727"/><path d="m40 21 9 1m-9 5 10 1m-8 5 9 1" stroke="#f0c99a" stroke-opacity=".65" stroke-width="1.4"/>`
  : type===1 ? `<g fill="none" stroke="${c}" stroke-width="5" stroke-linecap="round"><path d="M44 54q-19-11-18-26T17 9m26 45q-10-24 2-36m1 36q22-13 12-29T63 9m-15 45q25-3 30-20"/></g><path d="M22 56q25-9 53 0Z" fill="#345a54"/>`
  : `<path d="M32 23 44 12l18 11m-21 20 9 9 12-11" fill="${c}" opacity=".79"/><path d="M8 32q17-22 52-9l25-13-3 21 3 19-24-11Q27 56 8 32Z" fill="${c}" stroke="#eef8ff" stroke-opacity=".5" stroke-width="1.3"/><path d="M13 36q18 4 51-9l-3 11Q29 51 13 36Z" fill="#ddf3f8" opacity=".46"/><path d="M34 22q7 9 0 21m9-14 5 5m5-7 6 4m-45 3 5 .4" fill="none" stroke="#122f44" stroke-opacity=".55" stroke-width="1.6"/><circle cx="23" cy="28" r="3.4" fill="#112739"/><circle cx="22" cy="27" r="1" fill="#f2f7f8"/>`;
  return `<svg viewBox="0 0 96 62" class="caught-art" aria-hidden="true">${art}</svg>`;
}
function floatAt(x,y,rot=0) {
  $('#bob').setAttribute('transform',`translate(${x} ${y}) rotate(${rot})`);
  $('#line').setAttribute('d',`M88 34Q${(88+x)/2-12} ${Math.min(y+8,(34+y)/2+31)} ${x} ${y-8}`);
}
function castPhase(ms,fn) {
  if(MOTION.matches){fn(1);return Promise.resolve();}
  return new Promise(resolve=>{
    const start=performance.now(); let frame=0, done=false;
    const finish=()=>{if(done)return;done=true;cancelAnimationFrame(frame);clearTimeout(limit);fn(1);resolve();};
    const tick=now=>{if(done)return;const t=Math.min(1,Math.max(0,(now-start)/ms));if(t===1)return finish();fn(t);frame=requestAnimationFrame(tick);};
    const limit=setTimeout(finish,ms+140);
    frame=requestAnimationFrame(tick);
  });
}
function waterImpact(big=false) {
  const pond=$('#pond');pond.classList.remove('rippling');void pond.offsetWidth;pond.classList.add('rippling');
  if(MOTION.matches)return;
  const [x,y]=ctr($('#bob'));sparks(x,y,big?15:8,['#b1ebfa','#f0f8ff','#64b7dc'],{sp:big?3.5:2,up:2,life:19});tone(212,.09,'sine',.04);
}
async function animateCatch() {
  await castPhase(580,t=>floatAt(86+106*t,48+65*t-55*4*t*(1-t),30*(1-t)));
  waterImpact();
  await castPhase(750,t=>floatAt(192+5*t,113+6*Math.sin(t*Math.PI*4)*Math.exp(-t*3)+12*t*t,13*t));
  waterImpact(true);
  await castPhase(380,t=>floatAt(197-18*settle(t),125-59*settle(t),13+10*t));
}

function vFish() {
  const F = S.cfg.fish;
  const tbl = F.map((m, i) => [m, i]).filter(x => x[0] > 0).map(x => `<div><span>${FISHES[x[1]][0]}</span><b>x${x[0]}</b></div>`).join('');
  $('#main').innerHTML = head('fish', 'Закинь удочку и посмотри, что клюнет') +
    `<div class="stage" style="padding:0"><div class="pond lake" id="pond">${lakeHTML()}<div class="catch" id="catch"></div></div><div class="res" id="res" role="status" style="padding-top:6px"></div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Забросить</button><div class="card" style="margin-top:12px"><div class="lbl"><span>Выплаты</span></div><div class="ptable">${tbl}</div></div>`;
  bindBet();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#catch').classList.remove('on'); $('#play').disabled = true; sfx.click();
    try {
      const r = await api('fish', {bet});
      await animateCatch();
      const f = FISHES[r.fish];
      const resultCard = $('#catch');
      resultCard.innerHTML = fishSVG(f[1], r.fish) + `<b>${f[0]}</b><span>x${r.mult}</span>`;
      resultCard.classList.add('on');
      await move(resultCard.firstElementChild, [{transform:'translate(-28px,24px) rotate(-23deg) scale(.64)',opacity:0},{transform:'translate(2px,-4px) rotate(5deg)',opacity:1,offset:.71},{transform:'none',opacity:1}],410,{easing:'ease-out'}).finished;
      setBal(r.balance); rec(r.bet, r.payout);
      if (r.payout > r.bet) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(r.mult >= 10 ? 110 : 50); }
      else if (r.payout === r.bet) { $('#res').className = 'res'; $('#res').textContent = 'Ставка вернулась'; }
      else result(false, '−' + fmt(r.bet - r.payout) + ' крон');
    } finally { const p = $('#play'); if (p) p.disabled = false; }
  });
}

/* ---------- мины ---------- */
let MG = null, MC = [], REVEAL = 0;
function cellFx(i, kind) {
  const el = document.querySelector(`#mg .cell[data-i="${i}"]`); if (!el) return; const [x, y] = ctr(el);
  if (kind === 'gem') { sparks(x, y, 14, ['#00e701', '#b6ffb6', '#fff'], {sp: 4.5, life: 26}); shock(x, y, '#00e701', 38); }
  else if (kind === 'boom') { shock(x, y, '#ff4d4d', 150); shock(x, y, '#ffb703', 90); sparks(x, y, 54, ['#ff4d4d', '#ff9f1a', '#ffd23f', '#fff'], {sp: 10, life: 44, up: 2}); }
  else sparks(x, y, 12, ['#ff4d4d', '#ff9f1a'], {sp: 4, life: 24});
}
function staggerReveal(i) {
  const fin = MC.slice(), tok = ++REVEAL;
  if (MOTION.matches) { paintCells(false); return; }
  MC = fin.map((c, j) => (j === i || c === 'gem') ? c : ''); paintCells();
  const ms = fin.map((c, j) => c === 'mine dim' ? j : -1).filter(j => j >= 0);
  ms.forEach((j, n) => setTimeout(() => { if (tok !== REVEAL || MG || S.route !== 'mines') return; MC[j] = fin[j]; paintCells(); cellFx(j, 'pop'); tone(220 + n * 28, .08, 'square', .04); }, 165 + n * 30));
  setTimeout(() => { if (tok !== REVEAL || MG || S.route !== 'mines') return; MC = fin; paintCells(); }, 165 + ms.length * 30 + 110);
}
function vMines() {
  REVEAL++; MG = S.me.mines; MC = Array(25).fill('');
  if (MG) MG.opened.forEach(i => MC[i] = 'gem');
  drawMines(true);
}
function drawMines(full) {
  const L = S.cfg.mines_levels, act = !!MG;
  if (full) {
    $('#main').innerHTML = head('mines', 'Открывай камни и не наступи на мину') +
      `<div id="mstat"></div><div class="stage mine-stage"><div class="mg" id="mg">${MC.map((c, i) => `<button class="cell" data-i="${i}" aria-label="Клетка ${i + 1}: закрыта"></button>`).join('')}</div><div class="res" id="res" role="status"></div></div><div id="mctl"></div>`;
    $('#mg').onclick = e => { const c = e.target.closest('.cell'); if (c) openCell(+c.dataset.i); };
  }
  paintCells(!full);
  $('#mstat').innerHTML = act ? `<div class="mstat"><div><small>Ставка</small><b class="num">${fmt(MG.bet)}</b></div><div><small>Икс</small><b class="num">x${MG.mult.toFixed(2)}</b></div><div><small>Забрать</small><b class="num" style="color:var(--g)">${fmt(MG.payout)}</b></div></div>` : '';
  $('#mctl').innerHTML = act
    ? `<button class="btn g" id="cash" ${MG.opened.length ? '' : 'disabled'}>Забрать ${fmt(MG.payout)}</button>`
    : `<div class="card"><div class="lbl"><span>Мин на поле</span></div><div class="seg" id="diff">${L.map(l => `<button data-d="${l}" class="${S.mdiff === l ? 'on' : ''}">${l}</button>`).join('')}</div></div>${betBox()}<button class="btn g" id="start">${I.play}Начать игру</button>`;
  if (act) $('#cash').onclick = cashout;
  else {
    bindBet();
    $('#diff').onclick = e => { const b = e.target.closest('[data-d]'); if (!b) return; S.mdiff = +b.dataset.d; sfx.click(); document.querySelectorAll('#diff button').forEach(x => x.classList.toggle('on', x === b)); };
    $('#start').onclick = startMines;
  }
}
function paintCells(animate = true) {
  document.querySelectorAll('#mg .cell').forEach((el, i) => {
    const c = MC[i], was = el.dataset.s || '';
    if (c === was) return; el.dataset.s = c;
    el.className = 'cell ' + (c || '') + (c && animate ? ' reveal' : '');
    el.setAttribute('aria-label', `Клетка ${i + 1}: ${c.startsWith('gem') ? 'кристалл' : c.startsWith('mine') ? 'мина' : 'закрыта'}`);
    el.innerHTML = c === 'gem' || c === 'gem dim' ? I.gem : c === 'mine' || c === 'mine dim' ? I.mine : '';
  });
}
function syncMines(game) {
  S.me.mines = game;
  vMines();
}
async function minesAction(path, body) {
  try { return await api(path, body); }
  catch (e) {
    if (['active', 'no_game', 'net', 'server'].includes(e.code)) {
      try { syncMines((await api('mines/state', {}, 1)).game); } catch (_) {}
    }
    throw e;
  }
}
function startMines() {
  guard(async () => {
    const bet = getBet(); if (!bet) return;
    const r = await minesAction('mines/start', {diff: S.mdiff, bet});
    REVEAL++; MG = r.game; MC = Array(25).fill(''); S.me.mines = MG; S.me.user.spent += bet; setBal(r.balance); sfx.click();
    drawMines(true);
  });
}
function openCell(i) {
  if (!MG || MC[i] || S.busy) return;
  guard(async () => {
    const r = await minesAction('mines/open', {idx: i});
    if (r.status === 'safe') { MG = r.game; S.me.mines = MG; MG.opened.forEach(j => MC[j] = 'gem'); sfx.gem(); tone(700 + MG.opened.length * 45, .1, 'sine', .05, .05); drawMines(false); cellFx(i, 'gem'); return; }
    if (r.status === 'dup') { syncMines(r.game); return; }
    endMines(r, r.status === 'win');
    if (r.status === 'boom') { MC[i] = 'mine'; sfx.boom(); try { tg.HapticFeedback.notificationOccurred('error'); } catch (e) {} const mg = $('#mg'); if (mg) { mg.classList.remove('quake'); void mg.offsetWidth; mg.classList.add('quake'); } }
    setBal(r.balance);
    if (r.status === 'boom') { staggerReveal(i); cellFx(i, 'boom'); } else { paintCells(); const mgb = $('#mg'); if (mgb) { const [mx, my] = ctr(mgb); coinRain(mx, my, 40); } }
    rec(r.bet, r.status === 'win' ? r.payout : 0, {counted: true, gems: r.opened.length});
    if (r.status === 'win') { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(100); }
    else result(false, 'Мина · −' + fmt(r.bet));
  });
}
function endMines(r, ok) {
  MC = Array(25).fill('');
  r.opened.forEach(i => MC[i] = 'gem');
  r.mines.forEach(i => { if (!MC[i]) MC[i] = 'mine dim'; });
  for (let i = 0; i < 25; i++) if (!MC[i]) MC[i] = 'gem dim';
  MG = null; S.me.mines = null; drawMines(false);
}
function cashout() {
  guard(async () => {
    const r = await minesAction('mines/cashout');
    endMines(r, true); setBal(r.balance); rec(r.bet, r.payout, {counted: true, gems: r.opened.length});
    const net = r.payout - r.bet;
    if (net > 0) { result(true, 'x' + r.mult.toFixed(2) + ' · +' + fmt(net) + ' крон'); confetti(r.mult >= 3 ? 90 : 40); }
    else if (net < 0) result(false, 'x' + r.mult.toFixed(2) + ' · −' + fmt(-net) + ' крон');
    else { $('#res').className = 'res'; $('#res').textContent = 'Ставка вернулась'; }
    const mgc = $('#mg'); if (mgc) { const [mx, my] = ctr(mgc); coinRain(mx, my - 20, Math.min(40, 14 + Math.round(r.mult * 3))); shock(mx, my, '#00e701', 130); }
  });
}

/* ---------- ракета ---------- */
let rocketBox = null, rocketFrame = 0, rocketTimer = 0, rocketRev = 0, rocketAnchor = 0, rocketTarget = 0, rocketRoundId = null, rocketLastFrame = 0, rocketShown = 1, rocketPendingId = null, rocketInitial = false, rocketFail = 0;
const ROCKET_SHIP = `<svg viewBox="0 0 64 64" fill="none" aria-hidden="true"><defs><linearGradient id="rocket-metal" x1="14" y1="22" x2="53" y2="50" gradientUnits="userSpaceOnUse"><stop stop-color="#fff"/><stop offset="1" stop-color="#9899ec"/></linearGradient></defs><path d="M26 42c-12 0-13 12-14 15 6-1 14-3 15-11" fill="#ffb36b"/><path d="M26 39c-9 0-15 4-17 11l14-4m6-4c0 11 4 11 2 14 7-3 11-9 13-21" fill="#ae75ff"/><path d="M21 39C26 19 43 9 56 8c0 16-8 32-27 39z" fill="url(#rocket-metal)" stroke="#e9e9ff" stroke-width="1.7"/><path d="M50 10c2 0 4-1 6-2 0 5-1 9-3 13l-10-10 7-1Z" fill="#ee83aa"/><circle cx="40" cy="26" r="6" fill="#3b3e8b" stroke="#d5deff" stroke-width="2"/><path d="M27 42l-5 5m0-4-9 9" stroke="#fff0c1" stroke-width="2" stroke-linecap="round"/></svg>`;
function rocketId() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b=>b.toString(16).padStart(2,'0')).join('');
}
function rocketVisible() { return S.route === 'rocket' && Boolean($('#rstage')); }
addEventListener('resize',()=>{ if (rocketVisible()) { rocketBox=$('#rfield').getBoundingClientRect(); rocketGraph(S.rocket?.mult || (S.rocket?.status === 'flying' && !MOTION.matches ? rocketShown : 1)); } });
function rocketStop() { cancelAnimationFrame(rocketFrame); clearTimeout(rocketTimer); rocketRev++; }
function rocketApply(r, mid) {
  const before = S.rocket, startedHere = Boolean(rocketPendingId && r.game?.round === rocketPendingId);
  S.rocket = r.game;
  if (r.game?.status === 'flying') {
    rocketTarget = mid - r.game.elapsed;
    if (rocketRoundId !== r.game.round) {
      rocketRoundId = r.game.round; rocketAnchor = rocketTarget; rocketLastFrame = 0; rocketShown = 1;
    }
  } else { rocketRoundId = null; rocketLastFrame = 0; }
  setBal(r.balance); S.me.user.spent = r.spent;
  if (r.game?.round === rocketPendingId) rocketPendingId = null;
  if (r.game && r.game.status !== 'flying') {
    const rGame = r.game;
    if (startedHere || (before?.status === 'flying' && before.round === rGame.round)) {
      const net = rGame.payout-rGame.bet;
      rec(rGame.bet, rGame.payout, {counted:true});
      if (rGame.status === 'cashout') { pushHist('Ракета', net >= 0, `Забрано x${rGame.mult.toFixed(2)}`); sfx.win(); }
      else { pushHist('Ракета', false, `Краш x${rGame.mult.toFixed(2)}`); sfx.lose(); }
    }
  }
  if (rocketVisible()) rocketPaint();
}
function rocketGraph(mult) {
  const progress = Math.max(0, Math.min(1, Math.log(Math.max(1,mult)) / Math.log(S.cfg.rocket.max)));
  const dx = 236*progress, dy = 91*(.28*progress+.72*progress**2);
  const x = 33+dx, y = 123-dy;
  const d = `M33 123Q${(33+dx*.53).toFixed(2)} ${(123-dy*.18).toFixed(2)} ${x.toFixed(2)} ${y.toFixed(2)}`;
  $('#rcurve').setAttribute('d', d);
  $('#rcurve-shadow').setAttribute('d', d+`V145H33Z`);
  const flare=$('#rflare'); flare.setAttribute('cx',x); flare.setAttribute('cy',y);
  const box = rocketBox || $('#rfield').getBoundingClientRect();
  $('#rship').style.transform = `translate3d(${(x/300*box.width).toFixed(2)}px,${(y/154*box.height).toFixed(2)}px,0) translate(-51%,-55%)${S.rocket?.status==='crash'?' rotate(54deg)':''}`;
}
function rocketAnimate(now = performance.now()) {
  if (!rocketVisible() || S.rocket?.status !== 'flying') return;
  const dt = rocketLastFrame ? Math.min(100, Math.max(0,now-rocketLastFrame)) : 16;
  rocketLastFrame=now;
  rocketAnchor += (rocketTarget-rocketAnchor)*Math.min(.33, dt*.006);
  const mult = Math.min(S.cfg.rocket.max,Math.max(rocketShown,Math.exp(S.cfg.rocket.rate*Math.max(0,now-rocketAnchor))));
  rocketShown=mult;
  const cents = Math.floor(mult*100), text = 'x'+(cents/100).toFixed(2), el = $('#rvalue');
  if (el.textContent !== text) { el.textContent = text; $('#rcash').textContent = `Забрать · ≈ ${fmt(Math.floor(S.rocket.bet*cents/100))}`; }
  if (!MOTION.matches) rocketGraph(mult);
  rocketFrame = requestAnimationFrame(rocketAnimate);
}
function rocketPaint() {
  cancelAnimationFrame(rocketFrame);
  const g = S.rocket, flying = g?.status === 'flying';
  const stage = $('#rstage'), msg = $('#rmsg'), start = $('#rlaunch'), cash = $('#rcash');
  stage.dataset.flight = g?.status || 'idle';
  start.hidden = flying; cash.hidden = !flying;
  start.disabled = S.busy || !rocketInitial; cash.disabled = S.busy;
  $('#rcontrols').hidden = flying;
  if (!flying) { $('#rcash').textContent = 'Забрать'; $('#rvalue').textContent = 'x'+(g?.mult || 1).toFixed(2); rocketGraph(g?.mult || 1); }
  else if (MOTION.matches) rocketGraph(1);
  msg.textContent = !rocketInitial ? (rocketFail ? 'Не удалось узнать состояние. Повторяем…' : 'Загружаем раунд…') :
    flying ? `В полёте · ставка ${fmt(g.bet)} крон` :
    g?.status === 'crash' ? `Краш · −${fmt(g.bet)} крон` :
    g?.status === 'cashout' ? `Забрано ${fmt(g.payout)} крон` : 'Ракета готова к старту';
  if (flying) rocketAnimate();
}
function rocketPoll(delay = 450) {
  clearTimeout(rocketTimer);
  if (!rocketVisible()) return;
  rocketTimer = setTimeout(async () => {
    if (!rocketVisible()) return;
    if (S.busy || document.hidden) { rocketPoll(500); return; }
    const rev = rocketRev, t = performance.now();
    try {
      const r = await api('rocket/state', {}, 1);
      if (rev !== rocketRev || !rocketVisible()) return;
      rocketFail = 0; rocketInitial = true;
      rocketApply(r, (performance.now()+t)/2);
      if (r.game?.status === 'flying') rocketPoll();
    } catch (e) {
      if (rev !== rocketRev || !rocketVisible()) return;
      rocketFail++;
      if (e.code === 'auth' || e.code === 'banned') { fatal(e.message, false); return; }
      if (!rocketInitial) rocketPaint();
      rocketPoll(Math.min(3500, 650*rocketFail));
    }
  }, delay);
}
function vRocket() {
  $('#main').innerHTML = `${head('rocket','Множитель растёт до краша')}
    <div class="stage rocket-stage" id="rstage" data-flight="idle">
      <div class="rocket-field" id="rfield" aria-hidden="true"><svg class="rocket-line" viewBox="0 0 300 154" preserveAspectRatio="none"><defs><linearGradient id="rocket-path-fill" x1="0%" y1="0%" x2="0%" y2="100%"><stop stop-color="var(--flight)" stop-opacity=".35"/><stop offset="1" stop-color="var(--flight)" stop-opacity="0"/></linearGradient></defs><path id="rcurve-shadow" fill="url(#rocket-path-fill)"/><path id="rcurve" d="M33 123" fill="none" vector-effect="non-scaling-stroke"/><circle id="rflare" r="3" cx="33" cy="123"/></svg><span id="rship">${ROCKET_SHIP}</span></div>
      <div class="rocket-info"><span>Коэффициент</span><strong id="rvalue" class="num">x1.00</strong><small id="rmsg" role="status">Загружаем раунд…</small></div>
    </div><div id="rcontrols">${betBox()}</div>
    <button class="btn g" id="rlaunch" disabled>Запустить ракету</button><button class="btn g" id="rcash" hidden>Забрать</button>
    <p class="note rocket-note">Забери кроны до краша. Если ракета упадёт раньше, ставка сгорит. Максимум ×${S.cfg.rocket.max}. Время и выплату определяет сервер.</p>`;
  rocketInitial = false; rocketFail = 0; rocketRoundId = null; S.rocket = null; rocketBox = $('#rfield').getBoundingClientRect();
  bindBet();
  const act = async (path, body) => {
    if (S.busy) return;
    rocketStop();
    await guard(async () => {
      rocketPaint();
      const t = performance.now();
      try {
        const r = await api(path, body, 1);
        rocketApply(r, (t+performance.now())/2);
      } catch (e) {
        if (path === 'rocket/start' && e.code !== 'net' && e.code !== 'server') rocketPendingId = null;
        throw e;
      }
    });
    if (rocketVisible()) { rocketPaint(); rocketPoll(0); }
  };
  $('#rlaunch').onclick = () => {
    const bet = getBet(); if (!bet) return;
    rocketPendingId ||= rocketId();
    act('rocket/start', {bet, round:rocketPendingId});
  };
  $('#rcash').onclick = () => { if (S.rocket?.status === 'flying') act('rocket/cashout',{round:S.rocket.round}); };
  rocketPaint(); rocketPoll(0);
}

/* ---------- запуск ---------- */
function fatal(msg, retry = true) {
  const b = $('#boot'); b.style.display = 'grid';
  b.innerHTML = `<div><p>${esc(msg)}</p>${retry ? '<button class="btn g" style="margin-top:16px" onclick="location.reload()">Обновить</button>' : ''}<p style="font-size:11px;opacity:.6;margin-top:14px;max-width:320px;word-break:break-word">${esc(window.diagText())}</p></div>`;
}
let loaded = false;
setTimeout(() => { if (!loaded) fatal('Сервер долго отвечает. Попробуй обновить.'); }, 20000);
function saveSession(token) {
  if (typeof token !== 'string' || !token) throw new Error(ERR.server);
  SESS = token; try { localStorage.setItem('sess', SESS); } catch (e) {}
}
async function boot() {
  const inTg = !!(window.TelegramWebviewProxy || (tg && tg.platform && tg.platform !== 'unknown') || /tgWebApp/.test(location.hash + location.search) || /Telegram/i.test(navigator.userAgent));
  DIAG.st = 'ожидание данных Telegram';
  for (let i = 0; !INIT && inTg && i < 25; i++) { await sleep(150); INIT = readInit(); }   // внутри Telegram ждём данные, а не заводим гостя
  if (!INIT) {
    let t = ''; try { t = new URLSearchParams(location.search).get('t') || ''; } catch (e) {}
    try {
      if (t) {
        const d = await api('session/claim', {t});
        saveSession(d.token);
        const url = new URL(location.href); url.searchParams.delete('t'); history.replaceState(null, '', url.pathname + url.search + url.hash);
      } else if (inTg) {
        loaded = true; return fatal('Telegram не передал данные для входа. Закрой игру и открой её снова.', false);
      } else if (!SESS) {
        saveSession((await api('session/new')).token);
      }
    } catch (e) { loaded = true; return fatal(e.message || ERR.net, !['limit', 'link'].includes(e.code)); }
  }
  try {
    S.me = await api('me', {}, 4);
  } catch (e) {
    loaded = true;
    if (!INIT && e.code === 'auth') return fatal('Сессия браузера истекла. Для входа в аккаунт Telegram запроси новую ссылку через /web.', false);
    return fatal(e.message);
  }
  loaded = true;
  try {
  S.cfg = S.me.config; setDaily(S.me.daily); S.bet = Math.max(S.cfg.min_bet, S.cfg.presets[2] || 100);
  loadLocal(); sectorLoad();
  $('#uid').textContent = S.me.user.display_id; setBal(S.me.user.balance, false);
  { const nm = S.me.user.username ? '@' + S.me.user.username : 'ID ' + S.me.user.display_id; let h = 0; for (const ch of nm) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    const av = $('#avt'); av.textContent = Array.from(S.me.user.username || '#')[0].toUpperCase(); av.style.setProperty('--avatar', AVC[h % AVC.length]); }
  $('#idc').onclick = () => copy(String(S.me.user.display_id));
  $('#boot').style.display = 'none'; renderLive();
  let g = ''; try { g = new URLSearchParams(location.search).get('g') || ''; } catch (e) {}
  drawNav(); go(TITLES[g] ? g : S.me.mines ? 'mines' : 'lobby');
  const tick = () => {
    if (S.busy || S.me.daily.left <= 0) return;
    const prev = S.me.daily.left;
    S.me.daily.left = Math.max(0, Math.ceil((dailyUntil - Date.now()) / 1000));
    if (S.route === 'bonus' && (S.me.daily.left === 0 || Math.ceil(prev / 60) !== Math.ceil(S.me.daily.left / 60))) drawDaily();
    if (S.route === 'lobby' && (!S.me.daily.left || Math.ceil(prev / 60) !== Math.ceil(S.me.daily.left / 60))) sectorUpdateBonus();
    if (!S.me.daily.left) drawNav();
  };
  setInterval(tick, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
  window.__booted = true;
  } catch (e) { DIAG.err = String((e && e.message) || e); return fatal('Ошибка запуска: ' + DIAG.err); }
}
boot().catch(e => { DIAG.err = String((e && e.message) || e); fatal('Ошибка загрузки: ' + DIAG.err); });
/* ===== КОНЕЦ ЧАСТИ 2 из 2 ===== */
