/* Bubble VPS Mini App. Vanilla JS, no build step.
   Auth: every API call sends Telegram's signed initData; the server verifies it. */
(() => {
  'use strict';
  const tg = window.Telegram && window.Telegram.WebApp;
  const initData = (tg && tg.initData) || '';
  const $ = (s, r = document) => r.querySelector(s);
  const view = $('#view');
  const scroller = $('#scroller');
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const TABS = ['servers', 'order', 'profile'];
  let me = null, cat = null;
  let tab = 'servers', prevTab = null;
  let current = null;                       // open server (object) when tab === 'server'
  let shownPass = null;
  let poll = null;
  const sel = { plan: null, location: null, os: null, months: 1 };
  let renewMonths = 1;

  if (tg) {
    tg.ready();
    tg.expand();
    try { tg.setHeaderColor('#f5f5f5'); tg.setBackgroundColor('#f5f5f5'); } catch (_) {}
    try { tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (_) {}
    tg.BackButton.onClick(() => back());
  }
  const haptic = (k = 'light') => { try { tg.HapticFeedback.impactOccurred(k); } catch (_) {} };
  const notify = (k) => { try { tg.HapticFeedback.notificationOccurred(k); } catch (_) {} };

  // ---- helpers -----------------------------------------------------------------------------
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (id, cls = 'ic') => `<svg class="${cls}" aria-hidden="true"><use href="#i-${id}"/></svg>`;
  const date = (ts) => new Date(ts * 1000).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' });
  const short = (ts) => new Date(ts * 1000).toLocaleDateString('ru-RU');
  const plural = (n, a, b, c) => { const m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? a : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? b : c; };
  const monthsLabel = (m) => ({ 1: '1 мес', 3: '3 мес', 6: '6 мес', 12: '1 год' }[m] || `${m} мес`);
  const spec = (p) => `${p.cpu} vCPU · ${p.ram_gb} ГБ RAM · ${p.disk_gb} ГБ NVMe`;
  const price = (base, months) => Math.round(base * months * (100 - (cat.periods.find((x) => x.months === months) || { discount: 0 }).discount) / 100);
  const BUSY = ['installing', 'reinstalling', 'rebooting', 'hard_rebooting', 'turning_on', 'turning_off', 'hard_turning_off', 'software_install', 'configuring'];

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      method: opts.method || 'GET',
      headers: { 'X-Init-Data': initData, 'Content-Type': 'application/json' },
      body: opts.body ? JSON.stringify(opts.body) : (opts.method === 'POST' ? '{}' : undefined),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || (res.status === 401 ? 'Открой приложение из бота в Telegram' : 'Ошибка сети'));
    return data;
  }
  const post = (p, b) => api(p, { method: 'POST', body: b });

  function toast(text) {
    const t = $('#toast');
    t.textContent = text;
    t.classList.remove('is-leaving');
    t.hidden = true; void t.offsetWidth; t.hidden = false;
    clearTimeout(toast.a); clearTimeout(toast.b);
    toast.a = setTimeout(() => { t.classList.add('is-leaving'); toast.b = setTimeout(() => { t.hidden = true; t.classList.remove('is-leaving'); }, 220); }, 2400);
  }

  async function copy(text, label = 'Скопировано') {
    try { await navigator.clipboard.writeText(text); notify('success'); toast(label); }
    catch (_) { toast('Не удалось скопировать'); }
  }

  function badge(s) {
    if (s.status === 'suspended') return '<span class="badge badge--bad">Выключен за неуплату</span>';
    if (s.status === 'pending' || s.status === 'creating') return '<span class="badge badge--busy">Создаётся</span>';
    if (s.status === 'failed' || s.status === 'review') return '<span class="badge badge--bad">Проблема, мы разбираемся</span>';
    if (s.status === 'installing' || BUSY.includes(s.power)) return `<span class="badge badge--busy">${esc(s.power_label || 'Устанавливается')}</span>`;
    if (s.power === 'on') return '<span class="badge badge--on">Работает</span>';
    if (s.power === 'off') return '<span class="badge badge--off">Выключен</span>';
    return `<span class="badge">${esc(s.power_label || s.status)}</span>`;
  }

  // ---- screens --------------------------------------------------------------------------------
  function servers() {
    const list = me.servers.map((s) => `
      <button class="srv" data-server="${s.id}">
        <span class="srv__top"><span class="srv__name">${esc(s.name)}</span>${badge(s)}</span>
        <span class="ip">${s.ip ? esc(s.ip) : '—'}</span>
        <span class="srv__spec">${esc(s.plan.title)} · ${spec(s.plan)} · ${esc(s.os)}</span>
        <span class="srv__foot"><span>${esc(s.location.code)} · ${esc(s.location.name)}</span><span>до ${short(s.expires_at)}</span></span>
      </button>`).join('');
    return `
      <section class="band band--sky">
        <p class="eyebrow">Привет, ${esc(me.user.name)}</p>
        <div class="title-row"><h1 class="display">Мои серверы</h1>
          <button class="btn btn--primary" data-go="order">${icon('plus')}Новый</button></div>
      </section>
      <section class="band stack">
        ${list || `<div class="empty"><p class="display">Серверов пока нет</p>
          <p class="muted">Выбери тариф, локацию и ОС: сервер будет готов через пару минут после оплаты.</p>
          <button class="btn btn--primary" data-go="order" style="margin-top:16px">${icon('server')}Арендовать сервер</button></div>`}
      </section>`;
  }

  function order() {
    const plan = cat.plans.find((p) => p.id === sel.plan);
    const plans = cat.plans.map((p) => `
      <button class="pick" data-plan="${p.id}" aria-pressed="${p.id === sel.plan}">
        <span><span class="pick__title">${esc(p.title)}${p.badge ? `<span class="tag">${esc(p.badge)}</span>` : ''}</span>
          <span class="pick__spec" style="display:block">${spec(p)}</span></span>
        <span class="pick__price">${p.rub} ₽<small>${p.stars} ⭐ / мес</small></span>
      </button>`).join('');
    const locs = cat.locations.map((l) => `<button data-loc="${l.id}" aria-pressed="${l.id === sel.location}"
        ${plan && !plan.locations.includes(l.id) ? 'disabled' : ''}>${esc(l.name)}</button>`).join('');
    const oses = cat.os.map((o) => `<button data-os="${o.id}" aria-pressed="${o.id === sel.os}">${esc(o.name)}</button>`).join('');
    const periods = cat.periods.map((p) => `<button data-months="${p.months}" aria-pressed="${p.months === sel.months}">
        ${monthsLabel(p.months)}${p.discount ? `<small>−${p.discount}%</small>` : ''}</button>`).join('');
    return `
      <section class="band band--sky">
        <p class="eyebrow">Новый сервер</p>
        <h1 class="display">Арендовать VPS</h1>
        <p class="muted" style="margin:8px 0 0">Root-доступ, NVMe, сервер готов через пару минут после оплаты.</p>
      </section>
      <section class="band stack">
        <span class="eyebrow">Тариф</span>
        <div class="choice">${plans}</div>
        <span class="eyebrow" style="margin-top:8px">Локация</span>
        <div class="seg">${locs}</div>
        <span class="eyebrow" style="margin-top:8px">Операционная система</span>
        <div class="os-grid">${oses}</div>
        <span class="eyebrow" style="margin-top:8px">Срок</span>
        <div class="seg">${periods}</div>
      </section>`;
  }

  // the total bar lives outside the scrolling view (#dock), so it's always pinned above the tabs
  function dock() {
    if (tab !== 'order') return '';
    const plan = cat.plans.find((p) => p.id === sel.plan);
    const ready = plan && sel.location && sel.os;
    return `<div class="total">
        <div><b>${plan ? price(plan.rub, sel.months) + ' ₽' : '—'}</b>
          <small>${plan ? `${price(plan.stars, sel.months)} ⭐ · ${monthsLabel(sel.months)}` : 'выбери тариф'}</small></div>
        <button class="btn" id="checkout" ${ready ? '' : 'disabled'}>Оплатить ${icon('arrow')}</button>
      </div>`;
  }

  function serverScreen() {
    const s = current;
    const active = s.status === 'active';
    const on = s.power === 'on', off = s.power === 'off', busy = BUSY.includes(s.power);
    const plan = s.plan;
    const renew = cat.periods.map((p) => `<button data-renew="${p.months}" aria-pressed="${p.months === renewMonths}">
        ${monthsLabel(p.months)}${p.discount ? `<small>−${p.discount}%</small>` : ''}</button>`).join('');
    const pass = shownPass && shownPass.id === s.id ? shownPass.value : null;
    return `
      <section class="band band--sky">
        <button class="back" id="toList">${icon('arrow')}Серверы</button>
        <div class="title-row" style="margin-top:12px"><h1 class="display">${esc(s.name)}</h1>
          <button class="round" id="rename" aria-label="Переименовать">${icon('edit')}</button></div>
        <div style="margin-top:10px">${badge(s)}</div>
      </section>
      <section class="band stack">
        ${s.status === 'suspended' ? `<div class="alert"><b>Аренда закончилась</b>
          <span>Сервер выключен. Данные хранятся до ${date(s.delete_at)}, потом сервер удалится. Продли, и он включится сам.</span></div>` : ''}
        ${s.status === 'pending' || s.status === 'creating' || s.status === 'installing' ? `<div class="warn">
          <span>Сервер создаётся. Обычно это 1–3 минуты: экран обновится сам, а бот напишет в чат.</span></div>` : ''}
        <div class="card" style="padding:4px 20px">
          <div class="kv-row"><span>IP</span><span class="val mono">${s.ip ? esc(s.ip) : '—'}</span>
            ${s.ip ? `<button class="round" data-copy="${esc(s.ip)}" aria-label="Скопировать IP">${icon('copy')}</button>` : ''}</div>
          <div class="kv-row"><span>SSH</span><span class="val mono">${s.ip ? `ssh root@${esc(s.ip)}` : '—'}</span>
            ${s.ip ? `<button class="round" data-copy="ssh root@${esc(s.ip)}" aria-label="Скопировать команду">${icon('copy')}</button>` : ''}</div>
          <div class="kv-row"><span>Пароль</span><span class="val mono">${pass ? esc(pass) : '••••••••••••'}</span>
            ${s.has_password ? `<button class="round" id="${pass ? 'copyPass' : 'showPass'}" aria-label="${pass ? 'Скопировать пароль' : 'Показать пароль'}">${icon(pass ? 'copy' : 'eye')}</button>` : ''}</div>
        </div>
        <span class="eyebrow" style="margin-top:8px">Управление</span>
        <div class="power">
          <button class="act" data-act="${off ? 'start' : 'shutdown'}" ${!active || busy ? 'disabled' : ''}>${icon('power')}${off ? 'Включить' : 'Выключить'}</button>
          <button class="act" data-act="reboot" ${!active || !on ? 'disabled' : ''}>${icon('refresh')}Перезагрузка</button>
          <button class="act" data-act="reset-password" ${!active || busy ? 'disabled' : ''}>${icon('key')}Пароль</button>
          <button class="act" data-act="reinstall" ${!active || busy || !cat.can_reinstall ? 'disabled' : ''}>${icon('layers')}Переустановка</button>
        </div>
        <div id="extra"></div>
        <span class="eyebrow" style="margin-top:8px">Сервер</span>
        <div class="card" style="padding:4px 20px">
          <div class="kv-row"><span>Тариф</span><span class="val">${esc(plan.title)} · ${spec(plan)}</span></div>
          <div class="kv-row"><span>ОС</span><span class="val">${esc(s.os)}</span></div>
          <div class="kv-row"><span>Локация</span><span class="val">${esc(s.location.name)}</span></div>
          <div class="kv-row"><span>Оплачен до</span><span class="val">${date(s.expires_at)}</span></div>
        </div>
        ${['active', 'suspended', 'installing'].includes(s.status) ? `
        <span class="eyebrow" style="margin-top:8px">Продлить</span>
        <div class="seg">${renew}</div>
        <button class="btn btn--primary btn--block" id="renew">Продлить за ${price(plan.rub, renewMonths)} ₽ · ${price(plan.stars, renewMonths)} ⭐</button>` : ''}
      </section>`;
  }

  function profile() {
    const pays = me.payments.length ? me.payments.map((p) => `
      <div><span>${p.kind === 'new' ? 'Новый сервер' : 'Продление'} · ${monthsLabel(p.months)}<br>
        <span class="muted" style="font-size:12px">${short(p.paid_at)}</span></span>
        <b>${p.method === 'stars' ? p.amount + ' ⭐' : p.amount + ' ₽'}</b></div>`).join('') : '<div><span class="muted">Оплат пока нет</span></div>';
    return `
      <section class="band band--sky"><p class="eyebrow">Профиль</p>
        <h1 class="display" style="overflow-wrap:anywhere">${esc(me.user.name)}</h1>
        <p class="muted" style="margin:6px 0 0">ID ${me.user.id}</p></section>
      <section class="band stack">
        <span class="eyebrow">История оплат</span>
        <div class="list">${pays}</div>
        <span class="eyebrow" style="margin-top:8px">Вопросы</span>
        <details><summary>Как подключиться к серверу?</summary><p class="muted">Скопируй команду SSH на экране сервера и выполни её в терминале, а пароль возьми там же, по кнопке с глазом. Сразу после входа лучше сменить пароль и добавить SSH-ключ.</p></details>
        <details><summary>Что будет, если не продлить?</summary><p class="muted">В день окончания сервер выключится. Данные хранятся ещё ${me.grace_days} дн.: продлишь, и сервер включится сам. Потом он удаляется безвозвратно.</p></details>
        <details><summary>Почему пароля нет в чате?</summary><p class="muted">Чтобы он не остался в истории переписки. Пароль хранится зашифрованным и показывается только тебе в этом приложении.</p></details>
        <details><summary>Можно вернуть деньги?</summary><p class="muted">Если сервер не удалось создать, оплата возвращается. В остальных случаях напиши в поддержку.</p></details>
        <button class="btn btn--ghost btn--block" id="support">${icon('chat')}Написать в поддержку</button>
      </section>`;
  }

  // ---- render / navigation --------------------------------------------------------------------------
  function render(mode = 'screen', { dir = null } = {}) {
    const animate = mode !== 'none' && !reduce;
    const idx = (t) => TABS.indexOf(t === 'server' ? 'servers' : t);
    const d = dir ?? (prevTab ? Math.sign(idx(tab) - idx(prevTab)) : 0);
    const y = scroller.scrollTop;
    view.className = animate ? `anim${d < 0 ? ' dir-l' : d > 0 ? ' dir-r' : ''}` : '';
    view.innerHTML = { servers, order, profile, server: serverScreen }[tab]();
    scroller.classList.toggle('has-total', tab === 'order');
    $('#dock').innerHTML = dock();
    if (mode === 'none') scroller.scrollTo(0, y);
    prevTab = tab;
    syncTabs();
    updateBack();
  }

  function syncTabs() {
    const active = tab === 'server' ? 'servers' : tab;
    $('.tabs__pill').style.transform = `translateX(calc(${TABS.indexOf(active)} * (100% + 8px)))`;
    document.querySelectorAll('.tab').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.tab === active);
      b.setAttribute('aria-current', b.dataset.tab === active ? 'page' : 'false');
    });
  }

  function updateBack() {
    if (!tg) return;
    (!$('#sheet').hidden || tab === 'server') ? tg.BackButton.show() : tg.BackButton.hide();
  }

  function back() {
    if (!$('#sheet').hidden) return closeSheet();
    if (tab === 'server') return toList();
  }

  function go(next) {
    if (next === tab) return;
    haptic();
    stopPoll();
    tab = next;
    syncTabs();
    scroller.scrollTo(0, 0);
    requestAnimationFrame(() => render());
  }

  async function toList() {
    stopPoll();
    try { me = await api('/api/me'); } catch (_) {}
    tab = 'servers';
    scroller.scrollTo(0, 0);
    render('screen', { dir: -1 });
  }

  async function openServer(id) {
    haptic();
    try { current = await api(`/api/server/${id}`); } catch (e) { return toast(e.message); }
    renewMonths = 1;
    prevTab = tab;
    tab = 'server';
    scroller.scrollTo(0, 0);
    render('screen', { dir: 1 });
    startPoll();
  }

  // live status while something is in progress
  function startPoll() {
    stopPoll();
    const transient = () => current && (['pending', 'creating', 'installing'].includes(current.status) || BUSY.includes(current.power));
    if (!transient()) return;
    poll = setInterval(async () => {
      if (tab !== 'server' || !current) return stopPoll();
      try {
        const fresh = await api(`/api/server/${current.id}`);
        const changed = fresh.status !== current.status || fresh.power !== current.power || fresh.ip !== current.ip;
        current = fresh;
        if (changed) { render('none'); if (fresh.status === 'active' && fresh.power === 'on') notify('success'); }
        if (!transient()) stopPoll();
      } catch (_) {}
    }, 4000);
  }
  function stopPoll() { clearInterval(poll); poll = null; }

  // ---- events -----------------------------------------------------------------------------------
  document.addEventListener('click', async (ev) => {
    const el = ev.target.closest('button');
    if (!el || el.disabled) return;
    const ds = el.dataset;
    if (ds.tab) return go(ds.tab);
    if (ds.go) return go(ds.go);
    if (ds.server) return openServer(Number(ds.server));
    if (ds.plan) { sel.plan = ds.plan; const p = cat.plans.find((x) => x.id === ds.plan); if (!p.locations.includes(sel.location)) sel.location = p.locations[0]; haptic(); return render('none'); }
    if (ds.loc) { sel.location = ds.loc; haptic(); return render('none'); }
    if (ds.os) { sel.os = Number(ds.os); haptic(); return render('none'); }
    if (ds.months) { sel.months = Number(ds.months); haptic(); return render('none'); }
    if (ds.renew) { renewMonths = Number(ds.renew); haptic(); return render('none'); }
    if (ds.copy) return copy(ds.copy);
    if (ds.act) return action(ds.act, el);
    if (ds.reos) return reinstall(Number(ds.reos));
    switch (el.id) {
      case 'checkout': return payFor({ plan: sel.plan, location: sel.location, os: sel.os, months: sel.months });
      case 'renew': return payFor({ server_id: current.id, months: renewMonths });
      case 'toList': return toList();
      case 'showPass': return showPassword();
      case 'copyPass': return copy(shownPass.value, 'Пароль скопирован');
      case 'rename': return renameSheet();
      case 'support': case 'supportBtn': return me.support && tg ? tg.openTelegramLink(`https://t.me/${me.support}`) : toast('Напиши в чат с ботом');
      case 'sheetClose': return closeSheet();
    }
  });
  $('#scrim').addEventListener('click', () => closeSheet());

  async function showPassword() {
    try {
      const { password } = await post(`/api/server/${current.id}/password`);
      shownPass = { id: current.id, value: password };
      haptic();
      render('none');
      clearTimeout(showPassword.t);
      showPassword.t = setTimeout(() => { shownPass = null; if (tab === 'server') render('none'); }, 30000);  // hide again
    } catch (e) { toast(e.message); }
  }

  const ACT_TEXT = { start: 'Включаю', shutdown: 'Выключаю', reboot: 'Перезагружаю', 'reset-password': 'Пароль сброшен' };
  async function action(act, el) {
    if (act === 'reinstall') return reinstallSheet();
    if ((act === 'shutdown' || act === 'reset-password') && !el.classList.contains('is-armed')) {
      el.classList.add('is-armed');
      const label = el.lastChild.textContent;
      el.lastChild.textContent = 'Точно?';
      haptic('medium');
      setTimeout(() => { el.classList.remove('is-armed'); el.lastChild.textContent = label; }, 3000);
      return;
    }
    el.disabled = true;
    try {
      current = await post(`/api/server/${current.id}/action`, { action: act });
      if (act === 'reset-password') shownPass = null;
      notify('success');
      toast(ACT_TEXT[act]);
      render('none');
      startPoll();
    } catch (e) { el.disabled = false; toast(e.message); }
  }

  // ---- sheets -------------------------------------------------------------------------------------------
  function openSheet(html) {
    const sheet = $('#sheet'), scrim = $('#scrim');
    sheet.getAnimations().forEach((a) => a.cancel());
    scrim.getAnimations().forEach((a) => a.cancel());
    sheet.classList.remove('is-closing'); scrim.classList.remove('is-closing');
    sheet.style.transform = ''; scrim.style.opacity = '';
    const wasOpen = !sheet.hidden;
    sheet.innerHTML = '<div class="sheet__grab" aria-hidden="true"></div>' + html;
    sheet.hidden = false; scrim.hidden = false;
    sheet.style.animation = wasOpen ? 'none' : '';
    updateBack();
  }

  function closeSheet() {
    const sheet = $('#sheet'), scrim = $('#scrim');
    if (sheet.hidden || sheet.classList.contains('is-closing')) return;
    const end = () => {
      sheet.hidden = true; scrim.hidden = true;
      sheet.classList.remove('is-closing'); scrim.classList.remove('is-closing');
      sheet.style.transform = ''; scrim.style.opacity = '';
      updateBack();
    };
    if (reduce) return end();
    sheet.classList.add('is-closing'); scrim.classList.add('is-closing');
    const from = getComputedStyle(sheet).transform;
    sheet.animate([{ transform: from === 'none' ? 'translateY(0)' : from }, { transform: 'translateY(100%)' }],
      { duration: 260, easing: 'cubic-bezier(.4,0,.9,.6)', fill: 'forwards' });
    scrim.animate([{ opacity: getComputedStyle(scrim).opacity }, { opacity: 0 }], { duration: 260, fill: 'forwards' }).onfinish = end;
  }

  (() => {   // swipe down to dismiss
    const sheet = $('#sheet'), scrim = $('#scrim');
    let drag = null;
    sheet.addEventListener('touchstart', (e) => {
      if (sheet.scrollTop > 0 || sheet.classList.contains('is-closing') || e.target.closest('input')) return;
      drag = { y: e.touches[0].clientY, dy: 0, t: performance.now() };
      sheet.style.transition = 'none';
    }, { passive: true });
    sheet.addEventListener('touchmove', (e) => {
      if (!drag) return;
      drag.dy = Math.max(0, e.touches[0].clientY - drag.y);
      sheet.style.transform = `translateY(${drag.dy}px)`;
      scrim.style.opacity = String(Math.max(0, 1 - drag.dy / 420));
    }, { passive: true });
    sheet.addEventListener('touchend', () => {
      if (!drag) return;
      const far = drag.dy > 110 || (drag.dy / Math.max(1, performance.now() - drag.t) > 0.5 && drag.dy > 30);
      drag = null;
      if (far) return closeSheet();
      sheet.style.transition = 'transform .4s var(--out)';
      sheet.style.transform = ''; scrim.style.opacity = '';
    });
  })();

  const head = (title) => `<div class="sheet__head"><h2 class="h2" id="sheetTitle">${esc(title)}</h2>
    <button class="round" id="sheetClose" aria-label="Закрыть">${icon('x')}</button></div>`;
  const METHODS = { stars: ['Telegram Stars', 'star'], sbp: ['СБП', 'bolt'], crypto: ['Криптовалюта', 'coin'] };

  function payFor(body) {
    haptic();
    const plan = body.server_id ? current.plan : cat.plans.find((p) => p.id === body.plan);
    const title = body.server_id ? `Продление · ${monthsLabel(body.months)}` : `${plan.title} · ${monthsLabel(body.months)}`;
    openSheet(`${head(title)}
      <p class="muted" style="margin:0 0 16px">${spec(plan)}${body.os ? ' · ' + esc(cat.os.find((o) => o.id === body.os).name) : ''}</p>
      ${cat.methods.map((m) => `<button class="method" data-method="${m}"><span class="method__ic">${icon(METHODS[m][1])}</span>
        <span>${METHODS[m][0]}</span><span>${m === 'stars' ? price(plan.stars, body.months) + ' ⭐' : price(plan.rub, body.months) + ' ₽'}</span></button>`).join('')}
      ${cat.demo ? '<p class="muted" style="font-size:13px;margin:16px 0 0">Демо-режим: СБП и крипта имитируются, деньги не списываются.</p>' : ''}`);
    document.querySelectorAll('#sheet .method').forEach((b) => { b.onclick = () => pay({ ...body, method: b.dataset.method }, b); });
  }

  async function pay(body, btn) {
    btn.disabled = true;
    try {
      const o = await post('/api/order', body);
      if (o.demo) { const st = await post(`/api/order/${o.id}/demo`); return paid(st); }
      if (o.method === 'stars') {
        if (!tg) { btn.disabled = false; return toast('Оплата Stars работает только в Telegram'); }
        tg.openInvoice(o.url, (status) => {
          btn.disabled = false;
          if (status === 'paid') waitPaid(o.id);
          else if (status === 'failed') toast('Оплата не прошла');
        });
        return;
      }
      if (tg) tg.openLink(o.url); else window.open(o.url, '_blank');
      closeSheet();
      toast('После оплаты всё произойдёт автоматически');
      waitPaid(o.id);
    } catch (e) { btn.disabled = false; toast(e.message); }
  }

  async function waitPaid(id) {
    for (let i = 0; i < 90; i++) {
      await new Promise((r) => setTimeout(r, i < 10 ? 2000 : 5000));
      try { const st = await api(`/api/order/${id}`); if (st.status === 'paid') return paid(st); if (['expired', 'cancelled'].includes(st.status)) return; } catch (_) {}
    }
  }

  async function paid(st) {
    closeSheet();
    notify('success');
    celebrate();
    me = await api('/api/me');
    toast(current && st.server_id === current.id ? 'Сервер продлён' : 'Оплачено! Создаю сервер');
    openServer(st.server_id);
  }

  function reinstallSheet() {
    openSheet(`${head('Переустановка ОС')}
      <div class="alert" style="margin-bottom:12px"><b>Все данные на диске будут удалены</b><span>Выбери новую ОС: сервер переустановится за пару минут, пароль сменится.</span></div>
      <div class="os-grid">${cat.os.map((o) => `<button data-reos="${o.id}">${esc(o.name)}</button>`).join('')}</div>`);
  }

  async function reinstall(osId) {
    const b = document.querySelector(`[data-reos="${osId}"]`);
    if (!b.classList.contains('is-armed')) {
      document.querySelectorAll('[data-reos]').forEach((x) => { x.classList.remove('is-armed'); x.setAttribute('aria-pressed', 'false'); });
      b.classList.add('is-armed'); b.setAttribute('aria-pressed', 'true'); b.textContent = 'Нажми ещё раз';
      haptic('medium');
      return;
    }
    try {
      current = await post(`/api/server/${current.id}/action`, { action: 'reinstall', os: osId });
      shownPass = null;
      closeSheet(); notify('success'); toast('Переустановка началась');
      render('none'); startPoll();
    } catch (e) { toast(e.message); }
  }

  function renameSheet() {
    openSheet(`${head('Название сервера')}
      <div class="field"><input id="newName" value="${esc(current.name)}" maxlength="32" aria-label="Название">
        <button class="btn btn--primary" id="saveName">${icon('check')}</button></div>`);
    $('#newName').focus();
    const save = async () => {
      try { current = await post(`/api/server/${current.id}/rename`, { name: $('#newName').value }); closeSheet(); render('none'); }
      catch (e) { toast(e.message); }
    };
    $('#saveName').onclick = save;
    $('#newName').onkeydown = (e) => { if (e.key === 'Enter') save(); };
  }

  function celebrate() {
    if (reduce) return;
    const box = document.createElement('div');
    box.className = 'confetti';
    document.body.append(box);
    const colors = ['#0a0a0a', '#737373', '#d4d4d4', '#171717'];
    for (let n = 0; n < 36; n++) {
      const p = document.createElement('i');
      const s = 7 + Math.random() * 10;
      p.style.cssText = `width:${s}px;height:${Math.random() < 0.5 ? s : 3}px;background:${colors[n % 4]}`;
      box.append(p);
      const a = (-90 + (Math.random() - 0.5) * 140) * Math.PI / 180, v = 220 + Math.random() * 240, r = (Math.random() - 0.5) * 720;
      p.animate([{ transform: 'translate(-50%,0) scale(.3)' },
        { transform: `translate(calc(-50% + ${Math.cos(a) * v}px), ${Math.sin(a) * v}px) rotate(${r / 2}deg)`, offset: 0.35 },
        { transform: `translate(calc(-50% + ${Math.cos(a) * v * 1.3}px), ${Math.sin(a) * v + 640}px) rotate(${r}deg)`, opacity: 0 }],
      { duration: 1500 + Math.random() * 700, easing: 'cubic-bezier(.2,.6,.4,1)', fill: 'forwards' });
    }
    setTimeout(() => box.remove(), 2400);
  }

  // ---- boot ---------------------------------------------------------------------------------------------
  async function boot() {
    try {
      [me, cat] = await Promise.all([api('/api/me'), api('/api/catalog')]);
      $('#brand').textContent = me.brand;
      sel.plan = (cat.plans.find((p) => p.badge) || cat.plans[0]).id;
      sel.location = cat.plans.find((p) => p.id === sel.plan).locations[0];
      sel.os = cat.os[0] && cat.os[0].id;
      const open = new URLSearchParams(location.search).get('open') || '';
      if (!me.servers.length) tab = 'order';
      render();
      if (/^s\d+$/.test(open)) openServer(Number(open.slice(1)));
    } catch (e) {
      view.innerHTML = `<section class="band"><div class="card stack"><b>Не получилось загрузить</b>
        <p class="muted" style="margin:0">${esc(e.message)}</p>
        <button class="btn btn--primary" onclick="location.reload()">Повторить</button></div></section>`;
    }
  }
  boot();
})();
