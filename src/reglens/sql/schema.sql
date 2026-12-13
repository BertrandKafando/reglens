-- Synthetic DORA register of information of the fictional bank "Sahel Finance".
-- SYNTHETIC DATA, fixed seed (python -m reglens.sql.seed). Not real company data.
-- {schema} is replaced by the target schema name ("register"; a throw-away one in tests).

DROP SCHEMA IF EXISTS {schema} CASCADE;
CREATE SCHEMA {schema};
COMMENT ON SCHEMA {schema} IS
    'SYNTHETIC register of information of the fictional bank Sahel Finance (demo only)';

CREATE TABLE {schema}.business_functions (
    function_id      text PRIMARY KEY,
    name             text    NOT NULL UNIQUE,
    criticality      text    NOT NULL CHECK (criticality IN ('critical', 'important', 'standard')),
    owner_department text    NOT NULL,
    rto_hours        integer NOT NULL CHECK (rto_hours > 0)
);

CREATE TABLE {schema}.ict_providers (
    provider_id         text PRIMARY KEY,
    name                text    NOT NULL UNIQUE,
    country             text    NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    provider_type       text    NOT NULL CHECK (provider_type IN (
                            'cloud', 'software', 'data_centre', 'managed_security',
                            'network', 'payment_infrastructure')),
    criticality         text    NOT NULL CHECK (criticality IN ('critical', 'important', 'standard')),
    intra_group         boolean NOT NULL,
    exit_plan_status    text    NOT NULL CHECK (exit_plan_status IN ('none', 'drafted', 'tested')),
    exit_plan_tested_on date,
    exit_transition_months integer CHECK (exit_transition_months > 0),
    last_review_on      date    NOT NULL,
    CHECK ((exit_plan_status = 'tested') = (exit_plan_tested_on IS NOT NULL)),
    CHECK ((exit_plan_status = 'none') = (exit_transition_months IS NULL))
);

CREATE TABLE {schema}.contracts (
    contract_id             text PRIMARY KEY,
    provider_id             text    NOT NULL REFERENCES {schema}.ict_providers,
    function_id             text    NOT NULL REFERENCES {schema}.business_functions,
    service                 text    NOT NULL,
    start_date              date    NOT NULL,
    end_date                date,
    annual_cost_eur         numeric(12, 2) NOT NULL CHECK (annual_cost_eur >= 0),
    data_location           text    NOT NULL CHECK (data_location ~ '^[A-Z]{2}$'),
    sub_outsourcing         boolean NOT NULL,
    audit_rights            boolean NOT NULL,
    termination_notice_days integer NOT NULL CHECK (termination_notice_days >= 0),
    CHECK (end_date IS NULL OR end_date > start_date)
);

CREATE TABLE {schema}.incidents (
    incident_id           text PRIMARY KEY,
    provider_id           text REFERENCES {schema}.ict_providers,
    function_id           text        NOT NULL REFERENCES {schema}.business_functions,
    detected_at           timestamptz NOT NULL,
    resolved_at           timestamptz,
    severity              text        NOT NULL CHECK (severity IN ('minor', 'significant', 'major')),
    clients_affected      integer     NOT NULL CHECK (clients_affected >= 0),
    reported_to_authority boolean     NOT NULL,
    root_cause            text        NOT NULL CHECK (root_cause IN (
                              'provider_outage', 'cyberattack', 'software_bug',
                              'human_error', 'network', 'data_centre')),
    CHECK (resolved_at IS NULL OR resolved_at >= detected_at)
);

CREATE INDEX ON {schema}.contracts (provider_id);
CREATE INDEX ON {schema}.contracts (function_id);
CREATE INDEX ON {schema}.incidents (provider_id);
CREATE INDEX ON {schema}.incidents (detected_at);
