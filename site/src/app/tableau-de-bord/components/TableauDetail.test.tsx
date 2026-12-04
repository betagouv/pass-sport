import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import type { DashboardView } from '@/app/services/dashboard-access';
import type { Tableau } from '../model';
import TableauDetail from './TableauDetail';

const enTetes = (tableau: Tableau, vue: DashboardView) => {
  render(
    <TableauDetail
      tableau={tableau}
      vue={vue}
      periode="au 29 septembre 2026"
      titreActivations="Codes activés du jour"
      lignes={[]}
    />,
  );
  return screen.getAllByRole('columnheader').map((th) => th.textContent);
};

describe('TableauDetail', () => {
  it('shows the eligible public and its rates on the base view', () => {
    expect(enTetes('age', 'base')).toEqual([
      'Âge',
      'Public éligible',
      'Codes activés',
      'Codes activés du jour',
      'Taux de recours',
      'Part des éligibles',
      'Part des codes activés',
    ]);
  });

  it.each(['situation', 'organisme'] as const)(
    'rates the %s against the theoretical eligible public',
    (tableau) => {
      expect(enTetes(tableau, 'theoretical')).toEqual([
        tableau === 'situation' ? 'Situation' : 'Organisme',
        'Public éligible théorique',
        'Codes activés',
        'Codes activés du jour',
        'Taux de recours',
        'Part des éligibles',
        'Part des codes activés',
      ]);
    },
  );

  it.each(['genre', 'age'] as const)(
    'drops the eligible public and its rates by %s on the theoretical view',
    (tableau) => {
      expect(enTetes(tableau, 'theoretical')).toEqual([
        tableau === 'genre' ? 'Genre' : 'Âge',
        'Codes activés',
        'Codes activés du jour',
        'Part des codes activés',
      ]);
    },
  );

  it('drops the eligible public and the rate by place on the theoretical view', () => {
    expect(enTetes('departement', 'theoretical')).toEqual([
      'Code',
      'Département',
      'Codes activés',
      'Codes activés du jour',
      'Poids dans le dispositif',
    ]);
  });

  it('lets federation names wrap in a narrower column, and no other label', () => {
    const { unmount } = render(
      <TableauDetail
        tableau="federation"
        vue="theoretical"
        periode="au 29 septembre 2026"
        titreActivations="Codes activés du jour"
        lignes={[]}
      />,
    );
    expect(screen.getByRole('columnheader', { name: 'Fédération' })).toHaveClass(
      'fr-cell--multiline',
      'multiligne',
    );
    unmount();

    enTetes('region', 'theoretical');
    expect(screen.getByRole('columnheader', { name: 'Région' })).not.toHaveClass(
      'fr-cell--multiline',
    );
  });
});
