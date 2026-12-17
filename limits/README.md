# Pinned vendor limits

One file per vendor, copied from the vendor's published limits and close-code
pages and pinned per release. Setup checks read these files, never the live web.
`confirm: true` marks a value not yet checked against the published page; M0
replaces each file with one generated from that page.

Geographies used for the region check: `in`, `us`, `eu`, `global` (anycast or
routed to the nearest region).
