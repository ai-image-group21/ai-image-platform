// The second line is set in italic on the landing page.
const homeHeadlines = {
  en: ['Imagine it.', 'Give it form.'],
  zh: ['讓想像', '有形。'],
};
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
  feedOffset = 0,
  pendingJob = null,
  afterLogin = 'studio';
const page = by('page'),
  modal = by('modal');
const errors = {
  email_unavailable: [
    'Email delivery is unavailable. Try again later.',
    '目前無法寄送郵件，請稍後再試。',
  ],
  code_invalid: ['This code is incorrect or expired.', '驗證碼有誤或已過期。'],
  account_exists: [
    'This email or username is already in use.',
    '此信箱或帳號已有人使用。',
  ],
  slow_down: ['Please wait before trying again.', '請稍候再試。'],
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
  post_missing: ['This post is no longer available.', '找不到此貼文。'],
};
async function api(path, method = 'GET', body, extra = {}) {
  const raw = body instanceof Blob;
  const res = await fetch(path, {
    method,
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
    throw new Error(
      pair
        ? t(...pair)
        : defaults[res.status] ||
            t('Request failed. Try again.', '操作失敗，請再試一次。'),
    );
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
function dialog(title, content) {
  by('modalContent').innerHTML =
    button('×', `class="close" aria-label="${t('Close', '關閉')}"`) +
    `<h2 id="modalTitle">${title}</h2>${content}<p id="dialogNote" class="feedback" role="status"></p>`;
  by('modalContent').querySelector('.close').onclick = () => modal.close();
  if (!modal.open) modal.showModal();
}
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
    button(t('繁中', 'English'), 'id="language" class="language"') +
    (viewer
      ? `<a href="#profile">${t('Profile', '個人設定')}</a>`
      : button(t('Sign in', '登入'), 'id="signIn" class="primary"'));
  by('language').onclick = () => {
    saveDraft();
    lang = lang === 'en' ? 'zh' : 'en';
    localStorage.setItem('folio-language', lang);
    render();
  };
  if (by('signIn')) by('signIn').onclick = () => auth('login');
}
let googleScript;
async function googleButton(target, link) {
  if (!providers.google) return;
  if (!googleScript)
    googleScript = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'https://accounts.google.com/gsi/client';
      s.onload = resolve;
      s.onerror = () => {
        googleScript = null;
        reject(
          new Error(t('Google sign-in unavailable.', '無法載入 Google 登入。')),
        );
      };
      document.head.append(s);
    });
  await googleScript;
  if (!target?.isConnected) return;
  google.accounts.id.initialize({
    client_id: providers.google,
    callback: (r) =>
      act(async () => {
        await api(link ? '/api/profile/google' : '/api/google', 'POST', {
          credential: r.credential,
        });
        viewer = await api('/api/profile');
        if (modal.open) modal.close();
        go(link ? 'profile' : afterLogin);
      })(),
  });
  google.accounts.id.renderButton(target, {
    theme: 'outline',
    size: 'large',
    locale: lang === 'en' ? 'en' : 'zh_TW',
  });
}
function auth(mode) {
  const reg = mode === 'register';
  const tabs = `<div class="tabs row">${button(t('Sign in', '登入'), `id="aLogin" aria-pressed="${!reg}"`)}${button(t('Create account', '註冊'), `id="aRegister" aria-pressed="${reg}"`)}</div>`;
  dialog(
    t('Your account', '你的帳號'),
    tabs +
      `<form id="account" class="form">
 ${reg ? field(t('Email', '電子信箱'), 'email', 'email', 'autocomplete="email" required') + button(t('Send verification code', '寄送驗證碼'), 'id="sendCode"') + field(t('Verification code', '驗證碼'), 'code', 'text', 'inputmode="numeric" pattern="[0-9]{6}" autocomplete="one-time-code" required') : ''}
 ${field(t('Username', '帳號'), 'username', 'text', reg ? 'autocomplete="username" pattern="[A-Za-z0-9_]{3,32}" required' : 'autocomplete="username" required')}
 ${reg ? '<small>' + t('3–32 letters, numbers or underscores.', '3–32 個英文字母、數字或底線。') + '</small>' : ''}
 ${field(reg ? t('Password · 12+ characters', '密碼 · 至少 12 字元') : t('Password', '密碼'), 'password', 'password', reg ? 'minlength="12" maxlength="256" autocomplete="new-password" required' : 'autocomplete="current-password" required')}
 <button class="primary">${reg ? t('Create account', '建立帳號') : t('Sign in', '登入')}</button></form><div id="google"></div>`,
  );
  by('aLogin').onclick = () => auth('login');
  by('aRegister').onclick = () => auth('register');
  if (reg)
    by('sendCode').onclick = act(async () => {
      const email = by('account').elements.email;
      if (!email.reportValidity()) return;
      await api('/api/register/code', 'POST', { email: email.value });
      notify(
        providers.email === 'local'
          ? t(
              'Preview code saved in data/preview-mail.',
              '預覽驗證信已存入 data/preview-mail。',
            )
          : t(
              'Check your inbox. The code expires in 10 minutes.',
              '請查看信箱，驗證碼十分鐘後到期。',
            ),
      );
    });
  by('account').onsubmit = act(async () => {
    const body = Object.fromEntries(new FormData(by('account')));
    await api(reg ? '/api/register' : '/api/login', 'POST', body);
    viewer = await api('/api/profile');
    modal.close();
    go(afterLogin);
  });
  googleButton(by('google'), false).catch((e) => notify(e.message));
}
function avatar(person) {
  return person.avatar
    ? `<img class="avatar" src="${escape(person.avatar)}" alt="">`
    : `<span class="avatar">${escape((person.nickname || '?').slice(0, 1))}</span>`;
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
  return `<label>${title}<select name="${name}">${items.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select></label>`;
}
function studio() {
  page.innerHTML = `<h1 class="page-title">${t('Image studio', '圖片工作室')}</h1><div class="workspace"><form class="panel form" id="generate">
 ${area(t('Describe your image in English', '用英文描述你的畫面'), 'prompt', 'maxlength="500" required')}
 ${select(t('Style', '風格'), 'style', [
   ['natural', t('Natural', '自然')],
   ['cinematic', t('Cinematic', '電影')],
   ['woodcut', t('Woodcut', '木刻')],
   ['watercolor', t('Watercolor', '水彩')],
 ])}
 <div class="pair">${select(t('Format', '比例'), 'shape', [
   ['square', '1:1'],
   ['portrait', '3:4'],
   ['landscape', '4:3'],
 ])}${select(t('Sampling', '採樣'), 'steps', [
   [1, t('1 step', '一步')],
   [2, t('2 steps', '兩步')],
 ])}</div>
 ${field(t('Seed (optional)', '種子（選填）'), 'seed', 'number', 'min="0" max="2147483647"')}
 <button class="primary" id="generateButton">${t('Generate image', '生成圖片')} ↗</button></form><div id="output" class="sheet"></div></div>
 <div class="section-head gap"><h2>${t('My images', '我的作品')}</h2></div><div id="jobs" class="gallery"></div><div id="pages" class="actions"></div>`;
  const f = by('generate');
  for (const [key, value] of Object.entries(draft)) {
    if (f.elements[key]) f.elements[key].value = value;
  }
  f.elements.prompt.placeholder = t(
    'A coastal village in indigo ink, at dusk…',
    '例如：A coastal village in indigo ink, at dusk…',
  );
  f.oninput = saveDraft;
  by('output').textContent = t(
    'Your image will appear here.',
    '生成的圖片會顯示在這裡。',
  );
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
    const b = by('generateButton');
    b.disabled = true;
    try {
      await api(
        '/api/jobs',
        'POST',
        { ...draft, steps: Number(draft.steps), seed: pendingJob.seed },
        { 'Idempotency-Key': pendingJob.id },
      );
      pendingJob = null;
      jobsOffset = 0;
      pollingDelay = 3000;
      await loadJobs(pageVersion);
    } finally {
      b.disabled = false;
    }
  });
}
function pagination(target, offset, count, limit, change) {
  target.replaceChildren();
  for (const [text, n, enabled] of [
    [t('Previous', '上一頁'), offset - limit, offset > 0],
    [t('Next', '下一頁'), offset + limit, count === limit],
  ]) {
    if (enabled) {
      const b = document.createElement('button');
      b.textContent = text;
      b.onclick = () => change(n);
      target.append(b);
    }
  }
}
async function loadJobs(version) {
  if (!viewer || !by('jobs')) return;
  const rows = await api('/api/jobs?offset=' + jobsOffset);
  if (version !== pageVersion) return;
  by('jobs').innerHTML = rows.length
    ? rows
        .map(
          (j) =>
            `<article class="card" data-job="${escape(j.id)}">${j.status === 'succeeded' ? `<img loading="lazy" src="/api/jobs/${j.id}/image" alt="${escape(j.prompt)}">` : ''}<div class="card-body"><small>${statuses()[j.status]} · ${t('Seed', '種子')} ${j.seed}</small><p>${escape(j.prompt)}</p><div class="actions">${button(t('Use settings', '套用設定'), 'data-do="reuse"')}${j.status === 'succeeded' ? `<a class="btn" href="/api/jobs/${j.id}/image" download>${t('Download', '下載')}</a>${button(j.published ? t('Unpublish', '從社群下架') : t('Publish', '發表到社群'), `data-do="${j.published ? 'withdraw' : 'publish'}"`)}${button(t('Share link', '分享連結'), 'data-do="share"')}${button(t('Revoke links', '撤銷連結'), 'data-do="revoke"')}` : ''}${['succeeded', 'failed'].includes(j.status) ? button(t('Delete', '刪除'), 'data-do="delete"') : ''}</div></div></article>`,
        )
        .join('')
    : `<p class="muted">${t('Your saved images will appear here.', '你的作品會收藏在這裡。')}</p>`;
  const done = rows[0];
  if (done?.status === 'succeeded')
    by('output').innerHTML =
      `<img src="/api/jobs/${done.id}/image" alt="${escape(done.prompt)}">`;
  else
    by('output').textContent = rows[0]
      ? statuses()[rows[0].status]
      : t('Your image will appear here.', '生成的圖片會顯示在這裡。');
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
        form.elements[name].value = value;
      saveDraft();
      form.elements.prompt.focus();
      return;
    }
    if (action === 'publish') {
      dialog(
        t('Publish to community', '發表到社群'),
        `<form id="publish" class="form">${area(t('Caption (optional)', '說明（選填）'), 'caption', 'maxlength="500"')}<small>${t('Anyone can view your post. Members can comment.', '所有人都可瀏覽，登入後可留言。')} ${t('Visible until', '展示至')} ${new Date((selected.created + 604800) * 1000).toLocaleDateString(lang === 'en' ? 'en' : 'zh-TW')}.</small><button class="primary">${t('Publish', '發布')}</button></form>`,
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
      const link = await api('/api/jobs/' + job + '/share', 'POST');
      dialog(
        t('Share link · 24 hours', '分享連結 · 24 小時'),
        field(t('Copy this link', '複製連結'), 'url', 'text', 'readonly'),
      );
      const input = by('modalContent').querySelector('input');
      input.value = location.origin + link.path;
      input.select();
      return;
    }
    if (action === 'revoke') {
      await api('/api/jobs/' + job + '/share', 'DELETE');
      notify(t('Links revoked.', '已撤銷分享連結。'));
      return;
    }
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
  pagination(by('pages'), jobsOffset, rows.length, 20, (n) => {
    jobsOffset = n;
    render();
  });
  clearTimeout(timer);
  if (
    rows.some((j) => ['queued', 'running'].includes(j.status)) &&
    !document.hidden
  ) {
    timer = setTimeout(() => act(() => loadJobs(version))(), pollingDelay);
    pollingDelay = Math.min(15000, pollingDelay + 2000);
  }
}
async function feed(creator, version, home) {
  const rows = await api(
    '/api/community/posts?offset=' +
      (home ? 0 : feedOffset) +
      (creator ? '&creator=' + idPath(creator) : ''),
  );
  if (version !== pageVersion) return;
  const area = by('feed');
  if (!rows.length && (home || !feedOffset)) {
    area.innerHTML = `<div class="empty">${t('No published works yet.', '目前還沒有公開作品。')} <a href="#studio">${t('Create an image', '開始創作')} ↗</a></div>`;
    return;
  }
  area.innerHTML = `<div class="gallery">${(home ? rows.slice(0, 3) : rows).map((p) => `<article class="card" data-post="${p.job}"><img loading="lazy" src="/api/community/posts/${p.job}/image" alt="${escape(p.caption || t('Published artwork', '公開作品'))}"><div class="card-body">${author(p.author)}<small>${new Date(p.published * 1000).toLocaleDateString(lang === 'en' ? 'en' : 'zh-TW')}</small><p>${escape(p.caption)}</p><div class="actions">${button((p.liked ? '♥ ' : '♡ ') + p.likes, `aria-label="${t('Like', '喜歡')} ${p.likes}" data-like="${p.liked}" aria-pressed="${p.liked}"`)}${button(t('Comments', '留言'), 'data-comments')}</div><div class="thread"></div></div></article>`).join('')}</div><div id="feedPages"></div>`;
  area.onclick = act(async (e) => {
    const card = e.target.closest('[data-post]');
    if (!card) return;
    const id = card.dataset.post,
      b = e.target.closest('button');
    if (!b) return;
    if (b.hasAttribute('data-like')) {
      if (!viewer) {
        afterLogin = location.hash.slice(1) || 'community';
        auth('login');
        return;
      }
      const liked = b.dataset.like === 'true';
      await api(
        '/api/community/posts/' + id + '/like',
        liked ? 'DELETE' : 'PUT',
      );
      await feed(creator, version, home);
    }
    if (b.hasAttribute('data-comments')) {
      await thread(card, id, 0);
    }
  });
  if (!home)
    pagination(by('feedPages'), feedOffset, rows.length, 20, (n) => {
      feedOffset = n;
      render();
    });
}
async function thread(card, id, offset) {
  const rows = await api(
    '/api/community/posts/' + id + '/comments?offset=' + offset,
  );
  const box = card.querySelector('.thread');
  box.innerHTML = `<div class="comments">${rows.map((c) => `<p><strong>${escape(c.author.nickname)}</strong> · ${escape(c.body)}</p>`).join('') || t('No comments yet.', '尚無留言。')}<div class="more"></div><form class="form">${field(t('Your comment', '你的留言'), 'body', 'text', 'maxlength="500" required')}<button>${t('Post comment', '送出留言')}</button></form></div>`;
  pagination(box.querySelector('.more'), offset, rows.length, 30, (n) =>
    act(() => thread(card, id, n))(),
  );
  box.querySelector('form').onsubmit = act(async (e) => {
    if (!viewer) {
      afterLogin = location.hash.slice(1);
      auth('login');
      return;
    }
    await api('/api/community/posts/' + id + '/comments', 'POST', {
      body: e.target.elements.body.value,
    });
    await thread(card, id, 0);
  });
}
function settings() {
  page.innerHTML = `<h1 class="page-title">${t('Your profile', '個人設定')}</h1><div class="profile-layout"><form id="profileForm" class="panel form">${avatar(viewer)}<small>@${escape(viewer.username)}</small>${field(t('Nickname', '暱稱'), 'nickname', 'text', 'maxlength="48" required')}${field(t('Profile picture', '頭貼'), 'avatar', 'file', 'accept="image/png,image/jpeg,image/webp"')}<button class="primary">${t('Save profile', '儲存個人資料')}</button></form>
 <form id="pass" class="panel form"><h2>${t('Password', '密碼')}</h2>${viewer.hasPassword ? field(t('Current password', '目前密碼'), 'current', 'password', 'autocomplete="current-password" required') : ''}${field(t('New password · 12+ characters', '新密碼 · 至少 12 字元'), 'password', 'password', 'autocomplete="new-password" minlength="12" required')}<button>${t('Change password', '修改密碼')}</button></form><div id="connect"></div>${button(t('Sign out', '登出'), 'id="logout"')}</div>`;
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
  by('pass').onsubmit = act(async (e) => {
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
  else googleButton(by('connect'), true).catch((e) => notify(e.message));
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
    page.innerHTML = `<section class="hero"><div><h1>${escape(homeHeadlines[lang][0])}<br><em>${escape(homeHeadlines[lang][1])}</em></h1><p>${t('Turn a few words into an image. Keep it in your collection or share it with other artists.', '用幾個詞描繪一幅畫，收藏在自己的圖庫，或與其他創作者分享。')}</p><div class="actions"><a class="btn primary" href="#studio">${t('Open studio', '進入工作室')} ↗</a><a class="btn" href="#community">${t('Explore works', '探索作品')}</a></div></div><figure><img src="/ridgeline.webp" width="960" height="938" alt="${t('Vermilion sun above five engraved mountain ridges', '朱紅落日與五層刻線山脊')}"><figcaption><span>${t('Ridgeline, in five inks', '五色山稜')}</span><span>Folio Atelier</span></figcaption></figure></section><div class="section-head"><h2>${t('From the community', '社群新作')}</h2><a href="#community">${t('View all', '查看全部')} ↗</a></div><div id="feed"></div>`;
    await feed(null, version, true);
    return;
  }
  const creator = encoded ? decodeURIComponent(encoded) : null;
  page.innerHTML = `<h1 class="page-title">${creator ? '@' + escape(creator) : t('Community gallery', '社群藝廊')}</h1>${creator ? `<a href="#community">← ${t('All creators', '所有創作者')}</a>` : ''}<div id="feed"></div>`;
  await feed(creator, version, false);
}
window.addEventListener('hashchange', () => {
  saveDraft();
  feedOffset = 0;
  jobsOffset = 0;
  act(render)();
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(timer);
  else if (by('jobs')) act(() => loadJobs(pageVersion))();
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
