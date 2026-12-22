/**
 * @jest-environment node
 */

import { isCampaignOver, isPasSportClosed } from '@/utils/closure';

describe('isPasSportClosed', () => {
  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
  });

  it.each([
    ['2026-12-31T23:58:59+01:00', false],
    ['2026-12-31T23:59:00+01:00', true],
    ['2026-12-31T22:59:00Z', true],
    ['2027-01-01T06:00:00+01:00', true],
  ])('follows the date when nothing overrides it: %s', (now, expected) => {
    process.env.PASS_SPORT_IS_CLOSED = '';

    expect(isPasSportClosed(new Date(now))).toBe(expected);
  });

  it('can be forced closed before the date', () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    expect(isPasSportClosed(new Date('2026-10-01T12:00:00Z'))).toBe(true);
  });

  it('can be forced open after the date', () => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';

    expect(isPasSportClosed(new Date('2027-02-01T12:00:00Z'))).toBe(false);
  });
});

describe('isCampaignOver', () => {
  const BEFORE = '2026-12-31T23:58:59+01:00';
  const AFTER = '2026-12-31T23:59:00+01:00';

  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
  });

  it.each([
    ['', BEFORE, false],
    ['', AFTER, true],
    ['yes', BEFORE, false],
    ['yes', AFTER, true],
    ['no', BEFORE, false],
    ['no', AFTER, false],
  ])('with PASS_SPORT_IS_CLOSED="%s" at %s: %s', (override, now, expected) => {
    process.env.PASS_SPORT_IS_CLOSED = override;

    expect(isCampaignOver(new Date(now))).toBe(expected);
  });

  it('follows the date when the variable is absent', () => {
    delete process.env.PASS_SPORT_IS_CLOSED;

    expect(isCampaignOver(new Date(BEFORE))).toBe(false);
    expect(isCampaignOver(new Date(AFTER))).toBe(true);
  });
});
