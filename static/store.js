(function(){
  const code = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '');
  const $ = (id) => document.getElementById(id);
  const state = { shop: null, products: [], cart: {}, filter: 'all', search: '', coupon: '', discount: 0, tab: 'home', product: null, lb: [] };
  const LS_CART = 'shops_cart_' + code;
  const LS_LAST = 'shops_last_order_' + code;

  function lsGet(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  function fmt(n) { const f = Number(n || 0); return Number.isInteger(f) ? String(f) : f.toFixed(2).replace(/0$/, ''); }
  function esc(s) { return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

  function hexRgb(h) {
    h = String(h || '').replace('#', '');
    if (h.length === 3) h = h.split('').map(c => c + c).join('');
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return null;
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  }
  function rgbHex(r, g, b) {
    const c = v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0');
    return '#' + c(r) + c(g) + c(b);
  }
  function mix(hex, pct) {
    const rgb = hexRgb(hex); if (!rgb) return hex;
    return rgbHex(rgb[0] + (255 - rgb[0]) * pct, rgb[1] + (255 - rgb[1]) * pct, rgb[2] + (255 - rgb[2]) * pct);
  }
  function lum(hex) {
    const rgb = hexRgb(hex); if (!rgb) return 0;
    const f = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2]);
  }
  function contrastText(hex) { return lum(hex) > 0.42 ? '#111827' : '#ffffff'; }

  function applyTheme(th) {
    if (!th) return;
    const root = document.documentElement.style;
    const primary = hexRgb(th.primary) ? th.primary : '#0f1b2d';
    const accent = hexRgb(th.accent) ? th.accent : '#c8962e';
    root.setProperty('--ink', primary);
    root.setProperty('--ink2', mix(primary, 0.18));
    root.setProperty('--gold', accent);
    root.setProperty('--gold2', mix(accent, 0.22));
    root.setProperty('--gold-ink', contrastText(accent));
    root.setProperty('--bg', hexRgb(th.bg) ? th.bg : '#f5f6f8');
    const mt = document.querySelector('meta[name="theme-color"]');
    if (mt) mt.setAttribute('content', hexRgb(th.bg) ? th.bg : '#ffffff');
    const ann = $('announce');
    if (ann) ann.style.color = contrastText(accent);
  }

  state.cart = lsGet(LS_CART, {});

  async function load() {
    try {
      const r = await fetch('/api/shop/' + encodeURIComponent(code));
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || 'غير موجود');
      state.shop = j.shop;
      state.products = j.shop.products || [];
      renderShop();
      syncRoute();
    } catch (e) {
      $('shopName').textContent = 'المتجر غير متوفر';
      $('shopMeta').textContent = e.message || '';
      $('main').classList.add('hidden');
      $('closedBox').classList.remove('hidden');
    }
  }

  function renderShop() {
    const s = state.shop;
    document.title = s.name + ' — المتجر';
    applyTheme(s.theme);
    $('shopName').textContent = s.name;
    if (s.logo) {
      $('shopLogo').innerHTML = '<img src="' + esc(s.logo) + '" alt="' + esc(s.name) + '">';
    } else {
      $('shopLogo').textContent = (s.name || 'م').trim().charAt(0);
    }
    const ratingTxt = s.rating && s.rating.count ? ('⭐ ' + Number(s.rating.avg).toFixed(1) + ' (' + s.rating.count + ' تقييم)') : '';
    $('shopMeta').textContent = [ratingTxt, s.category, s.city].filter(Boolean).join(' · ');
    const tg = $('shopTagline');
    if (s.tagline) { tg.textContent = s.tagline; tg.classList.remove('hidden'); } else { tg.classList.add('hidden'); }
    const hrs = $('shopHours');
    if (s.hours) { hrs.textContent = '🕒 ' + s.hours; hrs.classList.remove('hidden'); } else { hrs.classList.add('hidden'); }
    const ann = $('announce');
    if (s.announcement) { ann.textContent = s.announcement; ann.classList.remove('hidden'); } else { ann.classList.add('hidden'); }
    $('productsCount').textContent = s.products.length ? s.products.length + ' منتج' : '';
    if (s.phone && s.show_call !== false) { $('callLink').href = 'tel:' + s.phone; $('callLink').classList.remove('hidden'); }
    else { $('callLink').classList.add('hidden'); }
    const wa = $('waLink');
    if (s.whatsapp) { wa.href = 'https://wa.me/' + String(s.whatsapp).replace(/\D/g, ''); wa.classList.remove('hidden'); }
    else { wa.classList.add('hidden'); }
    if (s.show_search === false) $('searchWrap').classList.add('hidden');
    if (s.pay_note) $('payNote').textContent = s.pay_note;
    if (!s.open) {
      $('main').classList.add('hidden');
      $('catsView').classList.add('hidden');
      $('cartBar').classList.add('hidden');
      $('tabbar').classList.add('hidden');
      $('closedBox').classList.remove('hidden');
      return;
    }
    $('tabbar').classList.remove('hidden');
    renderChips();
    renderProducts();
    renderCartBar();
    paintTabs();
  }

  function allCats() {
    const out = [];
    ((state.shop && state.shop.cats) || []).forEach(c => { c = String(c || '').trim(); if (c && !out.includes(c)) out.push(c); });
    state.products.forEach(p => { const c = (p.category || '').trim(); if (c && !out.includes(c)) out.push(c); });
    return out;
  }

  function renderChips() {
    const box = $('chips');
    if (state.shop && state.shop.show_categories === false) { box.innerHTML = ''; return; }
    const cats = allCats().filter(c => state.products.some(p => (p.category || '').trim() === c));
    if (!cats.length) { box.innerHTML = ''; return; }
    box.innerHTML = '<button class="chip' + (state.filter === 'all' ? ' active' : '') + '" data-cat="all">الكل</button>' +
      cats.map(c => '<button class="chip' + (state.filter === c ? ' active' : '') + '" data-cat="' + esc(c) + '">' + esc(c) + '</button>').join('');
    box.querySelectorAll('.chip').forEach(ch => ch.onclick = () => { state.filter = ch.dataset.cat; renderChips(); renderProducts(); });
  }

  function visibleProducts() {
    return state.products.filter(p => {
      if (state.filter !== 'all' && p.category !== state.filter) return false;
      if (state.search && !(p.name + ' ' + p.description).toLowerCase().includes(state.search.toLowerCase())) return false;
      return true;
    });
  }

  function renderProducts() {
    const list = visibleProducts();
    $('empty').classList.toggle('hidden', list.length > 0);
    $('products').innerHTML = list.map(p => {
      const qty = state.cart[p.id] || 0;
      const img = '<button class="card-media" type="button" data-open="' + p.id + '" aria-label="' + esc(p.name) + '">' +
        (p.photo ? '<img class="card-img" loading="lazy" src="' + esc(p.photo) + '" alt="' + esc(p.name) + '">' : '<div class="card-img ph">🛍️</div>') + '</button>';
      const ctrl = qty > 0
        ? '<div class="stepper"><button data-dec="' + p.id + '">−</button><b>' + qty + '</b><button data-inc="' + p.id + '">+</button></div>'
        : '<button class="add" data-inc="' + p.id + '">+</button>';
      return '<article class="card">' + img + '<div class="card-body"><div class="card-name" data-open="' + p.id + '" role="button" tabindex="0">' + esc(p.name) + '</div>' +
        (p.description ? '<div class="card-desc">' + esc(p.description) + '</div>' : '') +
        '<div class="card-foot"><div class="price">' + fmt(p.price) + ' <small>ريال</small></div>' + ctrl + '</div></div></article>';
    }).join('');
    $('products').querySelectorAll('[data-inc]').forEach(b => b.onclick = () => changeQty(+b.dataset.inc, 1));
    $('products').querySelectorAll('[data-dec]').forEach(b => b.onclick = () => changeQty(+b.dataset.dec, -1));
    $('products').querySelectorAll('[data-open]').forEach(b => b.onclick = (e) => { e.preventDefault(); openProduct(+b.dataset.open); });
  }

  function changeQty(id, d) {
    let q = (state.cart[id] || 0) + d;
    if (q <= 0) delete state.cart[id]; else state.cart[id] = Math.min(99, q);
    lsSet(LS_CART, state.cart);
    renderProducts();
    renderCartBar();
    if (state.tab === 'product' && state.product) renderProductBar();
    if (state.coupon) applyCoupon(true);
  }

  function cartLines() {
    return Object.keys(state.cart).map(id => {
      const p = state.products.find(x => x.id === +id);
      if (!p) return null;
      const qty = state.cart[id];
      return { id: p.id, name: p.name, price: p.price, qty: qty };
    }).filter(Boolean);
  }
  function cartTotals() {
    const lines = cartLines();
    const count = lines.reduce((a, l) => a + l.qty, 0);
    const subtotal = lines.reduce((a, l) => a + l.qty * l.price, 0);
    const s = state.shop || {};
    const fee = count > 0 ? Number(s.delivery_fee || 0) : 0;
    const discount = Math.min(Number(state.discount || 0), subtotal);
    const total = subtotal - discount + fee;
    return { lines, count, subtotal, fee, discount, total };
  }

  function renderCartBar() {
    const { count, total } = cartTotals();
    $('cartBar').classList.toggle('hidden', count === 0 || state.tab === 'product');
    $('cartCount').textContent = count;
    $('cartTotal').textContent = fmt(total);
    const badge = $('tabCartBadge');
    if (badge) { badge.textContent = count; badge.classList.toggle('hidden', count === 0); }
  }

  let toastTimer = null;
  function toast(text) {
    const el = $('toast');
    if (!el) return;
    el.textContent = text;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
  }

  function paintTabs() {
    const tabs = [...document.querySelectorAll('#tabbar .tab')];
    let idx = tabs.findIndex(b => b.dataset.tab === state.tab);
    if (idx < 0) idx = 0;
    tabs.forEach(b => b.classList.toggle('active', b.dataset.tab === state.tab));
    const ind = $('navInd');
    if (ind) ind.style.transform = 'translateX(' + (-idx * 100) + '%)';
  }

  function renderCats() {
    const grid = $('catsGrid');
    const cats = allCats().map(name => ({ name: name, count: 0, img: '' }));
    state.products.forEach(p => {
      const c = (p.category || '').trim();
      if (!c) return;
      const f = cats.find(x => x.name === c);
      if (!f) return;
      f.count++;
      if (!f.img && p.photo) f.img = p.photo;
    });
    $('catsEmpty').classList.toggle('hidden', cats.length > 0);
    $('catsCountTxt').textContent = cats.length ? cats.length + ' قسم' : '';
    grid.innerHTML = cats.map(c =>
      '<button class="cat-card" data-cat="' + esc(c.name) + '" type="button">' +
        (c.img ? '<img loading="lazy" src="' + esc(c.img) + '" alt="' + esc(c.name) + '">' : '<span class="cat-ph">🗂</span>') +
        '<span class="cat-name">' + esc(c.name) + '</span><span class="cat-count">' + (c.count ? c.count + ' منتج' : 'قريباً') + '</span>' +
      '</button>').join('');
    grid.querySelectorAll('.cat-card').forEach(b => b.onclick = () => {
      state.filter = b.dataset.cat;
      renderChips(); renderProducts(); setTab('home');
      const chips = $('chips');
      if (chips && chips.scrollIntoView) chips.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  function setTab(tab) {
    if (tab === 'cart') {
      if (!cartLines().length) { toast('السلة فاضية، أضف منتجات أولاً'); return; }
      renderCartSheet(); openSheet('cartSheet'); return;
    }
    if (tab === 'ai') { if (window.openAssistant) window.openAssistant(); return; }
    if (tab === 'orders') {
      const last = lsGet(LS_LAST, null);
      if (!last) { toast('ما عندك طلب محفوظ على هذا الجهاز'); return; }
      clearProductRoute();
      state.tab = 'orders';
      document.body.classList.remove('pv-open');
      $('productView').classList.add('hidden');
      $('tabbar').classList.remove('hidden');
      $('main').classList.add('hidden');
      $('catsView').classList.add('hidden');
      $('cartBar').classList.add('hidden');
      $('successBox').classList.remove('hidden');
      $('orderCode').textContent = last.code;
      $('trackTotal').textContent = 'الإجمالي: ' + fmt(last.total) + ' ريال';
      paintTabs();
      trackOrder();
      window.scrollTo(0, 0);
      return;
    }
    clearProductRoute();
    state.tab = tab;
    state.product = null;
    document.body.classList.remove('pv-open');
    $('productView').classList.add('hidden');
    $('tabbar').classList.remove('hidden');
    $('successBox').classList.add('hidden');
    $('main').classList.toggle('hidden', tab !== 'home');
    $('catsView').classList.toggle('hidden', tab !== 'cats');
    if (tab === 'cats') renderCats();
    renderCartBar();
    paintTabs();
    window.scrollTo(0, 0);
  }
  document.querySelectorAll('#tabbar .tab').forEach(b => b.onclick = () => setTab(b.dataset.tab));

  function openSheet(which) {
    $('overlay').classList.remove('hidden');
    $(which).classList.remove('hidden');
  }
  function closeSheets() {
    $('overlay').classList.add('hidden');
    $('cartSheet').classList.add('hidden');
    $('checkoutSheet').classList.add('hidden');
    if ($('shareSheet')) $('shareSheet').classList.add('hidden');
  }

  function fillCheckoutTotals() {
    const t = cartTotals();
    $('checkSub').textContent = fmt(t.subtotal);
    $('checkDiscLine').classList.toggle('hidden', !(t.discount > 0));
    $('checkDisc').textContent = fmt(t.discount);
    if ($('checkDiscTag')) $('checkDiscTag').textContent = state.coupon || '';
    $('checkFeeLine').classList.toggle('hidden', !(t.fee > 0));
    $('checkFee').textContent = fmt(t.fee);
    $('checkTotal').textContent = fmt(t.total);
    return t;
  }

  function renderCartSheet() {
    const { lines, total, fee, discount } = cartTotals();
    if (!lines.length) { closeSheets(); return; }
    $('cartItems').innerHTML = lines.map(l =>
      '<div class="cart-item"><div class="ci-name">' + esc(l.name) + '<div class="ci-price">' + fmt(l.price) + ' ريال</div></div>' +
      '<div class="stepper"><button data-cdec="' + l.id + '">−</button><b>' + l.qty + '</b><button data-cinc="' + l.id + '">+</button></div></div>'
    ).join('');
    $('cartItems').querySelectorAll('[data-cinc]').forEach(b => b.onclick = () => { changeQty(+b.dataset.cinc, 1); renderCartSheet(); });
    $('cartItems').querySelectorAll('[data-cdec]').forEach(b => b.onclick = () => { changeQty(+b.dataset.cdec, -1); renderCartSheet(); });
    if ($('couponCode')) $('couponCode').value = state.coupon || '';
    $('cartDiscLine').classList.toggle('hidden', !(discount > 0));
    $('cartDisc').textContent = fmt(discount);
    if ($('cartDiscTag')) $('cartDiscTag').textContent = state.coupon || '';
    $('cartFeeLine').classList.toggle('hidden', !(fee > 0));
    $('cartFee').textContent = fmt(fee);
    if ($('cartSheetTotal')) $('cartSheetTotal').textContent = fmt(total);
  }

  function couponMsg(text, ok) {
    const el = $('couponMsg');
    if (!el) return;
    if (!text) { el.classList.add('hidden'); return; }
    el.textContent = text;
    el.className = 'coupon-msg ' + (ok ? 'ok' : 'err');
  }

  async function applyCoupon(silent) {
    const raw = silent ? state.coupon : ($('couponCode').value || '').trim();
    if (!raw) { state.coupon = ''; state.discount = 0; couponMsg('', true); renderCartSheet(); return; }
    const lines = cartLines();
    if (!lines.length) return;
    try {
      const r = await fetch('/api/shop/' + encodeURIComponent(code) + '/coupon', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ coupon: raw, items: lines.map(l => ({ id: l.id, qty: l.qty })) })
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        state.coupon = ''; state.discount = 0;
        couponMsg(j.error || 'كود الخصم غير صحيح', false);
        renderCartSheet(); return;
      }
      state.coupon = j.code; state.discount = Number(j.discount || 0);
      couponMsg('✅ تم تطبيق كوبون ' + j.code + ' — خصم ' + fmt(j.discount) + ' ريال', true);
      renderCartSheet();
    } catch (ex) {
      if (!silent) couponMsg('ما قدرنا نتحقق من الكود، جرب مرة ثانية', false);
    }
  }
  if ($('applyCoupon')) $('applyCoupon').onclick = () => applyCoupon(false);

  $('openCart').onclick = () => { renderCartSheet(); openSheet('cartSheet'); };
  $('goCheckout').onclick = () => { $('cartSheet').classList.add('hidden'); fillCheckoutTotals(); openSheet('checkoutSheet'); };
  $('overlay').onclick = closeSheets;
  document.querySelectorAll('[data-close]').forEach(b => b.onclick = closeSheets);
  $('search').oninput = (e) => { state.search = e.target.value.trim(); if (state.tab !== 'home') setTab('home'); renderProducts(); };

  $('orderForm').onsubmit = async (e) => {
    e.preventDefault();
    const err = $('orderError');
    err.classList.add('hidden');
    const { lines, subtotal } = cartTotals();
    if (!lines.length) { err.textContent = 'السلة فاضية'; err.classList.remove('hidden'); return; }
    const minOrder = Number((state.shop || {}).min_order || 0);
    if (minOrder && subtotal < minOrder) {
      err.textContent = 'الحد الأدنى للطلب ' + fmt(minOrder) + ' ريال. أضف منتجات أكثر.';
      err.classList.remove('hidden');
      return;
    }
    const payload = {
      name: $('cName').value.trim(),
      phone: $('cPhone').value.trim(),
      address: $('cAddress').value.trim(),
      note: $('cNote').value.trim(),
      coupon: state.coupon || '',
      items: lines.map(l => ({ id: l.id, qty: l.qty }))
    };
    const btn = $('submitOrder');
    btn.disabled = true; btn.textContent = 'جاري الإرسال...';
    try {
      const r = await fetch('/api/shop/' + encodeURIComponent(code) + '/order', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
      });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || 'تعذر إرسال الطلب');
      state.cart = {};
      state.coupon = ''; state.discount = 0;
      lsSet(LS_CART, {});
      renderProducts(); renderCartBar(); closeSheets();
      showSuccess(j.code, j.total, 'new');
    } catch (ex) {
      err.textContent = ex.message || 'صار خطأ، جرب مرة ثانية';
      err.classList.remove('hidden');
    } finally {
      btn.disabled = false; btn.textContent = 'إرسال الطلب';
    }
  };

  function showSuccess(orderCode, total, statusLabel) {
    state.tab = 'orders';
    $('main').classList.add('hidden');
    $('catsView').classList.add('hidden');
    $('cartBar').classList.add('hidden');
    $('successBox').classList.remove('hidden');
    paintTabs();
    $('orderCode').textContent = orderCode;
    $('trackStatus').textContent = statusLabel || 'جديد';
    $('trackTotal').textContent = 'الإجمالي: ' + fmt(total) + ' ريال';
    lsSet(LS_LAST, { code: orderCode, total: total });
    window.scrollTo(0, 0);
  }

  const STATUS_LABELS = { new: 'جديد', processing: 'قيد التجهيز', delivered: 'تم التسليم', cancelled: 'ملغي' };

  async function trackOrder() {
    const last = lsGet(LS_LAST, null);
    if (!last) return;
    try {
      const r = await fetch('/api/order/' + encodeURIComponent(last.code));
      const j = await r.json();
      if (r.ok && j.order) {
        $('trackStatus').textContent = STATUS_LABELS[j.order.status] || j.order.status_label;
        $('trackTotal').textContent = 'الإجمالي: ' + fmt(j.order.total) + ' ريال — ' + (j.order.shop_name || '');
        const rb = $('rateBox');
        if (rb) {
          if (j.order.status === 'delivered' && !j.order.rating) rb.classList.remove('hidden');
          else rb.classList.add('hidden');
        }
      }
    } catch (e) {}
  }

  let chosenStars = 0;
  function paintStars(n) {
    document.querySelectorAll('#rateStars button').forEach(b => b.classList.toggle('on', +b.dataset.star <= n));
  }
  document.querySelectorAll('#rateStars button').forEach(b => b.onclick = () => { chosenStars = +b.dataset.star; paintStars(chosenStars); });
  if ($('rateSubmit')) $('rateSubmit').onclick = async () => {
    const last = lsGet(LS_LAST, null);
    if (!last) return;
    if (!chosenStars) { $('rateMsg').textContent = 'اختر عدد النجوم أولاً'; return; }
    try {
      const r = await fetch('/api/order/' + encodeURIComponent(last.code) + '/rate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stars: chosenStars, comment: ($('rateComment').value || '').trim() })
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { $('rateMsg').textContent = j.error || 'ما قدرنا نرسل التقييم'; return; }
      $('rateBox').classList.add('hidden');
      $('trackTotal').textContent = $('trackTotal').textContent + ' ✅ شكراً لتقييمك (' + chosenStars + '★)';
    } catch (ex) { $('rateMsg').textContent = 'صار خطأ، جرب مرة ثانية'; }
  };
  $('trackBtn').onclick = trackOrder;
  $('backShop').onclick = () => setTab('home');

  /* ---------- صفحة المنتج ---------- */
  function storeUrlBase() { return location.origin + '/s/' + encodeURIComponent(code); }
  function productUrl(p) { return storeUrlBase() + '#p/' + p.id; }

  function clearProductRoute() {
    if (/^#p\//.test(location.hash || '')) {
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) {}
    }
  }

  function openProduct(id) {
    const p = state.products.find(x => x.id === +id);
    if (!p) return;
    const h = '#p/' + p.id;
    if (location.hash === h) showProduct(p);
    else location.hash = h;
  }

  function syncRoute() {
    const m = /^#p\/(\d+)/.exec(location.hash || '');
    const p = m ? state.products.find(x => x.id === +m[1]) : null;
    if (p) { showProduct(p); return; }
    if (state.tab === 'product') {
      state.tab = 'home'; state.product = null;
      document.body.classList.remove('pv-open');
      $('productView').classList.add('hidden');
      if (state.shop && state.shop.open) {
        $('tabbar').classList.remove('hidden');
        $('main').classList.remove('hidden');
        renderChips(); renderProducts(); renderCartBar(); paintTabs();
      }
      window.scrollTo(0, 0);
    }
  }
  window.addEventListener('hashchange', syncRoute);

  function showProduct(p) {
    state.tab = 'product';
    state.product = p.id;
    document.body.classList.add('pv-open');
    clearTimeout(toastTimer);
    $('main').classList.add('hidden');
    $('catsView').classList.add('hidden');
    $('successBox').classList.add('hidden');
    $('cartBar').classList.add('hidden');
    $('tabbar').classList.add('hidden');
    closeSheets();
    renderProductView(p);
    $('productView').classList.remove('hidden');
    window.scrollTo(0, 0);
  }

  const ICO_BACK = '<svg viewBox="0 0 24 24"><path d="M5 12h14"/><path d="M13 6l6 6-6 6"/></svg>';
  const ICO_SHARE = '<svg viewBox="0 0 24 24"><circle cx="18" cy="5" r="2.6"/><circle cx="6" cy="12" r="2.6"/><circle cx="18" cy="19" r="2.6"/><path d="M8.3 10.8l7.4-4.4M8.3 13.2l7.4 4.4"/></svg>';

  function pvPhoto(p) { return (p.photo || '').trim(); }

  function renderProductView(p) {
    const qty = state.cart[p.id] || 0;
    const img = pvPhoto(p);
    const cat = (p.category || '').trim();
    $('productView').innerHTML =
      '<div class="pv-top">' +
        '<button class="pv-btn" id="pvBack" type="button" aria-label="رجوع">' + ICO_BACK + '</button>' +
        '<div class="pv-title">تفاصيل المنتج</div>' +
        '<button class="pv-btn" id="pvShare" type="button" aria-label="مشاركة">' + ICO_SHARE + '</button>' +
      '</div>' +
      '<div class="pv-media" id="pvMedia"' + (img ? ' role="button" tabindex="0" aria-label="تكبير الصورة"' : '') + '>' +
        (img ? '<img src="' + esc(img) + '" alt="' + esc(p.name) + '">' + '<span class="pv-zoom"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5L21 21"/><path d="M11 8v6M8 11h6"/></svg></span>' : '<div class="pv-ph">🛍️</div>') +
      '</div>' +
      '<div class="pv-body">' +
        (cat ? '<span class="pv-cat">' + esc(cat) + '</span>' : '') +
        '<h2 class="pv-name">' + esc(p.name) + '</h2>' +
        '<div class="pv-price">' + fmt(p.price) + ' <small>ريال</small></div>' +
        (p.description ? '<div class="pv-desc">' + esc(p.description) + '</div>' : '') +
        (state.shop && state.shop.name ? '<div class="pv-store">من متجر <b>' + esc(state.shop.name) + '</b></div>' : '') +
      '</div>' +
      '<div class="pv-bar" id="pvBar"></div>';
    $('pvBack').onclick = () => {
      if (history.length > 1 && document.referrer && document.referrer.indexOf(location.origin) === 0) history.back();
      else { clearProductRoute(); state.tab = 'home'; state.product = null; document.body.classList.remove('pv-open'); $('productView').classList.add('hidden'); if (state.shop && state.shop.open) { $('tabbar').classList.remove('hidden'); $('main').classList.remove('hidden'); renderProducts(); renderCartBar(); paintTabs(); } window.scrollTo(0, 0); }
    };
    $('pvShare').onclick = () => shareProduct(p);
    const media = $('pvMedia');
    if (img) {
      media.onclick = () => openLightbox([img], 0, p.name);
      media.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openLightbox([img], 0, p.name); } };
    }
    renderProductBar();
  }

  function renderProductBar() {
    const p = state.products.find(x => x.id === state.product);
    const bar = $('pvBar');
    if (!p || !bar) return;
    const qty = state.cart[p.id] || 0;
    if (qty > 0) {
      bar.innerHTML = '<div class="stepper pv-step"><button type="button" data-pdec>−</button><b>' + qty + '</b><button type="button" data-pinc>+</button></div>' +
        '<button class="btn gold pv-cart" type="button" id="pvCart">عرض السلة</button>';
      bar.querySelector('[data-pinc]').onclick = () => changeQty(p.id, 1);
      bar.querySelector('[data-pdec]').onclick = () => changeQty(p.id, -1);
      $('pvCart').onclick = () => { renderCartSheet(); openSheet('cartSheet'); };
    } else {
      bar.innerHTML = '<button class="btn primary pv-add" type="button" id="pvAdd">أضف إلى السلة</button>';
      $('pvAdd').onclick = () => { changeQty(p.id, 1); toast('أُضيف إلى السلة'); };
    }
  }

  async function shareProduct(p) {
    const url = productUrl(p);
    const title = p.name + (state.shop && state.shop.name ? ' — ' + state.shop.name : '');
    if (navigator.share) {
      try { await navigator.share({ title: title, text: title, url: url }); return; }
      catch (e) { if (e && e.name === 'AbortError') return; }
    }
    try { await navigator.clipboard.writeText(url); toast('تم نسخ رابط المنتج'); return; } catch (e) {}
    openShareSheet(url, title);
  }

  function openShareSheet(url, title) {
    if (!$('shareSheet')) return;
    $('shareUrl').value = url;
    $('shareWa').href = 'https://wa.me/?text=' + encodeURIComponent(title + '\n' + url);
    $('overlay').classList.remove('hidden');
    $('shareSheet').classList.remove('hidden');
  }
  if ($('shareCopy')) $('shareCopy').onclick = async () => {
    const inp = $('shareUrl');
    try { await navigator.clipboard.writeText(inp.value); toast('تم نسخ الرابط'); }
    catch (e) { inp.select(); try { document.execCommand('copy'); toast('تم نسخ الرابط'); } catch (x) { toast('انسخ الرابط يدوياً'); } }
  };

  /* ---------- عارض الصور ---------- */
  function openLightbox(imgs, idx, alt) {
    state.lb = imgs || [];
    if (!state.lb.length) return;
    state.lbIdx = Math.max(0, Math.min(idx || 0, state.lb.length - 1));
    $('lightbox').classList.remove('hidden');
    document.body.classList.add('lb-open');
    paintLightbox(alt);
  }
  function paintLightbox(alt) {
    $('lbImg').src = state.lb[state.lbIdx];
    $('lbImg').alt = alt || '';
    const many = state.lb.length > 1;
    $('lbPrev').classList.toggle('hidden', !many);
    $('lbNext').classList.toggle('hidden', !many);
    $('lbCount').textContent = many ? (state.lbIdx + 1) + ' / ' + state.lb.length : '';
  }
  function closeLightbox() {
    $('lightbox').classList.add('hidden');
    document.body.classList.remove('lb-open');
    state.lb = [];
  }
  function lbStep(d) {
    if (state.lb.length < 2) return;
    state.lbIdx = (state.lbIdx + d + state.lb.length) % state.lb.length;
    paintLightbox($('lbImg').alt);
  }
  if ($('lbClose')) $('lbClose').onclick = closeLightbox;
  if ($('lbPrev')) $('lbPrev').onclick = (e) => { e.stopPropagation(); lbStep(-1); };
  if ($('lbNext')) $('lbNext').onclick = (e) => { e.stopPropagation(); lbStep(1); };
  if ($('lightbox')) {
    $('lightbox').onclick = (e) => { if (e.target === $('lightbox') || e.target.classList.contains('lb-stage')) closeLightbox(); };
    let tx = null, ty = null;
    $('lightbox').addEventListener('touchstart', (e) => { const t = e.touches[0]; tx = t.clientX; ty = t.clientY; }, { passive: true });
    $('lightbox').addEventListener('touchend', (e) => {
      if (tx === null) return;
      const t = e.changedTouches[0], dx = t.clientX - tx, dy = t.clientY - ty;
      tx = null;
      if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy)) lbStep(dx > 0 ? 1 : -1);
      else if (dy > 90 && Math.abs(dy) > Math.abs(dx)) closeLightbox();
    }, { passive: true });
    document.addEventListener('keydown', (e) => {
      if ($('lightbox').classList.contains('hidden')) return;
      if (e.key === 'Escape') closeLightbox();
      else if (e.key === 'ArrowLeft') lbStep(1);
      else if (e.key === 'ArrowRight') lbStep(-1);
    });
  }

  load();
})();
