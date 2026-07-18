export function formatTimestamp(value: number) {
  const minutes = Math.floor(value / 60);
  const seconds = Math.floor(value % 60);
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export function withVideoTimestamp(url: string, seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds)) return url;
  const timestamp = String(Math.max(0, Math.floor(seconds)));
  try {
    const parsed = new URL(url);
    parsed.searchParams.set("t", timestamp);
    return parsed.toString();
  } catch {
    const [base, hash = ""] = url.split("#", 2);
    const separator = base.includes("?") ? "&" : "?";
    return `${base}${separator}t=${timestamp}${hash ? `#${hash}` : ""}`;
  }
}
