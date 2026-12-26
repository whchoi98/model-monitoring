"use client";

import { useState } from "react";
import { useAsyncResource } from "@/hooks/useAsyncResource";
import { isAdmin, sortAdminUsers } from "@/lib/admin";
import { approveUser, deleteUser, fetchAdminUsers } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useLang } from "@/lib/i18n-context";
import type { AdminUser } from "@/lib/types";
import { DataError, DataLoading } from "./DataState";
import Dialog from "./Dialog";
import PageHeading from "./PageHeading";
import RefreshControls from "./RefreshControls";

type Notice = { error: boolean; text: string };

/** Sign-up requests and accounts. The page renders this only for the administrator; the API checks it again. */
export default function AdminUsersPanel() {
  const { lang } = useLang();
  const L = (en: string, ko: string) => lang === "en" ? en : ko;
  const users = useAsyncResource("admin-users", fetchAdminUsers);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);

  const rows = sortAdminUsers(users.data ?? []);
  const pending = rows.filter((user) => user.approved !== 1).length;

  const run = async (username: string, action: () => Promise<unknown>, done: string, failed: string) => {
    setBusy(username);
    setNotice(null);
    try {
      await action();
      setNotice({ error: false, text: done });
      await users.refresh();
    } catch {
      setNotice({ error: true, text: failed });
    } finally {
      setBusy(null);
    }
  };

  const approve = (user: AdminUser) => run(user.username, () => approveUser(user.username),
    L(`Approved ${user.username}. They can log in now.`, `${user.username} 계정을 승인했습니다. 이제 로그인할 수 있습니다.`),
    L(`Could not approve ${user.username}. Try again.`, `${user.username} 계정을 승인하지 못했습니다. 다시 시도해 주세요.`));

  const confirmDelete = async () => {
    const user = deleteTarget;
    if (!user) return;
    await run(user.username, () => deleteUser(user.username),
      L(`Deleted ${user.username}.`, `${user.username} 계정을 삭제했습니다.`),
      L(`Could not delete ${user.username}. Try again.`, `${user.username} 계정을 삭제하지 못했습니다. 다시 시도해 주세요.`));
    setDeleteTarget(null);
  };

  return (
    <div className="page-stack">
      <PageHeading
        title={L("Users", "사용자 관리")}
        description={L("Approve or delete sign-ups. An account cannot log in until it is approved.",
          "가입한 계정을 승인하거나 삭제합니다. 승인하기 전에는 로그인할 수 없습니다.")}
        actions={<RefreshControls refreshing={users.refreshing} updatedAt={users.updatedAt} onRefresh={() => void users.refresh()} />}
      />
      <DataError error={users.error} resource={L("users", "사용자 목록")} hasData={users.data !== null} onRetry={() => void users.refresh()} />
      {notice && (
        <p role={notice.error ? "alert" : "status"}
          className={`ui-copy rounded-lg border px-3 py-2 text-sm ${notice.error
            ? "border-rose-500/30 bg-rose-500/10 text-rose-300" : "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"}`}>
          {notice.text}
        </p>
      )}
      {users.loading && <DataLoading />}
      {users.data && (
        <section className="ui-panel" aria-label={L("Users", "사용자 목록")}>
          <p className="mb-4 text-sm text-gray-400" data-testid="admin-user-counts">
            {L(`${pending} waiting for approval, ${rows.length} in total`, `승인 대기 ${pending}명, 전체 ${rows.length}명`)}
          </p>
          <div className="ui-table-shell">
            <table className="ui-table text-left">
              <thead>
                <tr>
                  <th scope="col">{L("Username", "아이디")}</th>
                  <th scope="col">{L("Status", "상태")}</th>
                  <th scope="col" className="hidden sm:table-cell">{L("Signed up", "가입 시각")}</th>
                  <th scope="col" className="text-right">{L("Actions", "작업")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((user) => (
                  <tr key={user.id}>
                    <td className="break-all text-gray-200">{user.username}</td>
                    <td className={`whitespace-nowrap ${user.approved === 1 ? "text-gray-400" : "font-semibold text-amber-300"}`}>
                      {user.approved === 1 ? L("Approved", "승인됨") : L("Waiting", "승인 대기")}
                    </td>
                    <td className="hidden whitespace-nowrap text-gray-400 sm:table-cell">{formatDateTime(user.created_at, lang)}</td>
                    <td>
                      <div className="flex flex-wrap justify-end gap-2">
                        {user.approved !== 1 && (
                          <button type="button" className="ui-button-primary" disabled={busy !== null} onClick={() => void approve(user)}
                            aria-label={L(`Approve ${user.username}`, `${user.username} 승인`)}>
                            {busy === user.username ? L("Working…", "처리 중…") : L("Approve", "승인")}
                          </button>
                        )}
                        {!isAdmin(user) && (
                          <button type="button" className="ui-button text-rose-400 hover:text-rose-300" disabled={busy !== null}
                            onClick={() => { setNotice(null); setDeleteTarget(user); }}
                            aria-label={L(`Delete ${user.username}`, `${user.username} 삭제`)}>
                            {L("Delete", "삭제")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {deleteTarget && (
        <Dialog title={L("Delete account", "계정 삭제")} onClose={() => { if (busy === null) setDeleteTarget(null); }} className="max-w-md">
          <p className="ui-copy text-sm leading-relaxed text-gray-300">
            {L("Delete ", "")}<strong className="break-all">{deleteTarget.username}</strong>
            {L("? This cannot be undone. They would have to sign up and be approved again.",
              " 계정을 삭제할까요? 되돌릴 수 없습니다. 다시 쓰려면 새로 가입하고 승인을 받아야 합니다.")}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="ui-button" disabled={busy !== null} onClick={() => setDeleteTarget(null)}>{L("Cancel", "취소")}</button>
            <button type="button" className="ui-button border-rose-600 bg-rose-600 text-white hover:border-rose-500 hover:bg-rose-500"
              disabled={busy !== null} onClick={() => void confirmDelete()}>
              {busy ? L("Deleting…", "삭제 중…") : L("Delete", "삭제")}
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
