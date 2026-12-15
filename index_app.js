/* ---------- тема ---------- */
const PRESETS = {
  'Классика': {g: '#00e701', bg: '#0f212e', menu: '#0b1822'},
  'Синий': {g: '#3b82f6', bg: '#0e1a2b', menu: '#0a1220'},
  'Фиолетовый': {g: '#a855f7', bg: '#1a1530', menu: '#120e24'},
  'Золото': {g: '#ffb703', bg: '#1c1a14', menu: '#13110c'},
  'Красный': {g: '#ff4d4d', bg: '#1f1417', menu: '#160d10'},
  'Графит': {g: '#e5e7eb', bg: '#17181c', menu: '#101114'}
};
let TH = Object.assign({sh: 40}, PRESETS['Классика']);
try { Object.assign(TH, JSON.parse(localStorage.getItem('theme') || '{}')); } catch (e) {}
const hx = c => { c = c.replace('#', ''); return [0, 2, 4].map(i => parseInt(c.substr(i, 2), 16)); };
const toHex = a => '#' + a.map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
const mix = (a, b, t) => { const x = hx(a), y = hx(b); return toHex(x.map((v, i) => v + (y[i] - v) * t)); };
function applyTheme() {
  const r = document.documentElement.style, lum = c => { const [R, G, B] = hx(c); return (R * .299 + G * .587 + B * .114); };
  const set = (k, v) => r.setProperty(k, v);
  set('--ghi', mix(TH.g, '#ffffff', .28)); set('--g', TH.g); set('--g2', mix(TH.g, '#000000', .12)); set('--gsh', mix(TH.g, '#000000', .35));
  set('--btxt', lum(TH.g) > 140 ? '#0b1822' : '#ffffff'); set('--gglow', mix(TH.g, TH.bg, .5) + '99');
  set('--bg', TH.bg); set('--bg2', TH.menu);
  set('--p', mix(TH.bg, '#ffffff', .07)); set('--p2', mix(TH.bg, '#ffffff', .12)); set('--p3', mix(TH.bg, '#ffffff', .19));
  set('--line', mix(TH.bg, '#ffffff', .22)); set('--sh', TH.sh);
  const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = TH.menu;
  try { tg.setHeaderColor(TH.menu); tg.setBackgroundColor(TH.bg); } catch (e) {}
}
function saveTheme() { try { localStorage.setItem('theme', JSON.stringify(TH)); } catch (e) {} applyTheme(); }
applyTheme();

/* ---------- связь с сервером ---------- */
let CONN = 'ok', failN = 0;
function setConn(st) {
  const d = $('#conn'), b = $('#banner'); if (!d) return;
  const was = CONN; CONN = st;
  d.className = 'dot ' + (st === 'ok' ? '' : st === 'wait' ? 'wait' : 'off');
  if (st === 'ok' && was !== 'ok') { b.textContent = 'Связь восстановлена'; b.className = 'banner on ok'; setTimeout(() => b.classList.remove('on'), 1800); }
  else if (st !== 'ok') { b.textContent = st === 'wait' ? 'Связь нестабильна, переподключаюсь…' : 'Нет связи с сервером. Переподключаюсь…'; b.className = 'banner on'; }
}
async function pingNow() {
  try {
    const p = await api('ping', {g: S.route}, 1);
    failN = 0; setConn('ok');
    if (!S.busy) { setBal(p.balance, false); S.me.online = p.online; S.me.total = p.total; if (p.games) { S.me.games = p.games; paintOnline(); } renderLive(); const nf = JSON.stringify(p.feed || []); if (nf !== JSON.stringify(S.me.feed || [])) { S.me.feed = p.feed || []; const fe = $('#feed'); if (fe) fe.innerHTML = feedHTML(); } }
    return true;
  } catch (e) { failN++; setConn(failN > 1 ? 'off' : 'wait'); return false; }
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
  cancelAnimationFrame(balAnim);
  if (from !== n) { const b = $('#balbox'); b.classList.remove('up', 'dn'); void b.offsetWidth; b.classList.add(n > from ? 'up' : 'dn'); }
  if (!anim || from === n) { el.textContent = fmt(n); return; }
  const t0 = performance.now(), dur = 600;
  const step = t => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3); el.textContent = fmt(Math.round(from + (n - from) * e)); if (k < 1) balAnim = requestAnimationFrame(step); };
  balAnim = requestAnimationFrame(step);
}
async function guard(fn) {
  if (S.busy) return;
  S.busy = true;
  try { return await fn(); } catch (e) { toast(e.message || ERR.server); if (e.code === 'net' || e.code === 'server') setTimeout(pingNow, 800); }
  finally { S.busy = false; }
}
const GAMES = [
  {k: 'mines', t: 'Мины', s: 'Открывай камни, забирай икс', chip: 'до x1000+', art: ART.mines, c: 't1', ac: '#34d399', tag: 'HOT', hit: 1},
  {k: 'fish', t: 'Рыбалка', s: 'Что клюнет на этот раз?', chip: 'до x100', art: ART.fish, c: 't5', ac: '#38bdf8', tag: 'NEW', hit: 1},
  {k: 'wheel', t: 'Колесо', s: 'Крути и забирай', chip: 'до x10', art: ART.wheel, c: 't2', ac: '#a78bfa', hit: 1},
  {k: 'upgrader', t: 'Апгрейдер', s: 'Шанс на твой выбор', chip: 'до 75%', art: ART.upg, c: 't3', ac: '#2dd4bf'},
  {k: 'basket', t: 'Баскетбол', s: 'Шанс 50%', chip: 'x1.9', art: ART.basket, c: 't4', ac: '#fb923c'},
  {k: 'football', t: 'Футбол', s: 'Шанс 50%', chip: 'x1.9', art: ART.foot, c: 't6', ac: '#4ade80'},
  {k: 'dice', t: 'Кости', s: 'Шанс 30%', chip: 'x3.1', art: ART.dice, c: 't7', ac: '#f472b6'}
];
const TITLES = Object.fromEntries(GAMES.map(g => [g.k, g.t]));

/* ---------- навигация ---------- */
function drawNav() {
  const tabs = [['lobby', 'Игры', I.home], ['top', 'Топ', I.top], ['bonus', 'Бонусы', I.gift], ['profile', 'Профиль', I.user]];
  const base = ['lobby', 'top', 'bonus', 'profile'].includes(S.route) ? S.route : 'lobby';
  const dl = S.me && S.me.daily && S.me.daily.left <= 0;
  const bi = Math.max(0, tabs.findIndex(t => t[0] === base));
  $('#nav').style.setProperty('--i', bi);
  $('#nav').innerHTML = tabs.map(t => `<button data-go="${t[0]}" class="${base === t[0] ? 'on' : ''}">${t[2]}<span>${t[1]}</span>${t[0] === 'bonus' && dl ? '<i class="nb"></i>' : ''}</button>`).join('');
}
function go(r) {
  if (S.busy && r !== S.route) return;
  S.route = r; drawNav(); sfx.click();
  const m = $('#main'); m.scrollTop = 0; m.classList.remove('in'); void m.offsetWidth; m.classList.add('in');
  setTimeout(pingNow, 150);
  ({lobby: vLobby, top: vTop, bonus: vBonus, profile: vProfile, mines: vMines, wheel: vWheel, upgrader: vUpg, fish: vFish,
    basket: () => vInstant('basket'), football: () => vInstant('football'), dice: () => vInstant('dice')}[r] || vLobby)();
}
document.addEventListener('click', e => {
  const g = e.target.closest('[data-go]'); if (g) go(g.dataset.go);
});
const head = (k, sub) => `<div class="gh"><button class="back" data-go="lobby">${I.back}</button><div><b>${TITLES[k]}</b><small>${sub}</small></div></div>`;

/* ---------- ставка ---------- */
function betBox() {
  return `<div class="card"><div class="lbl"><span>Ставка</span><span class="num">Мин. ${S.cfg.min_bet}</span></div>
  <input class="inp num" id="bet" inputmode="numeric" autocomplete="off" value="${S.bet}">
  <div class="presets"><button data-b="min">Мин</button><button data-b="half">½</button><button data-b="x2">×2</button><button data-b="max">Макс</button></div></div>`;
}
function bindBet(onChange) {
  const inp = $('#bet'); if (!inp) return;
  const set = v => { v = Math.max(0, Math.floor(v)); S.bet = v; inp.value = v || ''; onChange && onChange(); };
  inp.oninput = () => { S.bet = parseInt(inp.value.replace(/\D/g, '')) || 0; onChange && onChange(); };
  document.querySelectorAll('[data-b]').forEach(b => b.onclick = () => {
    const t = b.dataset.b; sfx.click();
    set(t === 'min' ? S.cfg.min_bet : t === 'half' ? S.bet / 2 : t === 'x2' ? S.bet * 2 : S.bal);
  });
}
function getBet() {
  const b = S.bet;
  if (!b || b < S.cfg.min_bet) { toast('Минимальная ставка ' + S.cfg.min_bet); return 0; }
  if (b > S.bal) { toast(ERR.funds); return 0; }
  return b;
}
function result(win, text) {
  pushHist(TITLES[S.route] || S.route, win, text);
  const r = $('#res'); if (!r) return;
  r.className = 'res ' + (win ? 'w' : 'l'); r.innerHTML = `<i class="rf">${smiley(win ? 'joy' : 'sad')}</i>${esc(text)}`; floatNum(r, text, win);
  if (win) { sfx.win(); } else sfx.lose();
}

/* ---------- лента, история ---------- */
function feedHTML() {
  const f = S.me.feed || [], GN = {mines: 'Мины', wheel: 'Колесо', upgrader: 'Апгрейдер', fish: 'Рыбалка', basket: 'Баскетбол', football: 'Футбол', dice: 'Кости', dart: 'Дартс', bowl: 'Боулинг', slot: 'Слоты'};
  if (!f.length) return '<div class="none">Лента крупных выигрышей. Станешь в ней первым?</div>';
  const one = f.map(w => `<span>${esc(w.n)} · ${GN[w.g] || w.g} <b>x${w.m}</b> <em>+${fmt(w.p)}</em></span>`).join('');
  return `<div class="trk" style="--d:${Math.max(18, f.length * 5)}s">${one}${one}</div>`;
}
function renderLive() {
  const el = $('#live'); if (!el || !S.me) return;
  el.innerHTML = `<i class="pulse"></i><span class="on">ОНЛАЙН</span><b class="cnt num">${fmt(S.me.online)}</b><span class="sp"></span><span class="tot">Игроков <b class="num">${fmt(S.me.total)}</b></span>`;
}
let HIST = [];
function pushHist(g, win, text) {
  HIST.unshift({g, w: win, t: text}); HIST = HIST.slice(0, 20);
  saveLocal();
}

/* ---------- статистика, достижения, большие выигрыши (хранится на устройстве, отдельно для каждого аккаунта) ---------- */
const todayKey = () => new Date().toISOString().slice(0, 10);
let ST = {day: todayKey(), pl: 0, games: 0, wins: 0, streak: 0, best: 0, total: 0}, ACH = {};
const LKEY = () => 'cron_' + (S.me ? S.me.user.id : 0);
function loadLocal() {
  ST = {day: todayKey(), pl: 0, games: 0, wins: 0, streak: 0, best: 0, total: 0}; ACH = {}; HIST = [];
  try {
    const d = JSON.parse(localStorage.getItem(LKEY()) || '{}');
    if (d.st) Object.assign(ST, d.st); if (d.ach) ACH = d.ach; if (d.hist) HIST = d.hist;
  } catch (e) {}
  if (ST.day !== todayKey()) Object.assign(ST, {day: todayKey(), pl: 0, games: 0, wins: 0});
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
function greet() { const h = new Date().getHours(); return h < 5 ? 'Доброй ночи' : h < 12 ? 'Доброе утро' : h < 18 ? 'Добрый день' : 'Добрый вечер'; }
function heroHTML() {
  const u = S.me.user, pl = ST.pl;
  return `<div class="hero"><div class="hrow">
    <div class="hi"><small>${greet()}</small><b>${u.username ? '@' + esc(u.username) : 'Игрок'}</b>
      <div class="hb">Баланс <b class="num">${fmt(S.bal)}</b> крон</div></div>
    <div class="vring"><div class="vn mc">${smiley(ST.pl > 0 ? 'joy' : 'cool')}</div></div></div>
    <div class="hstats">
      <div class="hs"><b class="num ${pl > 0 ? 'pos' : pl < 0 ? 'neg' : ''}">${pl > 0 ? '+' : ''}${fmt(pl)}</b><small>Сегодня</small></div>
      <div class="hs"><b class="num">${ST.streak > 1 ? '<i class="sfl">' + IC.flame + '</i>' : ''}${ST.streak}</b><small>Серия побед</small></div>
      <div class="hs"><b class="num">${ST.best >= 1 ? 'x' + (ST.best >= 10 ? Math.round(ST.best) : ST.best.toFixed(1)) : '—'}</b><small>Лучший икс</small></div>
    </div></div>`;
}
function onlTxt(n) { return n > 0 ? `${fmt(n)} играют` : 'свободно'; }
function paintOnline() {
  const g = (S.me && S.me.games) || {};
  document.querySelectorAll('[data-onl]').forEach(el => { const n = g[el.dataset.onl] || 0; el.classList.toggle('z', !n); el.lastChild.textContent = onlTxt(n); });
}
function vLobby() {
  const g = S.me.games || {};
  const cont = S.me.mines ? `<button class="cont" data-go="mines"><span class="ci">${ART.mines}</span><div style="flex:1"><b>Продолжить игру в Мины</b><small>Ставка ${fmt(S.me.mines.bet)} · открыто ${S.me.mines.opened.length}</small></div><span class="btn g s" style="pointer-events:none">Играть</span></button>` : '';
  $('#main').innerHTML = `
  <div class="feed" id="feed">${feedHTML()}</div>
  ${cont}
  <div class="sech"><h2>Игры</h2><span class="onn"><i></i>${fmt(S.me.online || 0)} онлайн</span></div>
  <div class="ggrid">${GAMES.map(x => `<button class="gc" style="--ac:${x.ac}" data-go="${x.k}"><div class="art">${x.art}</div><span class="onl ${g[x.k] ? '' : 'z'}" data-onl="${x.k}"><i></i>${onlTxt(g[x.k] || 0)}</span>${x.tag ? `<span class="tg">${x.tag}</span>` : ''}<b>${x.t}</b></button>`).join('')}</div>
  ${HIST.length ? `<div class="sech"><h2>Недавно</h2></div><div class="recent">${HIST.slice(0, 8).map(x => `<span class="${x.w ? 'w' : 'l'}">${esc(x.g)} ${esc(x.t)}</span>`).join('')}</div>` : ''}
  <p class="note" style="text-align:center;margin:16px 0 0">Крон — виртуальная валюта, вывода нет.</p>`;
}
function vBonus() {
  const ref = S.me.ref;
  $('#main').innerHTML = `<h2>Бонусы</h2>
  <div class="card"><div class="lbl"><span>Твой баланс</span></div><div class="tb num">${fmt(S.bal)} <small>крон</small></div>
    <p class="note" style="margin:6px 0 0">Крон — виртуальная валюта. Пополнять её можно бесплатно: бонусом, промокодом или приглашением друзей.</p></div>
  <div class="card daily" id="daily"></div>
  <div class="card"><div class="lbl"><span>Промокод</span></div>
    <div class="row"><input class="inp" id="pc2" autocapitalize="characters" autocomplete="off" placeholder="Введи код"><button class="btn g" style="width:auto" id="pgo2">OK</button></div></div>
  ${ref ? `<div class="card"><div class="lbl"><span>Пригласить друга</span><span>${ref.count} приглашено</span></div>
    <p class="note" style="margin:0 0 10px">За каждого друга +${fmt(ref.bonus)} крон.</p><button class="btn" id="rcp2">Копировать ссылку</button></div>` : ''}
  <div class="card"><div class="lbl"><span>Закончились кроны?</span></div>
    <p class="note" style="margin:0 0 10px">Напиши в поддержку, если что-то пошло не так.</p><a class="btn" style="text-decoration:none" href="https://t.me/sardelka">Поддержка</a></div>`;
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
    if (r.status === 'ok') { S.me.daily = {left: r.left, streak: r.streak, reward: r.next}; setBal(r.balance); sfx.win(); confetti(50); toast('+' + fmt(r.reward) + ' крон'); }
    else S.me.daily.left = r.left;
    drawDaily();
  });
}

/* ---------- топ ---------- */
const AVC = ['#00e701', '#3b82f6', '#a855f7', '#ffb703', '#ff7a1a', '#14b8a6', '#ec4899'], MEDAL = ['#ffb703', '#cfd8e3', '#cd7f32'];
function avHTML(name, cls, badge) {
  let h = 0; for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const l = /^ID\s/.test(name) ? '#' : (name.replace(/^@/, '')[0] || '?');
  return `<span class="av ${cls || ''}" style="background:${AVC[h % AVC.length]}">${esc(l)}${badge || ''}</span>`;
}
async function vTop() {
  $('#main').innerHTML = `<h2>Топ игроков</h2><div id="tl"><div class="skel" style="margin:0"></div></div>`;
  try {
    const d = await api('top'); if (S.route !== 'top') return;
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
  } catch (e) { $('#tl').innerHTML = `<div class="card"><span class="note">${esc(e.message)}</span></div>`; }
}

/* ---------- профиль ---------- */
function vProfile() {
  const u = S.me.user, ref = S.me.ref;
  $('#main').innerHTML = `
  <div class="card"><div class="lbl"><span>Твой ID</span></div>
    <div class="row"><div class="idbig num">${u.display_id}</div><span class="sp"></span><button class="btn s" id="cpid">${I.copy} Копировать</button></div>
    <p class="note" style="margin:8px 0 0">${S.me.guest ? 'Твой ID на этом устройстве.' : 'Это тот же ID, который показывает бот.'}</p></div>
  <div class="card">
    <div class="kv"><span>Имя</span><b>${u.username ? '@' + esc(u.username) : '—'}</b></div>
    <div class="kv"><span>Баланс</span><b class="num">${fmt(S.bal)}</b></div>
    <div class="kv"><span>Поставлено всего</span><b class="num">${fmt(u.spent)}</b></div>
    <div class="kv"><span>В игре с</span><b>${esc(u.registered || '—')}</b></div></div>
  <div class="card"><div class="lbl"><span>Сегодня</span><span>Игр: ${ST.games} · побед: ${ST.wins}</span></div>
    <div class="kv"><span>Итог дня</span><b class="num" style="color:${ST.pl > 0 ? 'var(--g)' : ST.pl < 0 ? 'var(--red)' : 'inherit'}">${ST.pl > 0 ? '+' : ''}${fmt(ST.pl)}</b></div>
    <div class="kv"><span>Всего игр</span><b class="num">${fmt(ST.total)}</b></div></div>
  <div class="card"><div class="lbl"><span>Достижения</span><span>${Object.keys(ACH).length} из ${ACHS.length}</span></div>
    <div class="achg">${ACHS.map(a => `<div class="ach ${ACH[a[0]] ? 'on' : ''}"><i style="color:${ICC[a[1]]}">${IC[a[1]]}</i><div><b>${a[2]}</b><small>${a[3]}</small></div></div>`).join('')}</div>
    <p class="note" style="margin:10px 0 0">Достижения и статистика хранятся на этом устройстве.</p></div>
  <div class="card"><div class="lbl"><span>Промокод</span></div>
    <div class="row"><input class="inp" id="pc" autocapitalize="characters" autocomplete="off" placeholder="Введи код"><button class="btn g" style="width:auto" id="pgo">OK</button></div></div>
  <div class="card"><div class="lbl"><span>Перевод игроку</span><span>без лимита</span></div>
    <div class="row" style="margin-bottom:8px"><input class="inp" id="txto" autocomplete="off" placeholder="ID или @username"></div>
    <div class="row"><input class="inp" id="txam" inputmode="numeric" autocomplete="off" placeholder="Сумма (500, 1к, все)"><button class="btn g" style="width:auto" id="txgo">Отправить</button></div></div>
  ${ref ? `<div class="card"><div class="lbl"><span>Приглашения</span><span>${ref.count} друзей</span></div>
    <p class="note" style="margin:0 0 10px">За каждого друга +${fmt(ref.bonus)} крон.</p>
    <button class="btn" id="rcp">Копировать ссылку</button></div>` : ''}
  ${HIST.length ? `<div class="card"><div class="lbl"><span>Последние игры</span></div>${HIST.slice(0, 8).map(x => `<div class="hist ${x.w ? 'w' : 'l'}"><span>${esc(x.g)}</span><b>${esc(x.t)}</b></div>`).join('')}</div>` : ''}
  ${S.me.guest ? '<div class="card"><p class="note" style="margin:0">Аккаунт хранится в этом браузере. Если очистить данные сайта, он пропадёт. Перенести игру можно через бота: команда /web.</p></div>' : ''}
  ${S.me.pair ? `<div class="card"><p class="note" style="margin:0 0 10px">ID здесь не совпадает с ботом? Подтверди аккаунт через бота.</p><a class="btn g" href="${esc(S.me.pair)}" style="text-decoration:none">Исправить ID</a></div>` : ''}
  <div class="card"><div class="lbl"><span>Оформление</span></div>
    <div class="themes">${Object.entries(PRESETS).map(([n, p]) => `<button data-th="${n}" title="${n}" style="background:${p.g}" class="${TH.g === p.g && TH.bg === p.bg ? 'on' : ''}"></button>`).join('')}</div>
    <div class="cp"><span>Кнопки и акцент</span><input type="color" id="c_g" value="${TH.g}"></div>
    <div class="cp"><span>Меню (шапка и навигация)</span><input type="color" id="c_menu" value="${TH.menu}"></div>
    <div class="cp"><span>Фон</span><input type="color" id="c_bg" value="${TH.bg}"></div>
    <div class="lbl" style="margin:12px 0 0"><span>Тени</span><span id="shv">${TH.sh}%</span></div>
    <input type="range" id="c_sh" min="0" max="100" value="${TH.sh}">
    <button class="btn s" id="thr" style="margin-top:6px;width:100%">Сбросить</button></div>
  <div class="card"><div class="row"><span>Звук</span><span class="sp"></span><button class="btn s" id="snd">${SND ? 'Включён' : 'Выключен'}</button></div></div>
  <div class="row" style="margin-bottom:10px"><a class="btn" style="text-decoration:none" href="https://t.me/cron_chat">Чат</a>
  <a class="btn" style="text-decoration:none" href="https://t.me/cron_channel">Канал</a></div>
  <div class="row" style="margin-bottom:10px"><a class="btn" style="text-decoration:none" href="https://t.me/sardelka">Поддержка</a>
  ${S.me.is_admin ? '<a class="btn" style="text-decoration:none" id="adm">Админ-панель</a>' : ''}</div>`;
  document.querySelectorAll('[data-th]').forEach(b => b.onclick = () => { Object.assign(TH, PRESETS[b.dataset.th]); saveTheme(); sfx.click(); vProfile(); $('#main').scrollTop = 99999; });
  [['g', 'c_g'], ['menu', 'c_menu'], ['bg', 'c_bg']].forEach(([k, id]) => $('#' + id).oninput = e => { TH[k] = e.target.value; saveTheme(); });
  $('#c_sh').oninput = e => { TH.sh = +e.target.value; $('#shv').textContent = TH.sh + '%'; saveTheme(); };
  $('#thr').onclick = () => { TH = Object.assign({sh: 40}, PRESETS['Классика']); saveTheme(); vProfile(); toast('Оформление сброшено'); };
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
const ez = {in: t => t * t};
function sceneHTML(k) {
  const ball = k === 'basket'
    ? '<circle r="14" fill="#ff7a1a"/><path d="M-14 0h28M0-14v28M-10-10q10 10 0 20M10-10q-10 10 0 20" stroke="#7a3300" stroke-width="1.8" fill="none"/>'
    : '<circle r="14" fill="#fff"/><path d="M0-7l6 4-2 7h-8l-2-7z" fill="#111"/><path d="M0-7v-7M6-3l8-3M4 4l5 8M-4 4l-5 8M-6-3l-8-3" stroke="#111" stroke-width="1.6"/>';
  const ballG = `<g id="bsh" style="transform:translate(50px,172px)"><ellipse rx="13" ry="3.4" fill="#000" opacity=".4"/></g><g id="ball" transform="translate(50 150)"><g id="ballg" style="transform-box:fill-box;transform-origin:center">${ball}</g></g>`;
  const floor = '<rect x="0" y="172" width="300" height="18" fill="#0a1822"/><rect x="0" y="172" width="300" height="2.5" fill="#2f4553"/>';
  if (k === 'basket') return `<svg class="scene" viewBox="0 0 300 190">${floor}
    <g id="bb"><rect x="216" y="10" width="9" height="74" rx="3" fill="#cfd8e3"/><rect x="219" y="38" width="3" height="46" fill="#9aa8b8"/></g>
    ${person('pl', 22, 172, '#ff7a1a', {num: 23})}${ballG}
    <g id="net" style="transform-box:fill-box;transform-origin:50% 0"><path d="M153 81l11 40h36l11-40M160 81l8 40M171 81l5 40M182 81v40M193 81l-5 40M204 81l-8 40M158 96h48M162 110h40" fill="none" stroke="#dfe7ee" stroke-width="1.3" opacity=".85"/></g>
    <g id="rim"><rect x="148" y="75" width="68" height="5.5" rx="2.7" fill="#ff7a1a"/></g></svg>`;
  return `<svg class="scene" viewBox="0 0 300 190">${floor}
    <g id="gnet" style="transform-box:fill-box;transform-origin:50% 50%"><g stroke="#4c6a7c" stroke-width="1"><path d="M178 30v120M206 30v120M234 30v120M262 30v120M150 70h140M150 110h140"/></g></g>
    <g id="post"><rect x="150" y="30" width="140" height="120" fill="none" stroke="#fff" stroke-width="4"/></g>
    ${person('keeper', 215, 146, '#3b82f6', {glove: true, boot: '#222', hair: '#222'})}
    ${person('kk', 22, 172, '#e63946', {num: 9})}${ballG}</svg>`;
}
function vInstant(k) {
  const g = S.cfg.games[k];
  const pip = n => `<div class="dwrap" id="dw"><div class="dice3" id="d3">${Array.from({length: 9}, (_, i) => `<i class="${PIPS[n].includes(i) ? 'on' : ''}"></i>`).join('')}</div><div class="dsh"></div></div>`;
  $('#main').innerHTML = head(k, `Шанс ${Math.round(g.chance * 100)}% · выплата x${g.mult}`) +
    `<div class="stage" id="stage">${k === 'dice' ? pip(3) : sceneHTML(k)}<div class="res" id="res"></div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Играть</button>`;
  bindBet();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#play').disabled = true; sfx.click();
    try {
      const r = await api('instant', {key: k, bet});
      if (k === 'dice') await animDice(r.win); else await animShot(k, r.win);
      setBal(r.balance); rec(r.bet, r.payout);
      const sg = $('#stage'); if (sg) { sg.classList.remove('hitw', 'hitl'); void sg.offsetWidth; sg.classList.add(r.win ? 'hitw' : 'hitl'); }
      if (r.win) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(50); const s2 = $('#stage'); if (s2) { const [x, y] = ctr(s2); coinRain(x, y - 40, 14); } } else result(false, '−' + fmt(r.bet));
    } finally { const p = $('#play'); if (p) p.disabled = false; }
  });
}
async function animDice(win) {
  const w = $('#dw'), d = $('#d3'); d.classList.remove('win', 'lose'); w.classList.remove('roll'); void w.offsetWidth; w.classList.add('roll');
  [345, 655, 966].forEach((t, i) => setTimeout(() => {
    tone(150 + i * 30, .07, 'square', .05);
    const s = w.querySelector('.dsh'); if (s && s.isConnected) { const [x, y] = ctr(s); sparks(x, y, 6, ['#fff', '#cfd8e3'], {sp: 2.4, life: 16, g: .05}); }
  }, t));
  for (let i = 0; i < 10; i++) { setPips(d, 1 + Math.floor(Math.random() * 6)); tone(300 + i * 30, .04, 'square', .025); await sleep(110); }
  setPips(d, win ? 5 + Math.floor(Math.random() * 2) : 1 + Math.floor(Math.random() * 4));
  await sleep(60);
  d.classList.add(win ? 'win' : 'lose');
  const [x, y] = ctr(d);
  shock(x, y, win ? '#00e701' : '#ff4d4d', 90);
  sparks(x, y, win ? 28 : 12, win ? ['#00e701', '#fff', '#ffd23f'] : ['#ff4d4d', '#7a8fa0'], {sp: win ? 7 : 4});
}
function setPips(d, n) { [...d.children].forEach((c, i) => c.classList.toggle('on', PIPS[n].includes(i))); }
/* полёт мяча по участкам: {to, h — высота дуги, ms, e — смягчение по вертикали}; тень едет по полу */
function fly(segs) {
  const ball = $('#ball'), bsh = $('#bsh');
  let p = {x: 50, y: 150}, t0 = 0; const total = segs.reduce((a, s) => a + s.ms, 0), kf = [], sk = [];
  segs.forEach(s => {
    for (let j = kf.length ? 1 : 0; j <= 14; j++) {
      const t = j / 14, te = s.e ? s.e(t) : t;
      const x = p.x + (s.to[0] - p.x) * t, y = p.y + (s.to[1] - p.y) * te - (s.h || 0) * 4 * t * (1 - t);
      const off = Math.min(1, (t0 + t * s.ms) / total), k2 = Math.max(.3, Math.min(1, 1 - (158 - y) / 200));
      kf.push({transform: `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`, offset: off});
      sk.push({transform: `translate(${x.toFixed(1)}px,172px) scale(${k2.toFixed(2)})`, opacity: .5 * k2, offset: off});
    }
    t0 += s.ms; p = {x: s.to[0], y: s.to[1]};
  });
  kf[kf.length - 1].offset = 1; sk[sk.length - 1].offset = 1;
  const o = {duration: total, easing: 'linear', fill: 'forwards'};
  bsh.animate(sk, o);
  $('#ballg').animate([{transform: 'rotate(0)'}, {transform: 'rotate(900deg)'}], {duration: total, easing: 'linear'});
  return ball.animate(kf, o).finished;
}
const shake = (el, dx, ms) => el && el.animate([{transform: 'translate(0,0)'}, {transform: `translate(${dx}px,2px)`}, {transform: `translate(${-dx * .6}px,-1px)`}, {transform: 'translate(0,0)'}], {duration: ms || 320});
async function animShot(k, win) {
  const ball = $('#ball'), bsh = $('#bsh');
  ['keeper', 'pl', 'kk', 'kkl', 'ballg'].forEach(id => { const e = document.getElementById(id); e && e.getAnimations().forEach(a => a.cancel()); });
  const resetBall = () => { ball.getAnimations().forEach(a => a.cancel()); bsh.getAnimations().forEach(a => a.cancel()); ball.style.transform = 'translate(50px,150px)'; bsh.style.transform = 'translate(50px,172px)'; };
  resetBall();
  const pl = k === 'basket' ? 'pl' : 'kk';
  setMood(pl, 'smile'); setMood('keeper', 'smile');
  tone(200, .1, 'triangle', .05);
  if (k === 'basket') {
    const rim = $('#rim'), net = $('#net'), bb = $('#bb');
    $('#pl').animate([{transform: 'translateY(0)'}, {transform: 'translateY(-16px)'}, {transform: 'translateY(0)'}], {duration: 560, easing: 'ease-out'});
    await sleep(170); sfx.whoosh();
    if (win) {
      const a = fly([{to: [182, 62], h: 92, ms: 950}, {to: [182, 156], ms: 380, e: ez.in}, {to: [203, 156], h: 24, ms: 360}, {to: [214, 156], h: 8, ms: 240}]);
      await sleep(1060);
      net.animate([{transform: 'scale(1,1)'}, {transform: 'scale(1.14,1.28)'}, {transform: 'scale(.94,.9)'}, {transform: 'scale(1.03,1.05)'}, {transform: 'scale(1,1)'}], {duration: 700});
      shake(rim, 0, 1); rim.animate([{transform: 'translateY(0)'}, {transform: 'translateY(3px)'}, {transform: 'translateY(0)'}], {duration: 260});
      const [x, y] = ctr(rim); shock(x, y + 6, '#ffb703', 80); sparks(x, y + 16, 24, ['#ffd23f', '#fff', '#ff7a1a'], {sp: 5, up: 2}); sfx.swish();
      await a; setMood(pl, 'joy');
    } else if (Math.random() < .65) {
      const a = fly([{to: [162, 70], h: 95, ms: 900}, {to: [112, 150], h: 72, ms: 620}, {to: [92, 156], h: 20, ms: 330}]);
      await sleep(900);
      rim.animate([{transform: 'translateY(0)'}, {transform: 'translateY(6px)'}, {transform: 'translateY(-2px)'}, {transform: 'translateY(0)'}], {duration: 380});
      const [x, y] = ctr(rim); sparks(x - 20, y, 14, ['#ff7a1a', '#fff'], {sp: 4}); sfx.clank();
      await a; setMood(pl, 'sad');
    } else {
      const a = fly([{to: [198, 42], h: 70, ms: 850}, {to: [128, 156], h: 12, ms: 640}, {to: [108, 156], h: 18, ms: 300}]);
      await sleep(850); shake(bb, 3, 320);
      const [x, y] = ctr(bb); sparks(x - 6, y - 14, 12, ['#fff', '#cfd8e3'], {sp: 4}); sfx.clank();
      await a; setMood(pl, 'sad');
    }
  } else {
    const keeper = $('#keeper'), gn = $('#gnet'), post = $('#post');
    $('#kkl').animate([{transform: 'rotate(30deg)'}, {transform: 'rotate(30deg)', offset: .35}, {transform: 'rotate(-70deg)'}], {duration: 430, easing: 'ease-in'});
    shake($('#kk'), 5, 430);
    await sleep(330); sfx.whoosh();
    const dive = (dx, dy, rot, delay) => keeper.animate([{transform: 'translate(0,0) rotate(0)'}, {transform: `translate(${dx}px,${dy}px) rotate(${rot}deg)`}], {duration: 520, delay, fill: 'forwards', easing: 'ease-out'});
    if (win) {
      dive(-38, 6, -62, 120); setMood('keeper', 'wow');
      const a = fly([{to: [262, 58], h: 26, ms: 720}, {to: [262, 128], ms: 480, e: ez.in}, {to: [255, 146], h: 10, ms: 240}]);
      await sleep(700);
      gn.animate([{transform: 'scale(1)'}, {transform: 'scale(1.07,1.1)'}, {transform: 'scale(.98)'}, {transform: 'scale(1)'}], {duration: 650});
      const [x, y] = ctr(ball); shock(x, y, '#fff', 90); sparks(x, y, 28, ['#fff', '#ffd23f', '#00e701'], {sp: 6}); sfx.swish();
      setMood('keeper', 'sad'); await a; setMood(pl, 'joy');
    } else if (Math.random() < .55) {
      dive(-12, 14, -38, 280);
      const a = fly([{to: [201, 100], h: 24, ms: 760}, {to: [168, 150], h: 34, ms: 520}, {to: [146, 156], h: 12, ms: 260}]);
      await sleep(760); sfx.clank();
      const [x, y] = ctr(ball); sparks(x, y, 14, ['#fff', '#ffd23f'], {sp: 4}); shock(x, y, '#3b82f6', 50);
      setMood('keeper', 'joy'); await a; setMood(pl, 'sad');
    } else {
      dive(34, 8, 55, 120);
      const a = fly([{to: [158, 86], h: 30, ms: 700}, {to: [112, 132], h: 24, ms: 480}, {to: [92, 156], h: 14, ms: 300}]);
      await sleep(700); shake(post, 3, 320); sfx.clank();
      const [x, y] = ctr(ball); sparks(x - 8, y, 14, ['#fff', '#cfd8e3'], {sp: 4});
      setMood('keeper', 'wow'); await a; setMood(pl, 'sad');
    }
  }
  await sleep(450); resetBall();
}

/* ---------- колесо ---------- */
function spinWatch(el, st, ms, ptr) {
  return new Promise(res => {
    const t0 = performance.now(); let last = -1, done = false;
    const fin = () => { if (!done) { done = true; res(); } };
    setTimeout(fin, ms + 80);
    const f = () => {
      if (done) return; if (!el.isConnected) return fin();
      try {
        const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
        const ang = ((Math.atan2(m.b, m.a) * 180 / Math.PI) % 360 + 360) % 360, seg = Math.floor(ang / st);
        if (last >= 0 && seg !== last) {
          tone(520 + (seg % 6) * 35, .03, 'square', .022);
          if (ptr) ptr.animate([{transform: 'translateX(-50%) rotate(0)'}, {transform: 'translateX(-50%) rotate(-26deg)'}, {transform: 'translateX(-50%) rotate(0)'}], {duration: 110});
        }
        last = seg;
      } catch (e) {}
      if (performance.now() - t0 < ms) requestAnimationFrame(f); else fin();
    };
    f();
  });
}
function glowFx(box, win, big) {
  if (!box) return; const [x, y] = ctr(box), col = win ? (big || '#00e701') : '#ff4d4d';
  box.style.setProperty('--wc', col); box.classList.remove('fl', 'qk'); void box.offsetWidth; box.classList.add(win ? 'fl' : 'qk');
  shock(x, y, col, 130); sparks(x, y, win ? 36 : 14, win ? [col, '#fff', '#ffd23f'] : ['#ff4d4d', '#7a8fa0'], {sp: win ? 8 : 4, life: 40});
}

const WCOL = {0: '#2a4252', 0.5: '#3d6278', 1.5: '#0f9d58', 2: '#00c801', 3: '#3b82f6', 5: '#a855f7', 10: '#ffb703'};
function wheelSVG(secs) {
  const n = secs.length, st = 360 / n, R = 96, cx = 100, cy = 100, P = a => [cx + R * Math.sin(a * Math.PI / 180), cy - R * Math.cos(a * Math.PI / 180)];
  let s = '';
  secs.forEach((m, i) => {
    const a0 = i * st, a1 = (i + 1) * st, p0 = P(a0), p1 = P(a1), mid = a0 + st / 2;
    s += `<path d="M100 100L${p0[0].toFixed(2)} ${p0[1].toFixed(2)}A${R} ${R} 0 0 1 ${p1[0].toFixed(2)} ${p1[1].toFixed(2)}z" fill="${WCOL[m] || '#2a4252'}" stroke="#0f212e" stroke-width="1.5"/>`;
    s += `<text transform="rotate(${mid} 100 100) translate(100 28)" text-anchor="middle" font-size="12" font-weight="800" fill="#fff" >x${m}</text>`;
  });
  return `<svg viewBox="0 0 200 200"><g id="wheel" style="transform:rotate(${S.wrot}deg)">${s}</g><circle cx="100" cy="100" r="17" fill="#0f212e" stroke="#2f4553" stroke-width="3"/></svg>`;
}
function vWheel() {
  const secs = S.cfg.wheel.sectors, uniq = [...new Set(secs)].sort((a, b) => a - b);
  $('#main').innerHTML = head('wheel', 'Крути и забирай') +
    `<div class="stage"><div class="wheelw"><div class="ptr"></div>${wheelSVG(secs)}</div><div class="res" id="res"></div>
    <div class="legend">${uniq.map(m => `<span style="color:${m === 0 ? '#8fa1b2' : '#fff'};border-left:4px solid ${WCOL[m] || '#2a4252'}">x${m}</span>`).join('')}</div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Крутить</button>`;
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
      const w = $('#wheel'); void w.getBoundingClientRect(); w.style.transform = `rotate(${S.wrot}deg)`;
      sfx.whoosh();
      await spinWatch(w, st, 4300, document.querySelector('.ptr'));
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
  $('#main').innerHTML = head('upgrader', 'Выбери шанс — чем он ниже, тем больше икс') +
    `<div class="stage"><div class="ring"><svg viewBox="0 0 200 200"><circle cx="100" cy="100" r="84" fill="none" stroke="#2a4252" stroke-width="14"/>
    <circle id="arc" cx="100" cy="100" r="84" fill="none" stroke="#00e701" stroke-width="14" transform="rotate(-90 100 100)"/>
    <g id="arrow" style="transform:rotate(${S.uprot}deg)"><path d="M100 4l-7 14h14z" fill="#fff"/><rect x="98.5" y="18" width="3" height="20" fill="#fff"/></g></svg>
    <div class="c"><div><b class="num" id="uch"></b><br><small id="umul"></small></div></div></div>
    <input type="range" id="usl" min="${U.min_bp}" max="${U.max_bp}" value="${S.upbp}" step="1">
    <div class="seg" style="margin-top:8px">${[10, 25, 50, 75].map(p => `<button data-p="${p}">${p}%</button>`).join('')}</div>
    <div class="res" id="res"></div></div>` + betBox() +
    `<div class="card"><div class="kv" style="padding-top:0"><span>Икс</span><b class="num" id="ux"></b></div><div class="kv" style="border:0;padding-bottom:0"><span>Выигрыш</span><b class="num" id="upay"></b></div></div>
    <button class="btn g" id="play">${I.play}Апгрейд</button>`;
  const upd = () => {
    const bp = S.upbp;
    $('#arc').setAttribute('stroke-dasharray', `${C * bp / 10000} ${C}`);
    $('#uch').textContent = (bp / 100).toFixed(bp < 100 ? 2 : 1) + '%';
    const mult = U.rtp / bp; $('#umul').textContent = 'x' + mult.toFixed(2); $('#ux').textContent = 'x' + mult.toFixed(2);
    $('#upay').textContent = fmt(Math.floor(S.bet * U.rtp / bp));
  };
  $('#usl').oninput = e => { S.upbp = +e.target.value; upd(); };
  document.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { S.upbp = Math.min(U.max_bp, +b.dataset.p * 100); $('#usl').value = S.upbp; upd(); sfx.click(); });
  bindBet(upd); upd();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#play').disabled = true; sfx.click();
    try {
      const r = await api('upgrade', {chance_bp: S.upbp, bet});
      const ang = r.roll / 10000 * 360 + 360 / 10000 / 2;
      S.uprot += 360 * 3 + ((ang - S.uprot) % 360 + 360) % 360;
      const a = $('#arrow'); void a.getBoundingClientRect(); a.style.transform = `rotate(${S.uprot}deg)`;
      sfx.whoosh();
      await spinWatch(a, 14, 2700);
      setBal(r.balance); rec(r.bet, r.payout);
      glowFx(document.querySelector('.ring'), r.win);
      if (r.win) { const [ux, uy] = ctr(document.querySelector('.ring')); coinRain(ux, uy - 30, 18); }
      if (r.win) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(70); } else result(false, '−' + fmt(r.bet));
    } finally { const p = $('#play'); if (p) p.disabled = false; }
  });
}

/* ---------- рыбалка ---------- */
const FISHES = [['Старый ботинок', '#7a5a3a'], ['Водоросли', '#2f7d4f'], ['Пескарь', '#9bb0c1'], ['Плотва', '#c0cdd8'], ['Окунь', '#4caf50'],
  ['Щука', '#2e9e6b'], ['Сом', '#6b7c8f'], ['Тунец', '#3b82f6'], ['Акула', '#7f8fa6'], ['Золотая рыба', '#ffb703']];
function fishSVG(c, boot) {
  if (boot) return `<svg width="84" height="64" viewBox="0 0 84 64"><path d="M18 8h22v26l30 8c6 2 8 8 4 12H18z" fill="${c}"/><rect x="18" y="8" width="22" height="6" fill="#00000033"/></svg>`;
  return `<svg width="96" height="60" viewBox="0 0 96 60"><path d="M6 30c14-24 44-26 62-4l22-14v38L68 36C50 56 20 54 6 30z" fill="${c}"/><circle cx="26" cy="27" r="4" fill="#0f212e"/><path d="M44 16c5 9 5 19 0 28" stroke="#00000040" stroke-width="3" fill="none"/></svg>`;
}
function vFish() {
  const F = S.cfg.fish;
  const tbl = F.map((m, i) => [m, i]).filter(x => x[0] > 0).map(x => `<div><span>${FISHES[x[1]][0]}</span><b>x${x[0]}</b></div>`).join('');
  $('#main').innerHTML = head('fish', 'Закинь удочку и посмотри, что клюнет') +
    `<div class="stage" style="padding:0"><div class="pond" id="pond"><svg viewBox="0 0 300 190" preserveAspectRatio="xMidYMid slice"><path d="M0 40q37-10 75 0t75 0 75 0 75 0V190H0z" fill="#1b5675" opacity=".7"/><path d="M0 70q37-10 75 0t75 0 75 0 75 0" fill="none" stroke="#fff" stroke-opacity=".12" stroke-width="2"/>
    <path d="M0 110q37-10 75 0t75 0 75 0 75 0" fill="none" stroke="#fff" stroke-opacity=".08" stroke-width="2"/>
    <circle class="bub" cx="48" cy="176" r="4"/><circle class="bub" cx="248" cy="182" r="3" style="animation-delay:1.3s"/><circle class="bub" cx="206" cy="170" r="5" style="animation-delay:2.4s"/><circle class="bub" cx="92" cy="186" r="3" style="animation-delay:3s"/>
    <ellipse class="rp" cx="150" cy="72" rx="40" ry="10"/><ellipse class="rp r2" cx="150" cy="72" rx="40" ry="10"/><ellipse class="rp r3" cx="150" cy="72" rx="40" ry="10"/>
    <line x1="150" y1="0" x2="150" id="line" y2="70" stroke="#d7e3ec" stroke-width="1.5"/><g id="bob" style="transform:translateY(0)"><circle cx="150" cy="70" r="7" fill="#ff4d4d"/><path d="M143 70a7 7 0 0 1 14 0z" fill="#fff"/></g></svg>
    <div class="catch" id="catch"></div></div><div class="res" id="res" style="padding-top:6px"></div></div>` + betBox() +
    `<button class="btn g" id="play">${I.play}Забросить</button><div class="card" style="margin-top:12px"><div class="lbl"><span>Выплаты</span></div><div class="ptable">${tbl}</div></div>`;
  bindBet();
  $('#play').onclick = () => guard(async () => {
    const bet = getBet(); if (!bet) return;
    $('#res').textContent = ''; $('#catch').classList.remove('on'); $('#play').disabled = true; sfx.click();
    try {
      const rp = api('fish', {bet});
      const bob = $('#bob'), ln = $('#line');
      bob.animate([{transform: 'translateY(-40px)'}, {transform: 'translateY(0)'}], {duration: 450, easing: 'ease-in'});
      tone(300, .15, 'triangle', .05);
      setTimeout(() => { const b = $('#bob'); if (!b) return; const [bx, by] = ctr(b); sparks(bx, by, 18, ['#8fd3ff', '#fff', '#3b82f6'], {sp: 4, up: 2.5, life: 28}); const pd = $('#pond'); pd.classList.remove('go'); void pd.offsetWidth; pd.classList.add('go'); tone(220, .12, 'sine', .04); }, 430);
      const r = await rp;
      await sleep(500);
      for (let i = 0; i < 4; i++) { await bob.animate([{transform: 'translateY(0)'}, {transform: 'translateY(14px)'}, {transform: 'translateY(0)'}], {duration: 260}).finished; tone(260, .06, 'sine', .04); }
      const f = FISHES[r.fish], boot = r.fish === 0 || r.fish === 1;
      $('#catch').innerHTML = `<i class="cf">${smiley(r.mult >= 3 ? 'joy' : r.mult >= 1 ? 'smile' : 'sad')}</i>` + fishSVG(f[1], r.fish === 0) + `<b>${f[0]}</b><span>x${r.mult}</span>`;
      $('#catch').classList.add('on');
      const sv = $('#catch svg:not(.x)'); const fsv = $('#catch > svg'); fsv && fsv.animate([{transform: 'translateY(46px) rotate(-35deg) scale(.6)'}, {transform: 'translateY(-16px) rotate(8deg) scale(1.1)'}, {transform: 'none'}], {duration: 620, easing: 'ease-out'});
      { const [cx0, cy0] = ctr($('#catch'));
        if (r.mult >= 1) { sparks(cx0, cy0, 22, ['#ffd23f', '#fff', '#8fd3ff'], {sp: 6}); if (r.mult >= 10) { coinRain(cx0, cy0, 26); shock(cx0, cy0, '#ffb703', 110); } }
        else sparks(cx0, cy0, 8, ['#7a8fa0'], {sp: 3}); }
      await sleep(450);
      setBal(r.balance); rec(r.bet, r.payout);
      if (r.payout > r.bet) { result(true, '+' + fmt(r.payout - r.bet) + ' крон'); confetti(r.mult >= 10 ? 110 : 50); }
      else if (r.payout === 0) result(false, 'Ничего не клюнуло · −' + fmt(r.bet));
      else result(false, 'Мелочь · −' + fmt(r.bet - r.payout));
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
  MC = fin.map((c, j) => (j === i || c === 'gem') ? c : ''); paintCells();
  const ms = fin.map((c, j) => c === 'mine dim' ? j : -1).filter(j => j >= 0);
  ms.forEach((j, n) => setTimeout(() => { if (tok !== REVEAL || MG) return; MC[j] = fin[j]; paintCells(); cellFx(j, 'pop'); tone(220 + n * 28, .08, 'square', .04); }, 320 + n * 130));
  setTimeout(() => { if (tok !== REVEAL || MG) return; MC = fin; paintCells(); }, 320 + ms.length * 130 + 150);
}
function vMines() {
  MG = S.me.mines; MC = Array(25).fill('');
  if (MG) MG.opened.forEach(i => MC[i] = 'gem');
  drawMines(true);
}
function drawMines(full) {
  const L = S.cfg.mines_levels, act = !!MG;
  if (full) {
    $('#main').innerHTML = head('mines', 'Открывай камни и не наступи на мину') +
      `<div id="mstat"></div><div class="stage"><div class="mg" id="mg">${MC.map((c, i) => `<button class="cell" data-i="${i}"></button>`).join('')}</div><div class="res" id="res"></div></div><div id="mctl"></div>`;
    $('#mg').onclick = e => { const c = e.target.closest('.cell'); if (c) openCell(+c.dataset.i); };
  }
  paintCells();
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
function paintCells() {
  document.querySelectorAll('#mg .cell').forEach((el, i) => {
    const c = MC[i], was = el.dataset.s || '';
    if (c === was) return; el.dataset.s = c;
    el.className = 'cell ' + (c || '');
    el.innerHTML = c === 'gem' || c === 'gem dim' ? I.gem : c === 'mine' || c === 'mine dim' ? I.mine : '';
  });
}
function startMines() {
  guard(async () => {
    const bet = getBet(); if (!bet) return;
    const r = await api('mines/start', {diff: S.mdiff, bet});
    REVEAL++; MG = r.game; MC = Array(25).fill(''); S.me.mines = MG; S.me.user.spent += bet; setBal(r.balance); sfx.click();
    drawMines(true);
  });
}
function openCell(i) {
  if (!MG || MC[i] || S.busy) return;
  guard(async () => {
    const r = await api('mines/open', {idx: i});
    if (r.status === 'safe') { MG = r.game; S.me.mines = MG; MC[i] = 'gem'; sfx.gem(); tone(700 + MG.opened.length * 45, .1, 'sine', .05, .05); drawMines(false); cellFx(i, 'gem'); return; }
    if (r.status === 'dup') { MG = r.game; return; }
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
    const r = await api('mines/cashout');
    endMines(r, true); setBal(r.balance); rec(r.bet, r.payout, {counted: true, gems: r.opened.length});
    result(true, 'x' + r.mult.toFixed(2) + ' · +' + fmt(r.payout - r.bet) + ' крон'); confetti(r.mult >= 3 ? 90 : 40);
    const mgc = $('#mg'); if (mgc) { const [mx, my] = ctr(mgc); coinRain(mx, my - 20, Math.min(40, 14 + Math.round(r.mult * 3))); shock(mx, my, '#00e701', 130); }
  });
}

/* ---------- запуск ---------- */
function fatal(msg, retry = true) {
  const b = $('#boot'); b.style.display = 'grid';
  b.innerHTML = `<div><p>${esc(msg)}</p>${retry ? '<button class="btn g" style="margin-top:16px" onclick="location.reload()">Обновить</button>' : ''}<p style="font-size:11px;opacity:.6;margin-top:14px;max-width:320px;word-break:break-word">${esc(window.diagText())}</p></div>`;
}
let loaded = false;
setTimeout(() => { if (!loaded) fatal('Сервер долго отвечает. Попробуй обновить.'); }, 20000);
async function boot() {
  const inTg = !!(window.TelegramWebviewProxy || (window.Telegram && Telegram.WebView) || /tgWebApp/.test(location.hash + location.search) || /Telegram/i.test(navigator.userAgent));
  DIAG.st = 'ожидание данных Telegram';
  for (let i = 0; !INIT && inTg && i < 25; i++) { await sleep(150); INIT = readInit(); }   // внутри Telegram ждём данные, а не заводим гостя
  if (!INIT) {
    let t = ''; try { t = new URLSearchParams(location.search).get('t') || ''; } catch (e) {}
    try {
      if (t) {
        const r = await fetch('/api/session/claim', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({t})});
        const d = await r.json();
        if (!r.ok) { loaded = true; return fatal(ERR[d.error] || ERR.server, false); }
        SESS = d.token; try { localStorage.setItem('sess', SESS); } catch (e) {}
        history.replaceState(null, '', location.pathname);
      } else if (!SESS) {                       // первый заход с этого устройства: аккаунт создаётся сам
        const r = await fetch('/api/session/new', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
        const d = await r.json();
        if (!r.ok) { loaded = true; return fatal(ERR[d.error] || ERR.server, d.error !== 'limit'); }
        SESS = d.token; try { localStorage.setItem('sess', SESS); } catch (e) {}
      }
    } catch (e) { loaded = true; return fatal(ERR.net); }
  }
  try {
    S.me = await api('me', {}, 4);
  } catch (e) {
    loaded = true;
    if (!INIT && e.code === 'auth') { try { localStorage.removeItem('sess'); } catch (x) {} return fatal('Сессия не найдена. Обнови страницу.'); }
    return fatal(e.message);
  }
  loaded = true;
  try {
  S.cfg = S.me.config; S.bet = Math.max(S.cfg.min_bet, S.cfg.presets[2] || 100);
  loadLocal();
  $('#uid').textContent = S.me.user.display_id; setBal(S.me.user.balance, false);
  { const nm = S.me.user.username ? '@' + S.me.user.username : 'ID ' + S.me.user.display_id; let h = 0; for (const ch of nm) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    const av = $('#avt'); av.textContent = (S.me.user.username || '#')[0].toUpperCase(); av.style.background = AVC[h % AVC.length]; }
  $('#idc').onclick = () => copy(String(S.me.user.display_id));
  $('#boot').style.display = 'none'; renderLive();
  let g = ''; try { g = new URLSearchParams(location.search).get('g') || ''; } catch (e) {}
  drawNav(); go(TITLES[g] ? g : S.me.mines ? 'mines' : 'lobby');
  const tick = () => { if (S.me.daily.left > 0) S.me.daily.left = Math.max(0, S.me.daily.left - 60); if (S.route === 'lobby') drawDaily(); };
  setInterval(tick, 60000);
  window.__booted = true;
  } catch (e) { DIAG.err = String((e && e.message) || e); return fatal('Ошибка запуска: ' + DIAG.err); }
}
boot().catch(e => { DIAG.err = String((e && e.message) || e); fatal('Ошибка загрузки: ' + DIAG.err); });
/* ===== КОНЕЦ ЧАСТИ 2 из 2 ===== */
