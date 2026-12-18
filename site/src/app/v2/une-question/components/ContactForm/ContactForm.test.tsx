import '@testing-library/jest-dom';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { push } from '@socialgouv/matomo-next';
import { contactFormSchema } from '@/app/api/contact/schema';
import ContactForm from './ContactForm';

jest.mock('@socialgouv/matomo-next', () => ({ push: jest.fn() }));
jest.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));

const SUBJECT = /Objet de la demande/;
const CODE_NOT_RECEIVED = /Un jeune n’a pas encore reçu son code/;

const renderForm = (props: { isProVersion: boolean; closed: boolean }) =>
  render(<ContactForm closeFn={jest.fn()} {...props} />);

const fill = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe('ContactForm subject', () => {
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset().mockResolvedValue({ ok: true });
    global.fetch = fetchMock;
    // Missing from jsdom.
    global.structuredClone = (value) => JSON.parse(JSON.stringify(value));
    jest.mocked(push).mockClear();
  });

  it('is picked from a list while the campaign is open', () => {
    renderForm({ isProVersion: false, closed: false });

    expect(screen.getByRole('combobox', { name: SUBJECT })).toBeInTheDocument();
  });

  it('is free text for beneficiaries once closed, and stays out of Matomo', async () => {
    renderForm({ isProVersion: false, closed: true });

    fill(/Prénom/, 'Velmorak');
    fill(/Nom de famille/, 'OSTRENYA');
    fill(/Adresse e-mail/, 'velmorak@example.com');
    fill(SUBJECT, 'Attestation de 2026');
    fill(/Message/, 'Bonjour');
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.submit(screen.getByRole('button', { name: 'Envoyer ma demande' }).closest('form')!);

    await waitFor(() => expect(push).toHaveBeenCalled());

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(contactFormSchema.parse(body)).toMatchObject({
      reason: 'benef-other',
      subject: 'Attestation de 2026',
    });
    expect(JSON.stringify(jest.mocked(push).mock.calls)).not.toContain('Attestation de 2026');
  });

  it('is mandatory once closed', () => {
    renderForm({ isProVersion: false, closed: true });

    fireEvent.submit(screen.getByRole('button', { name: 'Envoyer ma demande' }).closest('form')!);

    expect(screen.getByText("L'objet du message est requis")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    [false, 1],
    [true, 0],
  ])('offers structures the code not received reason, closed: %s', (closed, count) => {
    renderForm({ isProVersion: true, closed });

    expect(screen.getByRole('combobox', { name: SUBJECT })).toBeInTheDocument();
    expect(screen.queryAllByRole('option', { name: CODE_NOT_RECEIVED })).toHaveLength(count);
  });
});
