"""Graph-off runs must reason with remaining tools, not use a static zero-token response."""
from banklab_poc.agent import (Switches, requires_group_hierarchy, permitted_names,
                              authorize_exposure_args, experiment_guidance)


def test_group_prompt_graph_off_is_model_eligible():
    flags=Switches(metadata=True,semantics=True,graph=False)
    assert 'get_group_members' not in permitted_names(flags)
    assert 'query_governed_metric' in permitted_names(flags)
    guidance=experiment_guidance('CP-0020 including all subsidiaries',flags)
    assert 'ROOT/ENTITY-ONLY' in guidance
    assert 'Do NOT claim any group-inclusive total' in guidance


def test_hierarchy_detection_is_scoped():
    assert not requires_group_hierarchy('What is the committed exposure for CP-0020 only?')
    assert requires_group_hierarchy('Which direct and indirect subsidiaries belong to CP-0020?')
    assert requires_group_hierarchy('What is the exposure to the entire corporate group?')


def test_scope_enforced_in_python():
    flags=Switches(metadata=True,semantics=True,graph=False)
    q='Committed exposure to CP-0020 including all subsidiaries'
    allowed={'CP-0020'}
    assert authorize_exposure_args('query_governed_metric',{
        'metric_name':'committed_exposure','entity_ids':['CP-0020']},q,flags,allowed) is None
    unauthorized=authorize_exposure_args('query_governed_metric',{
        'metric_name':'committed_exposure','entity_ids':['CP-0039']},q,flags,allowed)
    assert 'ENTITY_SCOPE_DENIED' in unauthorized['error']
    unscoped=authorize_exposure_args('query_governed_metric',{
        'metric_name':'committed_exposure'},q,flags,allowed)
    assert 'GROUP_SCOPE_REQUIRED' in unscoped['error']
    assert authorize_exposure_args('get_exposure_summary',{'entity_ids':['CP-0020','CP-0044']},q,flags,allowed)['error']
