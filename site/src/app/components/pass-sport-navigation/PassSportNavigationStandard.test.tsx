import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import { useSimplifiedEligibilityTestUsage } from '@/app/hooks/use-simplified-eligibility-test-usage';
import PassSportNavigation from './PassSportNavigationStandard';

jest.mock('next/navigation', () => ({ usePathname: () => '/v2/accueil' }));

jest.mock('../../constants/env', () => ({ CODES_OBTAINABLE: true }));

jest.mock('../../hooks/use-simplified-eligibility-test-usage', () => ({
  useSimplifiedEligibilityTestUsage: jest.fn(),
}));

const hasUsedTheTest = (hasAlreadyUsed: boolean) =>
  (useSimplifiedEligibilityTestUsage as jest.Mock).mockReturnValue({ hasAlreadyUsed });

const quickAccess = (container: HTMLElement) =>
  container.querySelector('.fr-header__tools-links a');

describe('PassSportNavigation quick access', () => {
  it.each([true, false])(
    'leads everyone to their code once closed, test already used: %s',
    (used) => {
      hasUsedTheTest(used);
      const { container } = render(<PassSportNavigation closed />);

      expect(quickAccess(container)).toHaveTextContent('Retrouver mon code');
      expect(quickAccess(container)).toHaveAttribute('href', '/v2/test-eligibilite');
    },
  );

  it('stays next to the logout once closed, for a logged-in usager', () => {
    hasUsedTheTest(false);
    const { container } = render(<PassSportNavigation pocUserName="Velmorak OSTRENYA" closed />);

    expect(quickAccess(container)).toHaveTextContent('Retrouver mon code');
    expect(container.querySelector('.fr-header__tools-links button')).toHaveTextContent(
      'Se déconnecter',
    );
  });

  it('is kept for whoever already used the test while the campaign is open', () => {
    hasUsedTheTest(true);
    const { container } = render(<PassSportNavigation closed={false} />);

    expect(quickAccess(container)).toHaveTextContent('Accéder à ma demande');
  });

  it('is hidden from newcomers while the campaign is open', () => {
    hasUsedTheTest(false);
    const { container } = render(<PassSportNavigation closed={false} />);

    expect(quickAccess(container)).toBeNull();
    expect(screen.queryByText('Retrouver mon code')).not.toBeInTheDocument();
  });
});
