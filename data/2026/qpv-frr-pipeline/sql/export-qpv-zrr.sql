-- Exports the addresses in a QPV or an FRR commune (id, qpv, zrr), as expected by import-updated-qpv-frr.sql
-- (comma separator, header, t/f booleans).
-- Written to stdout: the pnpm command redirects it to csv/qpv-zrr-to-inject-AAAAMMJJ-HHMMSS.csv.
-- Usage: cd scripts && pnpm export:qpv-zrr
COPY (
  SELECT id, qpv, zrr
  FROM adresse
  WHERE qpv OR zrr
  ORDER BY id
) TO STDOUT WITH (FORMAT csv, HEADER, DELIMITER ',');
