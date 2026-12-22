import 'server-only';

const CLOSED_AT = new Date('2026-12-31T23:59:00+01:00');

// Server only, and evaluated per request: the browser gets the result as a prop, never the rule.
// PASS_SPORT_IS_CLOSED (yes / no) overrides the date; keep the rule in step with
// campaign_closed in data/2026/partners/generate_codes_lib.py.
export const isPasSportClosed = (now: Date = new Date()): boolean => {
  const override = process.env.PASS_SPORT_IS_CLOSED;
  if (override === 'yes') return true;
  if (override === 'no') return false;

  return now >= CLOSED_AT;
};

// Closed because the campaign ended, as opposed to closed ahead of the date with "yes".
// Only then may a wording say that the campaign is over.
export const isCampaignOver = (now: Date = new Date()): boolean =>
  isPasSportClosed(now) && now >= CLOSED_AT;
