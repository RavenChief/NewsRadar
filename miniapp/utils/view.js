/**
 * 视图筛选状态（跨页面共享）
 *
 * 用途：首页「功能键 → 筛选」打开独立的筛选页，选完应用后回到首页，
 *       首页按这份状态过滤列表。状态存在内存 + 本地缓存，无网络、无采信。
 *
 * 字段：
 *   regions     地区名数组（多选，空数组 = 不限）
 *   categories  分类名数组（多选，空数组 = 不限）
 *   sources     来源名数组（多选，命中任一即通过）
 *   fresh       时效等级数组：fresh 新鲜 / mid 稍旧 / stale 过期 / none 缺时间
 *   multi       只看多家报道
 */
const NEWS = require('../data/news.js');
const fresh = require('./freshness.js');

const KEY = 'newsradar_view_v1';

const FRESH_KEYS = [
  { key: 'fresh', label: '新鲜 ≤3天' },
  { key: 'mid', label: '稍旧 4-14天' },
  { key: 'stale', label: '过期 >14天' },
  { key: 'none', label: '缺时间' }
];

function empty() {
  return { regions: [], categories: [], sources: [], fresh: [], multi: false };
}

/** 时效等级 → 筛选键 */
function freshKey(item) {
  const lv = fresh.freshness(item).level;
  if (lv === '新鲜') return 'fresh';
  if (lv === '稍旧') return 'mid';
  if (lv === '过期') return 'stale';
  return 'none';
}

function normalize(f) {
  const out = empty();
  if (!f || typeof f !== 'object') return out;
  ['regions', 'categories', 'sources', 'fresh'].forEach(function (k) {
    if (Array.isArray(f[k])) out[k] = f[k].slice();
  });
  out.multi = !!f.multi;
  return out;
}

function get() {
  try {
    const raw = wx.getStorageSync(KEY);
    return normalize(raw);
  } catch (e) {
    return empty();
  }
}

function set(f) {
  const next = normalize(f);
  try {
    wx.setStorageSync(KEY, next);
  } catch (e) {
    // 存储不可用时静默降级：本次查看仍生效（由调用方持有状态）
  }
  return next;
}

function clear() {
  return set(empty());
}

function isEmpty(f) {
  const x = normalize(f);
  return !x.regions.length && !x.categories.length && !x.sources.length
    && !x.fresh.length && !x.multi;
}

/** 单条是否命中筛选条件 */
function match(item, f) {
  const x = normalize(f);
  if (x.regions.length && x.regions.indexOf(item.region) === -1) return false;
  if (x.categories.length && x.categories.indexOf(item.category) === -1) return false;
  if (x.sources.length) {
    const own = item.sources || [];
    let hit = false;
    for (let i = 0; i < own.length; i++) {
      if (x.sources.indexOf(own[i]) !== -1) { hit = true; break; }
    }
    if (!hit) return false;
  }
  if (x.fresh.length && x.fresh.indexOf(freshKey(item)) === -1) return false;
  if (x.multi && (item.sources || []).length < 2) return false;
  return true;
}

function apply(items, f) {
  return (items || []).filter(function (it) { return match(it, f); });
}

function count(f) {
  return apply(NEWS.items, f).length;
}

/** 人类可读的筛选摘要，如「科技 · 中国大陆 · 新鲜 ≤3天 等 3 项」 */
function label(f) {
  const x = normalize(f);
  const parts = [];
  x.regions.forEach(function (r) { parts.push(r); });
  x.categories.forEach(function (c) { parts.push(c); });
  x.sources.forEach(function (s) { parts.push(s); });
  x.fresh.forEach(function (k) {
    const hit = FRESH_KEYS.filter(function (o) { return o.key === k; })[0];
    if (hit) parts.push(hit.label);
  });
  if (x.multi) parts.push('多家报道');
  if (!parts.length) return '';
  if (parts.length <= 3) return parts.join(' · ');
  return parts.slice(0, 3).join(' · ') + ' 等 ' + parts.length + ' 项';
}

/** 可选项（带条数），来源只取前 24 家，避免筛选页过长 */
function options() {
  const regionMap = {};
  const catMap = {};
  const srcMap = {};
  NEWS.items.forEach(function (n) {
    regionMap[n.region] = (regionMap[n.region] || 0) + 1;
    catMap[n.category] = (catMap[n.category] || 0) + 1;
    (n.sources || []).forEach(function (s) {
      srcMap[s] = (srcMap[s] || 0) + 1;
    });
  });
  const toList = function (map) {
    return Object.keys(map)
      .map(function (k) { return { name: k, count: map[k] }; })
      .sort(function (a, b) { return b.count - a.count; });
  };
  return {
    regions: toList(regionMap),
    categories: toList(catMap),
    sources: toList(srcMap).slice(0, 24),
    freshKeys: FRESH_KEYS
  };
}

module.exports = {
  empty: empty,
  get: get,
  set: set,
  clear: clear,
  isEmpty: isEmpty,
  match: match,
  apply: apply,
  count: count,
  label: label,
  options: options,
  freshKey: freshKey,
  FRESH_KEYS: FRESH_KEYS
};
