import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import Page from '@/app/v2/jeunes-et-parents/page';

jest.mock('@socialgouv/matomo-next', () => ({ push: jest.fn() }));

jest.mock('../../constants/env', () => ({ CODES_OBTAINABLE: true }));

const REQUEST_BUTTON = 'Demander le pass Sport';
const REQUEST_ENTRY = 'Recevez ou demandez votre pass Sport';
const FAQ_QUESTION = 'Où utiliser mon pass Sport ?';

describe('Jeunes et parents', () => {
  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
    jest.useRealTimers();
  });

  it('invites to request a code while the campaign is open', () => {
    render(<Page />);

    expect(screen.getByRole('link', { name: REQUEST_BUTTON })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: REQUEST_ENTRY })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: FAQ_QUESTION })).toBeInTheDocument();
  });

  it('only drops the request button when closed ahead of the end of the campaign', () => {
    jest.useFakeTimers({ now: new Date('2026-12-22T12:00:00+01:00') });
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    const { container } = render(<Page />);

    expect(screen.queryByRole('link', { name: REQUEST_BUTTON })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: REQUEST_ENTRY })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Recevez votre pass Sport' })).toBeInTheDocument();
    expect(container).toHaveTextContent('Les codes pass Sport ont été envoyés');
    expect(container).toHaveTextContent("Besoin d'aide pour effectuer votre demande ?");
    expect(container).not.toHaveTextContent(/terminée|a pris fin/);
    // The codes already sent can still be used.
    expect(container).toHaveTextContent("valable jusqu'au 31 décembre 2026.");
    expect(screen.getByRole('button', { name: FAQ_QUESTION })).toBeInTheDocument();
  });

  it('no longer offers any code once the campaign is over, only the FAQ and the contact form', () => {
    jest.useFakeTimers({ now: new Date('2027-01-01T12:00:00+01:00') });
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    render(<Page />);

    expect(screen.queryByRole('link', { name: REQUEST_BUTTON })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: REQUEST_ENTRY })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: FAQ_QUESTION })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'notre foire aux questions' })).toHaveAttribute(
      'href',
      '/v2/une-question?displayType=benef',
    );
    expect(screen.getByRole('link', { name: 'formulaire de contact' })).toHaveAttribute(
      'href',
      '/v2/une-question?displayType=benef&modalOpened=1',
    );
  });
});
