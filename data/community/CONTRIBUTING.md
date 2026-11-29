# Updating community fares and station-access facts

`fares.csv` and `timeframes.csv` are community-maintained. They are local-area knowledge,
not an official NET extract, and must not copy page text, logos or the layout of
thetram.net.

## `fares.csv` columns

| Column | Meaning |
|---|---|
| `product` | Short product id (`single`, `day`, `weekly`, `month1`, `short_hop`, …) |
| `rider_category` | `adult`, `child`, `student`, `under22`, and so on |
| `media` | How the ticket is held: `contactless`, `machine`, `app`, `robin_hood`, `pass` |
| `amount_gbp` | Price in pounds, as a plain number (`3.50`) |
| `source` | Always `community` in this file |
| `last_verified` | ISO date on which a contributor last checked the price |
| `notes` | Optional fact (for example “off-peak family ticket only”) |

Do not paste slogans, terms and conditions, or HTML. If a product is withdrawn, delete
the row and mention it in the pull request.

## `timeframes.csv`

These rows describe when a fare rule applies, as plain facts:

- weekday off-peak starts at 09:30 and ends at 23:00 (`community_weekdays`)
- Saturday and Sunday are off-peak all day

If NET changes those hours, update the times, set a new `note` if needed, and open a
pull request. Bank-holiday exceptions are not modelled yet.

## How to propose a change

1. Edit the CSV. Keep `source=community` and set `last_verified` to today.
2. Run `python -m pytest tests/test_fares.py -q`.
3. Open a pull request that states where you checked the price (for example “ticket
   machine at Nottingham Station, 28 Nov 2026”) without copying any page wording.


## Station entrances, lifts and stairs

The elevated stops (Queen's Medical Centre and Nottingham Station) are described
in `data/config/entrances.csv`, `nodes.csv`, `pathways.csv` and `levels.csv`.

- **Sign names.** Until a sign is confirmed, the entrance `stop_name` in the
  feed is a neutral location label (for example `Nottingham Station entrance
  (Station Street)`), `sign_text` is blank, and `sign_status` is
  `unconfirmed`. Do not put guessed sign wording in the feed. If you
  photograph or transcribe a sign, put that wording in `sign_text`, set
  `sign_status=confirmed`, update `stop_name` (and `signposted_as` if used)
  to match the sign exactly, and say in the pull request where and when you
  read it. Do not copy artwork or long passages from thetram.net.
- **Coordinates.** Supply a surveyed WGS84 point, or a point from an Open
  Government Licence source (NaPTAN, Nottingham City Council Public Rights of
  Way). Record `coord_source`, `coord_ref`, `provenance` and `licence`. Never
  trace OpenStreetMap.
- **New exits.** Add a row even if the coordinate is not yet known; leave
  `stop_lat` / `stop_lon` blank so the builder will keep it out of the feed.
- Run `python -m pytest tests/test_stops.py -q` before opening the pull request.
