/* content0 — single-page UI (no build step). Hash routes:
   #/create  #/campaigns  #/campaign/:id  #/library  #/brand  */
'use strict';

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const view = () => $('#view');

const state = { config: null, brands: [], brandId: null, pollTimer: null, refining: new Set(), editing: new Set(), openRefine: new Set(), openVersions: new Set(), openGraphic: new Set(), graphicBusy: new Set() };

// ---------------------------------------------------------------- helpers
async function api(path, opts = {}) {
  const init = { ...opts };
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers = { 'Content-Type': 'application/json' };
    delete init.json;
  }
  let r;
  try { r = await fetch(path, init); } catch { throw new Error('Cannot reach the content0 server — is it running?'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    let msg = `Request failed (HTTP ${r.status})`;
    if (typeof data.detail === 'string') msg = data.detail;
    else if (Array.isArray(data.detail)) msg = data.detail.map(d => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join('; ');
    throw new Error(msg);
  }
  return data;
}

function toast(msg, isErr = false) {
  const t = document.createElement('div');
  t.className = 'toast' + (isErr ? ' err' : '');
  t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), isErr ? 6000 : 2600);
}

async function withBusy(btn, label, fn) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span>${esc(label)}`;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { if (btn.isConnected) { btn.disabled = false; btn.innerHTML = old; } }
}

const platformLabel = k => (state.config?.platforms.find(p => p.key === k)?.label) || k;
const fmtNum = n => Number(n || 0).toLocaleString();
const ago = ts => {
  if (!ts) return '';
  const d = new Date(ts.replace(' ', 'T') + 'Z');
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return d.toLocaleDateString();
};
const brand = () => state.brands.find(b => b.id === state.brandId);
const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } } };

// ---------------------------------------------------------------- boot
async function boot() {
  try {
    state.config = await api('/api/config');
  } catch (e) {
    view().innerHTML = `<div class="callout err">${esc(e.message)}</div>`;
    return;
  }
  renderLlmBadge();
  await loadBrands();
  refreshUsage();
  window.addEventListener('hashchange', route);
  $('#brandSelect').addEventListener('change', e => { setBrand(+e.target.value); route(); });
  $('#newBrandBtn').addEventListener('click', () => { location.hash = '#/brand/new'; });
  route();
}

function renderLlmBadge() {
  const b = $('#llmBadge');
  if (state.config.llm_configured) { b.textContent = `LLM · ${state.config.model}`; b.className = 'badge'; }
  else { b.textContent = 'LLM not configured'; b.className = 'badge bad'; b.title = 'Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY, CONTENT0_LLM_MODEL in .env'; }
}

async function refreshUsage() {
  try {
    const s = await api('/api/stats');
    $('#usageBadge').textContent = `${fmtNum(s.total_tokens)} tokens · ${s.runs} run${s.runs === 1 ? '' : 's'}`;
  } catch { /* non-critical */ }
}

async function loadBrands() {
  state.brands = await api('/api/brands');
  const saved = +store.get('brandId');
  if (!state.brands.find(b => b.id === state.brandId)) {
    state.brandId = (state.brands.find(b => b.id === saved) || state.brands[0] || {}).id || null;
  }
  $('#brandSelect').innerHTML = state.brands.length
    ? state.brands.map(b => `<option value="${b.id}" ${b.id === state.brandId ? 'selected' : ''}>${esc(b.name)}</option>`).join('')
    : '<option>No brand yet</option>';
}

function setBrand(id) { state.brandId = id; store.set('brandId', id); }

function route() {
  clearInterval(state.pollTimer);
  const [, page, arg] = (location.hash || '#/create').split('/');
  $$('#sidenav a').forEach(a => a.classList.toggle('active', a.dataset.nav === (page === 'campaign' ? 'campaigns' : page)));
  if (!state.brands.length && !(page === 'brand' && arg === 'new')) return renderWelcome();
  const pages = { create: renderCreate, campaigns: renderCampaigns, campaign: () => renderCampaign(+arg), library: renderLibrary, brand: () => renderBrand(arg === 'new') };
  (pages[page] || renderCreate)();
  window.scrollTo(0, 0);
}

// ---------------------------------------------------------------- welcome / first brand
function renderWelcome() {
  view().innerHTML = `
  <div class="welcome card">
    <h1>Set up your content agent</h1>
    <p class="sub">The agent writes social posts in your brand's voice, grounded in your own docs. Start by naming your brand —
      you'll add your voice guide and knowledge next.</p>
    <form id="welcomeForm" class="row">
      <input type="text" id="wName" placeholder="Company or brand name, e.g. Acme Analytics" required style="flex:1">
      <button class="big">Create brand</button>
    </form>
  </div>`;
  $('#welcomeForm').addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('#welcomeForm button');
    await withBusy(btn, 'Creating…', async () => {
      const b = await api('/api/brands', { method: 'POST', json: { name: $('#wName').value } });
      await loadBrands(); setBrand(b.id); await loadBrands();
      location.hash = '#/brand';
    });
  });
}

// ---------------------------------------------------------------- create
function readinessChecklist(b, docCount) {
  const items = [
    [!!(b.voice || '').trim(), 'Brand voice & style guide'],
    [docCount > 0, 'Knowledge base (product docs, facts, case studies)'],
    [!!(b.audience || '').trim(), 'Target audience'],
    [!!(b.examples || '').trim(), 'Example posts you like'],
  ];
  return { done: items.filter(i => i[0]).length, items };
}

async function renderCreate() {
  const b = brand();
  const draft = JSON.parse(store.get('createDraft') || '{}');
  const platforms = draft.platforms || ['linkedin', 'x'];
  const ready = readinessChecklist(b, b.doc_count);
  view().innerHTML = `
  <div class="page-head">
    <div><h1>Create content</h1><p class="sub">Describe what you want to post about — the agent plans angles, drafts, self-reviews and fact-checks against <b>${esc(b.name)}</b>'s knowledge.</p></div>
    <button class="soft" id="ideasBtn">✨ Suggest ideas</button>
  </div>
  ${ready.done < 2 ? `<div class="callout info"><div class="grow"><b>Get better posts:</b> the agent only knows what you tell it.
     ${ready.items.filter(i => !i[0]).map(i => esc(i[1])).join(' · ')} ${ready.items.filter(i => !i[0]).length > 1 ? 'are' : 'is'} missing.</div>
     <a href="#/brand" class="btn soft" style="padding:5px 10px;font-size:13px">Set up brand →</a></div>` : ''}
  ${!state.config.llm_configured ? `<div class="callout err">The LLM gateway isn't configured yet. Add CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL to .env — no restart needed.</div>` : ''}
  <div id="ideasBox"></div>
  <form class="card" id="createForm">
    <div class="grid-form">
      <div class="full">
        <label class="f" for="cBrief">Brief <span class="muted">— what's the news, idea or message?</span></label>
        <textarea id="cBrief" rows="4" required minlength="10" placeholder="e.g. We just launched a Slack integration: alerts land in the channel where ops teams already work. Aimed at ops leads drowning in dashboards.">${esc(draft.brief || '')}</textarea>
      </div>
      <div>
        <label class="f" for="cGoal">Goal</label>
        <select id="cGoal"><option value="">Choose a goal (optional)</option>${state.config.goals.map(g => `<option ${draft.goal === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select>
      </div>
      <div>
        <label class="f" for="cAudience">Audience <span class="muted">(optional)</span></label>
        <input type="text" id="cAudience" value="${esc(draft.audience || '')}" placeholder="${esc(b.audience ? 'Default: ' + b.audience.slice(0, 60) : 'e.g. Heads of operations at mid-size SaaS')}">
      </div>
      <div class="full">
        <label class="f">Platforms</label>
        <div class="chips" id="cPlatforms">
          ${state.config.platforms.map(p => `<label class="chip ${platforms.includes(p.key) ? 'on' : ''}"><input type="checkbox" value="${p.key}" ${platforms.includes(p.key) ? 'checked' : ''}>${esc(p.label)}</label>`).join('')}
        </div>
      </div>
      <div>
        <label class="f" for="cVariants">Variants per platform</label>
        <select id="cVariants">${[1, 2, 3, 4].map(n => `<option ${(draft.variants || 2) === n ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <div class="hint">Each variant takes a different angle.</div>
      </div>
      <div>
        <label class="f" for="cName">Campaign name <span class="muted">(optional)</span></label>
        <input type="text" id="cName" value="${esc(draft.name || '')}" placeholder="Auto-named from the brief">
      </div>
      <div class="full">
        <label class="chip ${draft.with_graphics === false ? '' : 'on'}" id="cGfxChip" style="border-radius:10px"><input type="checkbox" id="cGfx" ${draft.with_graphics === false ? '' : 'checked'}>🖼 Create a branded graphic for each post <span class="muted small">— rendered in ${esc(b.name)}'s colors, logo and font</span></label>
      </div>
      <div class="full">
        <label class="f" for="cUrls">Source URLs <span class="muted">— articles, announcements or competitor posts to draw on or react to (one per line, max 5)</span></label>
        <textarea id="cUrls" rows="2" placeholder="https://…">${esc(draft.urls || '')}</textarea>
      </div>
    </div>
    <div class="row" style="margin-top:18px">
      <span class="muted" id="cCount"></span><span class="spacer"></span>
      <button class="big" id="cGo">Generate posts</button>
    </div>
  </form>`;

  const form = $('#createForm');
  const selected = () => $$('#cPlatforms input:checked').map(i => i.value);
  const updateCount = () => {
    const n = selected().length * +$('#cVariants').value;
    $('#cCount').textContent = n ? `${n} post${n === 1 ? '' : 's'}${$('#cGfx').checked ? ' + graphics' : ''} · usually 30–90 seconds` : 'Pick at least one platform';
  };
  const saveDraft = () => store.set('createDraft', JSON.stringify({
    brief: $('#cBrief').value, goal: $('#cGoal').value, audience: $('#cAudience').value, platforms: selected(),
    variants: +$('#cVariants').value, name: $('#cName').value, urls: $('#cUrls').value, with_graphics: $('#cGfx').checked }));
  $$('#cPlatforms .chip').forEach(ch => ch.addEventListener('click', e => {
    e.preventDefault();
    const inp = $('input', ch); inp.checked = !inp.checked; ch.classList.toggle('on', inp.checked);
    updateCount(); saveDraft();
  }));
  $('#cGfxChip').addEventListener('click', e => {
    e.preventDefault();
    const inp = $('#cGfx'); inp.checked = !inp.checked; $('#cGfxChip').classList.toggle('on', inp.checked); saveDraft();
  });
  form.addEventListener('input', () => { updateCount(); saveDraft(); });
  updateCount();
  $('#ideasBtn').addEventListener('click', e => loadIdeas(e.currentTarget));

  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!selected().length) return toast('Pick at least one platform', true);
    const btn = $('#cGo');
    await withBusy(btn, 'Starting agent…', async () => {
      const res = await api('/api/campaigns', { method: 'POST', json: {
        brand_id: state.brandId, brief: $('#cBrief').value.trim(), goal: $('#cGoal').value,
        audience: $('#cAudience').value.trim() || b.audience || '', platforms: selected(), variants: +$('#cVariants').value,
        name: $('#cName').value.trim(), urls: $('#cUrls').value.split('\n').map(s => s.trim()).filter(Boolean),
        with_graphics: $('#cGfx').checked } });
      store.set('createDraft', '{}');
      location.hash = `#/campaign/${res.campaign.id}`;
    });
  });
}

async function loadIdeas(btn) {
  await withBusy(btn, 'Thinking of ideas…', async () => {
    const box = $('#ideasBox');
    box.innerHTML = `<div class="card"><div class="busy-overlay"><span class="spinner"></span>Reading your knowledge base and past posts…</div></div>`;
    try {
      const { ideas } = await api(`/api/brands/${state.brandId}/ideas`, { method: 'POST' });
      box.innerHTML = `<div class="card"><div class="row"><h2 style="margin:0">Campaign ideas</h2><span class="spacer"></span><button class="ghost xs" id="closeIdeas">Close</button></div>
        <div class="ideas">${ideas.map((i, n) => `<div class="idea"><b>${esc(i.name)}</b><span class="pill" style="align-self:flex-start">${esc(i.goal)}</span>
        <div>${esc(i.brief)}</div><div class="why">${esc(i.why)}</div><button class="soft sm" data-idea="${n}" style="align-self:flex-start">Use this brief</button></div>`).join('')}</div></div>`;
      $('#closeIdeas').onclick = () => { box.innerHTML = ''; };
      $$('[data-idea]', box).forEach(b => b.onclick = () => {
        const i = ideas[+b.dataset.idea];
        $('#cBrief').value = i.brief; $('#cName').value = i.name;
        const g = $$('#cGoal option').find(o => o.value === i.goal); if (g) $('#cGoal').value = i.goal;
        $('#createForm').dispatchEvent(new Event('input'));
        box.innerHTML = ''; $('#cBrief').focus(); toast('Brief filled in — tweak it and hit Generate');
      });
    } catch (e) { box.innerHTML = ''; throw e; }
  });
}

// ---------------------------------------------------------------- campaigns list
async function renderCampaigns() {
  view().innerHTML = `<div class="page-head"><div><h1>Campaigns</h1><p class="sub">Every brief you've run for ${esc(brand().name)}, with its drafts.</p></div>
    <a class="btn" href="#/create">+ New campaign</a></div><div id="cList"><div class="busy-overlay"><span class="spinner"></span>Loading…</div></div>`;
  const list = await api(`/api/brands/${state.brandId}/campaigns`);
  $('#cList').innerHTML = list.length ? list.map(c => `
    <div class="list-item" data-id="${c.id}">
      <div style="min-width:0"><div class="title">${esc(c.name)}</div>
        <div class="muted small">${c.platforms.map(p => esc(platformLabel(p))).join(' · ')}${c.goal ? ' · ' + esc(c.goal) : ''} · ${ago(c.created_at)}</div></div>
      <div class="nums"><b>${c.post_count}</b> posts<br>${c.approved_count} approved</div>
    </div>`).join('')
    : `<div class="empty card"><span class="big-ico">✦</span>No campaigns yet.<br><br><a class="btn" href="#/create">Create your first</a></div>`;
  $$('#cList .list-item').forEach(el => el.onclick = () => { location.hash = `#/campaign/${el.dataset.id}`; });
}

// ---------------------------------------------------------------- campaign detail + live run
async function renderCampaign(id) {
  view().innerHTML = `<div class="busy-overlay"><span class="spinner"></span>Loading campaign…</div>`;
  let data;
  try { data = await api(`/api/campaigns/${id}`); } catch (e) { view().innerHTML = `<div class="callout err">${esc(e.message)}</div>`; return; }
  const c = data.campaign;
  if (c.brand_id !== state.brandId) { setBrand(c.brand_id); await loadBrands(); }
  view().innerHTML = `
  <div class="page-head">
    <div style="min-width:0"><a href="#/campaigns" class="small">← Campaigns</a><h1>${esc(c.name)}</h1>
      <p class="sub">${c.platforms.map(p => esc(platformLabel(p))).join(' · ')} · ${c.variants} variant${c.variants > 1 ? 's' : ''} each${c.goal ? ' · ' + esc(c.goal) : ''} · ${ago(c.created_at)}</p></div>
    <div class="row"><button class="ghost" id="rerunBtn" title="Run the agent again on the same brief — adds new drafts">↻ Generate more</button>
      <button class="danger" id="delCampaign">Delete</button></div>
  </div>
  <div class="card"><h3>Brief</h3><div style="white-space:pre-wrap">${esc(c.brief)}</div>
    ${c.audience ? `<div class="small muted" style="margin-top:8px">Audience: ${esc(c.audience)}</div>` : ''}
    ${c.urls.length ? `<div class="small muted" style="margin-top:4px">Sources: ${c.urls.map(u => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>`).join(', ')}</div>` : ''}</div>
  <div id="runBox"></div>
  <div id="postsBox"></div>`;

  $('#delCampaign').onclick = async () => {
    if (!(await confirmInline($('#delCampaign'), 'Click again to delete'))) return;
    await api(`/api/campaigns/${id}`, { method: 'DELETE' }); toast('Campaign deleted'); location.hash = '#/campaigns';
  };
  $('#rerunBtn').onclick = e => withBusy(e.currentTarget, 'Starting…', async () => {
    const { run_id } = await api(`/api/campaigns/${id}/runs`, { method: 'POST' });
    pollRun(id, run_id);
  });

  $('#runBox').addEventListener('click', e => {
    const b = e.target.closest('[data-retry-run]');
    if (b) $('#rerunBtn').click();
  });
  renderPosts(data.posts);
  if (data.run) {
    renderRun(data.run);
    if (data.run.status === 'running') pollRun(id, data.run.id);
  }
}

// a two-click confirm that never opens a blocking browser dialog
function confirmInline(btn, label) {
  return new Promise(resolve => {
    if (btn.dataset.armed) { resolve(true); return; }
    const old = btn.textContent;
    btn.dataset.armed = '1'; btn.textContent = label;
    setTimeout(() => { if (btn.isConnected) { delete btn.dataset.armed; btn.textContent = old; } resolve(false); }, 3500);
  });
}

function pollRun(campaignId, runId) {
  clearInterval(state.pollTimer);
  const started = Date.now();
  const tick = async () => {
    let run;
    try { run = await api(`/api/runs/${runId}`); } catch { return; }
    if (!$('#runBox')) { clearInterval(state.pollTimer); return; }
    renderRun(run, started);
    if (run.status !== 'running') {
      clearInterval(state.pollTimer);
      refreshUsage();
      const data = await api(`/api/campaigns/${campaignId}`);
      renderPosts(data.posts);
      if (run.status === 'done') toast('Drafts ready ✓'); else toast(run.error || 'The run failed', true);
    }
  };
  tick();
  state.pollTimer = setInterval(tick, 800);
}

function renderRun(run, startedLocal) {
  const box = $('#runBox');
  if (!box) return;
  const steps = run.steps || [];
  const doneN = steps.filter(s => s.status === 'done').length;
  const running = run.status === 'running';
  const elapsed = running && startedLocal ? Math.floor((Date.now() - startedLocal) / 1000) : null;
  const plan = run.plan || {};
  const u = run.usage || {};
  const collapsed = !running && run.status === 'done';
  box.innerHTML = `
  <div class="card">
    <div class="row"><h2 style="margin:0">${running ? 'Agent is working…' : run.status === 'done' ? 'Agent run complete' : 'Agent run failed'}</h2>
      <span class="spacer"></span>
      <span class="muted small">${running ? `${elapsed ?? ''}${elapsed !== null ? 's elapsed · ' : ''}` : ''}${fmtNum(u.total_tokens)} tokens · ${u.llm_calls || 0} LLM calls</span></div>
    <div class="progress"><div style="width:${Math.round((doneN / (steps.length || 1)) * 100)}%"></div></div>
    ${run.status === 'error' ? `<div class="callout err" style="margin-top:12px"><div class="grow">${esc(run.error)}</div><button class="sm" data-retry-run>Try again</button></div>` : ''}
    <div class="run" style="margin-top:8px">
      <ol class="steps">${steps.map((s, i) => `
        <li class="${s.status}">
          <span class="dot">${s.status === 'done' ? '✓' : s.status === 'running' ? '<span class="spinner"></span>' : s.status === 'error' ? '!' : s.status === 'skipped' ? '–' : i + 1}</span>
          <div><div class="lbl">${esc(s.label)}</div><div class="det">${esc(s.detail || (s.status === 'pending' || s.status === 'running' ? s.hint : ''))}</div></div>
          <span class="secs">${s.seconds != null ? s.seconds + 's' : ''}</span>
        </li>`).join('')}</ol>
      <div>${plan.key_message ? `
        <h3>The agent's plan</h3>
        <dl class="kv">
          <dt>Key message</dt><dd>${esc(plan.key_message)}</dd>
          ${plan.audience_insight ? `<dt>Audience insight</dt><dd>${esc(plan.audience_insight)}</dd>` : ''}
          <dt>Angles</dt><dd>${(plan.slots || []).map(s => `<span class="pill ${esc(s.platform)}" style="margin:0 4px 4px 0;display:inline-block">${esc(platformLabel(s.platform))}: ${esc(s.angle)}</span>`).join('')}</dd>
          ${plan.assumptions?.length ? `<dt>Assumed</dt><dd>${listMore(plan.assumptions, 'assumption')}</dd>` : ''}
          ${plan.gaps?.length ? `<dt>Missing facts</dt><dd>${listMore(plan.gaps, 'missing fact')}<a href="#/brand" class="small">Add these to the knowledge base →</a></dd>` : ''}
        </dl>
        ${plan.source_warnings?.length ? plan.source_warnings.map(w => `<div class="flag" style="margin-top:8px">Source skipped: ${esc(w)}</div>`).join('') : ''}
        ${(plan.knowledge_used?.length || plan.sources_used?.length) ? `<details ${collapsed ? '' : ''}><summary>What the agent read (${(plan.knowledge_used || []).length} snippets, ${(plan.sources_used || []).length} sources)</summary>
          ${(plan.sources_used || []).map(s => `<div class="snippet"><b>Source:</b> <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a></div>`).join('')}
          ${(plan.knowledge_used || []).map(k => `<div class="snippet"><b>${esc(k.title)}</b>\n${esc(k.text)}…</div>`).join('')}</details>` : ''}
      ` : `<div class="muted small" style="padding-top:10px">${running ? 'The plan will appear here once the agent has decided on angles.' : ''}</div>`}</div>
    </div>
  </div>`;
}

// show the first two items, the rest behind a toggle
function listMore(items, noun) {
  const li = a => `<li>${esc(a)}</li>`;
  if (items.length <= 2) return `<ul class="tight">${items.map(li).join('')}</ul>`;
  return `<ul class="tight">${items.slice(0, 2).map(li).join('')}</ul>
    <details class="more"><summary>${items.length - 2} more ${noun}${items.length - 2 === 1 ? '' : 's'}</summary><ul class="tight">${items.slice(2).map(li).join('')}</ul></details>`;
}

function renderPosts(posts) {
  const box = $('#postsBox');
  if (!box) return;
  if (!posts.length) { box.innerHTML = ''; return; }
  const approved = posts.filter(p => p.status === 'approved' || p.status === 'published').length;
  box.innerHTML = `<div class="row" style="margin:6px 0 12px"><h2 style="margin:0">Drafts</h2><span class="muted small">${posts.length} posts · ${approved} approved</span>
    <span class="spacer"></span><span class="muted small">Approved posts teach the agent your taste.</span></div>
    <div class="posts">${posts.map(postCard).join('')}</div>`;
  bindPosts(box, posts);
}

// ---------------------------------------------------------------- post card (shared by campaign + library)
function scoreClass(s) { return s >= 8 ? 'hi' : s >= 6 ? 'mid' : 'lo'; }

function postBody(p) {
  if (p.platform === 'x_thread') {
    const tweets = p.text.split(/\n\s*---\s*\n|^---$/m).map(t => t.trim()).filter(Boolean);
    return tweets.map((t, i) => `<div class="tweet"><div class="n"><span>${i + 1}/${tweets.length}</span><span class="${t.length > 280 ? 'over' : ''}">${t.length}/280</span></div>${esc(t)}</div>`).join('');
  }
  return `<div class="post-text">${esc(p.text)}</div>`;
}

const edited = p => (p.versions || []).some(v => (v.note || '').startsWith('first draft'));
const gfxUrl = (g, dl) => `/api/graphics/${g.id}.png?v=${g.version}${dl ? '&download=1' : ''}`;

function graphicBlock(p) {
  const g = p.graphic;
  const busy = state.graphicBusy.has(p.id);
  if (!g) return busy ? `<div class="gfx-wrap"><div class="gfx-busy"><span class="spinner"></span>Designing graphic…</div></div>` : '';
  const cfg = state.config.graphics;
  const tpl = cfg.templates.find(t => t.key === g.template) || cfg.templates[0];
  const open = state.openGraphic.has(p.id);
  const field = f => {
    const v = g.fields[f];
    const lim = tpl.limits[f];
    if (f === 'points') return `<label class="f small">Points <span class="muted">(one per line, 2–4)</span></label><textarea rows="4" data-gf="points">${esc((v || []).join('\n'))}</textarea>`;
    return `<label class="f small">${esc(f[0].toUpperCase() + f.slice(1))} <span class="muted">(≤${lim})</span></label><input type="text" data-gf="${f}" value="${esc(v || '')}" maxlength="${lim + 40}">`;
  };
  return `<div class="gfx-wrap">
    <a href="${gfxUrl(g)}" target="_blank" rel="noopener" class="gfx-img ${busy ? 'is-busy' : ''}" title="Open full size"><img src="${gfxUrl(g)}" alt="Graphic for this post" loading="lazy"></a>
    ${busy ? `<div class="gfx-busy overlay"><span class="spinner"></span>Updating…</div>` : ''}
    <div class="gfx-bar"><span class="muted small">${esc(tpl.label)} · ${esc(g.size)} · ${esc(g.style)}</span><span class="spacer"></span>
      <button class="ghost xs" data-act="gfx-edit">${open ? 'Close editor' : 'Edit graphic'}</button>
      <a class="btn ghost xs" href="${gfxUrl(g, true)}" download>Download</a></div>
    ${open ? `<form class="gfx-editor" data-gfx-form>
      <div class="gfx-row">
        <div><label class="f small">Template</label><select data-gopt="template">${cfg.templates.map(t => `<option value="${t.key}" ${t.key === g.template ? 'selected' : ''}>${esc(t.label)}</option>`).join('')}</select></div>
        <div><label class="f small">Size</label><select data-gopt="size">${cfg.sizes.map(z => `<option value="${z.key}" ${z.key === g.size ? 'selected' : ''}>${esc(z.label)}</option>`).join('')}</select></div>
        <div><label class="f small">Style</label><select data-gopt="style">${cfg.styles.map(z => `<option value="${z}" ${z === g.style ? 'selected' : ''}>${esc(z[0].toUpperCase() + z.slice(1))}</option>`).join('')}</select></div>
      </div>
      ${tpl.fields.map(field).join('')}
      <div class="row" style="margin-top:10px">
        <button class="sm" data-act="gfx-apply">Update graphic</button>
        <button class="soft sm" type="button" data-act="gfx-rewrite" title="Let the agent write new on-image text for the chosen template">✨ New text</button>
        <span class="spacer"></span><button class="danger xs" type="button" data-act="gfx-remove">Remove</button>
      </div>
      <div class="hint">Changing the template? Click “✨ New text” so the agent fills in that template's fields.</div>
    </form>` : ''}
  </div>`;
}

function postCard(p, opts = {}) {
  const max = state.config.platforms.find(x => x.key === p.platform)?.max_chars;
  const busy = state.refining.has(p.id);
  const editing = state.editing.has(p.id);
  return `
  <article class="post st-${esc(p.status)}" data-pid="${p.id}">
    <div class="post-head">
      <span class="pill ${esc(p.platform)}">${esc(platformLabel(p.platform))}</span>
      <span class="status ${esc(p.status)}">${esc(p.status)}</span>
      ${edited(p) ? '<span class="pill" title="The editor rewrote the first draft">Editor revised</span>' : ''}
      <span class="spacer"></span>
      ${p.score ? `<span class="score ${scoreClass(p.score)}" title="Editor's brand-voice & quality score for this version">${p.score}/10</span>` : ''}
    </div>
    ${p.angle ? `<div class="angle" style="padding:6px 14px 0">${esc(p.angle)}</div>` : ''}
    ${opts.showCampaign && p.campaign_name ? `<div class="small" style="padding:4px 14px 0"><a href="#/campaign/${p.campaign_id}">${esc(p.campaign_name)}</a></div>` : ''}
    ${graphicBlock(p)}
    <div class="post-body">${editing
      ? `<div class="post-edit"><textarea data-edit-text>${esc(p.text)}</textarea><div class="row" style="margin-top:8px"><span class="muted small" data-edit-count>${p.text.length} chars</span><span class="spacer"></span><button class="ghost sm" data-act="cancel-edit">Cancel</button><button class="sm" data-act="save-edit">Save</button></div></div>`
      : postBody(p)}</div>
    ${p.platform !== 'x_thread' && !editing ? `<div class="meta-line"><span>${p.text.length}${max ? ' / ' + max : ''} chars</span><span>${p.versions.length ? `<a href="#" data-act="versions">${p.versions.length} earlier version${p.versions.length > 1 ? 's' : ''}</a>` : ''}</span></div>` : (p.versions.length && !editing ? `<div class="meta-line"><span></span><a href="#" data-act="versions">${p.versions.length} earlier version${p.versions.length > 1 ? 's' : ''}</a></div>` : '')}
    ${p.flags.length ? `<div class="flags">${p.flags.map(f => `<div class="flag">⚠ ${esc(f)}</div>`).join('')}</div>` : ''}
    ${p.review ? `<div class="editor-note"><b>${edited(p) ? 'Editor (fixed in this version):' : 'Editor:'}</b> ${esc(p.review)}</div>` : ''}
    ${p.why ? `<div class="editor-note"><b>Why it works:</b> ${esc(p.why)}</div>` : ''}
    ${state.openVersions.has(p.id) ? `<div class="versions">${p.versions.map((v, i) => `<div class="v"><div class="row small muted"><span>${esc(v.note || 'earlier version')}</span><span class="spacer"></span><button class="ghost xs" data-restore="${i}">Restore</button></div>${esc(v.text)}</div>`).reverse().join('')}</div>` : ''}
    <div class="post-actions">
      <button class="soft sm" data-act="copy">Copy</button>
      <button class="ghost sm" data-act="edit" ${editing ? 'disabled' : ''}>Edit</button>
      <button class="ghost sm" data-act="refine-toggle">✨ Refine</button>
      ${p.graphic ? '' : `<button class="ghost sm" data-act="gfx-new" ${state.graphicBusy.has(p.id) ? 'disabled' : ''}>🖼 Add graphic</button>`}
      <span class="spacer"></span>
      ${p.status !== 'approved' && p.status !== 'published' ? `<button class="ok sm" data-status="approved">✓ Approve</button>` : ''}
      ${p.status === 'approved' ? `<button class="ghost sm" data-status="published" title="Mark as posted on the platform">Mark published</button>` : ''}
      ${p.status !== 'draft' ? `<button class="ghost xs" data-status="draft" title="Back to draft">↺</button>` : `<button class="ghost xs" data-status="rejected" title="Reject">✕</button>`}
    </div>
    ${busy ? `<div class="busy-overlay"><span class="spinner"></span>Rewriting…</div>` : ''}
    ${state.openRefine.has(p.id) && !busy ? `<div class="refine">
      <div class="chips">${state.config.quick_refines.map(q => `<button class="soft" data-quick="${q.key}">${esc(q.label)}</button>`).join('')}</div>
      <form data-refine-form><input type="text" placeholder="Or tell it what to change… e.g. mention the free trial" maxlength="600"><button class="sm">Rewrite</button></form>
    </div>` : ''}
  </article>`;
}

function bindPosts(container, posts) {
  const byId = id => posts.find(p => p.id === id);
  const replace = updated => {
    const i = posts.findIndex(p => p.id === updated.id);
    if (i >= 0) posts[i] = updated;
    redraw(updated.id);
  };
  const redraw = id => {
    const el = $(`[data-pid="${id}"]`, container);
    if (!el) return;
    const tmp = document.createElement('div');
    tmp.innerHTML = postCard(byId(id), { showCampaign: container.dataset.showCampaign === '1' });
    el.replaceWith(tmp.firstElementChild);
  };
  const refine = async (p, instruction) => {
    state.refining.add(p.id); redraw(p.id);
    try {
      const res = await api(`/api/posts/${p.id}/refine`, { method: 'POST', json: { instruction } });
      toast('Rewritten — the previous text is saved under "earlier versions"');
      refreshUsage();
      state.refining.delete(p.id); replace(res.post);
    } catch (e) { state.refining.delete(p.id); redraw(p.id); toast(e.message, true); }
  };

  const graphicCall = async (p, body, msg) => {
    state.graphicBusy.add(p.id); redraw(p.id);
    try {
      const res = await api(`/api/posts/${p.id}/graphic`, { method: 'POST', json: body });
      state.graphicBusy.delete(p.id); replace(res.post); toast(msg); if (res.usage?.llm_calls) refreshUsage();
    } catch (err) { state.graphicBusy.delete(p.id); redraw(p.id); toast(err.message, true); }
  };
  const readGfxForm = form => {
    const opts = Object.fromEntries($$('[data-gopt]', form).map(el => [el.dataset.gopt, el.value]));
    const fields = Object.fromEntries($$('[data-gf]', form).map(el => [el.dataset.gf, el.dataset.gf === 'points' ? el.value.split('\n').map(x => x.trim()).filter(Boolean) : el.value]));
    return { ...opts, fields };
  };

  container.onclick = async e => {
    const card = e.target.closest('[data-pid]');
    if (!card) return;
    const p = byId(+card.dataset.pid);
    const t = e.target.closest('button, a');
    if (!t || !p) return;
    if (t.dataset.act?.startsWith('gfx-')) {
      if (t.dataset.act !== 'gfx-apply') e.preventDefault();
      const form = t.closest('[data-gfx-form]');
      switch (t.dataset.act) {
        case 'gfx-new': return graphicCall(p, {}, 'Graphic created ✓');
        case 'gfx-edit': state.openGraphic.has(p.id) ? state.openGraphic.delete(p.id) : state.openGraphic.add(p.id); return redraw(p.id);
        case 'gfx-rewrite': { const f = readGfxForm(form); return graphicCall(p, { template: f.template, size: f.size, style: f.style }, 'New graphic text ✓'); }
        case 'gfx-remove':
          if (!(await confirmInline(t, 'Sure?'))) return;
          try { replace(await api(`/api/posts/${p.id}/graphic`, { method: 'DELETE' })); state.openGraphic.delete(p.id); toast('Graphic removed'); } catch (err) { toast(err.message, true); }
          return;
      }
      return;
    }
    if (t.dataset.status) {
      e.preventDefault();
      try { replace(await api(`/api/posts/${p.id}`, { method: 'PATCH', json: { status: t.dataset.status } }));
        toast({ approved: 'Approved ✓ — the agent will learn from this one', published: 'Marked as published', draft: 'Moved back to draft', rejected: 'Rejected' }[t.dataset.status]);
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (t.dataset.quick) { e.preventDefault(); return refine(p, t.dataset.quick); }
    if (t.dataset.restore !== undefined) {
      e.preventDefault();
      try { replace(await api(`/api/posts/${p.id}/restore/${t.dataset.restore}`, { method: 'POST' })); toast('Version restored'); } catch (err) { toast(err.message, true); }
      return;
    }
    switch (t.dataset.act) {
      case 'copy':
        try { await navigator.clipboard.writeText(p.text); t.textContent = 'Copied ✓'; setTimeout(() => { t.textContent = 'Copy'; }, 1500); }
        catch { toast('Clipboard blocked — select the text and copy manually', true); }
        break;
      case 'edit': state.editing.add(p.id); redraw(p.id); $(`[data-pid="${p.id}"] textarea`, container)?.focus(); break;
      case 'cancel-edit': state.editing.delete(p.id); redraw(p.id); break;
      case 'save-edit': {
        const text = $(`[data-pid="${p.id}"] [data-edit-text]`, container).value;
        try { const u = await api(`/api/posts/${p.id}`, { method: 'PATCH', json: { text } }); state.editing.delete(p.id); replace(u); toast('Saved'); }
        catch (err) { toast(err.message, true); }
        break;
      }
      case 'refine-toggle':
        state.openRefine.has(p.id) ? state.openRefine.delete(p.id) : state.openRefine.add(p.id);
        redraw(p.id); $(`[data-pid="${p.id}"] [data-refine-form] input`, container)?.focus(); break;
      case 'versions':
        e.preventDefault();
        state.openVersions.has(p.id) ? state.openVersions.delete(p.id) : state.openVersions.add(p.id);
        redraw(p.id); break;
    }
  };
  container.onsubmit = e => {
    const gform = e.target.closest('[data-gfx-form]');
    if (gform) {
      e.preventDefault();
      const p = byId(+gform.closest('[data-pid]').dataset.pid);
      const f = readGfxForm(gform);
      if (f.template !== p.graphic.template) {  // fields don't carry over between templates
        return graphicCall(p, { template: f.template, size: f.size, style: f.style }, 'Graphic redesigned ✓');
      }
      return graphicCall(p, f, 'Graphic updated ✓');
    }
    const form = e.target.closest('[data-refine-form]');
    if (!form) return;
    e.preventDefault();
    const p = byId(+form.closest('[data-pid]').dataset.pid);
    const v = $('input', form).value.trim();
    if (v.length < 2) return toast('Say what to change', true);
    refine(p, v);
  };
  container.oninput = e => {
    if (e.target.matches('[data-edit-text]')) {
      const cnt = $('[data-edit-count]', e.target.closest('[data-pid]'));
      if (cnt) cnt.textContent = `${e.target.value.length} chars`;
    }
  };
}

// ---------------------------------------------------------------- library
async function renderLibrary() {
  const f = JSON.parse(store.get('libFilters') || '{}');
  view().innerHTML = `
  <div class="page-head"><div><h1>Content library</h1><p class="sub">All of ${esc(brand().name)}'s posts. Approve the good ones — they become examples the agent learns from.</p></div></div>
  <div class="filters">
    <select id="fStatus"><option value="">All statuses</option>${['draft', 'approved', 'published', 'rejected'].map(s => `<option value="${s}" ${f.status === s ? 'selected' : ''}>${s[0].toUpperCase() + s.slice(1)}</option>`).join('')}</select>
    <select id="fPlatform"><option value="">All platforms</option>${state.config.platforms.map(p => `<option value="${p.key}" ${f.platform === p.key ? 'selected' : ''}>${esc(p.label)}</option>`).join('')}</select>
    <input type="search" id="fQ" placeholder="Search text…" value="${esc(f.q || '')}">
  </div>
  <div id="libBox" data-show-campaign="1"></div>`;
  const load = async () => {
    const q = { status: $('#fStatus').value, platform: $('#fPlatform').value, q: $('#fQ').value.trim() };
    store.set('libFilters', JSON.stringify(q));
    const posts = await api(`/api/brands/${state.brandId}/posts?` + new URLSearchParams(q));
    const box = $('#libBox');
    if (!box) return;
    box.innerHTML = posts.length ? `<div class="muted small" style="margin-bottom:10px">${posts.length} post${posts.length === 1 ? '' : 's'}</div><div class="posts">${posts.map(p => postCard(p, { showCampaign: true })).join('')}</div>`
      : `<div class="empty card"><span class="big-ico">☰</span>${q.status || q.platform || q.q ? 'No posts match these filters.' : 'No posts yet — create a campaign to get drafts.'}</div>`;
    bindPosts(box, posts);
  };
  let deb;
  $('#fStatus').onchange = load; $('#fPlatform').onchange = load;
  $('#fQ').oninput = () => { clearTimeout(deb); deb = setTimeout(load, 250); };
  load();
}

// ---------------------------------------------------------------- brand & knowledge
async function renderBrand(isNew) {
  const b = isNew ? { name: '', voice: '', audience: '', dos: '', donts: '', examples: '' } : await api(`/api/brands/${state.brandId}`);
  const field = (k, label, hint, rows, ph) => `<div class="${rows ? 'full' : ''}"><label class="f" for="b_${k}">${label}${hint ? ` <span class="muted">— ${hint}</span>` : ''}</label>
    ${rows ? `<textarea id="b_${k}" rows="${rows}" placeholder="${esc(ph)}">${esc(b[k])}</textarea>` : `<input type="text" id="b_${k}" value="${esc(b[k])}" placeholder="${esc(ph)}">`}</div>`;
  view().innerHTML = `
  <div class="page-head"><div><h1>${isNew ? 'New brand' : esc(b.name)}</h1><p class="sub">${isNew ? 'Each brand has its own voice, knowledge base and content library — e.g. the company page and a founder\'s personal profile.' : 'Everything the agent knows about this brand. The more specific, the better the drafts.'}</p></div>
    ${!isNew && state.brands.length > 1 ? `<button class="danger" id="delBrand">Delete brand</button>` : ''}</div>
  <form class="card" id="brandForm">
    <h2>Voice &amp; style</h2>
    <div class="grid-form">
      ${field('name', 'Brand name', '', 0, 'Acme Analytics')}
      ${field('audience', 'Target audience', 'who you usually write for', 0, 'Ops leads and CTOs at 50–500 person SaaS companies')}
      ${field('voice', 'Voice & style guide', 'paste your guide or describe how you sound', 6, 'Confident, plain-spoken and a little witty. Short sentences. We say "we", never "our solution". Explain, don\'t hype.')}
      ${field('dos', 'Always do', '', 3, 'Lead with the customer\'s problem\nUse concrete numbers when we have them')}
      ${field('donts', 'Never do', '', 3, 'No "game-changer", "revolutionize", "synergy"\nMax one emoji\nNever mention competitors by name')}
      ${field('examples', 'Example posts in your voice', 'paste 2–5 past posts you love', 6, 'Paste real posts here, separated by blank lines…')}
    </div>
    <div class="row" style="margin-top:16px"><span class="spacer"></span>${isNew ? '<a href="#/create" class="btn ghost">Cancel</a>' : ''}<button id="saveBrand">${isNew ? 'Create brand' : 'Save voice'}</button></div>
  </form>
  ${isNew ? '' : visualIdentityCard(b)}
  ${isNew ? '' : `
  <div class="card">
    <div class="row"><h2 style="margin:0">Knowledge base</h2><span class="muted small" id="kbCount"></span></div>
    <p class="muted small" style="margin:4px 0 14px">Product docs, feature lists, case studies, press releases, FAQs. The agent searches this for every post and only states facts it finds here — so posts stay accurate.</p>
    <div class="tabs" id="kbTabs"><button class="on" data-tab="paste">Paste text</button><button data-tab="upload">Upload file</button><button data-tab="url">Import web page</button></div>
    <form id="kbPaste" data-pane="paste"><div class="grid-form">
      <div class="full"><input type="text" id="kbTitle" placeholder="Title, e.g. Product overview 2026" required></div>
      <div class="full"><textarea id="kbContent" rows="6" placeholder="Paste facts, docs, a case study…" required minlength="20"></textarea></div></div>
      <div class="row" style="margin-top:10px"><span class="spacer"></span><button>Add to knowledge base</button></div></form>
    <form id="kbUpload" data-pane="upload" hidden><div class="row"><input type="file" id="kbFile" accept=".pdf,.txt,.md,.markdown,.html,.htm,.csv" required><span class="spacer"></span><button>Upload</button></div>
      <div class="hint">PDF, TXT, Markdown, HTML or CSV · up to 15 MB</div></form>
    <form id="kbUrl" data-pane="url" hidden><div class="row"><input type="url" id="kbUrlIn" placeholder="https://yourcompany.com/product" required style="flex:1"><button>Import</button></div>
      <div class="hint">Imports the readable text of the page — great for your website, docs and blog posts.</div></form>
    <div id="kbList" style="margin-top:16px"></div>
  </div>
  <div class="card">
    <h2>Test what the agent finds</h2>
    <p class="muted small" style="margin-top:-6px">Type a topic to see which knowledge snippets the agent would use for it.</p>
    <form id="kbSearch" class="row"><input type="search" id="kbQ" placeholder="e.g. pricing, Slack integration, security" style="flex:1"><button class="ghost">Search</button></form>
    <div id="kbResults"></div>
  </div>`}`;

  $('#brandForm').addEventListener('submit', async e => {
    e.preventDefault();
    const payload = Object.fromEntries(['name', 'voice', 'audience', 'dos', 'donts', 'examples'].map(k => [k, $(`#b_${k}`).value]));
    await withBusy($('#saveBrand'), 'Saving…', async () => {
      if (isNew) {
        const nb = await api('/api/brands', { method: 'POST', json: payload });
        setBrand(nb.id); await loadBrands(); toast('Brand created — now add some knowledge'); location.hash = '#/brand';
      } else {
        await api(`/api/brands/${state.brandId}`, { method: 'PUT', json: payload }); await loadBrands(); toast('Brand voice saved ✓');
        $('h1').textContent = payload.name;
      }
    });
  });
  if (isNew) return;
  bindVisualIdentity(b);

  $('#delBrand')?.addEventListener('click', async e => {
    if (!(await confirmInline(e.currentTarget, 'Click again to delete everything'))) return;
    await api(`/api/brands/${state.brandId}`, { method: 'DELETE' }); state.brandId = null; await loadBrands(); toast('Brand deleted'); location.hash = '#/create';
  });
  $$('#kbTabs button').forEach(t => t.onclick = () => {
    $$('#kbTabs button').forEach(x => x.classList.toggle('on', x === t));
    $$('[data-pane]').forEach(p => { p.hidden = p.dataset.pane !== t.dataset.tab; });
  });
  const afterAdd = async (msg) => { toast(msg); await loadBrands(); loadDocs(); };
  $('#kbPaste').addEventListener('submit', async e => {
    e.preventDefault();
    await withBusy($('#kbPaste button'), 'Adding…', async () => {
      await api(`/api/brands/${state.brandId}/documents`, { method: 'POST', json: { title: $('#kbTitle').value, content: $('#kbContent').value } });
      $('#kbTitle').value = ''; $('#kbContent').value = ''; await afterAdd('Added to knowledge base ✓');
    });
  });
  $('#kbUpload').addEventListener('submit', async e => {
    e.preventDefault();
    const fd = new FormData(); fd.append('file', $('#kbFile').files[0]);
    await withBusy($('#kbUpload button'), 'Reading file…', async () => {
      const d = await api(`/api/brands/${state.brandId}/documents/upload`, { method: 'POST', body: fd });
      $('#kbFile').value = ''; await afterAdd(`Imported "${d.title}" (${fmtNum(d.chars)} characters) ✓`);
    });
  });
  $('#kbUrl').addEventListener('submit', async e => {
    e.preventDefault();
    await withBusy($('#kbUrl button'), 'Fetching page…', async () => {
      const d = await api(`/api/brands/${state.brandId}/documents/url`, { method: 'POST', json: { url: $('#kbUrlIn').value } });
      $('#kbUrlIn').value = ''; await afterAdd(`Imported "${d.title}" ✓`);
    });
  });
  $('#kbSearch').addEventListener('submit', async e => {
    e.preventDefault();
    const res = await api(`/api/brands/${state.brandId}/search?q=${encodeURIComponent($('#kbQ').value)}`);
    $('#kbResults').innerHTML = res.length ? res.map(r => `<div class="snippet"><b>${esc(r.title)}</b>\n${esc(r.text)}</div>`).join('')
      : `<div class="callout warn" style="margin-top:10px">Nothing found — the agent would have no facts for this topic. Add a doc that covers it.</div>`;
  });
  loadDocs();
}

// ---------------------------------------------------------------- visual identity (graphics)
const COLOR_FIELDS = [['color_primary', 'Primary', 'Main brand color — backgrounds'], ['color_accent', 'Accent', 'Highlights, buttons, numbers'],
  ['color_dark', 'Dark', 'Dark backgrounds & text'], ['color_light', 'Light', 'Light backgrounds & text']];

function visualIdentityCard(b) {
  const g = state.config.graphics;
  const fonts = [...g.fonts, ...(b.font_path ? ['Custom'] : [])];
  return `
  <form class="card" id="visualForm">
    <div class="row"><h2 style="margin:0">Visual identity</h2><span class="muted small">Used for every branded graphic</span></div>
    <div class="colors" style="margin-top:14px">${COLOR_FIELDS.map(([k, label, hint]) => `
      <div><label class="f" for="v_${k}">${label}</label>
        <div class="color-in"><input type="color" id="v_${k}" value="${esc(b[k] || g.defaults[k])}"><input type="text" data-hex-for="v_${k}" value="${esc(b[k] || g.defaults[k])}" maxlength="7"></div>
        <div class="hint">${hint}</div></div>`).join('')}
    </div>
    <div class="grid-form" style="margin-top:14px">
      <div><label class="f" for="v_font_family">Font</label>
        <select id="v_font_family">${fonts.map(f => `<option ${f === (b.font_family || g.defaults.font_family) ? 'selected' : ''}>${esc(f)}</option>`).join('')}</select>
        <div class="hint">${b.font_path ? 'Custom font uploaded. ' : ''}<a href="#" id="fontUploadLink">Upload your brand font (.ttf/.otf)</a>${b.font_path ? ' · <a href="#" id="fontRemoveLink">remove</a>' : ''}<input type="file" id="fontFile" accept=".ttf,.otf" hidden></div></div>
      <div><label class="f" for="v_graphic_style">Default style</label>
        <select id="v_graphic_style">${g.styles.map(st => `<option value="${st}" ${st === (b.graphic_style || 'bold') ? 'selected' : ''}>${esc(st[0].toUpperCase() + st.slice(1))}</option>`).join('')}</select></div>
      <div><label class="f" for="v_footer_text">Footer text <span class="muted">— website or handle</span></label>
        <input type="text" id="v_footer_text" maxlength="60" value="${esc(b.footer_text || '')}" placeholder="yourcompany.com"></div>
      <div><label class="f">Logo <span class="muted">— PNG with transparent background works best</span></label>
        <div class="logo-box">${b.logo_path ? `<img src="/api/brands/${b.id}/logo.png?t=${Date.now()}" alt="Logo"><button class="ghost xs" type="button" id="logoRemove">Remove</button>` : '<span class="muted small">No logo — the brand name is used instead.</span>'}
          <label class="btn ghost xs" style="cursor:pointer">${b.logo_path ? 'Replace' : 'Upload logo'}<input type="file" id="logoFile" accept="image/png,image/jpeg,image/webp" hidden></label></div></div>
    </div>
    <h3 style="margin-top:18px">Live preview</h3>
    <div class="preview-grid" id="previewGrid">${g.templates.map(t => `<div><img data-preview="${t.key}" alt="${esc(t.label)} preview"><div class="cap">${esc(t.label)}</div></div>`).join('')}</div>
    <div class="row" style="margin-top:14px"><span class="muted small" id="visualDirty"></span><span class="spacer"></span><button id="saveVisual">Save visual identity</button></div>
  </form>`;
}

function bindVisualIdentity(b) {
  const form = $('#visualForm');
  if (!form) return;
  const values = () => ({
    ...Object.fromEntries(COLOR_FIELDS.map(([k]) => [k, $(`#v_${k}`).value])),
    font_family: $('#v_font_family').value, graphic_style: $('#v_graphic_style').value, footer_text: $('#v_footer_text').value,
  });
  let deb;
  const refresh = () => {
    clearTimeout(deb);
    deb = setTimeout(() => {
      const v = values();
      const q = new URLSearchParams({ ...v, style: v.graphic_style, t: Date.now() });
      q.delete('graphic_style');
      $$('[data-preview]', form).forEach(img => { img.src = `/api/brands/${b.id}/preview.png?template=${img.dataset.preview}&${q}`; });
    }, 250);
  };
  // keep color pickers and hex inputs in sync
  $$('[data-hex-for]', form).forEach(txt => {
    const picker = $('#' + txt.dataset.hexFor);
    picker.addEventListener('input', () => { txt.value = picker.value.toUpperCase(); });
    txt.addEventListener('input', () => { if (/^#[0-9a-fA-F]{6}$/.test(txt.value)) picker.value = txt.value; });
  });
  form.addEventListener('input', () => { $('#visualDirty').textContent = 'Unsaved changes'; refresh(); });
  form.addEventListener('change', refresh);
  refresh();

  form.addEventListener('submit', async e => {
    e.preventDefault();
    const v = values();
    const bad = COLOR_FIELDS.find(([k]) => !/^#[0-9a-fA-F]{6}$/.test(v[k]));
    if (bad) return toast(`${bad[1]} color must look like #4F46E5`, true);
    await withBusy($('#saveVisual'), 'Saving…', async () => {
      await api(`/api/brands/${b.id}`, { method: 'PUT', json: v });
      $('#visualDirty').textContent = ''; toast('Visual identity saved ✓ — new graphics will use it');
    });
  });
  const upload = async (url, file, msg) => {
    const fd = new FormData(); fd.append('file', file);
    try { await api(url, { method: 'POST', body: fd }); toast(msg); renderBrand(false); } catch (err) { toast(err.message, true); }
  };
  $('#logoFile').addEventListener('change', e => e.target.files[0] && upload(`/api/brands/${b.id}/logo`, e.target.files[0], 'Logo uploaded ✓'));
  $('#logoRemove')?.addEventListener('click', async () => { await api(`/api/brands/${b.id}/logo`, { method: 'DELETE' }); toast('Logo removed'); renderBrand(false); });
  $('#fontUploadLink').addEventListener('click', e => { e.preventDefault(); $('#fontFile').click(); });
  $('#fontFile').addEventListener('change', e => e.target.files[0] && upload(`/api/brands/${b.id}/font`, e.target.files[0], 'Font uploaded ✓'));
  $('#fontRemoveLink')?.addEventListener('click', async e => { e.preventDefault(); await api(`/api/brands/${b.id}/font`, { method: 'DELETE' }); toast('Custom font removed'); renderBrand(false); });
}

async function loadDocs() {
  const docs = await api(`/api/brands/${state.brandId}/documents`);
  const box = $('#kbList');
  if (!box) return;
  $('#kbCount').textContent = docs.length ? `${docs.length} doc${docs.length === 1 ? '' : 's'} · ${fmtNum(docs.reduce((a, d) => a + d.chars, 0))} characters` : '';
  box.innerHTML = docs.length ? docs.map(d => `
    <div class="doc"><span class="kind">${esc(d.kind)}</span>
      <div class="grow"><div><b>${esc(d.title)}</b> <span class="muted small">· ${fmtNum(d.chars)} chars · ${ago(d.created_at)}</span></div>
        ${d.source && d.kind === 'url' ? `<div class="small"><a href="${esc(d.source)}" target="_blank" rel="noopener">${esc(d.source)}</a></div>` : ''}
        <div class="pv">${esc(d.preview)}</div></div>
      <button class="ghost xs" data-del-doc="${d.id}">Remove</button></div>`).join('')
    : `<div class="callout warn">No knowledge yet. Without it the agent can't state any facts about your product, so posts will be generic.</div>`;
  $$('[data-del-doc]', box).forEach(b => b.onclick = async () => {
    if (!(await confirmInline(b, 'Sure?'))) return;
    await api(`/api/documents/${b.dataset.delDoc}`, { method: 'DELETE' }); await loadBrands(); loadDocs(); toast('Removed');
  });
}

boot();
