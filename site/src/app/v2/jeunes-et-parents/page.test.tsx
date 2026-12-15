import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import Page from '@/app/v2/jeunes-et-parents/page';

jest.mock('@socialgouv/matomo-next', () => ({ push: jest.fn() }));

jest.mock('../../constants/env', () => ({ CODES_OBTAINABLE: true }));

const REQUEST_BUTTON = 'Demander le pass Sport';
const REQUEST_ENTRY = 'Recevez ou demandez votre pass Sport';

describe('Jeunes et parents', () => {
  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
  });

  it('invites to request a code while the campaign is open', () => {
    render(<Page />);

    expect(screen.getByRole('link', { name: REQUEST_BUTTON })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: REQUEST_ENTRY })).toBeInTheDocument();
  });

  it('only leads to existing codes once closed', () => {
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    render(<Page />);

    expect(screen.queryByRole('link', { name: REQUEST_BUTTON })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: REQUEST_ENTRY })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'retrouver avec FranceConnect' })).toHaveAttribute(
      'href',
      '/v2/test-eligibilite',
    );
  });
});
