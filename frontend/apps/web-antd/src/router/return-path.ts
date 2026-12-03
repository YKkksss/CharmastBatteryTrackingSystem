export function safeReturnPath(value: unknown, fallback: string): string {
  if (
    typeof value !== 'string' ||
    !value.startsWith('/') ||
    value.startsWith('//') ||
    /[\\\p{Cc}]/u.test(value)
  ) {
    return fallback;
  }

  const base = 'https://pbdmps.local';
  try {
    const target = new URL(value, base);
    const pathname = decodeURIComponent(target.pathname).toLowerCase();
    if (
      target.origin !== base ||
      pathname.startsWith('//') ||
      /[\\\p{Cc}]/u.test(pathname) ||
      pathname === '/auth' ||
      pathname.startsWith('/auth/')
    ) {
      return fallback;
    }
    return target.pathname + target.search + target.hash;
  } catch {
    return fallback;
  }
}
