import { Metadata } from 'next';
import styles from './styles.module.scss';
import { SKIP_LINKS_ID } from '@/app/constants/skip-links';
import PageTitle from '@/components/PageTitle/PageTitle';
import cn from 'classnames';
import Link from 'next/link';
import Image from 'next/image';
import basketball from '@/images/jeunes-et-parents/basketball.webp';
import code from '@/images/code.svg';
import { JEUNES_PARENTS_PAGE_ANCHORS } from '@/app/v2/jeunes-et-parents/constants/anchors';
import ObtainCodeButton from '@/app/v2/jeunes-et-parents/components/ObtainCodeButton';
import {
  CONTACT_PAGE_QUERYPARAMS,
  FAQ_PAGE_QUERY_PARAMS,
} from '@/app/constants/search-query-params';
import { DISPLAY_TYPE } from '@/app/constants/display-type';
import { AccordionsFaq } from '@/app/v2/jeunes-et-parents/components/AccordionsFaq';
import GuidingBlock from '@/app/components/guided-block/GuidingBlock';
import { isCampaignOver, isPasSportClosed } from '@/utils/closure';

const BENEF_FAQ_PATH = `/v2/une-question?${FAQ_PAGE_QUERY_PARAMS.displayType}=${DISPLAY_TYPE.BENEF}`;

export async function generateMetadata(): Promise<Metadata> {
  return {
    title: 'Jeunes et parents',
  };
}

export default function Page() {
  const closed = isPasSportClosed();
  const campaignOver = isCampaignOver();

  return (
    <main className={styles['container']} tabIndex={-1} id={SKIP_LINKS_ID.mainContent} role="main">
      <PageTitle title="Jeunes et parents" />

      <div className={cn(['fr-container', styles.container])}>
        <section className={styles['guiding-block__container']}>
          <GuidingBlock
            description="Le pass Sport permet de bénéficier d'une réduction immédiate de 50€ lors d'une inscription sportive. Ce dispositif est financé par le ministère chargé des Sports."
            variant="purple"
            fullWidth
            points={[
              {
                title: 'Trouvez une structure sportive partenaire',
                linkProps: {
                  href: `#${JEUNES_PARENTS_PAGE_ANCHORS.FIND_CLUB}`,
                },
              },
              ...(campaignOver
                ? []
                : [
                    {
                      title: 'Recevez ou demandez votre pass Sport',
                      linkProps: {
                        href: `#${JEUNES_PARENTS_PAGE_ANCHORS.RECEIVE_CODE}`,
                      },
                    },
                  ]),
              {
                title: 'Utilisez votre code',
                linkProps: {
                  href: `#${JEUNES_PARENTS_PAGE_ANCHORS.ACTIVATE_CODE}`,
                },
              },
            ]}
            knowMore={{
              title: 'A savoir',
              description: 'Vous pouvez utiliser votre pass Sport jusqu’au 31 décembre 2026.',
            }}
          />
        </section>

        <section id={JEUNES_PARENTS_PAGE_ANCHORS.FIND_CLUB} className={styles['find-club-section']}>
          <Image
            src={basketball}
            className={cn('fr-responsive-img', styles['find-club-section__image'])}
            alt=""
            loading="eager"
          />

          <div className={styles['find-club-section__description']}>
            <h2 className="fr-h1 fr-mb-0">Trouvez une structure sportive partenaire</h2>
            <p>
              Vous pouvez utiliser le pass Sport dans plus de 85 000 clubs, associations sportives
              et salles de sport partenaires, partout en France.
            </p>

            <p>
              Rapprochez-vous de votre club ou salle de sport avec votre pass Sport ou consultez la
              liste des structures sportives partenaires disponibles ci-dessous.
            </p>

            <ul className="list-style-type--none fr-pl-0">
              <li>
                <span>
                  <Link
                    href="/v2/trouver-un-club"
                    className="fr-link fr-icon-arrow-right-line fr-link--icon-right"
                  >
                    Liste de structures sportives partenaires
                  </Link>
                </span>
              </li>
              <li>
                <span>
                  <Link
                    href="https://www.handiguide.sports.gouv.fr/"
                    className="fr-link fr-icon-arrow-right-line fr-link--icon-right"
                    target="_blank"
                    aria-label="Ouvrir une nouvelle fenêtre vers le site HandiGuide"
                  >
                    HandiGuide des sports pour une liste de structures sportives accueillant des
                    personnes en situation de handicap
                  </Link>
                </span>
              </li>
            </ul>
          </div>
        </section>

        <section
          id={JEUNES_PARENTS_PAGE_ANCHORS.RECEIVE_CODE}
          className={styles['receive-code-section']}
        >
          <h2 className="fr-h1 fr-mb-0">
            {campaignOver ? 'Retrouvez votre code' : 'Recevez votre pass Sport'}
          </h2>
          {campaignOver ? (
            <p>
              La campagne pass Sport 2026 est terminée depuis le 31 décembre 2026. Il n&apos;est
              désormais plus possible de demander un code pass Sport.
            </p>
          ) : (
            <div>
              <p className="fr-mb-2w">
                Les codes pass Sport ont été envoyés par courrier électronique entre le 9 et le 13
                septembre 2026 aux personnes éligibles. Pensez à vérifier votre boîte de réception
                ainsi que vos courriers indésirables.
              </p>

              <p className="fr-mb-2w">
                Vous n&apos;avez pas reçu ou retrouvé votre code ? Testez votre éligibilité au pass
                Sport. Si vous êtes éligible, vous pouvez demander votre code directement en ligne,
                en vous connectant de préférence avec FranceConnect.
              </p>

              <p className="fr-mb-2w">
                Après confirmation de votre éligibilité, votre code vous sera envoyé automatiquement
                par courrier électronique dans un délai pouvant aller jusqu&apos;à 72 heures.
              </p>

              <p className="fr-mb-1w">
                Besoin d&apos;aide pour effectuer votre demande ? Vous pouvez être accompagné
                gratuitement dans vos démarches en ligne par une structure France Services ou vous
                rapprocher du Centre communal d&apos;action sociale (CCAS) de votre mairie.
              </p>
              {!closed && <ObtainCodeButton />}
            </div>
          )}
        </section>

        <section
          id={JEUNES_PARENTS_PAGE_ANCHORS.ACTIVATE_CODE}
          className={styles['activate-code-section']}
        >
          <Image
            src={code}
            className={cn('fr-responsive-img', styles['activate-code-section__image'])}
            alt=""
          />

          <div className={styles['activate-code-section__description']}>
            <h2 className="fr-h1">Utilisez votre code</h2>

            {campaignOver ? (
              <>
                <p>
                  Le pass Sport prend la forme d&apos;un code composé de 10 caractères
                  alphanumériques, différent de ceux utilisés en 2025.
                </p>

                <p>
                  Lors de la campagne 2026, ce code devait être présenté à votre club ou salle de
                  sport partenaire au moment de l&apos;inscription. La structure déduisait alors
                  automatiquement les 50 € du montant de la licence ou de l&apos;abonnement sportif.
                </p>

                <p className="fr-text--bold">
                  La campagne pass Sport 2026 a pris fin le 31 décembre 2026.
                </p>
              </>
            ) : (
              <>
                <p>
                  Le pass Sport prend la forme d&apos;un code composé de 10 caractères
                  alphanumériques, différents de ceux de 2025.
                </p>

                <p>
                  Pour l&apos;utiliser, il suffira de{' '}
                  <span className="fr-text--bold">
                    présenter votre code à votre club ou salle de sport au moment de
                    l&apos;inscription
                  </span>
                  . Celui-ci déduira automatiquement la valeur faciale du prix de la licence ou de
                  l&apos;abonnement au moment de l&apos;inscription.
                </p>

                <p>
                  Le pass Sport est{' '}
                  <span className="fr-text--bold">valable jusqu&apos;au 31 décembre 2026.</span>
                </p>
              </>
            )}
          </div>
        </section>

        <section id={JEUNES_PARENTS_PAGE_ANCHORS.FAQ} className={styles['faq-section']}>
          <h2 className="fr-mb-2w">Une question ?</h2>
          {campaignOver ? (
            <>
              <p className="fr-mb-2w">
                La campagne pass Sport 2026 est terminée. Vous pouvez consulter{' '}
                <Link href={BENEF_FAQ_PATH} className="fr-link">
                  notre foire aux questions
                </Link>{' '}
                pour retrouver les informations relatives au dispositif.
              </p>

              <p>
                Pour toute autre question concernant la campagne 2026, vous pouvez contacter notre
                équipe via le{' '}
                <Link
                  href={`${BENEF_FAQ_PATH}&${CONTACT_PAGE_QUERYPARAMS.modalOpened}=1`}
                  className="fr-link"
                >
                  formulaire de contact
                </Link>
                .
              </p>
            </>
          ) : (
            <>
              <AccordionsFaq />

              <p className="fr-mt-4w">
                <Link
                  href={BENEF_FAQ_PATH}
                  className="fr-link fr-link--icon-right fr-icon-arrow-right-line"
                >
                  Voir plus de questions
                </Link>
              </p>
            </>
          )}
        </section>

        <section className={styles['decret-section']}>
          <h2 className="fr-h4">Texte de référence</h2>
          <Link
            href="https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000054761806"
            target="_blank"
            className="align-self--baseline fr-link"
            title="Décret n° 2026-830 du 28 août 2026 relatif au « Pass'Sport » 2026 - nouvelle fenêtre"
          >
            Décret n° 2026-830 du 28 août 2026 relatif au « Pass&apos;Sport » 2026
          </Link>
        </section>
      </div>
    </main>
  );
}
