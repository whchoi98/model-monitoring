"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { APP_VERSION } from "@/lib/version";
import { isAdmin } from "@/lib/admin";
import { useAuth } from "@/lib/auth-context";
import { useT, useLang } from "@/lib/i18n-context";
import type { AuthUser } from "@/lib/types";
import ThemeToggle from "./ThemeToggle";
import QuickNavigation from "./QuickNavigation";

const NAV_GROUPS = ["monitor", "explore", "analysis", "run"] as const;

export interface NavItem {
  key: string;
  label: string;
  href?: string;
  onClick?: () => void;
  active?: boolean;
  group?: typeof NAV_GROUPS[number];
}

export function useNavItems(currentKey: string): NavItem[] {
  const t = useT();
  const { lang } = useLang();
  const { user } = useAuth();
  const L = (en: string, ko: string) => lang === "en" ? en : ko;
  const items: NavItem[] = [
    { key: "dashboard", label: t.dashboardTab, href: "/", group: "monitor" },
    // 비용 단가는 대시보드 바로 옆 (v2.31.2 사용자 요청) — e2e/pricing.spec.ts가 순서를 고정한다.
    { key: "pricing", label: L("Unit Prices", "비용 단가"), href: "/pricing", group: "monitor" },
    { key: "models", label: L("Models", "모델 탐색"), href: "/models", group: "explore" },
    { key: "parity", label: L("Parity Run", "패리티 런"), href: "/parity", group: "explore" },
    { key: "gptbench", label: "GPT on AWS", href: "/gpt-on-aws", group: "explore" },
    { key: "features", label: L("Claude API Features", "Claude API 기능"), href: "/claude-features", group: "explore" },
    { key: "cost", label: L("Cost", "비용"), href: "/cost", group: "analysis" },
    { key: "reliability", label: L("Reliability", "신뢰성"), href: "/reliability", group: "analysis" },
    { key: "efficiency", label: L("Efficiency", "효율성"), href: "/efficiency", group: "analysis" },
    { key: "analysis", label: L("Analysis", "분석"), href: "/analysis", group: "analysis" },
    { key: "manual", label: t.manualProbeTab, href: "/?view=manual", group: "run" },
    { key: "prompts", label: L("Prompts", "프롬프트"), href: "/prompts", group: "run" },
    ...(isAdmin(user) ? [{ key: "admin", label: L("Users", "사용자 관리"), href: "/admin", group: "run" as const }] : []),
  ];
  return items.map((item) => ({ ...item, active: item.key === currentKey }));
}

function NavGroups({ items, mobile, onNavigate }: { items: NavItem[]; mobile?: boolean; onNavigate: () => void }) {
  const labels = useT().navigationGroups;
  return (
    <div className={mobile ? "space-y-4" : "primary-navigation-groups"}>
      {NAV_GROUPS.map((key) => {
        const entries = items.filter((item) => (item.group ?? "monitor") === key);
        if (!entries.length) return null;
        return (
          <div key={key} role="group" aria-label={labels[key]}
            className={mobile ? "space-y-1" : "primary-navigation-group"} data-nav-group={key}>
            <p aria-hidden="true" className="nav-group-label">{labels[key]}</p>
            <div className={mobile ? "mobile-navigation-entries" : "primary-navigation-entries"}>
              {entries.map((item) => <NavEntry key={item.key} item={item} mobile={mobile} onNavigate={onNavigate} />)}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function NavEntry({ item, mobile, onNavigate }: { item: NavItem; mobile?: boolean; onNavigate: () => void }) {
  const cls = `navigation-link ${
    mobile ? "w-full text-left" : ""
  } ${item.active ? "navigation-link-active" : ""}`;
  if (item.onClick) {
    return (
      <button type="button" aria-current={item.active ? "page" : undefined}
        onClick={() => { item.onClick?.(); onNavigate(); }} className={cls}>
        {item.label}
      </button>
    );
  }
  return (
    <Link href={item.href ?? "/"} onClick={onNavigate} className={cls}
      aria-current={item.active ? "page" : undefined}>
      {item.label}
    </Link>
  );
}

function Preferences() {
  const { lang, setLang } = useLang();
  return (
    <div className="flex items-center gap-1 rounded-lg bg-gray-800/50 p-1">
      {(["ko", "en"] as const).map((language) => (
        <button
          key={language} type="button" lang={language}
          aria-label={language === "ko" ? "한국어" : "English"}
          aria-pressed={lang === language}
          onClick={() => setLang(language)}
          className={`min-h-9 rounded-md px-2.5 text-xs font-medium ${
            lang === language ? "bg-blue-600 text-white" : "text-gray-400 hover:text-gray-100"
          }`}
        >
          {language.toUpperCase()}
        </button>
      ))}
      <ThemeToggle />
    </div>
  );
}

export default function AppHeader({
  items, user, checking = false, onLoginClick, onLogout, actions,
}: {
  items: NavItem[];
  user: AuthUser | null;
  checking?: boolean;
  onLoginClick: () => void;
  onLogout: () => void;
  actions?: ReactNode;
}) {
  const t = useT();
  const { lang } = useLang();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuId = useId();
  const header = useRef<HTMLElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const desktopNav = useRef<HTMLElement>(null);
  const activeKey = items.find((item) => item.active)?.key;
  const close = () => setMenuOpen(false);

  useEffect(() => {
    setMenuOpen(false);
    desktopNav.current?.querySelector<HTMLElement>('[aria-current="page"]')
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [activeKey]);

  useEffect(() => {
    const element = header.current;
    if (!element) return;
    const measure = () => document.documentElement.style.setProperty(
      "--app-header-height", `${element.getBoundingClientRect().height}px`,
    );
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
        event.preventDefault();
        setMenuOpen(false);
        toggle.current?.focus();
      }
    };
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !header.current?.contains(event.target)) setMenuOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [menuOpen]);

  return (
    <header ref={header} className="app-header sticky top-0 z-40 min-w-0">
      <div className="app-header-top">
        <Link href="/" aria-label="LLM Monitor" title={t.appTitle} className="flex min-w-0 items-center gap-2.5 text-gray-100">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600">
            <svg aria-hidden="true" className="h-5 w-5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
            </svg>
          </span>
          <span className="whitespace-nowrap text-base font-bold sm:text-lg">LLM <span className="hidden min-[380px]:inline">Monitor</span></span>
          <span className="hidden text-xs font-normal text-gray-500 xl:inline">{APP_VERSION}</span>
        </Link>
        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <QuickNavigation items={items} />
          <div className="hidden md:block"><Preferences /></div>
          {actions && <div className="hidden items-center gap-2 min-[1000px]:flex">{actions}</div>}
          {user ? (
            <div className="flex items-center gap-2">
              <span className="hidden max-w-40 truncate text-xs text-gray-400 min-[1000px]:inline" title={user.username}>{user.username}</span>
              <button type="button" onClick={onLogout}
                className="min-h-10 rounded-lg bg-gray-800 px-3 text-xs font-medium text-gray-300 hover:bg-gray-700">
                {t.logout}
              </button>
            </div>
          ) : (
            <button type="button" onClick={() => { close(); onLoginClick(); }} disabled={checking}
              aria-busy={checking}
              className="min-h-10 rounded-lg bg-blue-600 px-3 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-60">
              {checking ? (lang === "en" ? "Checking…" : "확인 중…") : (lang === "en" ? "Login" : "로그인")}
            </button>
          )}
          <button ref={toggle} type="button" onClick={() => setMenuOpen((open) => !open)}
            className="flex h-10 w-10 items-center justify-center rounded-lg bg-gray-800 text-gray-300 min-[1000px]:hidden"
            aria-label={lang === "en" ? (menuOpen ? "Close navigation" : "Open navigation") : (menuOpen ? "메뉴 닫기" : "메뉴 열기")}
            aria-expanded={menuOpen} aria-controls={menuId}>
            <svg aria-hidden="true" className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d={menuOpen ? "M6 18L18 6M6 6l12 12" : "M4 6h16M4 12h16M4 18h16"} />
            </svg>
          </button>
        </div>
      </div>
      <nav ref={desktopNav} aria-label={lang === "en" ? "Primary navigation" : "주요 메뉴"}
        className="primary-navigation hidden min-[1000px]:block">
        <NavGroups items={items} onNavigate={close} />
      </nav>
      <nav id={menuId} hidden={!menuOpen} aria-label={lang === "en" ? "Mobile navigation" : "모바일 메뉴"}
        className="mobile-navigation max-h-[calc(100dvh-4rem)] overflow-y-auto border-t border-gray-800 px-4 py-4 min-[1000px]:hidden">
        <NavGroups items={items} mobile onNavigate={close} />
        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-gray-800 pt-3">
          <Preferences />
          {actions}
        </div>
      </nav>
    </header>
  );
}
