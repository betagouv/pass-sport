/**
 * @jest-environment node
 */

import { isDashboardKey } from '@/app/services/dashboard-access';

jest.mock('server-only', () => ({}));

const KEY = 'AbCdEfGhIjKlMnOpQrStUvWxYz012345-_6789';
const THEORETICAL_KEY = 'ZyXwVuTsRqPoNmLkJiHgFeDcBa987654_-3210';

const VARIABLES = ['DASHBOARD_URL_KEY', 'DASHBOARD_THEORETICAL_URL_KEY'] as const;

const setKey = (variable: (typeof VARIABLES)[number], key: string | undefined) => {
  if (key === undefined) {
    delete process.env[variable];
  } else {
    process.env[variable] = key;
  }
};

describe('isDashboardKey', () => {
  const originals = VARIABLES.map((v) => process.env[v]);

  beforeEach(() => {
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    setKey('DASHBOARD_URL_KEY', KEY);
    setKey('DASHBOARD_THEORETICAL_URL_KEY', THEORETICAL_KEY);
  });

  afterEach(() => {
    VARIABLES.forEach((v, i) => setKey(v, originals[i]));
    jest.restoreAllMocks();
  });

  it('accepts the configured key of each dashboard', () => {
    expect(isDashboardKey('base', KEY)).toBe(true);
    expect(isDashboardKey('theoretical', THEORETICAL_KEY)).toBe(true);
  });

  it("rejects the other dashboard's key", () => {
    expect(isDashboardKey('base', THEORETICAL_KEY)).toBe(false);
    expect(isDashboardKey('theoretical', KEY)).toBe(false);
  });

  it('rejects another key, even of the same length', () => {
    expect(isDashboardKey('base', `${KEY.slice(0, -1)}X`)).toBe(false);
    expect(isDashboardKey('base', KEY.slice(0, -1))).toBe(false);
    expect(isDashboardKey('base', `${KEY}X`)).toBe(false);
    expect(isDashboardKey('base', '')).toBe(false);
  });

  it.each([
    ['unset', undefined],
    ['empty', ''],
    ['too short', 'AbCdEfGhIjKlMnOpQrStUvWxYz01234'],
    ['outside the URL-safe alphabet', `${KEY}/+=`],
  ])('keeps a dashboard closed when its key is %s, not the other one', (_, key) => {
    setKey('DASHBOARD_THEORETICAL_URL_KEY', key);

    expect(isDashboardKey('theoretical', key ?? '')).toBe(false);
    expect(isDashboardKey('base', KEY)).toBe(true);
  });

  it('keeps the theoretical dashboard closed when its key equals the base one', () => {
    setKey('DASHBOARD_THEORETICAL_URL_KEY', KEY);

    expect(isDashboardKey('theoretical', KEY)).toBe(false);
    expect(isDashboardKey('base', KEY)).toBe(true);
  });
});
