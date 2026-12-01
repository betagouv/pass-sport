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

const pourcent = (valeur: number, base: number | null): number | null =>
  base ? (100 * valeur) / base : null;

const fusionnerAeehQf = (lignes: LigneTableau[]): LigneTableau[] => {
  const aFusionner = (l: LigneTableau) =>
    l.tableau === 'situation' && FUSIONNEES.includes(l.libelle);
  const fusionnees = lignes.filter(aFusionner);
  if (fusionnees.length === 0) {
    return lignes;
  }
  const codesActives = fusionnees.reduce((s, l) => s + l.codesActives, 0);
  const total = lignes.find((l) => l.tableau === 'situation' && l.libelle === TOTAL);
  const fusion: LigneTableau = {
    ...fusionnees[0],
    code: null,
    libelle: AEEH_QF,
    codesActives,
    codesActivesPeriode: fusionnees.reduce((s, l) => s + l.codesActivesPeriode, 0),
    partActives: pourcent(codesActives, total?.codesActives ?? null),
  };
  const position = lignes.findIndex(aFusionner);
  const autres = lignes.filter((l) => !aFusionner(l));
  return [...autres.slice(0, position), fusion, ...autres.slice(position)];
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
  fusionnerAeehQf(lignes).map((ligne) => {
    if (ligne.tableau === 'situation' || ligne.tableau === 'organisme') {
      return avecEligiblesTheoriques(ligne, ELIGIBLES_THEORIQUES[ligne.tableau]);
    }
    if (SANS_ELIGIBLES.includes(ligne.tableau)) {
      return { ...ligne, eligibles: null, tauxRecours: null, partEligibles: null };
    }
    return ligne;
  });
