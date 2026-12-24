export const adminPages: string[];
export const integratedRoleLabels: Record<"admin" | "nurse" | "doctor", string>;
export function integratedRoleSupported(role: string): boolean;
