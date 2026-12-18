import React from 'react';

export type NavigationItem = {
  link: string;
  text: string | JSX.Element;
  isExternal?: boolean;
  title?: string;
  ariaLabel?: string;
};

export const navigationItemStandard: NavigationItem[] = [
  {
    link: '/v2/accueil',
    text: (
      <>
        <span className="fr-pr-1w ri-home-line" aria-hidden="true"></span>
        Accueil
      </>
    ),
  },
  {
    link: '/v2/jeunes-et-parents',
    text: 'Jeunes et parents',
  },
  {
    link: '/v2/structures',
    text: 'Structures sportives',
  },
  // todo: enable later
  // {
  //   link: '/v2/partenaires',
  //   text: 'Partenaires',
  // },
  {
    link: '/v2/une-question',
    text: 'Une question ?',
  },
];
