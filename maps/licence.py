"""Writes the licence that lies beside the packs of a province: licence.py <folder> <id>. Every sentence in it is asked for by one of the sources; change none."""
import os, sys
WHAT = {'s': '''Pictures from above ({f})
Contains modified Copernicus Sentinel data 2024-2025. Made from the Sentinel-2 Global Mosaics of the European Space Agency and the
Copernicus Data Space Ecosystem, as copied by Taylor Geospatial Engine. Colours, light and size were changed. The Legal Notice on the
use of Copernicus Sentinel Data and Service Information permits free, full and open access:
https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice''',
 'd': '''Heights ({f})
produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved
The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30.
Whoever passes this file on passes on these terms with it: https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model''',
 'v': '''Streets, water, fields and names ({f}) and
Houses and trees ({h})
© OpenStreetMap contributors, Overture Maps Foundation. Both files are databases made from the Overture Maps release 2026-12-16.0 and are
made available under the Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/
Outlines of houses also from Microsoft Global ML Building Footprints (ODbL), Google Open Buildings (CC BY 4.0,
https://creativecommons.org/licenses/by/4.0/) and Esri Community Maps (CC BY 4.0). They were cut, simplified and written in another form.
Heights that nobody has measured, and the slopes of roofs, are guesses. Trees stand where the Sentinel-2 pictures above show green.'''}
def write(folder, who):
    have = {k: f'{who}-{k}.pmtiles' for k in 'sdvhn' if os.path.exists(os.path.join(folder, f'{who}-{k}.pmtiles'))}; t = [f'Where the map of {who} comes from, and what may be done with it.']
    for k in 'sdv':
        if k in have: t.append(WHAT[k].format(f=have[k], h=have.get('h', '-')))
    t.append('None of these organisations made or approved this map, and none of them answers for it.'); open(os.path.join(folder, f'{who}-licence.txt'), 'w', encoding='utf-8').write('\n\n'.join(t) + '\n')
if __name__ == '__main__': write(*sys.argv[1:3])
