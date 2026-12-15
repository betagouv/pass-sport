import { Metadata } from 'next';
import Notice from '@codegouvfr/react-dsfr/Notice';
import { Alert } from '@codegouvfr/react-dsfr/Alert';
import { SKIP_LINKS_ID } from '@/app/constants/skip-links';
import FranceConnectSection from './components/FranceConnectSection';
import NoFranceConnectSection from './components/NoFranceConnectSection';
import EnqueueRetry from './components/post-login-flow/EnqueueRetry';
import ResultPanel from './components/post-login-flow/ResultPanel';
import BeneficiaryRecap from './components/post-login-flow/BeneficiaryRecap';
import DnDossierButton from './components/post-login-flow/DnDossierButton';
import { loadPocResult } from '@/app/api/france-connect/session';
import { findJobForSub } from '@/app/services/queue';
import { findApplicationForSub, findResultsForSub } from '@/app/services/applications';
import { relanceAvailableAtForSub } from '@/app/services/relance-availability';
import { findDnDossierForSub } from '@/app/services/dn-dossier';
import { canOfferDnDossier, stableDossierLink } from '@/app/services/dn-dossier-rules';
import {
  FC_DEBUGGING_ONLY,
  FC_DN_DOSSIER_ENABLED,
  FC_DN_DOSSIER_EXISTING_ONLY,
  FC_RELANCE_ALLOWLIST_ONLY,
  FC_RELANCE_ENABLED,
  IS_LOCAL_ENV,
  PARCOURS_FC_ENABLED,
  PARCOURS_HORS_FC_ENABLED,
} from '@/app/constants/env';
import {
  FRANCE_CONNECT_MAINTENANCE,
  HORS_FRANCE_CONNECT_MAINTENANCE,
} from './constants/maintenance';
import styles from './styles.module.scss';
import TrackEventOnMount from '@/app/components/track-event-on-mount/TrackEventOnMount';
import { MATOMO_CATEGORY } from '@/utils/matomo-category';
import { isPasSportClosed } from '@/utils/closure';

export const metadata: Metadata = {
  title: 'Récupération du code | pass Sport',
  description: 'Démonstrateur : connexion FranceConnect puis appel API Particulier côté serveur.',
};

// Internal error keys, then the OpenID Connect errors FranceConnect can hand back on
// the redirect_uri (qualification criterion 24) — every one of them needs a sentence
// the user can act on rather than the raw code.
const ERROR_MESSAGES: Record<string, string> = {
  login: 'Impossible de démarrer la connexion FranceConnect.',
  state: 'Échec de la vérification de sécurité (state). Veuillez réessayer.',
  callback: "Erreur lors de l'échange avec FranceConnect ou API Particulier.",
  enqueue:
    "Vous êtes bien connecté, mais votre demande n'a pas pu être enregistrée. Veuillez la relancer.",
  identity: "FranceConnect n'a pas transmis les informations d'identité attendues.",
  logout_state: 'Vous avez été déconnecté (vérification de sécurité incomplète).',
  access_denied: 'Vous avez refusé la connexion FranceConnect.',
  invalid_request: 'La demande de connexion était incomplète. Veuillez réessayer.',
  invalid_scope: 'La demande de connexion portait sur des données non autorisées.',
  invalid_client: "Le service n'est pas correctement déclaré auprès de FranceConnect.",
  unauthorized_client: "Le service n'est pas autorisé à utiliser cette connexion.",
  unsupported_response_type: 'Ce type de connexion FranceConnect n’est pas pris en charge.',
  server_error: 'FranceConnect a rencontré une erreur. Veuillez réessayer dans un instant.',
  temporarily_unavailable:
    'FranceConnect est momentanément indisponible. Veuillez réessayer plus tard.',
  login_required: 'Votre connexion FranceConnect a expiré. Veuillez vous reconnecter.',
  consent_required: 'Vous devez accepter le partage de vos données pour continuer.',
  interaction_required: 'FranceConnect a besoin d’une action de votre part pour continuer.',
};

// Rendered on the server, where the container clock is UTC — so pin the timezone
// explicitly, otherwise the displayed hour is off for the user. fr-FR `short` gives
// DD/MM/YYYY, `medium` gives HH:MM:SS.
const formatJobDate = (ms: number | undefined): { iso: string; label: string } | null => {
  if (ms === undefined || Number.isNaN(ms)) {
    return null;
  }
  const date = new Date(ms);
  return {
    iso: date.toISOString(),
    label: new Intl.DateTimeFormat('fr-FR', {
      dateStyle: 'short',
      timeStyle: 'medium',
      timeZone: 'Europe/Paris',
    }).format(date),
  };
};

interface Props {
  searchParams: Promise<{ error?: string; status?: string }>;
}

export default async function PocFcApiParticulier({ searchParams }: Props) {
  const { error, status } = await searchParams;
  const closed = isPasSportClosed();
  const result = await loadPocResult();
  const existingJob = result ? await findJobForSub(result.sub) : null;
  const results = result ? await findResultsForSub(result.sub) : [];
  const relanceAvailableAt =
    result && FC_RELANCE_ENABLED && !closed ? await relanceAvailableAtForSub(result.sub) : null;
  const dnDossier = result && FC_DN_DOSSIER_ENABLED ? await findDnDossierForSub(result.sub) : null;
  const hasDnDossier = dnDossier !== null;
  // Never the dossier itself: a prefilled one's URL is the key to it.
  const dnDossierLink = stableDossierLink(dnDossier);
  const lastVerdict =
    result && FC_DN_DOSSIER_ENABLED
      ? ((await findApplicationForSub(result.sub))?.lastApplication ?? null)
      : null;
  const dnDossierOffered =
    FC_DN_DOSSIER_ENABLED &&
    (closed
      ? dnDossierLink !== null
      : canOfferDnDossier({
          hasDossier: hasDnDossier,
          lastVerdict,
          existingOnly: FC_DN_DOSSIER_EXISTING_ONLY,
        }));

  // Raw FranceConnect identity + API Particulier response dumps (including their
  // errors) are debug-only and restricted to the local environment.
  const debuggingEnabled = IS_LOCAL_ENV && process.env.API_PARTICULIER_DEBUGGING_ENABLED === 'true';
  const existingJobDate = formatJobDate(existingJob?.createdAt);

  // The two sources carry different instants: the BullMQ record holds the enqueue
  // time, while Postgres holds the moment the rows were committed. Word the line to
  // match rather than calling both "enregistrée".
  const existingJobDateLabel =
    existingJob?.state === 'processed' ? 'Demande prise en compte le' : 'Demande soumise le';
  const existingJobInfo = existingJobDate ? (
    <>
      {existingJobDateLabel} <time dateTime={existingJobDate.iso}>{existingJobDate.label}</time>.
    </>
  ) : null;

  return (
    <main
      className="fr-container fr-py-6w"
      tabIndex={-1}
      id={SKIP_LINKS_ID.mainContent}
      role="main"
    >
      <h1>{closed ? 'Retrouver mon code pass Sport' : 'Demande du code pass Sport'}</h1>

      {status === 'ok' && (
        <TrackEventOnMount
          category={MATOMO_CATEGORY.franceConnectRequest}
          action="connexion réussie"
        />
      )}

      {status === 'loggedout' && (
        <TrackEventOnMount category={MATOMO_CATEGORY.franceConnectRequest} action="déconnexion" />
      )}

      {error && (
        <TrackEventOnMount
          category={MATOMO_CATEGORY.franceConnectRequest}
          action="connexion en erreur"
          name={Object.keys(ERROR_MESSAGES).includes(error) ? error : 'inconnue'}
        />
      )}

      {error && (
        <div className="fr-alert fr-alert--error fr-my-3w">
          <p>{ERROR_MESSAGES[error] ?? `Une erreur est survenue (${error}).`}</p>
        </div>
      )}

      {status === 'loggedout' && (
        <Notice severity="info" className="fr-my-3w" isClosable title="Vous avez été déconnecté." />
      )}

      {!result ? (
        <section className={styles.section}>
          {PARCOURS_FC_ENABLED && !closed && (
            <Notice
              severity="info"
              className="fr-mb-3w"
              title="Connectez-vous avec FranceConnect"
              description={
                <>
                  Nous vérifierons votre situation et celle de vos enfants directement auprès des
                  administrations en charge, sans rien vous demander d&apos;autre. Si
                  l&apos;information est disponible, vous n&apos;aurez pas de justificatifs à
                  fournir. <br /> À savoir : pour un bénéficiaire de l’AAH ou un étudiant boursier,
                  utilisez votre propre compte FranceConnect, et non celui de vos parents.
                </>
              }
            />
          )}

          <div className="fr-grid-row fr-grid-row--center fr-my-4w">
            <div className={`fr-col-12 fr-col-md-8 ${styles.choices}`}>
              <h2 className="fr-h4">S&apos;authentifier avec FranceConnect</h2>
              <p className="fr-mb-1w">
                {closed
                  ? 'Pour retrouver un code déjà obtenu, connectez-vous avec le compte FranceConnect utilisé lors de votre demande.'
                  : 'Pour obtenir un code pass Sport, vous devez vous connecter avec le compte FranceConnect de la personne qui bénéficie de l’aide.'}
              </p>

              {/* Wording imposed by the FranceConnect FS qualification (criterion 1):
                  it must appear verbatim, directly above the button. */}
              <p className="fr-mb-3w">
                FranceConnect est la solution proposée par l’État pour sécuriser et simplifier la
                connexion à vos services en ligne.
              </p>

              {PARCOURS_FC_ENABLED ? (
                <FranceConnectSection />
              ) : (
                <Notice
                  severity="warning"
                  title={FRANCE_CONNECT_MAINTENANCE.title}
                  description={FRANCE_CONNECT_MAINTENANCE.description}
                />
              )}

              {!closed && (
                <>
                  <p className={`fr-my-6w ${styles.separator}`}>OU</p>

                  <h2 className="fr-h4">
                    Je ne souhaite pas profiter des avantages de la solution sécurisée
                    FranceConnect.
                  </h2>
                  <p className="fr-mb-3w">
                    Je renseigne moi-même l&apos;ensemble des informations nécessaires pour vérifier
                    l&apos;éligibilité de chacun de mes enfants. Si mes informations ne sont pas
                    exactes, je n&apos;ai pas la garantie de pouvoir récupérer mon code.
                  </p>

                  {PARCOURS_HORS_FC_ENABLED && !FC_DEBUGGING_ONLY ? (
                    <NoFranceConnectSection />
                  ) : (
                    <Notice
                      severity="warning"
                      title={HORS_FRANCE_CONNECT_MAINTENANCE.title}
                      description={HORS_FRANCE_CONNECT_MAINTENANCE.description}
                    />
                  )}
                </>
              )}
            </div>
          </div>
        </section>
      ) : (
        <section className={styles.section}>
          <Alert
            severity="success"
            small={false}
            closable
            as="h2"
            title="Connexion FranceConnect réussie"
            className="fr-mb-3w"
          />

          {debuggingEnabled && (
            <>
              <h2 className="fr-h4">Identité FranceConnect</h2>
              <pre className={styles.payload}>{JSON.stringify(result.identity, null, 2)}</pre>
            </>
          )}

          {closed ? (
            <BeneficiaryRecap
              beneficiaries={results}
              allocataireIdentity={result.identity}
              jobInfo={existingJobInfo}
              closed
            />
          ) : existingJob ? (
            // Rows exist only once the worker committed, so this is the verdict itself rather
            // than a status. Below that threshold the polling panel takes over and swaps itself
            // for the recap the moment they land, with no reload — so a returning user and a
            // just-redirected one read exactly the same thing.
            results.length > 0 ? (
              <BeneficiaryRecap
                beneficiaries={results}
                allocataireIdentity={result.identity}
                jobInfo={existingJobInfo}
                relanceAvailableAt={relanceAvailableAt?.toISOString() ?? null}
                relanceEnabled={FC_RELANCE_ENABLED}
                relanceAllowlistOnly={FC_RELANCE_ALLOWLIST_ONLY}
              />
            ) : (
              <ResultPanel
                allocataireIdentity={result.identity}
                jobInfo={existingJobInfo}
                relanceAvailableAt={relanceAvailableAt?.toISOString() ?? null}
                relanceEnabled={FC_RELANCE_ENABLED}
                relanceAllowlistOnly={FC_RELANCE_ALLOWLIST_ONLY}
              />
            )
          ) : (
            // The callback enqueues before redirecting here, so this is only reachable when
            // that enqueue failed.
            <EnqueueRetry allocataireIdentity={result.identity} jobInfo={existingJobInfo} />
          )}

          {/* Whatever the verdicts, but not before an hour has passed since the last one. */}
          {dnDossierOffered && (
            <DnDossierButton hasDossier={hasDnDossier} link={dnDossierLink} closed={closed} />
          )}
          {/* Logout moved to the header quick-access item ("Se déconnecter"),
              shown while the POC session is live (see the root layout). */}
        </section>
      )}
    </main>
  );
}
