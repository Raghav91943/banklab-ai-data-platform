from banklab_poc.fluree import group_members, party_id


def test_group_traversal_nested():
    triples=[
        {'s':'https://example/party/CP-0002','p':'party/fiboControllingParty','o':'https://example/party/CP-0001'},
        {'s':'party/CP-0003','p':'party/fiboControllingParty','o':'party/CP-0002'},
        {'s':'party/CP-0004','p':'party/fiboControllingParty','o':'party/CP-9999'},
    ]
    result=group_members('CP-0001',triples)
    assert result['party_ids']==['CP-0001','CP-0002','CP-0003']
    assert party_id('https://example/party/CP-0002')=='CP-0002'


def test_no_graph_edges_no_false_members():
    result=group_members('CP-0001',[])
    assert result['party_ids']==['CP-0001']
    assert result['relationship_evidence']==[]
