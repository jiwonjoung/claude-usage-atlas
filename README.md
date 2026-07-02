# Claude Usage Atlas

**Live dashboard → https://jiwonjoung.github.io/claude-usage-atlas/**

An independent, self-contained interactive explorer for the raw data behind Anthropic's third
[Economic Index](https://www.anthropic.com/research) report: one week (Aug 4–11, 2025) of
**964,494 Claude.ai conversations** across 172 countries and a privacy-preserved sample of
**944,638 first-party API records**, classified against O*NET occupational tasks, request
taxonomies, and human-AI collaboration patterns.

The raw release contains only counts and percentages — every enrichment here was recomputed by
joining external sources:

| Join | Source |
|---|---|
| Working-age population (15–64, 2024) | World Bank `SP.POP.1564.TO` (+ Taiwan NDC projections) |
| Income groups & regions | World Bank country classifications (FY2025) |
| GDP (2024) | IMF World Economic Outlook `NGDPD` |
| Task → occupation → SOC group | O*NET 20.1 Task Statements + Occupation Data (100% of task strings matched) |
| US state population | Census Bureau `SC-EST2024-AGESEX-CIV` |
| Internet users | World Bank/ITU `IT.NET.USER.ZS` (most recent, 2018–2024) × total population |
| Map geometry & ISO codes | world-atlas 110m (pre-projected to Natural Earth) + GeoNames |

## What's inside

- **Overview** — headline KPIs; automation vs augmentation split (API 86% automation vs Claude.ai 51%); top use cases; income skew (high-income countries: 22% of people, 65% of usage)
- **Findings** — five deeper results: the adoption-style gradient (automation share falls as adoption rises, r = −0.74), the Utah traffic anomaly, the internet-user denominator (Kenya reaches parity), school-calendar seasonality, and the API's bulk-classification second economy
- **World** — choropleth (usage index / volume / automation), GDP-vs-adoption scatter (log-log slope 0.69, R² 0.71), per-country profiles, sortable rankings
- **United States** — state tile map (DC 3.8×, Utah 3.8× lead per capita), state profiles
- **Work & Tasks** — SOC occupation mix, top O*NET tasks, use-case explorer with country specialization (Brazil 6× on translation)
- **API Economics** — per-task cost & token indices (mathematical research 4.6× vs greeting customers 0.06× — a 76× spread), cost-weighted occupation shares, concentration curves
- **Notes** — full methodology and caveats

Everything is a single `index.html`: hand-rolled SVG (no chart libraries), all data inlined,
light/dark themes, CVD-validated palettes, tooltips everywhere, sortable table twins for every chart.

## Rebuilding

The `pipeline/` scripts regenerate the dashboard from scratch:

```bash
mkdir -p data ext out
# 1) put the AEI v3 raw CSVs in data/ (from Anthropic's AEI release archive)
# 2) fetch external sources into ext/
curl -sL "https://api.worldbank.org/v2/country?format=json&per_page=400"                                    -o ext/wb_countries.json
curl -sL "https://api.worldbank.org/v2/country/all/indicator/SP.POP.1564.TO?format=json&date=2024&per_page=1000" -o ext/wb_pop.json
curl -sL "https://www.imf.org/external/datamapper/api/v1/NGDPD"                                             -o ext/imf_gdp.json
curl -sL "https://www.onetcenter.org/dl_files/database/db_20_1_text/Task%20Statements.txt"                  -o ext/onet_tasks.txt
curl -sL "https://www.onetcenter.org/dl_files/database/db_20_1_text/Occupation%20Data.txt"                  -o ext/onet_occ.txt
curl -sL "https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/state/asrh/sc-est2024-agesex-civ.csv" -o ext/census_state_pop.csv
curl -sL "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-110m.json"                               -o ext/world110m.json
curl -sL "https://api.worldbank.org/v2/country/all/indicator/IT.NET.USER.ZS?format=json&date=2018:2024&per_page=2000" -o ext/wb_net.json
curl -sL "https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?format=json&date=2024&per_page=1000" -o ext/wb_poptotal.json
curl -sL "https://download.geonames.org/export/dump/countryInfo.txt"                                        -o ext/countryInfo.txt
# 3) run the pipeline (needs python3 + pandas)
python3 pipeline/process.py     # -> out/dash_data.json
python3 pipeline/make_map.py    # -> out/map_paths.json
python3 pipeline/inject.py      # atlas.html template + JSON -> final HTML
```

## Read with care

One week, Claude.ai Free & Pro only (no Enterprise/Team/Claude Code; API sample excludes
Bedrock/Vertex). 15.7% of conversations aren't geolocated. Task classification is automated;
aggregates are the signal. Cost/token indices are normalized means (1.0× = average task), not
dollars. Numbers can differ slightly from the published AEI report (different population/GDP
vintages), but the headline findings replicate.

Data credits: Anthropic Economic Index (usage data), World Bank (CC-BY 4.0), IMF, O*NET
(U.S. DoL, public domain / CC-BY), U.S. Census Bureau (public domain), GeoNames (CC-BY 4.0).
