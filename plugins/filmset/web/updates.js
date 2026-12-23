'use strict';
// No background polling. Only the explicit button initiates an external version check.
(() => {
  const panel = document.createElement('dialog');
  panel.id = 'filmUpdate';
  panel.setAttribute('aria-labelledby', 'filmUpdateTitle');
  panel.innerHTML = '<div class="fuBrand"><img src="/logo.svg" alt="">片场 · Film Set</div>' +
    '<h2 id="filmUpdateTitle" aria-live="polite"></h2><div class="fuVersions"></div>' +
    '<p class="fuMessage"></p><section class="fuInfo" hidden></section>' +
    '<div class="fuActions"><a target="_blank" rel="noopener noreferrer" href="https://github.com/wjq1234567/computer-intro-project-03/releases/latest">GitHub 发布页 ↗</a>' +
    '<button type="button" class="fuClose">关闭</button><button type="button" class="fuRun" hidden>检查更新</button></div>';
  document.body.append(panel);
  const find = selector => panel.querySelector(selector);
  const close = find('.fuClose'), run = find('.fuRun'), title = find('h2');
  const message = find('.fuMessage'), info = find('.fuInfo'), versions = find('.fuVersions');
  let serial = 0, busy = false, token;
  function show(headline, copy, action, next) {
    title.textContent = headline;
    message.textContent = copy;
    run.hidden = !action;
    if (action) {
      run.textContent = action;
      run.onclick = next;
    }
  }
  function note(text) {
    // Release notes are third-party text. Nothing in them is executable or auto-linked.
    info.textContent = (text || '').replace(/^#+\s*/gm, '').replace(/\*\*|```\w*/g, '').trim();
    info.hidden = !info.textContent;
  }
  async function request(path, body) {
    const response = await fetch('/api/' + path, body === undefined ? {cache:'no-store'} : {
      method:'POST', headers:{'Content-Type':'application/json','X-Filmset-Update':token},
      body:JSON.stringify(body)
    }).catch(() => {throw Error('无法连接本机工作台，请确认片场仍在运行。');});
    const result = await response.json().catch(() => {throw Error('本机服务已变更，请保存工作后刷新页面。');});
    if (!response.ok) throw Error(result.error || '暂时无法完成操作。');
    return result;
  }
  async function install(item) {
    if (busy) return;
    busy = true;
    close.disabled = true;
    note('');
    show('正在更新片场', '正在下载并核对安装包。请保持工作台开启。');
    try {
      const result = await request('install-update', {confirmed:true,version:item.version,sha256:item.sha256});
      show('v' + result.pending + ' 已准备好', '请先保存工作，关闭片场本地服务，再从原入口启动。只刷新浏览器不会切换版本。' + (result.note || ''));
    } catch (e) {
      show('更新未完成', e.message + ' 当前工作台可以继续使用。', '重新检查', check);
    } finally {
      busy = false;
      close.disabled = false;
      close.focus();
    }
  }
  async function check() {
    const id = ++serial;
    note('');
    versions.textContent = '';
    show('正在检查更新', '正在查询 GitHub 最新正式版。仅获取公开版本信息。');
    try {
      const local = await request('version');
      if (serial !== id) return;
      token = local.token;
      versions.textContent = '当前版本  v' + local.current;
      const item = await request('check-update', {});
      if (serial !== id) return;
      versions.textContent += '    ·    最新正式版  v' + item.version + (item.published ? '    /    '+item.published : '');
      if (item.available) {
        const detail = item.installed ? '安装后会尝试同步已登记的官方 GitHub 插件源。' : '';
        show('有新版本可用', '新版将单独安装到用户目录，下次启动生效。工作区和素材不会被替换。' + detail,
             '更新到 v' + item.version, () => install(item));
        note(item.notes);
      } else if (item.pending) {
        show('v' + item.pending + ' 已准备好', '请先保存工作，关闭本地服务后重新启动片场。');
      } else {
        show(item.version === item.current ? '已是最新正式版' : '当前版本高于最新正式版',
             '无需更新。每次只有点击「检查更新」才会查询 GitHub。');
      }
    } catch (e) {
      if (serial === id) show('暂时无法检查更新', e.message, '重试', check);
    }
  }
  close.onclick = () => { if (!busy) panel.close(); };
  panel.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  panel.addEventListener('close', () => { serial++; });
  panel.addEventListener('keydown', e => e.stopPropagation());
  document.addEventListener('click', e => {
    if (!e.target.closest('button[data-update]')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (!panel.open) {
      panel.showModal();
      check();
    }
  }, true);
})();
