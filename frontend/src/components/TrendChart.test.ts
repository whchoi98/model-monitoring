/** 대시보드 추세 차트 선 인코딩 (v2.32.0) — 색 × 선 패턴(채널 티어).
 *
 * 서울 In-Region 선("(ap-northeast-2)")은 리전 티어가 실선이던 때 다른 family의 Global 실선과 색으로만 구분됐다
 * (Opus 5 서울 대 Opus 5.5 Global ΔE 5.8). CP Sonnet 5.5는 CP Sonnet 5와 같은 점선에 ΔE 4.7이었고, GPT 6.1 Sol
 * Global은 Haiku 4.5 Global과 같은 청록 실선(ΔE 6.3)이었다. 색 차이는 테마 보정(getColor)을 거친 값으로 잰다.
 * CP Sonnet 5.5를 떼어 놓은 짙은 보라(#3b0764)는 다크 차트 카드에서 대비 3.05:1로 묻혀서 대비 하한도 고정한다.
 */
import { describe, expect, test } from "vitest";
import { isExcludedModel } from "@/lib/sortModels";
import { defaultTrendSelection } from "@/lib/trendSelection";
import { MODEL_COLORS, getColor, lineDash } from "./TrendChart";

const THEMES = ["dark", "light"] as const;
const CATALOG = Object.keys(MODEL_COLORS).filter((name) => !isExcludedModel(name));
const MIN_DELTA_E = 15;

// Chart card backgrounds: bg-gray-900/50 over the page's bg-gray-950 (globals.css), plus the bare white card in light.
const CARD_BACKGROUNDS = { dark: ["#0a101d"], light: ["#fafbfd", "#ffffff"] } as const;
const MIN_CONTRAST = { dark: 4.5, light: 3 } as const;

type Lab = [number, number, number];

/** Linear-light sRGB channels of a #rrggbb colour. */
function linearRgb(hex: string): number[] {
  return [1, 3, 5].map((index) => {
    const c = parseInt(hex.slice(index, index + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
}

/** WCAG 2 contrast ratio from relative luminance. */
function contrastRatio(first: string, second: string): number {
  const [hi, lo] = [first, second].map((hex) => {
    const [r, g, b] = linearRgb(hex);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }).sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

function hexToLab(hex: string): Lab {
  const [r, g, b] = linearRgb(hex);
  const f = (t: number) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);
  const x = f((0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047);
  const y = f(0.2126729 * r + 0.7151522 * g + 0.072175 * b);
  const z = f((0.0193339 * r + 0.119192 * g + 0.9503041 * b) / 1.08883);
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}

/** CIEDE2000 (Sharma, Wu, Dalal 2005). */
function deltaE2000([l1, a1, b1]: Lab, [l2, a2, b2]: Lab): number {
  const rad = Math.PI / 180;
  const cBar = (Math.hypot(a1, b1) + Math.hypot(a2, b2)) / 2;
  const g = 0.5 * (1 - Math.sqrt(cBar ** 7 / (cBar ** 7 + 25 ** 7)));
  const a1p = (1 + g) * a1;
  const a2p = (1 + g) * a2;
  const c1p = Math.hypot(a1p, b1);
  const c2p = Math.hypot(a2p, b2);
  const hue = (b: number, a: number) => (b === 0 && a === 0 ? 0 : ((Math.atan2(b, a) / rad) + 360) % 360);
  const h1p = hue(b1, a1p);
  const h2p = hue(b2, a2p);
  let dh = c1p * c2p === 0 ? 0 : h2p - h1p;
  if (dh > 180) dh -= 360;
  else if (dh < -180) dh += 360;
  const dL = l2 - l1;
  const dC = c2p - c1p;
  const dH = 2 * Math.sqrt(c1p * c2p) * Math.sin((dh / 2) * rad);
  const lBar = (l1 + l2) / 2;
  const cBarP = (c1p + c2p) / 2;
  let hBar = h1p + h2p;
  if (c1p * c2p !== 0) {
    hBar = Math.abs(h1p - h2p) <= 180 ? hBar / 2 : hBar < 360 ? (hBar + 360) / 2 : (hBar - 360) / 2;
  }
  const t = 1 - 0.17 * Math.cos((hBar - 30) * rad) + 0.24 * Math.cos(2 * hBar * rad)
    + 0.32 * Math.cos((3 * hBar + 6) * rad) - 0.2 * Math.cos((4 * hBar - 63) * rad);
  const rc = 2 * Math.sqrt(cBarP ** 7 / (cBarP ** 7 + 25 ** 7));
  const rt = -Math.sin(2 * 30 * Math.exp(-(((hBar - 275) / 25) ** 2)) * rad) * rc;
  const sl = 1 + (0.015 * (lBar - 50) ** 2) / Math.sqrt(20 + (lBar - 50) ** 2);
  const sc = 1 + 0.045 * cBarP;
  const sh = 1 + 0.015 * cBarP * t;
  return Math.sqrt((dL / sl) ** 2 + (dC / sc) ** 2 + (dH / sh) ** 2 + rt * (dC / sc) * (dH / sh));
}

const distance = (a: string, b: string, theme: "dark" | "light") =>
  deltaE2000(hexToLab(getColor(a, theme)), hexToLab(getColor(b, theme)));

/** The closest same-pattern series to `name` outside `skip`, in either theme. */
function nearestSamePattern(name: string, skip: (other: string) => boolean) {
  let nearest = { delta: Infinity, other: "", theme: "" };
  for (const theme of THEMES) {
    for (const other of CATALOG) {
      if (other === name || skip(other) || lineDash(other) !== lineDash(name)) continue;
      const delta = distance(name, other, theme);
      if (delta < nearest.delta) nearest = { delta, other, theme };
    }
  }
  return nearest;
}

describe("deltaE2000", () => {
  test("matches the Sharma reference pair", () => {
    expect(deltaE2000([50, 2.6772, -79.7751], [50, 0, -82.7485])).toBeCloseTo(2.0425, 4);
  });
});

describe("contrastRatio", () => {
  test("matches the WCAG extremes", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 6);
    expect(contrastRatio("#777777", "#777777")).toBe(1);
  });
});

describe("lineDash — one pattern per channel tier", () => {
  test("CP dotted, Global solid, US dashed", () => {
    expect(lineDash("Anthropic Claude Opus 5 (US)")).toBe("2 3");
    expect(lineDash("Bedrock Claude Opus 5 (Global)")).toBeUndefined();
    expect(lineDash("OpenAI GPT 6.1 Sol (Global)")).toBeUndefined();
    expect(lineDash("Bedrock Claude Opus 5 (US)")).toBe("6 3");
    expect(lineDash("OpenAI GPT 6.1 Sol (US)")).toBe("6 3");
  });

  test("Bedrock In-Region gets its own dash-dot pattern, and OpenAI Mantle regions share it", () => {
    expect(lineDash("Bedrock Claude Opus 5 (ap-northeast-2)")).toBe("1 2 6 2");
    expect(lineDash("Bedrock Claude Sonnet 5 (ap-northeast-2)")).toBe("1 2 6 2");
    expect(lineDash("Bedrock Claude Opus 5.5 (ap-northeast-2)")).toBe("1 2 6 2");  // v2.48.0
    expect(lineDash("OpenAI GPT 6.1 Sol (us-east-1)")).toBe("1 2 6 2");
    expect(lineDash("OpenAI GPT 5.4 (us-west-2)")).toBe("1 2 6 2");
  });

  test("the four tiers use four different patterns", () => {
    const tiers = ["Anthropic Claude Opus 5 (US)", "Bedrock Claude Opus 5 (Global)", "Bedrock Claude Opus 5 (US)", "Bedrock Claude Opus 5 (ap-northeast-2)"];
    expect(new Set(tiers.map(lineDash)).size).toBe(4);
  });
});

describe("trend chart line encoding", () => {
  const selection = [...defaultTrendSelection(CATALOG)];

  test("no two default-selected series share both colour and pattern, in either theme", () => {
    expect(selection.length).toBeGreaterThanOrEqual(22);  // one series per family — 22 families since v2.49.0 (20 in v2.47.0, 19 in v2.46.0, 18 in v2.45.0, 15 in v2.44.0, 13 in v2.43.0)
    for (const theme of THEMES) {
      const encodings = selection.map((name) => `${getColor(name, theme)}|${lineDash(name) ?? "solid"}`);
      expect(new Set(encodings).size).toBe(selection.length);
    }
  });

  test("CP Sonnet 5.5 stays clear of every dotted series, every Sonnet channel and every default-selected series", () => {
    const name = "Anthropic Claude Sonnet 5.5 (US)";
    expect(selection).toContain(name);
    expect(nearestSamePattern(name, () => false).delta).toBeGreaterThanOrEqual(MIN_DELTA_E);
    for (const theme of THEMES) {
      for (const other of CATALOG.filter((label) => label !== name && label.includes("Sonnet"))) {
        expect(distance(name, other, theme), `${other} (${theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      }
      for (const other of selection.filter((label) => label !== name)) {
        expect(distance(name, other, theme), `${other} (${theme}, default selection)`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      }
    }
  });

  test("CP Sonnet 5.5 keeps a contrast floor on the chart card in both themes", () => {
    const name = "Anthropic Claude Sonnet 5.5 (US)";
    for (const theme of THEMES) {
      for (const card of CARD_BACKGROUNDS[theme]) {
        expect(contrastRatio(getColor(name, theme), card), `${getColor(name, theme)} on ${card} (${theme})`)
          .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
      }
    }
  });

  test("GPT 6.1 Sol channels stay clear of other families with the same pattern, Haiku 4.5 Global included", () => {
    for (const name of ["OpenAI GPT 6.1 Sol (Global)", "OpenAI GPT 6.1 Sol (US)", "OpenAI GPT 6.1 Sol (us-east-1)"]) {
      const nearest = nearestSamePattern(name, (other) => other.includes("GPT 6.1 Sol"));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
    }
    for (const theme of THEMES) {
      expect(distance("OpenAI GPT 6.1 Sol (Global)", "Bedrock Claude Haiku 4.5 (Global)", theme)).toBeGreaterThanOrEqual(MIN_DELTA_E);
    }
  });

  test("v2.33.0 channels (Haiku 5.5, Sonnet 5.5 US) stay clear of other models with the same pattern and keep the contrast floor", () => {
    const added = ["Bedrock Claude Haiku 5.5 (Global)", "Bedrock Claude Haiku 5.5 (US)", "Anthropic Claude Haiku 5.5 (US)",
      "Bedrock Claude Sonnet 5.5 (US)"];
    for (const name of added) {
      expect(CATALOG).toContain(name);
      const nearest = nearestSamePattern(name, (other) => other.includes("Haiku 5.5"));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      for (const theme of THEMES) {
        for (const card of CARD_BACKGROUNDS[theme]) {
          expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
            .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
        }
      }
    }
  });

  test("v2.38.0 channels (GPT 6.1 Terra, GPT 6 Astra us-east-1) stay clear of other models with the same pattern and keep the contrast floor", () => {
    const added = ["OpenAI GPT 6.1 Terra (Global)", "OpenAI GPT 6.1 Terra (US)", "OpenAI GPT 6.1 Terra (us-east-1)",
      "OpenAI GPT 6 Astra (us-east-1)"];
    for (const name of added) {
      expect(CATALOG).toContain(name);
      const nearest = nearestSamePattern(name, (other) => other.includes("GPT 6.1 Terra"));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      for (const theme of THEMES) {
        for (const card of CARD_BACKGROUNDS[theme]) {
          expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
            .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
        }
      }
    }
  });

  test("GPT 6.1 Terra channels read as one family (one hue, three distinct steps in both themes)", () => {
    const names = ["(Global)", "(US)", "(us-east-1)"].map((channel) => `OpenAI GPT 6.1 Terra ${channel}`);
    const hues = names.map((name) => {
      const [, a, b] = hexToLab(MODEL_COLORS[name]);
      return Math.atan2(b, a) * 180 / Math.PI;
    });
    expect(Math.max(...hues) - Math.min(...hues)).toBeLessThan(10);
    for (const theme of THEMES) {
      for (const [i, first] of names.entries()) {
        for (const second of names.slice(i + 1)) {
          expect(distance(first, second, theme), `${first} vs ${second} (${theme})`).toBeGreaterThanOrEqual(12);
        }
      }
    }
  });

  test("GPT 6.1 Sol channels read as one family (one hue, three distinct steps in both themes)", () => {
    const names = ["(Global)", "(US)", "(us-east-1)"].map((channel) => `OpenAI GPT 6.1 Sol ${channel}`);
    const hues = names.map((name) => {
      const [, a, b] = hexToLab(MODEL_COLORS[name]);
      return Math.atan2(b, a) * 180 / Math.PI;
    });
    expect(Math.max(...hues) - Math.min(...hues)).toBeLessThan(10);
    // The steps are measured after getColor, because the light theme darkens bright bases (the lightness order may differ by theme).
    for (const theme of THEMES) {
      for (const [i, first] of names.entries()) {
        for (const second of names.slice(i + 1)) {
          expect(distance(first, second, theme), `${first} vs ${second} (${theme})`).toBeGreaterThanOrEqual(12);
        }
      }
    }
  });
  test("v2.44.0 channels (GPT 6.2 Astra, GPT 6.2 Sol) stay clear of other models with the same pattern and keep the contrast floor", () => {
    const families = ["GPT 6.2 Astra", "GPT 6.2 Sol"];
    for (const family of families) {
      for (const channel of ["(Global)", "(US)", "(us-east-1)"]) {
        const name = `OpenAI ${family} ${channel}`;
        expect(CATALOG).toContain(name);
        // the other new family counts as another model: Astra and Sol of the same generation must not look alike either
        const nearest = nearestSamePattern(name, (other) => other.includes(family));
        expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
        for (const theme of THEMES) {
          for (const card of CARD_BACKGROUNDS[theme]) {
            expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
              .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
          }
        }
      }
    }
    // the Global lines are the families' default series: both keep their distance from CP Sonnet 5.5 in every theme
    for (const family of families) {
      const name = `OpenAI ${family} (Global)`;
      expect(selection).toContain(name);
      for (const theme of THEMES) {
        expect(distance(name, "Anthropic Claude Sonnet 5.5 (US)", theme), `${name} (${theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      }
    }
  });

  test("GPT 6.2 Astra and GPT 6.2 Sol each read as one family (three distinct steps in both themes)", () => {
    // Astra is one pink hue. Sol is orange, brown and apricot: a pale step of the orange's own Lab hue is nearly gray
    // (chroma 8), so the apricot sits 13.7 degrees away and the bound for Sol is 15 degrees.
    for (const [family, hueSpread] of [["GPT 6.2 Astra", 10], ["GPT 6.2 Sol", 15]] as const) {
      const names = ["(Global)", "(US)", "(us-east-1)"].map((channel) => `OpenAI ${family} ${channel}`);
      const hues = names.map((name) => {
        const [, a, b] = hexToLab(MODEL_COLORS[name]);
        return Math.atan2(b, a) * 180 / Math.PI;
      });
      expect(Math.max(...hues) - Math.min(...hues), family).toBeLessThan(hueSpread);
      for (const theme of THEMES) {
        for (const [i, first] of names.entries()) {
          for (const second of names.slice(i + 1)) {
            expect(distance(first, second, theme), `${first} vs ${second} (${theme})`).toBeGreaterThanOrEqual(12);
          }
        }
      }
    }
  });

  test("v2.41.0 Claude Fable 5.2 channels stay clear of other models with the same pattern and keep the contrast floor", () => {
    const added = ["Bedrock Claude Fable 5.2 (Global)", "Bedrock Claude Fable 5.2 (US)", "Anthropic Claude Fable 5.2 (US)"];
    expect(selection).toContain("Anthropic Claude Fable 5.2 (US)");  // the CP line is the family's default series
    for (const name of added) {
      expect(CATALOG).toContain(name);
      const nearest = nearestSamePattern(name, (other) => other.includes("Fable 5.2"));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      for (const theme of THEMES) {
        for (const card of CARD_BACKGROUNDS[theme]) {
          expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
            .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
        }
      }
    }
  });

  test("v2.45.0 channels (GPT 5.6 Sol, Terra, Luna back) stay clear of other models with the same pattern and keep the contrast floor", () => {
    // The v2.42.x greens are not used: against today's catalog GPT 5.6 Luna (Global) was ΔE 5.0 from GPT 6 Luna (Global), GPT 5.6 Sol
    // (Global) 4.9 from GPT 6 Astra (Global), and GPT 5.6 Sol (us-east-1) had 2.2:1 on the light card.
    const families = ["GPT 5.6 Sol", "GPT 5.6 Terra", "GPT 5.6 Luna"];
    for (const family of families) {
      const names = ["(Global)", "(us-east-1)"].map((channel) => `OpenAI ${family} ${channel}`);
      expect(names.map(lineDash)).toEqual([undefined, "1 2 6 2"]);
      for (const name of names) {
        expect(CATALOG).toContain(name);
        // the other returning families count as other models
        const nearest = nearestSamePattern(name, (other) => other.includes(family));
        expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
        for (const theme of THEMES) {
          for (const card of CARD_BACKGROUNDS[theme]) {
            expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
              .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
          }
        }
      }
      // one family: one Lab hue, two distinct steps in both themes
      const hues = names.map((name) => {
        const [, a, b] = hexToLab(MODEL_COLORS[name]);
        return Math.atan2(b, a) * 180 / Math.PI;
      });
      expect(Math.abs(hues[0] - hues[1]), family).toBeLessThan(10);
      for (const theme of THEMES) {
        expect(distance(names[0], names[1], theme), `${family} (${theme})`).toBeGreaterThanOrEqual(12);
        // the Global line is the family's default series: it keeps its distance from CP Sonnet 5.5
        expect(distance(names[0], "Anthropic Claude Sonnet 5.5 (US)", theme), `${family} vs CP Sonnet 5.5 (${theme})`)
          .toBeGreaterThanOrEqual(MIN_DELTA_E);
      }
    }
    // labels that never get a colour entry: 1P stays hidden, and the Mantle regions collection stopped at in v2.38.0 are
    // older than the longest trend window (7 days) — they would fall back to the family colour
    expect(Object.keys(MODEL_COLORS).filter((label) => label.includes("(1P)"))).toEqual([]);
    expect(Object.keys(MODEL_COLORS).filter((label) => /GPT 5\.6 .*\(us-(east-2|west-2)\)/.test(label))).toEqual([]);
    expect(getColor("OpenAI GPT 5.6 Terra (us-west-2)", "light")).toBe(getColor("OpenAI GPT 5.6 Terra (Global)", "light"));
  });

  test("v2.46.0 Amazon Ergo 1.0 channels stay clear of other models with the same pattern and keep the contrast floor", () => {
    const names = ["Bedrock Ergo 1.0 (Global)", "Bedrock Ergo 1.0 (US)"];
    expect(names.map(lineDash)).toEqual([undefined, "6 3"]);
    for (const name of names) {
      expect(CATALOG).toContain(name);
      // Nova 2.0 Lite is another model of the same provider group: the dashed Ergo line must not look like Nova's dashed lime
      const nearest = nearestSamePattern(name, (other) => other.includes("Ergo 1.0"));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      for (const theme of THEMES) {
        for (const card of CARD_BACKGROUNDS[theme]) {
          expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
            .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
        }
      }
    }
    // one family: one Lab hue, two distinct steps in both themes
    const hues = names.map((name) => {
      const [, a, b] = hexToLab(MODEL_COLORS[name]);
      return Math.atan2(b, a) * 180 / Math.PI;
    });
    expect(Math.abs(hues[0] - hues[1])).toBeLessThan(10);
    // the Global line is the family's default series: it keeps its distance from CP Sonnet 5.5
    expect(selection).toContain(names[0]);
    expect(selection).not.toContain(names[1]);
    for (const theme of THEMES) {
      expect(distance(names[0], names[1], theme), `Ergo 1.0 (${theme})`).toBeGreaterThanOrEqual(12);
      expect(distance(names[0], "Anthropic Claude Sonnet 5.5 (US)", theme), `Ergo 1.0 vs CP Sonnet 5.5 (${theme})`)
        .toBeGreaterThanOrEqual(MIN_DELTA_E);
    }
    // a label without its own entry (a later channel of the family) falls back to the Global colour, not to Nova's
    expect(getColor("Bedrock Ergo 1.0 (ap-northeast-2)", "dark")).toBe(getColor("Bedrock Ergo 1.0 (Global)", "dark"));
  });

  test("v2.47.0 GPT 6.3 Astra channels stay clear of other models with the same pattern and keep the contrast floor", () => {
    const family = "GPT 6.3 Astra";
    const names = ["(Global)", "(US)", "(us-east-1)"].map((channel) => `OpenAI ${family} ${channel}`);
    expect(names.map(lineDash)).toEqual([undefined, "6 3", "1 2 6 2"]);
    for (const name of names) {
      expect(CATALOG).toContain(name);
      // GPT 6.2 Astra and GPT 6 Astra are other models: an Astra of another generation must not look alike
      const nearest = nearestSamePattern(name, (other) => other.includes(family));
      expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
      for (const theme of THEMES) {
        for (const card of CARD_BACKGROUNDS[theme]) {
          expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
            .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
        }
      }
    }
    // one family: one Lab hue, three distinct steps in both themes
    const hues = names.map((name) => {
      const [, a, b] = hexToLab(MODEL_COLORS[name]);
      return Math.atan2(b, a) * 180 / Math.PI;
    });
    expect(Math.max(...hues) - Math.min(...hues)).toBeLessThan(10);
    for (const theme of THEMES) {
      for (const [i, first] of names.entries()) {
        for (const second of names.slice(i + 1)) {
          expect(distance(first, second, theme), `${first} vs ${second} (${theme})`).toBeGreaterThanOrEqual(12);
        }
      }
      // the Global line is the family's default series: it keeps its distance from CP Sonnet 5.5
      expect(distance(names[0], "Anthropic Claude Sonnet 5.5 (US)", theme), `${family} vs CP Sonnet 5.5 (${theme})`)
        .toBeGreaterThanOrEqual(MIN_DELTA_E);
    }
    expect(selection).toContain(names[0]);
    expect(selection).not.toContain("OpenAI GPT 6.2 Astra (US)");
    // the family name is not a substring of its neighbours: an unknown channel falls back to its own Global colour,
    // not to GPT 6.2 Astra's pink or GPT 6 Astra's green
    expect(getColor("OpenAI GPT 6.3 Astra (us-west-2)", "dark")).toBe(getColor("OpenAI GPT 6.3 Astra (Global)", "dark"));
    expect(getColor("OpenAI GPT 6.2 Astra (us-west-2)", "dark")).toBe(getColor("OpenAI GPT 6.2 Astra (Global)", "dark"));
  });

  test("v2.48.0 Claude Opus 5.5 Seoul in-region stays clear of other models with the same pattern and keeps the contrast floor", () => {
    const name = "Bedrock Claude Opus 5.5 (ap-northeast-2)";
    const family = ["Bedrock Claude Opus 5.5 (Global)", "Bedrock Claude Opus 5.5 (US)", "Anthropic Claude Opus 5.5 (US)"];
    expect(CATALOG).toContain(name);
    expect(lineDash(name)).toBe("1 2 6 2");
    // the Seoul lines of Opus 5 and Sonnet 5 and every OpenAI Mantle us-east-1 line share the dash-dot pattern
    const nearest = nearestSamePattern(name, (other) => other.includes("Opus 5.5"));
    expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
    for (const theme of THEMES) {
      for (const card of CARD_BACKGROUNDS[theme]) {
        expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
          .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
      }
      // a fourth step of the family: the entry is its own colour, not the family fallback (the US red)
      for (const other of family) {
        expect(distance(name, other, theme), `${name} vs ${other} (${theme})`).toBeGreaterThanOrEqual(12);
      }
    }
    // the Global pink and the Seoul rose share a hue; the family's default series stays the CP line
    const hues = [name, family[0]].map((label) => {
      const [, a, b] = hexToLab(MODEL_COLORS[label]);
      return Math.atan2(b, a) * 180 / Math.PI;
    });
    expect(Math.abs(hues[0] - hues[1])).toBeLessThan(10);
    expect(selection).toContain("Anthropic Claude Opus 5.5 (US)");
    expect(selection).not.toContain(name);
  });

  test("v2.49.0 Claude Opus 5.6 and Claude Sonnet 5.6 channels stay clear of other models with the same pattern and keep the contrast floor", () => {
    for (const family of ["Claude Opus 5.6", "Claude Sonnet 5.6"]) {
      const names = [`Bedrock ${family} (Global)`, `Bedrock ${family} (US)`, `Anthropic ${family} (US)`];
      expect(names.map(lineDash)).toEqual([undefined, "6 3", "2 3"]);
      for (const name of names) {
        expect(CATALOG).toContain(name);
        // the 5.5 and 5 models of the same line and the other 5.6 model are other models: none of them is skipped
        const nearest = nearestSamePattern(name, (other) => other.includes(family));
        expect(nearest.delta, `${name} vs ${nearest.other} (${nearest.theme})`).toBeGreaterThanOrEqual(MIN_DELTA_E);
        for (const theme of THEMES) {
          for (const card of CARD_BACKGROUNDS[theme]) {
            expect(contrastRatio(getColor(name, theme), card), `${name} on ${card} (${theme})`)
              .toBeGreaterThanOrEqual(MIN_CONTRAST[theme]);
          }
        }
      }
      // three distinct steps in both themes (one Lab hue did not fit: the solid seats left were amber and pale violet only)
      for (const theme of THEMES) {
        for (const [i, first] of names.entries()) {
          for (const second of names.slice(i + 1)) {
            expect(distance(first, second, theme), `${first} vs ${second} (${theme})`).toBeGreaterThanOrEqual(12);
          }
        }
        // the CP line is the family's default series: it keeps its distance from CP Sonnet 5.5
        expect(distance(names[2], "Anthropic Claude Sonnet 5.5 (US)", theme), `${family} vs CP Sonnet 5.5 (${theme})`)
          .toBeGreaterThanOrEqual(MIN_DELTA_E);
      }
      expect(selection).toContain(names[2]);
      expect(selection).not.toContain(names[0]);
      // "Opus 5" and "Sonnet 5" are substrings of the 5.6 labels: an unknown channel falls back to the 5.6 Global colour
      expect(getColor(`Bedrock ${family} (ap-northeast-2)`, "dark")).toBe(getColor(names[0], "dark"));
    }
    // the fallbacks of the neighbours are unchanged
    expect(getColor("Bedrock Claude Opus 5.5 (us-west-2)", "dark")).toBe(getColor("Bedrock Claude Opus 5.5 (US)", "dark"));
    expect(getColor("Bedrock Claude Sonnet 5.5 (us-west-2)", "dark")).toBe(getColor("Bedrock Claude Sonnet 5.5 (Global)", "dark"));
    expect(getColor("Bedrock Claude Opus 5 (us-west-2)", "dark")).toBe(getColor("Bedrock Claude Opus 5 (Global)", "dark"));
    // the default selection still holds one series per Claude family: the CP line of each
    expect(selection.filter((name) => name.startsWith("Anthropic "))).toHaveLength(9);
  });
});
