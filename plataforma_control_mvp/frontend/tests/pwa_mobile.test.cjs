const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const read = path => fs.readFileSync(path,'utf8');
const sw=read('public/sw.js');
const ui=read('components/CalendarMobileTools.tsx');
const css=read('app/globals.css');
const calendar=read('components/CalendarWorkspace.tsx');
const manifest=read('app/manifest.ts');
test('PWA: manifest, iconos y registro del service worker',()=>{
  assert.match(manifest,/standalone/);
  assert.match(manifest,/maskable/);
  assert.match(read('components/PWARegister.tsx'),/serviceWorker\.register\('\/sw\.js'/);
  for(const name of ['icon-192.png','icon-512.png','icon-512-maskable.png'])assert.ok(fs.statSync('public/icons/'+name).size>300);
});
test('no se cachean API ni páginas privadas',()=>{
  assert.match(sw,/\/api\/v1\//);
  assert.match(sw,/request\.mode === 'navigate'/);
  assert.match(sw,/fetch\(event\.request\)\.catch/);
  assert.doesNotMatch(sw,/cache\.put\(event\.request/);
});
test('push seguro y solicitud de permiso voluntaria',()=>{
  assert.match(sw,/showNotification/);
  assert.match(sw,/\/calendarios/);
  assert.match(ui,/Notification\.requestPermission\(\)/);
  assert.match(ui,/pushManager\.subscribe/);
  assert.match(ui,/calendar-notification-preferences/);
  assert.match(ui,/calendar-push-subscriptions/);
});
test('calendarios mantienen la interfaz y adaptaciones móviles',()=>{
  assert.match(calendar,/<CalendarMobileTools\/>/);
  assert.match(calendar,/['"]month['"]/);
  assert.match(css,/@media \(max-width:760px\)/);
  assert.match(css,/\.cal-notice-settings/);
});

test('push VAPID usa ArrayBuffer concreto compatible con BufferSource de DOM',()=>{
  assert.match(ui,/function fromBase64Url\(value:string\): ArrayBuffer/);
  assert.match(ui,/const buffer = new ArrayBuffer\(chars\.length\)/);
  assert.match(ui,/applicationServerKey:fromBase64Url\(prefs\.vapid_public_key\)/);
  assert.doesNotMatch(ui,/return bytes;/);
});
