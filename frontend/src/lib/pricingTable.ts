// 비용 단가 표(/pricing) 순수 로직 (v2.30.0, v2.31.0) — 열 이름과 제공사별 열, 셀 포맷, 캐시와 긴 컨텍스트 항목,
// 줄바꿈 단위, 배지 판정, /api/pricing `models`로 비용 계산.
// 정렬과 각주 번호는 백엔드(GET /api/pricing)가 정한다. 여기서는 다시 정렬하거나 번호를 매기지 않는다.

import { parseTimestamp } from "./format";
import type {
  PricingChangeItem, PricingDocConflictNote, PricingFamily, PricingField, PricingModelPrice, PricingNote, PricingPriceFields,
  PricingPromoNote, PricingTier,
} from "./types";

export type PricingTierKey = "cp" | "openai_list" | "global" | "us" | "in_region";

const TIER_TITLES: Record<PricingTierKey, { ko: string; en: string }> = {
  cp: { ko: "Claude Platform on AWS", en: "Claude Platform on AWS" },
  openai_list: { ko: "OpenAI 공식 가격", en: "OpenAI official price" },
  global: { ko: "AWS Bedrock - Global CRIS", en: "AWS Bedrock - Global CRIS" },
  us: { ko: "AWS Bedrock - US CRIS", en: "AWS Bedrock - US CRIS" },
  in_region: { ko: "AWS Bedrock - In Region", en: "AWS Bedrock - In Region" },
};

/** Column title of a price tier (the same words in the Markdown export). */
export function tierLabel(key: PricingTierKey, lang: "ko" | "en"): string {
  return TIER_TITLES[key][lang];
}

/**
 * Price columns of each provider table, in display order. `null` is the Amazon table's blank first column (Nova 2.0 Lite
 * and Ergo 1.0 have no vendor-direct price): its header and cells stay empty so the three tables keep the same column
 * positions.
 */
export const PROVIDER_COLUMNS: Record<PricingFamily["provider"], (PricingTierKey | null)[]> = {
  anthropic: ["cp", "global", "us", "in_region"],
  openai: ["openai_list", "global", "us", "in_region"],
  amazon: [null, "global", "us", "in_region"],
};

const DEFAULT_COLUMNS: (PricingTierKey | null)[] = [null, "global", "us", "in_region"];

/**
 * Price columns of a provider table. A provider the frontend does not know (a newer backend) gets the blank first
 * column and the three AWS Bedrock columns, so its table still lines up with the others instead of breaking the page.
 */
export function columnsFor(provider: string): (PricingTierKey | null)[] {
  return Object.prototype.hasOwnProperty.call(PROVIDER_COLUMNS, provider)
    ? PROVIDER_COLUMNS[provider as PricingFamily["provider"]]
    : DEFAULT_COLUMNS;
}

/** Header lines that never break inside: "AWS Bedrock - Global CRIS" -> ["AWS Bedrock -", "Global CRIS"]. */
export function headerParts(label: string): string[] {
  const at = label.indexOf(" - ");
  return at < 0 ? [label] : [label.slice(0, at + 2), label.slice(at + 3)];
}

/**
 * "$4.00" — two to six decimals, zeros past the second trimmed: 12.5 -> "$12.50", 1.375 -> "$1.375",
 * 0.0825 -> "$0.0825". Official prices have at most six decimals (the backend's PRICE_QUANTUM).
 * Never throws: NaN, ±Infinity and values of 1e21 or more (where toFixed gives "NaN" or exponent notation) are shown
 * as they are ("$NaN", "$1e+21", "$1.5e+30").
 */
export function formatUnitPrice(v: number): string {
  // toFixed switches to exponent notation at 1e21 ("1.5e+30"), which the fraction split below would truncate.
  if (!Number.isFinite(v) || Math.abs(v) >= 1e21) return `$${v}`;
  const [whole, fraction] = v.toFixed(6).split(".");
  return `$${whole}.${fraction.replace(/0+$/, "").padEnd(2, "0")}`;
}

/** "$4.00 / $20.00" (input / output). */
export function formatPricePair(t: { input: number; output: number }): string {
  return `${formatUnitPrice(t.input)} / ${formatUnitPrice(t.output)}`;
}

/** One labelled price of a cache or long-context line: "캐시 읽기" + "$0.20". */
export type PriceItem = { label: string; value: string };

// `!= null` also skips a field an older backend does not send yet (undefined), so the page never shows "$NaN".
function isSet(v: number | null | undefined): v is number {
  return v != null;
}

/** Prompt-caching prices of a cell, only those the source has: read, write (Claude 5-minute), 1h write (Claude). */
export function cacheItems(p: PricingPriceFields, lang: "ko" | "en"): PriceItem[] {
  const labels = lang === "en"
    ? { read: "Cache read", write: "write", write1h: "1h write" }
    : { read: "캐시 읽기", write: "쓰기", write1h: "1시간 쓰기" };
  const items: PriceItem[] = [];
  if (isSet(p.cache_read)) items.push({ label: labels.read, value: formatUnitPrice(p.cache_read) });
  if (isSet(p.cache_write)) items.push({ label: labels.write, value: formatUnitPrice(p.cache_write) });
  if (isSet(p.cache_write_1h)) items.push({ label: labels.write1h, value: formatUnitPrice(p.cache_write_1h) });
  return items;
}

/** GPT long-context prices: the input / output pair first, then its cache read and write. [] without `long`. */
export function longItems(p: PricingPriceFields, lang: "ko" | "en"): PriceItem[] {
  const long = p.long;
  if (!long) return [];
  const labels = lang === "en"
    ? { pair: "Long context", read: "cache read", write: "write" }
    : { pair: "긴 컨텍스트", read: "캐시 읽기", write: "쓰기" };
  const items: PriceItem[] = [{ label: labels.pair, value: formatPricePair(long) }];
  if (isSet(long.cache_read)) items.push({ label: labels.read, value: formatUnitPrice(long.cache_read) });
  if (isSet(long.cache_write)) items.push({ label: labels.write, value: formatUnitPrice(long.cache_write) });
  return items;
}

const CACHE_FIELDS = ["cache_read", "cache_write", "cache_write_1h"] as const;

function sameLong(a: PricingPriceFields["long"] | undefined, b: PricingPriceFields["long"] | undefined): boolean {
  if (!a || !b) return !a && !b;
  return a.input === b.input && a.output === b.output
    && (a.cache_read ?? null) === (b.cache_read ?? null) && (a.cache_write ?? null) === (b.cache_write ?? null);
}

/**
 * Pending badge detail: "새 값 " / "New value " + what the pending row changes — the input / output pair when either
 * differs, then the cache items that differ, then every long-context item when `long` differs. When nothing differs
 * (or only to a missing value), the pair. The items follow "New value" mid-sentence, so EN labels start lower case
 * ("New value cache read $0.50"). Without the cache read, the first cache item gets the cache noun the cell's cache
 * line takes from "캐시 읽기": "새 값 캐시 1시간 쓰기 $17.60", "New value cache write $11.00, 1h write $17.60". The
 * export's Markdown pending text uses the same rule.
 */
export function pendingDetail(tier: PricingTier, lang: "ko" | "en"): string {
  const prefix = lang === "en" ? "New value" : "새 값";
  const next = tier.pending;
  if (!next) return "";
  const phrase = (item: PriceItem) =>
    `${lang === "en" ? item.label.charAt(0).toLowerCase() + item.label.slice(1) : item.label} ${item.value}`;
  const parts: string[] = [];
  if (next.input !== tier.input || next.output !== tier.output) parts.push(formatPricePair(next));
  const changedCache: PricingPriceFields = { ...next, long: null };
  for (const field of CACHE_FIELDS) {
    if ((next[field] ?? null) === (tier[field] ?? null)) changedCache[field] = null;
  }
  const changed = cacheItems(changedCache, lang);
  if (changed.length > 0 && !isSet(changedCache.cache_read)) {
    changed[0] = { ...changed[0], label: `${lang === "en" ? "cache" : "캐시"} ${changed[0].label}` };
  }
  parts.push(...changed.map(phrase));
  if (!sameLong(next.long, tier.long)) parts.push(...longItems(next, lang).map(phrase));
  if (parts.length === 0) parts.push(formatPricePair(next));
  return `${prefix} ${parts.join(", ")}`;
}

/** One run of display text; a `nowrap` run is rendered so a line never breaks inside it. */
export type TextRun = { text: string; nowrap: boolean };

// A price pair ("$4.00 / $20.00") or a hyphen-joined token (region id, ISO date, offer id). Browsers break after a
// hyphen, so "us-east-2" can end up as "us-east-" and "2" without this.
const UNBREAKABLE = /\$\d+(?:\.\d+)? \/ \$\d+(?:\.\d+)?|[A-Za-z0-9.]+(?:-[A-Za-z0-9.]+)+/g;
// Longer tokens stay breakable, so the page's overflow-wrap:anywhere keeps them inside a narrow column.
const MAX_NOWRAP = 32;

/**
 * Splits text into runs so price pairs and hyphen-joined tokens never wrap mid-token. With `glueLast` the final word
 * becomes a `nowrap` run too, so a footnote or "↗" rendered right after it stays on its line.
 */
export function textRuns(text: string, glueLast = false): TextRun[] {
  const runs: TextRun[] = [];
  const pattern = new RegExp(UNBREAKABLE.source, "g");
  let at = 0;
  for (let match = pattern.exec(text); match !== null; match = pattern.exec(text)) {
    if (match[0].length > MAX_NOWRAP) continue;
    if (match.index > at) runs.push({ text: text.slice(at, match.index), nowrap: false });
    runs.push({ text: match[0], nowrap: true });
    at = match.index + match[0].length;
  }
  if (at < text.length) runs.push({ text: text.slice(at), nowrap: false });
  const last = runs[runs.length - 1];
  if (glueLast && last && !last.nowrap) {
    const word = /\S+$/.exec(last.text);
    if (word && word[0].length > MAX_NOWRAP) return runs;
    if (word && word.index > 0) {
      runs.splice(runs.length - 1, 1, { text: last.text.slice(0, word.index), nowrap: false }, { text: word[0], nowrap: true });
    } else if (word) {
      last.nowrap = true;
    }
  }
  return runs;
}

/** UTC calendar date "YYYY-MM-DD" of an API timestamp (offset-less values are UTC), or null. */
export function utcDate(value: string | null | undefined): string | null {
  const timestamp = parseTimestamp(value);
  return timestamp === null ? null : new Date(timestamp).toISOString().slice(0, 10);
}

/**
 * One badge of a price cell. `detail` is shown as text next to the badge, because a `title` tooltip never reaches
 * touch or keyboard users. `ref` is the reference id whose footnote carries the note's source (promotions only).
 */
export type PricingBadge = {
  kind: "unverified" | "pending" | "promo" | "promo_check" | "doc_conflict" | "changed" | "new_channel";
  label: string;
  detail: string;
  ref?: string;
};

const has = (record: object, key: string) => Object.prototype.hasOwnProperty.call(record, key);

/** Notes that name this tier (a promotion's prior price, a doc conflict's expected value), narrowed to this tier. */
export function notesForTier(notes: PricingNote[], tier: PricingTierKey): PricingNote[] {
  const out: PricingNote[] = [];
  for (const note of notes) {
    if (note.kind === "promo" && has(note.prior_price, tier)) {
      out.push({ ...note, prior_price: { [tier]: note.prior_price[tier] } });
    } else if (note.kind === "doc_conflict" && has(note.expected, tier)) {
      out.push({ ...note, expected: { [tier]: note.expected[tier] } });
    }
  }
  return out;
}

/** "캐시 읽기 $0.10" — the expected values of a doc-conflict note narrowed to one tier. */
function expectedText(note: PricingDocConflictNote, lang: "ko" | "en"): string {
  const labels = lang === "en"
    ? { cache_read: "cache read", cache_write: "cache write", cache_write_1h: "1h cache write" }
    : { cache_read: "캐시 읽기", cache_write: "캐시 쓰기", cache_write_1h: "1시간 캐시 쓰기" };
  return Object.values(note.expected)
    .flatMap((fields) => (Object.keys(labels) as (keyof typeof labels)[])
      .filter((field) => isSet(fields[field]))
      .map((field) => `${labels[field]} ${formatUnitPrice(fields[field] as number)}`))
    .join(", ");
}

function priorPriceText(note: PricingPromoNote, lang: "ko" | "en"): string {
  const entries = Object.entries(note.prior_price);
  if (entries.length === 1) return formatPricePair(entries[0][1]);
  return entries
    .map(([tier, price]) => {
      const label = Object.prototype.hasOwnProperty.call(TIER_TITLES, tier) ? tierLabel(tier as PricingTierKey, lang) : tier;
      return `${label} ${formatPricePair(price)}`;
    })
    .join(", ");
}

/**
 * Badges for one price cell, in display order: not auto-verified, pending review, promotion, doc conflict.
 * A promotion whose `min_until` date (UTC) has passed turns into a "check whether it ended" badge. A doc conflict
 * (v2.33.0) shows the value the page text gives ("문서 본문과 발표: 캐시 읽기 $0.10") and footnotes the pricing page.
 */
export function tierBadges(tier: PricingTier, notes: PricingNote[], lang: "ko" | "en", today: Date): PricingBadge[] {
  const L = (en: string, ko: string) => (lang === "en" ? en : ko);
  const badges: PricingBadge[] = [];
  if (tier.verification === "stale" || tier.verification === "seed_only") {
    let detail = L("Initial value", "초기값");
    if (tier.verification === "stale") {
      // A stale tier was verified once; without observed_at it has no date, but it is not an initial value either.
      const checked = utcDate(tier.observed_at);
      detail = checked
        ? L(`Confirmed at source ${checked}`, `공식 출처 확인 ${checked}`)
        : L("No source confirmation date", "공식 출처 확인일 없음");
    }
    badges.push({ kind: "unverified", label: L("Not auto-verified", "자동 확인 안 됨"), detail });
  }
  if (tier.pending) {
    badges.push({ kind: "pending", label: L("Pending review", "검토 대기"), detail: pendingDetail(tier, lang) });
  }
  const todayUtc = today.toISOString().slice(0, 10);
  for (const note of notes) {
    if (note.kind === "doc_conflict") {
      const detail = `${L("Page text and announcement:", "문서 본문과 발표:")} ${expectedText(note, lang)}`;
      badges.push({ kind: "doc_conflict", label: L("Source mismatch", "문서 불일치"), detail, ref: note.source_id });
      continue;
    }
    if (note.kind !== "promo") continue;
    // The note's own text is its source's reference (the OpenAI pricing page, or a manual note); the cell links to
    // that footnote instead of repeating it.
    const detail = `${L("Price before the promotion", "프로모션 이전 단가")} ${priorPriceText(note, lang)}`;
    const ref = note.source_id;
    badges.push(todayUtc > note.min_until
      ? { kind: "promo_check", label: L("Check whether the promotion has ended", "프로모션 종료 여부 확인 필요"), detail, ref }
      : {
        kind: "promo",
        label: L(`Promotion (until at least ${note.min_until})`, `프로모션(최소 ${note.min_until}까지)`),
        detail,
        ref,
      });
  }
  return badges;
}

/** USD for one call at the current price of `modelId`; null when the model has no price (shown as "—"). */
export function costFromPrices(
  models: Record<string, PricingModelPrice> | null | undefined,
  modelId: string,
  inputTokens: number | null | undefined,
  outputTokens: number | null | undefined,
): number | null {
  if (!models || !Object.prototype.hasOwnProperty.call(models, modelId)) return null;
  const price = models[modelId];
  // Missing token counts count as zero, like the backend's COALESCE(tokens, 0) row cost.
  return ((inputTokens ?? 0) * price.input + (outputTokens ?? 0) * price.output) / 1_000_000;
}

// ── Run-to-run changes (v2.40.0, ADR-035) — the /api/pricing `changes` items as banner lines and cell badges ──

const FIELD_LABELS: Record<PricingField, { ko: string; en: string }> = {
  input: { ko: "입력", en: "input" },
  output: { ko: "출력", en: "output" },
  cache_read: { ko: "캐시 읽기", en: "cache read" },
  cache_write: { ko: "캐시 쓰기", en: "cache write" },
  cache_write_1h: { ko: "1시간 캐시 쓰기", en: "1h cache write" },
  long_input: { ko: "긴 컨텍스트 입력", en: "long-context input" },
  long_output: { ko: "긴 컨텍스트 출력", en: "long-context output" },
  long_cache_read: { ko: "긴 컨텍스트 캐시 읽기", en: "long-context cache read" },
  long_cache_write: { ko: "긴 컨텍스트 캐시 쓰기", en: "long-context cache write" },
};

// pricing_sync skip reasons (the `skipped:<reason>` channel results).
const CHECK_REASONS: Record<string, { ko: string; en: string }> = {
  fetch_failed: { ko: "출처 응답 실패", en: "source unreachable" },
  parse_failed: { ko: "출처 파싱 실패", en: "source parse failed" },
  offer_count: { ko: "공개 오퍼 수 이상", en: "unexpected number of public offers" },
  not_found: { ko: "출처에 모델 없음", en: "model not found at the source" },
  deadline: { ko: "동기화 시간 상한", en: "sync time limit reached" },
  unmapped: { ko: "출처 미지정", en: "no source for the channel" },
};

export type PricingChangeTag = "new_channel" | "left_channel" | "applied" | "pending" | "released" | "check_failed" | "check_recovered";

/** What a change item means for the banner tag. */
export function changeKindTag(item: PricingChangeItem): PricingChangeTag {
  if (item.kind === "channel") return item.after === null ? "left_channel" : "new_channel";
  if (item.kind === "price") return "applied";
  if (item.kind === "pending") return item.after === null ? "released" : "pending";
  return item.after === "ok" ? "check_recovered" : "check_failed";
}

const TAG_LABELS: Record<PricingChangeTag, { ko: string; en: string }> = {
  new_channel: { ko: "신규 채널", en: "New channel" },
  left_channel: { ko: "제외 채널", en: "Removed channel" },
  applied: { ko: "적용", en: "Applied" },
  pending: { ko: "검토 대기", en: "Pending review" },
  released: { ko: "검토 해제", en: "Review closed" },
  check_failed: { ko: "확인 실패", en: "Check failed" },
  check_recovered: { ko: "확인 복구", en: "Check recovered" },
};

export function changeTagLabel(tag: PricingChangeTag, lang: "ko" | "en"): string {
  return TAG_LABELS[tag][lang];
}

function changeValue(value: number | string | null): string {
  return typeof value === "number" ? formatUnitPrice(value) : "—";
}

/** "출처 파싱 실패" for "skipped:parse_failed"; a Claude Platform on AWS or OpenAI official price cell reads a pricing
 *  page, so its parse failure is "문서 파싱 실패". */
function checkReason(item: PricingChangeItem, lang: "ko" | "en"): string {
  const raw = typeof item.after === "string" && item.after.startsWith("skipped:") ? item.after.slice("skipped:".length) : "";
  if (raw === "parse_failed" && (item.tier === "cp" || item.tier === "openai_list")) {
    return lang === "en" ? "pricing page parse failed" : "문서 파싱 실패";
  }
  return Object.prototype.hasOwnProperty.call(CHECK_REASONS, raw) ? CHECK_REASONS[raw][lang] : raw;
}

/** The value part of an item: "캐시 읽기 $0.20 → $0.10", "입력 — → $3.30", "문서 파싱 실패", or "" for a channel. */
function changeDetail(item: PricingChangeItem, lang: "ko" | "en"): string {
  if ((item.kind === "price" || item.kind === "pending") && item.field) {
    return `${FIELD_LABELS[item.field][lang]} ${changeValue(item.before)} → ${changeValue(item.after)}`;
  }
  if (item.kind === "check" && item.after !== "ok") return checkReason(item, lang);
  return "";
}

/** Banner line after the tag: "Claude Sonnet 5.5, AWS Bedrock - Global CRIS, 캐시 읽기 $0.20 → $0.10". An In Region
 *  channel names its region: "GPT 6.1 Terra, AWS Bedrock - In Region (us-east-1)". */
export function changeItemText(item: PricingChangeItem, lang: "ko" | "en"): string {
  const column = `${tierLabel(item.tier, lang)}${item.region ? ` (${item.region})` : ""}`;
  const detail = changeDetail(item, lang);
  return [item.family, column, detail].filter(Boolean).join(", ");
}

/** The id of a price cell, the banner's scroll target: "price-claude-sonnet-5-5-global". */
export function priceCellId(familyKey: string, tier: string): string {
  return `price-${familyKey}-${tier}`;
}

/**
 * The change badge of one cell: "이전 대비 변경" with the first change of the cell as its detail ("캐시 읽기 $0.20 →
 * $0.10", "검토 대기: 입력 — → $3.30", "확인 실패: 문서 파싱 실패", then ", 외 N건" for more), or "신규 채널" for a cell
 * whose only change is a new channel. null when the cell has no change.
 */
export function cellChangeBadge(items: PricingChangeItem[], familyKey: string, tier: string, lang: "ko" | "en"): PricingBadge | null {
  const L = (en: string, ko: string) => (lang === "en" ? en : ko);
  const mine = items.filter((item) => item.family_key === familyKey && item.tier === tier);
  const changes = mine.filter((item) => item.kind !== "channel");
  if (changes.length === 0) {
    return mine.some((item) => item.kind === "channel" && item.after !== null)
      ? { kind: "new_channel", label: L("New channel", "신규 채널"), detail: "" }
      : null;
  }
  const first = changes[0];
  const tag = changeKindTag(first);
  const prefix = tag === "applied" ? "" : `${changeTagLabel(tag, lang)}: `;
  const more = mine.length > 1 ? L(`, +${mine.length - 1} more`, `, 외 ${mine.length - 1}건`) : "";
  return {
    kind: "changed",
    label: L("Changed since last sync", "이전 대비 변경"),
    detail: `${prefix}${changeDetail(first, lang)}${more}`.trim(),
  };
}
