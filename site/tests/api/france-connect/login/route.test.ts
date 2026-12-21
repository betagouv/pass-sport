/**
 * @jest-environment node
 */

import { GET } from '@/app/api/france-connect/login/route';

const setCookie = jest.fn();

jest.mock('next/headers', () => ({
  cookies: jest.fn(async () => ({ set: setCookie })),
}));

jest.mock('../../../../src/app/constants/env', () => ({ PARCOURS_FC_ENABLED: true }));

jest.mock('../../../../src/app/services/france-connect', () => ({
  getFranceConnectConfig: jest.fn(),
  buildAuthorizeUrl: () => new URL('https://fc.test/authorize'),
}));

const login = () => GET(new Request('https://pass-sport.test/api/france-connect/login'));

beforeAll(() => {
  process.env.FRANCE_CONNECT_REDIRECT_URI = 'https://pass-sport.test/api/france-connect/callback';
});

beforeEach(() => {
  setCookie.mockClear();
});

afterEach(() => {
  process.env.PASS_SPORT_IS_CLOSED = 'no';
});

describe('GET /api/france-connect/login', () => {
  it('sends the usager to FranceConnect while the campaign is open', async () => {
    expect((await login()).headers.get('location')).toBe('https://fc.test/authorize');
    expect(setCookie).toHaveBeenCalledTimes(2);
  });

  it('never reaches FranceConnect once closed', async () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    expect((await login()).headers.get('location')).toBe(
      'https://pass-sport.test/v2/test-eligibilite',
    );
    expect(setCookie).not.toHaveBeenCalled();
  });
});
