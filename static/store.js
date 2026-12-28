(function(){
  const code = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '');
  const $ = (id) => document.getElementById(id);
  const state = { shop: null, products: [], cart: {}, filter: 'all', search: '' };
  const LS_CART = 'shops_cart_' + code;
  const LS_LAST = 'shops_last_order_' + code;

  function lsGet(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  function fmt(n) { const f = Number(n || 0); return Number.isInteger(f) ? String(f) : f.toFixed(2).replace(/0$/, ''); }
  function esc(s) { return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

  state.cart = lsGet(LS_CART, {});

  async function load() {
    try {
      const r = await fetch('/api/shop/' + encodeURIComponent(code));
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || 'غير موجود');
      state.shop = j.shop;
      state.products = j.shop.products || [];
      renderShop();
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
    $('shopName').textContent = s.name;
    $('shopLogo').textContent = (s.name || 'م').trim().charAt(0);
    $('shopMeta').textContent = [s.category, s.city].filter(Boolean).join(' · ');
    $('productsCount').textContent = s.products.length ? s.products.length + ' منتج' : '';
    if (s.phone) { $('callLink').href = 'tel:' + s.phone; $('callLink').classList.remove('hidden'); }
    if (!s.open) {
      $('main').classList.add('hidden');
      $('cartBar').classList.add('hidden');
      $('closedBox').classList.remove('hidden');
      return;
    }
    renderChips();
    renderProducts();
    renderCartBar();
  }

  function renderChips() {
    const cats = [...new Set(state.products.map(p => p.category).filter(Boolean))];
    const box = $('chips');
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
      const img = p.photo ? '<img class="card-img" loading="lazy" src="' + esc(p.photo) + '" alt="' + esc(p.name) + '">' : '<div class="card-img ph">🛍️</div>';
      const ctrl = qty > 0
        ? '<div class="stepper"><button data-dec="' + p.id + '">−</button><b>' + qty + '</b><button data-inc="' + p.id + '">+</button></div>'
        : '<button class="add" data-inc="' + p.id + '">+</button>';
      return '<article class="card">' + img + '<div class="card-body"><div class="card-name">' + esc(p.name) + '</div>' +
        (p.description ? '<div class="card-desc">' + esc(p.description) + '</div>' : '') +
        '<div class="card-foot"><div class="price">' + fmt(p.price) + ' <small>ريال</small></div>' + ctrl + '</div></div></article>';
    }).join('');
    $('products').querySelectorAll('[data-inc]').forEach(b => b.onclick = () => changeQty(+b.dataset.inc, 1));
    $('products').querySelectorAll('[data-dec]').forEach(b => b.onclick = () => changeQty(+b.dataset.dec, -1));
  }

  function changeQty(id, d) {
    let q = (state.cart[id] || 0) + d;
    if (q <= 0) delete state.cart[id]; else state.cart[id] = Math.min(99, q);
    lsSet(LS_CART, state.cart);
    renderProducts();
    renderCartBar();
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
    const total = lines.reduce((a, l) => a + l.qty * l.price, 0);
    return { lines, count, total };
  }

  function renderCartBar() {
    const { count, total } = cartTotals();
    $('cartBar').classList.toggle('hidden', count === 0);
    $('cartCount').textContent = count;
    $('cartTotal').textContent = fmt(total);
  }

  function openSheet(which) {
    $('overlay').classList.remove('hidden');
    $(which).classList.remove('hidden');
  }
  function closeSheets() {
    $('overlay').classList.add('hidden');
    $('cartSheet').classList.add('hidden');
    $('checkoutSheet').classList.add('hidden');
  }

  function renderCartSheet() {
    const { lines, total } = cartTotals();
    if (!lines.length) { closeSheets(); return; }
    $('cartItems').innerHTML = lines.map(l =>
      '<div class="cart-item"><div class="ci-name">' + esc(l.name) + '<div class="ci-price">' + fmt(l.price) + ' ريال</div></div>' +
      '<div class="stepper"><button data-cdec="' + l.id + '">−</button><b>' + l.qty + '</b><button data-cinc="' + l.id + '">+</button></div></div>'
    ).join('');
    $('cartItems').querySelectorAll('[data-cinc]').forEach(b => b.onclick = () => { changeQty(+b.dataset.cinc, 1); renderCartSheet(); });
    $('cartItems').querySelectorAll('[data-cdec]').forEach(b => b.onclick = () => { changeQty(+b.dataset.cdec, -1); renderCartSheet(); });
    $('checkTotal').textContent = fmt(total);
    if ($('cartSheetTotal')) $('cartSheetTotal').textContent = fmt(total);
  }

  $('openCart').onclick = () => { renderCartSheet(); openSheet('cartSheet'); };
  $('goCheckout').onclick = () => { $('cartSheet').classList.add('hidden'); $('checkTotal').textContent = fmt(cartTotals().total); openSheet('checkoutSheet'); };
  $('overlay').onclick = closeSheets;
  document.querySelectorAll('[data-close]').forEach(b => b.onclick = closeSheets);
  $('search').oninput = (e) => { state.search = e.target.value.trim(); renderProducts(); };

  $('orderForm').onsubmit = async (e) => {
    e.preventDefault();
    const err = $('orderError');
    err.classList.add('hidden');
    const { lines } = cartTotals();
    if (!lines.length) { err.textContent = 'السلة فاضية'; err.classList.remove('hidden'); return; }
    const payload = {
      name: $('cName').value.trim(),
      phone: $('cPhone').value.trim(),
      address: $('cAddress').value.trim(),
      note: $('cNote').value.trim(),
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
    $('main').classList.add('hidden');
    $('cartBar').classList.add('hidden');
    $('successBox').classList.remove('hidden');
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
      }
    } catch (e) {}
  }

  $('trackBtn').onclick = trackOrder;
  $('backShop').onclick = () => {
    $('successBox').classList.add('hidden');
    $('main').classList.remove('hidden');
    renderShop();
  };

  load().then(() => {
    const last = lsGet(LS_LAST, null);
    if (last) { showSuccess(last.code, last.total, 'جديد'); trackOrder(); }
  });
})();
