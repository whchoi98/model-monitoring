import type { AdminUser, AuthUser } from "./types";

/** The backend grants the admin API to this one account (`routers/admin.py` `_ensure_admin`). The check here only hides links. */
export function isAdmin(user: AuthUser | null): boolean {
  return user?.username === "admin";
}

/** Accounts waiting for approval first, oldest request first; then the approved accounts in sign-up order. */
export function sortAdminUsers(users: AdminUser[]): AdminUser[] {
  return [...users].sort((a, b) => Number(a.approved === 1) - Number(b.approved === 1) || a.id - b.id);
}
