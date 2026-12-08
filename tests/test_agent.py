from banklab_poc.agent import Switches, declared_tool_schemas, permitted_names, execute_tool
from banklab_poc.fluree import group_members, is_control_edge


def test_all_array_schemas_have_items():
    for switches in (Switches(False, False, False), Switches(True, True, True)):
        for definition in declared_tool_schemas(switches):
            for prop in definition['parameters_json_schema']['properties'].values():
                if prop['type'] == 'array':
                    assert prop['items']['type'] == 'string'


def test_graph_off_means_no_tool_even_if_model_asks():
    off=Switches(False,False,False)
    assert 'get_group_members' not in permitted_names(off)
    assert 'disabled' in execute_tool('get_group_members',{'root_party_id':'CP-0001'},off)['error']
    assert 'get_metadata' not in permitted_names(off)
    assert 'get_semantics' not in permitted_names(off)


def test_controlling_party_edge_direction():
    triples=[
        {'s':'party/CP-0002','p':'party/fiboControllingParty','o':'party/CP-0001'},
        {'s':'party/CP-0003','p':'party/fiboControllingParty','o':'party/CP-0002'},
        {'s':'party/CP-0010','p':'party/other','o':'party/CP-0001'},
    ]
    assert is_control_edge(triples[0]['p'])
    group=group_members('CP-0001',triples)
    assert group['party_ids']==['CP-0001','CP-0002','CP-0003']
    assert len(group['relationship_evidence'])==2
