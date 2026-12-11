/* У додатку (Android) графіки беремо з сайту, у браузері — відносний шлях */
window.DATA_BASE = (window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform())
  ? 'https://yakovlevds.github.io/schedule-lights-cities/' : '';
/* Нативні локальні сповіщення для Android-обгортки (Capacitor). У браузері нічого не робить.
 * Підключати в index.html ПЕРШИМ у <head>:  <script src="native-notify.js"></script>
 * Без Firebase/Google Play Services — підходить для F-Droid. */
(function () {
  const cap = window.Capacitor;
  if (!cap || !cap.isNativePlatform || !cap.isNativePlatform()) return;
  const LN = cap.Plugins && cap.Plugins.LocalNotifications;
  if (!LN) return;

  const LEAD_MIN = 15;                 // за скільки хвилин попереджати
  const CHANNEL = 'outages';
  let perm = 'default';

  // 1) Підміна Notification API: у WebView його немає, тому кнопка 🔔 у PWA сама працює через плагін
  function NativeNotification(title, opts) {
    opts = opts || {};
    LN.schedule({ notifications: [{
      id: 1 + Math.floor(Math.random() * 1e6), title: title, body: opts.body || '',
      channelId: CHANNEL, schedule: { at: new Date(Date.now() + 500) }
    }] }).catch(console.warn);
  }
  Object.defineProperty(NativeNotification, 'permission', { get: () => perm });
  NativeNotification.requestPermission = async () => {
    const r = await LN.requestPermissions();
    perm = r.display === 'granted' ? 'granted' : (r.display === 'denied' ? 'denied' : 'default');
    return perm;
  };
  window.Notification = NativeNotification;

  // 2) Час за Києвом -> epoch
  function kyivOffsetMs(ts) {
    const p = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Kyiv', hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
      .formatToParts(new Date(ts)).reduce((a, x) => (a[x.type] = +x.value, a), {});
    return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - Math.floor(ts / 60000) * 60000;
  }
  function kyivToEpoch(iso, minutes) {
    const [y, m, d] = iso.split('-').map(Number);
    const guess = Date.UTC(y, m - 1, d, 0, minutes);
    let ts = guess - kyivOffsetMs(guess);
    ts = guess - kyivOffsetMs(ts);
    return ts;
  }
  const toMin = s => { const [h, m] = s.split(':').map(Number); return h * 60 + m; };

  // 3) Побудова списку сповіщень з кешу графіка (його кладе index.html у localStorage)
  function build() {
    const city = localStorage.getItem('selected_city') || 'zaporizhzhia';
    const queue = localStorage.getItem('selected_queue') || '1.1';
    const raw = localStorage.getItem('sched_data_v4_' + city);
    if (!raw) return [];
    let data; try { data = JSON.parse(raw); } catch (e) { return []; }
    const lang = localStorage.getItem('selected_lang') || 'uk';
    const T = (typeof translations !== 'undefined' && translations[lang]) || {};
    const soonOff = T.soonOff || 'Світло зникне через {m} хв';
    const soonOn = T.soonOn || 'Світло з’явиться через {m} хв';
    const title = (T.queuePrefix || 'Черга') + ' ' + queue;

    const days = [];
    if (data.dates) {
      days.push([data.dates.today, data.today]);
      if (!data.tomorrow_missing) days.push([data.dates.tomorrow, data.tomorrow]);
    }
    const out = [], now = Date.now();
    for (const [iso, day] of days) {
      if (!iso || !day || !day[queue]) continue;
      for (const it of day[queue]) {
        const start = toMin(it.time.split(' - ')[0]);
        if (start === 0) continue;                       // північ — продовження попереднього дня
        const at = kyivToEpoch(iso, start - LEAD_MIN);
        if (at <= now) continue;
        out.push({
          id: Math.floor(at / 60000) % 2000000000,
          title, body: (it.status === 'off' ? soonOff : soonOn).replace('{m}', LEAD_MIN),
          channelId: CHANNEL, schedule: { at: new Date(at), allowWhileIdle: true }
        });
      }
    }
    return out;
  }

  let lastSig = null;
  async function sync() {
    try {
      const enabled = localStorage.getItem('notify_enabled') === 'true' && perm === 'granted';
      const list = enabled ? build() : [];
      const sig = JSON.stringify(list.map(n => [n.id, n.body, n.title]));
      if (sig === lastSig) return;
      lastSig = sig;
      const pending = await LN.getPending();
      if (pending.notifications.length) await LN.cancel({ notifications: pending.notifications });
      if (list.length) await LN.schedule({ notifications: list });
    } catch (e) { console.warn('native-notify', e); }
  }

  (async function init() {
    try {
      await LN.createChannel({ id: CHANNEL, name: 'Відключення світла', importance: 4, visibility: 1 });
      const r = await LN.checkPermissions();
      perm = r.display === 'granted' ? 'granted' : (r.display === 'denied' ? 'denied' : 'default');
      if (typeof renderPwaButtons === 'function') renderPwaButtons();
    } catch (e) { console.warn('native-notify init', e); }
    sync();
    setInterval(sync, 15000);
    document.addEventListener('visibilitychange', sync);
  })();
})();
