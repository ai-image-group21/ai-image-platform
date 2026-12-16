const homeHeadlines = {
  en: ['Imagine it.', 'Give it form.'],
  zh: ['讓想像', '有形狀。'],
};
function formats() {
  return [
    ['square', '1:1', '512 × 512', t('Square', '正方形')],
    ['portrait', '3:4', '384 × 512', t('Portrait', '直式')],
    ['landscape', '4:3', '512 × 384', t('Landscape', '橫式')],
  ];
}
function home() {
  const [first, last] = homeHeadlines[lang];
  page.innerHTML = `<section class="hero">
    <div>
      <h1>${escape(first)}<br><em>${escape(last)}</em></h1>
      <p>${t('Turn a few words into an image. Keep it in your collection or share it with other artists.', '用幾個詞描繪一幅畫，收藏在自己的圖庫，或與其他創作者分享。')}</p>
      <div class="actions">
        <a class="btn primary" href="#studio">${t('Open studio', '進入工作室')} ↗</a>
        <a class="btn" href="#community">${t('Explore works', '探索作品')}</a>
      </div>
    </div>
    <figure>
      <img src="/ridgeline.webp" width="960" height="938" alt="${t('Vermilion sun above five engraved mountain ridges', '朱紅落日與五層刻線山脊')}">
      <figcaption><span>${t('Ridgeline, in five inks', '五色山稜')}</span><span>Folio Atelier</span></figcaption>
    </figure>
  </section>
  <div class="section-head"><h2>${t('From the community', '社群新作')}</h2><a href="#community">${t('View all', '查看全部')} ↗</a></div><div id="feed"></div>`;
}
const by = (id) => document.getElementById(id);
let lang = localStorage.getItem('folio-language') === 'zh' ? 'zh' : 'en';
const t = (en, zh) => (lang === 'en' ? en : zh);
const escape = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[
        c
      ],
  );
const idPath = encodeURIComponent;
let viewer = null,
  providers = {},
  pageVersion = 0,
  timer,
  pollingDelay = 3000;
let jobsOffset = 0,
  pendingJob = null,
  afterLogin = 'studio';
let feedScope = 'all', feedRequest = 0, feedController;
let feedSort = localStorage.getItem('folio-feed-sort') || 'newest';
if (!['newest', 'oldest', 'popular'].includes(feedSort)) feedSort = 'newest';
const page = by('page'),
  modal = by('modal');
const errors = {
  queue_full: ['The image queue is full. Please try again later.', '目前生圖排隊已滿，請稍後再試。'],
  username_taken: ['This account already exists. Choose another.', '這個帳號已有人使用，請換一個。'],
  account_exists: ['This account is already linked.', '此帳號已連結。'],
  nickname_required: ['Enter a user name.', '請填寫使用者名稱。'],
  password_mismatch: ['Passwords do not match.', '兩次輸入的密碼不一致。'],
  google_invalid: [
    'Google sign-in could not be verified.',
    'Google 身分驗證失敗。',
  ],
  google_unavailable: [
    'Google sign-in is unavailable.',
    'Google 登入暫時無法使用。',
  ],
  link_first: [
    'Sign in to your existing account, then connect Google in Profile.',
    '請先登入現有帳號，再到個人設定連結 Google。',
  ],
  avatar_size: [
    'Choose a JPG, PNG or WebP under 2 MB.',
    '請選擇小於 2 MB 的 JPG、PNG 或 WebP。',
  ],
  password_invalid: ['Check your current password.', '請確認目前的密碼。'],
  password_unavailable: ['Use Google to sign in.', '請用 Google 登入。'],
  post_missing: ['This post is no longer available.', '找不到此貼文。'],
};
async function api(path, method = 'GET', body, extra = {}, signal) {
  const raw = body instanceof Blob;
  const res = await fetch(path, {
    method,
    signal,
    headers: {
      'X-Studio-Request': '1',
      ...(!raw && body ? { 'Content-Type': 'application/json' } : {}),
      ...extra,
    },
    body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const pair = errors[data.detail];
    const defaults = {
      401: t('Check your sign-in details.', '請確認登入資料。'),
      403: t('Access denied.', '沒有權限。'),
      404: t('Item unavailable.', '找不到項目。'),
      409: t(
        'This action conflicts with an existing record.',
        '資料衝突，請重新整理。',
      ),
      422: t('Check the fields and try again.', '請檢查輸入的內容。'),
      429: t('Limit reached. Please try later.', '已達使用上限，請稍後再試。'),
      503: t(
        'Generation is temporarily unavailable. Your prompt is saved.',
        '暫時無法生成，已保留你的提示詞。',
      ),
    };
    const error = new Error(
      pair
        ? t(...pair)
        : defaults[res.status] ||
            t('Request failed. Try again.', '操作失敗，請再試一次。'),
    );
    error.status = res.status;
    throw error;
  }
  return res.json();
}
function notify(text) {
  const target = modal.open ? by('dialogNote') : by('notice');
  if (!target) return;
  target.textContent = text;
  target.hidden = !text;
}
function act(work) {
  return async (e) => {
    if (e?.type === 'submit') e.preventDefault();
    try {
      await work(e);
    } catch (err) {
      notify(err.message);
    }
  };
}
function button(text, attrs = '') {
  return `<button type="button" ${attrs}>${text}</button>`;
}
function field(label, name, type = 'text', attrs = '') {
  return `<label>${label}<input name="${name}" type="${type}" ${attrs}></label>`;
}
function area(label, name, attrs = '') {
  return `<label>${label}<textarea name="${name}" rows="4" ${attrs}></textarea></label>`;
}
let backdropPress = null;
function dialog(title, content, variant = '') {
  backdropPress = null;
  modal.className = variant;
  modal.scrollTop = 0;
  by('modalContent').innerHTML =
    button('×', `class="close" aria-label="${t('Close', '關閉')}"`) +
    `<h2 id="modalTitle">${title}</h2>${content}<p id="dialogNote" class="feedback" role="status"></p>`;
  by('modalContent').querySelector('.close').onclick = () => modal.close();
  if (!modal.open) modal.showModal();
  else modal.querySelector('.close').focus({preventScroll: true});
}
modal.addEventListener('close', () => {
  if (!modal.open && googleContext && !googleContext.link) clearGoogleButton();
  if (!modal.open && modal.className) by('modalContent').replaceChildren();
});
// A text selection can end with a click targeted at the dialog backdrop.
function onBackdrop(e) {
  if (e.target !== modal) return false;
  const rect = modal.getBoundingClientRect();
  return e.clientX < rect.left || e.clientX > rect.right ||
    e.clientY < rect.top || e.clientY > rect.bottom;
}
modal.addEventListener('pointerdown', (e) => {
  backdropPress = e.isPrimary && e.button === 0 && onBackdrop(e)
    ? {x: e.clientX, y: e.clientY} : null;
});
modal.addEventListener('pointercancel', () => { backdropPress = null; });
modal.addEventListener('click', (e) => {
  const start = backdropPress;
  backdropPress = null;
  if (e.target.closest('a[href^="#"]')) return modal.close();
  if (!start || !onBackdrop(e)) return;
  if (Math.hypot(e.clientX - start.x, e.clientY - start.y) > 8) return;
  // Keep entered or autofilled credentials until an explicit close or Escape.
  if (Array.from(modal.querySelectorAll('#account input')).some(input => input.value)) return;
  modal.close();
});
function go(route) {
  if (location.hash === '#' + route) render();
  else location.hash = route;
}
function navigation(route) {
  document.documentElement.lang = lang === 'en' ? 'en' : 'zh-Hant';
  by('nav').innerHTML = [
    ['home', t('Home', '首頁')],
    ['community', t('Community', '社群')],
    ['studio', t('Studio', '工作室')],
  ]
    .map(
      ([r, n]) =>
        `<a href="#${r}" ${route === r ? 'aria-current="page"' : ''}>${n}</a>`,
    )
    .join('');
  by('tools').innerHTML =
    button(toolbarIcon('globe') + t('繁中', 'English'), 'id="language" class="language"') +
    (viewer
      ? bell() + `<a href="#profile" aria-label="${t('Profile', '個人設定')}">${avatar(viewer)}<span class="profile-label">${t('Profile', '個人設定')}</span></a>`
      : button(t('Sign in', '登入'), 'id="signIn" class="primary"'));
  by('language').onclick = () => {
    saveDraft();
    lang = lang === 'en' ? 'zh' : 'en';
    localStorage.setItem('folio-language', lang);
    render();
  };
  if (by('bell')) by('bell').onclick = act(openInbox);
  refreshBell();
  if (by('signIn')) by('signIn').onclick = () => auth('login');
}
let googleScript, googleContext;
function clearGoogleButton() {
  googleContext?.observer?.disconnect();
  clearTimeout(googleContext?.timeout);
  googleContext = null;
}
function loadGoogle() {
  if (googleScript) return googleScript;
  googleScript = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    const fail = () => {
      clearTimeout(timeout);
      script.remove();
      googleScript = null;
      reject(new Error('Google unavailable'));
    };
    const timeout = setTimeout(fail, 10000);
    script.onerror = fail;
    script.onload = () => {
      clearTimeout(timeout);
      if (!window.google?.accounts?.id) return fail();
      try {
        google.accounts.id.initialize({
          client_id: providers.google,
          callback: (result) => act(async () => {
            const context = googleContext;
            if (!context?.target.isConnected || (!context.link && !modal.open)) return;
            if (result.state && result.state !== context.state) return;
            notify(t('Signing in…', '登入中…'));
            await api(context.link ? '/api/profile/google' : '/api/google', 'POST', {
              credential: result.credential,
            });
            viewer = await api('/api/profile');
            if (modal.open) modal.close();
            go(context.link ? 'profile' : afterLogin);
          })(),
        });
        resolve(google.accounts.id);
      } catch {
        fail();
      }
    };
    script.src = 'https://accounts.google.com/gsi/client';
    document.head.append(script);
  });
  return googleScript;
}
async function googleButton(target, link) {
  clearGoogleButton();
  const active = () => target.isConnected && (link || modal.open);
  target.innerHTML = `<small role="status">${t('Loading Google sign-in…','正在載入 Google 登入…')}</small>`;
  try {
    if (!providers.google) providers = await api('/api/providers');
    if (!providers.google) {
      target.hidden = true;
      return;
    }
    const identity = await loadGoogle();
    if (!active()) return;
    const state = crypto.randomUUID();
    const context = {target, link, state};
    googleContext = context;
    let lastWidth;
    function draw() {
      if (!active() || context !== googleContext) return;
      // Google renders its own frame. Ask for the available width, up to 400px.
      const field = link ? null : by('account')?.elements.password;
      const width = Math.min(400, target.clientWidth, Math.floor(field?.getBoundingClientRect().width || target.clientWidth));
      if (!width || width === lastWidth) return;
      lastWidth = width;
      const slot = document.createElement('div');
      target.replaceChildren(slot);
      try {
        identity.renderButton(slot, {
          theme: 'outline', size: 'large', width: String(width), state,
          text: 'continue_with', locale: lang === 'en' ? 'en' : 'zh_TW',
        });
      } catch {
        retry();
        return;
      }
      clearTimeout(context.timeout);
      context.timeout = setTimeout(() => {
        if (slot.isConnected && !slot.querySelector('iframe, [role="button"]')) retry();
      }, 5000);
    }
    if (typeof ResizeObserver !== 'undefined') {
      context.observer = new ResizeObserver(draw);
      context.observer.observe(target);
    }
    draw();
  } catch {
    retry();
  }
  function retry() {
    if (!active()) return;
    if (googleContext?.target === target) clearGoogleButton();
    target.innerHTML = `<small role="alert">${t('Google sign-in didn’t load. Check your connection or content blocker.', 'Google 登入載入失敗，請檢查網路或內容封鎖設定。')}</small>
      ${button(t('Retry Google sign-in', '重新載入 Google 登入'))}`;
    target.querySelector('button').onclick = () => googleButton(target, link);
  }
}
function auth(mode) {
  const reg = mode === 'register';
  const tabs = `<div class="tabs row">${button(t('Sign in', '登入'), `id="aLogin" aria-pressed="${!reg}"`)}${button(t('Create account', '註冊'), `id="aRegister" aria-pressed="${reg}"`)}</div>`;
  const usernameAttrs = reg
    ? 'autocomplete="username" pattern="[A-Za-z0-9_]{3,32}" maxlength="32" aria-describedby="usernameHint" required'
    : 'autocomplete="username" maxlength="64" required';
  const newPassword = 'minlength="12" maxlength="256" autocomplete="new-password" required';
  const submitText = reg ? t('Create account', '建立帳號') : t('Sign in', '登入');
  dialog(
    t('Your account', '你的帳號'),
    `${tabs}<div id="providerChoice" class="provider-choice"></div><div class="auth-alternative">${t('or', '或')}</div><form id="account" class="form">
      <div>${field(t('Account', '帳號'), 'username', 'text', usernameAttrs)}
      ${reg ? `<small id="usernameHint">${t('3–32 letters, numbers or underscores.', '3–32 個英文字母、數字或底線。')}</small>` : ''}</div>
      ${reg ? `<div>${field(t('User Name', '使用者名稱'), 'nickname', 'text', 'autocomplete="nickname" maxlength="48" aria-describedby="nicknameHint" required')}
      <small id="nicknameHint">${t('Shown on your posts and comments.', '顯示在你的貼文和留言上。')}</small></div>` : ''}
      <div>${field(t('Password', '密碼'), 'password', 'password', reg ? newPassword + ' aria-describedby="passwordHint"' : 'autocomplete="current-password" maxlength="256" required')}
      ${reg ? `<small id="passwordHint">${t('At least 12 characters.', '至少 12 個字元。')}</small>` : ''}</div>
      ${reg ? field(t('Confirm Password', '確認密碼'), 'confirmPassword', 'password', newPassword) : ''}
      <button class="primary" type="submit">${submitText}</button>
    </form>`,
  );
  by('aLogin').onclick = () => auth('login');
  by('aRegister').onclick = () => auth('register');
  const form = by('account');
  const submit = form.querySelector('[type="submit"]');
  if (reg) {
    const { nickname, password, confirmPassword } = form.elements;
    const validate = () => {
      nickname.setCustomValidity(nickname.value.trim() ? '' : t(...errors.nickname_required));
      const mismatch = confirmPassword.value && password.value !== confirmPassword.value;
      confirmPassword.setCustomValidity(mismatch ? t(...errors.password_mismatch) : '');
    };
    form.oninput = validate;
    form.onfocusout = validate;
  }
  form.elements.username.focus();
  form.onsubmit = act(async () => {
    if (submit.disabled) return;
    const body = Object.fromEntries(new FormData(form));
    submit.disabled = true;
    submit.textContent = reg ? t('Creating account…', '建立帳號中…') : t('Signing in…', '登入中…');
    notify('');
    try {
      await api(reg ? '/api/register' : '/api/login', 'POST', body);
      viewer = await api('/api/profile');
      modal.close();
      go(afterLogin);
    } finally {
      submit.disabled = false;
      submit.textContent = submitText;
    }
  });
  googleButton(by('providerChoice'), false);
}
function avatar(person) {
  return person.avatar
    ? `<img class="avatar" loading="lazy" decoding="async" src="${escape(person.avatar)}" alt="">`
    : `<span class="avatar">${escape(Array.from(person.nickname || '?')[0])}</span>`;
}
function author(person) {
  return `<a class="author" href="#community/${idPath(person.username)}">${avatar(person)}${escape(person.nickname)}</a>`;
}
const statuses = () => ({
  queued: t('Queued', '排隊中'),
  running: t('Creating', '生成中'),
  succeeded: t('Complete', '已完成'),
  failed: t('Failed', '失敗'),
});
let draft = JSON.parse(sessionStorage.getItem('folio-draft') || '{}');
function saveDraft() {
  const f = by('generate');
  if (f) {
    draft = Object.fromEntries(new FormData(f));
    sessionStorage.setItem('folio-draft', JSON.stringify(draft));
  }
}
function select(title, name, items) {
  return `<div class="setting"><label>${title}<select name="${name}" aria-describedby="${name}Hint">${items.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select></label><small id="${name}Hint"></small></div>`;
}
function syncControls() {
  const { style, shape, steps } = by('generate').elements;
  const styles = {
    natural: t('Uses only the words you wrote.', '只用你輸入的提示詞，不加風格。'),
    cinematic: t('Adds film lighting and a movie still look.', '加上電影光影和劇照感。'),
    woodcut: t('Adds carved lines and bold edges.', '強調木刻線條與輪廓。'),
    watercolor: t('Adds washes of color and paper texture.', '加上水彩暈染和紙張紋理。'),
  };
  by('styleHint').textContent = styles[style.value];
  const format = formats().find(([name]) => name === shape.value);
  by('shapeHint').textContent = `${format[3]} · ${format[2]} px`;
  const hints = [
    t('Fastest. Try a few ideas and see where things land.', '出圖最快，適合先看構圖、試幾個想法。'),
    t('A little slower. Outlines may look clearer.', '多等一下，人物和物件的輪廓可能更清楚。'),
    t('Takes longer. Try it for details like hair or fabric.', '適合試試髮絲、衣料等細節，出圖會再慢一些。'),
    t('Slowest. Try another look with the same settings. You may prefer an earlier version.', '等待最久，適合比較同一場景的不同畫法。也可能前幾版更合你意。'),
  ];
  by('stepHint').textContent = hints[Number(steps.value) - 1];
}
function styles() {
  return [
    ['natural', t('Natural', '自然')],
    ['cinematic', t('Cinematic', '電影')],
    ['woodcut', t('Woodcut', '木刻')],
    ['watercolor', t('Watercolor', '水彩')],
  ];
}
function studio() {
  page.innerHTML = `<h1 class="page-title">${t('Image studio', '圖片工作室')}</h1><div class="workspace"><form class="panel form" id="generate">
 <div class="setting">${area(t('Prompt in English', '英文提示詞'), 'prompt', 'maxlength="500" aria-describedby="promptHint" required')}
 <small id="promptHint">${t('Start with the subject, then add the setting and light.', '先寫主角，再補上地點和光線。')}</small></div>
 <div class="pair">${select(t('Style', '風格'), 'style', styles())}
 ${select(t('Format', '比例'), 'shape', formats())}</div>
 <fieldset class="setting sampling" aria-describedby="stepHint">
  <legend>${t('Steps', '生成步數')}</legend>
  <div class="steps">${[1,2,3,4].map(n => `<label><input type="radio" name="steps" value="${n}" ${n===1?'checked':''}><span>${n}</span></label>`).join('')}</div>
  <small id="stepHint" aria-live="polite"></small>
 </fieldset>
 <div class="setting">${field(t('Seed (optional)', '種子（選填）'), 'seed', 'number', 'min="0" max="2147483647" aria-describedby="seedHint" placeholder="'+t('Random', '隨機')+'"')}
 <small id="seedHint">${t('Leave blank for a surprise. Keep the same number to compare styles or steps.', '留空就隨機畫。想比較風格或步數，請填相同的數字。')}</small></div>
 <button class="primary" id="generateButton">${t('Generate image', '生成圖片')}</button></form><div id="output" class="sheet" tabindex="-1" role="status" aria-live="polite"></div></div>
 <div class="section-head gap"><h2>${t('My images', '我的作品')}</h2></div><div id="jobs" class="gallery"></div><div id="pages" class="actions"></div>`;
  const f = by('generate');
  for (const [key, value] of Object.entries(draft)) {
    if (f.elements[key]) f.elements[key].value = String(value);
  }
  f.elements.prompt.placeholder = 'A red sun setting behind five mountain ridges';
  syncControls();
  f.oninput = (e) => {
    saveDraft();
    if (['style', 'shape', 'steps'].includes(e.target.name)) syncControls();
  };
  showOutput();
  f.onsubmit = act(async () => {
    saveDraft();
    if (!viewer) {
      afterLogin = 'studio';
      auth('login');
      return;
    }
    const key = JSON.stringify(draft);
    if (!pendingJob || pendingJob.key !== key)
      pendingJob = {
        key,
        id: crypto.randomUUID(),
        seed:
          draft.seed === ''
            ? crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648
            : Number(draft.seed),
      };
    const version = pageVersion;
    clearTimeout(timer);
    ++jobRequest;
    notify('');
    showOutput({status: 'sending'});
    const output = by('output');
    output.focus({preventScroll: true});
    output.scrollIntoView({
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      block: 'center',
    });
    let job;
    try {
      job = await api(
        '/api/jobs',
        'POST',
        { ...draft, steps: Number(draft.steps), seed: pendingJob.seed },
        { 'Idempotency-Key': pendingJob.id },
      );
    } catch (err) {
      if (version === pageVersion) {
        showOutput();
        by('output').textContent = err.message;
      }
      return;
    }
    pendingJob = null;
    if (version !== pageVersion) return;
    jobsOffset = 0;
    pollingDelay = 3000;
    showOutput(job);
    try {
      await loadJobs(version);
    } catch (err) {
      if (version === pageVersion) watchJob(job, version, jobRequest);
    }
  });
}
function pagination(target, offset, count, limit, change, hasNext = count === limit) {
  target.replaceChildren();
  for (const [text, n, enabled] of [
    [t('Previous', '上一頁'), offset - limit, offset > 0],
    [t('Next', '下一頁'), offset + limit, hasNext],
  ]) {
    if (enabled) {
      const b = document.createElement('button');
      b.textContent = text;
      b.onclick = () => change(n);
      target.append(b);
    }
  }
}
function jobIcon(name) {
  const paths = {
    reuse: 'M3 7h3m6 0h9M3 17h9m6 0h3M6 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0M12 17a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
    download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    publish: 'M12 16V3m-5 5 5-5 5 5M4 13v7h16v-7',
    withdraw: 'M4 12h16M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18',
    share: 'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
    delete: 'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  };
  return `<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"><path d="${paths[name]}"/></svg>`;
}
function jobCard(j) {
  const ready = j.status === 'succeeded';
  const image = `/api/jobs/${idPath(j.id)}/image`;
  const action = (name, label) =>
    button(jobIcon(name) + label, `data-do="${name}"`);
  const controls = [action('reuse', t('Use settings', '套用設定'))];
  if (ready) {
    controls.push(
      `<a class="btn" href="${image}" download>${jobIcon('download')}${t('Download', '下載')}</a>`,
      j.published
        ? action('withdraw', t('Unpublish', '從社群下架'))
        : action('publish', t('Publish', '發表到社群')),
      action('share', t('Share link', '分享連結')),
    );
  }
  if (ready || j.status === 'failed')
    controls.push(action('delete', t('Delete', '刪除')));
  return `<article class="card" data-job="${escape(j.id)}">
    ${ready ? `<img loading="lazy" decoding="async" src="/api/jobs/${idPath(j.id)}/preview" alt="${escape(j.prompt)}">` : ''}
    <div class="card-body">
      <small><span class="job-state">${statuses()[j.status]}</span> · ${t('Steps', '步數')} ${JSON.parse(j.payload)[2]?.steps ?? 1} · ${t('Seed', '種子')} ${j.seed}</small>
      <p>${escape(j.prompt)}</p>
      <div class="job-actions">${controls.join('')}</div>
    </div>
  </article>`;
}
function shareDialog(link) {
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  dialog(
    t('Share link', '分享連結'),
    `<div class="form share-form">
      ${field(t('Image link', '圖片連結'), 'url', 'text', 'readonly aria-describedby="shareHint"')}
      <small id="shareHint">${local
        ? t('Only on this device, for up to 24 hours.', '限這台裝置開啟，最長有效 24 小時。')
        : t('Anyone with this link can view the image for up to 24 hours.', '取得連結的人都能查看圖片，最長有效 24 小時。')}</small>
      ${button(t('Copy link', '複製連結'), 'class="primary" id="copyLink"')}
    </div>`,
  );
  const input = by('modalContent').querySelector('input');
  input.value = location.origin + link.path;
  input.focus();
  input.select();
  by('copyLink').onclick = async () => {
    try {
      await navigator.clipboard.writeText(input.value);
      if (input.isConnected) notify(t('Link copied.', '已複製連結。'));
    } catch {
      if (!input.isConnected) return;
      input.focus();
      input.select();
      notify(t('Copy the selected link manually.', '請手動複製已選取的連結。'));
    }
  };
}
const pageSize = 9;
let jobRequest = 0;
function showOutput(job) {
  const sheet = by('output');
  const state = job?.status || 'empty';
  const key = (job?.id || '') + state + (state === 'queued' ? (job.ahead ?? '') : '');
  if (sheet.dataset.key === key) return;
  sheet.dataset.key = key;
  const busy = ['sending', 'queued', 'running', 'retrying'].includes(state);
  const generate = by('generateButton');
  generate.disabled = busy;
  generate.textContent = busy ? t('In progress…', '處理中…') : t('Generate image', '生成圖片');
  if (state === 'succeeded') {
    sheet.innerHTML = `<img src="/api/jobs/${idPath(job.id)}/preview" alt="${escape(job.prompt)}">`;
    return;
  }
  const copy = {
    empty: t('Your image will appear here.', '生成的圖片會顯示在這裡。'),
    sending: t('Sending your prompt…', '正在送出提示詞…'),
    queued: job?.ahead > 0
      ? t(`About ${job.ahead} ahead of you. You can leave this page.`, `前面約有 ${job.ahead} 筆排隊中，可以先離開此頁。`)
      : t('In the queue. Your image will appear here.', '已排入隊伍，完成後圖片會顯示在這裡。'),
    running: t('Drawing your image…', '正在生成圖片…'),
    retrying: t('Checking progress again…', '正在重新確認進度…'),
    failed: t('Couldn’t finish this image. Try again.', '圖片生成失敗，請再試一次。'),
  };
  sheet.innerHTML = `<div class="progress-copy">${busy ? '<span class="spinner" aria-hidden="true"></span>' : ''}<span>${escape(copy[state])}</span></div>`;
}
function watchJob(job, version, request) {
  if (document.hidden || !['queued', 'running'].includes(job.status)) return;
  timer = setTimeout(async () => {
    const current = () => version === pageVersion && request === jobRequest;
    try {
      const result = await api('/api/jobs/' + idPath(job.id) + '/status');
      if (!current()) return;
      job.status = result.status;
      job.ahead = result.ahead;
      showOutput(job);
      if (!['queued','running'].includes(job.status)) {
        await loadJobs(version);
        return;
      }
      const card = by('jobs').querySelector('[data-job="' + job.id + '"] .job-state');
      if (card) card.textContent = statuses()[job.status];
    } catch (err) {
      if (!current()) return;
      if (err.status === 401 || err.status === 404) {
        showOutput();
        notify(err.message);
        return;
      }
      showOutput({status: 'retrying'});
    }
    if (current()) watchJob(job, version, request);
  }, pollingDelay + Math.random() * 1000);
  pollingDelay = Math.min(6500, pollingDelay + 1000);
}
async function loadJobs(version) {
  if (!viewer || !by('jobs') || version !== pageVersion) return;
  clearTimeout(timer);
  const request = ++jobRequest;
  const batch = await api(`/api/jobs?offset=${jobsOffset}&limit=${pageSize + 1}`);
  if (version !== pageVersion || request !== jobRequest) return;
  const rows = batch.slice(0, pageSize);
  const gallery = by('jobs');
  const existing = new Map(Array.from(gallery.children, card => [card.dataset.job, card]));
  if (!rows.length) {
    gallery.innerHTML = `<p class="muted">${t('Your saved images will appear here.', '你的作品會收藏在這裡。')}</p>`;
  } else {
    const keep = new Set(rows.map(row => row.id));
    for (const [id, card] of existing) if (!keep.has(id)) card.remove();
    rows.forEach((row, index) => {
      const previous = existing.get(row.id);
      const signature = row.status + '/' + row.published;
      if (previous?.dataset.signature === signature) return;
      const template = document.createElement('template');
      template.innerHTML = jobCard(row);
      const card = template.content.firstElementChild;
      card.dataset.signature = signature;
      if (previous) previous.replaceWith(card);
      else gallery.insertBefore(card, gallery.children[index] || null);
    });
  }
  showOutput(rows[0]);
  if (rows[0]) watchJob(rows[0], version, request);
  by('jobs').onclick = act(async (e) => {
    const b = e.target.closest('[data-do]');
    if (!b) return;
    const job = b.closest('[data-job]').dataset.job,
      action = b.dataset.do;
    const selected = rows.find((row) => row.id === job);
    if (action === 'reuse') {
      const [, , options = {}] = JSON.parse(selected.payload);
      const form = by('generate');
      const values = {
        prompt: selected.prompt,
        seed: selected.seed,
        style: 'natural',
        shape: 'square',
        steps: 1,
        ...options,
      };
      for (const [name, value] of Object.entries(values))
        form.elements[name].value = String(value);
      syncControls();
      saveDraft();
      form.elements.prompt.focus();
      return;
    }
    if (action === 'publish') {
      dialog(
        t('Publish to community', '發表到社群'),
        `<form id="publish" class="form">${area(t('Caption (optional)', '說明（選填）'), 'caption', 'maxlength="500"')}<small>${t('Your image, caption, style, size and steps will be public. Followers will be notified.', '圖片、說明、風格、尺寸及步數將公開，追蹤者會收到通知。')}</small><button class="primary">${t('Publish', '發布')}</button></form>`,
      );
      by('publish').onsubmit = act(async () => {
        await api('/api/community/posts/' + job, 'PUT', {
          caption: by('publish').elements.caption.value,
        });
        modal.close();
        await loadJobs(version);
      });
      return;
    }
    if (action === 'share') {
      const label = b.innerHTML;
      b.disabled = true;
      b.textContent = t('Creating…', '建立中…');
      try {
        const link = await api('/api/jobs/' + job + '/share', 'POST');
        if (version === pageVersion && !modal.open) shareDialog(link);
      } finally {
        b.innerHTML = label;
        b.disabled = false;
      }
      return;
    }
    if (action !== 'withdraw' && action !== 'delete') return;
    if (
      !confirm(
        action === 'withdraw'
          ? t(
              'Unpublish this post and remove its likes and comments?',
              '要下架這篇貼文並移除讚與留言嗎？',
            )
          : t('Permanently delete this image?', '要永久刪除這張圖片嗎？'),
      )
    )
      return;
    await api(
      action === 'withdraw'
        ? '/api/community/posts/' + job
        : '/api/jobs/' + job,
      'DELETE',
    );
    await loadJobs(version);
  });
  pagination(by('pages'), jobsOffset, rows.length, pageSize, (n) => {
    jobsOffset = n;
    render();
  }, batch.length > pageSize);
}
const inboxPath = '/api/community/notifications';
let badgeTimer, badgeRequest = 0;
function toolbarIcon(name) {
  const path = name === 'globe'
    ? '<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4.3" ry="9.5"/><path d="M3 12h18"/>'
    : '<path d="M18.5 10a6.5 6.5 0 0 0-13 0c0 4-1.1 5.3-2.3 6.8-.4.6 0 1.2.7 1.2h16.2c.7 0 1.1-.6.7-1.2-1.2-1.5-2.3-2.8-2.3-6.8ZM10 21q2 2 4 0M12 2v1.5"/>';
  return `<svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" stroke-width="1.75" fill="none" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;
}
function bell() {
  return button(toolbarIcon('bell') + '<span id="badge" hidden></span>',
    `id="bell" aria-haspopup="dialog" aria-label="${t('Notifications', '通知')}"`);
}
function showCount(count) {
  const badge = by('badge');
  if (!badge) return;
  badge.hidden = !count;
  badge.textContent = count > 99 ? '99+' : String(count);
  by('bell').setAttribute('aria-label', t('Notifications', '通知') +
    (count ? t(`, ${count} unread`, `，${count} 則未讀`) : ''));
}
async function refreshBell() {
  clearTimeout(badgeTimer);
  const request = ++badgeRequest;
  if (!viewer || document.hidden) return;
  try {
    const data = await api(inboxPath + '?count_only=true');
    if (request === badgeRequest) showCount(data.unread);
  } catch (err) {
    if (err.status === 401 && request === badgeRequest) {
      clearTimeout(badgeTimer);
      showCount(0);
      return;
    }
  }
  if (request === badgeRequest) badgeTimer = setTimeout(refreshBell, 60000);
}
function activityRow(item) {
  const actions = {
    like: t('liked your post', '按讚了你的貼文'),
    comment: t('commented on your post', '在你的貼文留言'),
    follow: t('started following you', '開始追蹤你'),
    publish: t('shared a new work', '發表了新作品'),
  };
  return `<button class="activity" data-event="${item.id}" data-unread="${!item.seen}">
    ${avatar(item.actor)}
    <span><strong>${escape(item.actor.nickname)}</strong> ${actions[item.kind]}
    <small>${publishedTime(item.created)}</small></span>
    ${item.job ? `<img class="mini-print" loading="lazy" src="/api/community/posts/${idPath(item.job)}/preview" alt="">` : ''}
  </button>`;
}
async function openInbox() {
  dialog(t('Notifications', '通知'), `<div id="inbox">
    ${button(t('Mark all as read', '全部標為已讀'), 'id="readAll" class="quiet" hidden')}
    <div id="events"></div>${button(t('Show more', '顯示更多'), 'id="older" hidden')}
    <p role="status">${t('Loading…', '載入中…')}</p></div>`, 'inbox');
  const panel = by('inbox'), list = by('events'), more = by('older'), all = by('readAll');
  const status = panel.querySelector('[role=status]');
  const items = new Map();
  let latest, before;
  async function load() {
    more.disabled = true;
    try {
      const data = await api(inboxPath + (before ? '?before=' + before : ''));
      if (!panel.isConnected || !modal.open) return;
      showCount(data.unread);
      if (!before) {
        latest = data.items[0]?.id;
        all.hidden = !data.unread;
      }
      for (const item of data.items) items.set(item.id, item);
      before = data.items.at(-1)?.id;
      list.insertAdjacentHTML('beforeend', data.items.map(activityRow).join(''));
      more.textContent = t('Show more', '顯示更多');
      more.hidden = !data.more;
      status.textContent = items.size ? '' : t('No notifications yet.', '還沒有通知。');
    } catch (err) {
      status.textContent = err.message;
      more.hidden = false;
      more.textContent = t('Try again', '重試');
    } finally {
      more.disabled = false;
    }
  }
  more.onclick = load;
  all.onclick = act(async () => {
    all.disabled = true;
    try {
      await api(inboxPath + '/' + latest + '/read?through=true', 'PUT');
      for (const row of list.children) row.dataset.unread = 'false';
      for (const item of items.values()) item.seen = true;
      all.hidden = true;
      refreshBell();
    } finally {
      all.disabled = false;
    }
  });
  list.onclick = act(async (e) => {
    const row = e.target.closest('[data-event]');
    if (!row || row.disabled) return;
    const item = items.get(Number(row.dataset.event));
    row.disabled = true;
    try {
      if (!item.seen) {
        await api(inboxPath + '/' + item.id + '/read', 'PUT');
        refreshBell();
      }
      if (!panel.isConnected || !modal.open) return;
      if (item.job) await openPost(item.job);
      else {
        modal.close();
        go('community/' + idPath(item.actor.username));
      }
    } finally {
      row.disabled = false;
    }
  });
  await load();
}
async function subscriptions(offset = 0) {
  dialog(t('Following', '追蹤中'), `<div id="following" role="status">${t('Loading…', '載入中…')}</div>`);
  const panel = by('following');
  let rows;
  try {
    rows = await api('/api/community/following?offset=' + offset);
  } catch (error) {
    panel.textContent = error.message;
    return;
  }
  if (!panel.isConnected || !modal.open) return;
  panel.innerHTML = rows.slice(0, 20).map((person) =>
    `<div class="artist-row">${author(person)}${followButton(person, true)}</div>`
  ).join('') || t('You aren’t following anyone yet.', '尚未追蹤任何創作者。');
  const pages = document.createElement('div');
  panel.append(pages);
  pagination(pages, offset, rows.length, 20, n => act(() => subscriptions(n))(), rows.length > 20);
  panel.onclick = act(async (e) => {
    const b = e.target.closest('[data-follow]');
    if (b) await toggleFollow(b);
  });
}

function likeButton(p) {
  return button((p.liked ? '♥ ' : '♡ ') + p.likes,
    `aria-label="${t('Like', '喜歡')} ${p.likes}" data-like="${p.liked}" aria-pressed="${p.liked}"`);
}
function galleryCard(p) {
  const alt = p.caption || t('Published artwork', '公開作品');
  return `<article class="card" data-post="${p.job}">
    <button class="open-print" aria-haspopup="dialog" aria-label="${t('View post by', '查看貼文')} ${escape(p.author.nickname)}">
      <img loading="lazy" decoding="async" src="/api/community/posts/${p.job}/preview" alt="${escape(alt)}">
    </button>
    <div class="card-body">${author(p.author)}<small>${publishedTime(p.published, false)}</small>
      <p>${escape(p.caption)}</p>
      <div class="actions">${likeButton(p)}
        ${button(t('Comments', '留言'), `data-comments aria-expanded="false" aria-controls="comments-${p.job}"`)}
      </div>
      <div class="thread" id="comments-${p.job}" hidden></div>
    </div>
  </article>`;
}
function publishedTime(seconds, full = true) {
  const date = new Date(seconds * 1000);
  return date.toLocaleString(lang === 'en' ? 'en' : 'zh-TW',
    {dateStyle: 'medium', ...(full ? {timeStyle: 'short'} : {})});
}
function followButton(person, following) {
  if (viewer?.username === person.username) return '';
  return button(following ? t('Following', '追蹤中') : t('Follow', '追蹤'),
    `data-follow="${escape(person.username)}" aria-pressed="${!!following}" class="${following ? '' : 'primary'}"`);
}
function signInHere() {
  afterLogin = location.hash.slice(1) || 'community';
  auth('login');
}
async function toggleFollow(b) {
  if (!viewer) return signInHere();
  if (b.disabled) return;
  b.disabled = true;
  const name = b.dataset.follow;
  try {
    const {following} = await api('/api/community/creators/' + idPath(name) + '/follow',
      b.getAttribute('aria-pressed') === 'true' ? 'DELETE' : 'PUT');
    for (const other of document.querySelectorAll('[data-follow]')) {
      if (other.dataset.follow !== name) continue;
      other.setAttribute('aria-pressed', String(following));
      other.classList.toggle('primary', !following);
      other.textContent = following ? t('Following', '追蹤中') : t('Follow', '追蹤');
    }
  } finally {
    b.disabled = false;
  }
}
function syncLikes(id, updated) {
  for (const card of document.querySelectorAll('[data-post]')) {
    if (card.dataset.post !== id) continue;
    const b = card.querySelector('[data-like]');
    b.dataset.like = String(updated.liked);
    b.setAttribute('aria-pressed', String(updated.liked));
    b.setAttribute('aria-label', t('Like', '喜歡') + ' ' + updated.likes);
    b.textContent = (updated.liked ? '♥ ' : '♡ ') + updated.likes;
  }
}
async function openPost(id) {
  dialog(t('Post details', '貼文詳情'),
    `<div id="print" role="region" aria-labelledby="modalTitle"><p role="status">${t('Loading post…', '載入貼文中…')}</p></div>`, 'artwork');
  const panel = by('print');
  let p;
  try {
    p = await api('/api/community/posts/' + idPath(id));
  } catch (err) {
    if (panel.isConnected) panel.textContent = err.message;
    return;
  }
  if (!panel.isConnected || !modal.open) return;
  const format = formats().find(([key]) => key === p.shape) || formats()[0];
  const style = styles().find(([key]) => key === p.style)?.[1] || '';
  panel.innerHTML = `<div class="art-stage">
      <img alt="${escape(p.caption || t('Published artwork', '公開作品'))}">
      <span role="status">${t('Loading image…', '載入圖片中…')}</span>
    </div>
    <div class="art-info" data-post="${p.job}">
      <div class="artist-row">${author(p.author)}${followButton(p.author, p.following)}</div>
      <small>${publishedTime(p.published)}</small>
      ${p.caption ? `<p class="caption">${escape(p.caption)}</p>` : ''}
      <dl class="print-settings">
        <div><dt>${t('Style', '風格')}</dt><dd>${style}</dd></div>
        <div><dt>${t('Size', '尺寸')}</dt><dd>${format[2]}</dd></div>
        <div><dt>${t('Steps', '步數')}</dt><dd>${escape(p.steps)}</dd></div>
      </dl>
      <div class="actions">${likeButton(p)}<strong>${t('Comments', '留言')}</strong></div>
      <div class="thread"><small role="status">${t('Loading comments…', '載入留言中…')}</small></div>
    </div>`;
  const image = panel.querySelector('.art-stage img');
  image.onload = () => { image.nextElementSibling.hidden = true; };
  image.onerror = () => {
    image.nextElementSibling.textContent = t('Image unavailable.', '圖片已無法載入。');
    image.hidden = true;
    image.nextElementSibling.hidden = false;
  };
  image.src = '/api/community/posts/' + idPath(id) + '/image';
  panel.onclick = postClick;
  syncLikes(id, p);
  const card = panel.querySelector('.art-info');
  try {
    await thread(card, id, 0);
  } catch (err) {
    card.querySelector('.thread').textContent = err.message;
  }
}
const postClick = act(async (e) => {
  const card = e.target.closest('[data-post]');
  if (!card) return;
  const id = card.dataset.post,
    b = e.target.closest('button');
  if (e.target.closest('a, form, .thread')) return;
  if ((!b || b.classList.contains('open-print')) && card.classList.contains('card'))
    return openPost(id);
  if (!b) return;
  if (b.hasAttribute('data-follow')) return toggleFollow(b);
  if (b.hasAttribute('data-like')) {
    if (!viewer) return signInHere();
    if (b.disabled) return;
    b.disabled = true;
    try {
      const updated = await api(
        '/api/community/posts/' + id + '/like',
        b.dataset.like === 'true' ? 'DELETE' : 'PUT',
      );
      syncLikes(id, updated);
      if (!updated.liked && feedScope === 'liked' && by('feedToolbar')) {
        await feed(null, pageVersion, false);
        if (!modal.open) by('feedScopeLiked')?.focus();
      }
    } finally {
      b.disabled = false;
    }
  }
  if (b.hasAttribute('data-comments')) {
    const box = card.querySelector('.thread');
    setThreadOpen(b, box, box.hidden);
    if (box.hidden || box.hasChildNodes()) return;
    box.innerHTML = `<small role="status">${t('Loading comments…', '載入留言中…')}</small>`;
    try {
      await thread(card, id, 0);
    } catch (error) {
      box.replaceChildren();
      if (box.hidden || !box.isConnected) return;
      setThreadOpen(b, box, false);
      throw error;
    }
  }
});
// Twelve works make complete rows at each of the gallery's one to four columns.
const feedBatchSize = 12;
async function feed(creator, version, home, after = null) {
  const request = ++feedRequest;
  const size = home ? 3 : feedBatchSize;
  const scope = home || creator ? 'all' : feedScope;
  const params = new URLSearchParams({limit: home ? size : size + 1});
  if (!home) {
    params.set('sort', creator ? 'newest' : feedSort);
    params.set('scope', scope);
    if (after) params.set('after', after);
  }
  if (creator) params.set('creator', creator);
  const area = by('feed');
  if (!after && !home) {
    area.innerHTML = `<div class="empty" role="status">${t('Loading works…', '載入作品中…')}</div>`;
  }
  const more = after ? by('feedMore') : null;
  if (more) {
    more.setAttribute('aria-disabled', 'true');
    more.textContent = t('Loading works…', '載入作品中…');
    by('feedMoreStatus').textContent = '';
  }
  area.setAttribute('aria-busy', 'true');
  const loading = new AbortController();
  feedController?.abort();
  feedController = loading;
  try {
    const batch = await api('/api/community/posts?' + params, 'GET', undefined, {}, loading.signal);
    if (version !== pageVersion || request !== feedRequest) return;
    const rows = batch.slice(0, size);
    if (creator && !by('creator').dataset.loaded) {
      const person = await api('/api/community/creators/' + idPath(creator)).catch(() => rows[0]?.author);
      if (version !== pageVersion || request !== feedRequest) return;
      if (person) {
        by('creator').innerHTML = profileHeading(person) + followButton(person, person.following);
        by('creator').dataset.loaded = 'true';
        const follow = by('creator').querySelector('[data-follow]');
        if (follow) follow.onclick = act(() => toggleFollow(follow));
      }
    }
    if (!rows.length && !after) {
      if (creator) {
        area.innerHTML = `<div class="empty">${t('This creator hasn’t published any works yet.', '這位創作者還沒有公開作品。')}</div>`;
        return;
      }
      area.innerHTML = scope === 'all'
        ? `<div class="empty">${t('No published works yet.', '目前還沒有公開作品。')} <a href="#studio">${t('Create an image', '開始創作')} ↗</a></div>`
        : `<div class="empty">${t('No liked posts here yet.', '這裡還沒有你按過讚的作品。')} ${button(t('Browse posts', '瀏覽作品'), 'data-feed-scope="all"')}</div>`;
      area.querySelector('[data-feed-scope]')?.addEventListener('click', () => {
        by('feedScopeAll').click();
        by('feedScopeAll').focus();
      });
      return;
    }
    const hasMore = !home && batch.length > size;
    let firstNewCard;
    if (after) {
      const gallery = area.querySelector('.gallery');
      const known = new Set(Array.from(gallery.children, card => card.dataset.post));
      const previousLastCard = gallery.lastElementChild;
      const cards = rows.filter(row => !known.has(row.job));
      gallery.insertAdjacentHTML('beforeend', cards.map(galleryCard).join(''));
      firstNewCard = previousLastCard?.nextElementSibling;
    } else {
      area.innerHTML = `<div class="gallery">${rows.map(galleryCard).join('')}</div>${
        hasMore ? `<div class="feed-more">
          ${button(t('Load more works', '載入更多作品'), 'id="feedMore" class="primary"')}
          <p id="feedMoreStatus" class="muted" role="status" tabindex="-1"></p>
        </div>` : ''}`;
    }
    area.onclick = postClick;
    const next = by('feedMore');
    const hadFocus = after && document.activeElement === next;
    if (hasMore) {
      const last = rows.at(-1);
      const cursor = btoa(JSON.stringify([last.published, last.likes, last.job]));
      next.onclick = () => {
        if (area.getAttribute('aria-busy') !== 'true') return feed(creator, version, false, cursor);
      };
    } else if (next) {
      next.hidden = true;
      by('feedMoreStatus').textContent = t('You’ve reached the end.', '已顯示全部作品。');
    }
    if (hadFocus) {
      const target = firstNewCard?.querySelector('.open-print') || (hasMore ? next : by('feedMoreStatus'));
      target.focus();
    }
  } catch (error) {
    if (error.name === 'AbortError' || request !== feedRequest || version !== pageVersion) return;
    if (more) {
      by('feedMoreStatus').textContent = t('Couldn’t load more works. Try again.', '無法載入更多作品，請再試一次。');
      return;
    }
    area.innerHTML = `<div class="empty" role="status">${escape(error.message)} ${button(t('Try again', '再試一次'), 'id="retryFeed"')}</div>`;
    by('retryFeed').onclick = act(() => feed(creator, version, home));
  } finally {
    if (request === feedRequest && version === pageVersion) {
      area.removeAttribute('aria-busy');
      if (more) {
        more.removeAttribute('aria-disabled');
        more.textContent = t('Load more works', '載入更多作品');
      }
    }
  }
}
function feedToolbar(version) {
  const options = [
    ['newest', t('Newest first', '最新發布')],
    ['oldest', t('Oldest first', '最早發布')],
    ['popular', t('Most liked', '愛心最多')],
  ];
  const reload = () => feed(null, version, false);
  if (!viewer) feedScope = 'all';
  const scopes = [['all', 'feedScopeAll', t('All posts', '全部作品')], ['liked', 'feedScopeLiked', t('Liked', '已按讚')]];
  by('feedToolbar').innerHTML = `
    ${viewer ? `<div class="feed-scopes" role="group" aria-label="${t('Filter posts', '篩選作品')}">
      ${scopes.map(([scope,id,label]) => button(label, `id="${id}" aria-pressed="${scope === feedScope}"`)).join('')}
    </div>` : ''}
    <label class="feed-sort" for="feedSort"><span>${t('Sort by', '排序')}</span>
      <select id="feedSort">${options.map(([value,label]) => `<option value="${value}">${label}</option>`).join('')}</select>
    </label>`;
  const sort = by('feedSort');
  sort.value = feedSort;
  sort.onchange = act(async () => {
    feedSort = sort.value;
    localStorage.setItem('folio-feed-sort', feedSort);
    await reload();
  });
  for (const [scope,id] of scopes) {
    const item = by(id);
    if (item) item.onclick = act(async () => {
      if (feedScope === scope) return;
      feedScope = scope;
      for (const [value,other] of scopes) by(other).setAttribute('aria-pressed', String(value === scope));
      await reload();
    });
  }
  return reload();
}
function setThreadOpen(button, box, open) {
  box.hidden = !open;
  button.setAttribute('aria-expanded', String(open));
  button.textContent = open ? t('Hide comments', '收合留言') : t('Comments', '留言');
}
async function thread(card, id, offset) {
  const rows = await api(
    '/api/community/posts/' + id + '/comments?offset=' + offset,
  );
  const box = card.querySelector('.thread');
  box.innerHTML = `<div class="comments">${rows.map((c) => `<div class="comment">${author(c.author)}<p>${escape(c.body)}</p></div>`).join('') || t('No comments yet.', '尚無留言。')}<div class="more"></div><form class="form">${field(t('Your comment', '你的留言'), 'body', 'text', 'maxlength="500" required')}<button>${t('Post comment', '送出留言')}</button></form></div>`;
  pagination(box.querySelector('.more'), offset, rows.length, 30, (n) =>
    act(() => thread(card, id, n))(),
  );
  box.querySelector('form').onsubmit = act(async (e) => {
    if (!viewer) {
      afterLogin = location.hash.slice(1);
      auth('login');
      return;
    }
    const submit = e.target.querySelector('button');
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      await api('/api/community/posts/' + id + '/comments', 'POST', {
        body: e.target.elements.body.value,
      });
      for (const other of document.querySelectorAll('[data-post]')) {
        if (other === card || other.dataset.post !== id) continue;
        const box = other.querySelector('.thread');
        if (box.hidden) box.replaceChildren();
        else if (!box.querySelector('input')?.value) act(() => thread(other, id, 0))();
      }
      await thread(card, id, 0);
    } finally {
      submit.disabled = false;
    }
  });
}
function profileHeading(person) {
  return `${avatar(person)}<span>${escape(person.nickname)}<small>@${escape(person.username)}</small></span>`;
}
function settings() {
  const passwordForm = viewer.canChangePassword ? `<form id="pass" class="panel form">
    <h2>${t('Folio password', 'Folio 網站密碼')}</h2>
    ${field(t('Current password', '目前密碼'), 'current', 'password', 'autocomplete="current-password" required')}
    ${field(t('New password · 12+ characters', '新密碼 · 至少 12 字元'), 'password', 'password', 'autocomplete="new-password" minlength="12" maxlength="256" required')}
    <button>${t('Change password', '修改密碼')}</button></form>` : '';
  page.innerHTML = `<h1 class="page-title">${t('Your profile', '個人設定')}</h1><div class="profile-layout"><form id="profileForm" class="panel form"><div class="person">${profileHeading(viewer)}</div>${field(t('User Name', '使用者名稱'), 'nickname', 'text', 'autocomplete="nickname" maxlength="48" required')}${field(t('Profile picture', '頭貼'), 'avatar', 'file', 'accept="image/png,image/jpeg,image/webp"')}<button class="primary">${t('Save profile', '儲存個人資料')}</button></form>
 ${button(t('Following', '追蹤中'), 'id="subscriptions"')} ${passwordForm}<div id="connect"></div>${button(t('Sign out', '登出'), 'id="logout"')}</div>`;
  by('subscriptions').onclick = act(() => subscriptions());
  by('profileForm').elements.nickname.value = viewer.nickname;
  by('profileForm').onsubmit = act(async (e) => {
    const f = e.target;
    const file = f.elements.avatar.files[0];
    if (file) {
      if (file.size > 2000000) throw Error(t(...errors.avatar_size));
      await api('/api/profile/avatar', 'PUT', file);
    }
    await api('/api/profile', 'PUT', { nickname: f.elements.nickname.value });
    viewer = await api('/api/profile');
    render();
    notify(t('Profile saved.', '已儲存個人資料。'));
  });
  if (by('pass')) by('pass').onsubmit = act(async (e) => {
    const f = e.target;
    await api(
      '/api/profile/password',
      'PUT',
      Object.fromEntries(new FormData(f)),
    );
    viewer = await api('/api/profile');
    settings();
    notify(t('Password changed.', '密碼已更新。'));
  });
  if (viewer.googleLinked)
    by('connect').textContent = t(
      'Google account connected',
      '已連結 Google 帳戶',
    );
  else googleButton(by('connect'), true);
  by('logout').onclick = act(async () => {
    await api('/api/logout', 'POST');
    viewer = null;
    draft = {};
    sessionStorage.removeItem('folio-draft');
    pendingJob = null;
    go('home');
  });
}
async function render() {
  if (googleContext?.link) clearGoogleButton();
  feedController?.abort();
  const version = ++pageVersion;
  clearTimeout(timer);
  by('notice').hidden = true;
  const [r, encoded] = location.hash.slice(1).split('/');
  const route = ['community', 'studio', 'profile'].includes(r) ? r : 'home';
  navigation(route);
  if (route === 'studio') {
    studio();
    await loadJobs(version);
    return;
  }
  if (route === 'profile') {
    if (viewer) {
      settings();
      return;
    }
    afterLogin = 'profile';
    go('home');
    auth('login');
    return;
  }
  if (route === 'home') {
    home();
    await feed(null, version, true);
    return;
  }
  if (encoded) {
    const creator = decodeURIComponent(encoded);
    page.innerHTML = `<h1 id="creator" class="page-title person">@${escape(creator)}</h1>
      <a href="#community">← ${t('Back to community', '回社群藝廊')}</a>
      <div id="feed"></div>`;
    await feed(creator, version, false);
    return;
  }
  page.innerHTML = `<h1 class="page-title">${t('Community gallery', '社群藝廊')}</h1>
    <div id="feedToolbar" class="feed-toolbar"></div><div id="feed"></div>`;
  await feedToolbar(version);
}
window.addEventListener('hashchange', () => {
  if (modal.open && modal.className) modal.close();
  saveDraft();
  feedScope = 'all';
  jobsOffset = 0;
  act(render)();
});
document.addEventListener('visibilitychange', () => {
  refreshBell();
  if (document.hidden) clearTimeout(timer);
  else if (by('jobs') && by('output').dataset.key !== 'sending') act(() => loadJobs(pageVersion))();
});
act(async () => {
  await Promise.all([
    api('/api/providers')
      .then((value) => (providers = value))
      .catch(() => {}),
    api('/api/profile')
      .then((value) => (viewer = value))
      .catch(() => {}),
  ]);
  await render();
})();
