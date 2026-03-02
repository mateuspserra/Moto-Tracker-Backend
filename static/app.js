/*
 * app.js — Moto Tracker (versão Flask)
 *
 * DIFERENÇA DA VERSÃO HTML PURA:
 *   Antes: localStorage.getItem / setItem
 *   Agora: fetch('/api/...') para ler e gravar no banco
 *
 * Toda a lógica de cálculo (km/L, status de peças, relatórios)
 * é idêntica à versão original — só a camada de dados mudou.
 */

// ══════════════════════════════════════════
// HELPERS DE API
// Substitui getEntries/saveEntries/getParts/saveParts do localStorage.
// Todas as funções retornam Promises.
// ══════════════════════════════════════════

async function apiGet(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`GET ${url} falhou: ${r.status}`);
  return r.json();
}

async function apiPost(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.error || `POST ${url} falhou: ${r.status}`);
  }
  return r.json();
}

async function apiPut(url, body) {
  const r = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`PUT ${url} falhou: ${r.status}`);
  return r.json();
}

async function apiDelete(url) {
  const r = await fetch(url, { method: 'DELETE' });
  if (!r.ok) throw new Error(`DELETE ${url} falhou: ${r.status}`);
  return r.json();
}

// ── Plano do usuário ──────────────────────────────────────────────────────────
// isPro é carregado uma vez no init() via /api/subscription/status
let _isPro = false;

function isPro() { return _isPro; }

async function loadPlanStatus() {
  try {
    const r = await fetch('/api/subscription/status');
    if (r.ok) {
      const data = await r.json();
      _isPro = data.is_pro === true;
    }
  } catch(e) { _isPro = false; }
}

// Cache local para evitar múltiplos fetches por render
let _entriesCache = null;
let _partsCache   = null;
let _gastosCache  = null;

async function getEntries() {
  if (!_entriesCache) _entriesCache = await apiGet('/api/entries');
  return _entriesCache;
}
async function getParts() {
  if (!_partsCache) _partsCache = await apiGet('/api/parts');
  return _partsCache;
}
async function getGastos() {
  if (!_gastosCache) _gastosCache = await apiGet('/api/gastos');
  return _gastosCache;
}

function clearCache(what) {
  // Invalida cache após mutações
  if (!what || what === 'entries') _entriesCache = null;
  if (!what || what === 'parts')   _partsCache   = null;
  if (!what || what === 'gastos')  _gastosCache  = null;
}

// ══════════════════════════════════════════
// UTILITÁRIOS DE DATA E FORMATAÇÃO
// ══════════════════════════════════════════

function fmt(v)    { return v.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2}); }
function fmtDate(s){ const [y,m,d]=s.split('-'); return `${d}/${m}/${y}`; }
function todayStr(){
  const d=new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}
function dateToStr(d){
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}

const DAYS   = ['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
const MONTHS = ['Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'];

// ══════════════════════════════════════════
// TOTAL KM
// getAppKm()        → soma trip de todos os registros
// getPartCurrentKm()→ baseKm da peça + km registrados desde addedDate
// ══════════════════════════════════════════

async function getAppKm() {
  const entries = await getEntries();
  return entries.reduce((s,e)=>s+(e.km||0), 0);
}

async function getPartCurrentKm(part) {
  const entries = await getEntries();
  const kmSince = entries
    .filter(e => e.date >= part.addedDate)
    .reduce((s,e)=>s+(e.km||0), 0);
  return part.baseKm + kmSince;
}

// ══════════════════════════════════════════
// PART STATUS
// Calcula estado de cada peça:
//   ok    → dentro do intervalo
//   warn  → dentro da margem de aviso
//   alert → ultrapassou o limite
// ══════════════════════════════════════════

async function getPartStatus(part) {
  const currentKm    = await getPartCurrentKm(part);
  const kmSinceTroca = currentKm - part.baseKm;
  const pct          = Math.min(kmSinceTroca / part.interval, 1);
  const remaining    = Math.max(part.interval - kmSinceTroca, 0);
  const warnThresh   = part.interval * (part.warnPct / 100);
  let status = 'ok';
  if (kmSinceTroca >= part.interval) status = 'alert';
  else if (remaining <= warnThresh)  status = 'warn';
  return { currentKm, kmSinceTroca, pct, remaining, status };
}

// ══════════════════════════════════════════
// PART ICONS
// ══════════════════════════════════════════

const PART_ICONS = {
  'Óleo do Motor': '🛢️',
  'Filtro de Ar': '🌬️',
  'Pastilha de Freio Dianteira': '🔴',
  'Pastilha de Freio Traseira': '🔴',
  'Corrente': '⛓️',
  'Pneu Dianteiro': '🔵',
  'Pneu Traseiro': '🔵',
  'Vela de Ignição': '⚡',
};
function getIcon(name) { return PART_ICONS[name] || '🔩'; }

// ══════════════════════════════════════════
// RENDER MANUTENÇÃO
// ══════════════════════════════════════════

async function renderManut() {
  const parts  = await getParts();
  const appKm  = await getAppKm();
  document.getElementById('manutTotalKm').textContent = appKm;

  const alerts = [], warns = [];
  for (const p of parts) {
    const s = await getPartStatus(p);
    if (s.status === 'alert') alerts.push(p.name);
    else if (s.status === 'warn') warns.push({name:p.name, remaining:s.remaining});
  }

  // Banners de alerta
  let alertsHTML = '';
  alerts.forEach(n => {
    alertsHTML += `<div class="alert-banner red"><div class="ab-icon">🚨</div><div class="ab-text"><strong>TROCA NECESSÁRIA!</strong>${n} — ultrapassou o limite de km!</div></div>`;
  });
  warns.forEach(w => {
    alertsHTML += `<div class="alert-banner orange"><div class="ab-icon">⚠️</div><div class="ab-text"><strong>Atenção: ${w.name}</strong>Faltam aprox. ${w.remaining} km para a troca</div></div>`;
  });
  document.getElementById('manutAlerts').innerHTML = alertsHTML;

  // Ponto vermelho na aba
  const hasCritical = alerts.length > 0 || warns.length > 0;
  document.getElementById('manutDot').style.display = hasCritical ? 'block' : 'none';

  // Alertas no Home
  let homeAlertsHTML = '';
  if (alerts.length || warns.length) {
    homeAlertsHTML = '<div class="section-title">⚠️ Manutenção</div>';
    alerts.forEach(n => {
      homeAlertsHTML += `<div class="alert-banner red" style="margin:0 16px 8px"><div class="ab-icon">🚨</div><div class="ab-text"><strong>Troca necessária!</strong>${n}</div></div>`;
    });
    warns.forEach(w => {
      homeAlertsHTML += `<div class="alert-banner orange" style="margin:0 16px 8px"><div class="ab-icon">⚠️</div><div class="ab-text"><strong>${w.name}</strong>Faltam ~${w.remaining} km</div></div>`;
    });
  }
  document.getElementById('homeAlerts').innerHTML = homeAlertsHTML;

  // Cards das peças
  if (!parts.length) {
    document.getElementById('partsList').innerHTML = `<div class="empty"><div class="icon">🔧</div>Nenhuma peça cadastrada.<br>Adicione abaixo para monitorar!</div>`;
    return;
  }

  const cards = await Promise.all(parts.map(async p => {
    const s       = await getPartStatus(p);
    const pctBar  = (s.pct * 100).toFixed(1);
    const fillCls = s.status === 'alert' ? 'alert' : s.status === 'warn' ? 'warn' : 'ok';
    const tagCls  = `tag-${s.status}`;
    const tagText = s.status === 'alert' ? '🚨 TROCAR JÁ' : s.status === 'warn' ? '⚠️ ATENÇÃO' : '✓ OK';
    const cardCls = `status-${s.status}`;
    const nextKm  = p.baseKm + p.interval;

    const histHTML = (p.history||[]).slice(-3).reverse().map(h =>
      `<div class="troca-item"><span class="ti-date">${fmtDate(h.date)}</span><span class="ti-km">${h.km} km (odôm.)</span></div>`
    ).join('');

    return `
    <div class="part-card ${cardCls}" id="pc-${p.id}">
      <div class="part-header">
        <div class="part-icon">${getIcon(p.name)}</div>
        <div class="part-name">${p.name}</div>
        <div class="part-status-tag ${tagCls}">${tagText}</div>
      </div>
      <div class="part-body">
        <div class="prog-wrap">
          <div class="prog-labels">
            <span>${s.kmSinceTroca} km desde a troca</span>
            <span class="prog-pct" style="color:${s.status==='alert'?'var(--red)':s.status==='warn'?'var(--orange)':'var(--green)'}">${Math.min(pctBar,100)}%</span>
          </div>
          <div class="prog-track"><div class="prog-fill ${fillCls}" style="width:${Math.min(pctBar,100)}%"></div></div>
          <div class="prog-labels" style="margin-top:2px">
            <span style="color:var(--muted2);font-size:10px">Trocado em: ${p.baseKm} km</span>
            <span style="color:var(--muted2);font-size:10px">Trocar em: ${nextKm} km</span>
          </div>
        </div>
        <div class="prog-info">
          <div class="prog-chip">Odôm. estimado <strong style="color:var(--blue)">${s.currentKm} km</strong></div>
          <div class="prog-chip">Intervalo <strong>${p.interval} km</strong></div>
          <div class="prog-chip">Faltam <strong style="color:${s.status==='alert'?'var(--red)':s.status==='warn'?'var(--orange)':'var(--green)'}">${s.status==='alert'?'0':s.remaining} km</strong></div>
        </div>
        ${histHTML ? `<div class="troca-list">${histHTML}</div>` : ''}
        <div class="part-actions">
          <button class="btn-trocar" onclick="registrarTroca('${p.id}')">🔄 REGISTRAR TROCA</button>
          <button class="btn-edit-part" onclick="openEditModal('${p.id}')" title="Editar">✏️</button>
          <button class="btn-del-part" onclick="deletePart('${p.id}')" title="Remover">🗑️</button>
        </div>
      </div>
    </div>`;
  }));

  document.getElementById('partsList').innerHTML = cards.join('');
}

// ══════════════════════════════════════════
// CUSTOM CONFIRM & INPUT
// Substitui window.confirm() e window.prompt()
// bloqueados em iframes (e desnecessários no Flask).
// ══════════════════════════════════════════

let confirmResolve = () => {};

function showConfirm(icon, msg, sub='') {
  return new Promise(resolve => {
    document.getElementById('cbIcon').textContent = icon;
    document.getElementById('cbMsg').textContent  = msg;
    document.getElementById('cbSub').textContent  = sub;
    document.getElementById('confirmOverlay').classList.add('open');
    confirmResolve = result => {
      document.getElementById('confirmOverlay').classList.remove('open');
      resolve(result);
    };
  });
}

let inputResolve = () => {};

function showInputKm(sugerido, nomePeca) {
  return new Promise(resolve => {
    document.getElementById('inputSubMsg').textContent = `Peça: ${nomePeca} · Estimado: ${sugerido} km`;
    document.getElementById('inputKmTroca').value = sugerido;
    document.getElementById('inputOverlay').classList.add('open');
    setTimeout(() => document.getElementById('inputKmTroca').focus(), 100);
    inputResolve = val => {
      document.getElementById('inputOverlay').classList.remove('open');
      resolve(val);
    };
  });
}

// ══════════════════════════════════════════
// PART CRUD
// ══════════════════════════════════════════

function onPartSelect() {
  const sel = document.getElementById('partNameSel').value;
  document.getElementById('customNameField').style.display = sel === 'custom' ? 'block' : 'none';
  const suggested = {
    'Óleo do Motor': 3000, 'Filtro de Ar': 8000,
    'Pastilha de Freio Dianteira': 15000, 'Pastilha de Freio Traseira': 15000,
    'Corrente': 10000, 'Pneu Dianteiro': 25000,
    'Pneu Traseiro': 20000, 'Vela de Ignição': 12000,
  };
  if (suggested[sel]) document.getElementById('partInterval').value = suggested[sel];
}

async function savePart() {
  const selVal   = document.getElementById('partNameSel').value;
  const name     = selVal === 'custom' ? document.getElementById('partNameCustom').value.trim() : selVal;
  const baseKm   = parseInt(document.getElementById('partBaseKm').value) || 0;
  const interval = parseInt(document.getElementById('partInterval').value);
  const warnPct  = parseInt(document.getElementById('partWarnPct').value);

  if (!name)               { alert('Selecione ou informe o nome da peça!'); return; }
  if (!interval || interval < 100) { alert('Informe um intervalo válido (mínimo 100 km)!'); return; }
  if (!baseKm)             { alert('Informe o KM do odômetro quando a peça foi trocada!'); return; }

  try {
    await apiPost('/api/parts', { name, baseKm, interval, warnPct });
    clearCache('parts');
    document.getElementById('partNameSel').value    = '';
    document.getElementById('partNameCustom').value = '';
    document.getElementById('partBaseKm').value     = '';
    document.getElementById('partInterval').value   = '';
    document.getElementById('customNameField').style.display = 'none';
    await renderManut();
    const btn = document.getElementById('btnAddPart');
    btn.textContent = '✓ PEÇA ADICIONADA!';
    setTimeout(() => btn.textContent = '+ ADICIONAR PEÇA', 1400);
  } catch(e) { alert(e.message); }
}

async function registrarTroca(id) {
  const parts = await getParts();
  const part  = parts.find(p => p.id == id);
  if (!part) return;
  const s   = await getPartStatus(part);
  const val = await showInputKm(s.currentKm, part.name);
  if (val === null) return;
  const km = parseInt(val);
  if (isNaN(km) || km <= 0) return;
  try {
    await apiPost(`/api/parts/${id}/troca`, { km });
    clearCache('parts');
    await renderManut();
  } catch(e) { alert(e.message); }
}

async function deletePart(id) {
  const parts = await getParts();
  const part  = parts.find(p => p.id == id);
  if (!part) return;
  const ok = await showConfirm('🗑️', `Remover "${part.name}"?`, 'O histórico de trocas também será apagado.');
  if (!ok) return;
  try {
    await apiDelete(`/api/parts/${id}`);
    clearCache('parts');
    await renderManut();
  } catch(e) { alert(e.message); }
}

// ══════════════════════════════════════════
// MODAL EDITAR PEÇA
// ══════════════════════════════════════════

let editingPartId = null;

async function openEditModal(id) {
  const parts = await getParts();
  const p     = parts.find(x => x.id == id);
  if (!p) return;
  editingPartId = id;
  document.getElementById('modalTitle').textContent  = `Editar: ${p.name}`;
  document.getElementById('mPartName').value         = p.name;
  document.getElementById('mPartBaseKm').value       = p.baseKm;
  document.getElementById('mPartInterval').value     = p.interval;
  document.getElementById('mPartWarnPct').value      = p.warnPct;
  const history = (p.history||[]).slice().reverse();
  document.getElementById('mTrocaList').innerHTML = history.length
    ? history.map(h=>`<div class="troca-item"><span class="ti-date">${fmtDate(h.date)}</span><span class="ti-km">${h.km} km (odôm.)</span></div>`).join('')
    : '<div style="font-size:12px;color:var(--muted2);padding:8px 0">Sem histórico de trocas</div>';
  document.getElementById('modalOverlay').classList.add('open');
}

async function saveModal() {
  if (!editingPartId) return;
  const body = {
    name:     document.getElementById('mPartName').value.trim(),
    baseKm:   parseInt(document.getElementById('mPartBaseKm').value),
    interval: parseInt(document.getElementById('mPartInterval').value),
    warnPct:  parseInt(document.getElementById('mPartWarnPct').value),
  };
  try {
    await apiPut(`/api/parts/${editingPartId}`, body);
    clearCache('parts');
    closeModalDirect();
    await renderManut();
  } catch(e) { alert(e.message); }
}

function closeModal(e) { if (e.target === document.getElementById('modalOverlay')) closeModalDirect(); }
function closeModalDirect() {
  document.getElementById('modalOverlay').classList.remove('open');
  editingPartId = null;
}

// ══════════════════════════════════════════
// NAVEGAÇÃO
// ══════════════════════════════════════════

async function setPage(name, btn) {
  // Abas bloqueadas para plano Free
  const proOnly = ['manut', 'gastos'];
  if (proOnly.includes(name) && !isPro()) {
    showProWall();
    return;
  }
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById('page-'+name).classList.add('active');
  btn.classList.add('active');
  if (name==='reports') await renderReports();
  if (name==='manut')   await renderManut();
  if (name==='gastos')  await renderGastos();
}

function setReportTab(tab, btn) {
  document.querySelectorAll('.rtab').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.report-content').forEach(c=>c.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('rc-'+tab).classList.add('active');
}

// ══════════════════════════════════════════
// RELATÓRIOS
// ══════════════════════════════════════════

let rDayDate = new Date(), rWeekOffset = 0, rMonthDate = new Date();

function getWeekMonday(offset) {
  const d=new Date(), day=d.getDay();
  const diff=d.getDate()-day+(day===0?-6:1);
  d.setDate(diff+offset*7); d.setHours(0,0,0,0);
  return d;
}
function shiftDay(dir)   { rDayDate.setDate(rDayDate.getDate()+dir); renderReports(); }
function shiftWeek(dir)  { rWeekOffset+=dir; renderReports(); }
function shiftMonth(dir) { rMonthDate.setMonth(rMonthDate.getMonth()+dir); renderReports(); }

async function renderReports() {
  const entries = await getEntries();
  const pro = isPro();

  // DIÁRIO
  const dStr  = dateToStr(rDayDate);
  const dE    = entries.filter(e=>e.date===dStr);
  const dV    = dE.reduce((s,e)=>s+e.valor,0);
  const dK    = dE.reduce((s,e)=>s+(e.km||0),0);
  const dTrip = dE.reduce((s,e)=>s+(e.trip||0),0);
  document.getElementById('rDayLabel').textContent = `${DAYS[rDayDate.getDay()]}, ${fmtDate(dStr)}`;
  document.getElementById('rDayVal').textContent   = `R$ ${fmt(dV)}`;
  document.getElementById('rDayKm').textContent    = `${dK} km`;
  document.getElementById('rDayRpk').textContent   = dK>0 ? `R$ ${fmt(dV/dK)}/km` : '—';
  document.getElementById('rDayTrip').textContent  = dTrip>0 ? `${dTrip} km` : '—';
  document.getElementById('rDayCount').textContent = dE.length;

  // SEMANAL
  const wMon  = getWeekMonday(rWeekOffset);
  const wSun  = new Date(wMon); wSun.setDate(wSun.getDate()+6);
  const wMs   = dateToStr(wMon), wSs = dateToStr(wSun);
  const wE    = entries.filter(e=>e.date>=wMs&&e.date<=wSs);
  const wV    = wE.reduce((s,e)=>s+e.valor,0);
  const wK    = wE.reduce((s,e)=>s+(e.km||0),0);
  const wTrip = wE.reduce((s,e)=>s+(e.trip||0),0);
  const wD    = new Set(wE.map(e=>e.date)).size;
  // SEMANAL — bloqueado no free
  if (!pro) {
    document.getElementById('rc-weekly').innerHTML = proSectionWall('semanal');
    document.getElementById('rc-monthly').innerHTML = proSectionWall('mensal');
    return;
  }
  document.getElementById('rWeekLabel').textContent  = `${fmtDate(wMs)} — ${fmtDate(wSs)}`;
  document.getElementById('rWkVal').textContent      = `R$ ${fmt(wV)}`;
  document.getElementById('rWkKm').textContent       = `${wK} km`;
  document.getElementById('rWkRpk').textContent      = wK>0?`R$ ${fmt(wV/wK)}/km`:'—';
  document.getElementById('rWkTrip').textContent     = wTrip>0?`${wTrip} km`:'—';
  document.getElementById('rWkTripAvg').textContent  = wD>0&&wTrip>0?`Média ${(wTrip/wD).toFixed(1)} km/dia`:'Média —';
  document.getElementById('rWkDays').textContent     = wD;
  document.getElementById('rWkAvg').textContent      = wD>0?`Média R$ ${fmt(wV/wD)}/dia`:'Média —';
  document.getElementById('rWkKmAvg').textContent    = wD>0?`Média ${(wK/wD).toFixed(1)} km/dia`:'Média —';

  const dayVals = Array.from({length:7},(_,i)=>{
    const d2=new Date(wMon); d2.setDate(d2.getDate()+i);
    const de=entries.filter(e=>e.date===dateToStr(d2));
    return {label:DAYS[d2.getDay()],v:de.reduce((s,e)=>s+e.valor,0),k:de.reduce((s,e)=>s+(e.km||0),0),t:de.reduce((s,e)=>s+(e.trip||0),0)};
  });
  const maxV=Math.max(1,...dayVals.map(d=>d.v)), maxK=Math.max(1,...dayVals.map(d=>d.k)), maxT=Math.max(1,...dayVals.map(d=>d.t));
  document.getElementById('rWkBarVal').innerHTML  = dayVals.map(d=>`<div class="bar-item"><div class="bar-day">${d.label}</div><div class="bar-track"><div class="bar-fill green" style="width:${(d.v/maxV*100).toFixed(1)}%"></div></div><div class="bar-amount" style="color:var(--green)">R$ ${fmt(d.v)}</div></div>`).join('');
  document.getElementById('rWkBarKm').innerHTML   = dayVals.map(d=>`<div class="bar-item"><div class="bar-day">${d.label}</div><div class="bar-track"><div class="bar-fill blue" style="width:${(d.k/maxK*100).toFixed(1)}%"></div></div><div class="bar-amount" style="color:var(--blue)">${d.k} km</div></div>`).join('');
  document.getElementById('rWkBarTrip').innerHTML = dayVals.map(d=>`<div class="bar-item"><div class="bar-day">${d.label}</div><div class="bar-track"><div class="bar-fill" style="width:${d.t>0?(d.t/maxT*100).toFixed(1):0}%;background:var(--green)"></div></div><div class="bar-amount" style="color:var(--green)">${d.t>0?d.t+' km':'—'}</div></div>`).join('');

  // MENSAL
  const mY=rMonthDate.getFullYear(), mM=rMonthDate.getMonth();
  const mStr=`${mY}-${String(mM+1).padStart(2,'0')}`;
  const mE=entries.filter(e=>e.date.startsWith(mStr));
  const mV=mE.reduce((s,e)=>s+e.valor,0);
  const mK=mE.reduce((s,e)=>s+(e.km||0),0);
  const mTrip=mE.reduce((s,e)=>s+(e.trip||0),0);
  const mD=new Set(mE.map(e=>e.date)).size;
  document.getElementById('rMonthLabel').textContent  = `${MONTHS[mM]} ${mY}`;
  document.getElementById('rMoVal').textContent       = `R$ ${fmt(mV)}`;
  document.getElementById('rMoKm').textContent        = `${mK} km`;
  document.getElementById('rMoRpk').textContent       = mK>0?`R$ ${fmt(mV/mK)}/km`:'—';
  document.getElementById('rMoTrip').textContent      = mTrip>0?`${mTrip} km`:'—';
  document.getElementById('rMoTripAvg').textContent   = mD>0&&mTrip>0?`Média ${(mTrip/mD).toFixed(1)} km/dia`:'Média —';
  document.getElementById('rMoDays').textContent      = mD;
  document.getElementById('rMoAvg').textContent       = mD>0?`Média R$ ${fmt(mV/mD)}/dia`:'Média —';
  document.getElementById('rMoKmAvg').textContent     = mD>0?`Média ${(mK/mD).toFixed(1)} km/dia`:'Média —';

  const firstDay=new Date(mY,mM,1), lastDay=new Date(mY,mM+1,0);
  const weeks=[]; let cur=new Date(firstDay), wi=1;
  while(cur<=lastDay){ const ws=new Date(cur),we=new Date(cur); we.setDate(we.getDate()+6); if(we>lastDay)we.setTime(lastDay.getTime()); weeks.push({label:`S${wi}`,start:dateToStr(ws),end:dateToStr(we)}); cur.setDate(cur.getDate()+7); wi++; }
  const maxMV=Math.max(1,...weeks.map(w=>entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+e.valor,0)));
  const maxMK=Math.max(1,...weeks.map(w=>entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+(e.km||0),0)));
  const maxMT=Math.max(1,...weeks.map(w=>entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+(e.trip||0),0)));
  document.getElementById('rMoBarVal').innerHTML  = weeks.map(w=>{ const v=entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+e.valor,0); return `<div class="bar-item"><div class="bar-day">${w.label}</div><div class="bar-track"><div class="bar-fill green" style="width:${(v/maxMV*100).toFixed(1)}%"></div></div><div class="bar-amount" style="color:var(--green)">R$ ${fmt(v)}</div></div>`; }).join('');
  document.getElementById('rMoBarKm').innerHTML   = weeks.map(w=>{ const k=entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+(e.km||0),0); return `<div class="bar-item"><div class="bar-day">${w.label}</div><div class="bar-track"><div class="bar-fill blue" style="width:${(k/maxMK*100).toFixed(1)}%"></div></div><div class="bar-amount" style="color:var(--blue)">${k} km</div></div>`; }).join('');
  document.getElementById('rMoBarTrip').innerHTML = weeks.map(w=>{ const t=entries.filter(e=>e.date>=w.start&&e.date<=w.end).reduce((s,e)=>s+(e.trip||0),0); return `<div class="bar-item"><div class="bar-day">${w.label}</div><div class="bar-track"><div class="bar-fill" style="width:${t>0?(t/maxMT*100).toFixed(1):0}%;background:var(--green)"></div></div><div class="bar-amount" style="color:var(--green)">${t>0?t+' km':'—'}</div></div>`; }).join('');
}

// ══════════════════════════════════════════
// HOME
// ══════════════════════════════════════════

async function renderHome() {
  const entries = await getEntries();
  const today   = todayStr();

  const tE = entries.filter(e=>e.date===today);
  const tV = tE.reduce((s,e)=>s+e.valor,0);
  const tK = tE.reduce((s,e)=>s+(e.trip||e.km||0),0);
  document.getElementById('hTodayVal').textContent   = fmt(tV);
  document.getElementById('hTodayKm').textContent    = tK;
  document.getElementById('hTodayCount').textContent = `${tE.length} registro${tE.length!==1?'s':''}`;
  document.getElementById('hTodayRpk').textContent   = tK>0?`R$/km: ${fmt(tV/tK)}`:'R$/km: —';

  const wMon=getWeekMonday(0), wSun=new Date(wMon); wSun.setDate(wSun.getDate()+6);
  const wMs=dateToStr(wMon), wSs=dateToStr(wSun);
  const wE=entries.filter(e=>e.date>=wMs&&e.date<=wSs);
  const wV=wE.reduce((s,e)=>s+e.valor,0), wK=wE.reduce((s,e)=>s+(e.km||0),0);
  const wD=new Set(wE.map(e=>e.date)).size;
  document.getElementById('hWeekVal').textContent    = `R$ ${fmt(wV)}`;
  document.getElementById('hWeekKm').textContent     = `${wK} km`;
  document.getElementById('hWeekDays').textContent   = `${wD} dia${wD!==1?'s':''} trabalhado${wD!==1?'s':''}`;
  document.getElementById('hWeekAvg').textContent    = wD>0?`R$ ${fmt(wV/wD)}`:'—';
  document.getElementById('hWeekKmAvg').textContent  = wD>0?`${(wK/wD).toFixed(0)} km`:'—';

  const list = document.getElementById('homeHistory');
  if (!entries.length) {
    list.innerHTML='<div class="empty"><div class="icon">🛵</div>Nenhum registro ainda.<br>Use a aba <strong>+</strong> para adicionar!</div>';
    return;
  }
  list.innerHTML=[...entries].sort((a,b)=>b.date.localeCompare(a.date)).slice(0,5).map(e=>itemHTML(e,today)).join('');
}

async function renderFullHistory() {
  const entries = await getEntries();
  const today   = todayStr();
  const list    = document.getElementById('fullHistory');
  if (!entries.length) { list.innerHTML='<div class="empty"><div class="icon">🛵</div>Nenhum registro ainda.</div>'; return; }
  list.innerHTML=[...entries].sort((a,b)=>b.date.localeCompare(a.date)).map(e=>itemHTML(e,today)).join('');
}

function itemHTML(e, today) {
  const km  = e.trip || e.km || 0;
  const rpk = km > 0 ? ` · R$ ${fmt(e.valor/km)}/km` : '';
  return `<div class="history-item">
    <div class="dot"></div>
    <div class="item-date">
      <strong>${fmtDate(e.date)}</strong>
      ${e.date===today?'<span style="color:var(--yellow);font-size:10px;font-weight:600">● HOJE</span>':''}
    </div>
    <div class="item-stats">
      <div class="iv">R$ ${fmt(e.valor)}</div>
      <div class="ik">${km > 0 ? km+' km'+rpk : '—'}</div>
    </div>
    <button class="btn-del" onclick="deleteEntry('${e.id}')" title="Remover">✕</button>
  </div>`;
}

// ══════════════════════════════════════════
// CRUD DE CORRIDAS
// ══════════════════════════════════════════

async function addEntry() {
  const date  = document.getElementById('inputDate').value;
  const valor = parseFloat(document.getElementById('inputValor').value);
  const trip  = parseFloat(document.getElementById('inputTrip').value)||0;
  if (!date)                  { alert('Selecione a data!'); return; }
  if (isNaN(valor)||valor < 0){ alert('Informe um valor válido!'); return; }
  try {
    await apiPost('/api/entries', { date, valor, trip });
    clearCache('entries');
    document.getElementById('inputValor').value = '';
    document.getElementById('inputTrip').value  = '';
    await renderHome();
    await renderFullHistory();
    await renderManut();
    const btn = document.getElementById('btnAdd');
    btn.textContent = '✓ SALVO!';
    setTimeout(() => btn.textContent = '+ ADICIONAR REGISTRO', 1200);
  } catch(e) { alert(e.message); }
}

async function deleteEntry(id) {
  const ok = await showConfirm('🗑️', 'Remover este registro?', 'Esta ação não pode ser desfeita.');
  if (!ok) return;
  try {
    await apiDelete(`/api/entries/${id}`);
    clearCache('entries');
    await renderHome();
    await renderFullHistory();
    await renderManut();
  } catch(e) { alert(e.message); }
}

// ══════════════════════════════════════════
// GASTOS DE GASOLINA
// calcConsumo()  → km/L entre abastecimentos consecutivos
// renderGastos() → atualiza cards e histórico
// ══════════════════════════════════════════

let gastoTabAtual = 'day';

function setGastoTab(tab, btn) {
  gastoTabAtual = tab;
  document.querySelectorAll('#page-gastos .rtab').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  renderGastos();
}

function getGastoRange(tab) {
  const now = new Date(), today = todayStr();
  if (tab === 'day') return { start: today, end: today, label: 'Hoje' };
  if (tab === 'week') {
    const wMon = getWeekMonday(0);
    const wSun = new Date(wMon); wSun.setDate(wSun.getDate()+6);
    return { start: dateToStr(wMon), end: dateToStr(wSun), label: 'Esta Semana' };
  }
  const mStr    = `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}`;
  const lastDay = new Date(now.getFullYear(), now.getMonth()+1, 0);
  return { start: mStr+'-01', end: dateToStr(lastDay), label: MONTHS[now.getMonth()]+' '+now.getFullYear() };
}

function calcConsumo(allGastos) {
  const sorted = [...allGastos].filter(g=>g.km>0&&g.litros>0).sort((a,b)=>a.km-b.km);
  const result = {};
  for (let i=1; i<sorted.length; i++) {
    const prev=sorted[i-1], cur=sorted[i];
    const kmRodados = cur.km - prev.km;
    if (kmRodados > 0 && cur.litros > 0) result[cur.id] = { kmRodados, kmL: kmRodados/cur.litros };
  }
  return result;
}

async function renderGastos() {
  const allGastos  = await getGastos();
  const entries    = await getEntries();
  const { start, end, label } = getGastoRange(gastoTabAtual);
  const filtered   = allGastos.filter(g=>g.date>=start&&g.date<=end);
  const consumoMap = calcConsumo(allGastos);

  const totalVal    = filtered.reduce((s,g)=>s+g.valor,0);
  const totalLitros = filtered.reduce((s,g)=>s+g.litros,0);
  const count       = filtered.length;
  const precoMedio  = totalLitros>0 ? totalVal/totalLitros : 0;
  const consumos    = filtered.map(g=>consumoMap[g.id]).filter(Boolean);
  const kmLMedio    = consumos.length>0 ? consumos.reduce((s,c)=>s+c.kmL,0)/consumos.length : 0;
  const comKm       = allGastos.filter(g=>g.km>0).sort((a,b)=>b.km-a.km);
  const ultimoOdo   = comKm.length>0 ? comKm[0].km : null;

  let summaryHTML = `<div class="gasto-summary-grid">
    <div class="s-card">
      <div class="s-label">Gasto (${label})</div>
      <div class="s-value" style="color:var(--orange);font-size:28px">R$ ${fmt(totalVal)}</div>
      <div class="s-sub">${count} abastecimento${count!==1?'s':''}</div>
    </div>
    <div class="s-card">
      <div class="s-label">Total litros</div>
      <div class="s-value" style="color:var(--yellow);font-size:28px">${totalLitros.toFixed(1)} <span class="unit">L</span></div>
      <div class="s-sub">${precoMedio>0?'R$ '+fmt(precoMedio)+'/L':'—'}</div>
    </div>
    <div class="s-card">
      <div class="s-label">Consumo médio</div>
      <div class="s-value" style="color:var(--green);font-size:28px">${kmLMedio>0?kmLMedio.toFixed(1):'—'} <span class="unit">${kmLMedio>0?'km/L':''}</span></div>
      <div class="s-sub">${consumos.length>0?consumos.length+' abast. calculado'+(consumos.length!==1?'s':''):'Informe o odômetro'}</div>
    </div>
    <div class="s-card">
      <div class="s-label">Odômetro atual</div>
      <div class="s-value" style="color:var(--blue);font-size:28px">${ultimoOdo?ultimoOdo.toLocaleString('pt-BR'):'—'} <span class="unit">${ultimoOdo?'km':''}</span></div>
      <div class="s-sub">Último registrado</div>
    </div>`;

  if (gastoTabAtual !== 'day') {
    const wEntries = entries.filter(e=>e.date>=start&&e.date<=end);
    const diasTrab = new Set(wEntries.map(e=>e.date)).size;
    const ganho    = wEntries.reduce((s,e)=>s+e.valor,0);
    const pct      = (ganho>0&&totalVal>0) ? (totalVal/ganho*100).toFixed(1) : null;
    summaryHTML += `<div class="s-card full">
      <div class="s-label">Impacto no lucro</div>
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <div>
          <div class="s-value" style="color:var(--red);font-size:24px">${diasTrab>0&&totalVal>0?'R$ '+fmt(totalVal/diasTrab)+'/dia':'—'}</div>
          <div class="s-sub">custo por dia trabalhado</div>
        </div>
        <div style="text-align:right">
          <div style="font-family:'Bebas Neue',sans-serif;font-size:22px;color:${pct&&parseFloat(pct)>30?'var(--red)':pct&&parseFloat(pct)>15?'var(--orange)':'var(--green)'}">${pct?pct+'%':'—'}</div>
          <div class="s-sub">do ganho do período</div>
        </div>
      </div>
    </div>`;
  }
  summaryHTML += '</div>';
  document.getElementById('gastoSummary').innerHTML = summaryHTML;

  const list = document.getElementById('gastoList');
  if (!allGastos.length) {
    list.innerHTML = '<div class="empty"><div class="icon">⛽</div>Nenhum abastecimento registrado.</div>';
    return;
  }
  const sorted = [...allGastos].sort((a,b)=>b.date.localeCompare(a.date)||(b.km-a.km));
  list.innerHTML = sorted.map(g=>gastoItemHTML(g, consumoMap[g.id])).join('');
}

function gastoItemHTML(g, consumo) {
  const today      = todayStr();
  const precoL     = g.litros>0 ? `R$ ${fmt(g.valor/g.litros)}/L` : '';
  const litrosStr  = g.litros>0 ? g.litros.toFixed(2)+'L' : '';
  const kmStr      = g.km>0 ? `Odôm: ${g.km.toLocaleString('pt-BR')} km` : '';
  const consumoStr = consumo ? `${consumo.kmRodados} km · ${consumo.kmL.toFixed(1)} km/L` : '';
  const sub = [litrosStr, precoL, kmStr].filter(Boolean).join(' · ');
  return `<div class="gasto-item">
    <div class="dot-orange"></div>
    <div class="gi-date">
      <strong>${fmtDate(g.date)}</strong>
      ${g.date===today?'<span style="color:var(--yellow);font-size:10px;font-weight:600">● HOJE</span>':''}
      ${consumoStr?`<span style="color:var(--green);font-size:10px">${consumoStr}</span>`:''}
    </div>
    <div class="gi-stats">
      <div class="gi-val">R$ ${fmt(g.valor)}</div>
      <div class="gi-sub">${sub}</div>
    </div>
    <button class="btn-del" onclick="deleteGasto('${g.id}')" title="Remover">✕</button>
  </div>`;
}

async function addGasto() {
  const date   = document.getElementById('gastoDate').value;
  const valor  = parseFloat(document.getElementById('gastoValor').value);
  const litros = parseFloat(document.getElementById('gastoLitros').value)||0;
  const km     = parseFloat(document.getElementById('gastoKm').value)||0;
  if (!date)                  { alert('Selecione a data!'); return; }
  if (isNaN(valor)||valor<=0) { alert('Informe o valor gasto!'); return; }
  try {
    await apiPost('/api/gastos', { date, valor, litros, km });
    clearCache('gastos');
    document.getElementById('gastoValor').value  = '';
    document.getElementById('gastoLitros').value = '';
    document.getElementById('gastoKm').value     = '';
    await renderGastos();
    const btn = document.getElementById('btnAddGasto');
    btn.textContent = '✓ REGISTRADO!';
    setTimeout(() => btn.textContent = '+ REGISTRAR ABASTECIMENTO', 1400);
  } catch(e) { alert(e.message); }
}

async function deleteGasto(id) {
  const gastos = await getGastos();
  const g = gastos.find(x=>x.id==id);
  if (!g) return;
  const ok = await showConfirm('⛽', 'Remover este abastecimento?', fmtDate(g.date)+' · R$ '+fmt(g.valor));
  if (!ok) return;
  try {
    await apiDelete(`/api/gastos/${id}`);
    clearCache('gastos');
    await renderGastos();
  } catch(e) { alert(e.message); }
}

// ══════════════════════════════════════════
// PRO WALL — bloqueio de funcionalidades
// ══════════════════════════════════════════

function proSectionWall(label) {
  return `<div class="pro-wall">
    <div class="pw-icon">⭐</div>
    <div class="pw-title">Recurso Pro</div>
    <div class="pw-desc">O relatório <strong>${label}</strong> faz parte do plano Pro.</div>
    <button class="pw-btn" onclick="window.location='/assinar'">VER PLANOS — R$ 12,90/mês</button>
  </div>`;
}

function showProWall() {
  document.getElementById('proWallOverlay').classList.add('open');
}
function closeProWall() {
  document.getElementById('proWallOverlay').classList.remove('open');
}

// ══════════════════════════════════════════
// TRIAL BANNER
// Mostra aviso de período grátis no topo do Home
// com contagem regressiva de dias restantes.
// ══════════════════════════════════════════

async function renderTrialBanner() {
  const container = document.getElementById('trialBanner');
  if (!container) return;

  try {
    const r    = await fetch('/api/subscription/status');
    const sub  = await r.json();

    // Nao mostra nada para admin (acesso vitalicio)
    if (sub.status === 'lifetime') { container.innerHTML = ''; return; }
    // Só mostra se estiver no trial ativo
    if (sub.is_trial && sub.days_remaining >= 0) {
      const days = sub.days_remaining;
      const msg  = days === 0
        ? 'Seu período grátis termina hoje!'
        : days === 1
          ? 'Último dia do seu período grátis!'
          : `Você tem <strong>${days} dias</strong> de teste grátis restantes`;

      container.innerHTML = `
        <div class="trial-banner">
          <div class="tb-icon">⏳</div>
          <div class="tb-text">
            <div class="tb-title">Período de teste gratuito</div>
            <div class="tb-sub">${msg}</div>
          </div>
          <button class="tb-btn" onclick="window.location='/assinar'">ASSINAR</button>
        </div>`;
    } else if (!sub.is_pro) {
      // Trial expirado — mostra aviso mais urgente
      container.innerHTML = `
        <div class="trial-banner" style="border-color:rgba(255,82,82,0.3);background:rgba(255,82,82,0.07)">
          <div class="tb-icon">🔒</div>
          <div class="tb-text">
            <div class="tb-title" style="color:var(--red)">Período de teste encerrado</div>
            <div class="tb-sub">Assine o Pro para continuar usando todos os recursos</div>
          </div>
          <button class="tb-btn" onclick="window.location='/assinar'" style="background:var(--red);color:#fff">ASSINAR</button>
        </div>`;
    }
  } catch(e) { /* silently fail */ }
}

// ══════════════════════════════════════════
// INICIALIZAÇÃO
// ══════════════════════════════════════════

async function init() {
  // Carrega plano antes de tudo para gates funcionarem corretamente
  await loadPlanStatus();
  renderTrialBanner();
  document.getElementById('inputDate').value = todayStr();
  document.getElementById('gastoDate').value = todayStr();
  // Marca abas Pro na navegação
  if (!isPro()) {
    const manutBtn = document.querySelector('[onclick*="manut"]');
    const gastosBtn = document.querySelector('[onclick*="gastos"]');
    if (manutBtn) manutBtn.classList.add('nav-pro-locked');
    if (gastosBtn) gastosBtn.classList.add('nav-pro-locked');
  }
  document.getElementById('todayLabel').textContent =
    new Date().toLocaleDateString('pt-BR', {weekday:'long', day:'2-digit', month:'long'});
  await renderHome();
  await renderFullHistory();
  await renderManut();
  await renderGastos();
}

init();

// ── Toggle tema claro / escuro ─────────────────────────────
(function() {
  const btn = document.getElementById('themeToggle');
  const saved = localStorage.getItem('theme');
  if (saved === 'light') {
    document.body.classList.add('light');
    btn.textContent = '☀️';
  }
  btn.addEventListener('click', () => {
    const isLight = document.body.classList.toggle('light');
    btn.textContent = isLight ? '☀️' : '🌙';
    localStorage.setItem('theme', isLight ? 'light' : 'dark');
  });
})();

// ── Usuário logado: preenche sidebar ──────────────────────
(async function() {
  try {
    const res  = await fetch('/api/me');
    const user = await res.json();
    // avatar inicial
    const av = document.getElementById('sidebarAvatar');
    if (av) av.textContent = (user.name || user.email || '?')[0].toUpperCase();
    // nome e email
    const nm = document.getElementById('sidebarName');
    if (nm) nm.textContent = user.name || '—';
    const em = document.getElementById('sidebarEmail');
    if (em) em.textContent = user.email || '—';
    // badge e link admin
    if (user.is_admin) {
      const bd = document.getElementById('sidebarBadge');
      if (bd) bd.style.display = 'inline-block';
      const al = document.getElementById('adminLinkSidebar');
      if (al) al.style.display = 'flex';
    }
    // badge de plano na sidebar
    const pb = document.getElementById('sidebarPlanBadge');
    if (pb && user.subscription) {
      const sub = user.subscription;
      if (user.is_admin) {
        pb.textContent = 'PRO VITALICIO';
        pb.className = 'sidebar-plan-badge pro';
        pb.style.display = 'inline-block';
      } else if (sub.is_pro) {
        pb.textContent = sub.is_trial ? 'TRIAL PRO' : 'PRO ATIVO';
        pb.className = 'sidebar-plan-badge pro';
        pb.style.display = 'inline-block';
      } else {
        pb.textContent = 'PLANO FREE';
        pb.className = 'sidebar-plan-badge free';
        pb.style.display = 'inline-block';
      }
    }
  } catch(e) {}
})();

// ── Sidebar: abrir / fechar ───────────────────────────────
function toggleSidebar() {
  const s = document.getElementById('sidebar');
  const o = document.getElementById('sidebarOverlay');
  const b = document.getElementById('menuBtn');
  if (s.classList.contains('open')) { closeSidebar(); }
  else { s.classList.add('open'); o.classList.add('open'); b.classList.add('open'); }
}
function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('sidebarOverlay').classList.remove('open');
  document.getElementById('menuBtn').classList.remove('open');
}
// Fechar com swipe para esquerda
(function() {
  let sx = 0;
  const sb = document.getElementById('sidebar');
  if (!sb) return;
  sb.addEventListener('touchstart', e => sx = e.touches[0].clientX, {passive:true});
  sb.addEventListener('touchend',   e => { if (sx - e.changedTouches[0].clientX > 60) closeSidebar(); }, {passive:true});
})();
