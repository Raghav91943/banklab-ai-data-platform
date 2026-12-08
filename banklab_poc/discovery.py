"""Discovery-first product registry + governed execution gateway, synthetic POC.

All operations are server-side allowlisted. The model never supplies SQL, endpoints,
roles, source paths, or policy decisions. This is NOT external identity enforcement.
"""
import re
from datetime import date, datetime
from pathlib import Path
from dataclasses import dataclass, field
import yaml
from .agent import Switches
from . import postgres as pg, certified_metrics

REGISTRY_PATH = Path(__file__).resolve().parent.parent / 'reference' / 'discovery_products.yaml'
_PARTY = re.compile(r'^CP-\d{4,}$', re.I)

@dataclass
class DiscoverySession:
    """Mutable proof of what this particular Gemini run really discovered."""
    switches: Switches
    roles: frozenset = field(default_factory=lambda: frozenset({'credit_analyst'}))
    discovered: set = field(default_factory=set)
    inspected: set = field(default_factory=set)
    named_ids: set = field(default_factory=set)
    group_ids: set = field(default_factory=set)
    group_root: str = ''
    requested_date: str = ''
    # Case-insensitive per-run duplicate protection for ontology mapping lookups.
    fibo_searches: dict = field(default_factory=dict)


def registry():
    """Server-owned, locally packaged product contracts. Never accept model-supplied files."""
    raw = yaml.safe_load(REGISTRY_PATH.read_text(encoding='utf-8'))
    products = raw.get('products', []) if isinstance(raw, dict) else []
    if not isinstance(products, list) or not products:
        raise RuntimeError('No valid local discovery product registry')
    if not all(isinstance(p, dict) and isinstance(p.get('product_id'), str) and isinstance(p.get('operations'), list) for p in products):
        raise RuntimeError('Malformed local product contract')
    ids = [p['product_id'] for p in products]
    if len(set(ids)) != len(ids):
        raise RuntimeError('Invalid or duplicate local product contracts')
    return {p['product_id']: p for p in products}


def allowed_operation(operation, switches):
    conditions = {'relationships': switches.graph, 'measures': switches.semantics,
                  'metadata': switches.metadata, 'fibo': switches.ontology}
    return all(conditions.get(requirement, False) for requirement in operation.get('requires', []))


def discover(query, session):
    if not session.switches.metadata:
        return {'error':'CATALOG_DISABLED', 'reason':'Product discovery requires metadata access.'}
    if not isinstance(query, str) or not (2 <= len(query.strip()) <= 500):
        return {'error':'Query must contain 2–500 characters'}
    if 'credit_analyst' not in session.roles:
        return {'error':'ACCESS_DENIED', 'reason':'Demo role lacks product discovery permission'}
    # Token matching (not arbitrary substring matching): stopwords and one-letter
    # fragments must not make an irrelevant product appear discoverable.
    stop={'what','which','whose','the','this','that','our','for','and','with','from',
          'including','all','its','are','was','were','when','where','how','much','many',
          'can','you','please','show','give','tell','about','as','of','to','in','on','at',
          'a','an','is','we','i','do','does','have','has','by','total'}
    terms={t.rstrip('s') if len(t)>4 else t for t in re.findall(r'[a-z0-9]+',query.casefold())
           if len(t)>1 and t not in stop}
    hits=[]
    for product in registry().values():
        vocabulary=' '.join([product['name'],product['description'],product['domain'],*product.get('tags', [])]).casefold()
        product_terms={t.rstrip('s') if len(t)>4 else t for t in re.findall(r'[a-z0-9]+',vocabulary)}
        overlap=len(terms & product_terms)
        if overlap:
            hits.append((overlap, {'product_id': product['product_id'], 'name':product['name'],
                         'domain':product['domain'],'description':product['description'],
                         'trust':product['trust']}))
    hits.sort(key=lambda pair:-pair[0])
    found=[x[1] for x in hits[:10]]
    session.discovered.update(p['product_id'] for p in found)
    return {'source':'BankLab local discovery registry', 'results':found,
            'discovery_note':'One synthetic data product is currently published; this is not evidence of enterprise-scale ranking.'}


def inspect(product_id, session):
    if product_id not in session.discovered:
        return {'error':'DISCOVERY_REQUIRED','reason':'Discover the product in this run before inspecting it.'}
    p=registry().get(product_id)
    if not p:
        return {'error':'UNKNOWN_PRODUCT'}
    if 'credit_analyst' not in session.roles:
        return {'error':'ACCESS_DENIED'}
    # Copy the published operation contracts so per-run guidance does not mutate
    # the server-owned registry. The model sees only operations that are enabled.
    visible=[dict(o) for o in p['operations'] if allowed_operation(o,session.switches)]
    for operation in visible:
        if operation['operation']=='calculate_measure':
            operation['parameter_contract']={
                'group_by': {'type':'string','allowed_values':list(certified_metrics.ALLOWED_GROUPS),
                             'default':'all','guidance':'For one total, omit group_by or use all. Do not use none or null.'},
                'as_of_date': {'type':'string','format':'YYYY-MM-DD',
                               'availability':'Latest facility snapshot only; unavailable dates must be rejected.'},
                'metric_name': {'allowed_values':list(p.get('supported_measures',[]))},
                'entity_ids': {'type':'array','items':'CP-xxxx party IDs',
                               'guidance':'Must come from live, authorised entity / relationship resolution.'},
            }
        if operation['operation']=='validate_fibo_mapping':
            operation['parameter_contract']={
                'search_term': {'type':'string',
                                'examples':['commitment_amount','borrower_party_id'],
                                'guidance':'Use narrow, distinct mapped column or declared FIBO terms; avoid broad Loan searches and case-only repeats.',
                                'scope':'Validates local metadata-to-FIBO mappings. Not a general ontology search.'}
            }
    session.inspected.add(product_id)
    measures=certified_metrics.metric_config() if session.switches.semantics else {}
    definitions=[{'metric_name':name,'business_name':measures.get(name,{}).get('business_name',name),
                  'description':measures.get(name,{}).get('description',''),
                  'fibo_reference_is_declaration':measures.get(name,{}).get('fibo_alignment','')}
                 for name in p.get('supported_measures',[]) if name in certified_metrics.ALLOWED_METRICS] if isinstance(measures,dict) and 'error' not in measures else []
    return {'source':'BankLab local data product contract',
            'product_id':p['product_id'],'name':p['name'],'description':p['description'],
            'owner':p['owner'],'classification':p['classification'], 'trust':p['trust'],
            'supported_measures':definitions,
            'operations':visible,
            'disabled_operation_count':len(p['operations'])-len(visible),
            'execution_contract':'Server-side allowlist; not arbitrary SQL or free-form endpoint access.',
            'historical_data_limit':'Calculation engine currently uses latest facility snapshot only.',
            'scope_limit':'Observed hierarchy not independently legally certified.'}


def _clean_ids(value):
    if not isinstance(value,list) or len(value)>250 or any(not isinstance(v,str) or not _PARTY.fullmatch(v) for v in value):
        return None
    return list(dict.fromkeys(v.upper() for v in value))


def _params_only(params, names):
    return isinstance(params,dict) and set(params).issubset(set(names))


def execute(product_id, operation, params, session, group_question=False, question_ids=()):
    """Server gate: inspected contract, permission, operation and entity-scope checks."""
    if 'credit_analyst' not in session.roles:
        return {'error':'ACCESS_DENIED'}
    if product_id not in session.inspected:
        return {'error':'INSPECTION_REQUIRED','reason':'Inspect an authorised product before consumption.'}
    product=registry().get(product_id)
    if not product:
        return {'error':'UNKNOWN_PRODUCT'}
    ops={o['operation']:o for o in product['operations']}
    spec=ops.get(operation)
    if not spec or not allowed_operation(spec,session.switches):
        return {'error':'OPERATION_DENIED','operation':operation}
    if not isinstance(params,dict) or not _params_only(params, spec['parameters']):
        return {'error':'UNAPPROVED_PARAMETERS','allowed':spec['parameters']}
    if operation=='lookup_entity':
        name=params.get('name_fragment','')
        if not isinstance(name,str) or not 2<=len(name)<=80:
            return {'error':'INVALID_NAME_SEARCH'}
        result=pg.find_counterparties(name)
        session.named_ids.update(str(r['party_id']).upper() for r in result.get('results',[]) if r.get('party_id'))
        return result
    if operation=='resolve_group':
        root=str(params.get('root_party_id','')).upper()
        if not _PARTY.fullmatch(root) or root not in (session.named_ids | set(question_ids)):
            return {'error':'ROOT_NOT_DISCOVERED','reason':'Resolve the name or use an explicitly supplied party ID.'}
        result=pg.group_members(root)
        if (isinstance(result,dict) and not result.get('error')
                and result.get('source')=='PostgreSQL silver.dim_counterparty'
                and not result.get('bounded_query_exhausted')
                and root in result.get('party_ids',[])
                and all(isinstance(v,str) and _PARTY.fullmatch(v) for v in result.get('party_ids',[]))):
            session.group_ids=set(str(v).upper() for v in result['party_ids'])
            session.group_root=root
        return result
    if operation in ('calculate_measure','raw_facility_summary'):
        ids=_clean_ids(params.get('entity_ids'))
        if not ids:
            return {'error':'EXPLICIT_ENTITY_IDS_REQUIRED','reason':'Unfiltered portfolio totals are not group totals.'}
        requested=set(ids)
        if group_question and session.switches.graph:
            if (not session.group_ids or requested!=session.group_ids
                    or (set(question_ids) and session.group_root not in set(question_ids))):
                return {'error':'GROUP_SCOPE_DENIED','reason':'Entity IDs must match fresh, complete-enough PostgreSQL hierarchy evidence from this run.'}
        else:
            if group_question and not session.switches.graph and len(requested)!=1:
                return {'error':'GROUP_RELATIONSHIPS_DISABLED',
                        'reason':'Without relationship access, one explicitly identified entity may be evaluated, not a supposed group.'}
            allow=session.named_ids | set(question_ids)
            if not requested.issubset(allow):
                return {'error':'ENTITY_SCOPE_DENIED','reason':'Use explicitly supplied or live name-discovered IDs.'}
        if operation=='raw_facility_summary':
            result=pg.exposure_summary(ids)
            result['scope_caveat']='RAW_SOURCE_AMOUNTS_NOT_GOVERNED_OR_CURRENCY_CONVERTED'
        else:
            metric=params.get('metric_name')
            if metric not in product.get('supported_measures',[]):
                return {'error':'MEASURE_NOT_IN_PRODUCT_CONTRACT'}
            grouping=params.get('group_by','all')
            if grouping not in certified_metrics.ALLOWED_GROUPS:
                return {'error':'GROUPING_NOT_ALLOWED',
                        'allowed_values':list(certified_metrics.ALLOWED_GROUPS),
                        'default':'all',
                        'reason':'Omit group_by or use all for an ungrouped total; none and null are invalid.'}
            requested_date=params.get('as_of_date')
            if requested_date is not None:
                if (not isinstance(requested_date,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',requested_date)):
                    return {'error':'INVALID_SNAPSHOT_DATE'}
                try:
                    date.fromisoformat(requested_date)
                except ValueError:
                    return {'error':'INVALID_SNAPSHOT_DATE'}
            if session.requested_date and requested_date and requested_date!=session.requested_date:
                return {'error':'QUESTION_DATE_MISMATCH', 'date_in_question':session.requested_date}
            effective_date=session.requested_date or requested_date
            result=certified_metrics.query_certified_metric(metric,grouping,ids)
            if not isinstance(result,dict) or result.get('error'):
                return result
            if effective_date and result.get('as_of_date')!=effective_date:
                return {'error':'REQUESTED_DATE_UNAVAILABLE', 'requested_date':effective_date,
                        'available_latest_snapshot':result.get('as_of_date'),
                        'reason':'Backend supports only latest snapshot; other dates must not be misrepresented.'}
            result['execution_path']='DISCOVERED_PRODUCT_APPROVED_MEASURE'
        if group_question and (not session.switches.graph):
            result['scope_caveat']='ENTITY_ONLY; group membership unavailable, do NOT call this a group total.'
        return result
    if operation=='validate_fibo_mapping':
        term=params.get('search_term','')
        if not isinstance(term,str) or not 2<=len(term)<=100:
            return {'error':'INVALID_FIBO_SEARCH'}
        # Protect the live Fluree/metadata layer from case-only retries in one
        # question. Earlier evidence remains in the agent's conversation/trace.
        normalised=' '.join(term.split()).casefold()
        if normalised in session.fibo_searches:
            return {'status':'ALREADY_CHECKED_IN_THIS_SESSION',
                    'search_term':term,
                    'first_search_term':session.fibo_searches[normalised],
                    'reason':'This mapping lookup already ran. Use earlier evidence; do not repeat it.'}
        from .semantic_bridge import resolve_fibo_context
        result=resolve_fibo_context(term)
        if isinstance(result,dict) and not result.get('error'):
            session.fibo_searches[normalised]=term
            if result.get('status')=='NO_MAPPING_FOUND':
                # The operation searches mapped metadata, not arbitrary FIBO IRIs.
                result=dict(result)
                result['interpretation_rule']='No matching local mapping found; this does NOT prove that a concept is absent from the Fluree ontology or full FIBO.'
        return result
    return {'error':'UNKNOWN_OPERATION'}


_MONTHS={name.lower():number for number,name in enumerate(
    ('January','February','March','April','May','June','July','August','September','October','November','December'),1)}

def explicit_question_date(question):
    """Recognise ISO date or '30 September 2026' in a banking question.

    An unknown date format must not be silently assumed supported; the source
    metric engine remains latest-snapshot-only.
    """
    if not isinstance(question,str): return ''
    iso=re.search(r'\b(\d{4}-\d{2}-\d{2})\b',question)
    if iso:
        try:return date.fromisoformat(iso.group(1)).isoformat()
        except ValueError:return ''
    human=re.search(r'\b(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\b',question)
    if human and human.group(2).lower() in _MONTHS:
        try:return date(int(human.group(3)),_MONTHS[human.group(2).lower()],int(human.group(1))).isoformat()
        except ValueError:return ''
    return ''
