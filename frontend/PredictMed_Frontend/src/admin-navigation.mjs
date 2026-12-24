export const adminPages = [
  "Overview",
  "Data Integration Hub",
  "Member Assessment Coverage",
  "Business Analytics",
  "AI Transparency",
  "Organization & Audit Logs",
];

export const integratedRoleLabels = {
  admin: "Insurance Administrator",
  nurse: "Care Manager (Nurse)",
  doctor: "Clinical Reviewer (Doctor)",
};

export function integratedRoleSupported(role) {
  return Object.hasOwn(integratedRoleLabels, role);
}
