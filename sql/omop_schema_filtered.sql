--
-- PostgreSQL database dump
--

\restrict 8h6UPKqAxWUVVHGi8I4sVYWzRHWxTbt8rgm0R1tXIIO47J9m3W0y88fpy0PeHA7

-- Dumped from database version 18.3
-- Dumped by pg_dump version 18.3

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;

--
-- Name: omop_cdm_54; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA omop_cdm_54;


SET default_tablespace = '';


--
-- Name: care_site; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.care_site (
    care_site_id integer NOT NULL,
    care_site_name character varying(255),
    place_of_service_concept_id integer,
    location_id integer,
    care_site_source_value character varying(50),
    place_of_service_source_value character varying(50)
);


--
-- Name: cdm_source; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.cdm_source (
    cdm_source_name character varying(255) NOT NULL,
    cdm_source_abbreviation character varying(25) NOT NULL,
    cdm_holder character varying(255) NOT NULL,
    source_description text,
    source_documentation_reference character varying(255),
    cdm_etl_reference character varying(255),
    source_release_date date NOT NULL,
    cdm_release_date date NOT NULL,
    cdm_version character varying(10),
    cdm_version_concept_id integer NOT NULL,
    vocabulary_version character varying(20) NOT NULL
);


--
-- Name: cohort; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.cohort (
    cohort_definition_id integer NOT NULL,
    subject_id integer NOT NULL,
    cohort_start_date date NOT NULL,
    cohort_end_date date NOT NULL
);


--
-- Name: cohort_definition; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.cohort_definition (
    cohort_definition_id integer NOT NULL,
    cohort_definition_name character varying(255) NOT NULL,
    cohort_definition_description text,
    definition_type_concept_id integer NOT NULL,
    cohort_definition_syntax text,
    subject_concept_id integer NOT NULL,
    cohort_initiation_date date
);


--
-- Name: concept; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept (
    concept_id integer,
    concept_name character varying(255),
    domain_id character varying(20),
    vocabulary_id character varying(20),
    concept_class_id character varying(20),
    standard_concept character varying(1),
    concept_code character varying(50),
    valid_start_date date,
    valid_end_date date,
    invalid_reason character varying(1),
    concept_name_cn character varying(1500)
);


--
-- Name: concept_ancestor; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_ancestor (
    ancestor_concept_id integer NOT NULL,
    descendant_concept_id integer NOT NULL,
    min_levels_of_separation integer NOT NULL,
    max_levels_of_separation integer NOT NULL
);


--
-- Name: concept_class; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_class (
    concept_class_id character varying(20),
    concept_class_name character varying(255),
    concept_class_concept_id integer
);


--
-- Name: concept_cpt4; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_cpt4 (
    concept_id integer,
    concept_name character varying(255),
    domain_id character varying(20),
    vocabulary_id character varying(20),
    concept_class_id character varying(20),
    standard_concept character varying(1),
    concept_code character varying(50),
    valid_start_date date,
    valid_end_date date,
    invalid_reason character varying(1)
);


--
-- Name: concept_name_cn_cache; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_name_cn_cache (
    concept_name character varying(255) NOT NULL,
    concept_name_cn text,
    status character varying(20) DEFAULT 'done'::character varying NOT NULL,
    error_code character varying(20),
    error_msg text,
    translated_at timestamp without time zone DEFAULT now(),
    source character varying(40),
    quality_note text
);


--
-- Name: concept_relationship; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_relationship (
    concept_id_1 integer,
    concept_id_2 integer,
    relationship_id character varying(20),
    valid_start_date date,
    valid_end_date date,
    invalid_reason character varying(1)
);


--
-- Name: concept_synonym; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.concept_synonym (
    concept_id integer,
    concept_synonym_name character varying(1000),
    language_concept_id integer,
    concept_synonym_name_cn character varying(1000)
);


--
-- Name: condition_era; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.condition_era (
    condition_era_id integer NOT NULL,
    person_id integer NOT NULL,
    condition_concept_id integer NOT NULL,
    condition_era_start_date date NOT NULL,
    condition_era_end_date date NOT NULL,
    condition_occurrence_count integer
);


--
-- Name: condition_occurrence; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.condition_occurrence (
    condition_occurrence_id integer NOT NULL,
    person_id integer NOT NULL,
    condition_concept_id integer NOT NULL,
    condition_start_date date NOT NULL,
    condition_start_datetime timestamp without time zone,
    condition_end_date date,
    condition_end_datetime timestamp without time zone,
    condition_type_concept_id integer NOT NULL,
    condition_status_concept_id integer,
    stop_reason character varying(20),
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    condition_source_value character varying(50),
    condition_source_concept_id integer,
    condition_status_source_value character varying(50)
);


--
-- Name: cost; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.cost (
    cost_id integer NOT NULL,
    cost_event_id integer NOT NULL,
    cost_domain_id character varying(20) NOT NULL,
    cost_type_concept_id integer NOT NULL,
    currency_concept_id integer,
    total_charge numeric,
    total_cost numeric,
    total_paid numeric,
    paid_by_payer numeric,
    paid_by_patient numeric,
    paid_patient_copay numeric,
    paid_patient_coinsurance numeric,
    paid_patient_deductible numeric,
    paid_by_primary numeric,
    paid_ingredient_cost numeric,
    paid_dispensing_fee numeric,
    payer_plan_period_id integer,
    amount_allowed numeric,
    revenue_code_concept_id integer,
    revenue_code_source_value character varying(50),
    drg_concept_id integer,
    drg_source_value character varying(3)
);


--
-- Name: death; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.death (
    person_id integer NOT NULL,
    death_date date NOT NULL,
    death_datetime timestamp without time zone,
    death_type_concept_id integer,
    cause_concept_id integer,
    cause_source_value character varying(50),
    cause_source_concept_id integer
);


--
-- Name: device_exposure; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.device_exposure (
    device_exposure_id integer NOT NULL,
    person_id integer NOT NULL,
    device_concept_id integer NOT NULL,
    device_exposure_start_date date NOT NULL,
    device_exposure_start_datetime timestamp without time zone,
    device_exposure_end_date date,
    device_exposure_end_datetime timestamp without time zone,
    device_type_concept_id integer NOT NULL,
    unique_device_id character varying(255),
    production_id character varying(255),
    quantity integer,
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    device_source_value character varying(50),
    device_source_concept_id integer,
    unit_concept_id integer,
    unit_source_value character varying(50),
    unit_source_concept_id integer
);


--
-- Name: domain; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.domain (
    domain_id character varying(20) NOT NULL,
    domain_name character varying(255) NOT NULL,
    domain_concept_id integer NOT NULL
);


--
-- Name: dose_era; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.dose_era (
    dose_era_id integer NOT NULL,
    person_id integer NOT NULL,
    drug_concept_id integer NOT NULL,
    unit_concept_id integer NOT NULL,
    dose_value numeric NOT NULL,
    dose_era_start_date date NOT NULL,
    dose_era_end_date date NOT NULL
);


--
-- Name: drug_era; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.drug_era (
    drug_era_id integer NOT NULL,
    person_id integer NOT NULL,
    drug_concept_id integer NOT NULL,
    drug_era_start_date date NOT NULL,
    drug_era_end_date date NOT NULL,
    drug_exposure_count integer,
    gap_days integer
);


--
-- Name: drug_exposure; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.drug_exposure (
    drug_exposure_id integer NOT NULL,
    person_id integer NOT NULL,
    drug_concept_id integer NOT NULL,
    drug_exposure_start_date date NOT NULL,
    drug_exposure_start_datetime timestamp without time zone,
    drug_exposure_end_date date NOT NULL,
    drug_exposure_end_datetime timestamp without time zone,
    verbatim_end_date date,
    drug_type_concept_id integer NOT NULL,
    stop_reason character varying(20),
    refills integer,
    quantity numeric,
    days_supply integer,
    sig text,
    route_concept_id integer,
    lot_number character varying(50),
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    drug_source_value character varying(50),
    drug_source_concept_id integer,
    route_source_value character varying(50),
    dose_unit_source_value character varying(50)
);


--
-- Name: drug_strength; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.drug_strength (
    drug_concept_id integer NOT NULL,
    ingredient_concept_id integer NOT NULL,
    amount_value numeric,
    amount_unit_concept_id integer,
    numerator_value numeric,
    numerator_unit_concept_id integer,
    denominator_value numeric,
    denominator_unit_concept_id integer,
    box_size numeric,
    valid_start_date date NOT NULL,
    valid_end_date date NOT NULL,
    invalid_reason character varying(1)
);


--
-- Name: episode; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.episode (
    episode_id integer NOT NULL,
    person_id integer NOT NULL,
    episode_concept_id integer NOT NULL,
    episode_start_date date NOT NULL,
    episode_start_datetime timestamp without time zone,
    episode_end_date date,
    episode_end_datetime timestamp without time zone,
    episode_parent_id integer,
    episode_number integer,
    episode_object_concept_id integer NOT NULL,
    episode_type_concept_id integer NOT NULL,
    episode_source_value character varying(50),
    episode_source_concept_id integer
);


--
-- Name: episode_event; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.episode_event (
    episode_id integer NOT NULL,
    event_id integer NOT NULL,
    episode_event_field_concept_id integer NOT NULL
);


--
-- Name: fact_relationship; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.fact_relationship (
    domain_concept_id_1 integer NOT NULL,
    fact_id_1 integer NOT NULL,
    domain_concept_id_2 integer NOT NULL,
    fact_id_2 integer NOT NULL,
    relationship_concept_id integer NOT NULL
);


--
-- Name: location; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.location (
    location_id integer NOT NULL,
    address_1 character varying(50),
    address_2 character varying(50),
    city character varying(50),
    state character varying(2),
    zip character varying(9),
    county character varying(20),
    location_source_value character varying(50),
    country_concept_id integer,
    country_source_value character varying(80),
    latitude numeric,
    longitude numeric
);


--
-- Name: measurement; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.measurement (
    measurement_id integer NOT NULL,
    person_id integer NOT NULL,
    measurement_concept_id integer NOT NULL,
    measurement_date date NOT NULL,
    measurement_datetime timestamp without time zone,
    measurement_time character varying(10),
    measurement_type_concept_id integer NOT NULL,
    operator_concept_id integer,
    value_as_number numeric,
    value_as_concept_id integer,
    unit_concept_id integer,
    range_low numeric,
    range_high numeric,
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    measurement_source_value character varying(50),
    measurement_source_concept_id integer,
    unit_source_value character varying(50),
    unit_source_concept_id integer,
    value_source_value character varying(50),
    measurement_event_id integer,
    meas_event_field_concept_id integer
);


--
-- Name: metadata; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.metadata (
    metadata_id integer NOT NULL,
    metadata_concept_id integer NOT NULL,
    metadata_type_concept_id integer NOT NULL,
    name character varying(250) NOT NULL,
    value_as_string character varying(250),
    value_as_concept_id integer,
    value_as_number numeric,
    metadata_date date,
    metadata_datetime timestamp without time zone
);


--
-- Name: note; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.note (
    note_id integer NOT NULL,
    person_id integer NOT NULL,
    note_date date NOT NULL,
    note_datetime timestamp without time zone,
    note_type_concept_id integer NOT NULL,
    note_class_concept_id integer NOT NULL,
    note_title character varying(250),
    note_text text NOT NULL,
    encoding_concept_id integer NOT NULL,
    language_concept_id integer NOT NULL,
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    note_source_value character varying(50),
    note_event_id integer,
    note_event_field_concept_id integer
);


--
-- Name: note_nlp; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.note_nlp (
    note_nlp_id integer NOT NULL,
    note_id integer NOT NULL,
    section_concept_id integer,
    snippet character varying(250),
    "offset" character varying(50),
    lexical_variant character varying(250) NOT NULL,
    note_nlp_concept_id integer,
    note_nlp_source_concept_id integer,
    nlp_system character varying(250),
    nlp_date date NOT NULL,
    nlp_datetime timestamp without time zone,
    term_exists character varying(1),
    term_temporal character varying(50),
    term_modifiers character varying(2000)
);


--
-- Name: observation; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.observation (
    observation_id integer NOT NULL,
    person_id integer NOT NULL,
    observation_concept_id integer NOT NULL,
    observation_date date NOT NULL,
    observation_datetime timestamp without time zone,
    observation_type_concept_id integer NOT NULL,
    value_as_number numeric,
    value_as_string character varying(60),
    value_as_concept_id integer,
    qualifier_concept_id integer,
    unit_concept_id integer,
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    observation_source_value character varying(50),
    observation_source_concept_id integer,
    unit_source_value character varying(50),
    qualifier_source_value character varying(50),
    value_source_value character varying(50),
    observation_event_id integer,
    obs_event_field_concept_id integer
);


--
-- Name: observation_period; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.observation_period (
    observation_period_id integer NOT NULL,
    person_id integer NOT NULL,
    observation_period_start_date date NOT NULL,
    observation_period_end_date date NOT NULL,
    period_type_concept_id integer NOT NULL
);


--
-- Name: payer_plan_period; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.payer_plan_period (
    payer_plan_period_id integer NOT NULL,
    person_id integer NOT NULL,
    payer_plan_period_start_date date NOT NULL,
    payer_plan_period_end_date date NOT NULL,
    payer_concept_id integer,
    payer_source_value character varying(50),
    payer_source_concept_id integer,
    plan_concept_id integer,
    plan_source_value character varying(50),
    plan_source_concept_id integer,
    sponsor_concept_id integer,
    sponsor_source_value character varying(50),
    sponsor_source_concept_id integer,
    family_source_value character varying(50),
    stop_reason_concept_id integer,
    stop_reason_source_value character varying(50),
    stop_reason_source_concept_id integer
);


--
-- Name: person; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.person (
    person_id integer NOT NULL,
    gender_concept_id integer NOT NULL,
    year_of_birth integer NOT NULL,
    month_of_birth integer,
    day_of_birth integer,
    birth_datetime timestamp without time zone,
    race_concept_id integer NOT NULL,
    ethnicity_concept_id integer NOT NULL,
    location_id integer,
    provider_id integer,
    care_site_id integer,
    person_source_value character varying(50),
    gender_source_value character varying(50),
    gender_source_concept_id integer,
    race_source_value character varying(50),
    race_source_concept_id integer,
    ethnicity_source_value character varying(50),
    ethnicity_source_concept_id integer
);


--
-- Name: procedure_occurrence; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.procedure_occurrence (
    procedure_occurrence_id integer NOT NULL,
    person_id integer NOT NULL,
    procedure_concept_id integer NOT NULL,
    procedure_date date NOT NULL,
    procedure_datetime timestamp without time zone,
    procedure_end_date date,
    procedure_end_datetime timestamp without time zone,
    procedure_type_concept_id integer NOT NULL,
    modifier_concept_id integer,
    quantity integer,
    provider_id integer,
    visit_occurrence_id integer,
    visit_detail_id integer,
    procedure_source_value character varying(50),
    procedure_source_concept_id integer,
    modifier_source_value character varying(50)
);


--
-- Name: provider; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.provider (
    provider_id integer NOT NULL,
    provider_name character varying(255),
    npi character varying(20),
    dea character varying(20),
    specialty_concept_id integer,
    care_site_id integer,
    year_of_birth integer,
    gender_concept_id integer,
    provider_source_value character varying(50),
    specialty_source_value character varying(50),
    specialty_source_concept_id integer,
    gender_source_value character varying(50),
    gender_source_concept_id integer
);


--
-- Name: relationship; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.relationship (
    relationship_id character varying(20) NOT NULL,
    relationship_name character varying(255) NOT NULL,
    is_hierarchical character varying(1) NOT NULL,
    defines_ancestry character varying(1) NOT NULL,
    reverse_relationship_id character varying(20) NOT NULL,
    relationship_concept_id integer NOT NULL
);


--
-- Name: source_to_concept_map; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.source_to_concept_map (
    source_code character varying(50) NOT NULL,
    source_concept_id integer NOT NULL,
    source_vocabulary_id character varying(20) NOT NULL,
    source_code_description character varying(255),
    target_concept_id integer NOT NULL,
    target_vocabulary_id character varying(20) NOT NULL,
    valid_start_date date NOT NULL,
    valid_end_date date NOT NULL,
    invalid_reason character varying(1)
);


--
-- Name: specimen; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.specimen (
    specimen_id integer NOT NULL,
    person_id integer NOT NULL,
    specimen_concept_id integer NOT NULL,
    specimen_type_concept_id integer NOT NULL,
    specimen_date date NOT NULL,
    specimen_datetime timestamp without time zone,
    quantity numeric,
    unit_concept_id integer,
    anatomic_site_concept_id integer,
    disease_status_concept_id integer,
    specimen_source_id character varying(50),
    specimen_source_value character varying(50),
    unit_source_value character varying(50),
    anatomic_site_source_value character varying(50),
    disease_status_source_value character varying(50)
);


--
-- Name: visit_detail; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.visit_detail (
    visit_detail_id integer NOT NULL,
    person_id integer NOT NULL,
    visit_detail_concept_id integer NOT NULL,
    visit_detail_start_date date NOT NULL,
    visit_detail_start_datetime timestamp without time zone,
    visit_detail_end_date date NOT NULL,
    visit_detail_end_datetime timestamp without time zone,
    visit_detail_type_concept_id integer NOT NULL,
    provider_id integer,
    care_site_id integer,
    visit_detail_source_value character varying(50),
    visit_detail_source_concept_id integer,
    admitted_from_concept_id integer,
    admitted_from_source_value character varying(50),
    discharged_to_source_value character varying(50),
    discharged_to_concept_id integer,
    preceding_visit_detail_id integer,
    parent_visit_detail_id integer,
    visit_occurrence_id integer NOT NULL
);


--
-- Name: visit_occurrence; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.visit_occurrence (
    visit_occurrence_id integer NOT NULL,
    person_id integer NOT NULL,
    visit_concept_id integer NOT NULL,
    visit_start_date date NOT NULL,
    visit_start_datetime timestamp without time zone,
    visit_end_date date NOT NULL,
    visit_end_datetime timestamp without time zone,
    visit_type_concept_id integer NOT NULL,
    provider_id integer,
    care_site_id integer,
    visit_source_value character varying(50),
    visit_source_concept_id integer,
    admitted_from_concept_id integer,
    admitted_from_source_value character varying(50),
    discharged_to_concept_id integer,
    discharged_to_source_value character varying(50),
    preceding_visit_occurrence_id integer
);


--
-- Name: vocabulary; Type: TABLE; Schema: omop_cdm_54; Owner: -
--

CREATE TABLE omop_cdm_54.vocabulary (
    vocabulary_id character varying(20) NOT NULL,
    vocabulary_name character varying(255) NOT NULL,
    vocabulary_reference character varying(255),
    vocabulary_version character varying(255),
    vocabulary_concept_id integer NOT NULL
);


--
-- Name: concept_name_cn_cache concept_name_cn_cache_pkey; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.concept_name_cn_cache
    ADD CONSTRAINT concept_name_cn_cache_pkey PRIMARY KEY (concept_name);


--
-- Name: care_site xpk_care_site; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.care_site
    ADD CONSTRAINT xpk_care_site PRIMARY KEY (care_site_id);


--
-- Name: condition_era xpk_condition_era; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_era
    ADD CONSTRAINT xpk_condition_era PRIMARY KEY (condition_era_id);


--
-- Name: condition_occurrence xpk_condition_occurrence; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_occurrence
    ADD CONSTRAINT xpk_condition_occurrence PRIMARY KEY (condition_occurrence_id);


--
-- Name: cost xpk_cost; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.cost
    ADD CONSTRAINT xpk_cost PRIMARY KEY (cost_id);


--
-- Name: device_exposure xpk_device_exposure; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.device_exposure
    ADD CONSTRAINT xpk_device_exposure PRIMARY KEY (device_exposure_id);


--
-- Name: domain xpk_domain; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.domain
    ADD CONSTRAINT xpk_domain PRIMARY KEY (domain_id);


--
-- Name: dose_era xpk_dose_era; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.dose_era
    ADD CONSTRAINT xpk_dose_era PRIMARY KEY (dose_era_id);


--
-- Name: drug_era xpk_drug_era; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_era
    ADD CONSTRAINT xpk_drug_era PRIMARY KEY (drug_era_id);


--
-- Name: drug_exposure xpk_drug_exposure; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_exposure
    ADD CONSTRAINT xpk_drug_exposure PRIMARY KEY (drug_exposure_id);


--
-- Name: episode xpk_episode; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.episode
    ADD CONSTRAINT xpk_episode PRIMARY KEY (episode_id);


--
-- Name: location xpk_location; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.location
    ADD CONSTRAINT xpk_location PRIMARY KEY (location_id);


--
-- Name: measurement xpk_measurement; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.measurement
    ADD CONSTRAINT xpk_measurement PRIMARY KEY (measurement_id);


--
-- Name: metadata xpk_metadata; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.metadata
    ADD CONSTRAINT xpk_metadata PRIMARY KEY (metadata_id);


--
-- Name: note xpk_note; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note
    ADD CONSTRAINT xpk_note PRIMARY KEY (note_id);


--
-- Name: note_nlp xpk_note_nlp; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note_nlp
    ADD CONSTRAINT xpk_note_nlp PRIMARY KEY (note_nlp_id);


--
-- Name: observation xpk_observation; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation
    ADD CONSTRAINT xpk_observation PRIMARY KEY (observation_id);


--
-- Name: observation_period xpk_observation_period; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation_period
    ADD CONSTRAINT xpk_observation_period PRIMARY KEY (observation_period_id);


--
-- Name: payer_plan_period xpk_payer_plan_period; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.payer_plan_period
    ADD CONSTRAINT xpk_payer_plan_period PRIMARY KEY (payer_plan_period_id);


--
-- Name: person xpk_person; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.person
    ADD CONSTRAINT xpk_person PRIMARY KEY (person_id);


--
-- Name: procedure_occurrence xpk_procedure_occurrence; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.procedure_occurrence
    ADD CONSTRAINT xpk_procedure_occurrence PRIMARY KEY (procedure_occurrence_id);


--
-- Name: provider xpk_provider; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.provider
    ADD CONSTRAINT xpk_provider PRIMARY KEY (provider_id);


--
-- Name: relationship xpk_relationship; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.relationship
    ADD CONSTRAINT xpk_relationship PRIMARY KEY (relationship_id);


--
-- Name: specimen xpk_specimen; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.specimen
    ADD CONSTRAINT xpk_specimen PRIMARY KEY (specimen_id);


--
-- Name: visit_detail xpk_visit_detail; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT xpk_visit_detail PRIMARY KEY (visit_detail_id);


--
-- Name: visit_occurrence xpk_visit_occurrence; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_occurrence
    ADD CONSTRAINT xpk_visit_occurrence PRIMARY KEY (visit_occurrence_id);


--
-- Name: vocabulary xpk_vocabulary; Type: CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.vocabulary
    ADD CONSTRAINT xpk_vocabulary PRIMARY KEY (vocabulary_id);


--
-- Name: idx_care_site_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_care_site_id_1 ON omop_cdm_54.care_site USING btree (care_site_id);

ALTER TABLE omop_cdm_54.care_site CLUSTER ON idx_care_site_id_1;


--
-- Name: idx_concept_name_cn_cache_status; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_concept_name_cn_cache_status ON omop_cdm_54.concept_name_cn_cache USING btree (status);


--
-- Name: idx_concept_name_cn_empty; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_concept_name_cn_empty ON omop_cdm_54.concept USING btree (concept_name) WHERE ((concept_name_cn IS NULL) OR ((concept_name_cn)::text = ''::text));


--
-- Name: idx_concept_standard_name_cn_empty; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_concept_standard_name_cn_empty ON omop_cdm_54.concept USING btree (concept_name) WHERE (((standard_concept)::text = 'S'::text) AND ((concept_name_cn IS NULL) OR ((concept_name_cn)::text = ''::text)));


--
-- Name: idx_condition_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_condition_concept_id_1 ON omop_cdm_54.condition_occurrence USING btree (condition_concept_id);


--
-- Name: idx_condition_era_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_condition_era_concept_id_1 ON omop_cdm_54.condition_era USING btree (condition_concept_id);


--
-- Name: idx_condition_era_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_condition_era_person_id_1 ON omop_cdm_54.condition_era USING btree (person_id);

ALTER TABLE omop_cdm_54.condition_era CLUSTER ON idx_condition_era_person_id_1;


--
-- Name: idx_condition_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_condition_person_id_1 ON omop_cdm_54.condition_occurrence USING btree (person_id);

ALTER TABLE omop_cdm_54.condition_occurrence CLUSTER ON idx_condition_person_id_1;


--
-- Name: idx_condition_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_condition_visit_id_1 ON omop_cdm_54.condition_occurrence USING btree (visit_occurrence_id);


--
-- Name: idx_cost_event_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_cost_event_id ON omop_cdm_54.cost USING btree (cost_event_id);


--
-- Name: idx_death_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_death_person_id_1 ON omop_cdm_54.death USING btree (person_id);

ALTER TABLE omop_cdm_54.death CLUSTER ON idx_death_person_id_1;


--
-- Name: idx_device_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_device_concept_id_1 ON omop_cdm_54.device_exposure USING btree (device_concept_id);


--
-- Name: idx_device_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_device_person_id_1 ON omop_cdm_54.device_exposure USING btree (person_id);

ALTER TABLE omop_cdm_54.device_exposure CLUSTER ON idx_device_person_id_1;


--
-- Name: idx_device_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_device_visit_id_1 ON omop_cdm_54.device_exposure USING btree (visit_occurrence_id);


--
-- Name: idx_domain_domain_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_domain_domain_id ON omop_cdm_54.domain USING btree (domain_id);

ALTER TABLE omop_cdm_54.domain CLUSTER ON idx_domain_domain_id;


--
-- Name: idx_dose_era_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_dose_era_concept_id_1 ON omop_cdm_54.dose_era USING btree (drug_concept_id);


--
-- Name: idx_dose_era_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_dose_era_person_id_1 ON omop_cdm_54.dose_era USING btree (person_id);

ALTER TABLE omop_cdm_54.dose_era CLUSTER ON idx_dose_era_person_id_1;


--
-- Name: idx_drug_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_drug_concept_id_1 ON omop_cdm_54.drug_exposure USING btree (drug_concept_id);


--
-- Name: idx_drug_era_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_drug_era_concept_id_1 ON omop_cdm_54.drug_era USING btree (drug_concept_id);


--
-- Name: idx_drug_era_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_drug_era_person_id_1 ON omop_cdm_54.drug_era USING btree (person_id);

ALTER TABLE omop_cdm_54.drug_era CLUSTER ON idx_drug_era_person_id_1;


--
-- Name: idx_drug_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_drug_person_id_1 ON omop_cdm_54.drug_exposure USING btree (person_id);

ALTER TABLE omop_cdm_54.drug_exposure CLUSTER ON idx_drug_person_id_1;


--
-- Name: idx_drug_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_drug_visit_id_1 ON omop_cdm_54.drug_exposure USING btree (visit_occurrence_id);


--
-- Name: idx_fact_relationship_id1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_fact_relationship_id1 ON omop_cdm_54.fact_relationship USING btree (domain_concept_id_1);


--
-- Name: idx_fact_relationship_id2; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_fact_relationship_id2 ON omop_cdm_54.fact_relationship USING btree (domain_concept_id_2);


--
-- Name: idx_fact_relationship_id3; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_fact_relationship_id3 ON omop_cdm_54.fact_relationship USING btree (relationship_concept_id);


--
-- Name: idx_gender; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_gender ON omop_cdm_54.person USING btree (gender_concept_id);


--
-- Name: idx_location_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_location_id_1 ON omop_cdm_54.location USING btree (location_id);

ALTER TABLE omop_cdm_54.location CLUSTER ON idx_location_id_1;


--
-- Name: idx_measurement_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_measurement_concept_id_1 ON omop_cdm_54.measurement USING btree (measurement_concept_id);


--
-- Name: idx_measurement_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_measurement_person_id_1 ON omop_cdm_54.measurement USING btree (person_id);

ALTER TABLE omop_cdm_54.measurement CLUSTER ON idx_measurement_person_id_1;


--
-- Name: idx_measurement_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_measurement_visit_id_1 ON omop_cdm_54.measurement USING btree (visit_occurrence_id);


--
-- Name: idx_metadata_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_metadata_concept_id_1 ON omop_cdm_54.metadata USING btree (metadata_concept_id);

ALTER TABLE omop_cdm_54.metadata CLUSTER ON idx_metadata_concept_id_1;


--
-- Name: idx_note_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_note_concept_id_1 ON omop_cdm_54.note USING btree (note_type_concept_id);


--
-- Name: idx_note_nlp_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_note_nlp_concept_id_1 ON omop_cdm_54.note_nlp USING btree (note_nlp_concept_id);


--
-- Name: idx_note_nlp_note_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_note_nlp_note_id_1 ON omop_cdm_54.note_nlp USING btree (note_id);

ALTER TABLE omop_cdm_54.note_nlp CLUSTER ON idx_note_nlp_note_id_1;


--
-- Name: idx_note_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_note_person_id_1 ON omop_cdm_54.note USING btree (person_id);

ALTER TABLE omop_cdm_54.note CLUSTER ON idx_note_person_id_1;


--
-- Name: idx_note_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_note_visit_id_1 ON omop_cdm_54.note USING btree (visit_occurrence_id);


--
-- Name: idx_observation_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_observation_concept_id_1 ON omop_cdm_54.observation USING btree (observation_concept_id);


--
-- Name: idx_observation_period_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_observation_period_id_1 ON omop_cdm_54.observation_period USING btree (person_id);

ALTER TABLE omop_cdm_54.observation_period CLUSTER ON idx_observation_period_id_1;


--
-- Name: idx_observation_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_observation_person_id_1 ON omop_cdm_54.observation USING btree (person_id);

ALTER TABLE omop_cdm_54.observation CLUSTER ON idx_observation_person_id_1;


--
-- Name: idx_observation_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_observation_visit_id_1 ON omop_cdm_54.observation USING btree (visit_occurrence_id);


--
-- Name: idx_period_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_period_person_id_1 ON omop_cdm_54.payer_plan_period USING btree (person_id);

ALTER TABLE omop_cdm_54.payer_plan_period CLUSTER ON idx_period_person_id_1;


--
-- Name: idx_person_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_person_id ON omop_cdm_54.person USING btree (person_id);

ALTER TABLE omop_cdm_54.person CLUSTER ON idx_person_id;


--
-- Name: idx_procedure_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_procedure_concept_id_1 ON omop_cdm_54.procedure_occurrence USING btree (procedure_concept_id);


--
-- Name: idx_procedure_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_procedure_person_id_1 ON omop_cdm_54.procedure_occurrence USING btree (person_id);

ALTER TABLE omop_cdm_54.procedure_occurrence CLUSTER ON idx_procedure_person_id_1;


--
-- Name: idx_procedure_visit_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_procedure_visit_id_1 ON omop_cdm_54.procedure_occurrence USING btree (visit_occurrence_id);


--
-- Name: idx_provider_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_provider_id_1 ON omop_cdm_54.provider USING btree (provider_id);

ALTER TABLE omop_cdm_54.provider CLUSTER ON idx_provider_id_1;


--
-- Name: idx_relationship_rel_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_relationship_rel_id ON omop_cdm_54.relationship USING btree (relationship_id);

ALTER TABLE omop_cdm_54.relationship CLUSTER ON idx_relationship_rel_id;


--
-- Name: idx_source_to_concept_map_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_source_to_concept_map_1 ON omop_cdm_54.source_to_concept_map USING btree (source_vocabulary_id);


--
-- Name: idx_source_to_concept_map_2; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_source_to_concept_map_2 ON omop_cdm_54.source_to_concept_map USING btree (target_vocabulary_id);


--
-- Name: idx_source_to_concept_map_3; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_source_to_concept_map_3 ON omop_cdm_54.source_to_concept_map USING btree (target_concept_id);

ALTER TABLE omop_cdm_54.source_to_concept_map CLUSTER ON idx_source_to_concept_map_3;


--
-- Name: idx_source_to_concept_map_c; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_source_to_concept_map_c ON omop_cdm_54.source_to_concept_map USING btree (source_code);


--
-- Name: idx_specimen_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_specimen_concept_id_1 ON omop_cdm_54.specimen USING btree (specimen_concept_id);


--
-- Name: idx_specimen_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_specimen_person_id_1 ON omop_cdm_54.specimen USING btree (person_id);

ALTER TABLE omop_cdm_54.specimen CLUSTER ON idx_specimen_person_id_1;


--
-- Name: idx_visit_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_visit_concept_id_1 ON omop_cdm_54.visit_occurrence USING btree (visit_concept_id);


--
-- Name: idx_visit_det_concept_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_visit_det_concept_id_1 ON omop_cdm_54.visit_detail USING btree (visit_detail_concept_id);


--
-- Name: idx_visit_det_occ_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_visit_det_occ_id ON omop_cdm_54.visit_detail USING btree (visit_occurrence_id);


--
-- Name: idx_visit_det_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_visit_det_person_id_1 ON omop_cdm_54.visit_detail USING btree (person_id);

ALTER TABLE omop_cdm_54.visit_detail CLUSTER ON idx_visit_det_person_id_1;


--
-- Name: idx_visit_person_id_1; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_visit_person_id_1 ON omop_cdm_54.visit_occurrence USING btree (person_id);

ALTER TABLE omop_cdm_54.visit_occurrence CLUSTER ON idx_visit_person_id_1;


--
-- Name: idx_vocabulary_vocabulary_id; Type: INDEX; Schema: omop_cdm_54; Owner: -
--

CREATE INDEX idx_vocabulary_vocabulary_id ON omop_cdm_54.vocabulary USING btree (vocabulary_id);

ALTER TABLE omop_cdm_54.vocabulary CLUSTER ON idx_vocabulary_vocabulary_id;


--
-- Name: care_site fpk_care_site_location_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.care_site
    ADD CONSTRAINT fpk_care_site_location_id FOREIGN KEY (location_id) REFERENCES omop_cdm_54.location(location_id);


--
-- Name: condition_era fpk_condition_era_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_era
    ADD CONSTRAINT fpk_condition_era_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: condition_occurrence fpk_condition_occurrence_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_occurrence
    ADD CONSTRAINT fpk_condition_occurrence_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: condition_occurrence fpk_condition_occurrence_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_occurrence
    ADD CONSTRAINT fpk_condition_occurrence_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: condition_occurrence fpk_condition_occurrence_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_occurrence
    ADD CONSTRAINT fpk_condition_occurrence_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: condition_occurrence fpk_condition_occurrence_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.condition_occurrence
    ADD CONSTRAINT fpk_condition_occurrence_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: cost fpk_cost_cost_domain_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.cost
    ADD CONSTRAINT fpk_cost_cost_domain_id FOREIGN KEY (cost_domain_id) REFERENCES omop_cdm_54.domain(domain_id);


--
-- Name: death fpk_death_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.death
    ADD CONSTRAINT fpk_death_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: device_exposure fpk_device_exposure_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.device_exposure
    ADD CONSTRAINT fpk_device_exposure_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: device_exposure fpk_device_exposure_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.device_exposure
    ADD CONSTRAINT fpk_device_exposure_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: device_exposure fpk_device_exposure_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.device_exposure
    ADD CONSTRAINT fpk_device_exposure_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: device_exposure fpk_device_exposure_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.device_exposure
    ADD CONSTRAINT fpk_device_exposure_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: dose_era fpk_dose_era_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.dose_era
    ADD CONSTRAINT fpk_dose_era_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: drug_era fpk_drug_era_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_era
    ADD CONSTRAINT fpk_drug_era_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: drug_exposure fpk_drug_exposure_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_exposure
    ADD CONSTRAINT fpk_drug_exposure_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: drug_exposure fpk_drug_exposure_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_exposure
    ADD CONSTRAINT fpk_drug_exposure_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: drug_exposure fpk_drug_exposure_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_exposure
    ADD CONSTRAINT fpk_drug_exposure_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: drug_exposure fpk_drug_exposure_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.drug_exposure
    ADD CONSTRAINT fpk_drug_exposure_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: episode_event fpk_episode_event_episode_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.episode_event
    ADD CONSTRAINT fpk_episode_event_episode_id FOREIGN KEY (episode_id) REFERENCES omop_cdm_54.episode(episode_id);


--
-- Name: episode fpk_episode_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.episode
    ADD CONSTRAINT fpk_episode_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: measurement fpk_measurement_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.measurement
    ADD CONSTRAINT fpk_measurement_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: measurement fpk_measurement_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.measurement
    ADD CONSTRAINT fpk_measurement_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: measurement fpk_measurement_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.measurement
    ADD CONSTRAINT fpk_measurement_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: measurement fpk_measurement_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.measurement
    ADD CONSTRAINT fpk_measurement_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: note fpk_note_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note
    ADD CONSTRAINT fpk_note_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: note fpk_note_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note
    ADD CONSTRAINT fpk_note_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: note fpk_note_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note
    ADD CONSTRAINT fpk_note_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: note fpk_note_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.note
    ADD CONSTRAINT fpk_note_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: observation_period fpk_observation_period_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation_period
    ADD CONSTRAINT fpk_observation_period_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: observation fpk_observation_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation
    ADD CONSTRAINT fpk_observation_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: observation fpk_observation_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation
    ADD CONSTRAINT fpk_observation_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: observation fpk_observation_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation
    ADD CONSTRAINT fpk_observation_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: observation fpk_observation_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.observation
    ADD CONSTRAINT fpk_observation_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: payer_plan_period fpk_payer_plan_period_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.payer_plan_period
    ADD CONSTRAINT fpk_payer_plan_period_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: person fpk_person_care_site_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.person
    ADD CONSTRAINT fpk_person_care_site_id FOREIGN KEY (care_site_id) REFERENCES omop_cdm_54.care_site(care_site_id);


--
-- Name: person fpk_person_location_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.person
    ADD CONSTRAINT fpk_person_location_id FOREIGN KEY (location_id) REFERENCES omop_cdm_54.location(location_id);


--
-- Name: person fpk_person_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.person
    ADD CONSTRAINT fpk_person_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: procedure_occurrence fpk_procedure_occurrence_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.procedure_occurrence
    ADD CONSTRAINT fpk_procedure_occurrence_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: procedure_occurrence fpk_procedure_occurrence_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.procedure_occurrence
    ADD CONSTRAINT fpk_procedure_occurrence_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: procedure_occurrence fpk_procedure_occurrence_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.procedure_occurrence
    ADD CONSTRAINT fpk_procedure_occurrence_visit_detail_id FOREIGN KEY (visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: procedure_occurrence fpk_procedure_occurrence_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.procedure_occurrence
    ADD CONSTRAINT fpk_procedure_occurrence_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: provider fpk_provider_care_site_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.provider
    ADD CONSTRAINT fpk_provider_care_site_id FOREIGN KEY (care_site_id) REFERENCES omop_cdm_54.care_site(care_site_id);


--
-- Name: source_to_concept_map fpk_source_to_concept_map_target_vocabulary_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.source_to_concept_map
    ADD CONSTRAINT fpk_source_to_concept_map_target_vocabulary_id FOREIGN KEY (target_vocabulary_id) REFERENCES omop_cdm_54.vocabulary(vocabulary_id);


--
-- Name: specimen fpk_specimen_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.specimen
    ADD CONSTRAINT fpk_specimen_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: visit_detail fpk_visit_detail_care_site_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_care_site_id FOREIGN KEY (care_site_id) REFERENCES omop_cdm_54.care_site(care_site_id);


--
-- Name: visit_detail fpk_visit_detail_parent_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_parent_visit_detail_id FOREIGN KEY (parent_visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: visit_detail fpk_visit_detail_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: visit_detail fpk_visit_detail_preceding_visit_detail_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_preceding_visit_detail_id FOREIGN KEY (preceding_visit_detail_id) REFERENCES omop_cdm_54.visit_detail(visit_detail_id);


--
-- Name: visit_detail fpk_visit_detail_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- Name: visit_detail fpk_visit_detail_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_detail
    ADD CONSTRAINT fpk_visit_detail_visit_occurrence_id FOREIGN KEY (visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: visit_occurrence fpk_visit_occurrence_care_site_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_occurrence
    ADD CONSTRAINT fpk_visit_occurrence_care_site_id FOREIGN KEY (care_site_id) REFERENCES omop_cdm_54.care_site(care_site_id);


--
-- Name: visit_occurrence fpk_visit_occurrence_person_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_occurrence
    ADD CONSTRAINT fpk_visit_occurrence_person_id FOREIGN KEY (person_id) REFERENCES omop_cdm_54.person(person_id);


--
-- Name: visit_occurrence fpk_visit_occurrence_preceding_visit_occurrence_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_occurrence
    ADD CONSTRAINT fpk_visit_occurrence_preceding_visit_occurrence_id FOREIGN KEY (preceding_visit_occurrence_id) REFERENCES omop_cdm_54.visit_occurrence(visit_occurrence_id);


--
-- Name: visit_occurrence fpk_visit_occurrence_provider_id; Type: FK CONSTRAINT; Schema: omop_cdm_54; Owner: -
--

ALTER TABLE ONLY omop_cdm_54.visit_occurrence
    ADD CONSTRAINT fpk_visit_occurrence_provider_id FOREIGN KEY (provider_id) REFERENCES omop_cdm_54.provider(provider_id);


--
-- PostgreSQL database dump complete
--

\unrestrict 8h6UPKqAxWUVVHGi8I4sVYWzRHWxTbt8rgm0R1tXIIO47J9m3W0y88fpy0PeHA7

