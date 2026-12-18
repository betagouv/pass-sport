'use client';

import styles from './styles.module.scss';

import { Breadcrumb } from '@codegouvfr/react-dsfr/Breadcrumb';
import { usePathname } from 'next/navigation';
import cn from 'classnames';
import { useIsNotFound } from '@/app/hooks/use-is-not-found';

export const NAVIGATION_ITEM_MAP: { [key: string]: string } = {
  '/v2/une-question': 'Une question ?',
  '/v2/tout-savoir-sur-le-pass-sport': 'Tout savoir sur le pass Sport',
  '/v2/trouver-un-club': 'Trouver un club partenaire',
  '/v2/politique-de-confidentialite': 'Politique de confidentialité',
  '/v2/mentions-legales': 'Mentions légales',
  '/v2/plan-du-site': 'Plan du site',
  '/v2/accessibilite': 'Accessibilité',
  '/v2/jeunes-et-parents': 'Jeunes et parents',
  '/v2/structures': 'Structures sportives',
  '/v2/test-eligibilite': 'Demande du code pass Sport',
  '/v2/test-eligibilite/hors-france-connect': 'Demander mon pass Sport',
  '/tableau-de-bord': 'Tableau de bord',
  '/tableau-de-bord-public': 'Tableau de bord',
};

const CLUB_DETAILS_ROUTE_PREFIX = '/v2/trouver-un-club/';

export default function PassSportBreadcrumbStandard({ closed }: { closed: boolean }) {
  // The dashboard segment is its access key: never display it.
  const paths = usePathname()?.replace(/^(\/tableau-de-bord(?:-public)?)\/.*/, '$1');

  const internalRoutes = ['/', '/v2/accueil'].filter((route): route is string => route !== null);

  const notFound = useIsNotFound({
    internalRoutes,
    navigationItemsMap: Object.keys(NAVIGATION_ITEM_MAP),
    dynamicRoutePrefixes: [
      CLUB_DETAILS_ROUTE_PREFIX,
      '/tableau-de-bord/',
      '/tableau-de-bord-public/',
    ],
  });

  if (!paths || internalRoutes.includes(paths) || notFound) {
    return null;
  }

  if (!!NAVIGATION_ITEM_MAP[paths]) {
    return (
      <div className={cn(styles.container)}>
        <div>
          <Breadcrumb
            homeLinkProps={{ href: '/v2/accueil' }}
            currentPageLabel={
              closed && paths === '/v2/test-eligibilite'
                ? 'Retrouver mon code pass Sport'
                : NAVIGATION_ITEM_MAP[paths]
            }
            segments={[]}
          />
        </div>
      </div>
    );
  }

  const pathNames = paths.split('/');
  const clubName = decodeURIComponent(pathNames[pathNames.length - 1]);

  return (
    <div className={styles.container}>
      <Breadcrumb
        homeLinkProps={{ href: '/v2/accueil' }}
        currentPageLabel={clubName}
        segments={[
          {
            label: 'Trouver un club partenaire',
            linkProps: { href: '/v2/trouver-un-club' },
          },
        ]}
      />
    </div>
  );
}
