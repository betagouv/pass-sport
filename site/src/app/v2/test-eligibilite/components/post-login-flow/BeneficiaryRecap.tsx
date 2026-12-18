import { format, parse } from 'date-fns';
import type { ReactNode } from 'react';
import Link from 'next/link';
import type { BeneficiaryResult, Verdict } from '@/app/services/applications';
import type { PivotIdentity } from '@/app/services/eligibility-job';
import Card from '@codegouvfr/react-dsfr/Card';
import { Badge } from '@codegouvfr/react-dsfr/Badge';
import type { AlertProps } from '@codegouvfr/react-dsfr/Alert';
import CodePdfDownloadLink from './CodePdfDownloadLink';
import RelanceButton from './RelanceButton';
import { canRerun } from '@/app/services/relance';
import TrackEventOnMount from '@/app/components/track-event-on-mount/TrackEventOnMount';
import { MATOMO_CATEGORY } from '@/utils/matomo-category';

const BIRTHDATE_INPUT_FORMAT = 'yyyy-MM-dd';
const BIRTHDATE_DISPLAY_FORMAT = 'dd/MM/yyyy';

const formatBirthdate = (birthdate: string): string =>
  format(parse(birthdate, BIRTHDATE_INPUT_FORMAT, new Date()), BIRTHDATE_DISPLAY_FORMAT);

const countBeneficiariesByVerdict = (beneficiaries: BeneficiaryResult[]): [Verdict, number][] => {
  const countByVerdict = new Map<Verdict, number>();
  beneficiaries.forEach(({ verdict }) =>
    countByVerdict.set(verdict, (countByVerdict.get(verdict) ?? 0) + 1),
  );
  return Array.from(countByVerdict);
};

export type AllocataireIdentity = Pick<
  PivotIdentity,
  'given_name' | 'family_name' | 'birthdate' | 'email'
>;

const formatIdentity = (
  familyName: string | null | undefined,
  givenName: string | null | undefined,
  birthdate: string | null | undefined,
  fallback: string,
): string => {
  const name = [familyName, givenName].filter(Boolean).join(' ') || fallback;
  return birthdate ? `${name}, né(e) le ${formatBirthdate(birthdate)}` : name;
};

const who = (b: BeneficiaryResult, allocataireIdentity: AllocataireIdentity): string => {
  if (b.source === 'self') {
    const { given_name, family_name, birthdate } = allocataireIdentity;
    return formatIdentity(family_name, given_name, birthdate, '');
  }
  return formatIdentity(b.familyName, b.givenName, b.birthdate, 'Votre enfant');
};

type StatusDisplay = {
  severity: AlertProps.Severity;
  label: string;
};

const ELIGIBLE: StatusDisplay = { severity: 'success', label: 'Eligible' };
const PROCESSING: StatusDisplay = { severity: 'info', label: 'En cours de traitement' };

const STATUS_DISPLAYS_BY_VERDICT: Record<Verdict, StatusDisplay[]> = {
  eligible_confirmed: [ELIGIBLE],
  eligible_confirmed_but_email_not_matching: [PROCESSING],
  eligible_pending: [ELIGIBLE, { severity: 'info', label: 'Code en cours de création' }],
  not_eligible: [{ severity: 'error', label: 'Non-Eligible' }],
};

const CODE_NOT_CREATED: StatusDisplay = { severity: 'info', label: 'Code non créé' };

export const PENDING_CODE_MESSAGE =
  'Vous allez recevoir votre code individuel par courrier électronique à l’adresse email FranceConnect dans les prochains jours. Si vous n’avez pas reçu votre code dans les 72 heures, vous pourrez le retrouver dans votre espace en FranceConnect.';

const CLOSED_PENDING_MESSAGE =
  'La campagne pass Sport s’est terminée avant la création de votre code. Aucun code ne sera créé.';

const CLOSED_MAILED_CODE_MESSAGE =
  'Votre code vous a été envoyé par courrier électronique. Pensez à vérifier vos courriers indésirables.';

const verdictMessage = (b: BeneficiaryResult, closed: boolean): ReactNode => {
  switch (b.verdict) {
    case 'eligible_confirmed':
      // Rows written before the code was stored carry a verdict but no code — for those,
      // the email stays the only place it can be read.
      return b.code ? (
        <>
          Le code pass Sport suivant est disponible&nbsp;: <strong>{b.code}</strong>.
        </>
      ) : closed ? (
        CLOSED_MAILED_CODE_MESSAGE
      ) : (
        PENDING_CODE_MESSAGE
      );
    case 'eligible_pending':
      return closed ? CLOSED_PENDING_MESSAGE : PENDING_CODE_MESSAGE;
    case 'not_eligible':
      return (
        <>
          Vos informations ont été trouvées, mais vous ne remplissez pas les conditions requises
          pour bénéficier du pass Sport cette année. Si vous pensez qu’il s’agit d’une erreur, nous
          vous invitons à vérifier votre situation auprès de l’organisme concerné.{' '}
          {closed && (
            <>La campagne pass Sport étant fermée, il n’est plus possible d’obtenir un code. </>
          )}
          Consultez la{' '}
          <Link href="/v2/une-question" className="fr-link">
            FAQ
          </Link>
          .
        </>
      );
    case 'eligible_confirmed_but_email_not_matching':
      return 'Aucun résultat n’est disponible pour le moment pour cette personne.';
  }
};

// /api/france-connect/pdf re-derives the allocataire's own identity from the FranceConnect
// session; for an 'enfant' it instead re-derives it from application_results_by_sub, keyed by
// the row's position in findResultsForSub's result set so the route knows which of the caller's
// own children to serve — hence the `beneficiary` query param here for 'enfant' rows, and none
// for 'self'. A position is opaque and not replayable, unlike the code it replaced, which ended
// up verbatim in nginx access logs, browser history and any Referer header.
const downloadLink = (b: BeneficiaryResult, index: number): ReactNode | undefined => {
  if (b.verdict !== 'eligible_confirmed' || !b.code) {
    return undefined;
  }
  const href =
    b.source === 'self'
      ? '/api/france-connect/pdf'
      : `/api/france-connect/pdf?beneficiary=${index}`;
  return <CodePdfDownloadLink href={href} filename={`Pass Sport ${b.givenName}.pdf`} />;
};

const StatusBadgesFor = ({ displays }: { displays: StatusDisplay[] }) => (
  <ul className="fr-badges-group">
    {displays.map(({ severity, label }) => (
      <li key={label}>
        <Badge severity={severity}>{label}</Badge>
      </li>
    ))}
  </ul>
);

export const StatusBadge = ({ verdict, closed }: { verdict: Verdict; closed: boolean }) => (
  <StatusBadgesFor
    displays={
      closed && verdict === 'eligible_pending'
        ? [CODE_NOT_CREATED]
        : STATUS_DISPLAYS_BY_VERDICT[verdict]
    }
  />
);

export const ProcessingBadge = () => <StatusBadgesFor displays={[PROCESSING]} />;

interface Props {
  beneficiaries: BeneficiaryResult[];
  allocataireIdentity: AllocataireIdentity;
  // Submission/processing date of the underlying job, e.g. "Demande soumise le 12/03/2024
  // à 10:23:45." — rendered as a subtitle under the section title rather than as a standalone
  // paragraph further down the page, so it reads as part of "Résultat de votre demande" instead
  // of a disconnected footnote.
  jobInfo?: ReactNode;
  relanceAvailableAt?: string | null;
  relanceEnabled?: boolean;
  relanceAllowlistOnly?: boolean;
  // The campaign is over: existing codes only, nothing more to wait for or to relaunch.
  closed?: boolean;
}

export default function BeneficiaryRecap({
  beneficiaries,
  allocataireIdentity,
  jobInfo,
  relanceAvailableAt = null,
  relanceEnabled = false,
  relanceAllowlistOnly = false,
  closed = false,
}: Props) {
  if (beneficiaries.length === 0) {
    return (
      <div className="fr-alert fr-alert--info fr-mb-3w">
        <TrackEventOnMount
          category={MATOMO_CATEGORY.franceConnectRequest}
          action="résultat"
          name="aucun bénéficiaire trouvé"
        />
        <h2 className="fr-alert__title">{closed ? 'Aucun code trouvé' : 'Demande enregistrée'}</h2>
        <p>
          {closed
            ? 'Aucun code pass Sport n’est rattaché à ce compte FranceConnect. La campagne étant fermée, il n’est plus possible d’en demander un.'
            : 'Après vérification, nous n’avons pas retrouvé vos informations dans les bases de données des bénéficiaires, avec les informations saisies.'}{' '}
          Consultez la{' '}
          <Link href="/v2/une-question" className="fr-link">
            FAQ
          </Link>
          .
        </p>
      </div>
    );
  }

  return (
    <section className="fr-mb-3w">
      {countBeneficiariesByVerdict(beneficiaries).map(([verdict, count]) => (
        <TrackEventOnMount
          key={verdict}
          category={MATOMO_CATEGORY.franceConnectRequest}
          action="résultat"
          name={verdict}
          value={count}
        />
      ))}
      <h2 className="fr-h4 fr-mb-1w">Résultat de votre demande</h2>
      {jobInfo && <p className="fr-text--sm fr-mb-3w">{jobInfo}</p>}

      {beneficiaries.map((b, i) => (
        <Card
          key={`${b.source}-${i}`}
          className="fr-mb-6w"
          border
          title={who(b, allocataireIdentity)}
          titleAs="h3"
          start={<StatusBadge verdict={b.verdict} closed={closed} />}
          desc={verdictMessage(b, closed)}
          classes={{ desc: 'fr-text--md' }}
          end={downloadLink(b, i)}
        />
      ))}

      {!closed && relanceEnabled && canRerun(beneficiaries, relanceAllowlistOnly) && (
        <RelanceButton availableAt={relanceAvailableAt} />
      )}
    </section>
  );
}
