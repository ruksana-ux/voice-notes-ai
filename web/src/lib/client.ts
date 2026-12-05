"use client";

import { useMemo } from "react";
import { useAuth } from "@clerk/nextjs";
import { createApiClient } from "./api";

/**
 * Build-time flag: renders the dashboard without Clerk for local development.
 * The FastAPI backend must also run with DEV_BYPASS_AUTH=true so it accepts
 * requests without a bearer token. Never enable this in production.
 */
export const DEV_AUTH_BYPASS =
  process.env.NEXT_PUBLIC_DEV_BYPASS_AUTH === "true";

export interface AppAuth {
  isLoaded: boolean;
  isSignedIn: boolean;
  orgId: string | null;
  orgRole: string | null;
  getToken: () => Promise<string | null>;
}

const devGetToken = async () => null;

function useDevBypassAuth(): AppAuth {
  return {
    isLoaded: true,
    isSignedIn: true,
    orgId: process.env.NEXT_PUBLIC_DEV_ORG_ID || "org_dev_default",
    orgRole: "org:admin",
    getToken: devGetToken,
  };
}

function useClerkAuth(): AppAuth {
  const auth = useAuth();
  return {
    isLoaded: auth.isLoaded,
    isSignedIn: Boolean(auth.isSignedIn),
    orgId: auth.orgId ?? null,
    orgRole: auth.orgRole ?? null,
    getToken: auth.getToken,
  };
}

/**
 * Clerk-aware auth hook with an opt-in local dev bypass. The flag is inlined
 * at build time, so the hook implementation is stable across renders.
 */
export const useAppAuth: () => AppAuth = DEV_AUTH_BYPASS
  ? useDevBypassAuth
  : useClerkAuth;

/** Memoized, Clerk-aware API client. Recreated only when the token getter changes. */
export function useApiClient() {
  const { getToken } = useAppAuth();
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
  const { orgId, orgRole } = useAppAuth();
  const role = orgRole ?? null;
  const isAdmin =
    !orgId ||
    role === "org:admin" ||
    role === "admin" ||
    role === "owner" ||
    (role?.includes("admin") ?? false);

  return { orgId: orgId ?? null, orgRole: role, isAdmin };
}
