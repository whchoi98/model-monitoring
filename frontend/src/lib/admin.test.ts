import { describe, expect, it } from "vitest";
import { isAdmin, sortAdminUsers } from "./admin";

describe("admin helpers", () => {
  it("shows admin links only to the admin account", () => {
    expect(isAdmin({ id: 1, username: "admin" })).toBe(true);
    expect(isAdmin({ id: 2, username: "admin@example.com" })).toBe(false);
    expect(isAdmin(null)).toBe(false);
  });

  it("lists accounts waiting for approval first without changing the input", () => {
    const users = [
      { id: 1, username: "admin", approved: 1, created_at: null },
      { id: 4, username: "late@example.com", approved: 0, created_at: null },
      { id: 3, username: "member@example.com", approved: 1, created_at: null },
      { id: 2, username: "early@example.com", approved: 0, created_at: null },
    ];
    expect(sortAdminUsers(users).map((user) => user.id)).toEqual([2, 4, 1, 3]);
    expect(users.map((user) => user.id)).toEqual([1, 4, 3, 2]);
  });
});
