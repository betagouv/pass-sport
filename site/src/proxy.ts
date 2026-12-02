import { NextRequest, NextResponse } from 'next/server';
import { isPasSportClosed } from '@/utils/date';
import { CODES_OBTAINABLE, FC_ENABLED_FOR_DEBUGGING } from '@/app/constants/env';
import { DASHBOARDS, type DashboardView, isDashboardKey } from '@/app/services/dashboard-access';

// /api/eligibility-test/ used to sit behind a shared secret. It bought nothing: the form
// is a public page, so whatever calls that route on its behalf is reachable by anyone too —
// the secret only moved which URL an abuser aims at. What the route is actually exposed to,
// a bruteforce of the n° d'allocataire, is answered by the rate limit at the infrastructure
// layer; and chaining /search into /confirm already closed the enumeration oracle.
export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64');

  const scriptSrc =
    process.env.NODE_ENV === 'production'
      ? `'self' 'nonce-${nonce}' 'strict-dynamic'`
      : `'self' 'unsafe-inline' 'unsafe-eval'`;

  const cspHeader = `
    default-src 'self';
    script-src 'report-sample' ${scriptSrc} https://client.crisp.chat/ https://stats.beta.gouv.fr/matomo.js https://tarteaucitron.io/ https://cdn.tarteaucitron.io/ https://cdntag.tarteaucitron.io/;
    style-src 'report-sample' 'unsafe-inline' 'self' https://unpkg.com https://client.crisp.chat/ https://cdn.tarteaucitron.io/;
    object-src 'none';
    frame-ancestors 'none';
    base-uri 'self';
    form-action 'self';
    connect-src 'self' https://sentry.incubateur.net https://client.crisp.chat/ wss://client.relay.crisp.chat/ https://sports-sgsocialgouv.opendatasoft.com https://stats.beta.gouv.fr https://logs.tarteaucitron.io/ blob:;
    font-src 'self' https://client.crisp.chat/;
    frame-src 'self' https://player.vimeo.com https://pass-sport.crisp.help/ blob:;
    img-src 'self' data: https://image.crisp.chat/ https://client.crisp.chat/ https://storage.crisp.chat/ https://a.tile.openstreetmap.org https://b.tile.openstreetmap.org https://c.tile.openstreetmap.org https://i.vimeocdn.com https://unpkg.com https://tarteaucitron.io https://jedonnemonavis.numerique.gouv.fr/static/bouton-bleu-clair.svg https://stats.beta.gouv.fr;
    manifest-src 'self';
    media-src 'self';
    report-uri https://66ab4d8ba05c71ef29160216.endpoint.csper.io/?v=1;
    worker-src 'none';
    upgrade-insecure-requests;
`;
  /**
   ** TODO : add trusted type policies
    require-trusted-types-for 'script';
    trusted-types react-dsfr react-dsfr-asap nextjs nextjs#bundler;
   */

  // Replace newline characters and spaces
  const contentSecurityPolicyHeaderValue = cspHeader.replace(/\s{2,}/g, ' ').trim();

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('X-Nonce', nonce);
  requestHeaders.set('Content-Security-Policy', contentSecurityPolicyHeaderValue);

  const response = NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  });

  response.headers.set('Content-Security-Policy', contentSecurityPolicyHeaderValue);

  const franceConnectPageReachable = CODES_OBTAINABLE || FC_ENABLED_FOR_DEBUGGING;

  const disabledRoutes = [
    '/v2/budget',
    '/v2/partenaires',
    ...(franceConnectPageReachable ? [] : ['/v2/test-eligibilite']),
    ...(CODES_OBTAINABLE ? [] : ['/v2/test-eligibilite/hors-france-connect']),
  ];

  const notFound = () =>
    NextResponse.rewrite(new URL('/v2/not-found', request.url), { status: 404 });

  if (disabledRoutes.some((route) => request.nextUrl.pathname.startsWith(route))) {
    return notFound();
  }

  const { pathname } = request.nextUrl;
  const dashboard = (Object.keys(DASHBOARDS) as DashboardView[]).find(
    (view) =>
      pathname === DASHBOARDS[view].path || pathname.startsWith(`${DASHBOARDS[view].path}/`),
  );
  if (dashboard) {
    const segments = pathname.slice(DASHBOARDS[dashboard].path.length + 1).split('/');
    if (segments.length !== 1 || !isDashboardKey(dashboard, segments[0])) {
      return notFound();
    }
    // The URL is the secret: never hand it over as a Referer, nor let a cache or an archive keep it.
    response.headers.set('Referrer-Policy', 'no-referrer');
    response.headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive');
    response.headers.set('Cache-Control', 'private, no-store');
    return response;
  }

  // When pass sport is closed, we want to redirect from certain pages to the homepage
  const pagesToRedirectFrom = [
    ...(isPasSportClosed()
      ? [
          '/v2/jeunes-et-parents',
          '/v2/structures',
          '/v2/partenaires',
          '/v2/trouver-un-club',
          ...(FC_ENABLED_FOR_DEBUGGING ? [] : ['/v2/test-eligibilite']),
          '/v2/test-eligibilite/hors-france-connect',
        ]
      : []),
  ];

  if (pagesToRedirectFrom.includes(request.nextUrl.pathname)) {
    return NextResponse.redirect(new URL('/v2/accueil', request.url));
  }

  return response;
}

export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - api (API routes)
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     */
    '/((?!api|_next/static|_next/image|favicon.ico).*)',
  ],
};
