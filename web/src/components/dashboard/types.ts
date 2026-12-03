export type DashboardTab =
  | "meetings"
  | "commitments"
  | "alerts"
  | "memory"
  | "privacy";

export interface NavItem {
  id: DashboardTab;
  label: string;
}
