import { SKIP_LINKS_ID } from '@/app/constants/skip-links';
import leftLines from '@/images/homepage/left-lines.svg';
import lucie from '@/images/homepage/lucie.jpg';
import rightLines from '@/images/homepage/right-lines.svg';
import passSportLogoWhite from '@/images/pass-sport-logo-white.svg';
import cn from 'classnames';
import { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import { isPasSportClosed } from '@/utils/closure';
import MainTiles from '@/app/v2/accueil/components/main-tiles/MainTiles';
import SimplifiedEligibilityTest from '@/app/components/simplified-eligibility-test/SimplifiedEligibilityTest';
import styles from './styles.module.scss';
import { CAF, CROUS, MSA } from '@/app/v2/accueil/components/acronymes/Acronymes';
import Video from '@/app/v2/accueil/components/video/Video';

export const metadata: Metadata = {
  title: 'Accueil - pass Sport',
  description: "Page d'accueil du site pass.sports.gouv.fr pour les particuliers",
};

export default async function Accueil() {
  const closed = isPasSportClosed();

  return (
    <>
      <main className={styles.main} tabIndex={-1} id={SKIP_LINKS_ID.mainContent} role="main">
        <section className={styles['top-section__wrapper']}>
          <div className="fr-container">
            <Image src={leftLines} className={styles['top-section__wrapper-left-image']} alt="" />
            <Image src={rightLines} className={styles['top-section__wrapper-right-image']} alt="" />

            <div className={styles['top-section__content']}>
              <section className={styles['top-section__content-title']}>
                <Image src={passSportLogoWhite} alt="" loading="eager" />
                <h1 className="fr-text--heavy">
                  50€ de réduction immédiate
                  <span className="display--block">sur l&apos;inscription sportive</span>
                </h1>
              </section>
              {!closed && (
                <section id={SKIP_LINKS_ID.eligibilityTestButton}>
                  <div className={styles['eligibility-section']}>
                    <div className={cn(styles['eligibility-section__wrapper'])}>
                      <SimplifiedEligibilityTest
                        display="row"
                        buttonVariant="primary"
                        headingLevel="h2"
                        jeDonneMonAvisBtnPadding={false}
                        displaySeparator={false}
                        hasBackground
                        hasBorder
                      />
                    </div>
                  </div>
                </section>
              )}
            </div>
          </div>
        </section>

        <section className="fr-container">
          <div className={styles['benef-faq']}>
            <section>
              <h2 className="fr-mb-2w fr-h1">Qu&apos;est-ce que le pass Sport ?</h2>
              <p className="fr-mb-4w">
                Le pass Sport est une aide financière destinée à couvrir tout ou partie des frais
                d&apos;inscription dans un club, une association sportive ou une salle de sport
                partenaire. Elle prend la forme d&apos;une réduction immédiate lors de
                l&apos;inscription.
              </p>
            </section>
            <section className="fr-my-4w">
              <h3>Vidéo de présentation du pass Sport</h3>
              <Video
                videoFullUrl="https://vimeo.com/1230190323?share=copy#t=0"
                videoId="1230190323"
              />
            </section>
            <section>
              <h2 className="fr-mb-2w fr-h1">Qui peut bénéficier du pass Sport ?</h2>
              <p className="fr-mb-2w">Pour la saison 2026-2027, le dispositif est ouvert aux :</p>
              <ul>
                <li>
                  Jeunes de 6 à 17 ans révolus faisant partie d&apos;un foyer allocataire dont le
                  quotient familial (<CAF /> ou <MSA />) est inférieur ou égal à 699 € ;
                </li>
                <li>
                  Jeunes en situation de handicap :
                  <ul>
                    <li>
                      De 6 à 19 ans révolus bénéficiaires de l&apos;AEEH (Allocation
                      d&apos;éducation de l&apos;enfant handicapé) ;
                    </li>
                    <li>
                      De 16 à 30 ans révolus bénéficiaires de l&apos;AAH (Allocation aux adultes
                      handicapés).
                    </li>
                  </ul>
                </li>
                <li>
                  Étudiants boursiers jusqu&apos;à 28 ans révolus, titulaires d&apos;une bourse
                  attribuée avant le 15 octobre 2026 :
                  <ul>
                    <li>Bourse du CROUS (y compris l&apos;aide annuelle) ;</li>
                    <li>Bourse régionale pour une formation sanitaire et sociale.</li>
                  </ul>
                </li>
              </ul>
              <p className="fr-mb-4w">
                Cette aide du ministère chargé des Sports s&apos;adresse aux enfants et aux jeunes
                qui rencontrent des obstacles à la pratique sportive – qu&apos;ils soient
                d&apos;ordre financier, social ou liés à un handicap. L&apos;objectif : leur
                permettre d&apos;accéder durablement à une activité physique encadrée, au sein
                d&apos;un environnement structurant, éducatif et sécurisé.
              </p>
            </section>
            {!closed && (
              <>
                <section>
                  <h2 className="fr-mb-2w fr-h1">Comment recevoir mon pass Sport ?</h2>
                  <p className="fr-mb-2w">
                    Les codes pass Sport ont été envoyés par courrier électronique entre le 9 et le
                    13 septembre 2026 aux personnes éligibles, à l&apos;adresse e-mail transmise par
                    les organismes partenaires (<CAF />, <MSA />, <CROUS />
                    ).
                  </p>

                  <p className="fr-mb-2w">
                    Si plusieurs de vos enfants mineurs sont éligibles au pass Sport, vous avez reçu
                    un courrier électronique distinct pour chacun d&apos;eux, avec leur code
                    personnel.
                  </p>

                  <p className="fr-mb-2w">
                    Vous n&apos;avez pas reçu ou retrouvé votre code ? Vous pouvez faire une demande
                    directement en ligne depuis le test d&apos;éligibilité, accessible en haut de
                    cette page. Si votre éligibilité est confirmée, votre code vous sera envoyé par
                    e-mail dans un délai pouvant aller jusqu&apos;à 72 heures.
                  </p>
                </section>
                <section>
                  <h2 className="fr-mb-2w fr-h1">Où et comment utiliser le pass Sport ?</h2>
                  <p className="fr-mb-2w">
                    Pour l&apos;utiliser, il suffira de présenter votre code à votre club ou salle
                    de sport au moment de l&apos;inscription. S’il l&apos;accepte, celui-ci déduira
                    automatiquement 50 € de la licence ou de l&apos;abonnement au moment de
                    l&apos;inscription.
                  </p>
                  <p className="fr-mb-2w">
                    Il peut être utilisé dans plus de 85 000 clubs et salles de sport partout en
                    France. Vous pouvez{' '}
                    <Link
                      href="/v2/trouver-un-club"
                      target="_blank"
                      title="consulter une liste indicative des établissements cartographie - nouvelle fenêtre"
                    >
                      consulter une liste indicative des établissements cartographie
                    </Link>
                    .
                  </p>
                  <p className="fr-mb-2w">
                    Si le club qui vous intéresse ne figure pas sur la liste, il est possible
                    qu&apos;il soit partenaire mais non référencé. N&apos;hésitez pas à vérifier
                    directement auprès du club ou de la salle de sport.
                  </p>
                  <p className="fr-mb-4w">
                    Le pass Sport est valable du 1er septembre au 31 décembre 2026.
                  </p>
                </section>
              </>
            )}
            <section>
              <h2 className="fr-mb-2w fr-h1">Une question ?</h2>
              <p className="fr-mb-4w">
                Vous avez consulté les différentes pages sans trouver l&apos;information que vous
                cherchiez ? Vous vous posez des questions sur le pass Sport ?
              </p>
              <Link
                href="/v2/une-question"
                className="fr-icon-arrow-right-line fr-link--icon-right"
              >
                Consulter la liste des questions fréquemment posées
              </Link>
            </section>
            <section className="fr-my-5w">
              <MainTiles titleAs="h3" />
            </section>
          </div>
        </section>

        <section className={cn('fr-container', styles['handiguide-section'])}>
          <div className={styles['handiguide-section__description']}>
            <h2 className="fr-h1">Handiguide</h2>
            <p>
              Le guide des activités physiques et sportives pour les personnes en situation de
              handicap.
            </p>

            <span>
              <Link
                href="https://www.handiguide.sports.gouv.fr/"
                target="_blank"
                className="fr-link"
              >
                Consulter le site de l&apos;Handiguide
              </Link>
            </span>

            <p className={cn(['fr-text--sm', styles['handiguide-section__legend']])}>
              Sur la photo : Lucie Hautiere, médaillée d&apos;or des championnats d&apos;Europe en
              2023 et participation aux Jeux Paralympiques de Paris 2024 en para tennis de table.
            </p>
          </div>

          <Image
            src={lucie}
            className={cn('fr-responsive-img', styles['handiguide-section__image'])}
            alt=""
          />
        </section>
      </main>
    </>
  );
}
