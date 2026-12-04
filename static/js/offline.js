/* StockMaster offline-first POS: cached catalogue + durable pending-sale queue. */
(() => {
  const DB_NAME = 'stockmaster-offline-v1', DB_VERSION = 1;
  let businessId = document.body.dataset.businessId || '';
  let businessName = document.body.dataset.businessName || 'StockMaster Business';
  let cashierName = document.body.dataset.cashierName || 'Cashier';
  const money = n => 'KSh ' + Number(n || 0).toLocaleString('en-KE', {minimumFractionDigits:2, maximumFractionDigits:2});
  let idb;
  function openDB() {
    if (idb) return idb;
    idb = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const d = req.result;
        if (!d.objectStoreNames.contains('catalog')) d.createObjectStore('catalog', {keyPath:'businessId'});
        if (!d.objectStoreNames.contains('pending')) { const s=d.createObjectStore('pending',{keyPath:'clientSaleId'}); s.createIndex('businessId','businessId'); }
        if (!d.objectStoreNames.contains('receipts')) d.createObjectStore('receipts',{keyPath:'clientSaleId'});
      };
      req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
    });
    return idb;
  }
  async function store(name, mode, action) {
    const d=await openDB(); return new Promise((resolve,reject)=>{ const tx=d.transaction(name,mode); const req=action(tx.objectStore(name)); req.onsuccess=()=>resolve(req.result); req.onerror=()=>reject(req.error); });
  }
  const get = (s,k)=>store(s,'readonly',o=>o.get(k));
  const put = (s,v)=>store(s,'readwrite',o=>o.put(v));
  const all = s=>store(s,'readonly',o=>o.getAll());
  const del = (s,k)=>store(s,'readwrite',o=>o.delete(k));

  function status(text, state='info') {
    let el=document.getElementById('offlineStatus');
    if(!el){ el=document.createElement('div'); el.id='offlineStatus'; el.className='offline-status'; document.querySelector('.content')?.prepend(el) || document.body.prepend(el); }
    el.className='offline-status '+state; el.textContent=text;
  }
  async function refreshStatus() {
    const queued=(await all('pending')).filter(x=>String(x.businessId)===String(businessId));
    const conflicts=queued.filter(x=>x.status==='needs_attention').length;
    if(!navigator.onLine) status(`OFFLINE MODE · ${queued.length} sale(s) waiting to sync${conflicts?` · ${conflicts} need attention`:''}`,'offline');
    else if(queued.length) status(`ONLINE · ${queued.length} sale(s) waiting to sync${conflicts?` · ${conflicts} need attention`:''}`,'pending');
    else status('ONLINE · All sales synchronized','online');
    const count=document.getElementById('offlinePendingCount'); if(count) count.textContent=queued.length;
  }
  function capturePageCatalog() {
    const grid=document.getElementById('posProductGrid'); if(!grid) return;
    const cards=[...grid.querySelectorAll('.pos-product-card')]; if(!cards.length) return;
    const products=cards.map(c=>({id:Number(c.dataset.id),name:c.dataset.name,price:Number(c.dataset.price),cost:Number(c.dataset.cost||0),stock:Number(c.dataset.stock||0)}));
    put('catalog',{businessId:String(businessId),businessName,cashierName,products,updatedAt:new Date().toISOString()}).catch(()=>{});
  }
  async function refreshCatalogFromServer() {
    if(!navigator.onLine) return;
    try { const r=await fetch('/api/offline-data',{headers:{'Accept':'application/json'}}); if(!r.ok) return; const data=await r.json(); await put('catalog',{businessId:String(data.business_id),businessName:data.business.name,cashierName:data.cashier,products:data.products,updatedAt:new Date().toISOString()}); }
    catch(e) { /* keep last known catalogue */ }
  }
  async function syncPendingSales() {
    if(!navigator.onLine) return;
    const queue=(await all('pending')).filter(x=>String(x.businessId)===String(businessId));
    for(const sale of queue) {
      if(sale.status==='needs_attention') continue;
      try {
        const response=await fetch('/api/offline-sales',{method:'POST',headers:{'Content-Type':'application/json','Accept':'application/json'},body:JSON.stringify({client_sale_id:sale.clientSaleId,items:sale.items.map(i=>({product_id:i.id,quantity:i.quantity})),payment_method:sale.paymentMethod})});
        const result=await response.json();
        if(response.status===409) { sale.status='needs_attention'; sale.message=result.error||'Stock changed on the server. Review this sale.'; await put('pending',sale); continue; }
        if(!response.ok) { sale.status='needs_attention'; sale.message=result.error||'Could not synchronize this sale.'; await put('pending',sale); continue; }
        sale.status='synced'; sale.server=result; sale.syncedAt=new Date().toISOString(); await put('receipts',sale); await del('pending',sale.clientSaleId);
        if(result.products) { const cat=await get('catalog',String(businessId)); if(cat){cat.products=result.products; await put('catalog',cat);} }
      } catch(e) { break; }
    }
    await refreshStatus();
  }

  function showOfflineReceipt(sale, serverRef='PENDING SYNC') {
    let panel=document.getElementById('offlineReceipt');
    if(!panel){ panel=document.createElement('section'); panel.id='offlineReceipt'; panel.className='panel offline-receipt'; document.querySelector('.content')?.append(panel) || document.body.append(panel); }
    const rows=sale.items.map(i=>`<tr><td>${escapeHtml(i.name)}</td><td>${i.quantity}</td><td>${money(i.price)}</td><td>${money(i.quantity*i.price)}</td></tr>`).join('');
    const total=sale.items.reduce((a,i)=>a+i.quantity*i.price,0);
    panel.innerHTML=`<div class="receipt-print"><h2>${escapeHtml(sale.businessName||businessName)}</h2><p>OFFLINE SALE RECEIPT</p><p>Receipt: ${escapeHtml(serverRef)}</p><p>Date: ${new Date(sale.createdAt).toLocaleString()}</p><p>Cashier: ${escapeHtml(sale.cashierName||cashierName)}</p><p>Payment: ${escapeHtml(sale.paymentMethod)}</p><hr><table><thead><tr><th>Item</th><th>Qty</th><th>Price</th><th>Total</th></tr></thead><tbody>${rows}</tbody></table><hr><h3>Grand total: ${money(total)}</h3><p>Thank you for shopping with us.</p><p class="offline-watermark">${serverRef==='PENDING SYNC'?'PENDING SERVER SYNC':'SYNCHRONIZED'}</p></div><button type="button" class="button primary" id="printOfflineReceipt">Print receipt</button><button type="button" class="button secondary" id="closeOfflineReceipt">Close</button>`;
    panel.hidden=false;
    panel.querySelector('#printOfflineReceipt').onclick=()=>window.print();
    panel.querySelector('#closeOfflineReceipt').onclick=()=>{panel.hidden=true;};
    panel.scrollIntoView({behavior:'smooth',block:'start'});
  }
  function escapeHtml(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

  async function setupOfflineFallback() {
    const grid=document.getElementById('posProductGrid'); if(!grid || grid.children.length) return;
    const cat=await get('catalog',String(businessId)); if(!cat) { grid.innerHTML='<p>No saved product catalogue. Connect to the internet and open Record Sale once to prepare offline mode.</p>'; return; }
    cat.products.forEach(p=>{const b=document.createElement('button');b.type='button';b.className='pos-product-card';b.dataset.id=p.id;b.dataset.name=p.name;b.dataset.price=p.price;b.dataset.cost=p.cost;b.dataset.stock=p.stock;b.disabled=p.stock<1;b.innerHTML=`<span class="pos-product-icon">${escapeHtml(p.name.slice(0,1).toUpperCase())}</span><strong>${escapeHtml(p.name)}</strong><span class="pos-product-price">${money(p.price)}</span><small>${p.stock} in stock (last synced)</small>`;grid.append(b);});
    document.body.dataset.businessName=cat.businessName; document.body.dataset.cashierName=cat.cashierName;
  }

  document.addEventListener('DOMContentLoaded', async()=>{
    if('serviceWorker' in navigator) navigator.serviceWorker.register('/service-worker.js').catch(()=>{});
    // Logout is deliberately left to the normal browser link navigation.
    // Authentication must never depend on IndexedDB, JavaScript, or the service worker.
    if(!businessId){const saved=await all('catalog');const latest=saved.sort((a,b)=>String(b.updatedAt).localeCompare(String(a.updatedAt)))[0];if(latest){businessId=String(latest.businessId);businessName=latest.businessName;cashierName=latest.cashierName;document.body.dataset.businessId=businessId;}}
    capturePageCatalog(); await refreshCatalogFromServer(); await setupOfflineFallback(); await refreshStatus(); await syncPendingSales();
    window.addEventListener('online',async()=>{await refreshCatalogFromServer();await syncPendingSales();});
    window.addEventListener('offline',refreshStatus);
    const form=document.getElementById('posSaleForm');
    if(form) form.addEventListener('submit',async event=>{
      if(navigator.onLine) return;
      event.preventDefault();
      const data=JSON.parse(document.getElementById('posCartData')?.value||'[]');
      const payment=document.querySelector('input[name="payment_method"]:checked')?.value;
      if(!data.length||!payment){alert('Add products and choose a payment method.');return;}
      const cat=await get('catalog',String(businessId));
      if(!cat){alert('No offline product catalogue is saved. Connect and open Record Sale once before going offline.');return;}
      const items=[];
      for(const line of data){const p=cat.products.find(x=>Number(x.id)===Number(line.product_id));if(!p||line.quantity>p.stock){alert(`Not enough saved stock for ${p?.name||'a selected product'}. Reconnect to refresh stock.`);return;}items.push({...p,quantity:line.quantity});}
      const sale={clientSaleId:crypto.randomUUID?crypto.randomUUID():`${Date.now()}-${Math.random().toString(16).slice(2)}`,businessId:String(businessId),businessName:cat.businessName,cashierName:cat.cashierName,createdAt:new Date().toISOString(),paymentMethod:payment,items,status:'pending'};
      await put('pending',sale);
      for(const line of items){const p=cat.products.find(x=>x.id===line.id);p.stock-=line.quantity;}
      await put('catalog',cat);
      document.querySelectorAll('#posProductGrid .pos-product-card').forEach(card=>{const p=cat.products.find(x=>Number(x.id)===Number(card.dataset.id));if(p){card.dataset.stock=p.stock;const small=card.querySelector('small');if(small)small.textContent=p.stock>0?`${p.stock} in stock (saved locally)`:'Out of stock';card.disabled=p.stock<1;}});
      document.getElementById('posClearCart')?.click();
      showOfflineReceipt(sale); await refreshStatus();
    });
    if(location.pathname==='/offline-pos') await setupOfflineFallback();
  });
})();
