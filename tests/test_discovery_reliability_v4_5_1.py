"""v4.5.1 offline regression checks: narrowly scoped reliability hardening.

No Gemini key, PostgreSQL, Docker or Fluree connection required.
"""
from banklab_poc import discovery, discovery_agent
from banklab_poc.agent import Switches

PID='DP-CIB-CREDIT-RISK-001'


def inspected_session():
    s=discovery.DiscoverySession(switches=Switches())
    assert discovery.discover('CIB credit exposure FIBO',s)['results']
    assert discovery.inspect(PID,s)['product_id']==PID
    return s


def test_contract_exposes_precise_ontology_search_and_grouping_inputs():
    s=discovery.DiscoverySession(switches=Switches())
    discovery.discover('credit exposure',s)
    first=discovery.inspect(PID,s)
    ops={op['operation']:op for op in first['operations']}
    guidance=ops['validate_fibo_mapping']['parameter_contract']['search_term']
    assert guidance['scope'].startswith('Validates local metadata')
    assert 'borrower_party_id' in guidance['examples']
    grouping=ops['calculate_measure']['parameter_contract']['group_by']
    assert grouping['default']=='all'
    assert set(grouping['allowed_values'])=={'all','borrower','sector','currency'}
    # Contract enhancement must never edit the canonical YAML.
    assert 'parameter_contract' not in discovery.registry()[PID]['operations'][0]


def test_group_by_error_tells_gemini_valid_values():
    s=inspected_session()
    s.named_ids.add('CP-0020')
    args={'metric_name':'committed_exposure','entity_ids':['CP-0020'],'group_by':None}
    err=discovery.execute(PID,'calculate_measure',args,s,group_question=False)
    assert err['error']=='GROUPING_NOT_ALLOWED'
    assert err['default']=='all'
    assert 'all' in err['allowed_values']
    # Validation happened before any financial backend call.


def test_ontology_duplicate_case_variants_no_second_lookup(monkeypatch):
    s=inspected_session()
    calls=[]
    from banklab_poc import semantic_bridge
    def fake_lookup(q):
        calls.append(q)
        return {'source':'Fluree bank/fibo','search_term':q,'mapping_audit':[
            {'source':'fact_loan_facility.borrower_party_id (fibo_class)',
             'status':'UNRESOLVED','declared_fibo':'fibo-loan-ln:Borrower'}],
            'ontology_terms_in_fluree':[]}
    monkeypatch.setattr(semantic_bridge,'resolve_fibo_context',fake_lookup)
    first=discovery.execute(PID,'validate_fibo_mapping',{'search_term':'borrower'},s)
    assert first['source']=='Fluree bank/fibo'
    again=discovery.execute(PID,'validate_fibo_mapping',{'search_term':' BORROWER '},s)
    assert again['status']=='ALREADY_CHECKED_IN_THIS_SESSION'
    assert again['first_search_term']=='borrower'
    assert calls==['borrower']
    # An unrelated precise mapping is still allowed and not incorrectly cached.
    discovery.execute(PID,'validate_fibo_mapping',{'search_term':'commitment_amount'},s)
    assert calls==['borrower','commitment_amount']


def test_compact_ontology_result_keeps_actual_axioms_and_audit_untouched():
    direct={'status':'FOUND_IN_FLUREE','iri':'https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount',
            'label':'has monetary amount','kind':'owl:ObjectProperty',
            'definition':'denotes a monetary amount',
            'direct_axioms_outgoing':[{'predicate':'rdfs:range','other':'MonetaryAmount'}],
            'direct_axioms_incoming':[{'predicate':'rdfs:subPropertyOf','other':'hasCreditLimit'}]}
    raw={'source':'live Fluree bank/fibo','search_term':'loan',
         'metadata_rows':[{'column_name':f'column_{i}'} for i in range(18)],
         'mapping_audit':[{'source':f'source_{i}','status':'UNRESOLVED'} for i in range(12)],
         'metric_definitions':[{'metric':f'metric_{i}'} for i in range(7)],
         'ontology_terms_in_fluree':[direct]}
    small=discovery_agent._compact('execute_governed_request',raw,'validate_fibo_mapping')
    assert len(small['metadata_rows'])==4
    assert small['metadata_rows_truncated_from']==18
    assert len(small['mapping_audit'])==8
    assert small['mapping_audit_truncated_from']==12
    assert small['ontology_terms_in_fluree'][0]['direct_axioms_outgoing']==direct['direct_axioms_outgoing']
    assert small['ontology_terms_in_fluree'][0]['direct_axioms_incoming']==direct['direct_axioms_incoming']
    assert len(raw['metadata_rows'])==18 and len(raw['mapping_audit'])==12
    assert 'answer_readiness_hint' in small


def test_unmapped_term_not_equated_with_absent_ontology_term(monkeypatch):
    s=inspected_session()
    from banklab_poc import semantic_bridge
    monkeypatch.setattr(semantic_bridge,'resolve_fibo_context',lambda q:{
        'status':'NO_MAPPING_FOUND','search_term':q})
    result=discovery.execute(PID,'validate_fibo_mapping',{'search_term':'hasCreditLimit'},s)
    assert result['status']=='NO_MAPPING_FOUND'
    assert 'does NOT prove' in result['interpretation_rule']


def test_fibo_off_denies_operation_before_backend(monkeypatch):
    s=inspected_session()
    s.switches=Switches(ontology=False)
    from banklab_poc import semantic_bridge
    def forbidden(_):
        raise AssertionError('Should not have been called')
    monkeypatch.setattr(semantic_bridge,'resolve_fibo_context',forbidden)
    result=discovery.execute(PID,'validate_fibo_mapping',{'search_term':'borrower'},s)
    assert result['error']=='OPERATION_DENIED'
