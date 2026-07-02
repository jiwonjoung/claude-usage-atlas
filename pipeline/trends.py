#!/usr/bin/env python3
"""Cross-window AEI trends: Aug 2025 (from dash_data.json) + Nov 2025, Feb 2026, Apr 2026, May 2026."""
# NOTE: paths below were parameterized for the public repo. Recreate the inputs:
#   data/    -> the AEI v3 raw CSVs   history/ -> later-release CSVs (see README)
#   ext/     -> external downloads    out/     -> outputs

import pandas as pd, json, math

EXT = './ext'
SP = '.'
HIST = './history'

AUTO = {'directive', 'feedback loop'}
def r(x, n=2): return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), n)

# ---------- reference data (same joins as process.py) ----------
wbc = json.load(open(f'{EXT}/wb_countries.json'))[1]
iso2info = {c['iso2Code']: c['id'] for c in wbc if c['region']['id'] != 'NA'}
iso2info['TW'] = 'TWN'
iso3to2 = {v: k for k, v in iso2info.items()}
wbp = json.load(open(f'{EXT}/wb_pop.json'))[1]
pop3 = {q['countryiso3code']: q['value'] for q in wbp if q['value'] is not None}
pop3['TWN'] = 16_180_000

cen = pd.read_csv(f'{EXT}/census_state_pop.csv')
cen = cen[(cen.SEX == 0) & (cen.AGE.between(15, 64))]
fips_pop = cen.groupby('NAME')['POPEST2024_CIV'].sum().to_dict()
STATE_NAMES = {'AL':'Alabama','AK':'Alaska','AZ':'Arizona','AR':'Arkansas','CA':'California','CO':'Colorado','CT':'Connecticut',
 'DE':'Delaware','DC':'District of Columbia','FL':'Florida','GA':'Georgia','HI':'Hawaii','ID':'Idaho','IL':'Illinois',
 'IN':'Indiana','IA':'Iowa','KS':'Kansas','KY':'Kentucky','LA':'Louisiana','ME':'Maine','MD':'Maryland','MA':'Massachusetts',
 'MI':'Michigan','MN':'Minnesota','MS':'Mississippi','MO':'Missouri','MT':'Montana','NE':'Nebraska','NV':'Nevada',
 'NH':'New Hampshire','NJ':'New Jersey','NM':'New Mexico','NY':'New York','NC':'North Carolina','ND':'North Dakota',
 'OH':'Ohio','OK':'Oklahoma','OR':'Oregon','PA':'Pennsylvania','RI':'Rhode Island','SC':'South Carolina','SD':'South Dakota',
 'TN':'Tennessee','TX':'Texas','UT':'Utah','VT':'Vermont','VA':'Virginia','WA':'Washington','WV':'West Virginia',
 'WI':'Wisconsin','WY':'Wyoming'}
state_pop = {ab: fips_pop.get(nm) for ab, nm in STATE_NAMES.items()}

def collab_mix(d):
    """dict of pattern->pct -> normalized mix + auto/aug of classifiable."""
    tot = sum(v for k, v in d.items() if k not in ('none', 'not_classified'))
    if tot <= 0: return None
    auto = sum(v for k, v in d.items() if k in AUTO) / tot * 100
    return dict(directive=r(d.get('directive')), feedback=r(d.get('feedback loop')),
                learning=r(d.get('learning')), iteration=r(d.get('task iteration')),
                validation=r(d.get('validation')), none=r(d.get('none')),
                auto=r(auto, 1), aug=r(100 - auto, 1))

W = []            # window meta
cai_collab, api_collab = [], []
country_idx, country_auto = {}, {}   # iso2 -> {win: val}
state_idx, state_dir = {}, {}        # code -> {win: val}

def put(dst, key, win, val):
    if val is not None: dst.setdefault(key, {})[win] = val

# ============ Window 1: Aug 2025 from dash_data.json ============
dd = json.load(open(f'{SP}/out/dash_data.json'))
W.append(dict(id='2025-08', label='Aug 2025', span='Aug 4–11, 2025 · 1 week',
              cai_n=dd['meta']['cai_total'], api_n=dd['meta']['api_records'],
              plans='Free + Pro'))
g = dd['globalCai']
cai_collab.append(collab_mix({'directive':g['collab']['directive'],'feedback loop':g['collab']['feedback loop'],
    'learning':g['collab']['learning'],'task iteration':g['collab']['task iteration'],
    'validation':g['collab']['validation'],'none':g['collab']['none']}))
a = dd['globalApi']
api_collab.append(collab_mix({'directive':a['collab']['directive'],'feedback loop':a['collab']['feedback loop'],
    'learning':a['collab']['learning'],'task iteration':a['collab']['task iteration'],
    'validation':a['collab']['validation'],'none':a['collab']['none']}))
for c in dd['countries']:
    put(country_idx, c['id'], '2025-08', c.get('idx'))
    put(country_auto, c['id'], '2025-08', c.get('auto'))
for s in dd['states']:
    put(state_idx, s['id'], '2025-08', s.get('idx'))
    if s.get('collab'): put(state_dir, s['id'], '2025-08', r(s['collab'].get('directive'), 1))

# ============ Windows 2–3: Nov 2025, Feb 2026 (v3-like schema) ============
for win, cf, af, label, span in [
    ('2025-11', f'{HIST}/cai_2025-11.csv', f'{HIST}/api_2025-11.csv', 'Nov 2025', 'Nov 13–20, 2025 · 1 week'),
    ('2026-02', f'{HIST}/cai_2026-02.csv', f'{HIST}/api_2026-02.csv', 'Feb 2026', 'Feb 5–12, 2026 · 1 week'),
]:
    df = pd.read_csv(cf, keep_default_na=False, na_values=[''], low_memory=False)
    api = pd.read_csv(af, keep_default_na=False, na_values=[''], low_memory=False)
    plans = df['platform_and_product'].iloc[0]
    # global + api collaboration
    gc = df[(df.geography=='global') & (df.facet=='collaboration') & (df.variable=='collaboration_pct')]
    cai_collab.append(collab_mix(dict(zip(gc.cluster_name, gc.value))))
    ac = api[(api.facet=='collaboration') & (api.variable=='collaboration_pct')]
    api_collab.append(collab_mix(dict(zip(ac.cluster_name, ac.value))))
    # counts
    cu = df[(df.facet=='country') & (df.variable=='usage_count')].set_index('geo_id')['value']
    api_n = api[(api.facet=='collaboration') & (api.variable=='collaboration_count')]['value'].sum()
    W.append(dict(id=win, label=label, span=span, cai_n=int(cu.sum()), api_n=int(api_n),
                  plans=plans.replace('Claude AI (','').replace(')','')))
    # country usage index (same pooled method, 2024 WB pop)
    cu = cu.drop(index='not_classified', errors='ignore')
    pool = {i2: (cnt, pop3.get(iso2info.get(i2))) for i2, cnt in cu.items()}
    tu = sum(c for c, p in pool.values() if p); tp = sum(p for c, p in pool.values() if p)
    for i2, (cnt, p) in pool.items():
        if p: put(country_idx, i2, win, r((cnt/tu)/(p/tp), 3))
    # country automation
    cc = df[(df.geography=='country') & (df.facet=='collaboration') & (df.variable=='collaboration_pct')]
    for i2, sub in cc.groupby('geo_id'):
        if cu.get(i2, 0) >= 200:
            m = collab_mix(dict(zip(sub.cluster_name, sub.value)))
            if m: put(country_auto, i2, win, m['auto'])
    # US states
    su = df[(df.facet=='country-state') & (df.variable=='usage_count') & (df.geo_id.str.startswith('US-'))]
    sc = {g.split('-')[1]: v for g, v in zip(su.geo_id, su.value)}
    stu = sum(v for k, v in sc.items() if state_pop.get(k))
    stp = sum(state_pop[k] for k in sc if state_pop.get(k))
    for k, v in sc.items():
        if state_pop.get(k): put(state_idx, k, win, r((v/stu)/(state_pop[k]/stp), 3))
    sd = df[(df.geography=='country-state') & (df.facet=='collaboration') & (df.variable=='collaboration_pct')]
    for gid, sub in sd.groupby('geo_id'):
        if gid.startswith('US-') and sc.get(gid.split('-')[1], 0) >= 100:
            put(state_dir, gid.split('-')[1], win, r(dict(zip(sub.cluster_name, sub.value)).get('directive'), 1))

# ============ Windows 4–5: Apr, May 2026 (new schema, monthly) ============
jn = pd.read_csv(f'{HIST}/cai_2026-06.csv', low_memory=False)
ja = pd.read_csv(f'{HIST}/api_2026-06.csv', low_memory=False)
extras = {}
for win, start, label in [('2026-04', '2026-04-01', 'Apr 2026'), ('2026-05', '2026-05-01', 'May 2026')]:
    W.append(dict(id=win, label=label, span=label + ' · full month', cai_n=None, api_n=None,
                  plans='Free + Pro + Max, incl. Cowork'))
    sub = jn[(jn.date_start==start) & (jn.category_name=='overall')]
    gm = dict(zip(sub[sub.geo_level=='global'].metric_id, sub[sub.geo_level=='global'].value))
    def mix_from(md):
        return collab_mix({'directive':md.get('collaboration_directive_pct'),
            'feedback loop':md.get('collaboration_feedback_loop_pct'),
            'learning':md.get('collaboration_learning_pct'),
            'task iteration':md.get('collaboration_task_iteration_pct'),
            'validation':md.get('collaboration_validation_pct'),'none':md.get('collaboration_none_pct')})
    cai_collab.append(mix_from(gm))
    am = ja[(ja.date_start==start) & (ja.category_name=='overall') & (ja.geo_level=='global')]
    api_collab.append(mix_from(dict(zip(am.metric_id, am.value))))
    # countries: idx given; automation computed from pattern pcts
    co = sub[sub.geo_level=='country']
    for gid, csub in co.groupby('geo_id'):
        i2 = iso3to2.get(gid)
        if not i2: continue
        md = dict(zip(csub.metric_id, csub.value))
        put(country_idx, i2, win, r(md.get('usage_per_capita_index'), 3))
        m = mix_from(md)
        if m: put(country_auto, i2, win, m['auto'])
    # US states
    sr = sub[(sub.geo_level=='subregion') & (sub.geo_id.str.startswith('US-'))]
    for gid, ssub in sr.groupby('geo_id'):
        code = gid.split('-')[1]
        md = dict(zip(ssub.metric_id, ssub.value))
        put(state_idx, code, win, r(md.get('usage_per_capita_index'), 3))
        put(state_dir, code, win, r(md.get('collaboration_directive_pct'), 1))
    # extras from May
    if win == '2026-05':
        arts = {k.replace('artifact_','').replace('_pct',''): v for k, v in gm.items() if k.startswith('artifact_')}
        extras = dict(
            use_case=dict(work=r(gm.get('use_case_work_pct'),1), personal=r(gm.get('use_case_personal_pct'),1),
                          coursework=r(gm.get('use_case_coursework_pct'),1)),
            human_only_time_h=r(gm.get('human_only_time_mean'),2),
            with_ai_time_min=r(gm.get('human_with_ai_time_mean'),1),
            ai_autonomy=r(gm.get('ai_autonomy_mean'),2),
            human_only_ability=r(gm.get('human_only_ability_pct'),1),
            multitasking=r(gm.get('multitasking_pct'),1),
            artifacts=sorted(([k, r(v,2)] for k, v in arts.items() if k not in ('none','other')),
                             key=lambda x: -x[1])[:12],
        )

# ---------- assemble ----------
WIN_IDS = [w['id'] for w in W]
def series(dct):
    return {k: [v.get(w) for w in WIN_IDS] for k, v in dct.items()}
c_idx, c_auto = series(country_idx), series(country_auto)
countries_out = {}
for i2, arr in c_idx.items():
    if sum(1 for v in arr if v is not None) >= 2:
        countries_out[i2] = dict(idx=arr, auto=c_auto.get(i2, [None]*5))
trends = dict(windows=W, cai=cai_collab, api=api_collab,
              countries=countries_out, states={k: dict(idx=v, dir=series(state_dir).get(k, [None]*5))
                                               for k, v in series(state_idx).items()},
              extras=extras)
json.dump(trends, open(f'{SP}/out/trends.json', 'w'), separators=(',', ':'))

# ---------- diagnostics ----------
import os
print("windows:", [(w['label'], w['cai_n'], w['api_n'], w['plans']) for w in W])
print("\ncai auto trend:", [c['auto'] for c in cai_collab])
print("api auto trend:", [c['auto'] for c in api_collab])
print("\nUT idx:", trends['states']['UT']['idx'], "| UT dir:", trends['states']['UT']['dir'])
print("DC idx:", trends['states']['DC']['idx'], "| CA idx:", trends['states']['CA']['idx'])
for cc in ['IL','SG','US','KR','IN','BR','KE','JP','DE','GB']:
    if cc in countries_out: print(f"{cc} idx: {countries_out[cc]['idx']}  auto: {countries_out[cc]['auto']}")
print("\ncountries in payload:", len(countries_out), "| states:", len(trends['states']))
print("extras:", {k: v for k, v in extras.items() if k != 'artifacts'})
print("top artifacts:", extras['artifacts'][:6])
print("trends.json KB:", os.path.getsize(f'{SP}/out/trends.json')//1024)
