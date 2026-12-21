/* 台灣—Türkiye 經貿解析＋關稅（news 首頁第 06 區）
   資料：import-data/tw_market.json（fetch_import.py 每次執行時，從「台灣出口」儀表板雲端資料整理：
   財政部出口／進口、聯合國 Comtrade、IMF、匯率、WTO 關稅）
   算法跟「台灣出口：賣什麼、賣去哪」的「土耳其 經貿解析」與關稅框一樣。 */
(function () {
  'use strict';
  const box = document.getElementById('twtr-analysis');
  if (!box) return;
  const NAME = '土耳其';
  const CHILD = new Set(['手提電腦', '工業機器人(不含第8428節之工業用機器人)', '生產半導體等機械', '電容器及電阻器', '印刷電路', '發光二極體', '光伏打電池', 'DRAM', '非動力自行車', '電動自行車']);
  const TOPSHORT = {'自動資料處理機及其附屬單元':'電腦伺服器','電腦之零附件':'電腦零件','電子零組件(不含積體電路)':'電子零件','液晶製平面顯示模組(無驅動器或控制電路)':'面板模組','手機及網通產品之零件':'手機網通零件','機動車輛之零附件':'汽車零件','交換器及路由器':'交換路由器','晶圓(化學品)':'晶圓','生產半導體等機械':'半導體設備','原電池、原電池組及蓄電池':'電池','摩托車、自行車之零附件':'機車單車零件','鐵或非合金鋼及其製品':'鋼鐵製品','鋼鐵製螺釘、螺栓及類似製品':'螺絲螺帽','丙烯腈-丁二烯-苯乙烯(ABS)共聚合物':'ABS塑膠','工業機器人(不含第8428節之工業用機器人)':'工業機器人','活、生鮮或冷藏、冷凍魚':'魚'};
  const ICT_FREE = ['積體電路','自動資料處理機及其附屬單元','電腦之零附件','電子零組件(不含積體電路)','手機','交換器及路由器','手機及網通產品之零件','儲存媒體','液晶製平面顯示模組(無驅動器或控制電路)','液晶指示器','半導體設備'];
  const TG_NAMES = ['蔬果','魚類水產','鋼鐵金屬礦產','石油製品','化學品（塑化原料）','木材紙品','紡織品','成衣','橡膠皮革（輪胎）','機械（工具機、電腦）','電機電子','運輸工具（車、自行車）','其他製品（光學）'];
  const G2T = {'活、生鮮或冷藏、冷凍魚':1,'汽油':3,'航空用燃油':3,'柴油':3,'燃料油':3,'丙烯':4,'對－二甲苯':4,'苯乙烯':4,'乙二醇':4,'晶圓(化學品)':4,'丙烯腈-丁二烯-苯乙烯(ABS)共聚合物':4,'橡膠輪胎':8,'鐵或非合金鋼及其製品':2,'不銹鋼及其製品':2,'鋼鐵製螺釘、螺栓及類似製品':2,'造紙及印刷機械':9,'紡織用機械':9,'金屬加工工具機':9,'工具機之零附件':9,'手提工具':9,'塑橡膠加工機':9,'未列名具有特殊功能之機械':9,'滾珠、滾子軸承及傳動軸':9,'電動機及發電機(組)':10,'原電池、原電池組及蓄電池':10,'小客車':11,'機動車輛之零附件':11,'自行車':11,'摩托車、自行車之零附件':11,'飛機及其零件':11,'船舶':11,'偏光板':12,'隱形眼鏡':12,'鏡頭':12};
  const NOTE = '對沒有自貿協定的國家（含台灣）很多商品另加「附加稅」，實際常比這個高';

  const f1 = v => (Math.round(v * 10) / 10).toLocaleString('en-US', {minimumFractionDigits: 1, maximumFractionDigits: 1});
  const amt = v => Math.abs(v) >= 99.95 ? f1(v / 100) + ' 億' : (Math.abs(v) >= 0.005 ? Math.round(v * 100).toLocaleString('en-US') + ' 萬' : '0');
  const pct = (a, b) => b > 0 ? f1(a / b * 100) + '%' : '—';
  const chg = (a, b) => b > 0 ? (a / b - 1) * 100 : null;
  const sgn = v => v == null || !isFinite(v) ? '—' : (v >= 0 ? '+' : '−') + f1(Math.abs(v)) + '%';
  const UP = 'var(--accent-red)', DN = 'var(--accent-green)';      // 台灣習慣：紅漲綠跌
  const colr = v => v == null ? '' : 'color:' + (v >= 0 ? UP : DN);
  const E = s => String(s).replace(/[<&>"]/g, c => ({'<': '&lt;', '&': '&amp;', '>': '&gt;', '"': '&quot;'}[c]));
  const sum = (a) => a.reduce((s, x) => s + (x || 0), 0);
  const ym = s => s.slice(0, 4) + ' 年 ' + (+s.slice(4)) + ' 月';

  let D, mode = 'month', P;
  fetch('/news/import-data/tw_market.json', {cache: 'no-store'}).then(r => r.ok ? r.json() : null).then(d => {
    if (!d || !d.months) { box.innerHTML = '<p class="pending">經貿解析資料還沒產生（雲端下次更新後就會出現）。</p>'; return; }
    D = d; P = d.months[d.months.length - 1]; render();
  }).catch(() => { box.innerHTML = '<p class="pending">經貿解析資料讀取失敗。</p>'; });

  function ids() {
    const M = D.months, y = P.slice(0, 4);
    if (mode === 'month') return [M.indexOf(P)];
    if (mode === 'ytd') return M.map((m, i) => [m, i]).filter(([m]) => m.startsWith(y) && m <= P).map(x => x[1]);
    return M.map((m, i) => [m, i]).filter(([m]) => m.startsWith(y)).map(x => x[1]);
  }
  function label() {
    const y = P.slice(0, 4), m = +P.slice(5);
    if (mode === 'month') return y + ' 年 ' + m + ' 月';
    if (mode === 'ytd') return y + ' 年 ' + (m === 1 ? '1 月' : '1–' + m + ' 月');
    const last = D.months.filter(x => x.startsWith(y)).pop(); const mx = +last.slice(5);
    return y + ' 年' + (mx < 12 ? '（1–' + mx + ' 月）' : '');
  }
  const prevOf = I => I.map(i => D.months[i]).map(m => (+m.slice(0, 4) - 1) + m.slice(4)).map(m => D.months.indexOf(m)).filter(i => i >= 0);

  function tariff(I) {
    const t = D.tariff || {}, rates = t.rates || [], avg = t.avg || 7;
    const tr = D.markets.indexOf(NAME);
    const tot = sum(I.map(i => D.mv[i][tr]));
    const gv = g => { const k = D.goods.indexOf(g); return k < 0 ? 0 : sum(I.map(i => D.gv[i][k])); };
    const ict = sum(ICT_FREE.map(gv));
    const groups = TG_NAMES.map((nm, k) => ({nm, rate: rates[k], v: 0}));
    Object.entries(G2T).forEach(([g, k]) => { const v = gv(g); if (v > 0) groups[k].v += v; });
    const known = sum(groups.map(g => g.v)), rest = Math.max(0, tot - ict - known);
    const est = sum(groups.map(g => g.rate != null ? g.v * g.rate / 100 : 0)) + rest * avg / 100;
    const hi = groups.filter(g => g.v > 0 && g.rate != null).sort((a, b) => b.rate - a.rate)[0];
    return {avg, tot, ict, taxable: Math.max(0, tot - ict), est, groups, hi, max: Math.max(avg, hi ? hi.rate : 0), checked: t.checked};
  }

  function render() {
    const I = ids(), PI = prevOf(I), M = D.months, tr = D.markets.indexOf(NAME);
    const ex = sum(I.map(i => D.mv[i][tr])), exP = sum(PI.map(i => D.mv[i][tr]));
    const totAll = sum(I.map(i => D.total[i])) || 1;
    const rank = D.markets.map((n, k) => ({n, v: sum(I.map(i => D.mv[i][k]))})).sort((a, b) => b.v - a.v).findIndex(r => r.n === NAME) + 1;
    let im = null, imP = null;
    if (D.imports) { const pos = m => D.imports.months.indexOf(m); const c = I.map(i => pos(M[i])), p = PI.map(i => pos(M[i]));
      if (c.every(k => k >= 0)) im = sum(c.map(k => D.imports.values[k])); if (p.length && p.every(k => k >= 0)) imP = sum(p.map(k => D.imports.values[k])); }
    const ct = D.comtrade, tw = ct && ct.rows.find(r => r.code === 490), top1 = ct && ct.rows.find(r => r.rank === 1);
    const twShareP = tw && ct.worldPrev > 0 ? tw.prev / ct.worldPrev * 100 : null;
    const gs = D.goods.map((g, k) => ({g, v: sum(I.map(i => D.gv[i][k])), p: sum(PI.map(i => D.gv[i][k]))})).filter(d => d.g !== '總計' && !CHILD.has(d.g));
    const big = gs.filter(d => d.p >= 1 || d.v >= 1);
    const ups = big.filter(d => d.v > d.p).sort((a, b) => (b.v - b.p) - (a.v - a.p)).slice(0, 3);
    const downs = big.filter(d => d.v < d.p).sort((a, b) => (a.v - a.p) - (b.v - b.p)).slice(0, 3);
    const yr = String(new Date().getFullYear()), mac = D.macro, fx = D.fx;
    const fxUsd = fx && fx.ago ? (fx.now / fx.ago - 1) * 100 : null;
    const T = tariff(I);

    const li = [];
    li.push('台灣賣到' + NAME + ' <b>' + amt(ex) + '美元</b>，<span style="' + colr(chg(ex, exP)) + '">比去年同期 ' + sgn(chg(ex, exP)) + '</span>；是台灣第 <b>' + rank + '</b> 大出口市場（占 ' + pct(ex, totAll) + '）。');
    if (im != null) li.push('台灣從' + NAME + '買 ' + amt(im) + '美元，台灣' + (ex >= im ? '<b>賺</b>（順差）' : '<b>賠</b>（逆差）') + ' ' + amt(Math.abs(ex - im)) + '美元。');
    if (tw) li.push(NAME + '從世界各國進口的東西裡，台灣排 <b>第 ' + tw.rank + ' 名</b>，占 ' + f1(tw.share) + '%' + (twShareP != null ? '（去年同期 ' + f1(twShareP) + '%，' + (tw.share >= twShareP ? '<span style="color:' + UP + '">市占變大</span>' : '<span style="color:' + DN + '">市占變小</span>') + '）' : '') + (top1 && top1.code !== 490 ? '；第一名是 ' + E(top1.name) + '（' + f1(top1.share) + '%）' : '') + '。<span class="twtr-note">（當地海關 ' + ym(ct.from) + '–' + (+ct.to.slice(4)) + ' 月）</span>');
    if (ups.length) li.push('<span style="color:' + UP + '">機會</span>：成長最多的是 ' + ups.map(d => '<b>' + E(TOPSHORT[d.g] || d.g) + '</b>（多 ' + amt(d.v - d.p) + '）').join('、') + '。');
    if (downs.length) li.push('<span style="color:' + DN + '">警訊</span>：掉最多的是 ' + downs.map(d => '<b>' + E(TOPSHORT[d.g] || d.g) + '</b>（少 ' + amt(d.p - d.v) + '）').join('、') + '。');
    const risk = ['台灣貨最高關稅 ' + f1(T.max) + '%'];
    if (mac && mac.cpi && mac.cpi[yr] != null) risk.push('通膨 ' + f1(mac.cpi[yr]) + '%');
    if (fxUsd != null && Math.abs(fxUsd) >= 3) risk.push('當地貨幣一年' + (fxUsd > 0 ? '<b>貶值</b> ' : '升值 ') + f1(Math.abs(fxUsd)) + '%' + (fxUsd > 0 ? '（台灣貨在當地變貴）' : ''));
    if (mac && mac.gdp && mac.gdp[yr] != null) risk.push('經濟成長 ' + f1(mac.gdp[yr]) + '%');
    li.push('門檻與風險：' + risk.join('；') + '。');

    const opts = M.slice().reverse().map(m => '<option value="' + m + '"' + (m === P ? ' selected' : '') + '>' + m.slice(0, 4) + ' 年 ' + (+m.slice(5)) + ' 月</option>').join('');
    const seg = [['month', '單月'], ['ytd', '今年累計'], ['year', '全年']].map(([k, t]) => '<button type="button" data-mode="' + k + '" class="twtr-seg' + (mode === k ? ' on' : '') + '">' + t + '</button>').join('');
    const rows = T.groups.filter(g => g.rate != null).sort((a, b) => b.rate - a.rate || b.v - a.v)
      .map(g => '<tr' + (g.v > 0 ? ' class="has"' : '') + '><td>' + g.nm + '</td><td class="r">' + f1(g.rate) + '%</td><td class="m">' + (g.v > 0 ? '台灣賣 ' + amt(g.v) : '') + '</td></tr>').join('');

    box.innerHTML =
      '<h3 class="twtr-h">📊 ' + NAME + ' 經貿解析</h3>' +
      '<div class="twtr-bar"><span>看：</span>' + seg + '<span>　' + (mode === 'year' ? '年份（選該年任一月）' : '月份') + '：</span><select class="twtr-sel">' + opts + '</select><span class="twtr-note">→ ' + label() + '，跟去年同期比</span></div>' +
      '<div class="twtr-sum"><b class="twtr-k">重點</b><ul>' + li.map(x => '<li>' + x + '</li>').join('') + '</ul></div>' +
      '<h3 class="twtr-h2">他們對台灣貨課多少關稅（參考）</h3>' +
      '<div class="twtr-tbox">' +
        (T.hi && T.max >= T.avg + 3 ? '<div class="twtr-row"><span class="tk">台灣貨最高稅率</span><b class="tv">' + f1(T.max) + '%</b><span class="twtr-note">（' + T.hi.nm + '）</span></div>' : '') +
        '<div class="twtr-row"><span class="tk">一般關稅約</span><b class="tv">' + f1(T.avg) + '%</b><span class="twtr-note">（該國對各國平均）</span></div>' +
        '<div class="twtr-row"><span class="tk">電子類（大多免稅）</span><span class="tv2">' + amt(T.ict) + '美元</span><span class="twtr-note">占 ' + pct(T.ict, T.tot) + '</span></div>' +
        '<div class="twtr-row"><span class="tk">其他要課稅的</span><span class="tv2">' + amt(T.taxable) + '美元</span></div>' +
        '<div class="twtr-row big2"><span class="tk">粗估要繳關稅</span><b class="tv">約 ' + amt(T.est) + '美元</b><span class="twtr-note">（各類貨品金額 × 各類稅率加起來）</span></div>' +
        '<details class="twtr-note"><summary>各類貨品稅率（高→低）</summary><table class="twtr-t">' + rows + '</table><div>電腦、伺服器、積體電路、手機、網通、面板等電子資訊產品：多數 0%（資訊科技協定），台灣賣 ' + amt(T.ict) + '。稅率：WTO 2025 年土耳其各類平均。</div></details>' +
      '</div>' +
      '<p class="twtr-note">📌 ' + NOTE + '</p>' +
      '<p class="twtr-note">🗓 資料：財政部（台灣出口、進口，每月）、聯合國 Comtrade（土耳其進口來源）、IMF、匯率公開資料、WTO 關稅' + (T.checked ? '（關稅 ' + T.checked + ' 更新）' : '') + '；整理自「台灣出口」儀表板雲端資料，每次雲端檢查時自動更新。<a href="/news/import.html">看土耳其進口儀表板 →</a></p>';
    box.querySelectorAll('.twtr-seg').forEach(b => b.onclick = () => { mode = b.dataset.mode; render(); });
    box.querySelector('.twtr-sel').onchange = e => { P = e.target.value; render(); };
  }
})();
