import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import Page from '@/app/v2/structures/page';

const CODE_NOT_RECEIVED = 'Un jeune n’a pas encore reçu son code pass Sport. Que faire ?';

describe('Structures sportives', () => {
  afterEach(() => {
    process.env.PASS_SPORT_IS_CLOSED = 'no';
    jest.useRealTimers();
  });

  it.each(['no', 'yes'])('asks for the codes by the end of the campaign, closed: %s', (closed) => {
    jest.useFakeTimers({ now: new Date('2026-12-22T12:00:00+01:00') });
    process.env.PASS_SPORT_IS_CLOSED = closed;

    const { container } = render(<Page />);

    // The codes section, then twice in the refund section.
    expect(container.textContent?.match(/jusqu'au 31 décembre 2026/g)).toHaveLength(3);
    expect(screen.queryByText('À savoir')).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent('31 janvier 2027');
    expect(screen.getByRole('button', { name: CODE_NOT_RECEIVED })).toBeInTheDocument();
  });

  it('gives one more month to enter the codes once the campaign is over', () => {
    jest.useFakeTimers({ now: new Date('2027-01-01T12:00:00+01:00') });
    process.env.PASS_SPORT_IS_CLOSED = 'yes';

    const { container } = render(<Page />);

    expect(container.textContent?.match(/jusqu'au 31 janvier 2027/g)).toHaveLength(3);
    expect(screen.queryByText('À savoir')).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent("jusqu'au 31 décembre 2026");
    expect(screen.queryByRole('button', { name: CODE_NOT_RECEIVED })).not.toBeInTheDocument();
  });
});
