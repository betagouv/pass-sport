-- The `origine` key of the allocataire JSON, flattened like every other key (00-schema.sql):
-- 'FC' on a code the FranceConnect cron minted (clean_fc_lib.ORIGINE), absent on a code
-- injected from a partner file. inject_csv.sh refuses a key without a column, so the column
-- must exist before the first FranceConnect CSV carrying it is injected.
--
-- Loaded after 00-schema.sql on a fresh volume. db-init never runs again on a database already
-- created, so data/2026/partners/franceconnect/run_fc_pipeline.sh and
-- reparation_codes_fc_lamp01.sql apply it too: it is idempotent.

ALTER TABLE public.beneficiaires ADD COLUMN IF NOT EXISTS allocataire_origine varchar(255) NULL;
