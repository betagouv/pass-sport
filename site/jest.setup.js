// The suite must not start failing on its own once the campaign closes.
process.env.PASS_SPORT_IS_CLOSED = 'no';

jest.mock('server-only', () => ({}));
