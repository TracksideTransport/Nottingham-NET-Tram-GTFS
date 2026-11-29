# Source extracts

## `naptan-net-stops.csv`

Versioned extract of NaPTAN metro stations (`MET`) and platforms (`PLT`) for NET,
used to build `stops.txt`. Licence: Open Government Licence v3.0.
© Department for Transport / NaPTAN.

## `naptan-station-access.csv`

Additional NaPTAN records used as coordinate sources for station entrances and
circulation nodes at Queen's Medical Centre and Nottingham Station:

- tram entrance nodes (`TMU`) at the two elevated stops (these sit on the
  platforms, so they are not used as street-level exits)
- rail station entrances (`RSE`) at Nottingham Station (Carrington Street main
  entrance and Station Street north entrance)
- the rail access area (`RLY`, `9100NTNG`) used as a concourse node
- the nearest on-street NaPTAN point on Science Road (`3390UN39`, inactive)

To regenerate, download the OGL NaPTAN CSV for ATCO areas 339, 910 and 940:

```
https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=csv&atcoAreaCodes=339
https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=csv&atcoAreaCodes=910
https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=csv&atcoAreaCodes=940
```

Keep the rows listed above (and refresh `naptan-net-stops.csv` from area 940 as
before). Do not add OpenStreetMap coordinates.

## `ncc-prow-28-endpoints.csv`

Three vertices of Nottingham City Council definitive public footpath 28, used
for the Station Street, car-park-side footbridge and Queen's Road entrances at
Nottingham Station. Licence: Open Government Licence v3.0. Attribution:
Nottingham City Council. Contains OS data © Crown copyright and database right
2026.

The path is published on the [data.gov.uk Public Rights of Way
record](https://www.data.gov.uk/dataset/b89a35e0-9c72-4db4-b9dc-2df12fed6687/public-rights-of-way)
and on the council's Transport map service (layer "Public Rights of Way"). To
regenerate the three points, download that layer and take:

- the northernmost vertex of footpath 28 on Station Street opposite Trent Street
- the shared vertex at the southern end of the footbridge
- the eastern end of the segment that descends to Queen's Road

## `ncc-tram-route.geojson`

Nottingham City Council “Tram Route” open-data layer, used for `shapes.txt`.
See `LICENSING.md`.
