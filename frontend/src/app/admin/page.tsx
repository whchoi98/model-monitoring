"use client";

import AdminUsersPanel from "@/components/AdminUsersPanel";
import AppShell from "@/components/AppShell";
import { isAdmin } from "@/lib/admin";
import { useAuth } from "@/lib/auth-context";
import { useLang } from "@/lib/i18n-context";

export const dynamic = "force-dynamic";

export default function AdminPage() {
  const { lang } = useLang();
  const { user, checking, openLogin } = useAuth();
  const L = (en: string, ko: string) => lang === "en" ? en : ko;

  return (
    <AppShell navKey="admin">
      {isAdmin(user) ? <AdminUsersPanel /> : (
        <div className="ui-panel mx-auto mt-12 max-w-md space-y-4">
          <h1 className="text-lg font-semibold text-gray-100">{L("Users", "사용자 관리")}</h1>
          <p role={checking ? "status" : undefined} className="ui-copy text-sm text-gray-400">
            {checking
              ? L("Checking sign-in…", "로그인 상태 확인 중…")
              : L("Only the administrator account can open this page.", "관리자 계정으로 로그인해야 볼 수 있습니다.")}
          </p>
          {!user && (
            <button type="button" onClick={() => openLogin()} disabled={checking} className="ui-button-primary">
              {L("Login", "로그인")}
            </button>
          )}
        </div>
      )}
    </AppShell>
  );
}
