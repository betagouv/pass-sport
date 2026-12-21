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
  it.each([true, false])('leads nobody to a request once closed, test already used: %s', (used) => {
    hasUsedTheTest(used);
    const { container } = render(<PassSportNavigation closed />);

    expect(quickAccess(container)).toBeNull();
  });

  it('leaves only the logout once closed, for a usager still logged in', () => {
    hasUsedTheTest(false);
    const { container } = render(<PassSportNavigation pocUserName="Velmorak OSTRENYA" closed />);

    expect(quickAccess(container)).toBeNull();
    expect(screen.queryByText('Ma demande')).not.toBeInTheDocument();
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
  });
});
