# Source of the CDC reference tables

Official CDC 2000 growth chart LMS parameters and percentiles (ages 2 to 20 years), unmodified:

| File | Measure | URL |
|---|---|---|
| statage.csv | Stature-for-age | https://www.cdc.gov/growthcharts/data/zscore/statage.csv |
| wtage.csv | Weight-for-age | https://www.cdc.gov/growthcharts/data/zscore/wtage.csv |
| bmiagerev.csv | BMI-for-age | https://www.cdc.gov/growthcharts/data/zscore/bmiagerev.csv |

Downloaded 2026-12-13 from cdc.gov. Sex: 1 = male, 2 = female. Agemos = age in months.
bmiagerev.csv contains a repeated header row in the middle; the files are kept as downloaded.
`src/shared/cdc-data.ts` is generated from these files by `node scripts/gen-cdc.mjs`.