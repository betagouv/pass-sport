import { barresDuTableau, type LigneTableau } from './model';
import {
  AEEH_QF,
  AGE_MAX,
  AGE_MIN,
  ELIGIBLES_THEORIQUES,
  lignesTheoriques,
  NON_RENSEIGNE,
  TOTAL_THEORIQUE,
} from './theorique';

const ligne = (
  tableau: LigneTableau['tableau'],
  libelle: string,
  codesActives: number,
  codesActivesPeriode = 0,
): LigneTableau => ({
  tableau,
  code: null,
  libelle,
  eligibles: 1_000,
  codesActives,
  codesActivesPeriode,
  tauxRecours: 1.5,
  partEligibles: 10,
  partActives: 20,
});

const somme = (effectifs: Record<string, number>) =>
  Object.values(effectifs).reduce((s, n) => s + n, 0);

const de = (lignes: LigneTableau[], tableau: LigneTableau['tableau']) =>
  lignes.filter((l) => l.tableau === tableau);

describe('ELIGIBLES_THEORIQUES', () => {
  it('adds up to the theoretical total, by situation as by organisme', () => {
    expect(somme(ELIGIBLES_THEORIQUES.situation)).toBe(TOTAL_THEORIQUE);
    expect(somme(ELIGIBLES_THEORIQUES.organisme)).toBe(TOTAL_THEORIQUE);
  });
});

describe('lignesTheoriques', () => {
  const situation = [
    ligne('situation', 'AEEH', 1_000, 10),
    ligne('situation', 'AAH', 3_000, 30),
    ligne('situation', 'QF', 90_000, 900),
    ligne('situation', 'Boursiers', 5_000, 50),
    ligne('situation', 'Non renseigné', 1_000, 10),
    ligne('situation', 'Total', 100_000, 1_000),
  ];

  it('merges AEEH and QF in place of the first of them', () => {
    const lignes = de(lignesTheoriques(situation), 'situation');

    expect(lignes.map((l) => l.libelle)).toEqual([
      AEEH_QF,
      'AAH',
      'Boursiers',
      'Non renseigné',
      'Total',
    ]);
    expect(lignes[0]).toMatchObject({
      codesActives: 91_000,
      codesActivesPeriode: 910,
      partActives: 91,
    });
  });

  it('merges a lone AEEH or QF row as well', () => {
    const sansAeeh = situation.filter((l) => l.libelle !== 'AEEH');
    const [fusion] = de(lignesTheoriques(sansAeeh), 'situation').filter(
      (l) => l.libelle === AEEH_QF,
    );

    expect(fusion).toMatchObject({ codesActives: 90_000, eligibles: 2_732_439 });
  });

  it('rates situations and organismes against the theoretical eligible public', () => {
    const lignes = lignesTheoriques([
      ...situation,
      ligne('organisme', 'MSA', 6_227),
      ligne('organisme', 'Total', 100_000),
    ]);
    const parLibelle = new Map(lignes.map((l) => [`${l.tableau}|${l.libelle}`, l]));

    expect(parLibelle.get('situation|AAH')).toMatchObject({
      eligibles: 197_080,
      tauxRecours: (100 * 3_000) / 197_080,
      partEligibles: (100 * 197_080) / TOTAL_THEORIQUE,
      partActives: 20,
    });
    expect(parLibelle.get('situation|Total')).toMatchObject({
      eligibles: TOTAL_THEORIQUE,
      tauxRecours: (100 * 100_000) / TOTAL_THEORIQUE,
      partEligibles: 100,
    });
    expect(parLibelle.get('organisme|MSA')).toMatchObject({
      eligibles: 62_271,
      tauxRecours: (100 * 6_227) / 62_271,
    });
  });

  it('leaves the modalities without a theoretical public with no eligibles', () => {
    const [nonRenseigne] = lignesTheoriques(situation).filter((l) => l.libelle === 'Non renseigné');

    expect(nonRenseigne).toMatchObject({
      eligibles: null,
      tauxRecours: null,
      partEligibles: null,
      codesActives: 1_000,
    });
  });

  it.each(['genre', 'age', 'region', 'departement'] as const)(
    'drops the eligible public of the %s dashboard',
    (tableau) => {
      const [l] = lignesTheoriques([ligne(tableau, 'Fille', 7, 1)]);

      expect(l).toMatchObject({
        eligibles: null,
        tauxRecours: null,
        partEligibles: null,
        codesActives: 7,
        codesActivesPeriode: 1,
        partActives: 20,
      });
      expect(barresDuTableau([l], tableau)).toEqual([
        { libelle: 'Fille', valeur: 7, eligibles: null },
      ]);
    },
  );

  it(`counts the ages outside ${AGE_MIN} to ${AGE_MAX} as unknown, before the Total`, () => {
    const lignes = lignesTheoriques([
      ligne('age', '0 ans', 1, 1),
      ligne('age', '5 ans', 2),
      ligne('age', '6 ans', 30),
      ligne('age', '30 ans', 50),
      ligne('age', '31 ans', 3),
      ligne('age', NON_RENSEIGNE, 14, 2),
      ligne('age', 'Total', 100, 3),
    ]);

    expect(lignes.map((l) => l.libelle)).toEqual(['6 ans', '30 ans', NON_RENSEIGNE, 'Total']);
    expect(lignes[2]).toMatchObject({ codesActives: 20, codesActivesPeriode: 3, partActives: 20 });
    expect(lignes[3]).toMatchObject({ codesActives: 100, partActives: 20 });
  });

  it('adds an unknown age row when the export has none', () => {
    const lignes = lignesTheoriques([
      ligne('age', '6 ans', 90),
      ligne('age', '35 ans', 10),
      ligne('age', 'Total', 100),
    ]);

    expect(lignes.map((l) => l.libelle)).toEqual(['6 ans', NON_RENSEIGNE, 'Total']);
    expect(lignes[1]).toMatchObject({ codesActives: 10, partActives: 10 });
  });

  it('leaves the ages untouched when none is outside the range', () => {
    const lignes = [ligne('age', '6 ans', 90), ligne('age', 'Total', 90)];

    expect(lignesTheoriques(lignes).map((l) => l.partActives)).toEqual([20, 20]);
  });

  it('leaves the federations untouched', () => {
    const federation = ligne('federation', 'Football', 12);

    expect(lignesTheoriques([federation])).toEqual([federation]);
  });
});
