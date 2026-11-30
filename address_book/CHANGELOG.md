# Changelog

## 0.1.3

- Rows hidden in the Excel sheet import like any other row again (the 0.1.2 change is removed)
- An age written in the family list, e.g. `Morgan (11 in 2018)`, is kept as a note and used to estimate the birth year (it may be a year out until a real birthday is added)

## 0.1.1

Import fixes:
- Recognises European addresses written with a country prefix on the postcode (e.g. "L-8117") and formal country names such as "G.D. de Luxembourg", so they're no longer flagged as missing a UK postcode
- Several markers can share one bracket in the family list, e.g. `Rex (dog, d)`
- Fixing a family list in the import preview now clears that row's warnings, so it isn't tagged "Check import" unnecessarily
- Gift amounts in the notes (e.g. "£20 xmas") are kept as a note without flagging the row

## 0.1.0

First version.

- Households, addresses (with "they moved" history), people and pets with status and birthdays
- Envelope-name suggestions when the people in a household change
- Excel/CSV import with column matching, smart parsing, preview and one-step undo
- Birthday CSV import with name matching (used for the one-off Todoist migration)
- Christmas seasons: written/sent/received tick-offs, review list, Royal Mail last posting dates fetched automatically (weekly from September until found, then once a year)
- Upcoming birthdays with post-by dates (Monday–Saturday delivery, UK bank holidays skipped)
- Avery J8163 label PDFs with start position, name overrides and calibration
- Audit log with the Home Assistant user, undo, Bin, Excel/CSV/JSON export and JSON restore
