/**
 * @jest-environment node
 */

import { exchangeCodeForTokens, fetchUserInfo } from '@/app/services/france-connect';
import { storePocResult } from '@/app/api/france-connect/session';
import { enqueueCodesJob } from '@/app/services/queue';
import { GET } from '@/app/api/france-connect/callback/route';

jest.mock('next/headers', () => ({
  cookies: jest.fn().mockResolvedValue({
    get: () => ({ value: 'expected' }),
    delete: jest.fn(),
  }),
}));

jest.mock('../../../../src/app/services/france-connect', () => ({
  getFranceConnectConfig: jest.fn(),
  exchangeCodeForTokens: jest.fn().mockResolvedValue({ idToken: 'id', accessToken: 'access' }),
  verifyIdToken: jest.fn(),
  fetchUserInfo: jest.fn(),
}));

jest.mock('../../../../src/app/api/france-connect/shared', () => ({
  BASE_DOMAIN: 'https://pass-sport.test',
  FC_INTERNAL_PAGE_PATH: '/v2/test-eligibilite',
  FC_NONCE_COOKIE: 'nonce',
  FC_STATE_COOKIE: 'state',
  getRedirectUri: () => 'https://pass-sport.test/api/france-connect/callback',
}));

jest.mock('../../../../src/app/api/france-connect/session', () => ({
  storePocResult: jest.fn(),
}));

jest.mock('../../../../src/app/api/france-connect/pivot', () => ({
  toPivotIdentity: (identity: unknown) => identity,
}));

jest.mock('../../../../src/app/services/queue', () => ({
  enqueueCodesJob: jest.fn(),
}));

jest.mock('../../../../utils/cookie', () => ({
  markFranceConnectInSupportCookie: jest.fn(),
}));

const login = () =>
  GET(
    new Request('https://pass-sport.test/api/france-connect/callback?code=code&state=expected', {
      headers: { 'x-forwarded-for': '203.0.113.7' },
    }),
  );

beforeEach(() => {
  jest.clearAllMocks();
  (fetchUserInfo as jest.Mock).mockResolvedValue({
    sub: 'poc-sub-1',
    given_name: 'Velmorak',
    family_name: 'OSTRENYA',
    birthdate: '1990-03-14',
    gender: 'female',
  });
});

afterEach(() => {
  process.env.PASS_SPORT_IS_CLOSED = 'no';
});

describe('GET /api/france-connect/callback', () => {
  it('logs the usager in and starts the eligibility job', async () => {
    const response = await login();

    expect(response.headers.get('location')).toBe(
      'https://pass-sport.test/v2/test-eligibilite?status=ok',
    );
    expect(storePocResult).toHaveBeenCalledTimes(1);
    expect(enqueueCodesJob).toHaveBeenCalledTimes(1);
  });

  it('logs nobody in once closed, nor asks FranceConnect for an identity', async () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    const response = await login();

    expect(response.headers.get('location')).toBe('https://pass-sport.test/v2/test-eligibilite');
    expect(exchangeCodeForTokens).not.toHaveBeenCalled();
    expect(storePocResult).not.toHaveBeenCalled();
    expect(enqueueCodesJob).not.toHaveBeenCalled();
  });
});
