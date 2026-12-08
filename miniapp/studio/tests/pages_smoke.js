/**
 * 页面级冒烟：在没有微信开发者工具的情况下，用最小桩跑完 15 个页面的生命周期。
 *
 * 运行：node studio/tests/pages_smoke.js
 *
 * 目的：抓「页面一进去就报错」这类问题（如取 undefined 的属性、数据字段改名后未同步）。
 * 不验证渲染结果，只验证 JS 逻辑能跑通、setData 被正常调用。
 */
'use strict';

const path = require('path');
const ROOT = path.resolve(__dirname, '../..');

/* ---------------- wx 最小桩 ---------------- */
const storage = {};
const calls = { toast: [], navigate: [], switchTab: [], modal: [], clipboard: [], navTitle: [] };

function noop() {}

global.wx = {
  getStorageSync: (k) => storage[k],
  setStorageSync: (k, v) => { storage[k] = v; },
  removeStorageSync: (k) => { delete storage[k]; },
  clearStorageSync: () => { Object.keys(storage).forEach(k => delete storage[k]); },
  showToast: (o) => calls.toast.push(o && o.title),
  showModal: (o) => calls.modal.push(o && o.title),
  navigateTo: (o) => calls.navigate.push(o && o.url),
  redirectTo: (o) => calls.navigate.push(o && o.url),
  switchTab: (o) => calls.switchTab.push(o && o.url),
  navigateBack: noop,
  setNavigationBarTitle: (o) => calls.navTitle.push(o && o.title),
  setNavigationBarColor: noop,
  setClipboardData: (o) => { calls.clipboard.push(o && o.data); if (o && o.success) o.success(); },
  getSystemInfoSync: () => ({ windowWidth: 375, windowHeight: 667, platform: 'devtools' }),
  createSelectorQuery: () => ({
    select: () => ({ boundingClientRect: () => ({ exec: noop }) }),
    selectAll: () => ({ boundingClientRect: () => ({ exec: noop }) }),
    exec: noop
  }),
  getMenuButtonBoundingClientRect: () => ({ top: 24, height: 32 }),
  onWindowResize: noop,
  nextTick: (fn) => fn()
};

/* ---------------- Page 桩 ---------------- */
let captured = null;
global.Page = (opts) => { captured = opts; };
global.App = () => {};
global.getApp = () => ({ globalData: {} });
global.Component = (opts) => { captured = opts; };

const PAGES = [
  'index/index', 'tech/tech', 'geo/geo', 'papers/papers',
  'topics/topics', 'context/context', 'review/review',
  'category/category', 'saved/saved', 'about/about',
  'detail/detail', 'filter/filter', 'compact/compact',
  'gallery/gallery', 'categories/categories'
];

// 各页面需要的 query 参数
const QUERY = {
  'detail/detail': { id: 'c000' },
  'papers/papers': {},
  'category/category': { name: '科技' }
};

const results = [];

function mount(name) {
  captured = null;
  const file = path.join(ROOT, 'pages', name + '.js');
  delete require.cache[require.resolve(file)];
  require(file);
  if (!captured) throw new Error('页面未调用 Page()');

  const inst = Object.assign({}, captured);
  inst.data = JSON.parse(JSON.stringify(captured.data || {}));
  inst.setData = function (patch, cb) {
    Object.assign(this.data, patch || {});
    if (typeof cb === 'function') cb();
  };
  // 页面里可能存在的事件对象构造
  inst.__name = name;
  return inst;
}

function runPage(name) {
  const inst = mount(name);
  const q = QUERY[name] || {};
  if (typeof inst.onLoad === 'function') inst.onLoad(q);
  if (typeof inst.onShow === 'function') inst.onShow();
  return inst;
}

console.log('\n[页面冒烟] 逐个挂载并执行 onLoad / onShow\n');

PAGES.forEach((name) => {
  try {
    const inst = runPage(name);
    const keys = Object.keys(inst.data).length;
    results.push({ name, ok: true, keys });
    console.log(`  ok   ${name.padEnd(22)} data 字段 ${String(keys).padStart(3)} 个`);
  } catch (e) {
    results.push({ name, ok: false, error: e });
    console.log(`  FAIL ${name.padEnd(22)} ${e.message}`);
    if (e.stack) {
      const line = String(e.stack).split('\n').slice(1, 3).join(' | ');
      console.log(`       ${line.trim()}`);
    }
  }
});

/* ---------------- 交互动作冒烟 ---------------- */
console.log('\n[交互冒烟] 调用主要事件处理函数\n');

function act(pageName, fn, event) {
  try {
    const inst = runPage(pageName);
    if (typeof inst[fn] !== 'function') throw new Error(`缺少方法 ${fn}`);
    inst[fn](event || {});
    console.log(`  ok   ${pageName}.${fn}()`);
    return true;
  } catch (e) {
    console.log(`  FAIL ${pageName}.${fn}() → ${e.message}`);
    results.push({ name: `${pageName}.${fn}`, ok: false, error: e });
    return false;
  }
}

act('index/index', 'goTopics');
act('index/index', 'goTech');
act('index/index', 'goGeo');
act('index/index', 'goFilter');
act('index/index', 'goCompact');
act('index/index', 'goGallery');
act('index/index', 'goCategories');
act('index/index', 'goAbout');
act('index/index', 'goDetail', { currentTarget: { dataset: { id: 'c000' } } });
act('index/index', 'toggleSave', { currentTarget: { dataset: { id: 'c000' } } });
act('index/index', 'copyOrigin', { currentTarget: { dataset: { url: 'https://example.com' } } });
act('topics/topics', 'onShow');
act('saved/saved', 'onShow');
act('gallery/gallery', 'onLoad');

/* ---------------- 汇总 ---------------- */
const failed = results.filter(r => !r.ok);
console.log(`\n[页面冒烟] 通过 ${results.length - failed.length} / ${results.length}`);
if (failed.length) {
  console.log('失败：');
  failed.forEach(f => console.log(`  - ${f.name}: ${f.error && f.error.message}`));
  process.exit(1);
}
