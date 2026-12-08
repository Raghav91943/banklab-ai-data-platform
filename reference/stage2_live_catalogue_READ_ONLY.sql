-- BankLab Stage 2 v0.3.5: READ-ONLY live catalogue identity check.
-- Execute against your local PostgreSQL (bank_datalab) AFTER confirming the meta schema exists.
-- Safe: SELECT only; no INSERT, UPDATE, DELETE, DDL or Fluree operations.
-- Source: 22 local draft Gold column IRIs from user-provided v0.3.4 ZIP.
-- Compare every row with the canonical crosswalk and inspect for missing/duplicate bindings.

WITH expected(dataset, column_name, expected_local_iri) AS (
  VALUES
    ('gold.banklab_v2_credit_facilities', 'batch_id', 'https://banklab.example/ontology/core/hasFacilityDemoBatchIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'source_record_id', 'https://banklab.example/ontology/core/hasFacilityProvenanceRecordIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'facility_id', 'https://banklab.example/ontology/credit/hasFacilityIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'borrower_party_id', 'https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'borrower_name', 'https://banklab.example/ontology/credit/hasBorrowerLegalName'),
    ('gold.banklab_v2_credit_facilities', 'borrower_sector', 'https://banklab.example/ontology/credit/hasBorrowerIndustrySector'),
    ('gold.banklab_v2_credit_facilities', 'observed_parent_party_id', 'https://banklab.example/ontology/credit/hasObservedParentPartyIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'as_of_date', 'https://banklab.example/ontology/credit/hasFacilityReportingDate'),
    ('gold.banklab_v2_credit_facilities', 'currency', 'https://banklab.example/ontology/credit/hasFacilityCurrencyCode'),
    ('gold.banklab_v2_credit_facilities', 'commitment_amount', 'https://banklab.example/ontology/credit/hasContractualCommitmentAmount'),
    ('gold.banklab_v2_credit_facilities', 'drawn_amount', 'https://banklab.example/ontology/credit/hasDrawnPrincipalAmount'),
    ('gold.banklab_v2_credit_facilities', 'undrawn_amount', 'https://banklab.example/ontology/credit/hasUndrawnFacilityAmount'),
    ('gold.banklab_v2_credit_facilities', 'margin_bps', 'https://banklab.example/ontology/credit/hasContractualMarginBasisPoints'),
    ('gold.banklab_v2_credit_facilities', 'rate_to_gbp', 'https://banklab.example/ontology/credit/hasSnapshotFxRateToGBP'),
    ('gold.banklab_v2_credit_facilities', 'commitment_gbp', 'https://banklab.example/ontology/credit/hasTranslatedCommitmentGBP'),
    ('gold.banklab_v2_credit_facilities', 'drawn_gbp', 'https://banklab.example/ontology/credit/hasTranslatedDrawnPrincipalGBP'),
    ('gold.banklab_v2_exposure_by_currency', 'batch_id', 'https://banklab.example/ontology/core/hasCurrencySummaryDemoBatchIdentifier'),
    ('gold.banklab_v2_exposure_by_currency', 'as_of_date', 'https://banklab.example/ontology/credit/hasCurrencySummaryReportingDate'),
    ('gold.banklab_v2_exposure_by_currency', 'currency', 'https://banklab.example/ontology/credit/hasSummaryOriginalCurrencyCode'),
    ('gold.banklab_v2_exposure_by_currency', 'facility_count', 'https://banklab.example/ontology/credit/hasFacilityCount'),
    ('gold.banklab_v2_exposure_by_currency', 'original_currency_commitment', 'https://banklab.example/ontology/credit/hasAggregatedCommitmentInOriginalCurrency'),
    ('gold.banklab_v2_exposure_by_currency', 'total_commitment_gbp', 'https://banklab.example/ontology/credit/hasAggregatedCommitmentGBP')
), actual AS (
  SELECT e.dataset, e.column_name, e.expected_local_iri,
    a.asset_id, f.field_id, f.active AS field_active,
    COUNT(m.iri_mapping_id) AS matching_iri_bindings,
    STRING_AGG(m.status, '; ' ORDER BY m.status) AS observed_mapping_status
  FROM expected e
  LEFT JOIN meta.banklab_v2_catalog_assets a
    ON a.schema_name = 'gold' AND e.dataset = ('gold.' || a.object_name) AND a.active
  LEFT JOIN meta.banklab_v2_catalog_fields f
    ON f.asset_id=a.asset_id AND f.column_name=e.column_name AND f.active
  LEFT JOIN meta.banklab_v2_iri_mappings m
    ON m.asset_id=a.asset_id AND m.field_id=f.field_id AND m.target_iri=e.expected_local_iri
    AND m.mapping_scope='FIELD' AND m.iri_source='BANKLAB' AND m.is_active
  GROUP BY e.dataset,e.column_name,e.expected_local_iri,a.asset_id,f.field_id,f.active
)
SELECT *, CASE
 WHEN asset_id IS NULL THEN 'MISSING_ACTIVE_ASSET'
 WHEN field_id IS NULL THEN 'MISSING_ACTIVE_FIELD'
 WHEN matching_iri_bindings=0 THEN 'MISSING_STABLE_IRI_MAPPING'
 WHEN matching_iri_bindings>1 THEN 'DUPLICATE_IRI_MAPPING'
 ELSE 'PRESENT_REVIEW_STATUS_SEPARATELY'
 END AS compatibility_result
FROM actual ORDER BY dataset,column_name;

-- Optional: find active local mappings for these two Gold assets that are NOT one
-- of the canonical v0.3.4 field IRIs, for manual review (do NOT auto-delete).
WITH expected(dataset, column_name, expected_local_iri) AS (
  VALUES
    ('gold.banklab_v2_credit_facilities', 'batch_id', 'https://banklab.example/ontology/core/hasFacilityDemoBatchIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'source_record_id', 'https://banklab.example/ontology/core/hasFacilityProvenanceRecordIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'facility_id', 'https://banklab.example/ontology/credit/hasFacilityIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'borrower_party_id', 'https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'borrower_name', 'https://banklab.example/ontology/credit/hasBorrowerLegalName'),
    ('gold.banklab_v2_credit_facilities', 'borrower_sector', 'https://banklab.example/ontology/credit/hasBorrowerIndustrySector'),
    ('gold.banklab_v2_credit_facilities', 'observed_parent_party_id', 'https://banklab.example/ontology/credit/hasObservedParentPartyIdentifier'),
    ('gold.banklab_v2_credit_facilities', 'as_of_date', 'https://banklab.example/ontology/credit/hasFacilityReportingDate'),
    ('gold.banklab_v2_credit_facilities', 'currency', 'https://banklab.example/ontology/credit/hasFacilityCurrencyCode'),
    ('gold.banklab_v2_credit_facilities', 'commitment_amount', 'https://banklab.example/ontology/credit/hasContractualCommitmentAmount'),
    ('gold.banklab_v2_credit_facilities', 'drawn_amount', 'https://banklab.example/ontology/credit/hasDrawnPrincipalAmount'),
    ('gold.banklab_v2_credit_facilities', 'undrawn_amount', 'https://banklab.example/ontology/credit/hasUndrawnFacilityAmount'),
    ('gold.banklab_v2_credit_facilities', 'margin_bps', 'https://banklab.example/ontology/credit/hasContractualMarginBasisPoints'),
    ('gold.banklab_v2_credit_facilities', 'rate_to_gbp', 'https://banklab.example/ontology/credit/hasSnapshotFxRateToGBP'),
    ('gold.banklab_v2_credit_facilities', 'commitment_gbp', 'https://banklab.example/ontology/credit/hasTranslatedCommitmentGBP'),
    ('gold.banklab_v2_credit_facilities', 'drawn_gbp', 'https://banklab.example/ontology/credit/hasTranslatedDrawnPrincipalGBP'),
    ('gold.banklab_v2_exposure_by_currency', 'batch_id', 'https://banklab.example/ontology/core/hasCurrencySummaryDemoBatchIdentifier'),
    ('gold.banklab_v2_exposure_by_currency', 'as_of_date', 'https://banklab.example/ontology/credit/hasCurrencySummaryReportingDate'),
    ('gold.banklab_v2_exposure_by_currency', 'currency', 'https://banklab.example/ontology/credit/hasSummaryOriginalCurrencyCode'),
    ('gold.banklab_v2_exposure_by_currency', 'facility_count', 'https://banklab.example/ontology/credit/hasFacilityCount'),
    ('gold.banklab_v2_exposure_by_currency', 'original_currency_commitment', 'https://banklab.example/ontology/credit/hasAggregatedCommitmentInOriginalCurrency'),
    ('gold.banklab_v2_exposure_by_currency', 'total_commitment_gbp', 'https://banklab.example/ontology/credit/hasAggregatedCommitmentGBP')
)
SELECT a.asset_id,f.field_id,'gold.'||a.object_name AS dataset, f.column_name,
       m.target_iri, m.mapping_relation, m.status
FROM meta.banklab_v2_iri_mappings m
JOIN meta.banklab_v2_catalog_assets a ON m.asset_id=a.asset_id
JOIN meta.banklab_v2_catalog_fields f ON m.field_id=f.field_id
LEFT JOIN expected e
  ON e.dataset='gold.'||a.object_name AND e.column_name=f.column_name
  AND e.expected_local_iri=m.target_iri
WHERE a.schema_name='gold' AND a.object_name IN ('banklab_v2_credit_facilities','banklab_v2_exposure_by_currency')
 AND a.active AND f.active AND m.is_active AND m.iri_source='BANKLAB' AND m.mapping_scope='FIELD'
 AND e.expected_local_iri IS NULL
ORDER BY dataset,f.column_name,m.target_iri;
