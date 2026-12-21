/**
 * @jest-environment node
 */

import { loadPocResult } from '@/app/api/france-connect/session';
import { findResultsForSub } from '@/app/services/applications';
import { generatePdfBuffer } from '@/app/api/eligibility-test/verdict/generate-pdf-buffer';
import { GET } from '@/app/api/france-connect/pdf/route';
import type { BeneficiaryResult } from '@/app/services/applications';
import type { PivotIdentity } from '@/app/services/eligibility-job';

jest.mock('../../../../src/app/api/france-connect/session', () => ({
  loadPocResult: jest.fn(),
}));

jest.mock('../../../../src/app/services/applications', () => ({
  findResultsForSub: jest.fn(),
}));

jest.mock('../../../../src/app/api/eligibility-test/verdict/generate-pdf-buffer', () => ({
  generatePdfBuffer: jest.fn(),
}));

const mockedLoadPocResult = loadPocResult as jest.Mock;
const mockedFindResultsForSub = findResultsForSub as jest.Mock;
const mockedGeneratePdfBuffer = generatePdfBuffer as jest.Mock;

// Fictional syllable-based identity: pass-sport processes real beneficiary data, so test
// fixtures must never resemble a plausible real name.
const IDENTITY: PivotIdentity = {
  sub: 'poc-sub-1',
  given_name: 'Velmorak',
  family_name: 'OSTRENYA',
  birthdate: '1990-03-14',
  gender: 'female',
};

const authenticate = (identity: Partial<PivotIdentity> = IDENTITY) => {
  mockedLoadPocResult.mockResolvedValue({
    sub: identity.sub ?? IDENTITY.sub,
    identity: { ...IDENTITY, ...identity },
    idToken: 'id-token',
    sessionId: 'session-1',
  });
};

const result = (overrides: Partial<BeneficiaryResult> = {}): BeneficiaryResult => ({
  source: 'self',
  givenName: null,
  familyName: null,
  birthdate: null,
  gender: null,
  verdict: 'eligible_confirmed',
  code: null,
  relanceAllowed: false,
  ...overrides,
});

// GET reads `beneficiary` off the request URL — every call site needs a real Request, even the
// ones that exercise the 'self' (no `beneficiary`) path.
const request = (search = ''): Request =>
  new Request(`http://localhost/api/france-connect/pdf${search}`);

beforeEach(() => {
  jest.clearAllMocks();
  mockedGeneratePdfBuffer.mockResolvedValue(Buffer.from('pdf-bytes'));
});

afterEach(() => {
  process.env.PASS_SPORT_IS_CLOSED = 'no';
});

describe('GET /api/france-connect/pdf', () => {
  it('rejects an unauthenticated caller before looking anything up', async () => {
    mockedLoadPocResult.mockResolvedValue(null);

    const response = await GET(request());

    expect(response.status).toBe(401);
    expect(mockedFindResultsForSub).not.toHaveBeenCalled();
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('answers 403 once closed, even for a code already obtained', async () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([result({ code: '24-ZORV-QYXA' })]);

    const response = await GET(request());

    expect(response.status).toBe(403);
    expect(mockedFindResultsForSub).not.toHaveBeenCalled();
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('never accepts a caller-supplied identifier: the sub always comes from the session', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([result({ code: '24-ZORV-QYXA' })]);

    await GET(request());

    expect(mockedFindResultsForSub).toHaveBeenCalledWith(IDENTITY.sub);
    expect(mockedFindResultsForSub).toHaveBeenCalledTimes(1);
  });

  it('returns 404 when the authenticated allocataire has no confirmed code', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([result({ verdict: 'eligible_pending' })]);

    const response = await GET(request());

    expect(response.status).toBe(404);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('ignores an enfant row when no beneficiary is requested, even one with a confirmed code', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({
        source: 'enfant',
        givenName: 'Zephyrin',
        familyName: 'OSTRENYA',
        birthdate: '2015-06-02',
        gender: 'male',
        verdict: 'eligible_confirmed',
        code: '24-AZUR-KLMB',
      }),
    ]);

    const response = await GET(request());

    expect(response.status).toBe(404);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it.each([
    ['out of range', '?beneficiary=7'],
    ['negative', '?beneficiary=-1'],
    ['not a number', '?beneficiary=abc'],
    ['empty', '?beneficiary='],
  ])('returns 404 when the requested beneficiary index is %s', async (_label, search) => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({
        source: 'enfant',
        givenName: 'Zephyrin',
        familyName: 'OSTRENYA',
        birthdate: '2015-06-02',
        gender: 'male',
        verdict: 'eligible_confirmed',
        code: '24-AZUR-KLMB',
      }),
    ]);

    const response = await GET(request(search));

    expect(response.status).toBe(404);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('returns 404 when the requested index lands on the allocataire’s own row', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({ code: '24-ZORV-QYXA' }),
      result({
        source: 'enfant',
        givenName: 'Zephyrin',
        verdict: 'eligible_confirmed',
        code: '24-AZUR-KLMB',
      }),
    ]);

    const response = await GET(request('?beneficiary=0'));

    expect(response.status).toBe(404);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('builds a child’s PDF from application_results_by_sub when its position is requested', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({ code: '24-ZORV-QYXA' }), // the allocataire's own row, must not be picked
      result({
        source: 'enfant',
        givenName: 'Zephyrin',
        familyName: 'OSTRENYA',
        birthdate: '2015-06-02',
        gender: 'male',
        verdict: 'eligible_confirmed',
        code: '24-AZUR-KLMB',
      }),
    ]);

    const response = await GET(request('?beneficiary=1'));

    expect(mockedGeneratePdfBuffer).toHaveBeenCalledWith({
      firstname: 'Zephyrin',
      lastname: 'OSTRENYA',
      dob: '2015-06-02',
      code: '24-AZUR-KLMB',
      gender: 'M',
    });

    expect(response.status).toBe(200);
    expect(response.headers.get('Content-Disposition')).toBe(
      'attachment; filename="pass-sport-24-AZUR-KLMB.pdf"',
    );
  });

  it('returns 422 for an enfant row written before family_name/birthdate/gender were captured', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({
        source: 'enfant',
        givenName: 'Zephyrin',
        verdict: 'eligible_confirmed',
        code: '24-AZUR-KLMB',
      }),
    ]);

    const response = await GET(request('?beneficiary=0'));

    expect(response.status).toBe(422);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('returns 422 when the session identity is missing the fields a document requires', async () => {
    authenticate({ family_name: undefined });
    mockedFindResultsForSub.mockResolvedValue([result({ code: '24-ZORV-QYXA' })]);

    const response = await GET(request());

    expect(response.status).toBe(422);
    expect(mockedGeneratePdfBuffer).not.toHaveBeenCalled();
  });

  it('builds the PDF from the session identity and the self code, never from request input', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([
      result({ verdict: 'eligible_pending', code: null }),
      result({ code: '24-ZORV-QYXA' }),
    ]);

    const response = await GET(request());

    expect(mockedGeneratePdfBuffer).toHaveBeenCalledWith({
      firstname: 'Velmorak',
      lastname: 'OSTRENYA',
      dob: '1990-03-14',
      code: '24-ZORV-QYXA',
      gender: 'F',
    });

    expect(response.status).toBe(200);
    expect(response.headers.get('Content-Type')).toBe('application/pdf');
    expect(response.headers.get('Content-Disposition')).toBe(
      'attachment; filename="pass-sport-24-ZORV-QYXA.pdf"',
    );
    expect(response.headers.get('Cache-Control')).toBe('private, no-store');

    const body = Buffer.from(await response.arrayBuffer());
    expect(body.toString()).toBe('pdf-bytes');
  });

  it('maps a male session identity to the "M" gender the PDF template expects', async () => {
    authenticate({ gender: 'male' });
    mockedFindResultsForSub.mockResolvedValue([result({ code: '24-ZORV-QYXA' })]);

    await GET(request());

    expect(mockedGeneratePdfBuffer).toHaveBeenCalledWith(expect.objectContaining({ gender: 'M' }));
  });

  it('returns 500 without leaking details when PDF generation itself throws', async () => {
    authenticate();
    mockedFindResultsForSub.mockResolvedValue([result({ code: '24-ZORV-QYXA' })]);
    mockedGeneratePdfBuffer.mockRejectedValue(new Error('renderer exploded'));

    const response = await GET(request());

    expect(response.status).toBe(500);
    const body = (await response.json()) as { error: string };
    expect(body.error).not.toContain('renderer exploded');
  });
});
