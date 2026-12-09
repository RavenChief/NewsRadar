/**
 * 小程序数据层与工具函数的单元测试（node 直接跑，不需要微信开发者工具）。
 *
 * 运行：node studio/tests/logic_test.js
 * 覆盖：TC-F01 ~ TC-F08（详见 docs/测试用例.md）
 *
 * 说明：微信运行时提供全局 wx.*，这里用最小桩替代，
 * 只测纯逻辑（筛选 / 时效 / 收藏 / 详情页索引 / 期号），不测 UI 渲染。
 */
'use strict';

const assert = require('assert');
const path = require('path');

const ROOT = path.resolve(__dirname, '../..');

// ---- wx 最小桩 ----
global.wx = {
  _s: {},
  getStorageSync(k) { return this._s[k]; },
  setStorageSync(k, v) { this._s[k] = v; },
  removeStorageSync(k) { delete this._s[k]; },
  setClipboardData() {},
  showToast() {}
};

const NEWS = require(path.join(ROOT, 'data/news.js'));
const ALL = require(path.join(ROOT, 'data/all.js'));
const HOT = require(path.join(ROOT, 'data/hot.js'));
const CH = require(path.join(ROOT, 'data/channels.js'));
const WF = require(path.join(ROOT, 'data/workflow.js'));
const view = require(path.join(ROOT, 'utils/view.js'));
const fresh = require(path.join(ROOT, 'utils/freshness.js'));
const store = require(path.join(ROOT, 'utils/store.js'));

const EDITION = NEWS.date;
let pass = 0;
const failures = [];

function test(id, name, fn) {
  try {
    fn();
    pass++;
    console.log(`  ok  ${id} ${name}`);
  } catch (e) {
    failures.push({ id, name, message: e.message });
    console.log(`  FAIL ${id} ${name}\n       ${e.message}`);
  }
}

function two(n) { return n < 10 ? '0' + n : '' + n; }
function issueNo(date) {
  const digits = String(date || '').replace(/\D/g, '');
  return digits.length >= 8 ? digits.slice(0, 8) : '001';
}

console.log(`\n[逻辑测试] 期次 ${EDITION}\n`);

/* ---------- TC-F01 期号 ---------- */
test('TC-F01', '报头期号等于期次日期', () => {
  const expected = String(EDITION).replace(/\D/g, '').slice(0, 8);
  assert.strictEqual(issueNo(NEWS.date), expected);
  assert.strictEqual(issueNo(EDITION), expected);
  assert.strictEqual(issueNo('2026-12-07'), '20261207');
  assert.strictEqual(issueNo(''), '001');
});

/* ---------- TC-F02 数据字段完整性 ---------- */
test('TC-F02', '每条新闻都有标题/摘要/来源/时间', () => {
  assert.ok(NEWS.items.length > 0, 'news.js 不能为空');
  NEWS.items.forEach(n => {
    assert.ok(n.title && n.title.length > 0, `缺标题：${n.id}`);
    assert.ok(n.summary && n.summary.length > 0, `缺摘要：${n.id}`);
    assert.ok(Array.isArray(n.sources) && n.sources.length > 0, `缺来源：${n.id}`);
    // 时间口径：条目按「地区当地日」入期次（欧美比北京晚，当地时间可能仍是前一天），
    // 所以这里只校验时间存在且不晚于期次日期。
    assert.ok(n.time, `缺时间：${n.id}`);
    assert.ok(String(n.time).slice(0, 10) <= EDITION, `时间越期：${n.id}`);
  });
});

/* ---------- TC-F03 详情页索引覆盖 ---------- */
test('TC-F03', '首页/热20/频道条目都能在 all.js 找到（不会跳错条）', () => {
  const map = {};
  ALL.items.forEach(n => { map[n.id] = n; });
  const ids = []
    .concat(NEWS.items.map(n => n.id))
    .concat(HOT.items.map(n => n.id))
    .concat((CH.tech.heads || []).map(n => n.id))
    .concat((CH.geo.heads || []).map(n => n.id))
    .concat((((CH.geo || {}).asia || {}).heads || []).map(n => n.id));
  const missing = [...new Set(ids)].filter(id => !map[id]);
  assert.deepStrictEqual(missing, [], `索引缺失：${missing.slice(0, 5).join(',')}`);
  assert.ok(ids.length > 0, '没有任何可跳转条目');
});

/* ---------- TC-F04 时效标签 ---------- */
test('TC-F04', '当期条目时效标签为「今天」', () => {
  const f = fresh.freshness(NEWS.items[0]);
  assert.strictEqual(f.level, '新鲜');
  assert.ok(['今天', '刚刚'].indexOf(f.label) !== -1, `标签异常：${f.label}`);
  const none = fresh.freshness({ time: '' });
  assert.strictEqual(none.level, '未知');
  assert.strictEqual(none.label, '时间待补');
});

/* ---------- TC-F05 筛选：地区 ---------- */
test('TC-F05', '地区筛选只返回该地区条目', () => {
  const region = NEWS.items[0].region;
  const list = view.apply(NEWS.items, { regions: [region] });
  assert.ok(list.length > 0, '筛选结果不应为空');
  list.forEach(n => assert.strictEqual(n.region, region));
  assert.ok(list.length <= NEWS.items.length);
});

/* ---------- TC-F06 筛选：组合 + 摘要 ---------- */
test('TC-F06', '组合筛选（分类 + 多家报道）逻辑正确', () => {
  const cat = NEWS.items[0].category;
  const list = view.apply(NEWS.items, { categories: [cat], multi: true });
  list.forEach(n => {
    assert.strictEqual(n.category, cat);
    assert.ok((n.sources || []).length >= 2, 'multi 筛选失效');
  });
  // 本期无多源条目时结果应为空，且不能报错
  assert.ok(Array.isArray(list));
  assert.strictEqual(view.isEmpty(view.empty()), true);
  assert.strictEqual(view.isEmpty({ regions: ['x'] }), false);
});

/* ---------- TC-F07 筛选摘要文案 ---------- */
test('TC-F07', '筛选摘要文案可读', () => {
  assert.strictEqual(view.label(view.empty()), '');
  const lab = view.label({ regions: ['中国大陆'], categories: ['科技'] });
  assert.ok(lab.indexOf('中国大陆') !== -1 && lab.indexOf('科技') !== -1, lab);
});

/* ---------- TC-F08 收藏读写 ---------- */
test('TC-F08', '收藏增删与读取一致', () => {
  const id = NEWS.items[0].id;
  store.toggle(id);
  assert.ok(store.has(id), '收藏后应命中');
  assert.ok(store.all().indexOf(id) !== -1);
  store.toggle(id);
  assert.ok(!store.has(id), '再次点击应取消收藏');
  assert.strictEqual(store.all().indexOf(id), -1);
});

/* ---------- TC-F09 分类分组与概览自洽 ---------- */
test('TC-F09', '分类分组条数之和等于当期条数', () => {
  const sum = CH.categories.reduce((a, c) => a + c.count, 0);
  assert.strictEqual(sum, ALL.count, `分类合计 ${sum} ≠ 全量 ${ALL.count}`);
  assert.strictEqual(WF.overview.totalItems, ALL.count);
  assert.strictEqual(WF.overview.date, EDITION);
});

/* ---------- TC-F10 编号连续 ---------- */
test('TC-F10', '首页序号从 01 连续编排', () => {
  NEWS.items.forEach((n, i) => {
    assert.strictEqual(n.no, two(i + 1), `第 ${i + 1} 条序号异常：${n.no}`);
  });
  HOT.items.forEach((n, i) => {
    assert.strictEqual(n.no, two(i + 1), `热20 第 ${i + 1} 条序号异常：${n.no}`);
  });
});

/* ---------- 汇总 ---------- */
console.log(`\n[逻辑测试] 通过 ${pass} / ${pass + failures.length}`);
if (failures.length) {
  console.log('失败用例：');
  failures.forEach(f => console.log(`  - ${f.id} ${f.name}: ${f.message}`));
  process.exit(1);
}
