import 'server-only';

// Each dashboard is only reachable at <path>/<key>: whoever holds the URL can read it, nobody
// else, and a key only opens its own dashboard. The base one shows the figures as counted in the
// database; the theoretical one rates situations and organismes against the theoretical eligible
// public. The keys must stay server-side variables: NEXT_PUBLIC_ ones would be inlined into the
// public JS bundles.
export const DASHBOARDS = {
  base: { path: '/tableau-de-bord', keyVariable: 'DASHBOARD_URL_KEY' },
  theoretical: { path: '/tableau-de-bord-public', keyVariable: 'DASHBOARD_THEORETICAL_URL_KEY' },
} as const;

export type DashboardView = keyof typeof DASHBOARDS;

const KEY_FORMAT = /^[A-Za-z0-9_-]{32,}$/;

const warned = new Set<string>();
const warnOnce = (message: string) => {
  if (!warned.has(message)) {
    warned.add(message);
    console.warn(`[pass-sport] ${message}`);
  }
};

const readKey = (variable: string): string | null => {
  const key = process.env[variable]?.trim();
  if (key && KEY_FORMAT.test(key)) return key;

  if (key) {
    warnOnce(
      `${variable} must be at least 32 characters among [A-Za-z0-9_-], its dashboard stays closed`,
    );
  }
  return null;
};

const keyOf = (view: DashboardView): string | null => {
  const key = readKey(DASHBOARDS[view].keyVariable);
  // One key opening both dashboards would hand the base one to the theoretical one's readers.
  if (view === 'theoretical' && key !== null && key === readKey(DASHBOARDS.base.keyVariable)) {
    warnOnce(
      `${DASHBOARDS.theoretical.keyVariable} equals ${DASHBOARDS.base.keyVariable}, its dashboard stays closed`,
    );
    return null;
  }
  return key;
};

// Constant time, in plain TS so that it runs in the proxy as well as in the page.
const sameString = (a: string, b: string): boolean => {
  let diff = a.length ^ b.length;
  for (let i = 0; i < b.length; i++) {
    diff |= a.charCodeAt(i % (a.length || 1)) ^ b.charCodeAt(i);
  }
  return diff === 0;
};

export const isDashboardKey = (view: DashboardView, candidate: string): boolean => {
  const key = keyOf(view);
  return key !== null && sameString(candidate, key);
};
