"""License-aware private research. Permission to study is not approval to ship."""
import copy
import hashlib
import re

RESEARCH_LICENSES = ['MIT','Apache-2.0','BSD-2-Clause','BSD-3-Clause','ISC','Unlicense','CC0-1.0','MPL-2.0',
    'GPL-2.0','GPL-2.0-only','GPL-2.0-or-later','GPL-3.0','GPL-3.0-only','GPL-3.0-or-later',
    'LGPL-2.1','LGPL-2.1-only','LGPL-2.1-or-later','LGPL-3.0','LGPL-3.0-only','LGPL-3.0-or-later',
    'AGPL-3.0','AGPL-3.0-only','AGPL-3.0-or-later']


def reference_terms(spdx):
    spdx=spdx if isinstance(spdx,str) else 'NOASSERTION'
    conditions=['preserve_applicable_license_and_copyright_notices','check_file_and_dependency_specific_terms_before_adoption']
    if spdx=='MPL-2.0':conditions.append('file_level_source_obligations_when_applicable')
    if 'GPL' in spdx:conditions.append('source_distribution_and_linking_obligations_when_applicable')
    if spdx.startswith('AGPL'):conditions.append('network_service_source_obligations_when_applicable')
    return {'spdx_id':spdx,'scope':'private_research_reference','recognized':spdx in RESEARCH_LICENSES,
        'conditions':conditions,'integration_approved':False,'adoption_requires_use_specific_plan':True,
        'private_repository_does_not_erase_license_conditions':True}


def validate_license_evidence(document):
    rows=document.get('evidence',[])
    if not isinstance(rows,list) or len(rows)>50:raise ValueError('Invalid license evidence budget')
    for r in rows:
        if (not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',r.get('source',''))
                or not re.fullmatch(r'(?i:license|copying|unlicense)(?:\.[A-Za-z0-9_-]+)?',r.get('path',''))
                or not re.fullmatch(r'[a-f0-9]{64}',r.get('sha256','')) or r.get('spdx_id') not in RESEARCH_LICENSES):
            raise ValueError('Invalid license evidence identity')
    return rows


def resolve_license(client,name,commit,metadata,evidence):
    """Use a reviewed notice only after fetching its identical bytes at this commit."""
    if (metadata.get('license') or {}).get('spdx_id') not in (None,'NOASSERTION'):
        return metadata
    for r in evidence:
        if r['source'].lower()!=name.lower():continue
        raw=client.file(name,r['path'],commit)
        if hashlib.sha256(raw).hexdigest()!=r['sha256']:continue
        result=copy.deepcopy(metadata)
        result['license']={'spdx_id':r['spdx_id'],'evidence':{
            'path':r['path'],'sha256':r['sha256'],'at_commit':commit,
            'url':'https://github.com/'+name+'/blob/'+commit+'/'+r['path'],
            'method':'reviewed_notice_exact_bytes_not_metadata_guess'}}
        return result
    return metadata
