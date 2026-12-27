# Public documents for the guideline and policy search

One JSON file for each document, written by [`scripts/fetch_guidelines.py`](../../scripts/fetch_guidelines.py). Don't edit them by hand.

**This is a demo, not medical advice.** It is not endorsed by AHRQ, HHS, CDC or CMS. The text is reproduced unchanged, but only in part:
whole parts are left out, and so are reference marks, pictures and the layout of tables. For the current version, open the source
(the `url` of each file). It is not for sale.

| Folder | What | Terms |
|---|---|---|
| `uspstf/` | Recommendations of the US Preventive Services Task Force: the summary, the clinician summary, importance, net benefit and practice (or clinical) considerations | [Copyright notice](https://uspstf.ahrq.gov/uspstf/recommendation-topics/copyright-notice): AHRQ allows reproduction without changes, not for a fee; cite the USPSTF page |
| `cdc/` | Some CDC guidelines and pages for clinicians: parts of four MMWR reports and eight web pages | [Use of agency materials](https://www.cdc.gov/other/agencymaterials.html): most are in the public domain; naming CDC is not an endorsement |
| `cms/` | Medicare's National Coverage Determinations, from the [Medicare Coverage Database API](https://api.coverage.cms.gov/) | Work of the US government. Left out: the laboratory code lists, anything with an AMA/CPT statement or codes, and all local coverage documents |

USPSTF work is from the U.S. Preventive Services Task Force. Its recommendations are independent of the U.S. government.

## Refreshing

    python scripts/fetch_guidelines.py
    python -m pytest tests/test_guideline_documents.py

A file whose text is unchanged keeps its `retrieved` date. After a refresh, check the quotes in
[`evals/data/guideline-questions.json`](../../evals/data/guideline-questions.json), which the test does, and load the database again with
`scripts/load_guidelines.py`.
