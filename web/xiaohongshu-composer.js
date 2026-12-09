'use strict';

window.createXiaohongshuComposer = ({onChange, submit, readArticle}) => {
  const el = id => document.getElementById(id);
  const dialog = el('xhsComposer');
  const tabs = [...dialog.querySelectorAll('[data-xhs-mode]')];
  const pickers = [...dialog.querySelectorAll('input[type="file"]')];
  const modes = {
    video: {label:'视频', modality:'short_video', extensions:/\.(mp4|mov|webm)$/i, limit:20 * 1024, sizeLabel:'20 GiB', count:1},
    image: {label:'图文', modality:'image_text', extensions:/\.(png|jpe?g|webp)$/i, limit:32, count:9},
    article: {label:'长文', modality:'text'},
  };
  const contentId = 'xiaohongshu-composed-note';
  const buffers = new Map();
  const previewUrls = [];
  let mode = 'video';
  let drafts = [];
  let selected = null;
  let storage;
  let controls = {active:false, busy:true, canPublish:false};
  let working = false;
  const empty = kind => ({mode:kind, id:null, started:false, title:'', text:'', stance:'0', files:[], savedMedia:[], sourceUrl:''});
  const current = () => buffers.get(mode);
  const mib = 1024 * 1024;
  const cut = (text, length) => text.slice(0, length).replace(/[\uD800-\uDBFF]$/, '');

  function message(id, text) {
    el(id).textContent = text;
    el(id).hidden = !text;
  }

  function documentUpdate() {
    const note = current();
    if (!note) return;
    note.title = el('xhsTitle').value;
    note.text = el('xhsText').value;
    note.stance = el('xhsStance').value;
  }

  function problem(note) {
    if (!note.title.trim()) return '请填写笔记标题。';
    if (note.mode === 'article' && !note.text.trim()) return '请填写文章正文。';
    if (note.mode !== 'article' && !note.files.length && !note.savedMedia.length) return '请添加用于预览的媒体。';
    if (!note.stance.trim() || !Number.isFinite(Number(note.stance)) || Math.abs(Number(note.stance)) > 1) return '内容立场应在 −1 至 +1 之间。';
    return '';
  }

  function refreshButtons() {
    const blocked = working || controls.busy;
    const note = current();
    const issue = note?.started ? problem(note) : '';
    el('xhsOpen').disabled = controls.busy;
    el('xhsUseSample').disabled = controls.busy;
    for (const input of [...tabs, ...pickers, ...dialog.querySelectorAll('[data-xhs-file],[data-xhs-disclose]')]) input.disabled = blocked;
    for (const id of ['xhsTitle','xhsText','xhsStance','xhsDraftsToggle','xhsGenerateImage','xhsWriteArticle','xhsImportLink','xhsPasteArticle','xhsImageText','xhsArticleUrl']) el(id).disabled = blocked;
    el('xhsApply').disabled = blocked || !controls.ready || !note?.started || !!issue;
    el('xhsPublish').disabled = el('xhsApply').disabled || !controls.canPublish;
    el('xhsSave').disabled = blocked || !note?.started || !(note.title.trim() || note.text.trim() || note.files.length || note.savedMedia.length);
    if (note?.started) {
      const readiness = controls.ready ? '可先用于发布方案，再检查发布用户或模型设置。' : '导入小红书数据后可用于发布方案。';
      message('xhsReadiness', issue || (!controls.canPublish ? readiness : ''));
    }
  }

  function mediaDescription(file) {
    return {name:cut(file.name, 255), type:file.type, bytes:file.size};
  }

  function allMedia(note) {
    return [...note.savedMedia, ...note.files.map(mediaDescription)];
  }

  function releasePreviewUrls() {
    for (const url of previewUrls.splice(0)) URL.revokeObjectURL(url);
  }

  function showMedia(note) {
    releasePreviewUrls();
    const list = el('xhsMedia');
    list.replaceChildren();
    const add = (info, file, remove) => {
      const item = document.createElement('li');
      if (file) {
        const preview = document.createElement(note.mode === 'video' ? 'video' : 'img');
        const url = URL.createObjectURL(file);
        previewUrls.push(url);
        if (note.mode === 'video') {
          preview.controls = true;
          preview.preload = 'metadata';
        } else preview.alt = info.name;
        preview.addEventListener('error', () => {
          if (preview.isConnected && dialog.open) message('xhsError', `浏览器无法预览 ${info.name}。可换一个文件。`);
        });
        preview.src = url;
        item.append(preview);
      }
      const description = document.createElement('span');
      description.textContent = `${info.name} · ${(info.bytes / mib).toLocaleString('zh-CN', {maximumFractionDigits:2})} MiB` + (file ? '' : ' · 已记录文件信息');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'button small quiet';
      button.textContent = '移除';
      button.setAttribute('aria-label', `移除 ${info.name}`);
      button.addEventListener('click', () => {
        if (working || controls.busy) return;
        remove();
        showMedia(note);
        refreshButtons();
      });
      item.append(description, button);
      list.append(item);
    };
    note.savedMedia.forEach((info, index) => add(info, null, () => note.savedMedia.splice(index, 1)));
    note.files.forEach((file, index) => add(mediaDescription(file), file, () => note.files.splice(index, 1)));
    list.hidden = !list.childElementCount;
  }

  function renderNote() {
    const note = current();
    el('xhsNote').hidden = !note.started;
    el('xhsNoteTitle').textContent = mode === 'article' ? '编辑长文' : `编辑${modes[mode].label}笔记`;
    if (mode === 'article') el('xhsWriteArticle').textContent = note.started ? '继续写作' : '开始写作';
    el('xhsMediaHint').textContent = mode === 'article' ? '' : '媒体在本机预览。仿真使用正文、标题及内容类型。';
    el('xhsTitle').value = note.title;
    el('xhsText').value = note.text;
    el('xhsStance').value = note.stance;
    showMedia(note);
    refreshButtons();
  }

  function setMode(kind, focusTab=false) {
    mode = kind;
    if (!buffers.has(mode)) buffers.set(mode, empty(mode));
    for (const tab of tabs) {
      const active = tab.dataset.xhsMode === mode;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      el(tab.getAttribute('aria-controls')).hidden = !active;
      if (active && focusTab) tab.focus();
    }
    message('xhsError', '');
    message('xhsStatus', '');
    renderNote();
  }

  function startNote(focus=true) {
    const note = current();
    note.started = true;
    renderNote();
    if (focus) el('xhsTitle').focus();
  }

  function addFiles(kind, files) {
    const rules = modes[kind];
    const note = current();
    if (!files.length) return;
    if (files.some(file => !rules.extensions.test(file.name) || !file.size || file.size > rules.limit * mib)) {
      throw new Error(`请选择支持的${rules.label}格式，单个文件不可为空，最大 ${rules.sizeLabel || rules.limit + ' MiB'}。`);
    }
    if (kind === 'video' && files.length !== 1) throw new Error('每篇视频笔记只支持一个视频。');
    if (kind === 'image' && files.length + allMedia(note).length > rules.count) throw new Error('每篇图文最多添加 9 张图片。');
    if (kind === 'video') {
      note.files = files;
      note.savedMedia = [];
    } else note.files.push(...files);
    startNote(false);
  }

  function importText({title='', text='', source_url=''}) {
    const clean = text.replace(/^\uFEFF/, '').trim();
    if (!clean) throw new Error('没有可导入的正文。');
    const note = current();
    note.title = cut(title.trim() || clean.split(/\r?\n/)[0].replace(/^#+\s*/, ''), 300);
    note.text = cut(clean, 20000);
    note.sourceUrl = source_url;
    startNote();
    if (clean.length > note.text.length) message('xhsStatus', '已保留正文开头 20,000 个字符。');
  }

  function showLinkFallback(raw) {
    const link = el('xhsOpenArticle');
    link.removeAttribute('href');
    el('xhsLinkFallback').hidden = true;
    if (!raw) return;
    let url;
    try {url = new URL(raw);} catch {return;}
    if (url.origin !== 'https://mp.weixin.qq.com' || url.username || url.password || !/^\/s(?:\/[A-Za-z0-9_-]+)?\/?$/.test(url.pathname)) return;
    url.hash = '';
    link.href = url.href;
    el('xhsLinkFallback').hidden = false;
  }

  async function importFile(kind, files) {
    if (!files.length) return;
    if (kind !== 'article') {
      addFiles(kind, files);
      return;
    }
    if (files.length !== 1) throw new Error('请选择一个文章文件。');
    const [file] = files;
    if (!/\.(md|markdown|txt|docx)$/i.test(file.name) || !file.size || file.size > 5 * mib) throw new Error('请选择不超过 5 MiB 的 Markdown、TXT 或 .docx。');
    if (/\.docx$/i.test(file.name)) {
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(',')[1]);
        reader.onerror = () => reject(new Error('读取 Word 文件失败。'));
        reader.readAsDataURL(file);
      });
      importText(await readArticle({docx:data}));
    } else {
      importText({title:file.name.replace(/\.[^.]+$/, ''), text:await file.text()});
    }
  }

  async function makeImage() {
    const text = el('xhsImageText').value.trim();
    if (!text) throw new Error('请先输入要放在图片上的文字。');
    const canvas = document.createElement('canvas');
    canvas.width = 900;
    canvas.height = 1200;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#edf6f0';
    ctx.fillRect(0, 0, 900, 1200);
    ctx.fillStyle = '#127d75';
    ctx.fillRect(76, 96, 96, 12);
    ctx.fillStyle = '#17313b';
    ctx.font = '600 49px system-ui, sans-serif';
    ctx.textBaseline = 'top';
    const lines = [];
    for (const paragraph of text.split(/\r?\n/)) {
      let line = '';
      for (const char of paragraph) {
        if (ctx.measureText(line + char).width > 740) {
          lines.push(line);
          line = '';
        }
        line += char;
      }
      lines.push(line);
    }
    if (lines.length > 13) throw new Error('配图文字行数过多，请减少换行。');
    lines.forEach((line, index) => ctx.fillText(line, 76, 180 + index * 70));
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (!blob) throw new Error('无法生成配图，请重试。');
    addFiles('image', [new File([blob], '文字配图.png', {type:'image/png'})]);
    if (!current().text.trim()) {
      current().text = text;
      el('xhsText').value = text;
    }
  }

  function database() {
    if (!storage) storage = new Promise((resolve, reject) => {
      const request = indexedDB.open('task2-xiaohongshu-drafts', 1);
      request.onupgradeneeded = () => request.result.createObjectStore('notes', {keyPath:'id'});
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(new Error('浏览器草稿箱无法开启。'));
    }).catch(error => {storage = null; throw error;});
    return storage;
  }

  async function draftStore(access, operation) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction('notes', access);
      const request = operation(transaction.objectStore('notes'));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(new Error('本机草稿存储失败，请检查浏览器存储空间。'));
    });
  }

  async function refreshDrafts() {
    drafts = (await draftStore('readonly', notes => notes.getAll())).sort((left, right) => right.updated - left.updated);
    el('xhsDraftsToggle').textContent = `草稿箱（${drafts.length}）`;
    el('xhsDraftsEmpty').hidden = !!drafts.length;
    const list = el('xhsDraftList');
    list.replaceChildren();
    for (const draft of drafts) {
      const row = document.createElement('li');
      const load = document.createElement('button');
      const remove = document.createElement('button');
      for (const button of [load,remove]) {
        button.type = 'button';
        button.className = 'button small quiet';
      }
      load.textContent = `${modes[draft.mode].label} · ${draft.title || '未命名笔记'}`;
      load.addEventListener('click', () => {
        if (working || controls.busy) return;
        buffers.set(draft.mode, structuredClone(draft));
        disclose(el('xhsDraftsToggle'), false);
        setMode(draft.mode);
        el('xhsTitle').focus();
      });
      remove.textContent = '删除草稿';
      remove.setAttribute('aria-label', `删除草稿 ${draft.title || '未命名笔记'}`);
      remove.addEventListener('click', () => perform(async () => {
        await draftStore('readwrite', notes => notes.delete(draft.id));
        for (const buffer of buffers.values()) if (buffer.id === draft.id) buffer.id = null;
        await refreshDrafts();
      }));
      row.append(load, remove);
      list.append(row);
    }
  }

  async function perform(action) {
    if (working || controls.busy) return;
    working = true;
    message('xhsError', '');
    message('xhsStatus', '');
    refreshButtons();
    try { await action(); }
    catch (error) { message('xhsError', error.message || '操作失败，请重试。'); }
    finally { working = false; refreshButtons(); }
  }

  function disclose(button, open) {
    el(button.getAttribute('aria-controls')).hidden = !open;
    button.setAttribute('aria-expanded', String(open));
  }

  function apply(publish) {
    const note = current();
    if (problem(note)) return;
    const title = note.title.trim();
    selected = {
      content_id:contentId, title, text:note.text.trim() || title, stance:Number(note.stance), modality:modes[note.mode].modality,
      metadata:{xiaohongshu_composer:true, note_kind:note.mode, attachments:allMedia(note), ...(note.sourceUrl ? {source_url:note.sourceUrl} : {})},
    };
    dialog.close();
    onChange(true);
    if (publish) submit();
  }

  el('xhsOpen').addEventListener('click', () => {
    if (dialog.open) return;
    dialog.showModal();
    setMode(mode, true);
    dialog.scrollTop = 0;
    refreshDrafts().catch(error => message('xhsError', error.message));
  });
  el('xhsClose').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {if (!dialog.open) releasePreviewUrls();});
  el('xhsUseSample').addEventListener('click', () => {
    selected = null;
    onChange(false);
    el('contentSelect').focus();
  });
  for (const tab of tabs) tab.addEventListener('click', () => setMode(tab.dataset.xhsMode));
  el('xhsVideoTab').parentElement.addEventListener('keydown', event => {
    const index = tabs.findIndex(tab => tab.dataset.xhsMode === mode);
    const targets = {ArrowLeft:(index+tabs.length-1)%tabs.length, ArrowRight:(index+1)%tabs.length, Home:0, End:tabs.length-1};
    if (working || !Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    setMode(tabs[targets[event.key]].dataset.xhsMode, true);
  });
  for (const button of dialog.querySelectorAll('[data-xhs-file]')) button.addEventListener('click', () => el(button.dataset.xhsFile).click());
  for (const picker of pickers) picker.addEventListener('change', () => {
    const files = Array.from(picker.files);
    picker.value = '';
    perform(() => importFile(mode, files));
  });
  for (const drop of dialog.querySelectorAll('[data-xhs-drop]')) {
    drop.addEventListener('dragover', event => {event.preventDefault(); if (!working) drop.setAttribute('data-dragging', '');});
    drop.addEventListener('dragleave', event => {if (!drop.contains(event.relatedTarget)) drop.removeAttribute('data-dragging');});
    drop.addEventListener('drop', event => {
      event.preventDefault();
      drop.removeAttribute('data-dragging');
      perform(() => importFile(drop.dataset.xhsDrop, Array.from(event.dataTransfer.files)));
    });
  }
  for (const button of [...dialog.querySelectorAll('[data-xhs-disclose]'),el('xhsDraftsToggle')]) {
    button.addEventListener('click', () => {
      const open = button.getAttribute('aria-expanded') === 'false';
      disclose(button, open);
      if (open) el(button.getAttribute('aria-controls')).querySelector('input,textarea')?.focus();
    });
  }
  el('xhsWriteArticle').addEventListener('click', () => startNote());
  el('xhsGenerateImage').addEventListener('click', () => perform(makeImage));
  el('xhsArticleUrl').addEventListener('input', () => showLinkFallback(''));
  el('xhsPasteArticle').addEventListener('click', () => {
    current().sourceUrl = el('xhsOpenArticle').href;
    startNote(false);
    el('xhsText').focus();
  });
  el('xhsImportLink').addEventListener('click', () => perform(async () => {
    const url = el('xhsArticleUrl').value.trim();
    if (!url) throw new Error('请粘贴公众号文章链接。');
    showLinkFallback('');
    message('xhsStatus', '正在读取文章…');
    try { importText(await readArticle({url})); }
    catch (error) {showLinkFallback(url); throw error;}
    finally { if (el('xhsStatus').textContent === '正在读取文章…') message('xhsStatus', ''); }
  }));
  for (const id of ['xhsTitle','xhsText','xhsStance']) el(id).addEventListener('input', () => {documentUpdate(); refreshButtons();});
  el('xhsSave').addEventListener('click', () => perform(async () => {
    const note = current();
    const record = {...note, id:note.id || crypto.randomUUID(), updated:Date.now()};
    await draftStore('readwrite', notes => notes.put(record));
    note.id = record.id;
    await refreshDrafts();
    message('xhsStatus', '已保存到此浏览器的草稿箱。');
  }));
  el('xhsApply').addEventListener('click', () => apply(false));
  el('xhsPublish').addEventListener('click', () => apply(true));

  return {
    content:() => selected,
    restore(content) {
      if (dialog.open) dialog.close();
      selected = content?.metadata?.xiaohongshu_composer === true ? content : null;
      if (!selected) return;
      mode = Object.hasOwn(modes, content.metadata.note_kind) ? content.metadata.note_kind : 'article';
      const savedMedia = Array.isArray(content.metadata.attachments) ? content.metadata.attachments.filter(info =>
        info && typeof info.name === 'string' && Number.isFinite(info.bytes)) : [];
      buffers.set(mode, {...empty(mode), started:true, title:content.title, text:content.text, stance:String(content.stance ?? 0),
        savedMedia, sourceUrl:typeof content.metadata.source_url === 'string' ? content.metadata.source_url : ''});
    },
    update(next) {
      controls = next;
      el('xhsComposerEntry').hidden = !next.active;
      el('xhsSelected').hidden = !next.active || !selected;
      el('xhsEntryHint').hidden = !!selected;
      el('xhsOpen').textContent = selected ? '编辑笔记' : '创作笔记';
      el('xhsSelectedTitle').textContent = selected?.title ?? '';
      el('xhsSelectedText').textContent = selected?.text ?? '';
      if (next.active) refreshButtons();
    },
  };
};
