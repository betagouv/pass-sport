begin;

CREATE TEMP TABLE temp_adresse_import (
  id serial,
  qpv boolean,
  zrr boolean
);

-- Replace AAAAMMJJ-HHMMSS with the exported file's timestamp (printed at the end of pnpm traitement)
COPY temp_adresse_import(id, qpv, zrr)
from '/csv/qpv-zrr-to-inject-AAAAMMJJ-HHMMSS.csv'
delimiter ',' csv header;

UPDATE beneficiaires b
set
  zrr = t.zrr,
  qpv = t.qpv
from temp_adresse_import t
where b.id = t.id;

commit;