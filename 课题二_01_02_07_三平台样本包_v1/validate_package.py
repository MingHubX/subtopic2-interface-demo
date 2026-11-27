"""Dependency-free validation of this schema subset, IDs and every packaged file."""
import hashlib
import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parent
def load(name):return json.loads((ROOT/name).read_text(encoding='utf-8'))
def validate(value,schema,path='$'):
    kinds=schema.get('type')
    if isinstance(kinds,str):kinds=[kinds]
    matches={'null':value is None,'string':isinstance(value,str),'object':isinstance(value,dict),
        'array':isinstance(value,list),'integer':isinstance(value,int) and not isinstance(value,bool),
        'number':isinstance(value,(int,float)) and not isinstance(value,bool)}
    if kinds and not any(matches[k] for k in kinds):raise ValueError(f'{path}: type mismatch')
    if 'enum' in schema and value not in schema['enum']:raise ValueError(f'{path}: enum mismatch')
    if isinstance(value,dict):
        for key in schema.get('required',[]):
            if key not in value:raise ValueError(f'{path}: missing {key}')
        for key,rule in schema.get('properties',{}).items():
            if key in value:validate(value[key],rule,path+'.'+key)
    elif isinstance(value,list):
        if len(value)<schema.get('minItems',0):raise ValueError(f'{path}: insufficient items')
        for i,item in enumerate(value):validate(item,schema.get('items',{}),f'{path}[{i}]')
    elif isinstance(value,str) and schema.get('pattern'):
        if not re.search(schema['pattern'],value):raise ValueError(f'{path}: invalid pattern')
    elif isinstance(value,(int,float)) and not isinstance(value,bool):
        if value<schema.get('minimum',float('-inf')):raise ValueError(f'{path}: too small')
def local(relative):
    path=(ROOT/relative).resolve()
    if ROOT not in path.parents or not path.is_file():raise ValueError(f'Invalid or missing package path: {relative}')
    return path
def main():
    data=load('input.json');schema=load('input.schema.json');validate(data,schema)
    ids={c['content_id'] for c in data['contents']}
    assert len(ids)==len(data['contents'])==data['dataset']['content_count']
    platforms={p['platform_id'] for p in data['platforms']}
    sources={s['provenance_id'] for s in data['provenance']}
    pending=[]
    for c in data['contents']:
        assert c['platform_id'] in platforms and set(c['provenance_ids'])<=sources
        original={a['asset_id'] for a in c['assets']}
        assets=c['assets']+[c['processing']['audio']]+c['processing']['frames']
        for asset in assets:
            path=local(asset['path'])
            assert path.stat().st_size==asset['bytes']
            assert hashlib.sha256(path.read_bytes()).hexdigest()==asset['sha256']
            assert asset['derived_from'] is None or asset['derived_from'] in original
        for r in c['processing']['ocr']:local(r['image_uri'])
        local(c['processing']['asr']['artifact_path']);local(c['processing']['ocr_artifact_path'])
        for field in ('event_id','fact_anchor','stance'):
            if c[field] is None:pending.append({'content_id':c['content_id'],'field':field})
    for s in data['provenance']:
        raw=local(s['source_record']).read_bytes().rstrip(b'\n')
        assert hashlib.sha256(raw).hexdigest()==s['raw_line_sha256']
    for file in load('manifest.json')['files']:
        path=local(file['path'])
        assert path.stat().st_size==file['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==file['sha256']
    report={'structure_and_files_valid':True,'request_fields_fully_populated':not pending,
        'content_count':len(ids),'platforms':sorted(platforms),'pending_required_fields':pending,
        'validation_scope':'Checks this package schema subset, IDs, references, all file fingerprints; does not certify facts or model semantics.'}
    (ROOT/'validation_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
