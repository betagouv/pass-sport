-- Local database schema: QPV, FRR communes, geocoded addresses.
--
-- Run by the postgis container on first start (empty database), through the mount
-- ./sql/init.sql -> /docker-entrypoint-initdb.d/20_init.sql (after the image's 10_postgis.sh).
-- Never mount the whole sql/ folder: every .sql file in it would run on first start.
--
-- Idempotent, can be replayed on an existing database without data loss (from the pipeline folder):
--   PGPASSWORD=password psql -h localhost -p 9000 -U gis -d postgres -f sql/init.sql

-- Init scripts run against POSTGRES_DB (gis), but the tables live in the postgres database.
\connect postgres

CREATE EXTENSION IF NOT EXISTS postgis;

-- ---------------------------------------------------------------------------
-- QPV 2024: filled by `cd scripts && pnpm import:qpv` from latest-qpv/geojson
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.qpv
(
    ogc_fid      serial PRIMARY KEY,
    fid          integer,
    code_qp      varchar,
    lib_qp       varchar,
    insee_reg    varchar,
    lib_reg      varchar,
    insee_dep    varchar,
    lib_dep      varchar,
    insee_com    varchar,
    lib_com      varchar,
    siren_epci   varchar,
    wkb_geometry geometry(MultiPolygon, 4326)
);

CREATE INDEX IF NOT EXISTS qpv_wkb_geometry_geom_idx ON public.qpv USING gist (wkb_geometry);
-- Prevents a double QPV import
CREATE UNIQUE INDEX IF NOT EXISTS qpv_code_qp_idx ON public.qpv (code_qp);

-- ---------------------------------------------------------------------------
-- ZRR / FRR: filled by `cd scripts && pnpm import:frr` from latest-frr/frr-2026.xlsx
-- (communes with codefrr 1, 4, 5: rule in sql/import-frr.sql)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.zrr
(
    code_insee varchar(10) PRIMARY KEY,
    commune    varchar(150) NOT NULL,
    zonage     integer      NOT NULL
);

-- ---------------------------------------------------------------------------
-- Beneficiaries' addresses geocoded with addok
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.adresse
(
    id           serial PRIMARY KEY,
    voie         varchar(500),
    commune      varchar(150),
    code_postal  varchar(20),
    code_insee   varchar(20),
    longitude    double precision,
    latitude     double precision,
    result_score numeric,
    zrr          boolean DEFAULT false,
    qpv          boolean DEFAULT false
);

CREATE INDEX IF NOT EXISTS adresse_code_insee_idx ON public.adresse (code_insee);
CREATE INDEX IF NOT EXISTS adresse_code_postal_idx ON public.adresse (code_postal);
CREATE INDEX IF NOT EXISTS adresse_result_score ON public.adresse (result_score);
CREATE INDEX IF NOT EXISTS idx_adresse_geom_4326 ON public.adresse
    USING gist (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326));
