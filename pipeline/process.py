#!/usr/bin/env python3
"""Process AEI v3 raw data + external sources into one dashboard JSON payload."""
# NOTE: paths below were parameterized for the public repo. Recreate the inputs:
#   data/    -> the AEI v3 raw CSVs (aei_raw_claude_ai_*.csv, aei_raw_1p_api_*.csv)
#   ext/     -> external downloads (see README "Rebuilding" for the exact curl commands)
#   out/     -> outputs (dash_data.json, map_paths.json)

import pandas as pd, numpy as np, json, re, math
from collections import defaultdict

EXT = './ext'
SRC = './data'
OUT = './out/dash_data.json'

# keep_default_na so Namibia's ISO-2 code "NA" survives as a string
df = pd.read_csv(f'{SRC}/aei_raw_claude_ai_2025-08-04_to_2025-08-11.csv', keep_default_na=False, na_values=[''])
api = pd.read_csv(f'{SRC}/aei_raw_1p_api_2025-08-04_to_2025-08-11.csv', keep_default_na=False, na_values=[''])

# ---------- External: World Bank countries (region, income, names) ----------
wbc = json.load(open(f'{EXT}/wb_countries.json'))[1]
REGION_NAMES = {'EAS':'East Asia & Pacific','ECS':'Europe & Central Asia','LCN':'Latin America & Caribbean',
    'MEA':'Middle East & N. Africa','NAC':'North America','SAS':'South Asia','SSF':'Sub-Saharan Africa'}
INCOME_NAMES = {'HIC':'High income','UMC':'Upper-middle income','LMC':'Lower-middle income','LIC':'Low income'}
iso2info = {}
for c in wbc:
    if c['region']['id'] == 'NA':  # aggregates
        continue
    iso2info[c['iso2Code']] = dict(iso3=c['id'], name=c['name'],
        region=REGION_NAMES.get(c['region']['id'], c['region']['value'].strip()),
        income=INCOME_NAMES.get(c['incomeLevel']['id'], c['incomeLevel']['value']))
# Taiwan not in WB; AEI supplements it (NDC projections). IMF classifies as advanced economy.
iso2info['TW'] = dict(iso3='TWN', name='Taiwan', region='East Asia & Pacific', income='High income')
# Small territories absent from World Bank list: give names; pop/GDP stay null (excluded from index)
for code, nm, reg in [('RE','Réunion','Sub-Saharan Africa'), ('MQ','Martinique','Latin America & Caribbean'),
                      ('GP','Guadeloupe','Latin America & Caribbean'), ('GF','French Guiana','Latin America & Caribbean'),
                      ('JE','Jersey','Europe & Central Asia'), ('GG','Guernsey','Europe & Central Asia')]:
    iso2info.setdefault(code, dict(iso3=None, name=nm, region=reg, income='High income'))
NAME_OVERRIDES = {'KR':'South Korea','RU':'Russia','EG':'Egypt','IR':'Iran','VE':'Venezuela','SY':'Syria',
 'LA':'Laos','CD':'DR Congo','CG':'Congo','KG':'Kyrgyzstan','SK':'Slovakia','TR':'Turkey','VN':'Vietnam',
 'BN':'Brunei','MK':'North Macedonia','MD':'Moldova','TZ':'Tanzania','YE':'Yemen','BS':'Bahamas',
 'GM':'Gambia','KN':'St. Kitts & Nevis','LC':'St. Lucia','VC':'St. Vincent & Grenadines','FM':'Micronesia',
 'CZ':'Czechia','CI':"Côte d'Ivoire",'HK':'Hong Kong','MO':'Macao','PS':'Palestine','XK':'Kosovo','CV':'Cabo Verde'}
for k, v in NAME_OVERRIDES.items():
    if k in iso2info: iso2info[k]['name'] = v

# ---------- Working-age population (WB 2024, + Taiwan NDC) ----------
wbp = json.load(open(f'{EXT}/wb_pop.json'))[1]
pop3 = {r['countryiso3code']: r['value'] for r in wbp if r['value'] is not None}
pop3['TWN'] = 16_180_000  # Taiwan NDC 2024 projection, ages 15-64 (AEI supplement source)

# ---------- GDP (IMF NGDPD 2024, billions USD) ----------
imf = json.load(open(f'{EXT}/imf_gdp.json'))['values']['NGDPD']
gdp3 = {k: v['2024'] * 1e9 for k, v in imf.items() if v.get('2024') is not None}

# ---------- Internet users (WB/ITU IT.NET.USER.ZS most-recent x SP.POP.TOTL 2024) ----------
wbnet = json.load(open(f'{EXT}/wb_net.json'))[1]
netpct3 = {}
for rec in wbnet:
    if rec['value'] is None: continue
    i3, yr = rec['countryiso3code'], int(rec['date'])
    if i3 not in netpct3 or yr > netpct3[i3][1]: netpct3[i3] = (rec['value'], yr)
poptot3 = {rec['countryiso3code']: rec['value'] for rec in json.load(open(f'{EXT}/wb_poptotal.json'))[1]
           if rec['value'] is not None}
netusers3 = {i3: netpct3[i3][0] / 100 * poptot3[i3] for i3 in netpct3 if i3 in poptot3}
netusers3['TWN'] = 0.907 * 23_400_000  # Taiwan: ~90.7% penetration (2023), supplement like population

# ---------- O*NET task -> SOC major groups ----------
SOC_NAMES = {'11':'Management','13':'Business & Financial','15':'Computer & Mathematical','17':'Architecture & Engineering',
 '19':'Life, Physical & Social Science','21':'Community & Social Service','23':'Legal','25':'Education & Library',
 '27':'Arts, Design, Media & Entertainment','29':'Healthcare Practitioners','31':'Healthcare Support','33':'Protective Service',
 '35':'Food Preparation & Serving','37':'Building & Grounds Maintenance','39':'Personal Care & Service','41':'Sales',
 '43':'Office & Administrative Support','45':'Farming, Fishing & Forestry','47':'Construction & Extraction',
 '49':'Installation, Maintenance & Repair','51':'Production','53':'Transportation & Material Moving','55':'Military'}
onet = pd.read_csv(f'{EXT}/onet_tasks.txt', sep='\t')
occ = pd.read_csv(f'{EXT}/onet_occ.txt', sep='\t')[['O*NET-SOC Code', 'Title']]
onet = onet.merge(occ, on='O*NET-SOC Code', how='left')
onet['tl'] = onet['Task'].str.strip().str.lower()
onet['soc2'] = onet['O*NET-SOC Code'].str[:2]
task2soc = onet.groupby('tl')['soc2'].agg(lambda s: sorted(set(s))).to_dict()
# also task -> a representative occupation title (most common)
task2occ = onet.groupby('tl')['Title'].agg(lambda s: s.mode().iloc[0]).to_dict()

def soc_mix(task_pct_series):
    """Fractional attribution of task pcts to SOC major groups. Returns (mix dict, coverage)."""
    acc, covered, total = defaultdict(float), 0.0, 0.0
    for task, pct in task_pct_series.items():
        if task in ('none', 'not_classified'): continue
        total += pct
        groups = task2soc.get(task)
        if not groups: continue
        covered += pct
        w = pct / len(groups)
        for g in groups: acc[g] += w
    if covered == 0: return {}, 0.0
    return {g: v / covered * 100 for g, v in acc.items()}, (covered / total * 100 if total else 0)

# ---------- Census state working-age pop (2024) ----------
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
 'WI':'Wisconsin','WY':'Wyoming','PR':'Puerto Rico'}
state_pop = {abbr: fips_pop.get(name) for abbr, name in STATE_NAMES.items()}
state_pop['PR'] = state_pop.get('PR') or 2_070_000  # PR not in civ file; ACS 2023 est ages 15-64

# ---------- helpers ----------
AUTO = {'directive', 'feedback loop'}
AUG = {'validation', 'task iteration', 'learning'}

def collab_split(sub):
    """automation/augmentation % of classified collaboration."""
    d = dict(zip(sub.cluster_name, sub.value))
    tot = sum(v for k, v in d.items() if k not in ('none', 'not_classified'))
    if tot <= 0: return None, None, d
    auto = sum(v for k, v in d.items() if k in AUTO) / tot * 100
    aug = sum(v for k, v in d.items() if k in AUG) / tot * 100
    return auto, aug, d

def r(x, n=2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), n)

LABELS = {
 # claude.ai L2
 'Provide comprehensive software development assistance across multiple programming domains and technologies':'Software development',
 'Provide educational tutoring and academic assistance across multiple subjects and disciplines':'Tutoring & academic help',
 'Help develop and debug complete web applications and user interfaces':'Web app development',
 'Help edit, improve, and create professional written documents and communications':'Writing & document editing',
 'Provide technical IT support and troubleshooting assistance':'IT support & troubleshooting',
 'Provide technical and academic assistance across scientific research and educational domains':'Scientific research assistance',
 'Provide comprehensive financial guidance and investment assistance across multiple domains':'Financial & investment guidance',
 'Analyze and process data from documents, visual media, and business sources':'Data & document analysis',
 'Create comprehensive digital marketing strategies and promotional content':'Marketing & promotional content',
 'Provide multilingual translation services and language learning assistance':'Translation & language learning',
 'Provide medical and sports training guidance':'Health & fitness guidance',
 'Provide personalized lifestyle advice and recommendations across relationships, spirituality, entertainment, beauty, and parenting':'Lifestyle & personal advice',
 'Help create visual content, graphics, and multimedia for digital platforms':'Visual & multimedia creation',
 'Help with automation scripts, robotics programming, and workflow optimization tasks':'Automation & scripting',
 'Provide business operations support and strategic consulting services':'Business ops & strategy',
 'Provide comprehensive domestic life and household management guidance':'Household & domestic life',
 'Provide comprehensive legal assistance including immigration and document services':'Legal & immigration help',
 'Help with job applications, resumes, and career advancement':'Job search & careers',
 'Help develop and debug cross-platform mobile applications with Flutter':'Mobile app development',
 'Assist with creative writing across multiple genres including humor and romantic roleplay':'Creative writing & roleplay',
 'Help plan and organize events, schedules, and travel arrangements':'Travel & event planning',
 'Create comprehensive K-12 educational materials and teaching resources':'K-12 teaching materials',
 'Help with Docker containerization and cloud infrastructure deployment':'Cloud & DevOps',
 'Assist with game development programming and mobile gaming projects':'Game development',
 'Help implement cybersecurity measures and secure authentication systems':'Cybersecurity & auth',
 # API L2
 'Resolve software development technical issues and workflow problems':'Dev troubleshooting & workflow',
 'Debug and develop web application frontend code and components':'Frontend development',
 'Develop and manage professional business software and service systems':'Business software systems',
 'Develop, configure and evaluate AI systems across domains':'Building & evaluating AI systems',
 'Software development troubleshooting and optimization assistance':'Code debugging & optimization',
 'Create professional marketing, business, and journalistic content':'Marketing & business content',
 'Develop and troubleshoot data extraction and analytics systems':'Data analytics systems',
 'Develop data extraction and conversion tools for multiple sources':'Data extraction & ETL tools',
 'Develop and debug automated software testing infrastructure':'Automated testing infra',
 'Web security assessment and digital communications protection':'Web security assessment',
 'Develop financial software and trading analysis tools':'Financial & trading software',
 'Develop and troubleshoot software authentication and access control systems':'Auth & access control',
 'Process and evaluate professional business and recruitment data':'Business & recruitment data',
 'Design and develop web interface UI/UX elements':'UI/UX development',
 'Implement and troubleshoot software database and search functionality':'Database & search',
 'Generate and manage technical documentation and terminology':'Technical documentation',
 'Develop computational tools for scientific and sustainability applications':'Scientific computing tools',
 'Provide medical and mental health support':'Medical & mental health',
 'Mobile app development and code troubleshooting':'Mobile app development',
 'Provide language translation and software localization assistance':'Translation & localization',
 'Develop educational content and learning platforms':'Education platforms & content',
 'Develop and troubleshoot IT infrastructure systems':'IT infrastructure',
 'Assist with cloud infrastructure and containerization deployment':'Cloud & containers',
 'Develop and troubleshoot backend web APIs and services':'Backend APIs & services',
 'Develop and troubleshoot audio-visual software systems':'Audio-visual software',
 'Support for creative writing and literary content creation':'Creative writing',
 'Assist with job applications and career advancement':'Job applications & careers',
 'Develop and troubleshoot data visualization software and dashboards':'Data viz & dashboards',
 'Develop and troubleshoot real-time chat applications':'Real-time chat apps',
 'Develop blockchain and cryptocurrency software':'Blockchain & crypto',
 'Develop and troubleshoot geospatial mapping software':'Geospatial software',
 # claude.ai L1 (top 25)
 'Debug and fix software code errors across multiple programming languages':'Debugging & fixing code',
 'Provide comprehensive multi-technology programming development assistance and technical guidance':'General programming help',
 'Help with academic research, writing, and educational content across multiple disciplines':'Academic research & writing',
 'Edit and improve existing written content and documents':'Editing existing writing',
 'Provide translation services and comprehensive language learning assistance across multiple languages':'Translation & language learning',
 'Provide educational assistance and tutoring across multiple academic subjects and disciplines':'Tutoring across subjects',
 'Provide comprehensive medical and healthcare guidance across multiple specialties':'Medical & healthcare guidance',
 'Provide comprehensive database development and management assistance':'Database development',
 'Fix and improve web and mobile application UI layouts, styling, and components':'UI layout & styling fixes',
 'Provide comprehensive financial advice and assistance across multiple domains':'Financial advice',
 'Provide comprehensive legal assistance and document drafting across multiple practice areas':'Legal help & drafting',
 'Provide comprehensive business consulting and strategic development assistance':'Business consulting & strategy',
 'Help create and optimize comprehensive digital marketing content and strategies':'Digital marketing content',
 'Provide technical troubleshooting and support for software, hardware, and system issues':'Tech support & troubleshooting',
 'Help with data analysis, statistical modeling, and business reporting tasks':'Data analysis & reporting',
 'Draft professional business communications and formal documents':'Drafting business communications',
 'Help develop, debug, and modify web applications and frontend components':'Web app & frontend work',
 'Create comprehensive K-12 educational materials and teaching resources':'K-12 teaching materials',
 'Help build complete web applications and websites from scratch':'Building web apps from scratch',
 'Help set up and troubleshoot software development environments and tools':'Dev environment setup',
 'Help with job applications, resumes, and career documents':'Job applications & resumes',
 'Provide technical assistance and computational support for scientific research projects':'Scientific computing support',
 'Debug and fix web application errors and technical issues':'Debugging web app errors',
 'Create comprehensive business marketing and promotional content materials':'Marketing & promo materials',
 'Help with cross-platform mobile app development, debugging, and feature implementation':'Mobile app development',
}

def shorten(s, maxlen=46):
    if s in LABELS: return LABELS[s]
    t = s[0].upper() + s[1:]
    t = re.sub(r'^(Provide|Help with|Help|Assist with|Assist|Create|Develop|Support|Offer|Deliver|Guide)\s+', '', t)
    t = re.sub(r'^(comprehensive|professional|personalized|technical and academic|technical)\s+', '', t, flags=re.I)
    t = re.sub(r'\s+across multiple.*$| across .*? domains$| for .*? platforms$', '', t, flags=re.I)
    t = t[0].upper() + t[1:]
    if len(t) > maxlen: t = t[:maxlen].rsplit(' ', 1)[0].rstrip(',;') + '…'
    return t

# ============================================================
# GLOBAL (claude.ai)
# ============================================================
g = df[df.geography == 'global']
glob_collab = g[(g.facet == 'collaboration') & (g.variable == 'collaboration_pct')]
gAuto, gAug, gCollabD = collab_split(glob_collab)

# request L2 global (name -> pct); build canonical L2 list
gl2 = g[(g.facet == 'request') & (g.level == 2) & (g.variable == 'request_pct')].sort_values('value', ascending=False)
L2 = [c for c in gl2.cluster_name if c not in ('not_classified', 'none')]
L2_idx = {name: i for i, name in enumerate(L2)}
gl2_pct = dict(zip(gl2.cluster_name, gl2.value))

# request L1 global top
gl1 = g[(g.facet == 'request') & (g.level == 1) & (g.variable == 'request_pct')]
gl1 = gl1[~gl1.cluster_name.isin(['not_classified', 'none'])].nlargest(25, 'value')

# global tasks (claude.ai)
gt = g[(g.facet == 'onet_task') & (g.variable == 'onet_task_pct')].set_index('cluster_name')['value']
glob_soc, glob_soc_cov = soc_mix(gt)
gt_named = gt.drop(index=[i for i in ('none', 'not_classified') if i in gt.index])
gt_top = gt_named.nlargest(30)

# concentration curve claude.ai (cumulative % of classified task usage)
def concentration(series, npts=120):
    s = series.sort_values(ascending=False)
    cum = (s.cumsum() / s.sum() * 100).values
    ranks = np.unique(np.geomspace(1, len(cum), npts).astype(int))
    return [[int(k), r(cum[k-1], 2)] for k in ranks]
conc_cai = concentration(gt_named)

# request::collaboration L2 -> automation share per request category (claude.ai)
rc = g[(g.facet == 'request::collaboration') & (g.level == 2) & (g.variable == 'request_collaboration_pct')].copy()
rc[['base', 'pat']] = rc.cluster_name.str.split('::', expand=True)
req_auto = {}
for base, sub in rc.groupby('base'):
    if base in ('not_classified', 'none'): continue
    d = dict(zip(sub.pat, sub.value))
    tot = sum(v for k, v in d.items() if k not in ('none', 'not_classified'))
    if tot > 0 and base in L2_idx:
        req_auto[base] = sum(v for k, v in d.items() if k in AUTO) / tot * 100

# ============================================================
# GLOBAL (1P API)
# ============================================================
api_collab = api[(api.facet == 'collaboration') & (api.variable == 'collaboration_pct')]
aAuto, aAug, aCollabD = collab_split(api_collab)
api_total_records = api[(api.facet == 'collaboration') & (api.variable == 'collaboration_count')]['value'].sum()

at = api[(api.facet == 'onet_task') & (api.variable == 'onet_task_pct')].set_index('cluster_name')['value']
api_soc, api_soc_cov = soc_mix(at)
at_named = at.drop(index=[i for i in ('none', 'not_classified') if i in at.index])
at_top = at_named.nlargest(30)
conc_api = concentration(at_named)

al2 = api[(api.facet == 'request') & (api.level == 2) & (api.variable == 'request_pct')].sort_values('value', ascending=False)
al2 = al2[~al2.cluster_name.isin(['not_classified', 'none'])]

# API request::collaboration automation share (L2)
arc = api[(api.facet == 'request::collaboration') & (api.level == 2) & (api.variable == 'request_collaboration_pct')].copy()
if len(arc):
    arc[['base', 'pat']] = arc.cluster_name.str.split('::', expand=True)
api_req_auto = {}
for base, sub in arc.groupby('base'):
    if base in ('not_classified', 'none'): continue
    d = dict(zip(sub.pat, sub.value))
    tot = sum(v for k, v in d.items() if k not in ('none', 'not_classified'))
    if tot > 0: api_req_auto[base] = sum(v for k, v in d.items() if k in AUTO) / tot * 100

# ---- API task economics: cost / prompt / completion indices + usage + collab ----
def idx_frame(facet, valvar, cntvar):
    x = api[api.facet == facet].copy()
    x[['task', 'kind']] = x.cluster_name.str.rsplit('::', n=1, expand=True)
    vals = x[x.variable == valvar].set_index('task')['value']
    cnts = x[x.variable == cntvar].set_index('task')['value']
    return vals, cnts
cost_v, cost_n = idx_frame('onet_task::cost', 'cost_index', 'cost_count')
pt_v, _ = idx_frame('onet_task::prompt_tokens', 'prompt_tokens_index', 'prompt_tokens_count')
ct_v, _ = idx_frame('onet_task::completion_tokens', 'completion_tokens_index', 'completion_tokens_count')

# task -> automation share from onet_task::collaboration (API)
atc = api[(api.facet == 'onet_task::collaboration') & (api.variable == 'onet_task_collaboration_pct')].copy()
atc[['task', 'pat']] = atc.cluster_name.str.split('::', expand=True)
task_auto_api = {}
for t, sub in atc.groupby('task'):
    d = dict(zip(sub.pat, sub.value))
    tot = sum(v for k, v in d.items() if k not in ('none', 'not_classified'))
    if tot > 0: task_auto_api[t] = sum(v for k, v in d.items() if k in AUTO) / tot * 100

tasks_econ = []
for t in at_named.index:
    if t not in cost_v.index or (cost_n.get(t, 0) or 0) < 25: continue
    soc = task2soc.get(t)
    tasks_econ.append({
        'task': (t[0].upper() + t[1:])[:130],
        'occ': task2occ.get(t, ''), 'soc': soc[0] if soc else None,
        'pct': r(at_named[t], 3), 'cost': r(cost_v[t], 3),
        'pt': r(pt_v.get(t), 3), 'ct': r(ct_v.get(t), 3),
        'auto': r(task_auto_api.get(t), 1), 'n': int(cost_n[t]),
    })
tasks_econ.sort(key=lambda x: -x['pct'])
tasks_econ = tasks_econ[:500]

# cost-weighted SOC mix (API): usage share x cost index -> "compute share"
acc_use, acc_cost = defaultdict(float), defaultdict(float)
for t, pct in at_named.items():
    groups = task2soc.get(t)
    if not groups or t not in cost_v.index: continue
    w = pct / len(groups)
    for gg in groups:
        acc_use[gg] += w
        acc_cost[gg] += w * cost_v[t]
tot_u, tot_c = sum(acc_use.values()), sum(acc_cost.values())
soc_compute = {gg: dict(use=r(acc_use[gg]/tot_u*100), compute=r(acc_cost[gg]/tot_c*100)) for gg in acc_use}

# ============================================================
# COUNTRIES
# ============================================================
cdf = df[df.geography == 'country']
usage = cdf[(cdf.facet == 'country') & (cdf.variable == 'usage_count')].set_index('geo_id')['value']
not_classified_usage = float(usage.get('not_classified', 0))
usage = usage.drop(index='not_classified', errors='ignore')
total_cai = float(usage.sum()) + not_classified_usage

# usage & pop shares among countries WITH pop data -> per-capita index
rows = []
for iso2, cnt in usage.items():
    info = iso2info.get(iso2)
    iso3 = info['iso3'] if info else None
    rows.append(dict(iso2=iso2, count=cnt, pop=pop3.get(iso3), gdp=gdp3.get(iso3),
                     netu=netusers3.get(iso3), pen=netpct3.get(iso3, (None,))[0] if iso3 != 'TWN' else 90.7))
cu = pd.DataFrame(rows)
m = cu.dropna(subset=['pop'])
tot_use, tot_pop = m['count'].sum(), m['pop'].sum()
cu['idx'] = (cu['count'] / tot_use) / (cu['pop'] / tot_pop)
mn = cu.dropna(subset=['netu'])
tot_use_n, tot_net = mn['count'].sum(), mn['netu'].sum()
cu['netidx'] = (cu['count'] / tot_use_n) / (cu['netu'] / tot_net)
# tiers: 0 = under min obs; else quartiles of index among qualifying
qual = cu[(cu['count'] >= 200) & cu['idx'].notna()]
qs = qual['idx'].quantile([0.25, 0.5, 0.75]).values
def tier(row):
    if row['count'] < 200 or pd.isna(row['idx']): return 0
    return 1 + int(np.searchsorted(qs, row['idx']))
cu['tier'] = cu.apply(tier, axis=1)

# per-country facets
c_collab = cdf[(cdf.facet == 'collaboration') & (cdf.variable == 'collaboration_pct')]
c_req2 = cdf[(cdf.facet == 'request') & (cdf.level == 2) & (cdf.variable == 'request_pct')]
c_task = cdf[(cdf.facet == 'onet_task') & (cdf.variable == 'onet_task_pct')]

countries = []
for _, row in cu.iterrows():
    iso2 = row['iso2']; info = iso2info.get(iso2, {})
    entry = dict(id=iso2, name=info.get('name', iso2), region=info.get('region'), income=info.get('income'),
                 count=int(row['count']), pct=r(row['count'] / total_cai * 100, 3),
                 pop=int(row['pop']) if pd.notna(row['pop']) else None,
                 gdppc=r(row['gdp'] / row['pop'], 0) if pd.notna(row['pop']) and pd.notna(row['gdp']) else None,
                 idx=r(row['idx'], 3), tier=int(row['tier']),
                 net=r(row['netidx'], 3) if pd.notna(row['netidx']) else None,
                 pen=r(row['pen'], 1) if pd.notna(row['pen']) else None)
    if row['count'] >= 200:
        auto, aug, cd = collab_split(c_collab[c_collab.geo_id == iso2])
        entry['auto'], entry['aug'] = r(auto, 1), r(aug, 1)
        entry['collab'] = {k: r(v, 2) for k, v in cd.items() if k not in ('not_classified',)}
        # top requests + specialization vs global (only cats with global pct >= 0.4)
        sub = c_req2[c_req2.geo_id == iso2]
        reqs = [(L2_idx[n], v, v / gl2_pct[n]) for n, v in zip(sub.cluster_name, sub.value)
                if n in L2_idx and gl2_pct.get(n, 0) >= 0.4]
        reqs.sort(key=lambda x: -x[1])
        entry['reqs'] = [[i, r(p, 2), r(ix, 2)] for i, p, ix in reqs[:8]]
        spec = [q for q in reqs if q[1] >= 1.0]
        spec.sort(key=lambda x: -x[2])
        entry['over'] = [[i, r(p, 2), r(ix, 2)] for i, p, ix in spec[:3]]
        # SOC mix
        ts = c_task[c_task.geo_id == iso2].set_index('cluster_name')['value']
        mix, cov = soc_mix(ts)
        entry['soc'] = sorted(([k, r(v, 2)] for k, v in mix.items() if v >= 0.5), key=lambda x: -x[1])[:8]
    countries.append(entry)
countries.sort(key=lambda x: -x['count'])

# For each L2 category: top over-indexing countries (stable base: >=1000 conversations)
big = {c['id'] for c in countries if c['count'] >= 1000}
l2geo = defaultdict(list)
for iso2, sub in c_req2.groupby('geo_id'):
    if iso2 not in big: continue
    nm = iso2info.get(iso2, {}).get('name', iso2)
    for n, v in zip(sub.cluster_name, sub.value):
        if n in L2_idx and gl2_pct.get(n, 0) >= 0.4 and v >= 1.0:
            l2geo[L2_idx[n]].append([iso2, r(v / gl2_pct[n], 2)])
l2geo = {k: sorted(v, key=lambda x: -x[1])[:6] for k, v in l2geo.items()}

# ============================================================
# US STATES
# ============================================================
sdf = df[df.geography == 'state_us']
s_usage = sdf[(sdf.facet == 'state_us') & (sdf.variable == 'usage_count')].set_index('geo_id')['value']
s_nc = float(s_usage.get('not_classified', 0))
s_usage = s_usage.drop(index='not_classified', errors='ignore')
total_us = float(s_usage.sum()) + s_nc
su = pd.DataFrame({'code': s_usage.index, 'count': s_usage.values})
su['pop'] = su.code.map(state_pop)
sm = su.dropna(subset=['pop'])
s_tot_use, s_tot_pop = sm['count'].sum(), sm['pop'].sum()
su['idx'] = (su['count'] / s_tot_use) / (su['pop'] / s_tot_pop)

s_collab = sdf[(sdf.facet == 'collaboration') & (sdf.variable == 'collaboration_pct')]
s_req2 = sdf[(sdf.facet == 'request') & (sdf.level == 2) & (sdf.variable == 'request_pct')]
s_task = sdf[(sdf.facet == 'onet_task') & (sdf.variable == 'onet_task_pct')]

states = []
for _, row in su.iterrows():
    code = row['code']
    entry = dict(id=code, name=STATE_NAMES.get(code, code), count=int(row['count']),
                 pop=int(row['pop']) if pd.notna(row['pop']) else None, idx=r(row['idx'], 3))
    # unclassifiable task-content share (none + not_classified) — data-quality signal
    ts_all = s_task[s_task.geo_id == code]
    entry['nc'] = r(ts_all[ts_all.cluster_name.isin(['none', 'not_classified'])]['value'].sum(), 1)
    if row['count'] >= 100:
        auto, aug, cd = collab_split(s_collab[s_collab.geo_id == code])
        entry['auto'], entry['aug'] = r(auto, 1), r(aug, 1)
        entry['collab'] = {k: r(v, 2) for k, v in cd.items() if k not in ('not_classified',)}
        sub = s_req2[s_req2.geo_id == code]
        reqs = [(L2_idx[n], v, v / gl2_pct[n]) for n, v in zip(sub.cluster_name, sub.value)
                if n in L2_idx and gl2_pct.get(n, 0) >= 0.4]
        reqs.sort(key=lambda x: -x[1])
        entry['reqs'] = [[i, r(p, 2), r(ix, 2)] for i, p, ix in reqs[:8]]
        spec = [q for q in reqs if q[1] >= 1.0]
        spec.sort(key=lambda x: -x[2])
        entry['over'] = [[i, r(p, 2), r(ix, 2)] for i, p, ix in spec[:3]]
        ts = s_task[s_task.geo_id == code].set_index('cluster_name')['value']
        mix, cov = soc_mix(ts)
        entry['soc'] = sorted(([k, r(v, 2)] for k, v in mix.items() if v >= 0.5), key=lambda x: -x[1])[:8]
    states.append(entry)
states.sort(key=lambda x: -x['count'])

# ============================================================
# Assemble payload
# ============================================================
payload = dict(
    meta=dict(period='Aug 4–11, 2025', cai_total=int(total_cai), cai_geo_classified=int(usage.sum()),
              api_records=int(api_total_records), n_countries=len(countries),
              n_states=len(states), soc_cov_cai=r(glob_soc_cov, 1), soc_cov_api=r(api_soc_cov, 1),
              net_coverage=int(cu['netu'].notna().sum()),
              net_vintages=f"{min(v[1] for v in netpct3.values())}–{max(v[1] for v in netpct3.values())}"),
    socNames=SOC_NAMES,
    l2names=[dict(full=n, short=shorten(n)) for n in L2],
    globalCai=dict(
        collab={k: r(v, 2) for k, v in gCollabD.items()}, auto=r(gAuto, 1), aug=r(gAug, 1),
        l2=[[L2_idx[n], r(v, 3)] for n, v in gl2_pct.items() if n in L2_idx],
        l1=[dict(name=n, short=shorten(n, 40), pct=r(v, 2)) for n, v in zip(gl1.cluster_name, gl1.value)],
        soc=sorted(([k, r(v, 2)] for k, v in glob_soc.items()), key=lambda x: -x[1]),
        topTasks=[dict(t=(t[0].upper()+t[1:])[:130], occ=task2occ.get(t, ''),
                       soc=(task2soc.get(t) or [None])[0], pct=r(v, 3)) for t, v in gt_top.items()],
        conc=conc_cai,
        reqAuto=[[L2_idx[n], r(v, 1)] for n, v in req_auto.items() if n in L2_idx],
        notClassifiedGeoPct=r(not_classified_usage / total_cai * 100, 1),
    ),
    globalApi=dict(
        collab={k: r(v, 2) for k, v in aCollabD.items()}, auto=r(aAuto, 1), aug=r(aAug, 1),
        l2=[dict(name=n, short=shorten(n), pct=r(v, 2)) for n, v in zip(al2.cluster_name, al2.value)],
        soc=sorted(([k, r(v, 2)] for k, v in api_soc.items()), key=lambda x: -x[1]),
        topTasks=[dict(t=(t[0].upper()+t[1:])[:130], occ=task2occ.get(t, ''),
                       soc=(task2soc.get(t) or [None])[0], pct=r(v, 3)) for t, v in at_top.items()],
        conc=conc_api,
        reqAuto=[dict(name=n, short=shorten(n), auto=r(v, 1), pct=r(dict(zip(al2.cluster_name, al2.value)).get(n), 2))
                 for n, v in api_req_auto.items() if n in set(al2.cluster_name)],
        socCompute=soc_compute,
    ),
    tasksEcon=tasks_econ,
    l2geo=l2geo,
    countries=countries,
    states=states,
)

# ---- diagnostics ----
matched = sum(1 for t in gt_named.index if t in task2soc)
print(f"claude.ai total: {total_cai:,.0f} | geo-classified: {usage.sum():,.0f} | API records: {api_total_records:,.0f}")
print(f"countries: {len(countries)} (>=200 conv: {sum(1 for c in countries if c['count']>=200)}) | states: {len(states)}")
print(f"task->SOC match: {matched}/{len(gt_named)} tasks | SOC pct coverage cai={glob_soc_cov:.1f}% api={api_soc_cov:.1f}%")
print(f"tasks_econ: {len(tasks_econ)} | L2 cats: {len(L2)}")
print(f"global auto/aug cai: {gAuto:.1f}/{gAug:.1f} | api: {aAuto:.1f}/{aAug:.1f}")
top10 = [(c['name'], c['idx'], c['tier']) for c in sorted([c for c in countries if c['count']>=200], key=lambda x: -(x['idx'] or 0))[:10]]
print("Top usage index:", top10)
missing_pop = [c['id'] for c in countries if c['pop'] is None]
print("countries missing pop:", missing_pop)
json.dump(payload, open(OUT, 'w'), separators=(',', ':'))
import os; print("payload KB:", os.path.getsize(OUT) // 1024)
