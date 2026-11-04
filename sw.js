// 英検チャレンジ Service Worker
// オフラインでも起動・プレイできるように、アプリ本体とアイコンをキャッシュする

const CACHE_VERSION = 'eiken-challenge-v2';
const CACHE_FILES = [
  './',
  './index.html',
  './english_study_app.html',
  './manifest.json',
  './icon-192.png',
  './icon-512.png',
  './apple-touch-icon.png',
  './favicon-32.png'
];

// インストール時：主要ファイルを事前キャッシュ
self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => {
      return Promise.all(
        CACHE_FILES.map((url) =>
          cache.add(url).catch(() => {
            // 個別ファイルの取得失敗は無視して他のキャッシュを続行
          })
        )
      );
    })
  );
});

// 有効化時：古いバージョンのキャッシュを削除
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((names) =>
      Promise.all(
        names
          .filter((name) => name !== CACHE_VERSION)
          .map((name) => caches.delete(name))
      )
    ).then(() => self.clients.claim())
  );
});

// フェッチ時：キャッシュ優先、キャッシュになければネットワーク取得し、成功したらキャッシュに保存
self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  // 聞き流しの音声（MP3）は大きいのでキャッシュせず、ブラウザに直接読ませる
  if (event.request.url.includes('/listening/audio/')) return;

  event.respondWith(
    caches.match(event.request).then((cached) => {
      const networkFetch = fetch(event.request)
        .then((response) => {
          if (response && response.status === 200 && response.type === 'basic') {
            const clone = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(event.request, clone));
          }
          return response;
        })
        .catch(() => cached);
      return cached || networkFetch;
    })
  );
});
