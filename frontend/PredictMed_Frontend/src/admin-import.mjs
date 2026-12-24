export const MAX_IMPORT_BYTES = 20 * 1024 * 1024;

export function validateImportFile(file) {
  if (!file || typeof file.name !== "string" || !Number.isFinite(file.size)) {
    return "Choose a CSV, XLSX, or ZIP file.";
  }
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (!extension || !["csv", "xlsx", "zip"].includes(extension)) {
    return "Choose a CSV, XLSX, or ZIP file.";
  }
  if (file.size > MAX_IMPORT_BYTES) return "File exceeds the 20 MiB upload limit.";
  return null;
}
