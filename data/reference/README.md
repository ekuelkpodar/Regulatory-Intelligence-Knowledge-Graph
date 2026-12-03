# Reference data

Generated files. Regenerate them with the commands below; do not edit them by hand (a changed CSV no longer matches its manifest and will not load).

| File | What it is |
|---|---|
| `naics-2022.csv` | The 2022 NAICS code list: code, official title, level, parent code. 2,125 codes: 20 sectors, 96 subsectors, 308 industry groups, 689 NAICS industries, 1,012 national industries |
| `naics-2022.manifest.json` | Source URL, retrieval time, SHA-256 of the Census workbook and of the CSV, counts |
| `seed-naics-check.json` | Each distinct `naics_hint` in `data/seed.psv` with whether it exists in the 2022 list, its official title and its ancestors |

Source: U.S. Census Bureau, `2-6 digit_2022_Codes.xlsx`, retrieved 2026-12-03 in one request. The workbook itself is kept in the local raw store, not in Git. Reuse is assumed to be unrestricted for a federal agency publication; nobody has confirmed that.

```sh
python -m regkg fetch-naics --live
python -m regkg verify-naics
python -m regkg check-naics --out data/reference/seed-naics-check.json
```

## What the seed check found

All 43 distinct hints are codes in the 2022 list, at mixed depth: 5 sectors, 12 subsectors, 24 industry groups and 2 national industries.

## Limits

- This is an existence check. Whether "Cannabis" belongs at 1114 (Greenhouse, Nursery, and Floriculture Production) or "Firearms manufacturing" at 3329 (Other Fabricated Metal Product Manufacturing) is an analyst's decision that has not been made.
- The seed does not say which vintage its hints refer to. Only 2022 was checked.
- A NAICS code is a statistical classification. It never establishes that a regulation applies, and nothing here links a code to a provision.
