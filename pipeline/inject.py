#!/usr/bin/env python3
"""Inject data + map JSON into atlas.html -> atlas_final.html (script-safe escaping)."""
# NOTE: paths below were parameterized for the public repo. Recreate the inputs:
#   data/    -> the AEI v3 raw CSVs (aei_raw_claude_ai_*.csv, aei_raw_1p_api_*.csv)
#   ext/     -> external downloads (see README "Rebuilding" for the exact curl commands)
#   out/     -> outputs (dash_data.json, map_paths.json)

import json, os
SP = '.'
html = open(f'{SP}/pipeline/atlas_template.html').read()
data = open(f'{SP}/out/dash_data.json').read().replace('</', '<\\/')
mp = open(f'{SP}/out/map_paths.json').read().replace('</', '<\\/')
assert '__DATA__' in html and '__MAP__' in html
html = html.replace('__DATA__', data).replace('__MAP__', mp)
open(f'{SP}/index_rebuilt.html', 'w').write(html)
print('final KB:', os.path.getsize(f'{SP}/index_rebuilt.html') // 1024)
