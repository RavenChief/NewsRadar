/**
 * 时效工具：把发布时间转成「多久前」与时效等级。
 * 与后台 studio/index.html 的 freshnessOf 保持同一套阈值：
 *   ≤3 天 = 新鲜，≤14 天 = 稍旧，>14 天 = 过期，缺时间 = 未知。
 */
const FRESH_DAYS = 3;
const STALE_DAYS = 14;

/**
 * 期次基准日（YYYY-MM-DD）。
 * 一旦设定，时效标签以「期次日」为参照，而不是读系统时钟。
 * 原因：小程序是「一天一份报」，同一期次在任何一天打开都必须呈现
 * 一致的时效口径，否则会随现实时间漂移（开发文档 §14 第 12 条同源问题）。
 */
let editionDate = null;

function setEditionDate(d) {
  editionDate = (d && /^\d{4}-\d{2}-\d{2}$/.test(String(d))) ? String(d) : null;
  return editionDate;
}

function getEditionDate() {
  return editionDate;
}

function dayKey(t) {
  if (!t) return null;
  const s = String(t).trim();
  const m = s.match(/^(\d{4}-\d{2}-\d{2})/);
  return m ? m[1] : null;
}

/**
 * 各地区相对北京的小时差。必须与 studio/edition.py 的 REGION_OFFSET 保持一致：
 * 欧美取美东（UTC-5），它是最后进入新一天的市场。
 */
const REGION_OFFSET = {
  '中国大陆': 0,
  '台湾地区': 0,
  '其他华语': 0,
  '日本': 1,
  '欧美': -13
};

/**
 * 某地区在本期次应取的新闻日（纯日期规则，不读系统时钟）。
 * 与 edition.py 的 region_target_date 同口径：欧美比北京晚 13 小时，
 * 北京 D 日出报时欧美当地仍停在 D-1，故欧美当期取 D-1。
 */
function regionTargetDate(region, baseDate) {
  if (!baseDate) return null;
  const offset = Object.prototype.hasOwnProperty.call(REGION_OFFSET, region)
    ? REGION_OFFSET[region] : 0;
  if (offset >= 0) return baseDate;
  const t = Date.parse(baseDate + 'T00:00:00Z');
  if (isNaN(t)) return null;
  return new Date(t - 86400000).toISOString().slice(0, 10);
}

/**
 * 条目的**地区当地**发布日，与 studio/edition.py 的 item_date 同口径。
 * 抓取端对欧美源存 UTC，直接截 time 前 10 位会把当地 12-07 凌晨的稿子
 * 判成 12-06，因此这里先还原绝对时刻，再加「北京时差 + 地区偏移」取日期。
 *   item_date = floor((absoluteMs) / 86400000) 以 (8 + offset) 小时为轴
 */
function itemLocalDate(item) {
  const raw = String((item && item.time) || '').trim();
  if (!raw) return null;
  if (raw.length <= 10) return dayKey(raw);  // 只有日期（URL 反解），无法换算
  const dt = parseTime(raw);
  if (!dt) return dayKey(raw);
  const offset = Object.prototype.hasOwnProperty.call(REGION_OFFSET, String(item.region || ''))
    ? REGION_OFFSET[String(item.region || '')] : 0;
  const local = new Date(dt.getTime() + (8 + offset) * 3600000);
  return local.toISOString().slice(0, 10);
}

/** 条目所属地区的期次日；无地区信息时退回全局期次日 */
function anchorDateFor(item) {
  const base = editionDate;
  if (!base) return null;
  return regionTargetDate(String((item && item.region) || ''), base) || base;
}

/**
 * 自动从派生数据层读取期次日（data/all.js 的 date 字段）。
 * 该字段由 studio/apply_content.py 从 content.json 的 meta.editionDate 生成，
 * 因此时效口径与「一天一份报」的期次真源自动对齐，各页面无需手工传参。
 * 读取失败（后台预览等无该文件的环境）保持 null，回退系统时钟。
 */
function autodetectEditionDate() {
  try {
    const all = require('../data/all.js');
    return dayKey(all && all.date);
  } catch (e) {
    return null;
  }
}

editionDate = autodetectEditionDate();

/** 按天整数差（期次日 - 发布日），无法解析时返回 null */
function dayDiff(baseKey, itemKey) {
  if (!baseKey || !itemKey) return null;
  const b = Date.parse(baseKey + 'T00:00:00Z');
  const i = Date.parse(itemKey + 'T00:00:00Z');
  if (isNaN(b) || isNaN(i)) return null;
  return Math.round((b - i) / 86400000);
}

function parseTime(t) {
  if (!t) return null;
  const s = String(t).trim();
  // 纯日期 YYYY-MM-DD
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return new Date(s + 'T00:00:00Z');
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

/**
 * @returns {{level:string, label:string, ageDays:number|null}}
 */
function freshness(item, opts) {
  const dt = parseTime(item && item.time);
  if (!dt) return { level: '未知', label: '时间待补', ageDays: null };
  const options = opts || {};
  // 优先：期次锚定（整数天差），保证同一期次跨日历日打开结果一致
  const base = dayKey(options.editionDate) || anchorDateFor(item);
  if (base) {
    // 用地区当地日比对，保证与构建期 in_edition 的入选口径完全一致
    const diff = dayDiff(base, itemLocalDate(item) || dayKey(item.time));
    if (diff !== null) {
      if (diff < 0) return { level: '新鲜', label: '刚刚', ageDays: diff };
      if (diff === 0) return { level: '新鲜', label: '今天', ageDays: 0 };
      if (diff <= FRESH_DAYS) return { level: '新鲜', label: diff + ' 天前', ageDays: diff };
      if (diff <= STALE_DAYS) return { level: '稍旧', label: diff + ' 天前', ageDays: diff };
      return { level: '过期', label: diff + ' 天前', ageDays: diff };
    }
  }
  // 兜底：未设期次时沿用系统时钟
  const age = (Date.now() - dt.getTime()) / 86400000;
  if (age < 0) return { level: '新鲜', label: '刚刚', ageDays: age };
  if (age <= FRESH_DAYS) {
    return { level: '新鲜', label: age < 1 ? '今天' : Math.floor(age) + ' 天前', ageDays: age };
  }
  if (age <= STALE_DAYS) {
    return { level: '稍旧', label: Math.floor(age) + ' 天前', ageDays: age };
  }
  return { level: '过期', label: Math.floor(age) + ' 天前', ageDays: age };
}

/** 给数组中的每一条补上 freshness 字段 */
function withFreshness(items, opts) {
  return (items || []).map(function (it) {
    const f = freshness(it, opts);
    return Object.assign({}, it, {
      freshLevel: f.level,
      freshLabel: f.label,
      ageDays: f.ageDays
    });
  });
}

module.exports = {
  FRESH_DAYS: FRESH_DAYS,
  STALE_DAYS: STALE_DAYS,
  parseTime: parseTime,
  setEditionDate: setEditionDate,
  getEditionDate: getEditionDate,
  regionTargetDate: regionTargetDate,
  itemLocalDate: itemLocalDate,
  anchorDateFor: anchorDateFor,
  freshness: freshness,
  withFreshness: withFreshness
};
