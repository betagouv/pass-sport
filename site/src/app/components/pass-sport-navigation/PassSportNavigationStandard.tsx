'use client';

import { FOOTER_BRAND_TOP } from '@/app/constants/footer-brand-top';
import Header, { type HeaderProps } from '@codegouvfr/react-dsfr/Header';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { navigationItemStandard, NavigationItem } from './navigation';
import styles from './styles.module.scss';
import { useUpdateList } from '@/app/hooks/accessibility/use-update-list';
import React, { useRef } from 'react';
import { HEADER_CLASSES } from '@/app/constants/dsfr-classes';
import { useReplaceTitlesByAriaLabels } from '@/app/hooks/accessibility/use-replace-titles-by-aria-labels';
import { useRemoveHeaderThemeControls } from '@/app/hooks/accessibility/use-remove-header-theme-controls';
import Notice from '@codegouvfr/react-dsfr/Notice';
import { CODES_OBTAINABLE } from '@/app/constants/env';
import { useSimplifiedEligibilityTestUsage } from '@/app/hooks/use-simplified-eligibility-test-usage';

interface Props {
  // POC FranceConnect + API Particulier: while a session is live (read server-side in
  // the root layout), the header shows the user's civil name — qualification criterion
  // 18 asks that a connected user can tell at a glance who they are connected as — plus
  // a "Se déconnecter" quick-access item. Undefined means no session.
  pocUserName?: string;
  // Shown under pocUserName. Absent only when FranceConnect served no email.
  pocUserEmail?: string;
  closed: boolean;
}

// Route that destroys the POC session then server-redirects to the FranceConnect
// session/end endpoint (mode 2). Uses a Button quick-access item + a full-page
// navigation on purpose: the registered DSFR Link is next/link, whose client-side
// RSC fetch cannot follow the external FranceConnect redirect.
const POC_LOGOUT_PATH = '/api/france-connect/logout';
const BASE_DOMAIN = process.env.NEXT_PUBLIC_BASE_DOMAIN;

export default function PassSportNavigation({ pocUserName, pocUserEmail, closed }: Props) {
  const paths: string | null = usePathname();
  const { hasAlreadyUsed: hasAlreadyUsedSimplifiedEligibilityTest } =
    useSimplifiedEligibilityTestUsage();

  const isActive = (path: string) => {
    const pathWithoutQuery = path.split('?')[0];
    return !!(paths && paths.includes(pathWithoutQuery));
  };

  // Only reachable while a POC session is live, so the entry only makes sense in the
  // navigation bar for a connected user — unlike the rest of navigationItemStandard,
  // which is the same for everyone.
  const navigationItems: NavigationItem[] =
    pocUserName && !closed
      ? [
          ...navigationItemStandard,
          {
            link: '/v2/test-eligibilite?status=ok',
            text: 'Ma demande',
          },
        ]
      : navigationItemStandard;

  const requestAccess: HeaderProps.QuickAccessItem = {
    iconId: 'fr-icon-article-fill',
    linkProps: {
      href: '/v2/test-eligibilite',
    },
    text: 'Accéder à ma demande',
  };

  const headerRef = useRef<HTMLDivElement | null>(null);
  const headerContainerRef = useRef<HTMLDivElement | null>(null);

  useUpdateList({
    parentRef: headerRef,
    role: 'none',
    listSelector: HEADER_CLASSES.list,
  });

  useReplaceTitlesByAriaLabels({
    parentRef: headerRef,
    elementsToUpdate: [
      {
        selector: HEADER_CLASSES.closeButton,
        ariaLabel: 'Fermer le menu de navigation',
      },
      {
        selector: HEADER_CLASSES.menuButton,
        ariaLabel: 'Menu de navigation',
      },
    ],
  });

  useRemoveHeaderThemeControls(headerContainerRef);

  return (
    <div ref={headerContainerRef}>
      <Header
        ref={headerRef}
        className={styles.header}
        classes={{
          service: styles.service,
        }}
        brandTop={FOOTER_BRAND_TOP}
        serviceTitle="pass Sport"
        serviceTagline="Une aide financière pour encourager la pratique des jeunes"
        // @ts-ignore
        homeLinkProps={{
          href: '/v2/accueil',
          'aria-label': `Retourner sur la page d'accueil du pass Sport`,
        }}
        quickAccessItems={
          pocUserName
            ? [
                // Plain node rather than a quick-access link: there is no account space
                // to navigate to, so the identity must read as a status, not a control.
                <p key="poc-identity" className={styles['poc-identity']}>
                  <span>
                    <span className="fr-icon-account-line" aria-hidden="true" /> {pocUserName}
                    {pocUserEmail && (
                      <>
                        <br />
                        {pocUserEmail}
                      </>
                    )}
                  </span>
                </p>,
                {
                  iconId: 'fr-icon-logout-box-r-line',
                  text: 'Se déconnecter',
                  buttonProps: {
                    onClick: () => {
                      window.location.assign(new URL(POC_LOGOUT_PATH, BASE_DOMAIN));
                    },
                  },
                },
              ]
            : !closed && CODES_OBTAINABLE && hasAlreadyUsedSimplifiedEligibilityTest
              ? [requestAccess]
              : []
        }
        navigation={navigationItems.map((item) => ({
          isActive: isActive(item.link),
          linkProps: {
            href: item.link,
            target: !!item.isExternal ? '_blank' : '_self',
            ...(item.ariaLabel && { 'aria-label': item.ariaLabel }),
            ...(item.title && { title: item.title }),
          },
          text: item.text,
        }))}
      />
      {closed ? (
        <Notice
          severity="info"
          title={
            <>
              La campagne pass Sport 2026 est terminée depuis le 31 décembre 2026. Néanmoins, les
              structures sportives peuvent enregistrer les codes pass Sport sur{' '}
              <Link
                href="https://associations.gouv.fr/le-compte-asso"
                target="_blank"
                rel="noopener external"
                title="le Compte Asso - nouvelle fenêtre"
              >
                le Compte Asso
              </Link>{' '}
              jusqu&apos;au 31 janvier 2027.
            </>
          }
        />
      ) : (
        <Notice
          severity="info"
          title="Le service pass Sport est momentanément indisponible. Nous vous prions de nous excuser pour la gêne occasionnée."
        />
      )}
    </div>
  );
}
