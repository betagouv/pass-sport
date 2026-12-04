import type { DashboardView } from '@/app/services/dashboard-access';
import { formaterNombre, formaterPourcent, type LigneTableau, type Tableau, TOTAL } from '../model';
import styles from './graphiques.module.scss';

type Colonne = {
  titre: string;
  valeur: (ligne: LigneTableau) => string;
  numerique?: boolean;
  // Long labels wrap in a narrower column, leaving room for the figures.
  multiligne?: boolean;
  // Meaningless without an eligible public: the public éligible itself and the rates over it.
  surEligibles?: boolean;
};

const eligibles = (titre: string): Colonne => ({
  titre,
  valeur: (l) => formaterNombre(l.eligibles),
  numerique: true,
  surEligibles: true,
});
const codesActives: Colonne = {
  titre: 'Codes activés',
  valeur: (l) => formaterNombre(l.codesActives),
  numerique: true,
};
// Filled in with the period's name: « du jour », « dans la semaine ».
const ACTIVATIONS = 'activations';
const activations: Colonne = {
  titre: ACTIVATIONS,
  valeur: (l) => formaterNombre(l.codesActivesPeriode),
  numerique: true,
};
const tauxRecours: Colonne = {
  titre: 'Taux de recours',
  valeur: (l) => formaterPourcent(l.tauxRecours),
  numerique: true,
  surEligibles: true,
};
const partEligibles: Colonne = {
  titre: 'Part des éligibles',
  valeur: (l) => formaterPourcent(l.partEligibles),
  numerique: true,
  surEligibles: true,
};
const partActives = (titre: string): Colonne => ({
  titre,
  valeur: (l) => formaterPourcent(l.partActives),
  numerique: true,
});
const libelle = (titre: string): Colonne => ({ titre, valeur: (l) => l.libelle });

export const TITRES: Record<Tableau, string> = {
  genre: 'Genre',
  age: 'Âge',
  situation: 'Situation',
  organisme: 'Organisme',
  federation: 'Fédération',
  region: 'Région',
  departement: 'Département',
};

const COLONNES: Record<Tableau, Colonne[]> = {
  genre: [
    libelle('Genre'),
    eligibles('Public éligible'),
    codesActives,
    activations,
    tauxRecours,
    partEligibles,
    partActives('Part des codes activés'),
  ],
  age: [
    libelle('Âge'),
    eligibles('Public éligible'),
    codesActives,
    activations,
    tauxRecours,
    partEligibles,
    partActives('Part des codes activés'),
  ],
  situation: [
    libelle('Situation'),
    eligibles('Public éligible'),
    codesActives,
    activations,
    tauxRecours,
    partEligibles,
    partActives('Part des codes activés'),
  ],
  organisme: [
    libelle('Organisme'),
    eligibles('Public éligible'),
    codesActives,
    activations,
    tauxRecours,
    partEligibles,
    partActives('Part des codes activés'),
  ],
  federation: [
    { ...libelle('Fédération'), multiligne: true },
    codesActives,
    activations,
    partActives('Poids dans le dispositif'),
  ],
  region: [
    libelle('Région'),
    eligibles('Éligibles'),
    codesActives,
    activations,
    tauxRecours,
    partActives('Poids dans le dispositif'),
  ],
  departement: [
    { titre: 'Code', valeur: (l) => l.code ?? '' },
    libelle('Département'),
    eligibles('Éligibles'),
    codesActives,
    activations,
    tauxRecours,
    partActives('Poids dans le dispositif'),
  ],
};

// The theoretical eligible public only exists by situation and organisme.
const AVEC_ELIGIBLES_THEORIQUES: Tableau[] = ['situation', 'organisme'];

const classe = (c: Colonne): string | undefined =>
  [c.numerique && styles.nombre, c.multiligne && `fr-cell--multiline ${styles.multiligne}`]
    .filter(Boolean)
    .join(' ') || undefined;

const colonnesDeLaVue = (tableau: Tableau, vue: DashboardView): Colonne[] => {
  if (vue === 'base') {
    return COLONNES[tableau];
  }
  if (!AVEC_ELIGIBLES_THEORIQUES.includes(tableau)) {
    return COLONNES[tableau].filter((c) => !c.surEligibles);
  }
  return COLONNES[tableau].map((c) =>
    c.titre === 'Public éligible' ? { ...c, titre: 'Public éligible théorique' } : c,
  );
};

type Props = {
  tableau: Tableau;
  vue: DashboardView;
  // « au 29 septembre 2026 », « de la semaine du 22 au 28 septembre 2026 ».
  periode: string;
  titreActivations: string;
  lignes: LigneTableau[];
};

export default function TableauDetail({ tableau, vue, periode, titreActivations, lignes }: Props) {
  const colonnes = colonnesDeLaVue(tableau, vue).map((c) =>
    c.titre === ACTIVATIONS ? { ...c, titre: titreActivations } : c,
  );
  // The libelle cell heads its row.
  const enTete = colonnes.findIndex((c) => !c.numerique && c.titre !== 'Code');
  return (
    <div className="fr-table fr-table--bordered fr-table--no-caption">
      <div className="fr-table__wrapper">
        <div className="fr-table__container">
          <div className="fr-table__content">
            <table>
              <caption>
                {TITRES[tableau]}, {periode}
              </caption>
              <thead>
                <tr>
                  {colonnes.map((c) => (
                    <th key={c.titre} scope="col" className={classe(c)}>
                      {c.titre}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {lignes.map((ligne) => {
                  const estTotal = ligne.libelle === TOTAL;
                  return (
                    <tr key={ligne.libelle}>
                      {colonnes.map((c, n) =>
                        n === enTete ? (
                          <th key={c.titre} scope="row" className={classe(c)}>
                            {estTotal ? <strong>{c.valeur(ligne)}</strong> : c.valeur(ligne)}
                          </th>
                        ) : (
                          <td key={c.titre} className={classe(c)}>
                            {estTotal ? <strong>{c.valeur(ligne)}</strong> : c.valeur(ligne)}
                          </td>
                        ),
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
