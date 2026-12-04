document.addEventListener('DOMContentLoaded', () => {
  const search = document.getElementById('tableSearch');
  const table = document.getElementById('searchTable');
  if (search && table) search.addEventListener('input', () => {
    const q = search.value.toLowerCase();
    table.querySelectorAll('tbody tr').forEach(row => row.style.display = row.innerText.toLowerCase().includes(q) ? '' : 'none');
  });

  // Searchable, multi-product point of sale.
  const grid = document.getElementById('posProductGrid');
  if (!grid) return;
  const searchBox = document.getElementById('posProductSearch');
  const cartBox = document.getElementById('posCartItems');
  const cartData = document.getElementById('posCartData');
  const countBox = document.getElementById('posCartCount');
  const totalBox = document.getElementById('posGrandTotal');
  const completeButton = document.getElementById('posCompleteSale');
  const noResults = document.getElementById('posNoResults');
  const cart = new Map();
  const money = n => 'KSh ' + Number(n || 0).toLocaleString('en-KE', {minimumFractionDigits:2, maximumFractionDigits:2});
  const productCards = [...grid.querySelectorAll('.pos-product-card')];

  function renderCart() {
    let total = 0, units = 0;
    cartBox.replaceChildren();
    if (!cart.size) {
      const empty = document.createElement('div'); empty.className = 'pos-cart-empty'; empty.textContent = 'Select products to start a sale.'; cartBox.append(empty);
    }
    for (const item of cart.values()) {
      const line = item.price * item.quantity; total += line; units += item.quantity;
      const row = document.createElement('div'); row.className = 'pos-cart-row';
      const info = document.createElement('div'); info.className = 'pos-cart-product';
      const name = document.createElement('strong'); name.textContent = item.name;
      const detail = document.createElement('small'); detail.textContent = `${money(item.price)} each · ${item.stock} in stock`;
      const lineTotal = document.createElement('span'); lineTotal.className = 'pos-line-total'; lineTotal.textContent = money(line);
      info.append(name, detail, lineTotal);
      const controls = document.createElement('div'); controls.className = 'pos-cart-controls';
      const minus = document.createElement('button'); minus.type = 'button'; minus.className = 'pos-qty-btn'; minus.textContent = '−'; minus.setAttribute('aria-label', `Reduce ${item.name}`); minus.dataset.action = 'minus'; minus.dataset.id = item.id;
      const qty = document.createElement('span'); qty.className = 'pos-qty-value'; qty.textContent = item.quantity;
      const plus = document.createElement('button'); plus.type = 'button'; plus.className = 'pos-qty-btn'; plus.textContent = '+'; plus.setAttribute('aria-label', `Add ${item.name}`); plus.dataset.action = 'plus'; plus.dataset.id = item.id; plus.disabled = item.quantity >= item.stock;
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'pos-remove-btn'; remove.textContent = '×'; remove.setAttribute('aria-label', `Remove ${item.name}`); remove.dataset.action = 'remove'; remove.dataset.id = item.id;
      controls.append(minus, qty, plus, remove); row.append(info, controls); cartBox.append(row);
    }
    totalBox.textContent = money(total);
    countBox.textContent = `${units} ${units === 1 ? 'item' : 'items'}`;
    cartData.value = JSON.stringify([...cart.values()].map(item => ({product_id:item.id, quantity:item.quantity})));
    completeButton.disabled = cart.size === 0;
  }

  function addProduct(card) {
    const id = card.dataset.id;
    const item = cart.get(id) || {id, name:card.dataset.name, price:Number(card.dataset.price), stock:Number(card.dataset.stock), quantity:0};
    if (item.quantity < item.stock) { item.quantity += 1; cart.set(id, item); }
    renderCart();
  }

  grid.addEventListener('click', event => {
    const card = event.target.closest('.pos-product-card');
    if (card && !card.disabled) addProduct(card);
  });
  cartBox.addEventListener('click', event => {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const item = cart.get(button.dataset.id);
    if (!item) return;
    if (button.dataset.action === 'plus' && item.quantity < item.stock) item.quantity += 1;
    if (button.dataset.action === 'minus') item.quantity -= 1;
    if (button.dataset.action === 'remove' || item.quantity <= 0) cart.delete(item.id);
    else cart.set(item.id, item);
    renderCart();
  });
  searchBox.addEventListener('input', () => {
    const query = searchBox.value.trim().toLowerCase(); let visible = 0;
    productCards.forEach(card => {
      const match = card.dataset.name.toLowerCase().includes(query);
      card.hidden = !match; if (match) visible += 1;
    });
    noResults.hidden = visible > 0;
  });
  document.getElementById('posClearCart').addEventListener('click', () => { cart.clear(); renderCart(); });
  document.getElementById('posSaleForm').addEventListener('submit', event => {
    if (!cart.size) { event.preventDefault(); alert('Add at least one product before completing the sale.'); }
  });
  renderCart();
});
