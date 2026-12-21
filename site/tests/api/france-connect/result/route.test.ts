/**
 * @jest-environment node
 */

import { loadPocResult } from '@/app/api/france-connect/session';
import { findResultsForSub } from '@/app/services/applications';
import { GET } from '@/app/api/france-connect/result/route';

jest.mock('../../../../src/app/api/france-connect/session', () => ({
  loadPocResult: jest.fn(),
}));

jest.mock('../../../../src/app/services/applications', () => ({
  findResultsForSub: jest.fn(),
}));

const BENEFICIARIES = [{ source: 'self', verdict: 'eligible_confirmed', code: '24-ZORV-QYXA' }];

beforeEach(() => {
  jest.clearAllMocks();
  (loadPocResult as jest.Mock).mockResolvedValue({ sub: 'poc-sub-1' });
  (findResultsForSub as jest.Mock).mockResolvedValue(BENEFICIARIES);
});

afterEach(() => {
  process.env.PASS_SPORT_IS_CLOSED = 'no';
});

describe('GET /api/france-connect/result', () => {
  it('hands out the results while the campaign is open', async () => {
    const response = await GET();

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: 'done', beneficiaries: BENEFICIARIES });
  });

  it('answers 403 once closed, even for a code already obtained', async () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    expect((await GET()).status).toBe(403);
    expect(findResultsForSub).not.toHaveBeenCalled();
  });
});
