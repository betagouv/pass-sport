/**
 * @jest-environment node
 */

import { NextRequest } from 'next/server';
import { proxy } from '@/proxy';

jest.mock('server-only', () => ({}));

jest.mock('../src/app/constants/env', () => ({
  CODES_OBTAINABLE: true,
  FC_ENABLED_FOR_DEBUGGING: false,
}));

const KEY = 'AbCdEfGhIjKlMnOpQrStUvWxYz012345-_6789';
const THEORETICAL_KEY = 'ZyXwVuTsRqPoNmLkJiHgFeDcBa987654_-3210';

const get = (path: string) => proxy(new NextRequest(`https://pass-sport.test${path}`));

const rewrittenToNotFound = (response: Response) =>
  response.status === 404 &&
  response.headers.get('x-middleware-rewrite') === 'https://pass-sport.test/v2/not-found';

describe('proxy, dashboard', () => {
  const original = process.env.DASHBOARD_URL_KEY;
  const originalTheoretical = process.env.DASHBOARD_THEORETICAL_URL_KEY;

  beforeEach(() => {
    process.env.DASHBOARD_URL_KEY = KEY;
    process.env.DASHBOARD_THEORETICAL_URL_KEY = THEORETICAL_KEY;
  });

  afterEach(() => {
    process.env.DASHBOARD_URL_KEY = original;
    if (originalTheoretical === undefined) {
      delete process.env.DASHBOARD_THEORETICAL_URL_KEY;
    } else {
      process.env.DASHBOARD_THEORETICAL_URL_KEY = originalTheoretical;
    }
  });

  it.each([
    ['/tableau-de-bord', KEY],
    ['/tableau-de-bord-public', THEORETICAL_KEY],
  ])(
    'serves the dashboard at %s/<its key>, with headers that keep the URL to itself',
    (path, key) => {
      const response = get(`${path}/${key}?pas=semaine`);

      expect(response.status).toBe(200);
      expect(response.headers.get('x-middleware-rewrite')).toBeNull();
      expect(response.headers.get('Referrer-Policy')).toBe('no-referrer');
      expect(response.headers.get('X-Robots-Tag')).toBe('noindex, nofollow, noarchive');
      expect(response.headers.get('Cache-Control')).toBe('private, no-store');
    },
  );

  it.each([
    '/tableau-de-bord',
    '/tableau-de-bord/',
    '/tableau-de-bord/faux',
    `/tableau-de-bord/${KEY.slice(0, -1)}`,
    `/tableau-de-bord/${KEY}/autre`,
    `/tableau-de-bord/${THEORETICAL_KEY}`,
    '/tableau-de-bord-public',
    '/tableau-de-bord-public/',
    `/tableau-de-bord-public/${KEY}`,
    `/tableau-de-bord-public/${THEORETICAL_KEY}/autre`,
  ])('answers 404 at %s', (path) => {
    expect(rewrittenToNotFound(get(path))).toBe(true);
  });

  it('answers 404 at the key itself when no key is configured', () => {
    delete process.env.DASHBOARD_URL_KEY;
    delete process.env.DASHBOARD_THEORETICAL_URL_KEY;
    expect(rewrittenToNotFound(get(`/tableau-de-bord/${KEY}`))).toBe(true);
    expect(rewrittenToNotFound(get(`/tableau-de-bord-public/${THEORETICAL_KEY}`))).toBe(true);
  });

  it('leaves the other pages alone', () => {
    const response = get('/v2/une-question');

    expect(response.status).toBe(200);
    expect(response.headers.get('Referrer-Policy')).toBeNull();
  });
});

describe('proxy, campaign closure', () => {
  const REQUEST_PAGES = ['/v2/test-eligibilite', '/v2/test-eligibilite/hors-france-connect'];

  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
  });

  it.each(REQUEST_PAGES)('serves %s while the campaign is open', (path) => {
    expect(get(path).status).toBe(200);
  });

  it.each([...REQUEST_PAGES, '/v2/test-eligibilite?status=ok'])(
    'moves %s to the homepage for good once closed, uncached',
    (path) => {
      process.env.PASS_SPORT_IS_CLOSED = 'yes';

      const response = get(path);

      expect(response.status).toBe(308);
      expect(response.headers.get('cache-control')).toBe('no-store');
      expect(response.headers.get('location')).toBe('https://pass-sport.test/v2/accueil');
    },
  );

  it.each(['/v2/accueil', '/v2/jeunes-et-parents', '/v2/structures', '/v2/trouver-un-club'])(
    'keeps serving %s once closed',
    (path) => {
      process.env.PASS_SPORT_IS_CLOSED = 'yes';

      expect(get(path).status).toBe(200);
    },
  );
});
