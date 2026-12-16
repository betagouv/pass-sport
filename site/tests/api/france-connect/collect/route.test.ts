/**
 * @jest-environment node
 */

import { loadPocResult } from '@/app/api/france-connect/session';
import { enqueueCodesJob } from '@/app/services/queue';
import { POST } from '@/app/api/france-connect/collect/route';

jest.mock('../../../../src/app/api/france-connect/session', () => ({
  loadPocResult: jest.fn(),
}));

jest.mock('../../../../src/app/services/queue', () => ({
  enqueueCodesJob: jest.fn().mockResolvedValue({ existing: null }),
}));

const post = () =>
  POST(new Request('http://localhost/api/france-connect/collect', { method: 'POST' }));

beforeEach(() => {
  jest.clearAllMocks();
  (loadPocResult as jest.Mock).mockResolvedValue({ sub: 'poc-sub-1', identity: {} });
});

afterEach(() => {
  process.env.PASS_SPORT_IS_CLOSED = 'no';
});

describe('POST /api/france-connect/collect', () => {
  it('enqueues the job while the campaign is open', async () => {
    expect((await post()).status).toBe(202);
    expect(enqueueCodesJob).toHaveBeenCalledTimes(1);
  });

  it('answers 403 and enqueues nothing once closed', async () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    expect((await post()).status).toBe(403);
    expect(enqueueCodesJob).not.toHaveBeenCalled();
  });
});
