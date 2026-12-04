"use client";

import { useMemo } from "react";
import { useAuth } from "@clerk/nextjs";
import { createApiClient } from "./api";

/** Memoized, Clerk-aware API client. Recreated only when the token getter changes. */
export function useApiClient() {
  const { getToken } = useAuth();
  return useMemo(() => createApiClient(() => getToken()), [getToken]);
}

export interface OrgRoleState {
  orgId: string | null;
  orgRole: string | null;
  isAdmin: boolean;
}

/**
 * Resolves the active Clerk organization role. A personal workspace (no org)
 * is owned by the signed-in user, matching the backend's admin fallback.
 */
export function useOrgRole(): OrgRoleState {
  const { orgId, orgRole } = useAuth();
  const role = orgRole ?? null;
  const isAdmin =
    !orgId ||
    role === "org:admin" ||
    role === "admin" ||
    role === "owner" ||
    (role?.includes("admin") ?? false);

  return { orgId: orgId ?? null, orgRole: role, isAdmin };
}
