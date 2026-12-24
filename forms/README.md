# Bundled IRS blank forms

`manifest.json` decides whether a return may be filed. `forms` pins, by SHA-256, each final blank IRS form ArcaTax was
tested with and fills; `by_hand` lists final forms the user completes elsewhere. A return needing anything else, or
filled from a blank that doesn't match, can still be interviewed and estimated, but its PDFs are stamped NOT FOR FILING.
The PDFs themselves are not shipped. To add or refresh forms the IRS has made final:
`python scripts/bundle_irs_form.py 2026 <stem>`, retest, run `python scripts/build_plugin.py` and release. Users get
them by updating the plugin.
