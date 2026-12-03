// The dashboard's second view: situations and organismes rated against a fixed theoretical
// eligible public instead of the beneficiaries in the database, which leaves the other
// dashboards without eligibles.
import { type LigneTableau, type Tableau, TOTAL } from './model';

// Part of the AEEH beneficiaries are recorded as QF, so the two are only reliable together.
export const AEEH_QF = 'AEEH+QF';
const FUSIONNEES = ['AEEH', 'QF'];

export const ELIGIBLES_THEORIQUES: Record<'situation' | 'organisme', Record<string, number>> = {
  situation: { [AEEH_QF]: 2_732_439, AAH: 197_080, Boursiers: 676_393 },
  // CNAF, CCMSA and Cnous.
  organisme: { CAF: 2_867_248, MSA: 62_271, CNOUS: 676_393 },
};

export const TOTAL_THEORIQUE = 3_605_912;

const SANS_ELIGIBLES: Tableau[] = ['genre', 'age', 'region', 'departement'];

// Ages outside the scheme's range are counted as unknown.
export const AGE_MIN = 6;
export const AGE_MAX = 30;
export const NON_RENSEIGNE = 'Non renseigné';

const ageHorsTranche = (ligne: LigneTableau) => {
  if (ligne.tableau !== 'age') {
    return false;
  }
  const age = Number.parseInt(ligne.libelle, 10);
  return !Number.isNaN(age) && (age < AGE_MIN || age > AGE_MAX);
};

const pourcent = (valeur: number, base: number | null): number | null =>
  base ? (100 * valeur) / base : null;

// The rows merged into one, inserted at the given index among the remaining rows.
const fusionner = (
  lignes: LigneTableau[],
  aFusionner: (l: LigneTableau) => boolean,
  libelle: string,
  position: (autres: LigneTableau[]) => number,
): LigneTableau[] => {
  const fusionnees = lignes.filter(aFusionner);
  if (fusionnees.length === 0) {
    return lignes;
  }
  const { tableau } = fusionnees[0];
  const autres = lignes.filter((l) => !aFusionner(l));
  const total = autres.find((l) => l.tableau === tableau && l.libelle === TOTAL);
  const codesActives = fusionnees.reduce((s, l) => s + l.codesActives, 0);
  const fusion: LigneTableau = {
    ...fusionnees[0],
    code: null,
    libelle,
    codesActives,
    codesActivesPeriode: fusionnees.reduce((s, l) => s + l.codesActivesPeriode, 0),
    partActives: pourcent(codesActives, total?.codesActives ?? null),
  };
  const i = position(autres);
  return [...autres.slice(0, i), fusion, ...autres.slice(i)];
};

const fusionnerAeehQf = (lignes: LigneTableau[]): LigneTableau[] => {
  const aFusionner = (l: LigneTableau) =>
    l.tableau === 'situation' && FUSIONNEES.includes(l.libelle);
  const premiere = lignes.findIndex(aFusionner);
  return fusionner(lignes, aFusionner, AEEH_QF, () => premiere);
};

const regrouperAgesHorsTranche = (lignes: LigneTableau[]): LigneTableau[] => {
  if (!lignes.some(ageHorsTranche)) {
    return lignes;
  }
  const aRegrouper = (l: LigneTableau) =>
    ageHorsTranche(l) || (l.tableau === 'age' && l.libelle === NON_RENSEIGNE);
  const avantLeTotal = (autres: LigneTableau[]) => {
    const total = autres.findIndex((l) => l.tableau === 'age' && l.libelle === TOTAL);
    return total === -1 ? autres.length : total;
  };
  return fusionner(lignes, aRegrouper, NON_RENSEIGNE, avantLeTotal);
};

const avecEligiblesTheoriques = (ligne: LigneTableau, theoriques: Record<string, number>) => {
  const eligibles = ligne.libelle === TOTAL ? TOTAL_THEORIQUE : (theoriques[ligne.libelle] ?? null);
  return {
    ...ligne,
    eligibles,
    tauxRecours: pourcent(ligne.codesActives, eligibles),
    partEligibles: eligibles === null ? null : pourcent(eligibles, TOTAL_THEORIQUE),
  };
};

// The rows of every dashboard over a period (from lignesDeLaPeriode), as the second view shows them.
export const lignesTheoriques = (lignes: LigneTableau[]): LigneTableau[] =>
  regrouperAgesHorsTranche(fusionnerAeehQf(lignes)).map((ligne) => {
    if (ligne.tableau === 'situation' || ligne.tableau === 'organisme') {
      return avecEligiblesTheoriques(ligne, ELIGIBLES_THEORIQUES[ligne.tableau]);
    }
    if (SANS_ELIGIBLES.includes(ligne.tableau)) {
      return { ...ligne, eligibles: null, tauxRecours: null, partEligibles: null };
    }
    return ligne;
  });
