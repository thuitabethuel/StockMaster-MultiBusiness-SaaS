const CACHE='stockmaster-shell-v2';
const SHELL=['/static/css/style.css','/static/css/offline.css','/static/js/script.js','/static/js/offline.js','/static/js/offline-pos.js','/static/offline-pos.html'];
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',event=>{
 const req=event.request, url=new URL(req.url);
 if(req.method!=='GET'||url.origin!==location.origin) return;
 if(req.mode==='navigate'){
   event.respondWith(fetch(req).catch(async()=>{
     if(url.pathname==='/sales'||url.pathname==='/offline-pos') return (await caches.match('/static/offline-pos.html'))||new Response('Offline. Reconnect and open StockMaster once to prepare offline sales.',{headers:{'Content-Type':'text/plain'}});
     return new Response('You are offline. Open Record Sale to continue.',{status:503,headers:{'Content-Type':'text/plain'}});
   })); return;
 }
 if(url.pathname.startsWith('/static/')) event.respondWith(caches.match(req).then(cached=>cached||fetch(req).then(response=>{const copy=response.clone();caches.open(CACHE).then(c=>c.put(req,copy));return response;})));
});
